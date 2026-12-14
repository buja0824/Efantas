"""YOLO-style ONNX detection models — checks on intake and execution.

What is accepted: an ONNX file that takes one image (1×3×H×W) and outputs boxes · scores · classes in one block. There are three output shapes.
  raw  (1, 4+nc, A) or (1, A, 4+nc) — box (center x · y · width · height) + class scores. Overlapping boxes are removed here
  obj  (1, A, 5+nc) or (1, 5+nc, A) — box + objectness score + class scores (score = product of the two)
  e2e  (1, K, 6)                    — box (top-left · bottom-right) + score + class index. Already deduplicated
Not accepted: segmentation · pose · rotated-box · classification models, files whose coordinates come out in 0~1, files with scores outside 0~1 (values that did not go through an activation), files with several inputs.
(The last two are told apart by the output of one run on a blank image — describe)

Why check: ONNX is not a format whose code runs the moment it is opened, like pickle. Still, a file can make the reader read other files it points to (external data)
or poke at bugs in the parser · runtime. Therefore
  - it must be a single file (no external data) · standard ops only (no other domains · functions inside the file · branching ops) · caps on size and node count
  - the first open (loading it into the runtime and running a blank image once) happens in a child process — the server survives if the runtime dies. That child has caps on memory and time
Passing the check does not mean the model answers honestly — no model format gives such a guarantee.
What it cannot block: even with accepted ops alone one can build a graph that grabs a lot of memory "depending on the input image". A check with a blank image cannot see that —
execution runs in the worker process, with a time cap but no memory cap. Models from untrusted sources carry that much risk.

The execution code was written only from the public description of the output shapes. It does not copy code from any particular training tool and does not depend on one (it uses only onnxruntime · numpy · OpenCV).
"""
from __future__ import annotations

import ast
import functools
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from . import i18n, langdata

MAX_BYTES = 1 << 30                 # file size cap (1 GB) — even the largest detection models are a few hundred MB
MAX_NODES = 20000                   # cap on the number of graph nodes
MAX_CLASSES = 2000
MAX_SIDE = 2048                     # cap on one input side (pixels)
E2E_MAX_ROWS = 1000                 # cap on the row count of already-deduplicated output (usually 100~300) — more rows means the output is from before deduplication
CHECK_TIMEOUT_S = 180
CHECK_MEMORY = 8 << 30              # address space cap of the checking child process (8 GB) — the largest real files (100 MB class) use under 1 GB
LICENSE_CHARS = 20000               # number of characters read to judge the license notice — beyond it, report 'truncated', and a truncated notice is not read as a permissive license
COORD_MIN = 2.0                     # already-deduplicated output: if the max coordinate of rows with a score is below this, the file outputs coordinates in 0~1
COORD_SPAN = 0.4                    # raw output: every anchor has a box, so the max center coordinate is close to the input size (634~637 for a 640 input). If it falls short of this ratio of the long input side,
                                    # the coordinates are not pixels (0~1, or grid units not multiplied by the stride)
NMS_IOU = 0.5                       # if boxes of the same class overlap this much, drop the one with the lower score
PRE_NMS = 3000                      # before deduplication, look at only this many, highest scores first
MAX_DET = 300
PAD = 114                           # fill value for the empty area of an aspect-preserving resized image
DEFAULT_SIDE = 640

# the standard ops that detection models use. Branching ops (If · Loop · Scan) and string · sequence ops are left out — they can hold graphs inside the graph, which widens the scope of the check
ALLOWED_OPS = frozenset("""
Abs Add And ArgMax ArgMin AveragePool BatchNormalization Cast CastLike Ceil Celu Clip Concat Constant ConstantOfShape Conv ConvTranspose Cos CumSum
DepthToSpace DequantizeLinear Div Dropout Einsum Elu Equal Erf Exp Expand Flatten Floor Gather GatherElements GatherND Gelu Gemm GlobalAveragePool
GlobalMaxPool Greater GreaterOrEqual HardSigmoid HardSwish Identity InstanceNormalization LayerNormalization LeakyRelu Less LessOrEqual Log LogSoftmax
MatMul Max MaxPool Mean Min Mish Mod Mul Neg NonMaxSuppression NonZero Not Or PRelu Pad Pow QuantizeLinear Range Reciprocal ReduceL2 ReduceMax
ReduceMean ReduceMin ReduceProd ReduceSum Relu Reshape Resize Round ScatterElements ScatterND Selu Shape Sigmoid Sign Sin Size Slice Softmax Softplus
SpaceToDepth Split Sqrt Squeeze Sub Sum Tanh Tile TopK Transpose Trilu Unsqueeze Upsample Where Xor
""".split())
OTHER_TASKS = {"segment": i18n.source_text(i18n.Msg("onnx.task.segment")), "pose": i18n.source_text(i18n.Msg("onnx.task.pose")),     # task → its name (the keys are what is matched)
               "obb": i18n.source_text(i18n.Msg("onnx.task.obb")), "classify": i18n.source_text(i18n.Msg("onnx.task.classify"))}
META_KEYS = frozenset(("names", "task", "imgsz", "end2end", "license", "author", "description", "version", "date", "stride"))


class OnnxError(Exception):
    def __init__(self, code: str, message, details: dict | None = None):
        self.msg, message = i18n.split(message)                    # text, or an ID with values (i18n.Msg)
        super().__init__(message)
        self.code, self.message, self.details = code, message, details or {}


def _clean(s, n: int = 80) -> str:
    """Text set by the file, in a form fit for screens · records: control characters · direction-changing characters · line-breaking characters become spaces, on one line, up to n characters"""
    import unicodedata
    t = "".join(" " if unicodedata.category(ch) in ("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp") else ch for ch in str(s)[: n * 4 + 64])
    return re.sub(r"\s+", " ", t).strip()[:n]


def parse_names(raw) -> list | None:
    """Class names written in the file (text in Python dict · list form) → a list of names in index order. None if unreadable. The text is read only as a value (never executed)."""
    if not isinstance(raw, str) or not raw.strip() or len(raw) > 400000:
        return None
    try:
        v = ast.literal_eval(raw.strip())
    except (ValueError, SyntaxError, MemoryError, RecursionError):
        try:
            v = json.loads(raw)
        except ValueError:
            return None
    if isinstance(v, dict):
        try:
            items = sorted(((int(k), x) for k, x in v.items()), key=lambda kv: kv[0])
        except (TypeError, ValueError):
            return None
        if [k for k, _ in items] != list(range(len(items))):
            return None
        v = [x for _, x in items]
    if not isinstance(v, (list, tuple)) or not v or len(v) > MAX_CLASSES or not all(isinstance(x, (str, int, float)) for x in v):
        return None
    return unique_names([_clean(x) for x in v])


def unique_names(names: list) -> list:
    """If cleaned names end up empty or equal (names differing only in invisible characters · names cut at 80 characters), tell them apart by appending numbers —
    the class mapping (label_map) is written by name, so two classes must not share one name"""
    out, seen = [], set()
    for i, n in enumerate(names):
        n = n or f"class_{i}"
        if n in seen:
            n = f"{n[:70]}#{i}"
        seen.add(n)
        out.append(n)
    return out


def _side(v) -> int | None:
    try:
        v = int(v)
    except (TypeError, ValueError):
        return None
    return v if 32 <= v <= MAX_SIDE else None


def _meta_imgsz(raw) -> tuple | None:
    """Input size written in the file ('[640, 640]' · '640') → (height, width)"""
    if not isinstance(raw, str) or len(raw) > 64:
        return None
    nums = re.findall(r"\d+", raw)
    if len(nums) == 1:
        s = _side(nums[0])
        return (s, s) if s else None
    if len(nums) == 2:
        h, w = _side(nums[0]), _side(nums[1])
        return (h, w) if h and w else None
    return None


def read_proto(path: Path) -> dict:
    """Read the file as data only, before loading it into the runtime → inputs · outputs · written info. OnnxError for files that are not accepted.
    External data is not followed (load_external_data=False) — if there is any such data at all, the file is rejected."""
    path = Path(path)
    try:
        size = path.stat().st_size
    except OSError as e:
        raise OnnxError("model_not_found", i18n.Msg("onnx.file_unreadable")) from e
    if path.suffix.lower() != ".onnx":
        raise OnnxError("format_not_supported", i18n.Msg("onnx.only_onnx"))
    if size <= 0 or size > MAX_BYTES:
        raise OnnxError("model_too_large", i18n.Msg("onnx.size_out_of_range", max_mb=f"{MAX_BYTES // 2 ** 20}"), {"bytes": size})
    try:
        import onnx
        from onnx import AttributeProto, TensorProto
        m = onnx.load(str(path), load_external_data=False)
    except Exception as e:                                              # noqa: BLE001 — broken file · another format
        raise OnnxError("onnx_unreadable", i18n.source_clip(i18n.Msg("onnx.unreadable", error=type(e).__name__[:200]), 200)) from e
    g = m.graph
    if len(m.functions):
        raise OnnxError("onnx_not_allowed", i18n.Msg("onnx.local_functions"))
    domains = sorted({(o.domain or "") for o in m.opset_import} - {"", "ai.onnx"})
    if domains:
        raise OnnxError("onnx_not_allowed", i18n.Msg("onnx.nonstandard_domains", domains=", ".join(_clean(d, 40) for d in domains[:4])), {"domains": [_clean(d, 80) for d in domains[:8]]})
    if len(g.node) > MAX_NODES:
        raise OnnxError("onnx_not_allowed", i18n.Msg("onnx.too_many_nodes", count=str(len(g.node)), max=str(MAX_NODES)))
    if len(g.sparse_initializer):
        raise OnnxError("onnx_not_allowed", i18n.Msg("onnx.sparse"))

    def external(t) -> bool:
        return t.data_location == TensorProto.EXTERNAL or len(t.external_data) > 0

    if any(external(t) for t in g.initializer):
        raise OnnxError("onnx_external_data", i18n.Msg("onnx.external_data"))
    bad = []
    for n in g.node:
        if (n.domain or "") not in ("", "ai.onnx") or n.op_type not in ALLOWED_OPS:
            bad.append(_clean((n.domain + ":" if n.domain else "") + n.op_type, 60))
        for a in n.attribute:
            if a.type in (AttributeProto.GRAPH, AttributeProto.GRAPHS) or a.HasField("g") or len(a.graphs):
                raise OnnxError("onnx_not_allowed", i18n.Msg("onnx.subgraph", op=str(_clean(n.op_type, 40))))
            if a.type in (AttributeProto.SPARSE_TENSOR, AttributeProto.SPARSE_TENSORS) or a.HasField("sparse_tensor") or len(a.sparse_tensors):
                raise OnnxError("onnx_not_allowed", i18n.Msg("onnx.sparse"))
            if (a.HasField("t") and external(a.t)) or any(external(t) for t in a.tensors):
                raise OnnxError("onnx_external_data", i18n.Msg("onnx.external_data"))
    if bad:
        uniq = sorted(set(bad))
        raise OnnxError("onnx_not_allowed", i18n.Msg("onnx.ops_not_allowed_more", ops=", ".join(uniq[:6]), more=str(len(uniq) - 6)) if len(uniq) > 6
                        else i18n.Msg("onnx.ops_not_allowed", ops=", ".join(uniq[:6])),
                        {"ops": uniq[:30]})
    init = {t.name for t in g.initializer}
    ins = [i for i in g.input if i.name not in init]
    if len(ins) != 1:
        raise OnnxError("format_not_supported", i18n.Msg("onnx.input_count", count=str(len(ins))))
    tt = ins[0].type.tensor_type
    dtype = {TensorProto.FLOAT: "float32", TensorProto.FLOAT16: "float16"}.get(tt.elem_type)
    dims = [(d.dim_value if d.HasField("dim_value") else None) for d in tt.shape.dim]
    if dtype is None or len(dims) != 4:
        raise OnnxError("format_not_supported", i18n.Msg("onnx.input_shape"))
    if dims[1] != 3:
        raise OnnxError("format_not_supported", i18n.Msg("onnx.input_channels"))
    if dims[0] not in (None, 0, 1):
        raise OnnxError("format_not_supported", i18n.Msg("onnx.batch", count=str(dims[0])))
    if not len(g.output):
        raise OnnxError("format_not_supported", i18n.Msg("onnx.no_output"))
    meta, licenses, lic_cut = {}, [], False
    for k, p in enumerate(m.metadata_props):                           # read only known fields — at whatever position they are written (so a license cannot be hidden further back)
        key = p.key.strip().lower() if isinstance(p.key, str) and len(p.key) <= 64 else ""
        if key in ("license", "licence"):                              # collect all license notices — so a later one does not override an earlier one and none can hide behind long whitespace
            v = re.sub(r"\s+", " ", p.value[:LICENSE_CHARS * 2]).strip()
            lic_cut = lic_cut or len(p.value) > LICENSE_CHARS * 2 or len(licenses) >= 64
            if v and len(licenses) < 64 and v not in licenses:
                licenses.append(v)
        elif k < 100000 and key in META_KEYS and len(p.value) <= 400000:
            meta.setdefault(key, p.value)
    full = " | ".join(licenses)
    lic_cut = lic_cut or len(full) > LICENSE_CHARS
    if licenses:
        meta["license"] = full
    task = _clean(meta.get("task", ""), 20).lower()
    if task in OTHER_TASKS:
        raise OnnxError("format_not_supported", i18n.Msg("onnx.other_task", task=i18n.Msg(f"onnx.task.{task}")), {"task": task})
    hw = (_side(dims[2]), _side(dims[3]))
    fixed = bool(hw[0] and hw[1])
    if not fixed:
        if dims[2] or dims[3]:
            raise OnnxError("format_not_supported", i18n.Msg("onnx.input_size", h=str(dims[2]), w=str(dims[3]), max_side=str(MAX_SIDE)))
        hw = _meta_imgsz(meta.get("imgsz")) or (DEFAULT_SIDE, DEFAULT_SIDE)
    e2e = {"true": True, "false": False}.get(_clean(meta.get("end2end", ""), 8).lower())
    return {"bytes": size, "input": {"name": _clean(ins[0].name, 200), "dtype": dtype, "fixed_size": fixed}, "imgsz": [int(hw[0]), int(hw[1])],
            "outputs": len(g.output), "names": parse_names(meta.get("names")), "task": task or None, "end2end": e2e,
            "opset": max((o.version for o in m.opset_import if (o.domain or "") in ("", "ai.onnx")), default=None), "nodes": len(g.node),
            "producer": _clean(f"{m.producer_name} {m.producer_version}", 60) or None,
            # license_full: the text used to judge the license (all of it — license_cut if truncated). meta.license is the text shown (200 characters)
            "license_full": (_clean(full, LICENSE_CHARS) or None), "license_cut": bool(lic_cut or (licenses and _clean(full, LICENSE_CHARS) != full)),
            "meta": {k: _clean(meta[k], 200) for k in ("license", "author", "description", "version", "date", "stride") if meta.get(k)}}


KO = langdata.load("ko", "onnx_det")["texts"]   # Korean texts kept verbatim


def layout_of(shape, nc: int | None, e2e_hint: bool | None) -> dict:
    """Output shape → layout. Some layouts cannot be told apart without nc (the class count) — then OnnxError(labels_required), reporting the possible class counts."""
    if len(shape) != 3 or shape[0] != 1 or min(shape[1:]) < 1:
        raise OnnxError("format_not_supported", i18n.Msg("onnx.output_shape", shape="×".join(str(s) for s in shape)), {"output_shape": list(shape)})
    _, a, b = shape
    if b == 6 and a <= E2E_MAX_ROWS and e2e_hint is not False:
        return {"kind": "e2e", "channels_first": False, "rows": int(a)}
    cf = a < b                                                          # (1, channels, anchors) — usually there are fewer channels
    if nc is not None and (a in (4 + nc, 5 + nc)) != (b in (4 + nc, 5 + nc)):
        cf = a in (4 + nc, 5 + nc)                                      # with many classes and a small input, channels outnumber anchors — the side matching the class count is the channel axis
    ch, rows = (a, b) if cf else (b, a)
    if nc is None:
        cands = [c for c in (ch - 4, ch - 5) if c >= 1]
        raise OnnxError("labels_required", i18n.Msg("onnx.labels_required_counts", counts=i18n.forms(KO["or"].join(str(c) for c in cands), " or ".join(str(c) for c in cands))),
                        {"class_count_candidates": cands, "output_shape": list(shape)})
    if ch == 4 + nc:
        return {"kind": "raw", "channels_first": cf, "rows": int(rows)}
    if ch == 5 + nc:
        return {"kind": "obj", "channels_first": cf, "rows": int(rows)}
    if b == 6 and a <= E2E_MAX_ROWS:
        return {"kind": "e2e", "channels_first": False, "rows": int(a)}
    raise OnnxError("format_not_supported", i18n.Msg("onnx.output_shape_for_classes", shape="×".join(str(s) for s in shape), nc=str(nc)),
                    {"output_shape": list(shape), "classes": nc})


PROVIDERS = ("CUDAExecutionProvider", "CPUExecutionProvider")          # order of preference — the first one available in the onnxruntime of this PC


@functools.lru_cache(maxsize=1)
def execution() -> dict:
    """Expected device for running ONNX models — the one _session would pick among the execution providers of the onnxruntime on this PC. Does not read the model (provider list only).
    The device actually used is in the node stats of the run (device) — the runtime may fall back to CPU on the spot. If onnxruntime is unavailable, device is None."""
    try:
        import onnxruntime as ort
        have = ort.get_available_providers()
    except Exception:                                                    # noqa: BLE001 — not installed or broken
        return {"device": None, "provider": None, "basis": "unavailable"}
    use = next((p for p in PROVIDERS if p in have), "CPUExecutionProvider")
    return {"device": "cuda" if use == "CUDAExecutionProvider" else "cpu", "provider": use, "basis": "expected"}


def _session(path: str, providers=None):
    import onnxruntime as ort
    opt = ort.SessionOptions()
    opt.log_severity_level = 3
    opt.add_session_config_entry("session.load_model_format", "ONNX")      # do not load it as the runtime-specific format (.ort) — only in the format that was checked
    have = ort.get_available_providers()
    use = [p for p in (providers or PROVIDERS) if p in have] or ["CPUExecutionProvider"]
    return ort.InferenceSession(str(path), opt, providers=use)


def letterbox(img, h: int, w: int):
    """Fit into (h, w) keeping the aspect ratio and fill the remaining area → (image, scale, left padding, top padding)"""
    import cv2
    import numpy as np
    ih, iw = img.shape[:2]
    r = min(h / ih, w / iw)
    nh, nw = max(1, int(round(ih * r))), max(1, int(round(iw * r)))
    out = np.full((h, w, 3), PAD, np.uint8)
    top, left = (h - nh) // 2, (w - nw) // 2
    out[top:top + nh, left:left + nw] = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_LINEAR)
    return out, r, left, top


def nms(boxes, scores, iou: float = NMS_IOU, limit: int = MAX_DET) -> list:
    """Remove overlapping boxes — pick one at a time by highest score and drop those overlapping it by more than iou. boxes: (n, 4) top-left · bottom-right"""
    import numpy as np
    order = np.argsort(-scores, kind="stable")
    area = np.clip(boxes[:, 2] - boxes[:, 0], 0, None) * np.clip(boxes[:, 3] - boxes[:, 1], 0, None)
    keep = []
    while order.size and len(keep) < limit:
        i = int(order[0])
        keep.append(i)
        rest = order[1:]
        if not rest.size:
            break
        iw = np.clip(np.minimum(boxes[i, 2], boxes[rest, 2]) - np.maximum(boxes[i, 0], boxes[rest, 0]), 0, None)
        ih = np.clip(np.minimum(boxes[i, 3], boxes[rest, 3]) - np.maximum(boxes[i, 1], boxes[rest, 1]), 0, None)
        inter = iw * ih
        order = rest[inter <= iou * (area[i] + area[rest] - inter + 1e-9)]
    return keep


def decode(out, lay: dict, nc: int, smin: float):
    """One runtime output → (boxes (n,4) top-left · bottom-right in input image coordinates, scores (n,), class indices (n,)). Those with a score below smin are dropped."""
    import numpy as np
    o = np.asarray(out, np.float32)
    o = o.reshape(o.shape[-2], o.shape[-1])
    if lay["kind"] == "e2e":
        sc, cls = o[:, 4], o[:, 5]
        ok = np.isfinite(o).all(1) & (sc >= smin) & (cls >= 0) & (cls < nc) & (np.abs(cls - np.round(cls)) < 1e-3)
        o = o[ok]
        return o[:, :4].copy(), o[:, 4].copy(), np.round(o[:, 5]).astype(np.int64)
    p = o.T if lay["channels_first"] else o                             # (anchors, channels)
    if lay["kind"] == "obj":
        cs = p[:, 5:5 + nc] * p[:, 4:5]
    else:
        cs = p[:, 4:4 + nc]
    cls = cs.argmax(1)
    sc = cs[np.arange(len(cs)), cls]
    ok = np.isfinite(p[:, :4]).all(1) & np.isfinite(sc) & (sc >= smin)
    p, sc, cls = p[ok], sc[ok], cls[ok]
    if len(sc) > PRE_NMS:
        top = np.argsort(-sc, kind="stable")[:PRE_NMS]
        p, sc, cls = p[top], sc[top], cls[top]
    x, y, w, h = p[:, 0], p[:, 1], p[:, 2], p[:, 3]
    boxes = np.stack([x - w / 2, y - h / 2, x + w / 2, y + h / 2], 1)
    if not len(boxes):
        return boxes, sc, cls
    span = float(np.abs(boxes).max()) + 1.0                             # deduplicate per class — offset boxes by their class index and do it in one pass
    keep = nms(boxes + (cls[:, None] * span), sc, limit=PRE_NMS)        # the caller decides how many to return (after dropping boxes that fall outside the image)
    return boxes[keep], sc[keep], cls[keep]


class Detector:
    """Runs a file that passed the checks and was registered. info = what was recorded at registration (layout · imgsz · names · input)."""

    def __init__(self, path: str, info: dict, providers=None):
        import numpy as np
        self.np = np
        self.sess = _session(path, providers)
        self.inp = self.sess.get_inputs()[0]
        self.h, self.w = int(info["imgsz"][0]), int(info["imgsz"][1])
        self.dtype = np.float16 if "float16" in (self.inp.type or "") else np.float32
        self.lay, self.names = dict(info["layout"]), list(info["names"])
        self.nc = len(self.names)
        self.dev = "cuda" if "CUDAExecutionProvider" in self.sess.get_providers() else "cpu"

    def raw(self, img):
        """One BGR image → (first output, scale, left padding, top padding)"""
        import cv2
        lb, r, left, top = letterbox(img, self.h, self.w)
        x = (cv2.cvtColor(lb, cv2.COLOR_BGR2RGB).astype(self.np.float32) / 255.0).transpose(2, 0, 1)[None].astype(self.dtype)
        return self.sess.run(None, {self.inp.name: x})[0], r, left, top

    def detect(self, img, smin: float) -> list:
        """→ [(score, class index, [x1, y1, x2, y2])] in original image coordinates, highest score first"""
        ih, iw = img.shape[:2]
        out, r, left, top = self.raw(img)
        if out.ndim != 3 or out.shape[0] != 1 or (out.shape[1] if self.lay["kind"] == "e2e" or not self.lay["channels_first"] else out.shape[2]) < 1:
            raise OnnxError("model_output_changed", i18n.Msg("run.fail.model_output_changed"))
        boxes, sc, cls = decode(out, self.lay, self.nc, float(smin))
        res = []
        for b, s, c in zip(boxes.tolist(), sc.tolist(), cls.tolist()):
            x1, y1 = max(0, int(round((b[0] - left) / r))), max(0, int(round((b[1] - top) / r)))
            x2, y2 = min(iw, int(round((b[2] - left) / r))), min(ih, int(round((b[3] - top) / r)))
            if x2 > x1 and y2 > y1:
                res.append((float(s), int(c), [x1, y1, x2, y2]))
        return sorted(res, key=lambda t: -t[0])[:MAX_DET]


def describe(path: str, labels: list | None = None) -> dict:
    """Within one process: read as data (read_proto) → load into the runtime and run a blank image once → determine the output layout. OnnxError for files that are not accepted.
    The server does not call this function directly but via check_file in a child process."""
    import numpy as np
    info = read_proto(Path(path))
    names = info["names"]
    if labels is not None:
        given = [_clean(x) for x in labels] if isinstance(labels, (list, tuple)) else None
        if not given or len(given) > MAX_CLASSES or not all(given) or len(set(given)) != len(given):
            raise OnnxError("bad_request", i18n.Msg("onnx.labels_invalid"))
        if names is not None and len(names) != len(given):
            raise OnnxError("bad_request", i18n.Msg("onnx.labels_count", given=str(len(given)), names=str(len(names))), {"labels": names[:50]})
        names, info["names_from"] = given, "user"
    elif names is not None:
        info["names_from"] = "file"
    try:
        sess = _session(path, ("CPUExecutionProvider",))
        inp = sess.get_inputs()[0]
        h, w = info["imgsz"]
        x = np.full((1, 3, h, w), PAD / 255.0, np.float16 if info["input"]["dtype"] == "float16" else np.float32)
        outs = sess.run(None, {inp.name: x})
    except Exception as e:                                              # noqa: BLE001
        raise OnnxError("onnx_run_failed", i18n.source_clip(i18n.Msg("onnx.run_failed", error=f"{type(e).__name__}: {e}"[:300]), 300)) from e
    o = np.asarray(outs[0])
    shape = tuple(int(s) for s in o.shape)
    if len(shape) != 3 or shape[0] != 1 or min(shape[1:]) < 1:
        raise OnnxError("format_not_supported", i18n.Msg("onnx.output_shape", shape="×".join(str(s) for s in shape)), {"output_shape": list(shape)})
    o = o.astype(np.float32).reshape(shape[1], shape[2])
    if not np.isfinite(o).all():
        raise OnnxError("format_not_supported", i18n.Msg("onnx.non_finite"))
    a, b = shape[1], shape[2]
    hint = info["end2end"]

    def unit_coords(kind: str, cf: bool) -> float | None:
        """For a file whose coordinates are not in input image pixels, their max value, otherwise None. Raw output has a box at every anchor, so the center coordinates must spread over the whole input;
        for already-deduplicated output, the coordinates of rows with a score are checked (without such rows it cannot be known — pass)."""
        if kind == "e2e":
            live = o[o[:, 4] > 0.001]
            top = float(live[:, :4].max()) if len(live) else None
            return top if top is not None and top <= COORD_MIN else None
        p_ = o.T if cf else o
        top = float(p_[:, :2].max())
        return top if top < COORD_SPAN * max(h, w) else None

    if names is None:                                                   # before asking for names — if the file would be rejected even with names, say why first
        e2e_like = b == 6 and a <= E2E_MAX_ROWS and hint is not False
        top = unit_coords("e2e", False) if e2e_like else unit_coords("raw", a < b)
        if top is not None:
            raise OnnxError("format_not_supported", i18n.Msg("onnx.unit_coords"), {"center_max": round(top, 4)})
        cands = [] if e2e_like else [c for c in dict.fromkeys((min(a, b) - 4, min(a, b) - 5, max(a, b) - 4, max(a, b) - 5)) if 1 <= c <= MAX_CLASSES]
        raise OnnxError("labels_required", i18n.Msg("onnx.labels_required_counts", counts=i18n.forms(KO["or"].join(str(c) for c in cands[:2]), " or ".join(str(c) for c in cands[:2])))
                        if cands else i18n.Msg("onnx.labels_required"),
                        {"class_count_candidates": cands[:4], "output_shape": list(shape)})
    nc = len(names)
    lay = layout_of(shape, nc, hint)
    if lay["kind"] == "e2e" and hint is None and 6 in (4 + nc, 5 + nc) and not np.array_equal(o[:, 5], np.round(o[:, 5])):
        # for models with one or two classes, the output 'before deduplication' also has 6 columns — the shape alone cannot tell. For already-deduplicated output the sixth column is the class index (an integer),
        # so non-integer values mean it is a score: read it as output from before deduplication
        lay = layout_of(shape, nc, False)

    def score_block(lay_: dict):
        if lay_["kind"] == "e2e":
            return o[:, 4]
        p_ = o.T if lay_["channels_first"] else o
        return p_[:, 4:]                                                # the obj layout has both objectness and class scores

    def in_unit(x) -> bool:
        return not x.size or (float(x.min()) >= -0.001 and float(x.max()) <= 1.001)

    if lay["kind"] != "e2e" and a == b and not in_unit(score_block(lay)):       # channel count equals anchor count — the shape cannot tell the orientation. Pick the side whose scores are in 0~1
        other = {**lay, "channels_first": not lay["channels_first"]}
        if in_unit(score_block(other)):
            lay = other
    if lay["kind"] == "e2e":
        live = o[o[:, 4] > 0.001]
        if len(live) and (live[:, 5].min() < -0.001 or live[:, 5].max() > nc - 1 + 0.001):
            raise OnnxError("format_not_supported", i18n.Msg("onnx.class_index_range", nc=str(nc)))
    scores = score_block(lay)
    top = unit_coords(lay["kind"], lay["channels_first"])
    if top is not None:
        raise OnnxError("format_not_supported", i18n.Msg("onnx.unit_coords"), {"center_max": round(top, 4)})
    if not in_unit(scores):
        raise OnnxError("format_not_supported", i18n.Msg("onnx.score_range"),
                        {"score_range": [round(float(scores.min()), 4), round(float(scores.max()), 4)]})
    info.update(layout=lay, names=names, output_shape=[int(s) for s in np.asarray(outs[0]).shape])
    return info


def _child_limits():
    """Child process: dies along with the parent and gets a CPU time cap (Linux). Does nothing on other OSes."""
    try:
        import ctypes
        import resource
        import signal
        ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, signal.SIGKILL)       # PR_SET_PDEATHSIG
        resource.setrlimit(resource.RLIMIT_CPU, (CHECK_TIMEOUT_S * 4, CHECK_TIMEOUT_S * 4))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        resource.setrlimit(resource.RLIMIT_AS, (CHECK_MEMORY, CHECK_MEMORY))    # even a file of a few hundred bytes can be made to grab any amount of memory — make it fail here
    except Exception:                                                   # noqa: BLE001
        pass


def check_file(path: str, labels: list | None = None, timeout: float = CHECK_TIMEOUT_S) -> dict:
    """Runs describe in a child process — the server survives even if the runtime dies while reading the file (a parser bug). OnnxError for files that are not accepted."""
    root = str(Path(__file__).resolve().parents[1])
    env = {**os.environ, "PYTHONPATH": root + os.pathsep + os.environ.get("PYTHONPATH", ""), "OMP_NUM_THREADS": "2"}
    try:
        proc = subprocess.run([sys.executable, "-m", "tasks.onnx_det", str(path)], input=json.dumps({"labels": labels}), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout, env=env, cwd=root, preexec_fn=_child_limits if os.name == "posix" else None)
    except subprocess.TimeoutExpired as e:
        raise OnnxError("onnx_check_failed", i18n.Msg("onnx.check_timeout", seconds=str(int(timeout)))) from e
    try:
        res = json.loads(proc.stdout.strip().splitlines()[-1]) if proc.stdout.strip() else None
    except ValueError:
        res = None
    if not isinstance(res, dict) or "ok" not in res:
        raise OnnxError("onnx_check_failed", i18n.Msg("onnx.check_no_result", code=str(proc.returncode)),
                        {"returncode": proc.returncode})
    if not res["ok"]:
        m = i18n.stored(res.get("msg"))                                 # ID and values of the sentence the child produced — once restored, they resolve in the requested language in responses (the source text is the same)
        if m is not None and (not i18n.filled(m) or not i18n.source_text(m).strip()):   # the ID is known but values are missing (a child of another version) · it resolves to empty text — use the text the child wrote.
            m = None                                                    # with all values present, resolve with the sentence files of this process (even if the child could not read the sentence files and its text is wrong)
        if m is None and not res.get("message"):
            m = i18n.Msg("onnx.check_failed")
        raise OnnxError(str(res.get("code") or "onnx_check_failed"), i18n.source_clip(m, 600) if m is not None else str(res.get("message"))[:600],
                        res.get("details") if isinstance(res.get("details"), dict) else None)
    return res["info"]


if __name__ == "__main__":                                              # child of check_file: {"labels": [...]} on standard input, the result JSON on the last line of standard output
    try:
        req = json.loads(sys.stdin.read() or "{}")
        print(json.dumps({"ok": True, "info": describe(sys.argv[1], req.get("labels"))}))        # write ASCII only — so text set by the file cannot break lines
    except OnnxError as err:
        print(json.dumps({"ok": False, "code": err.code, "message": err.message, "details": err.details, **({"msg": err.msg.as_dict()} if err.msg else {})}))
    except Exception as err:                                            # noqa: BLE001
        m = i18n.source_clip(i18n.Msg("onnx.check_error", error=f"{type(err).__name__}: {err}"[:300]), 300)
        print(json.dumps({"ok": False, "code": "onnx_check_failed", "message": i18n.source_text(m), "msg": m.as_dict()}))
