"""
CLIP zero-shot attribute matcher (Jetson, TensorRT)

The general attribute layer (the second layer of the layered CV chain). Takes the bboxes from the first layer (person detection),
crops per region (full body/upper body/head) → CLIP image embedding (TRT) → cosine similarity with the query text embeddings
→ attribute label probabilities. The text encoder is not on the edge; query embeddings are
made on the PC (orchestrator) with make_query.py and deployed as an npz.

Engine: clip_*_img_fp16.engine (input 1x3x224x224 float32, output 1x512 L2-normalized)
Preprocessing is identical to HF CLIPImageProcessor: resize the short side to 224 → center 224 crop → normalize
"""
import json
import pathlib
import os

import cv2
import numpy as np
import texts

CLIP_MEAN = np.array([0.48145466, 0.4578275, 0.40821073], dtype=np.float32)
CLIP_STD  = np.array([0.26862954, 0.26130258, 0.27577711], dtype=np.float32)
CLIP_SIZE = 224

# regions inside the bbox looked at per attribute (heuristic settled in PC validation)
REGION_FRAC = {"full": 1.0, "upper": 0.55, "head": 0.35}
TOP_CUT_FRAC = 0.01     # if the top of the box touches the top edge of the frame (1% of the height), the head is out of frame — no head-region judgment (otherwise torsos with the head cut off gave false positives)   # former default (for people). Per-target values come from the domain snapshot


class _TrtRunner:
    """Runner for a single-input/single-output TRT engine (shares the CUDA context with rtdetr_detector)"""

    def __init__(self, engine_path: str):
        # TRT/pycuda are imported only here — on the PC, only the preprocessing/matching logic is tested via an injected runner
        import pycuda.driver as cuda
        import tensorrt as trt
        from rtdetr_detector import _ensure_cuda_ctx, _load_plugins, load_engine, TRT_LOGGER
        self._cuda, self._trt = cuda, trt
        self._ctx = _ensure_cuda_ctx()
        _load_plugins()
        self.engine = load_engine(trt.Runtime(TRT_LOGGER), engine_path)
        self.context = self.engine.create_execution_context()
        self.stream = cuda.Stream()
        self.in_name = self.out_name = None
        self.max_batch = 1
        for i in range(self.engine.num_io_tensors):
            name = self.engine.get_tensor_name(i)
            shape = tuple(self.engine.get_tensor_shape(name))
            if shape and shape[0] == -1:                       # dynamic-batch engine — allocate buffers for the profile maximum
                if self.engine.get_tensor_mode(name) == trt.TensorIOMode.INPUT:
                    self.max_batch = int(self.engine.get_tensor_profile_shape(name, 0)[2][0])
                shape = (self.max_batch, *shape[1:])
            dtype = trt.nptype(self.engine.get_tensor_dtype(name))
            host = cuda.pagelocked_empty(int(np.prod(shape)), dtype)
            dev = cuda.mem_alloc(host.nbytes)
            self.context.set_tensor_address(name, int(dev))
            if self.engine.get_tensor_mode(name) == trt.TensorIOMode.INPUT:
                self.in_name, self.h_in, self.d_in, self.in_shape = name, host, dev, shape
                self.in_dtype = dtype
            else:
                self.out_name, self.h_out, self.d_out, self.out_shape = name, host, dev, shape
        self.dynamic = self.max_batch > 1
        self._cur_batch = None
        # uint8 NHWC engine (export_clip --u8): normalization · NCHW conversion are inside the graph — the caller passes only resized uint8 RGB crops
        self.u8 = np.dtype(self.in_dtype) == np.uint8 and len(self.in_shape) == 4 and self.in_shape[-1] == 3
        self.size = int(self.in_shape[1] if self.u8 else self.in_shape[-1])

    def run(self, blob: np.ndarray) -> np.ndarray:
        """blob [n,3,H,W] → [n,D]. Dynamic-batch engines take n ≤ max_batch (the caller splits anything beyond), static engines n=1."""
        cuda = self._cuda
        n = int(blob.shape[0])
        if n > self.max_batch:
            return np.concatenate([self.run(blob[i:i + self.max_batch]) for i in range(0, n, self.max_batch)])
        self._ctx.push()
        try:
            if self.dynamic and self._cur_batch != n:
                self.context.set_input_shape(self.in_name, (n, *self.in_shape[1:]))
                self._cur_batch = n
            flat = blob.ravel()
            self.h_in[:flat.size] = flat
            cuda.memcpy_htod_async(self.d_in, self.h_in, self.stream)
            self.context.execute_async_v3(self.stream.handle)
            cuda.memcpy_dtoh_async(self.h_out, self.d_out, self.stream)
            self.stream.synchronize()
            out_n = n if self.dynamic else self.out_shape[0]
            per = int(np.prod(self.out_shape[1:]))
            return self.h_out[:out_n * per].reshape(out_n, *self.out_shape[1:]).copy()
        finally:
            self._ctx.pop()


INTERP = {"cubic": cv2.INTER_CUBIC, "linear": cv2.INTER_LINEAR, "area": cv2.INTER_AREA}
RESIZE_INTERP = INTERP.get(os.environ.get("EFANTAS_CLIP_INTERP", "cubic"), cv2.INTER_CUBIC)   # bicubic = same as the HF processor


def resize_crop(img_bgr: np.ndarray, size: int = CLIP_SIZE) -> np.ndarray:
    """Resize the short side to size → center crop → RGB uint8 HWC (uint8 engine input; the float path only adds normalization after this)"""
    h, w = img_bgr.shape[:2]
    scale = size / min(h, w)
    nh, nw = max(size, round(h * scale)), max(size, round(w * scale))
    img = cv2.resize(img_bgr, (nw, nh), interpolation=RESIZE_INTERP)
    y0, x0 = (nh - size) // 2, (nw - size) // 2
    return cv2.cvtColor(img[y0:y0 + size, x0:x0 + size], cv2.COLOR_BGR2RGB)


def preprocess(img_bgr: np.ndarray, u8: bool = False, size: int = CLIP_SIZE) -> np.ndarray:
    """Equivalent to HF CLIPImageProcessor. u8=False: normalize → NCHW float32 [1,3,S,S]. u8=True: uint8 RGB [1,S,S,3] (normalization inside the engine)"""
    img = resize_crop(img_bgr, size)
    if u8:
        return np.ascontiguousarray(img[np.newaxis])
    img = (img.astype(np.float32) / 255.0 - CLIP_MEAN) / CLIP_STD
    return np.ascontiguousarray(img.transpose(2, 0, 1)[np.newaxis])


class ClipMatcher:
    def __init__(self, engine_path: str | None, query_npz: str, runner=None, prefix: str = ""):
        # runner: an object providing .run(blob[1,3,224,224]) -> [1,D] (injected for tests)
        # prefix: additional attribute layers in the chain read '<slug>__<group>_emb' from the same npz (generated per model by make_query)
        self.runner = runner or _TrtRunner(engine_path)
        self.u8 = bool(getattr(self.runner, "u8", False))          # with a uint8 engine, crops are only resized before passing
        self.size = int(getattr(self.runner, "size", CLIP_SIZE))
        q = np.load(query_npz)
        self.spec = json.loads(str(q["meta"]))
        self.groups = self.spec["groups"]
        self.rule = self.spec.get("match_rule", {"min_groups": 1, "min_prob": 0.5})
        # combined query (compound): groups · rules per target type. A single query behaves the same with one type (None key)
        if self.spec.get("target_type") == "compound":
            self.groups_by_type = {t["type"]: t["groups"] for t in self.spec["targets"]}
            self.rule_by_type = {t["type"]: t["match_rule"] for t in self.spec["targets"]}
        else:
            self.groups_by_type = {None: self.groups}
            self.rule_by_type = {None: self.rule}
        # per-target crop regions — taken from the domain snapshot if there is one. Old queries without one use the global defaults (3 person regions).
        rt = self.spec.get("domain_runtime") or {}
        self.regions_by_type = {t: (v.get("regions") or {}) for t, v in (rt.get("targets") or {}).items()} or {}
        if self.spec.get("target_type") != "compound" and self.regions_by_type:
            self.regions_by_type[None] = self.regions_by_type.get(self.spec.get("target_type")) or REGION_FRAC
        missing = [g["name"] for g in self.groups if f"{prefix}{g['name']}_emb" not in q.files]
        if missing:
            raise KeyError(texts.t("clip_matcher.no_embedding", prefix=prefix, missing=missing))
        self.text_emb = {g["name"]: q[f"{prefix}{g['name']}_emb"] for g in self.groups}
        self.logit_scale = 100.0   # logit_scale.exp() ≈ 100 in CLIP training

    def embed(self, img_bgr: np.ndarray) -> np.ndarray:
        return self.runner.run(preprocess(img_bgr))[0]

    def regions_for(self, obj_type=None) -> dict:
        """Crop regions of this target type (name → height fraction). From the domain snapshot if there is one, otherwise the former global values.
        A fraction means 'full width × height from the top', not an arbitrary rectangle."""
        t = (self.regions_by_type or {}).get(obj_type)
        return t or REGION_FRAC

    def _crops(self, frame, bbox, obj_type=None):
        x1, y1, x2, y2 = [int(v) for v in bbox]
        h = max(y2 - y1, 1)
        crops = {}
        for region, frac in self.regions_for(obj_type).items():
            yb = y1 + int(h * float(frac))
            c = frame[y1:max(yb, y1 + 8), x1:max(x2, x1 + 8)]
            crops[region] = c if c.size else None
        return crops

    def _probs(self, g: dict, emb) -> np.ndarray:
        logits = (self.text_emb[g["name"]] @ emb) * self.logit_scale
        probs = np.exp(logits - logits.max())
        return probs / probs.sum()

    def _gates(self, groups: list, emb_by_region: dict) -> tuple[dict, set]:
        """Gate groups (`gate` key, not judgment groups): whether the thing to judge is visible in that region. Returns (per-gate 'visible' probability, hidden regions).
        E.g. head gate — if the head-region crop is a hand · arm · leg · ground, head attributes (hat · helmet) are not judged"""
        out, hidden = {}, set()
        for g in groups:
            gt = g.get("gate")
            if not gt or emb_by_region.get(g["region"]) is None:
                continue
            probs = self._probs(g, emb_by_region[g["region"]])
            pv = float(sum(probs[g["labels"].index(v)] for v in gt["visible"]))
            out[gt.get("kind", g["name"])] = round(pv, 3)
            if pv < float(gt.get("min_prob", 0.5)):
                hidden.add(g["region"])
        return out, hidden

    def _score(self, emb_by_region: dict, obj_type=None, hidden_regions=()) -> dict:
        groups = self.groups_by_type.get(obj_type, self.groups)
        rule = self.rule_by_type.get(obj_type, self.rule)
        gates, hidden = self._gates(groups, emb_by_region)
        if hidden_regions:
            hidden |= set(hidden_regions)
            gates = {**gates, "head_in_frame": False}
        result, hits, tp_sum, unjudged = {}, 0, 0.0, []
        for g in groups:
            region = g["region"]
            if g.get("gate"):
                continue
            if region in hidden:                              # the body part is not visible in that region → not judged (not counted as a match)
                unjudged.append(g["name"])
                continue
            if emb_by_region.get(region) is None:
                continue
            sims = self.text_emb[g["name"]] @ emb_by_region[region]
            logits = sims * self.logit_scale
            probs = np.exp(logits - logits.max()); probs /= probs.sum()
            k = int(probs.argmax())
            ti = g["labels"].index(g["target"])
            min_prob = g.get("min_prob", rule["min_prob"])                     # per-group floor (color 0.55) > spec default
            if g.get("negate"):                                                # negated condition: a match when it is 'not' the target label
                tp = 1.0 - float(probs[ti])                                    # sum of the other labels' probabilities
                hit = bool(k != ti and tp >= min_prob)
            else:
                tp = float(probs[ti])
                hit = bool(k == ti and probs[k] >= min_prob)                   # numpy.bool_ → bool
            hits += int(hit); tp_sum += tp
            result[g["name"]] = {
                "label": g["labels"][k], "prob": round(float(probs[k]), 3),
                "target": g["target"], "target_prob": round(tp, 3), "hit": hit, **({"negate": True} if g.get("negate") else {}),
            }
        n = max(len(result), 1)
        score = round(tp_sum / n, 3)
        return {"groups": result, "hits": hits,
                "matched": hits >= rule["min_groups"] and not (unjudged and not result)    # no match if the gates hid everything (object queries without groups are unchanged)
                           and (not result or score >= float(rule.get("min_score") or 0.0)),   # floor on the mean target probability set by correction (none by default)
                "score": score, **({"type": obj_type} if obj_type else {}),
                **({"gates": gates} if gates else {}), **({"unjudged": unjudged} if unjudged else {})}

    def match_many(self, frame: np.ndarray, bboxes: list, obj_types: list | None = None) -> list:
        """Gather the needed region crops of several targets and encode them in one TRT call (dynamic batch) → list of judgments per target.
        With a static (batch 1) engine the runner splits the work itself — the result is the same."""
        types = obj_types or [None] * len(bboxes)
        blobs, index = [], []            # index[i] = (bbox_i, region)
        for bi, bbox in enumerate(bboxes):
            needed = {g["region"] for g in self.groups_by_type.get(types[bi], self.groups)}
            crops = self._crops(frame, bbox, types[bi])
            for region in self.regions_for(types[bi]):
                if region in needed and crops.get(region) is not None:
                    blobs.append(preprocess(crops[region], self.u8, self.size)[0]); index.append((bi, region))
        embs = self.runner.run(np.ascontiguousarray(np.stack(blobs))) if blobs else np.zeros((0, 1), np.float32)
        per = [dict() for _ in bboxes]
        for (bi, region), e in zip(index, embs):
            per[bi][region] = e
        top_cut = [("head",) if float(b[1]) <= TOP_CUT_FRAC * frame.shape[0] else () for b in bboxes]   # boxes whose head is cut off at the top of the frame
        return [self._score(per[bi], types[bi], top_cut[bi]) for bi in range(len(bboxes))]

    def match(self, frame: np.ndarray, bbox: list, obj_type=None) -> dict:
        """Judge one target (single version of match_many)"""
        return self.match_many(frame, [bbox], [obj_type] if obj_type else None)[0]


def self_test():
    """Whether per-target crop regions come from the domain snapshot — matcher logic only, without TRT."""
    import json as _json, tempfile
    import numpy as _np
    ok = True
    def chk(name, got, want):
        nonlocal ok
        if got != want: ok = False; print(f"  FAIL {name}: {got} != {want}")
        else: print(f"  ok   {name}: {got}")
    td = pathlib.Path(tempfile.mkdtemp(prefix="clipm_"))
    def build(meta):
        arrs = {"meta": _np.array(_json.dumps(meta, ensure_ascii=False))}
        for g in meta["groups"]:
            arrs[f"{g['name']}_emb"] = _np.zeros((len(g["labels"]), 8), _np.float32)
        f = td / "q.npz"; _np.savez(f, **arrs); return str(f)

    class _R:                                   # injected runner (instead of TRT)
        size, u8 = 8, True
        def run(self, blob): return _np.zeros((len(blob), 8), _np.float32)

    groups = [{"name": "top_color", "type": "person", "region": "upper", "template": "a {}", "labels": ["white"], "target": "white"},
              {"name": "color", "type": "vehicle", "region": "full", "template": "a {} car", "labels": ["white"], "target": "white"}]
    base = {"query_id": "q", "target_type": "compound", "groups": groups,
            "targets": [{"type": "person", "groups": [groups[0]], "match_rule": {"min_groups": 1, "min_prob": 0.45}},
                        {"type": "vehicle", "groups": [groups[1]], "match_rule": {"min_groups": 1, "min_prob": 0.45}}],
            "match_rule": {"min_groups": 1, "min_prob": 0.45}}
    m = ClipMatcher(None, build(base), runner=_R())
    chk("without a snapshot, the former global values", (m.regions_for("person"), m.regions_for("vehicle")), (REGION_FRAC, REGION_FRAC))
    snap = dict(base); snap["domain_runtime"] = {
        "targets": {"person": {"regions": {"full": 1.0, "upper": 0.55, "head": 0.35}},
                    "vehicle": {"regions": {"full": 1.0}}}}
    m2 = ClipMatcher(None, build(snap), runner=_R())
    chk("a person has 3 regions", sorted(m2.regions_for("person")), ["full", "head", "upper"])
    chk("a vehicle has the full region only", sorted(m2.regions_for("vehicle")), ["full"])
    fr = _np.zeros((100, 100, 3), _np.uint8)
    chk("vehicle crops are full-region only too", sorted(k for k, v in m2._crops(fr, [0, 0, 50, 80], "vehicle").items() if v is not None), ["full"])
    chk("3 person crops", len([k for k, v in m2._crops(fr, [0, 0, 50, 80], "person").items() if v is not None]), 3)
    # a new domain may use its own region names (not tied to the global three)
    snap2 = dict(base); snap2["domain_runtime"] = {"targets": {"vehicle": {"regions": {"full": 1.0, "cab": 0.4}}}}
    m3 = ClipMatcher(None, build(snap2), runner=_R())
    chk("new region names allowed", sorted(m3.regions_for("vehicle")), ["cab", "full"])
    # head-visible gate: if the gate says 'not visible', the head groups are not judged; if visible, as usual
    class _E:                                   # give per-region embeddings directly — the dot product with the text embeddings is the logit
        pass
    hg = {"name": "headwear", "region": "head", "template": "{}", "labels": ["a helmet", "a hat", "bare head"], "target": "a helmet"}
    gate = {"name": "_head_visible", "region": "head", "template": "{}", "labels": ["head", "hand"], "target": "head",
            "gate": {"kind": "head_visible", "visible": ["head"], "min_prob": 0.5}}
    tg = {"name": "top_color", "region": "upper", "template": "{}", "labels": ["white", "black"], "target": "white"}
    meta = {"query_id": "q", "target_type": "person", "groups": [hg, tg, gate], "match_rule": {"min_groups": 1, "min_prob": 0.45}}
    m4 = ClipMatcher(None, build(meta), runner=_R())
    m4.text_emb = {"headwear": _np.eye(3, 8, dtype=_np.float32), "_head_visible": _np.eye(2, 8, dtype=_np.float32),
                   "top_color": _np.eye(2, 8, dtype=_np.float32)}
    e_head = _np.zeros(8, _np.float32); e_head[0] = 0.2                     # gate: toward head, headwear: toward helmet
    e_hand = _np.zeros(8, _np.float32); e_hand[1] = 0.2                     # gate: toward hand
    e_up = _np.zeros(8, _np.float32); e_up[0] = 0.2                         # top_color: white
    r_vis = m4._score({"head": e_head, "upper": e_up})
    chk("head visible → head group judged", (sorted(r_vis["groups"]), r_vis["matched"], r_vis["gates"]["head_visible"] > 0.5), (["headwear", "top_color"], True, True))
    r_hid = m4._score({"head": e_hand, "upper": e_up})
    chk("head not visible → head group skipped, other groups judged", (sorted(r_hid["groups"]), r_hid["unjudged"]), (["top_color"], ["headwear"]))
    meta_h = {**meta, "groups": [hg, gate]}
    m5 = ClipMatcher(None, build(meta_h), runner=_R())
    m5.text_emb = {"headwear": _np.eye(3, 8, dtype=_np.float32), "_head_visible": _np.eye(2, 8, dtype=_np.float32)}
    chk("query with only a head group + not visible → no match", m5._score({"head": e_hand})["matched"], False)
    chk("gates do not enter the judged groups·score", "_head_visible" in m5._score({"head": e_head})["groups"], False)
    m6 = ClipMatcher(None, build({"query_id": "p", "target_type": "plate", "groups": [], "match_rule": {"min_groups": 0, "min_prob": 0.45}}), runner=_R())
    chk("an object query without groups matches as before", m6._score({})["matched"], True)
    # negated condition: a match when it is 'not' a helmet (both hat · bare head)
    ng = {**hg, "negate": True}
    m7 = ClipMatcher(None, build({**meta, "groups": [ng]}), runner=_R())
    m7.text_emb = {"headwear": _np.eye(3, 8, dtype=_np.float32)}
    e_hat = _np.zeros(8, _np.float32); e_hat[1] = 0.2                        # toward 'a hat'
    chk("negation: hat → not a helmet → match", m7._score({"head": e_hat})["matched"], True)
    chk("negation: helmet → no match", m7._score({"head": e_head})["matched"], False)
    chk("negation: target_prob is the probability of not", m7._score({"head": e_hat})["groups"]["headwear"]["target_prob"] > 0.5, True)
    # if the top of the box touches the frame edge (head cut off), the head groups are not judged — even if the gate says 'visible'
    m8 = ClipMatcher(None, build(meta_h), runner=_R())
    m8.text_emb = {"headwear": _np.eye(3, 8, dtype=_np.float32), "_head_visible": _np.eye(2, 8, dtype=_np.float32)}
    frame = _np.zeros((100, 100, 3), _np.uint8)
    chk("box with the head cut off (top 0) → no match", m8.match_many(frame, [[10, 0, 50, 90]])[0]["matched"], False)
    chk("box with the head cut off → head_in_frame False recorded", m8.match_many(frame, [[10, 0, 50, 90]])[0]["gates"].get("head_in_frame"), False)
    print("self-test", "ok" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    import sys as _sys
    if "--self-test" in _sys.argv:
        raise SystemExit(self_test())
