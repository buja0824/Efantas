#!/usr/bin/env python3
"""GPU work process — runs one plan (one image) and reports on standard output in one-line JSON (1-7·2-1·2-2).

  python worker.py <job.json>

job.json: {"run_id", "plan": PlanSpec, "input": {"input_id","path","sha256"}, "evidence_dir", "detector": {...device.detector()}}
Report lines:
  {"type":"node","node_id":..,"state":"running"|"succeeded","info":{..}}
  {"type":"result","items":[Data items..],"evidence":[EvidenceRef..]}
  {"type":"error","code":..,"message":..,"retryable":bool,"node_id":..,"msg"?:{"id","params"}}   (msg: the sentence id and values of message — the server renders it in the request language)
The server (service.py) launches it as a separate process — CUDA·TensorRT problems do not take the server down, and a stop reliably ends by terminating the process.
"""
from __future__ import annotations

import json
import os
import re
import signal
import sys
import time
import unicodedata
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))                                   # deploy/pc_tools → tasks package
sys.path.insert(0, str(HERE.parent.parent / "jetson_active"))          # runner detector code (rtdetr_detector)

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from tasks import contract, i18n, langdata  # noqa: E402
from tasks.logic import UNKNOWN, evaluate_match, t_all, t_any, t_not  # noqa: E402
from tasks.planner import norm_text, topo_order  # noqa: E402,F401 — norm_text: normalization for text comparison (same rule as the plan check)

HANGUL = re.compile("[\uac00-\ud7a3]")                                 # Hangul syllables (U+AC00–U+D7A3) — a reading with them picks the Korean OCR engine
COLORS = {"true": (60, 200, 60), "false": (170, 170, 170), "unknown": (0, 165, 255)}
EVIDENCE_MAX = 200                                                    # cap on video evidence images (each target's representative scene first)
EVENTS_MAX = 2000                                                     # cap on timeline events (appear·disappear·reappear)
CUT_MAD = 35.0       # scene cut: mean brightness difference of small gray images (64×36) of neighboring samples — a street walk (camera moving) max 28, cuts in a 1920s film 39~81 (test videos)
MONO_SIGMA = 6.0     # monochrome: median color-opponent deviation (rg·yb standard deviation) — black-and-white film 1.5, color video 21~28
SELECT_IOU = 0.3     # minimum overlap for treating a selected box and a tracked target as the same thing
SPLIT_COLOR = 0.45   # if the color distribution differs from the last joined observation by more than this, treat it as another target and cut the fragment (target switch).
EX_SAME = 0.25             # example detection: overlapping a more similar box by this much (ratio of either box's area) counts as the same target — two identical characters side by side may be counted as one
                     # a busy intersection, 60 s (1941 updates): all 29 under 0.2 were different cars, 7 of 8 in 0.2~0.45 were different cars, 0.45~0.7 mixed (checked by eye)
MAX_FRAGMENTS = 2000 # cap on the fragment count (3 observation-crop JPEGs per fragment ≈ 0.1MB) — when exceeded, stop there and report a partial result


_OUT = sys.stdout
sys.stdout = sys.stderr                                                # prints from detectors etc. go to the log — standard output is for report lines only


def emit(**kw):
    if i18n.has_msg(kw):                                                # a report line a sentence (Msg) leaked into — as source text (so broken json does not end the run in internal_error)
        kw = i18n.resolve_source(kw)
    _OUT.write(json.dumps(kw, ensure_ascii=False) + "\n")
    _OUT.flush()


REASON_ITEM_MAX = 4096                                                  # cap on one verdict reason's id and values (JSON) — beyond it, that slot gets source text only


def _result_line(result: dict) -> tuple:
    """result → (the result to put in the report line, the reasons' ids and values {path: {msg, src}}). If a reason is a sentence (forms), that slot gets the source (Korean) text,
    and the ids and values go separately per path (items.i.reason · items.i.condition_results.j.reason) — no field is added to the contract document (Data).
    This process does not know the request language: the source text is the Korean of forms as-is (the same bytes even if the language files cannot be read); only the other-language side (other_side) and the source fingerprint (src) are sent.
    Changes are made on copies of the items (not in place — the same reason object hangs off several items · ports). If building the ids fails, only the source text goes out."""
    msgs = {}
    if not isinstance(result, dict):                                    # the output block did not run — fail at the report line as in the original code
        return result, msgs

    def text(m, path):
        if not isinstance(m, i18n.Msg):
            return m
        ko = i18n.source_text(m)
        try:
            if m.id == i18n.FORMS and isinstance(m.params.get("ko"), str) and isinstance(m.params.get("other"), i18n.Msg):
                d = i18n.other_side(m).as_dict()
                if len(json.dumps(d, ensure_ascii=False)) <= REASON_ITEM_MAX:
                    msgs[path] = {"msg": d, "src": i18n.text_digest(ko)}
        except Exception as e:                                          # noqa: BLE001 — the result goes out even if the ids cannot be built (that slot gets source text only)
            print(f"[worker] could not build the message ids of a reason ({path}): {type(e).__name__}: {e}", file=sys.stderr)
        return ko

    items = []
    for i, it in enumerate(result.get("items") or []):
        if isinstance(it, dict):
            it = dict(it)
            if "reason" in it:
                it["reason"] = text(it["reason"], f"items.{i}.reason")
            if isinstance(it.get("condition_results"), list):
                it["condition_results"] = [({**cr, "reason": text(cr["reason"], f"items.{i}.condition_results.{j}.reason")} if isinstance(cr, dict) and "reason" in cr else cr)
                                           for j, cr in enumerate(it["condition_results"])]
        items.append(it)
    out = {**result, "items": items}
    if i18n.has_msg(out):                                               # sentences left in other places — as source text
        out = i18n.resolve_source(out)
    return out, msgs


# run-time check for free phrases (attribute.phrase): does the target look like a person although it was not planned as being about people — compares 'person' sentences with other sentences using the same CLIP
PERSON_LOOK = ("a photo of a person", "a photo of people")
OTHER_LOOK = ("a photo of an object", "a photo of an animal", "a photo of a vehicle", "a photo of a building", "a photo of food", "a photo of a plant",
              "a photo of furniture", "a photo of a sign with text")
PERSON_LOOK_MARGIN = 0.02


def _segments_note() -> str:
    from tasks.identity import SEGMENTS_NOTE                            # description of identification segments in the video timeline (source text) — the server converts it to the request language in the response
    return SEGMENTS_NOTE


class NodeError(Exception):
    def __init__(self, code, message, retryable=False):
        self.msg, message = i18n.split(message)                        # text or id and values (i18n.Msg) — the report line carries the id and values too (this process does not know the request language)
        super().__init__(message)
        self.code, self.message, self.retryable = code, message, retryable


def _iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def _inside(a, b) -> float:
    """Fraction of box a's area that lies inside b"""
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    area = (a[2] - a[0]) * (a[3] - a[1])
    return ix * iy / area if area > 0 else 0.0


def _frame_nms(found: list, iou_thr: float = 0.5, inside_thr: float = 0.8) -> tuple[list, int]:
    """Merges overlapping boxes of the same target in one frame's [(score, label, box)] into one (the higher score). Different labels are merged too if they play the same role."""
    keep, merged = [], 0
    for sc, lb, b in sorted(found, key=lambda x: -x[0]):
        if all(_iou(b, k[2]) < iou_thr and _inside(b, k[2]) < inside_thr and _inside(k[2], b) < inside_thr for k in keep):
            keep.append((sc, lb, b))
        else:
            merged += 1
    return keep, merged


OPEN_INPUT = 960                # OWLv2 B/16 input side length (same preprocessing as the runner's owl_detector)
OPEN_MAX_DET = 50


# ── video: observation crops·linking fragments by appearance·appearance segments·majority vote ──
def _crop_arr(img, bbox, margin: float = 0.12, max_side: int = 384):
    """Observation crop (with margin, long side ≤ max_side) → (BGR array, box within the crop). Attribute verdicts·appearance comparison use this crop."""
    H, W = img.shape[:2]
    x1, y1, x2, y2 = [int(v) for v in bbox]
    mx, my = int((x2 - x1) * margin), int((y2 - y1) * margin)
    X1, Y1, X2, Y2 = max(0, x1 - mx), max(0, y1 - my), min(W, x2 + mx), min(H, y2 + my)
    c = img[Y1:Y2, X1:X2]
    s = min(1.0, max_side / max(1, max(c.shape[:2])))
    c = cv2.resize(c, (max(1, round(c.shape[1] * s)), max(1, round(c.shape[0] * s))), interpolation=cv2.INTER_AREA) if s < 1.0 else c.copy()
    return c, [int(round((x1 - X1) * s)), int(round((y1 - Y1) * s)), int(round((x2 - X1) * s)), int(round((y2 - Y1) * s))], (X1, Y1, s)


def _in_frame(b: list, frame: dict) -> list:
    """Clips a box mapped back to original frame coordinates to the frame — rounding up when mapping back from a shrunken observation crop can exceed the width · height by 1px"""
    ref = frame.get("ref") or {}
    W, H = int(ref.get("width") or 0), int(ref.get("height") or 0)
    if W <= 0 or H <= 0:
        return b
    x1, y1 = min(max(b[0], 0), W - 1), min(max(b[1], 0), H - 1)
    return [x1, y1, max(x1 + 1, min(b[2], W)), max(y1 + 1, min(b[3], H))]


def _enc(arr, q: int = 92) -> bytes:
    ok, buf = cv2.imencode(".jpg", arr, [cv2.IMWRITE_JPEG_QUALITY, q])
    return buf.tobytes() if ok else b""


def _near(a, b, gap_s: float) -> bool:
    """Are two boxes across a short gap where they could be the same target — center distance ≤ (0.75 + 0.5·gap seconds) × the earlier box's long side, area ratio 1/3~3"""
    aw, ah, bw, bh = a[2] - a[0], a[3] - a[1], b[2] - b[0], b[3] - b[1]
    if min(aw, ah, bw, bh) <= 0:
        return False
    d = (((a[0] + a[2]) - (b[0] + b[2])) ** 2 + ((a[1] + a[3]) - (b[1] + b[3])) ** 2) ** 0.5 / 2
    r = (aw * ah) / (bw * bh)
    return d <= (0.75 + 0.5 * gap_s) * max(aw, ah) and 1 / 3 <= r <= 3


def _color_hist(img, bbox, inner: float = 0.25):
    """HSV color distribution of the box center (25% margins removed) — reduces mixing with neighboring targets in crowded scenes. In black-and-white video the brightness bins separate them instead."""
    x1, y1, x2, y2 = [int(v) for v in bbox]
    w, h = x2 - x1, y2 - y1
    c = img[y1 + int(h * inner):max(y2 - int(h * inner), y1 + int(h * inner) + 2), x1 + int(w * inner):max(x2 - int(w * inner), x1 + int(w * inner) + 2)]
    if c.size == 0:
        return None
    hh = cv2.calcHist([cv2.cvtColor(c, cv2.COLOR_BGR2HSV)], [0, 1, 2], None, [12, 4, 8], [0, 180, 0, 256, 0, 256]).ravel()
    return (hh / (hh.sum() or 1.0)).astype(np.float32)


class _ReidRunner:
    """Person re-identification model (ONNX, CPU): person crop (BGR) → normalized feature. Input is RGB 256x128, 0~255 as-is — the normalization layer inside the model handles the scale
    (measured: the same with or without ImageNet normalization, and RGB channel order did better than BGR)."""

    def __init__(self, path: str, input_hw=(256, 128)):
        import onnxruntime as ort
        opt = ort.SessionOptions()
        opt.log_severity_level = 3
        self.sess = ort.InferenceSession(path, opt, providers=["CPUExecutionProvider"])
        self.inp = self.sess.get_inputs()[0]
        self.h, self.w = int(input_hw[0]), int(input_hw[1])
        self.batch = self.inp.shape[0] if isinstance(self.inp.shape[0], int) else None    # files with a fixed batch size (1) are run in chunks of that size

    def embed(self, crops: list) -> np.ndarray:
        step = self.batch or 32
        out = []
        for k in range(0, len(crops), step):
            x = np.stack([cv2.cvtColor(cv2.resize(c, (self.w, self.h), interpolation=cv2.INTER_LINEAR), cv2.COLOR_BGR2RGB).astype(np.float32).transpose(2, 0, 1)
                          for c in crops[k:k + step]])
            n = len(x)
            if self.batch and n < self.batch:
                x = np.concatenate([x, np.repeat(x[-1:], self.batch - n, 0)])
            out.append(np.asarray(self.sess.run(None, {self.inp.name: x})[0], np.float32).reshape(len(x), -1)[:n])
        return np.concatenate(out) if out else np.zeros((0, 1), np.float32)


def _link_fragments(frags: list, P: dict, cuts: list | tuple = (), mono: bool = False) -> list:
    """IoU fragments → targets (lists of fragment numbers). fragment = {"t0","t1","box0","box1","emb"(CLIP, normalized),"col"(color distribution)} — both from the sharpest observation.
    - Fragments seen at the same time are not linked (only fragments starting after the target's last end are candidates).
    - For a short gap (≤ link_short_gap_s) at a nearby place: color ≥ link_short_color·CLIP ≥ link_short_cos; otherwise (≤ link_max_gap_s): color ≥ link_long_color·CLIP ≥ link_long_cos.
    - The main criterion is the color distribution: the full CLIP feature could not separate similar dogs in a group (a dog-walk video: same dog 0.77~0.86, different dogs 0.72~0.90).
    - If any of a target's fragments matches, it is a candidate; with several candidates, attach to the target with the most similar color (greedy in time order).
    - A short gap with a scene cut (cuts) in between does not count as 'a nearby place'. Monochrome (mono) has no color evidence, so reappearances are not linked
      (1920s film: all color distributions were 0.95 or higher, so a shepherd and a collie got linked)."""
    sg, mg = float(P.get("link_short_gap_s", 3.0)), float(P.get("link_max_gap_s", 30.0))
    se, le = float(P.get("link_short_cos", 0.7)), float(P.get("link_long_cos", 0.75))
    scol, lcol = float(P.get("link_short_color", 0.65)), float(P.get("link_long_color", 0.75))
    reid = P.get("link_by") == "person_reid"                             # with person re-identification features ("emb"), link by cosine alone without looking at color (a measured threshold)
    rc, rh = float(P.get("link_reid_cos", 0.5)), float(P.get("link_reid_min_h", 0))
    small = lambda x: reid and float(x.get("emb_h") or 1e9) < rh         # features of people caught small (crop height < link_reid_min_h) are not trusted — not linked
    ids = []
    for i in sorted(range(len(frags)), key=lambda i: (frags[i]["t0"], frags[i]["t1"])):
        f = frags[i]
        best, best_c = None, -1.0
        if f.get("emb") is not None and (reid or f.get("col") is not None) and not small(f):
            for k, g in enumerate(ids):
                gap = f["t0"] - g["end"]
                if gap <= 0 or gap > mg:
                    continue
                near = gap <= sg and _near(g["box"], f["box0"], gap) and not any(g["end"] < c <= f["t0"] for c in cuts)
                if not near and mono:
                    continue
                ne, nc = (se, scol) if near else (le, lcol)
                for m in g["members"]:
                    fm = frags[m]
                    if reid:
                        e = float(np.dot(fm["emb"], f["emb"])) if fm.get("emb") is not None and not small(fm) else -1.0
                        if e >= rc and e > best_c:                           # with several candidates, the most similar target
                            best, best_c = k, e
                        continue
                    if fm.get("emb") is None or fm.get("col") is None:
                        continue
                    e, c = float(np.dot(fm["emb"], f["emb"])), float(np.sum(np.sqrt(fm["col"] * f["col"])))
                    if e >= ne and c >= nc and c > best_c:
                        best, best_c = k, c
        if best is None:
            ids.append({"members": [i], "end": f["t1"], "box": f["box1"]})
        else:
            ids[best]["members"].append(i)
            ids[best].update(end=f["t1"], box=f["box1"])
    return [g["members"] for g in ids]


def _merge_segments(spans: list, gap_s: float) -> list:
    """[(start, end, fragment number)] → appearance segments [{"start","end","frags"}]. A gap longer than gap_s starts a new segment (reappearance)."""
    out = []
    for a, b, i in sorted(spans):
        if out and a - out[-1]["end"] <= gap_s:
            out[-1]["end"] = max(out[-1]["end"], b)
            out[-1]["frags"].append(i)
        else:
            out.append({"start": a, "end": b, "frags": [i]})
    return out


def _awaiting_confirmation(preds: dict, attrs: list) -> bool:
    """Is there a target waiting for confirmation — its verdict is unknown and it has a 'needs confirmation' (free phrase) attribute.
    If there is even one such target, the count is not finished yet (count.complete = false): a number that counted unconfirmed candidates as 0 must not read like an answer.
    A target another condition already decided as 'no' gives the same result without confirming the free phrase, so it is not waited for."""
    waiting = {a["object_id"] for a in attrs or [] if a.get("reason_code") == "needs_confirmation"}
    return any((p or {}).get("value") == UNKNOWN and oid in waiting for oid, p in (preds or {}).items())


def _vote(truths: list) -> tuple:
    """Per-observation three-valued results → (majority value, observation numbers on that side, whether it was split). Only decided (true·false) observations are counted — a tie gives unknown."""
    t = [i for i, v in enumerate(truths) if v == "true"]
    f = [i for i, v in enumerate(truths) if v == "false"]
    if len(t) > len(f):
        return "true", t, bool(f)
    if len(f) > len(t):
        return "false", f, bool(t)
    return UNKNOWN, [], bool(t)


def _draw_numbered(img, bbox, object_id: str, text: str, color) -> None:
    """Box + number tag (the trailing number of the object ID, large) + a small caption. The number lets people·the LLM point at it as 'No. 3' (question-time capture)."""
    x1, y1, x2, y2 = [int(v) for v in bbox]
    H, W = img.shape[:2]
    k = max(0.6, min(W, H) / 900.0)
    cv2.rectangle(img, (x1, y1), (x2 - 1, y2 - 1), color, max(2, int(round(2 * k))))
    num = str(object_id).rsplit("_", 1)[-1]
    (tw, th), base = cv2.getTextSize(num, cv2.FONT_HERSHEY_SIMPLEX, 0.9 * k, max(2, int(round(2 * k))))
    by = y1 if y1 >= th + base + 6 else min(H - 1, y1 + th + base + 6)        # if there is no room above, inside the box
    cv2.rectangle(img, (x1, by - th - base - 6), (x1 + tw + 8, by), color, -1)
    cv2.putText(img, num, (x1 + 4, by - base - 2), cv2.FONT_HERSHEY_SIMPLEX, 0.9 * k, (0, 0, 0), max(2, int(round(2 * k))), cv2.LINE_AA)
    if text:
        cv2.putText(img, text, (x1 + tw + 12, by - base - 2), cv2.FONT_HERSHEY_SIMPLEX, 0.5 * k, color, max(1, int(round(k))), cv2.LINE_AA)


COLOR_NAMES = ("black", "white", "gray", "red", "orange", "brown", "yellow", "green", "blue", "purple", "pink")


def _name_pixels(hsv):
    """HSV (OpenCV: H 0~179) pixels → basic color name index (COLOR_NAMES). Dark orange·red·yellow count as brown."""
    H, S, V = [hsv[..., i].astype(np.int32) for i in range(3)]
    out = np.full(H.shape, -1, np.int32)
    k = COLOR_NAMES.index
    black = V < 50
    achro = ~black & (S < 45)
    out[black] = k("black")
    out[achro & (V >= 200)] = k("white")
    out[achro & (V < 200)] = k("gray")
    ch = ~(black | achro)
    red, orng, yel = ch & ((H < 5) | (H >= 170)), ch & (H >= 5) & (H < 22), ch & (H >= 22) & (H < 34)
    out[red & (V < 110)] = k("brown")
    out[red & (out == -1) & (S < 110) & (V > 170)] = k("pink")
    out[red & (out == -1)] = k("red")
    out[orng & ((V < 170) | (S < 140))] = k("brown")
    out[orng & (out == -1)] = k("orange")
    out[yel & (V < 120)] = k("brown")
    out[yel & (out == -1)] = k("yellow")
    out[ch & (H >= 34) & (H < 85)] = k("green")
    out[ch & (H >= 85) & (H < 130)] = k("blue")
    out[ch & (H >= 130) & (H < 150)] = k("purple")
    pk = ch & (H >= 150) & (H < 170)
    out[pk & (V < 120)] = k("purple")
    out[pk & (out == -1)] = k("pink")
    return out


def _pixel_colors(img, bbox, inner: float = 0.12, band: float = 0.08, bg_bin: float = 0.02) -> tuple:
    """Color-name ratios of the pixels inside the box (12% margins removed) minus the background → ({color: ratio}, remaining pixel count).
    background = the hue·saturation bins of the box's border band (8%) holding 2% or more of the band pixels — removes wide background colors like grass·floor."""
    x1, y1, x2, y2 = [int(v) for v in bbox]
    crop = img[max(0, y1):max(y2, y1 + 1), max(0, x1):max(x2, x1 + 1)]
    h, w = crop.shape[:2]
    if h < 8 or w < 8:
        return {}, 0
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    keep = np.zeros((h, w), bool)
    keep[int(h * inner):h - int(h * inner), int(w * inner):w - int(w * inner)] = True
    bmask = np.ones((h, w), np.uint8)
    bmask[int(h * band):h - int(h * band), int(w * band):w - int(w * band)] = 0
    hist = cv2.calcHist([hsv], [0, 1], bmask, [30, 16], [0, 180, 0, 256])
    hist /= float(hist.sum()) or 1.0
    keep &= hist[np.clip(hsv[..., 0] // 6, 0, 29), np.clip(hsv[..., 1] // 16, 0, 15)] < bg_bin
    names = _name_pixels(hsv)[keep]
    n = int(names.size)
    if n == 0:
        return {}, 0
    return {COLOR_NAMES[i]: float((names == i).sum()) / n for i in range(len(COLOR_NAMES))}, n


class _OpenVocab:
    """OWLv2 open-vocabulary detection (shared by photos·videos). Preprocessing is the same as the runner's owl_detector (gray square padding → 960 → CLIP normalization).
    Boxes are cxcywh (0~1) relative to the padded square, and since the padding is on the right·bottom, multiplying by one side (max(h,w)) gives original coordinates.
    Among boxes of the same name, if IoU ≥ 0.5 or a small box lies 80% or more inside a large one (a part such as a lid·bottom), only the higher score is kept."""

    def __init__(self, od: dict, want_revision: str | None):
        if not od.get("weights_path") or not Path(od["weights_path"]).is_file():
            raise NodeError("model_weights_missing", i18n.Msg("run.fail.open_detector_weights_missing"))
        if want_revision and want_revision != "unknown" and od.get("revision") != want_revision:
            raise NodeError("model_changed", i18n.Msg("run.fail.open_detector_changed"))
        try:
            import torch
            from owl_matcher import owl_preprocess
            from transformers import AutoTokenizer, Owlv2ForObjectDetection
            from tasks.device import pinned_revision
            rev = pinned_revision(want_revision)
            self.torch, self.pre = torch, owl_preprocess
            self.tok = AutoTokenizer.from_pretrained(od["hf_id"], revision=rev)
            self.model = Owlv2ForObjectDetection.from_pretrained(od["hf_id"], revision=rev).eval()
            self.dev = "cuda" if torch.cuda.is_available() else "cpu"
            self.model.to(self.dev)
        except NodeError:
            raise
        except Exception as e:                                          # noqa: BLE001
            raise NodeError("model_load_failed", i18n.clip(i18n.Msg("run.fail.open_detector_load_failed", error=f"{type(e).__name__}: {e}"), 600), retryable=True) from e
        self._text = {}

    def detect(self, img, queries: list, smin: float):
        """→ (kept [(score, name, box)], number of candidates, number of merged part boxes)"""
        torch = self.torch
        h, w = img.shape[:2]
        side = max(h, w)
        key = tuple(queries)
        if key not in self._text:
            self._text[key] = self.tok([f"a photo of a {q}" for q in queries], padding="max_length", max_length=16, truncation=True,
                                       return_tensors="pt").to(self.dev)
        t = self._text[key]
        x = torch.from_numpy(self.pre(img, OPEN_INPUT)).to(self.dev)
        with torch.no_grad():
            o = self.model(input_ids=t["input_ids"], attention_mask=t["attention_mask"], pixel_values=x)
        probs = o.logits[0].sigmoid().float().cpu().numpy()             # [box, sentence]
        boxes = o.pred_boxes[0].float().cpu().numpy() * side
        cands = []
        for qi, q in enumerate(queries):
            for i in np.where(probs[:, qi] >= smin)[0]:
                cx, cy, bw, bh = boxes[i]
                b = [max(0, int(round(cx - bw / 2))), max(0, int(round(cy - bh / 2))), min(w, int(round(cx + bw / 2))), min(h, int(round(cy + bh / 2)))]
                if b[2] > b[0] and b[3] > b[1]:
                    cands.append((float(probs[i, qi]), q, b))
        keep, parts = [], 0
        for sc, q, b in sorted(cands, key=lambda c: -c[0]):
            if all(k[1] != q or (_iou(b, k[2]) < 0.5 and _inside(b, k[2]) < 0.8) for k in keep):
                keep.append((sc, q, b))
            else:
                parts += 1
        return keep[:OPEN_MAX_DET], len(cands), parts


class _ExampleDet:
    """Example-based detection: finds targets that look like one reference image.
    Picks object candidate boxes with OWLv2's 'objectness' score (without names), and measures each candidate's CLIP image similarity to the reference image.
    OWLv2's image query (image-guided) score is 0.95 or higher even on photos without the target and its boxes come out like half the photo, so it is not used (Tux test).
    score = similarity (cosine). Of overlapping candidates, the tighter (smaller) box is kept."""

    def __init__(self, od: dict, want_revision: str | None, mt: dict, ex: dict):
        self.ov = _OpenVocab(od, want_revision)
        if not mt.get("engine_path") or not Path(mt["engine_path"]).is_file():
            raise NodeError("model_artifact_missing", i18n.Msg("run.fail.similarity_engine_missing"))
        p = Path(ex.get("path") or "")
        if not p.is_file():
            raise NodeError("input_missing", i18n.Msg("run.fail.reference_image_missing"))
        if contract.sha256_file(p) != ex.get("sha256"):
            raise NodeError("input_changed", i18n.Msg("run.fail.reference_image_differs"))
        try:
            from clip_matcher import _TrtRunner, preprocess
            self.runner, self.pre = _TrtRunner(mt["engine_path"]), preprocess
        except Exception as e:                                          # noqa: BLE001
            raise NodeError("model_load_failed", i18n.clip(i18n.Msg("run.fail.similarity_model_load_failed", error=f"{type(e).__name__}: {e}"), 600), retryable=True) from e
        ref = cv2.imread(str(p), cv2.IMREAD_UNCHANGED)
        if ref is None:
            raise NodeError("input_decode_failed", i18n.Msg("run.fail.reference_image_unreadable"))
        if ref.ndim == 3 and ref.shape[2] == 4:                         # transparent background becomes white
            a = ref[..., 3:4].astype(np.float32) / 255.0
            ref = (ref[..., :3].astype(np.float32) * a + 255.0 * (1 - a)).astype(np.uint8)
        elif ref.ndim == 2:
            ref = cv2.cvtColor(ref, cv2.COLOR_GRAY2BGR)
        if ex.get("bbox"):
            x1, y1, x2, y2 = [int(v) for v in ex["bbox"]]
            ref = ref[max(0, y1):y2, max(0, x1):x2]
        if ref.size == 0:
            raise NodeError("input_decode_failed", i18n.Msg("run.fail.reference_region_empty"))
        self.ref = self._emb([ref])[0]
        self.dev = self.ov.dev
        self._txt = None

    def _emb(self, crops: list):
        e = self.runner.run(np.ascontiguousarray(np.stack([self.pre(c, self.runner.u8, self.runner.size)[0] for c in crops])))
        e = np.asarray(e, np.float32)
        return e / np.maximum(np.linalg.norm(e, axis=1, keepdims=True), 1e-6)

    def detect(self, img, sim_min: float, top_k: int = 30):
        """→ [(similarity, "example", box)] — candidates with similarity ≥ sim_min"""
        torch = self.ov.torch
        h, w = img.shape[:2]
        side = max(h, w)
        if self._txt is None:
            self._txt = self.ov.tok(["a photo of an object"], padding="max_length", max_length=16, truncation=True, return_tensors="pt").to(self.ov.dev)
        x = torch.from_numpy(self.ov.pre(img, OPEN_INPUT)).to(self.ov.dev)
        with torch.no_grad():
            o = self.ov.model(input_ids=self._txt["input_ids"], attention_mask=self._txt["attention_mask"], pixel_values=x)
        obj = o.objectness_logits[0].sigmoid().float().cpu().numpy()
        boxes = o.pred_boxes[0].float().cpu().numpy() * side
        props = []
        for i in np.argsort(-obj)[:top_k * 4]:
            cx, cy, bw, bh = boxes[i]
            b = [max(0, int(round(cx - bw / 2))), max(0, int(round(cy - bh / 2))), min(w, int(round(cx + bw / 2))), min(h, int(round(cy + bh / 2)))]
            if b[2] - b[0] < 12 or b[3] - b[1] < 12:                                                    # drop candidates that are too small
                continue
            if all(_iou(b, k) < 0.6 for k in props):
                props.append(b)
            if len(props) >= top_k:
                break
        if all(_iou([0, 0, w, h], k) < 0.9 for k in props):                                             # a scene where the target fills the frame — the whole frame is a candidate too
            props.append([0, 0, w, h])
        sims = self._emb([img[b[1]:b[3], b[0]:b[2]] for b in props]) @ self.ref
        area = lambda b: (b[2] - b[0]) * (b[3] - b[1])
        keep = []
        for sim, b in sorted(((float(s), b) for s, b in zip(sims, props) if s >= sim_min), key=lambda x: -x[0]):
            # overlapping a more similar box (by EX_SAME or more of either area) means a part·the surroundings of the same target — not counted separately.
            # (Tux test: 2 boxes on one character, a box the size of most of the photo containing the target, and a strip-shaped box over just the feet came out separately as 'unknown')
            hit = next((j for j, (ks, kb) in enumerate(keep) if max(_inside(b, kb), _inside(kb, b)) >= EX_SAME), None)
            if hit is None:
                keep.append((sim, b))
            elif _inside(b, keep[hit][1]) >= 0.8 and area(b) < area(keep[hit][1]) and sim >= keep[hit][0] - 0.05:   # if the tighter box inside is similarly alike, take that one
                keep[hit] = (keep[hit][0], b)
        return [(sc, "example", b) for sc, b in keep]


class _HfDet:
    """A fetched detection model (model_library): transformers config + safetensors. Loaded only at the revision (commit) pinned in the plan.
    Model label → target name follows the label_map written at registration."""

    def __init__(self, xd: dict, want_revision: str | None):
        if not xd.get("weights_path") or not Path(xd["weights_path"]).is_file():
            raise NodeError("model_weights_missing", i18n.Msg("run.fail.library_model_weights_missing"))
        if want_revision and xd.get("revision") != want_revision:
            raise NodeError("model_changed", i18n.Msg("run.fail.detection_model_version_changed"))
        try:
            import torch
            from PIL import Image
            from transformers import AutoImageProcessor, AutoModelForObjectDetection
            self.torch, self.Image = torch, Image
            self.proc = AutoImageProcessor.from_pretrained(xd["hf_id"], revision=xd["revision"])
            self.model = AutoModelForObjectDetection.from_pretrained(xd["hf_id"], revision=xd["revision"], use_safetensors=True).eval()
            self.dev = "cuda" if torch.cuda.is_available() else "cpu"
            self.model.to(self.dev)
        except NodeError:
            raise
        except Exception as e:                                          # noqa: BLE001
            raise NodeError("model_load_failed", i18n.clip(i18n.Msg("run.fail.detection_model_load_failed", error=f"{type(e).__name__}: {e}"), 600), retryable=True) from e
        self.id2label = {int(k): str(v) for k, v in (self.model.config.id2label or {}).items()}
        self.label_map = dict(xd.get("label_map") or {})

    def detect(self, img, concepts: list, smin: float):
        """→ [(score, target name, box)] — only those whose target name via label_map is in concepts"""
        h, w = img.shape[:2]
        with self.torch.no_grad():
            inp = self.proc(images=[self.Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))], return_tensors="pt").to(self.dev)
            d = self.proc.post_process_object_detection(self.model(**inp), threshold=float(smin), target_sizes=[(h, w)])[0]
        want, out = set(concepts), []
        for sc, lb, b in zip(d["scores"].tolist(), d["labels"].tolist(), d["boxes"].tolist()):
            name = self.label_map.get(self.id2label.get(int(lb), f"LABEL_{int(lb)}"))
            box = [max(0, int(round(b[0]))), max(0, int(round(b[1]))), min(w, int(round(b[2]))), min(h, int(round(b[3])))]
            if name in want and box[2] > box[0] and box[3] > box[1]:
                out.append((float(sc), name, box))
        return sorted(out, key=lambda x: -x[0])[:OPEN_MAX_DET]


class _OnnxDet:
    """Among fetched detection models, a single YOLO-style ONNX file (onnx_det — checked at registration). Runs only when the file matches the fingerprint (SHA-256) pinned in the plan.
    Used the same way as _HfDet: detect(img, concepts, smin) → [(score, target name, box)]."""

    def __init__(self, xd: dict, model_ref: dict | None):
        from tasks import onnx_det                                      # this file runs as a script — import by package name
        path = xd.get("weights_path")
        if not path or not Path(path).is_file():
            raise NodeError("model_weights_missing", i18n.Msg("run.fail.library_model_file_missing"))
        ref = model_ref or {}
        if ref.get("revision") and xd.get("revision") != ref["revision"]:
            raise NodeError("model_changed", i18n.Msg("run.fail.detection_model_version_changed"))
        want = ref.get("artifact_sha256") or xd.get("sha256")
        if not want or contract.sha256_file(path) != want:               # the stored file is not the one checked at registration — unchecked files are not run
            raise NodeError("model_changed", i18n.Msg("run.fail.stored_model_file_differs"))
        info = xd.get("onnx") or {}
        try:
            self.det = onnx_det.Detector(path, info)
        except Exception as e:                                          # noqa: BLE001
            raise NodeError("model_load_failed", i18n.clip(i18n.Msg("run.fail.detection_model_load_failed", error=f"{type(e).__name__}: {e}"), 600), retryable=True) from e
        self.names = list(info.get("names") or [])
        self.label_map = dict(xd.get("label_map") or {})
        self.dev = self.det.dev

    def detect(self, img, concepts: list, smin: float):
        from tasks import onnx_det
        want, out = set(concepts), []
        try:
            found = self.det.detect(img, float(smin))
        except onnx_det.OnnxError as e:
            raise NodeError(e.code, i18n.msg_of(e) or e.message) from e
        for sc, ci, box in found:
            name = self.label_map.get(self.names[ci]) if 0 <= ci < len(self.names) else None
            if name in want:
                out.append((sc, name, box))
        return out[:OPEN_MAX_DET]


def _extra_det(xd: dict, model_ref: dict | None):
    """Runner for a detection model registered in the model library — by format (transformers + safetensors · YOLO-style ONNX)"""
    if (xd or {}).get("runtime") == "onnxruntime":
        return _OnnxDet(xd or {}, model_ref)
    return _HfDet(xd or {}, (model_ref or {}).get("revision"))


class _Coco:
    """The registered detector (TRT RT-DETR) — loaded once and used for many frames. Checked against the plan's engine hash."""

    def __init__(self, det: dict, model_ref: dict | None, score_min: float):
        eng = Path(det["engine_path"])
        if not eng.is_file():
            raise NodeError("model_artifact_missing", i18n.Msg("run.fail.detector_engine_missing", file=str(eng.name)))
        want = (model_ref or {}).get("artifact_sha256")
        if want and contract.sha256_file(eng) != want:
            raise NodeError("model_changed", i18n.Msg("run.fail.detector_engine_changed"))
        try:
            from rtdetr_detector import RTDETRDetector
            self.d = RTDETRDetector(str(eng), input_hw=tuple(det["input_hw"]), conf_thresh=float(score_min),
                                    classes=det["classes"], normalize=bool(det["normalize"]))
        except Exception as e:                                          # noqa: BLE001
            raise NodeError("model_load_failed", i18n.Msg("run.fail.detector_load_failed", error=f"{type(e).__name__}: {e}"), retryable=True) from e

    def detect(self, img, classes: list):
        want = set(classes)
        return [(float(o["confidence"]), o["class_name"], [int(v) for v in o["bbox"]]) for o in self.d.detect(img)
                if o["class_name"] in want and o["bbox"][2] > o["bbox"][0] and o["bbox"][3] > o["bbox"][1]]


class _TorchClipRunner:
    """Runner for ClipMatcher — runs a model without a TRT engine (the PC's ViT-L/14 re-verifier) with torch. Input is CLIP-normalized NCHW float (u8=False)."""
    u8 = False
    size = 224

    def __init__(self, hf_id: str, revision: str | None = None):
        import torch
        from transformers import CLIPModel
        self.torch = torch
        self.dev = "cuda" if torch.cuda.is_available() else "cpu"
        self.model = CLIPModel.from_pretrained(hf_id, revision=revision, dtype=torch.float16 if self.dev == "cuda" else torch.float32).eval().to(self.dev)

    def run(self, blob):
        t = self.torch.from_numpy(blob).to(self.dev, dtype=self.model.dtype)
        with self.torch.no_grad():
            f = self.model.get_image_features(pixel_values=t)
            f = f.pooler_output if hasattr(f, "pooler_output") else f
            f = self.torch.nn.functional.normalize(f.float(), dim=-1)
        return f.cpu().numpy()


KO = langdata.load("ko", "worker")["texts"]   # Korean texts kept verbatim


class Runner:
    def __init__(self, job: dict):
        self.job = job
        self.plan = job["plan"]
        self.run_id = job["run_id"]
        self.inp = job["input"]
        self.ev_dir = Path(job["evidence_dir"])
        self.ports: dict = {}
        self.nodes = {n["node_id"]: n for n in self.plan["nodes"]}
        self.incoming = {}
        for e in self.plan["edges"]:
            self.incoming[(e["to"]["node_id"], e["to"]["port"])] = (e["from"]["node_id"], e["from"]["port"])
        self.result = None

    def get_in(self, node_id, port, required=True):
        src = self.incoming.get((node_id, port))
        if src is None:
            if required:
                raise NodeError("graph_error", i18n.Msg("run.fail.input_not_connected", node_id=str(node_id), port=str(port)))
            return None
        return self.ports[src]

    # ── block implementations ──
    def b_source_image(self, n):
        path = Path(self.inp["path"])
        if not path.is_file():
            raise NodeError("input_missing", i18n.Msg("run.fail.input_file_gone"))
        want = next(b["sha256"] for b in self.plan["inputs"] if b["input_id"] == n["params"]["input_id"])
        if contract.sha256_file(path) != want:
            raise NodeError("input_changed", i18n.Msg("run.fail.input_file_differs"))
        img = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if img is None or img.size == 0:
            raise NodeError("input_decode_failed", i18n.Msg("run.fail.image_unreadable"))
        h, w = img.shape[:2]
        self.ports[(n["node_id"], "frame")] = {"image": img, "ref": {"input_id": n["params"]["input_id"], "frame_index": 0, "pts_s": 0,
                                                                     "width": int(w), "height": int(h)}}
        return {"width": int(w), "height": int(h)}

    def b_source_session_frame(self, n):
        """One 'current scene' image of a live session — reads the file the server captured just before the run (job.snapshot). From there it is the same as a photo (there is no video key)."""
        snap = self.job.get("snapshot") or {}
        path = Path(snap.get("path") or "")
        if not snap.get("path") or not path.is_file():
            raise NodeError("session_no_frames", i18n.Msg("run.fail.session_frame_not_received"), retryable=True)
        if contract.sha256_file(path) != snap.get("sha256"):
            raise NodeError("input_changed", i18n.Msg("run.fail.captured_frame_changed"), retryable=True)
        img = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if img is None or img.size == 0:
            raise NodeError("input_decode_failed", i18n.Msg("run.fail.captured_frame_unreadable"), retryable=True)
        h, w = img.shape[:2]
        ref = {"input_id": n["params"]["input_id"], "frame_index": int(snap["seq"]), "pts_s": round(float(snap["t_rel"]), 3),
               "width": int(w), "height": int(h), "captured_at": snap["captured_at"]}
        self.ports[(n["node_id"], "frame")] = {"image": img, "ref": ref}
        return {"width": int(w), "height": int(h), "frame_index": ref["frame_index"], "pts_s": ref["pts_s"], "captured_at": ref["captured_at"],
                "sha256": snap["sha256"], "session_id": snap.get("session_id")}

    def _snapshot_evidence(self, frame) -> list:
        """The original evidence (e0) of a live 'current scene' run — that one scene without boxes drawn. Kept so it can be looked at again later to pick from (confirming unknowns) or compare.
        Not kept for person identification plans (so unblurred faces do not go out as evidence — such plans are currently rejected at the planning stage)."""
        if not self.job.get("snapshot") or frame is None or any(x["block"] == "identity.face" for x in self.plan["nodes"]):
            return []
        ev_id = f"{self.run_id}.e0"
        self.ev_dir.mkdir(parents=True, exist_ok=True)
        if not cv2.imwrite(str(self.ev_dir / f"{ev_id}.jpg"), frame["image"], [cv2.IMWRITE_JPEG_QUALITY, 92]):
            raise NodeError("evidence_write_failed", i18n.Msg("run.fail.evidence_image_not_saved"), retryable=True)
        return [{"spec_version": contract.SPEC_VERSION["evidence"], "evidence_id": ev_id, "run_id": self.run_id, "input_id": frame["ref"]["input_id"],
                 "frame_index": frame["ref"]["frame_index"], "pts_s": frame["ref"]["pts_s"],
                 "frame_size": {"width": frame["ref"]["width"], "height": frame["ref"]["height"]}, "kind": "frame", "uri": f"/api/v1/evidence/{ev_id}"}]

    def b_detect(self, n):
        frame = self.get_in(n["node_id"], "frame")
        det = self.job["detector"]
        eng = Path(det["engine_path"])
        if not eng.is_file():
            raise NodeError("model_artifact_missing", i18n.Msg("run.fail.detector_engine_missing", file=str(eng.name)))
        want = (n.get("model") or {}).get("artifact_sha256")
        if want and contract.sha256_file(eng) != want:
            raise NodeError("model_changed", i18n.Msg("run.fail.detector_engine_changed"))
        try:
            from rtdetr_detector import RTDETRDetector
            d = RTDETRDetector(str(eng), input_hw=tuple(det["input_hw"]), conf_thresh=float(n["params"]["score_min"]),
                               classes=det["classes"], normalize=bool(det["normalize"]))
        except Exception as e:                                          # noqa: BLE001
            raise NodeError("model_load_failed", i18n.Msg("run.fail.detector_load_failed", error=f"{type(e).__name__}: {e}"), retryable=True) from e
        t0 = time.time()
        raw = d.detect(frame["image"])
        want_cls = set(n["params"]["classes"])
        objs = [o for o in raw if o["class_name"] in want_cls]
        objs.sort(key=lambda o: -o["confidence"])
        role = n["params"]["role_id"]
        out = [{"object_id": f"{role}_{i + 1}", "role_id": role, "label": o["class_name"], "bbox": [int(v) for v in o["bbox"]],
                "score": round(float(o["confidence"]), 4), "model_ref": n["model"], "frame_ref": frame["ref"]}
               for i, o in enumerate(objs) if o["bbox"][2] > o["bbox"][0] and o["bbox"][3] > o["bbox"][1]]
        self.ports[(n["node_id"], "objects")] = out
        return {"detections": len(raw), "kept": len(out), "infer_ms": round((time.time() - t0) * 1000, 1)}

    def b_detect_open(self, n):
        """OWLv2 open-vocabulary detection — see _OpenVocab."""
        frame = self.get_in(n["node_id"], "frame")
        ov = _OpenVocab(self.job.get("open_detector") or {}, (n.get("model") or {}).get("revision"))
        t0 = time.time()
        keep, ncand, parts = ov.detect(frame["image"], list(n["params"]["queries"]), float(n["params"]["score_min"]))
        role = n["params"]["role_id"]
        out = [{"object_id": f"{role}_{i + 1}", "role_id": role, "label": q, "bbox": b, "score": round(sc, 4), "model_ref": n["model"],
                "frame_ref": frame["ref"]} for i, (sc, q, b) in enumerate(keep)]
        self.ports[(n["node_id"], "objects")] = out
        return {"candidates": ncand, "kept": len(out), "merged_parts": parts, "device": ov.dev, "infer_ms": round((time.time() - t0) * 1000, 1)}

    def _example(self, n) -> "_ExampleDet":
        return _ExampleDet(self.job.get("open_detector") or {}, (n.get("model") or {}).get("revision"), self.job.get("matcher") or {}, self.job.get("example") or {})

    def b_detect_example(self, n):
        """Find targets that look like the reference image — see _ExampleDet. score = similarity"""
        frame = self.get_in(n["node_id"], "frame")
        P = n["params"]
        ex = self._example(n)
        t0 = time.time()
        found = ex.detect(frame["image"], float(P["sim_min"]), int(P.get("top_k") or 30))
        role = P["role_id"]
        out = [{"object_id": f"{role}_{i + 1}", "role_id": role, "label": P.get("label") or "example", "bbox": b, "score": round(sc, 4), "model_ref": n["model"],
                "frame_ref": frame["ref"], "similarity": round(sc, 4), "score_kind": "similarity"} for i, (sc, _, b) in enumerate(found)]
        self.ports[(n["node_id"], "objects")] = out
        return {"kept": len(out), "best_similarity": round(found[0][0], 4) if found else None, "device": ex.dev, "infer_ms": round((time.time() - t0) * 1000, 1)}

    def b_attribute_example(self, n):
        """Example condition verdict. With the target's similarity s (for video, the median over observations) and the similarity S of the most similar target in the same scene (for video, the same video):
        true = s ≥ true_min and s ≥ S − margin · unknown = s ≥ true_min but a much more similar target exists separately, or false_max~true_min in a scene without a clear target
        · false = everything else (weak candidates in a scene with a clear target, below false_max). Incoming attribute verdicts, if any, are merged into the output."""
        P = n["params"]
        objs = [o for o in self.get_in(n["node_id"], "objects") if o["role_id"] == P["role_id"]]
        items = list(self.get_in(n["node_id"], "attributes", required=False) or [])
        c = {"condition_id": P["condition_id"], "attribute": P["attribute"]}
        tmin, fmax, margin = float(P["true_min"]), float(P["false_max"]), float(P.get("margin", 1.0))
        sims = {}
        for o in objs:
            obs = [float(ob["score"]) for ob in (o.get("_obs") or []) if ob.get("score") is not None]
            sims[o["object_id"]] = float(np.median(obs)) if obs else float(o.get("similarity", o["score"]))
        best = max(sims.values(), default=0.0)
        for o in objs:
            sim = sims[o["object_id"]]
            nobs = len([ob for ob in (o.get("_obs") or []) if ob.get("score") is not None])
            how = f"{KO['Runner.b_attribute_example.1']}{nobs}{KO['Runner.b_attribute_example.2']}" if nobs > 1 else ""
            if sim >= tmin and sim >= best - margin:
                truth, label = "true", "similar"
                why = ("unmeasured", i18n.forms(f"{KO['Runner.b_attribute_example.3']}{how}{sim:.2f}{KO['Runner.b_attribute_example.4']}{tmin}{KO['Runner.b_attribute_example.5']}",
                                                i18n.Msg("run.reason.example_unmeasured", how=i18n.Msg("run.reason.part.median_of", count=str(nobs)) if nobs > 1 else "",
                                                         sim=f"{sim:.2f}", true_min=str(tmin))))
            elif sim >= tmin:
                truth, label = UNKNOWN, "unsure"
                why = ("example_weaker_match", i18n.forms(f"{KO['Runner.b_attribute_example.6']}{how}{sim:.2f}{KO['Runner.b_attribute_example.7']}{tmin}{KO['Runner.b_attribute_example.8']}{best:.2f}{KO['Runner.b_attribute_example.9']}",
                                                          i18n.Msg("run.reason.example_weaker_match", how=i18n.Msg("run.reason.part.median_of", count=str(nobs)) if nobs > 1 else "",
                                                                   sim=f"{sim:.2f}", true_min=str(tmin), best=f"{best:.2f}")))
            elif sim >= fmax and best < tmin:
                truth, label = UNKNOWN, "unsure"
                why = ("example_similarity_unsure", i18n.forms(f"{KO['Runner.b_attribute_example.10']}{how}{sim:.2f}{KO['Runner.b_attribute_example.11']}{tmin}{KO['Runner.b_attribute_example.12']}{fmax}{KO['Runner.b_attribute_example.13']}",
                                                               i18n.Msg("run.reason.example_similarity_unsure", how=i18n.Msg("run.reason.part.median_of", count=str(nobs)) if nobs > 1 else "",
                                                                        sim=f"{sim:.2f}", true_min=str(tmin), false_max=str(fmax))))
            else:
                truth, label, why = "false", "not similar", None
            if P["operator"] == "not_equals":
                truth = t_not(truth)
            items.append(self._attr_item(n, o, c, truth, ({"label": label, "prob": round(sim, 4)}, tmin), why, score_kind="similarity"))
        self.ports[(n["node_id"], "attributes")] = items
        return {"objects": len(objs), "best_similarity": round(best, 4) if objs else None,
                **{v: sum(1 for i in items if i["condition_id"] == P["condition_id"] and i["truth"] == v) for v in ("true", "false", "unknown")}}

    # ── real-person identification ── the safeguards are in tasks/identity.py. The service checks the policy (on·consent·live) just before the run and passes only the feature file path
    def _faces(self):
        if getattr(self, "_face_ctx", None) is None:
            from tasks import identity
            idj = self.job.get("identity")
            if not idj:
                raise NodeError("policy_identity_disabled", i18n.Msg("run.fail.identity_not_allowed"))
            try:
                eng = identity.FaceEngine()
            except identity.IdentityError as e:
                raise NodeError(e.code, i18n.msg_of(e) or e.message) from e
            refs = []
            for rp in idj.get("refs") or []:
                try:
                    v = np.load(rp).astype(np.float32).reshape(-1)
                except Exception:                                        # noqa: BLE001 — a reference deleted in the meantime
                    continue
                refs.append(v / (float(np.linalg.norm(v)) or 1.0))
            if not refs:
                raise NodeError("identity_reference_not_found", i18n.Msg("run.fail.face_reference_features_missing"))
            self._face_ctx = (eng, np.stack(refs), identity)
        return self._face_ctx

    @staticmethod
    def _ref_sim(refs, emb, rule: str) -> float:
        """Similarity between one face and the references. centroid = compare with the mean of the reference features (renormalized) — with several references, less swayed by a chance resemblance of one.
        max = the single most similar reference (with 1 reference the two are the same)."""
        if rule == "centroid" and refs.shape[0] > 1:
            c = refs.mean(axis=0)
            return float((c / (float(np.linalg.norm(c)) or 1.0)) @ emb)
        return float(np.max(refs @ emb))

    def _face_privacy(self, im, bbox=None, is_target: bool = False):
        """Blurs the evidence images of an identification run per the app screen settings at run time — faces other than the target (blur_others, blurred by default) · the target face (blur_target, kept by default).
        bbox: the person drawn in this image (if no face is detected, the head area is covered), is_target: whether that person is the target being searched for.
        → (image to show, copy with all faces blurred) — (im, None) if it is not an identification run. What was blurred is kept in self._anon_meta (the record beside the copy)."""
        jid = self.job.get("identity")
        if not jid:
            return im, None
        from tasks import face_blur
        eng, _, identity = self._faces()
        faces = eng.detect(im, sides=(1280, 480), upscale=True)                 # for blurring — small faces are also searched at double size
        people = [list(bbox)] if bbox is not None else []
        anon = im.copy()
        a = face_blur.blur_frame(eng, identity, anon, people, (), True, True, faces=faces)
        others = jid.get("blur_others", True) is not False                # old jobs (no field) are blurred
        m = face_blur.blur_frame(eng, identity, im, people, people if is_target else (), others, jid.get("blur_target") is True, faces=faces)
        self._anon_meta = {"faces_blurred": a["faces"] + a["heads"], "generated": "run", "main": self._main_record(jid, m, is_target)}
        return im, anon

    @staticmethod
    def _main_record(jid: dict, m: dict, has_target: bool) -> dict:
        """What was blurred in the copy to show (<ev>.jpg) (main of the record beside the copy). Whether the target was covered (target_blurred): if the target was drawn in this image, it is the setting for blurring the target;
        if not, even if the target is in this scene its box is unknown, so it is whether it was blurred along with the non-target faces."""
        others = jid.get("blur_others", True) is not False
        return {"others_blurred": others, "target_blurred": (jid.get("blur_target") is True) if has_target else others,
                "kept_faces": m.get("kept", 0), "blurred": m.get("faces", 0) + m.get("heads", 0)}

    def _crop_privacy(self, crop):
        """Crop evidence of an identification run (plates · text lines): the crop to show (non-target faces — the run-time setting) and a copy with all faces blurred → (crop, copy|None, side record|None).
        (crop, None, None) if it is not an identification run — images from other runs are blurred per the settings when served (service)."""
        jid = self.job.get("identity")
        if not jid:
            return crop, None, None
        from tasks import face_blur
        eng, _, identity = self._faces()
        main, anon = crop.copy(), crop.copy()
        faces = eng.detect(crop, upscale=True) if min(crop.shape[:2]) >= 16 else []
        a = face_blur.blur_frame(eng, identity, anon, faces=faces)
        others = jid.get("blur_others", True) is not False
        m = face_blur.blur_frame(eng, identity, main, blur_others=others, blur_target=True, faces=faces)
        return main, anon, {"faces_blurred": a["faces"], "generated": "run", "main": self._main_record(jid, {**m, "kept": 0}, False)}   # crops have no target box

    def b_identity_face(self, n):
        """For each person, finds the face, measures the cosine similarity to the reference faces (the most similar reference), and gives a three-valued verdict with identity.judge.
        Photo: one face. Video: face observations collected while tracking (one per second, sharpest first). Incoming attribute verdicts, if any, are merged into the output."""
        nid, P = n["node_id"], n["params"]
        frame = self.get_in(nid, "frame")
        objs = [o for o in self.get_in(nid, "objects") if o["role_id"] == P["role_id"]]
        items = list(self.get_in(nid, "attributes", required=False) or [])
        eng, refs, identity = self._faces()
        if (n.get("model") or {}).get("artifact_sha256") not in (None, identity.MODELS["recognizer"]["sha256"]):
            raise NodeError("config_changed", i18n.Msg("run.fail.face_model_changed"))
        tmin, fmax, fmin = float(P["true_min"]), float(P["false_max"]), int(P["face_min_px"])
        rule = P.get("reference_rule", "max")
        c = {"condition_id": P["condition_id"], "attribute": P["attribute"]}
        video, t0, n_faces = bool(frame.get("video")), time.time(), 0
        fmap = {} if video else identity.assign_faces([o["bbox"] for o in objs], eng.detect(frame["image"]))
        for k, o in enumerate(objs):
            if video:
                sims = [self._ref_sim(refs, f["emb"], rule) for f in (o.get("_faces") or [])]
                small = int(o.get("_face_small") or 0)
            else:
                f = fmap.get(k)
                small = int(f is not None and (f["px"] < fmin or f.get("clipped")))
                sims = [self._ref_sim(refs, eng.embed(frame["image"], f["row"]), rule)] if f is not None and not small else []
            n_faces += len(sims)
            truth, score, code, msg = identity.judge(sims, tmin, fmax)
            if not sims and small:
                code, msg = "face_too_small", i18n.forms(f"{KO['Runner.b_identity_face.1']}{fmin}{KO['Runner.b_identity_face.2']}",
                                                         i18n.Msg("run.reason.face_too_small", min_px=str(fmin)))
            if truth == "true":
                o["_id_match"] = True                                    # keep only this person's face in the evidence image
            main = (({"label": {"true": "match", "false": "no match"}.get(truth, "unsure"), "prob": round(score, 4)}, tmin) if score is not None else None)
            if P["operator"] == "not_equals":
                truth = t_not(truth)
            items.append(self._attr_item(n, o, c, truth, main, (code, msg) if code else None, score_kind="similarity"))
        self.ports[(nid, "attributes")] = items
        return {"objects": len(objs), "face_observations": n_faces, "references": int(refs.shape[0]), "ms": round((time.time() - t0) * 1000, 1),
                **{v: sum(1 for i in items if i["condition_id"] == P["condition_id"] and i["truth"] == v) for v in ("true", "false", "unknown")}}

    def b_detect_hf(self, n):
        """Find with a fetched detection model — see _HfDet. Duplicate boxes within a frame are merged."""
        frame = self.get_in(n["node_id"], "frame")
        P = n["params"]
        hd = _extra_det(self.job.get("extra_detector") or {}, n.get("model"))
        t0 = time.time()
        found, merged = _frame_nms(hd.detect(frame["image"], list(P["concepts"]), float(P["score_min"])))
        role = P["role_id"]
        out = [{"object_id": f"{role}_{i + 1}", "role_id": role, "label": name, "bbox": b, "score": round(sc, 4), "model_ref": n["model"],
                "frame_ref": frame["ref"]} for i, (sc, name, b) in enumerate(found)]
        self.ports[(n["node_id"], "objects")] = out
        return {"kept": len(out), "duplicate_boxes_merged": merged, "device": hd.dev, "infer_ms": round((time.time() - t0) * 1000, 1)}

    # ── video ──
    def b_source_video(self, n):
        path = Path(self.inp["path"])
        if not path.is_file():
            raise NodeError("input_missing", i18n.Msg("run.fail.video_file_gone"))
        want = next(b["sha256"] for b in self.plan["inputs"] if b["input_id"] == n["params"]["input_id"])
        if contract.sha256_file(path) != want:
            raise NodeError("input_changed", i18n.Msg("run.fail.video_file_differs"))
        cap = cv2.VideoCapture(str(path))
        if not cap.isOpened():
            raise NodeError("input_decode_failed", i18n.Msg("run.fail.video_unopenable"))
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0) or 30.0
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        cap.release()
        P = n["params"]
        step = max(1, int(round(fps / float(P["sample_fps"]))))
        cap_n = int(P.get("max_samples") or 3000)
        if total and total / step > cap_n:                                # widen the sample interval to cover the whole video
            step = int(np.ceil(total / cap_n))
        video = {"path": str(path), "fps": fps, "frames": total, "width": w, "height": h, "step": step, "max_samples": cap_n,
                 "target_fps": float(P["sample_fps"])}
        self.ports[(n["node_id"], "frame")] = {"image": None, "video": video,
                                               "ref": {"input_id": P["input_id"], "frame_index": 0, "pts_s": 0, "width": w, "height": h}}
        return {"fps": round(fps, 3), "frames": total, "step": step, "effective_fps": round(fps / step, 3), "duration_s": round(total / fps, 2) if total else None}

    def b_source_session(self, n):
        """Live session: opens a range that follows the session buffer's (memory) frames for a set time — the actual reading is done by track.video"""
        sess = self.job.get("session") or {}
        d = Path(sess.get("dir") or "")
        try:
            st = json.loads((d / "state.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise NodeError("session_not_active", i18n.Msg("run.fail.session_buffer_unreadable")) from e
        P = n["params"]
        fps = float(sess.get("fps") or st.get("fps_actual") or 5.0)
        w, h = int(st.get("width") or 0), int(st.get("height") or 0)
        if not (w and h):
            raise NodeError("session_no_frames", i18n.Msg("run.fail.session_no_frames_yet"), retryable=True)
        video = {"session_dir": str(d), "fps": fps, "frames": 0, "width": w, "height": h, "step": 1, "target_fps": fps,
                 "duration_s": float(P["duration_s"]), "from_seq": P.get("from_seq"),
                 "max_samples": int(float(P["duration_s"]) * fps * 1.5) + len(st.get("index") or []) + 10}
        self.ports[(n["node_id"], "frame")] = {"image": None, "video": video,
                                               "ref": {"input_id": P["input_id"], "frame_index": int(st.get("seq") or 0), "pts_s": float(st.get("t_rel") or 0),
                                                       "width": w, "height": h}}
        return {"fps": fps, "width": w, "height": h, "duration_s": float(P["duration_s"]), "buffered": len(st.get("index") or []), "from_seq": P.get("from_seq")}

    def _session_frames(self, v: dict, stop: dict):
        """Frame stream following the session buffer → (seq, seconds since session start, image). Ends when duration_s passes. If input is cut off for over 5 seconds, it records why it stopped."""
        d = Path(v["session_dir"])

        def state():
            try:
                return json.loads((d / "state.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return None

        st = state() or {}
        idx = st.get("index") or []
        nxt = int(v.get("from_seq") or 0)
        if not nxt:
            nxt = int(st.get("seq") or 0) + 1                            # from now
        elif idx and nxt < idx[0][0]:
            nxt = idx[0][0]                                              # the selected frame was pushed out of the buffer — from the oldest remaining one (the selected target may not be found)
        t_end, last_new = time.time() + float(v["duration_s"]), time.time()
        while time.time() < t_end:
            st = state()
            if st is None:
                stop["reason"] = "session_stopped"
                return
            tmap = {e[0]: e[1] for e in st.get("index") or []}
            if nxt > int(st.get("seq") or 0):
                if time.time() - last_new > 5.0:
                    stop["reason"] = "session_stalled"
                    return
                time.sleep(0.03)
                continue
            if nxt not in tmap:                                          # the buffer moved on before processing — skip
                nxt = min(tmap) if tmap and nxt < min(tmap) else nxt + 1
                continue
            img = cv2.imread(str(d / f"f{nxt:08d}.jpg"), cv2.IMREAD_COLOR)
            if img is not None:
                last_new = time.time()
                yield nxt, float(tmap[nxt]), img
            nxt += 1

    @staticmethod
    def _file_frames(v: dict, sel_fi):
        """Sample frame stream of a video file → (frame number, seconds, image). The selected frame is yielded even if it falls outside the sample interval."""
        cap = cv2.VideoCapture(v["path"])
        fi = -1
        try:
            while cap.grab():
                fi += 1
                if fi % v["step"] and fi != sel_fi:
                    continue
                ok, img = cap.retrieve()
                if ok and img is not None:
                    yield fi, round(fi / v["fps"], 3), img
        finally:
            cap.release()

    def _work_dir(self) -> Path:
        """A work folder used only during the run (original representative frames, etc.) — deleted when the run ends"""
        d = self.ev_dir.parent / "work"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def b_track_video(self, n):
        """Detect on each sample frame → IoU tracking (fragments) → (link=appearance) link fragments by appearance → one target = one entry in objects.
        Frames are not accumulated: per fragment, only 3 observation crops (first·highest score·last, JPEG) and the representative observation frame (JPEG, work folder) are kept.
        Each target gets its appearance segments (segments) and observations (_obs, for attribute verdicts). Evidence images are drawn by the output block."""
        from tracker import IouTracker
        src = self.get_in(n["node_id"], "frame")
        v = src.get("video")
        if not v:
            raise NodeError("graph_error", i18n.Msg("run.fail.track_frame_source"))
        P = n["params"]
        if P["detector"] == "open":
            od = _OpenVocab(self.job.get("open_detector") or {}, (n.get("model") or {}).get("revision"))
            find = lambda img: od.detect(img, list(P["queries"]), float(P["score_min"]))[0]
        elif P["detector"] == "example":                                 # targets that look like the reference image — score = similarity
            exd = self._example(n)
            find = lambda img: [(sc, P.get("label") or "example", b) for sc, _, b in exd.detect(img, float(P["score_min"]), int(P.get("top_k") or 30))]
        elif P["detector"] == "hf":                                      # fetched detection model
            hd = _extra_det(self.job.get("extra_detector") or {}, n.get("model"))
            find = lambda img: hd.detect(img, list(P["concepts"]), float(P["score_min"]))
        else:
            cc = _Coco(self.job["detector"], n.get("model"), float(P["score_min"]))
            find = lambda img: [x for x in cc.detect(img, list(P["classes"])) if x[0] >= float(P["score_min"])]
        link = P.get("link", "none")
        runner = self._appearance_runner(P) if link == "appearance" else None    # check the engine first — so it does not fail after running through a long video
        eff_fps = v["fps"] / v["step"]
        ttl = max(1, int(np.ceil(float(P["max_gap_s"]) * eff_fps)))
        trk = IouTracker(iou_thresh=float(P["iou_min"]), ttl=ttl)
        role, min_frames = P["role_id"], int(P["min_frames"])
        live, frags, short = {}, [], 0
        gen, splits = defaultdict(int), 0                                # if the target changes within the same track number, bump the generation and count it as a new fragment
        work = self._work_dir()
        want = P.get("select")                                           # selected target: find the fragment that overlaps that frame's box the most
        sel = {"key": None, "iou": 0.0, "frame_index": int(want["frame_index"]) if want else None}
        side = int(P.get("obs_max_side") or 384)                         # with a text (plate) condition, keep larger
        fcfg = P.get("faces")                                            # person identification: collect face observations per target while tracking — one per second, sharpest (detection score×size) first
        feng = self._faces()[0] if fcfg else None
        face_n = 0
        obs = lambda a, lb, fi, pts, sc, org: {"jpg": _enc(a), "bbox": lb, "fi": fi, "pts": pts, "score": round(float(sc), 4),
                                               "origin": [int(org[0]), int(org[1])], "scale": float(org[2])}

        def finalize(tid):
            nonlocal short
            t = live.pop(tid, None)
            if t is None:
                return
            if t["n"] < min_frames and tid != sel["key"]:               # fragments of the selected target are kept even if short
                short += 1
                return
            raw = work / f"f{len(frags)}.jpg"
            raw.write_bytes(t.pop("frame_jpg"))
            last = t.pop("last")
            ob, seen_fi = [], set()
            for o in (t.pop("first"), t.pop("best"), t.pop("big", None), obs(last["arr"], last["bbox"], last["fi"], last["pts"], last["score"], last["org"])):
                if o is None:
                    continue
                if o["fi"] not in seen_fi and o["jpg"]:
                    seen_fi.add(o["fi"])
                    ob.append(o)
            frags.append({**t, "tid": tid, "raw": str(raw), "obs": ob, "label": max(t["labels"], key=t["labels"].get),
                          "t0": t["first_pts"], "t1": t["last_pts"]})

        t0, fi, sampled, dets_n, dup_n, last_emit = time.time(), -1, 0, 0, 0, time.time()
        halt = {"reason": None}                                          # why the live session stopped (cut off·turned off)
        source = self._session_frames(v, halt) if v.get("session_dir") else self._file_frames(v, sel["frame_index"])
        prev_g, cuts, colorful = None, [], []
        total = ((v["frames"] // v["step"] + 1) if v.get("frames") else                # null for videos of unknown length
                 int(v["duration_s"] * v["fps"]) if v.get("session_dir") else None)
        cap_n = int(v.get("max_samples") or 3000)
        peak = {"n": 0, "frame_index": None, "pts_s": None}             # the maximum seen at once in one scene — a lower bound on the number of distinct targets
        stopped, first_pts, last_pts = None, None, None                 # why it stopped (sample cap·fragment cap) — if none, the video was processed to the end
        for fi, pts, img in source:
            if sampled >= cap_n:                                         # for videos of unknown length the interval cannot be widened in advance — stop at the cap
                stopped = "max_samples"
                break
            if len(frags) >= MAX_FRAGMENTS:
                stopped = "max_tracks"
                break
            sampled += 1
            first_pts = pts if first_pts is None else first_pts
            last_pts = pts
            sm = cv2.resize(img, (64, 36), interpolation=cv2.INTER_AREA)
            g = cv2.cvtColor(sm, cv2.COLOR_BGR2GRAY).astype(np.float32)
            if prev_g is not None and float(np.mean(np.abs(g - prev_g))) > CUT_MAD:     # scene cut — end the live fragments and restart tracking
                cuts.append(pts)
                for tid in list(live):
                    finalize(tid)
                trk = IouTracker(iou_thresh=float(P["iou_min"]), ttl=ttl)
            prev_g = g
            if sampled % 5 == 1:
                f32 = sm.astype(np.float32)
                rg, yb = f32[..., 2] - f32[..., 1], 0.5 * (f32[..., 2] + f32[..., 1]) - f32[..., 0]
                colorful.append(float(np.sqrt(rg.std() ** 2 + yb.std() ** 2)))
            found, merged = _frame_nms(find(img))                        # prevents two boxes of one target (with·without the tail) from becoming two tracks (measured on the shepherd video)
            dets_n += len(found)
            dup_n += merged
            if len(found) > peak["n"]:
                peak = {"n": len(found), "frame_index": fi, "pts_s": pts}
            dets = [{"bbox": b, "type": role, "score": sc, "label": lb} for sc, lb, b in found]   # same role means one track even if the label changes (car↔truck)
            upd = list(trk.update(dets))
            fmap = {}
            if feng is not None and upd:
                from tasks import identity as _idn
                fmap = _idn.assign_faces([t.det["bbox"] for t in upd], feng.detect(img, sides=(1280, 480)))
            for ti, t in enumerate(upd):
                d = t.det
                a, lb, org = _crop_arr(img, d["bbox"], max_side=side)
                area = (d["bbox"][2] - d["bbox"][0]) * (d["bbox"][3] - d["bbox"][1])
                base = (len(cuts), t.id)                                  # a new tracker for every scene cut — so the numbers do not collide
                tkey = (*base, gen[base])
                cur = live.get(tkey)
                hist = _color_hist(img, d["bbox"])
                if cur is not None and hist is not None and cur.get("hist") is not None \
                        and float(np.sum(np.sqrt(cur["hist"] * hist))) < SPLIT_COLOR:   # e.g. another car entering where a car passed — overlapping boxes but a different target
                    finalize(tkey)
                    gen[base] += 1
                    splits += 1
                    tkey, cur = (*base, gen[base]), None
                if cur is None:
                    cur = live[tkey] = {"labels": defaultdict(int), "first_fi": fi, "first_pts": pts, "n": 0, "best_score": -1.0,
                                        "box0": list(d["bbox"]), "first": obs(a, lb, fi, pts, d["score"], org), "big_area": 0}
                if want and fi == sel["frame_index"]:
                    ov_ = _iou(want["bbox"], d["bbox"])
                    if ov_ >= SELECT_IOU and ov_ > sel["iou"]:
                        sel.update(key=tkey, iou=round(float(ov_), 4))
                cur["labels"][d["label"]] += 1
                if hist is not None:
                    cur["hist"] = hist
                cur.update(last_fi=fi, last_pts=pts, n=cur["n"] + 1, box1=list(d["bbox"]),
                           last={"arr": a, "bbox": lb, "fi": fi, "pts": pts, "score": d["score"], "org": org})
                fc = fmap.get(ti)
                if fc is not None and (fc["px"] < int(fcfg["min_px"]) or fc.get("clipped")):
                    cur["face_small"] = cur.get("face_small", 0) + 1
                elif fc is not None:
                    fl, bk, q = cur.setdefault("faces", {}), int(pts), fc["score"] * fc["px"]
                    if bk not in fl or q > fl[bk]["q"] * 1.1:
                        fl[bk] = {"q": q, "emb": feng.embed(img, fc["row"]), "fi": fi, "pts": pts, "px": fc["px"]}
                        face_n += 1
                        if len(fl) > int(fcfg["keep"]):
                            fl.pop(min(fl, key=lambda b_: fl[b_]["q"]))
                    if q > cur.get("face_q", 0.0) * 1.1:                  # representative scene = the scene with the sharpest face (so people can check it themselves)
                        cur.update(face_q=q, best_bbox=list(d["bbox"]), best_fi=fi, best_pts=pts, frame_jpg=_enc(img, 88))
                if side > 384 and area > cur["big_area"] * 1.15:        # the scene where it is caught largest (the plate is most visible) — only with a text condition
                    cur.update(big_area=area, big=obs(a, lb, fi, pts, d["score"], org))
                if d["score"] > cur["best_score"] + 0.02:                # store a new frame only when the representative observation changes
                    cur.update(best_score=d["score"], best=obs(a, lb, fi, pts, d["score"], org))
                    if not cur.get("face_q"):                             # if there is a scene with a face, that one is the representative scene
                        cur.update(best_bbox=list(d["bbox"]), best_fi=fi, best_pts=pts, frame_jpg=_enc(img, 88))
            for t in trk.dropped:
                finalize((len(cuts), t.id, gen[(len(cuts), t.id)]))
            if time.time() - last_emit >= 2.0:                           # progress (run event) — every 2 seconds
                emit(type="progress", node_id=n["node_id"], done=sampled, total=total, unit="samples", tracks=len(frags) + len(live),
                     frames_read=fi + 1, pts_s=pts, effective_fps=round(eff_fps, 3), input_id=src["ref"]["input_id"], session_id=self.run_id)
                last_emit = time.time()
        stopped = stopped or halt["reason"]
        for tid in list(live):
            finalize(tid)
        t_link = time.time()
        mono = bool(colorful) and float(np.median(colorful)) < MONO_SIGMA
        if runner is not None:                                           # per fragment, the appearance feature (person re-identification or CLIP image)·center color distribution of the sharpest (highest-score) observation
            reid = isinstance(runner, _ReidRunner)
            if not reid:
                from clip_matcher import preprocess
            blobs, owner = [], []
            for k, f in enumerate(frags):
                o = max(f["obs"], key=lambda o: o["score"]) if f["obs"] else None
                im = cv2.imdecode(np.frombuffer(o["jpg"], np.uint8), cv2.IMREAD_COLOR) if o else None
                f["emb"] = f["col"] = None
                if im is None:
                    continue
                x1, y1, x2, y2 = o["bbox"]
                c = im[max(0, y1):max(y2, y1 + 4), max(0, x1):max(x2, x1 + 4)]
                if c.size:
                    blobs.append(c if reid else preprocess(c, runner.u8, runner.size)[0])
                    owner.append(k)
                    f["emb_h"] = (y2 - y1) / (float(o.get("scale") or 1.0) or 1.0)   # crop height in the original video (the stored copy is shrunk)
                    f["col"] = _color_hist(im, o["bbox"])
            embs = (runner.embed(blobs) if reid else runner.run(np.ascontiguousarray(np.stack(blobs)))) if blobs else np.zeros((0, 1), np.float32)
            for k, e in zip(owner, embs):
                frags[k]["emb"] = np.asarray(e, np.float32) / (float(np.linalg.norm(e)) or 1.0)
            groups = _link_fragments(frags, P, cuts, mono)
        else:
            groups = [[k] for k in range(len(frags))]
        gap = float(P.get("appearance_gap_s", 2.0))
        ids = []
        for g in groups:
            fs = [frags[k] for k in g]
            rep = max(fs, key=lambda f: f["best_score"])
            labels = defaultdict(int)
            for f in fs:
                for lb, c in f["labels"].items():
                    labels[lb] += c
            segs = []
            for sg in _merge_segments([(frags[k]["t0"], frags[k]["t1"], k) for k in g], gap):
                r = max((frags[k] for k in sg["frags"]), key=lambda f: f["best_score"])
                segs.append({"start_s": sg["start"], "end_s": sg["end"], "frame_index": r["best_fi"], "pts_s": r["best_pts"], "bbox": r["best_bbox"],
                             "score": round(r["best_score"], 4), "raw": r["raw"], "fragments": len(sg["frags"])})
            ob = sorted((o for f in fs for o in f["obs"]), key=lambda o: -o["score"])[:5]     # for attribute verdicts — up to 5 highest-score observations
            osz = lambda o: (o["bbox"][2] - o["bbox"][0]) * (o["bbox"][3] - o["bbox"][1]) / max(o.get("scale", 1.0) ** 2, 1e-6)
            big = sorted((o for f in fs for o in f["obs"]), key=lambda o: -osz(o))[:5]         # for text reading — up to 5 observations caught largest
            fcs = sorted((f for fr in fs for f in (fr.get("faces") or {}).values()), key=lambda f: -f["q"])[:int(fcfg["keep"])] if fcfg else []
            ids.append({"fs": fs, "rep": rep, "label": max(labels, key=labels.get), "segs": segs, "obs": sorted(ob, key=lambda o: o["fi"]),
                        "faces": sorted(fcs, key=lambda f: f["fi"]), "face_small": sum(int(fr.get("face_small") or 0) for fr in fs),
                        "first": min(f["t0"] for f in fs), "last": max(f["t1"] for f in fs), "n": sum(f["n"] for f in fs), "big": big,
                        "selected": sel["key"] is not None and any(f["tid"] == sel["key"] for f in fs)})
        ids.sort(key=lambda d: (d["first"], d["rep"]["best_fi"]))
        out = []
        for k, d in enumerate(ids, start=1):
            r = d["rep"]
            out.append({"object_id": f"{role}_t{k}", "role_id": role, "label": d["label"], "bbox": r["best_bbox"], "score": round(r["best_score"], 4),
                        "model_ref": n["model"],
                        "frame_ref": {"input_id": src["ref"]["input_id"], "frame_index": r["best_fi"], "pts_s": r["best_pts"],
                                      "width": v["width"], "height": v["height"]},
                        "track_ref": {"input_id": src["ref"]["input_id"], "session_id": self.run_id, "track_id": f"t{k}"},
                        "first_pts": d["first"], "last_pts": d["last"], "frames_seen": d["n"], "fragments": len(d["fs"]),
                        "segments": d["segs"], "_raw": r["raw"], "_obs": d["obs"], "_obs_big": d["big"], **({"selected": True} if d["selected"] else {}),
                        **({"score_kind": "similarity"} if P["detector"] == "example" else {}),
                        **({"_faces": d["faces"], "_face_small": d["face_small"]} if fcfg else {})})
        self.ports[(n["node_id"], "objects")] = out
        self.video_peak = peak
        self.video_selection = ({"matched": sel["key"] is not None, "iou": sel["iou"], "frame_index": sel["frame_index"],
                                 "track_id": next((o["track_ref"]["track_id"] for o in out if o.get("selected")), None)} if want else None)
        processed = {"samples": sampled, "frames_read": fi + 1, "first_pts_s": first_pts, "last_pts_s": last_pts,
                     "target_fps": v.get("target_fps"), "effective_fps": round(eff_fps, 3), "complete": stopped is None,
                     **({"stopped": stopped} if stopped else {})}
        self.video_info = {"duration_s": round(v["frames"] / v["fps"], 2) if v.get("frames") else None, "effective_fps": round(eff_fps, 3),
                           "link": link, "appearance_gap_s": gap, "scene_cuts": cuts[:200], "monochrome": mono, "processed": processed}
        return {"peak_in_frame": peak, "frames_read": fi + 1, "sampled": sampled, "detections": dets_n, "duplicate_boxes_merged": dup_n,
                "fragments": len(frags), "objects": len(out), "linked": len(frags) - len(out), "short_tracks_dropped": short, "identity_splits": splits,
                "segments": sum(len(o["segments"]) for o in out), "link": link, "scene_cuts": len(cuts), "monochrome": mono, "ttl_samples": ttl,
                "processed": processed, **({"selection": self.video_selection} if want else {}), **({"face_observations": face_n} if fcfg else {}),
                "seconds": round(time.time() - t0, 1), "link_seconds": round(time.time() - t_link, 2)}

    def _appearance_runner(self, P: dict):
        """Encoder for appearance comparison (checked against the plan's link_model hash): the person re-identification model (link_by person_reid) or the same CLIP B/16 image engine as the attribute matcher"""
        if P.get("link_by") == "person_reid":
            rd = self.job.get("reid") or {}
            if not rd.get("path") or not Path(rd["path"]).is_file():
                raise NodeError("model_artifact_missing", i18n.Msg("run.fail.reid_model_file_missing"))
            want = (P.get("link_model") or {}).get("artifact_sha256")
            if want and contract.sha256_file(Path(rd["path"])) != want:
                raise NodeError("model_changed", i18n.Msg("run.fail.reid_model_changed"))
            try:
                return _ReidRunner(rd["path"], rd.get("input_hw") or [256, 128])
            except Exception as e:                                      # noqa: BLE001
                raise NodeError("model_load_failed", i18n.clip(i18n.Msg("run.fail.reid_model_load_failed", error=f"{type(e).__name__}: {e}"), 600), retryable=True) from e
        mt = self.job.get("matcher") or {}
        if not mt.get("engine_path") or not Path(mt["engine_path"]).is_file():
            raise NodeError("model_artifact_missing", i18n.Msg("run.fail.appearance_engine_missing"))
        want = (P.get("link_model") or {}).get("artifact_sha256")
        if want and contract.sha256_file(Path(mt["engine_path"])) != want:
            raise NodeError("model_changed", i18n.Msg("run.fail.appearance_model_changed"))
        try:
            from clip_matcher import _TrtRunner
            return _TrtRunner(mt["engine_path"])
        except Exception as e:                                          # noqa: BLE001
            raise NodeError("model_load_failed", i18n.clip(i18n.Msg("run.fail.appearance_model_load_failed", error=f"{type(e).__name__}: {e}"), 600), retryable=True) from e

    def b_objects_deduplicate(self, n):
        objs = self.get_in(n["node_id"], "objects")
        thr = float(n["params"]["iou_threshold"])
        keep = []
        for o in sorted(objs, key=lambda o: -o["score"]):
            if all(k["label"] != o["label"] or _iou(k["bbox"], o["bbox"]) < thr for k in keep):
                keep.append(o)
        self.ports[(n["node_id"], "objects")] = keep
        return {"in": len(objs), "kept": len(keep)}

    def b_aggregate_count(self, n):
        objs = self.get_in(n["node_id"], "objects")
        frame = self.get_in(n["node_id"], "frame")
        role = n["params"]["role_id"]
        mine = [o for o in objs if o["role_id"] == role]
        scope = n["params"]["scope"]
        if scope in ("unique_tracks", "appearances"):                     # video: each incoming entry in objects is one target (linked by appearance)
            if not all(o.get("track_ref") for o in mine):
                raise NodeError("graph_error", i18n.Msg("run.fail.aggregate_needs_track", scope=str(scope)))
            value = len(mine) if scope == "unique_tracks" else sum(max(1, len(o.get("segments") or [])) for o in mine)   # appearances = sum over targets of their number of appearance segments
            merged = None
            if n["params"].get("same_identity"):                           # person identification: all incoming targets are the same one person — join the fragments' segments in time
                spans = sorted((sg["start_s"], sg["end_s"], k) for k, o in enumerate(mine) for sg in (o.get("segments") or []))
                merged = [{"start_s": m["start"], "end_s": m["end"], "tracks": sorted({mine[k]["track_ref"]["track_id"] for k in m["frags"]})}
                          for m in _merge_segments(spans, float(n["params"].get("appearance_gap_s", 2.0)))]
                value = (1 if mine else 0) if scope == "unique_tracks" else len(merged)
                self.identity_segments = merged
            self.ports[(n["node_id"], "count")] = {"role_id": role, "scope": scope, "value": value,
                                                   "input_id": frame["ref"]["input_id"], "session_id": self.run_id,
                                                   "track_refs": [o["track_ref"] for o in mine]}
            return {"value": value, "objects": len(mine), **({"identity_segments": len(merged)} if merged is not None else {})}
        self.ports[(n["node_id"], "count")] = {"role_id": role, "scope": "frame", "value": len(mine), "frame_ref": frame["ref"]}
        return {"value": len(mine)}

    def b_output_answer(self, n):
        cnt = self.get_in(n["node_id"], "count")
        objs = self.get_in(n["node_id"], "objects", required=False) or []
        frame = self.get_in(n["node_id"], "frame", required=False)
        if frame is not None and frame.get("video"):
            return self._output_video(cnt, objs, frame)
        texts = {t["object_id"]: t for t in (self.get_in(n["node_id"], "texts", required=False) or [])}
        parents = {p["object_id"]: p for p in (self.get_in(n["node_id"], "parents", required=False) or [])}
        ppreds = {p["object_id"]: p for p in (self.get_in(n["node_id"], "predicates", required=False) or [])}   # a plan that selects parents by an attribute condition: the verdict per parent
        pattrs = self.get_in(n["node_id"], "attributes", required=False) or []
        shown = lambda p: p["object_id"] in ppreds or any(o.get("parent_id") == p["object_id"] or p["object_id"] in (o.get("ambiguous_parents") or []) for o in objs)   # noqa: E731
        items, evidence = [], self._snapshot_evidence(frame)
        for p in parents.values():                                        # parents with text·plates attached (vehicles·signs) go into the result too — the targets the children's parent_ref points to.
            if shown(p):                                                  # for a plan that selects by condition, parents that are no·unknown go in too (not dropped silently)
                items.append({"kind": "detection", "object_ref": {"input_id": p["frame_ref"]["input_id"], "frame_index": p["frame_ref"]["frame_index"], "object_id": p["object_id"]},
                              "frame_ref": p["frame_ref"], "role_id": p["role_id"], "label": p["label"], "bbox": p["bbox"],
                              "score": p["score"], "score_kind": p.get("score_kind", "probability"), "model_ref": p["model_ref"]})
        for a in pattrs:
            if a["object_id"] in parents:
                items.append({"kind": "attribute", **{k: a[k] for k in ("condition_id", "object_ref", "attribute", "value", "truth", "model_ref", "score",
                                                                        "score_kind", "threshold", "reason", "reason_code") if k in a}})
        for p in parents.values():
            pr = ppreds.get(p["object_id"])
            if pr:
                items.append({"kind": "predicate", **{k: pr[k] for k in ("object_ref", "value", "condition_results", "reason", "reason_code") if k in pr}})
        for o in objs:
            d = {"kind": "detection", "object_ref": {"input_id": o["frame_ref"]["input_id"], "frame_index": o["frame_ref"]["frame_index"], "object_id": o["object_id"]},
                 "frame_ref": o["frame_ref"], "role_id": o["role_id"], "label": o["label"], "bbox": o["bbox"],
                 "score": o["score"], "score_kind": o.get("score_kind", "probability"), "model_ref": o["model_ref"]}
            if o.get("parent_id") in parents:
                d["parent_ref"] = {"input_id": o["frame_ref"]["input_id"], "frame_index": o["frame_ref"]["frame_index"], "object_id": o["parent_id"]}
            items.append(d)
            t = texts.get(o["object_id"])
            if t:
                items.append({k: t[k] for k in ("object_ref", "model_ref", "status", "text", "score", "score_kind", "reason", "reason_code") if k in t} | {"kind": "text"})
        if frame is not None:
            ev_id = f"{self.run_id}.e1"
            img = frame["image"].copy()
            for p in parents.values():
                if p["object_id"] in ppreds:                              # parents selected by condition: the verdict in color and text (true·no·unknown)
                    v = ppreds[p["object_id"]].get("value", "unknown")
                    _draw_numbered(img, p["bbox"], p["object_id"], v.upper(), COLORS[v])
                elif shown(p):
                    cv2.rectangle(img, (p["bbox"][0], p["bbox"][1]), (p["bbox"][2] - 1, p["bbox"][3] - 1), (160, 160, 160), 1)
            for o in objs:
                t = texts.get(o["object_id"])
                tag = (re.sub(r"[^0-9A-Za-z .:/-]", "*", t["text"])[:24] if t.get("status") == "read" else "?") if t else f"{o['label']} {o['score']:.2f}"
                _draw_numbered(img, o["bbox"], o["object_id"], tag, (0, 200, 255))
            self.ev_dir.mkdir(parents=True, exist_ok=True)
            if not cv2.imwrite(str(self.ev_dir / f"{ev_id}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 88]):
                raise NodeError("evidence_write_failed", i18n.Msg("run.fail.evidence_image_not_saved"), retryable=True)
            evidence.append({"spec_version": contract.SPEC_VERSION["evidence"], "evidence_id": ev_id, "run_id": self.run_id,
                             "input_id": frame["ref"]["input_id"], "frame_index": frame["ref"]["frame_index"], "pts_s": frame["ref"]["pts_s"],
                             "frame_size": {"width": frame["ref"]["width"], "height": frame["ref"]["height"]},
                             "kind": "overlay" if objs else "frame", "uri": f"/api/v1/evidence/{ev_id}"})
        items.append({"kind": "count", "role_id": cnt["role_id"], "scope": "frame", "value": cnt["value"], "complete": True,
                      "frame_ref": cnt["frame_ref"], "evidence_ids": [e["evidence_id"] for e in evidence]})
        self.result = {"items": items, "evidence": evidence}
        return {"items": len(items), "evidence": len(evidence)}

    # ── 2-3·2-4: plates·OCR·string conditions ──
    def _output_video(self, cnt, objs, frame, preds: dict | None = None, attrs: list | None = None, children: list | None = None, texts: dict | None = None):
        """Video result: for each target (tracks linked by appearance), a detection item (track_ref·representative frame) and evidence images (the representative scene, representative scenes of the other appearance segments),
        attribute·condition verdicts (if any), and counts. The appearance segments (timeline) have no place in the Data contract, so they are passed in extra.timeline (the server serves them at /timeline)."""
        v = frame["video"]
        fs = {"width": v["width"], "height": v["height"]}
        preds = preds or {}
        self.ev_dir.mkdir(parents=True, exist_ok=True)
        items, evidence, nxt = [], [], [2]                                # e1 is left empty (the summary evidence number of the photo path)

        def draw(raw, bbox, text, color, fi, pts, keep_face=False, **refs):
            if len(evidence) >= EVIDENCE_MAX or not raw or not Path(raw).is_file():
                return None
            im = cv2.imread(raw, cv2.IMREAD_COLOR)
            if im is None:
                return None
            x1, y1, x2, y2 = [int(c) for c in bbox]
            im, anon = self._face_privacy(im, [x1, y1, x2, y2], keep_face)   # identification run: blur per the run-time settings (+ a copy with everything blurred)
            ev_id = f"{self.run_id}.e{nxt[0]}"
            nxt[0] += 1
            if anon is not None:
                (self.ev_dir / f"{ev_id}.anon.json").write_text(json.dumps(self._anon_meta))
            for pic, name in ((im, f"{ev_id}.jpg"), (anon, f"{ev_id}.anon.jpg")):
                if pic is None:
                    continue
                cv2.rectangle(pic, (x1, y1), (x2 - 1, y2 - 1), color, 3)
                cv2.putText(pic, text, (x1, max(20, y1 - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.75, color, 2, cv2.LINE_AA)
                if not cv2.imwrite(str(self.ev_dir / name), pic, [cv2.IMWRITE_JPEG_QUALITY, 85]):
                    raise NodeError("evidence_write_failed", i18n.Msg("run.fail.evidence_image_not_saved"), retryable=True)
            evidence.append({"spec_version": contract.SPEC_VERSION["evidence"], "evidence_id": ev_id, "run_id": self.run_id,
                             "input_id": frame["ref"]["input_id"], "frame_index": int(fi), "pts_s": float(pts), "frame_size": fs, "kind": "overlay",
                             "uri": f"/api/v1/evidence/{ev_id}", "bbox": [int(c) for c in bbox], **refs})
            return ev_id

        ev_of, seg_ev = {}, {}
        for o in objs:                                                    # targets' representative scenes first (within the evidence cap, one is kept per target)
            pv = (preds.get(o["object_id"]) or {}).get("value")
            ref = {"input_id": o["frame_ref"]["input_id"], "frame_index": o["frame_ref"]["frame_index"], "object_id": o["object_id"]}
            tid = o["track_ref"]["track_id"]
            ev_of[o["object_id"]] = draw(o.get("_raw"), o["bbox"], f"{tid} {o['label']}{' ' + pv.upper() if pv else ''} @{o['frame_ref']['pts_s']:.1f}s",
                                         COLORS[pv] if pv else (0, 200, 255), o["frame_ref"]["frame_index"], o["frame_ref"]["pts_s"],
                                         keep_face=bool(o.get("_id_match")), object_ref=ref, track_ref=o["track_ref"])
        for o in objs:                                                    # representative scenes of the other appearance segments
            pv = (preds.get(o["object_id"]) or {}).get("value")
            for j, sg in enumerate(o.get("segments") or [], start=1):
                if sg["frame_index"] == o["frame_ref"]["frame_index"]:
                    seg_ev[(o["object_id"], j)] = ev_of[o["object_id"]]
                    continue
                seg_ev[(o["object_id"], j)] = draw(sg["raw"], sg["bbox"], f"{o['track_ref']['track_id']} #{j} {sg['start_s']:.1f}-{sg['end_s']:.1f}s",
                                                   COLORS[pv] if pv else (0, 200, 255), sg["frame_index"], sg["pts_s"],
                                                   keep_face=bool(o.get("_id_match")), track_ref=o["track_ref"])
        for o in objs:
            ref = {"input_id": o["frame_ref"]["input_id"], "frame_index": o["frame_ref"]["frame_index"], "object_id": o["object_id"]}
            items.append({"kind": "detection", "object_ref": ref, "frame_ref": o["frame_ref"], "role_id": o["role_id"], "label": o["label"],
                          "bbox": o["bbox"], "score": o["score"], "score_kind": o.get("score_kind", "probability"), "model_ref": o["model_ref"], "track_ref": o["track_ref"]})
        rep = {o["object_id"]: o for o in objs}
        for c in children or []:                                          # children (plates): frame·box of the best-caught observation + evidence crop of that plate
            cref = {"input_id": c["frame_ref"]["input_id"], "frame_index": c["frame_ref"]["frame_index"], "object_id": c["object_id"]}
            par = rep.get(c.get("parent_id"))
            pref = ({"input_id": par["frame_ref"]["input_id"], "frame_index": par["frame_ref"]["frame_index"], "object_id": par["object_id"]} if par else None)
            items.append({"kind": "detection", "object_ref": cref, "frame_ref": c["frame_ref"], "role_id": c["role_id"], "label": c["label"], "bbox": c["bbox"],
                          "score": c["score"], "score_kind": "probability", "model_ref": c["model_ref"], **({"parent_ref": pref} if pref else {})})
            top = max(c.get("_plates") or [], key=lambda q: q["score"], default=None)
            if top is not None and len(evidence) < EVIDENCE_MAX:
                ev_id = f"{self.run_id}.e{nxt[0]}"
                nxt[0] += 1
                piece, panon, pmeta = self._crop_privacy(top["crop"])         # in an identification run, faces are blurred in crops too (+ a copy with everything blurred)
                if cv2.imwrite(str(self.ev_dir / f"{ev_id}.jpg"), piece, [cv2.IMWRITE_JPEG_QUALITY, 92]) and (
                        panon is None or cv2.imwrite(str(self.ev_dir / f"{ev_id}.anon.jpg"), panon, [cv2.IMWRITE_JPEG_QUALITY, 92])):
                    if pmeta is not None:
                        (self.ev_dir / f"{ev_id}.anon.json").write_text(json.dumps(pmeta))
                    evidence.append({"spec_version": contract.SPEC_VERSION["evidence"], "evidence_id": ev_id, "run_id": self.run_id,
                                     "input_id": frame["ref"]["input_id"], "frame_index": int(c["frame_ref"]["frame_index"]), "pts_s": float(c["frame_ref"]["pts_s"]),
                                     "frame_size": fs, "kind": "crop", "uri": f"/api/v1/evidence/{ev_id}", "bbox": c["bbox"], "object_ref": cref,
                                     **({"parent_ref": pref} if pref else {}), **({"track_ref": par["track_ref"]} if par else {})})
        for c in children or []:
            t = (texts or {}).get(c["object_id"])
            if t:
                items.append({"kind": "text", **{k: t[k] for k in ("object_ref", "model_ref", "status", "text", "score", "score_kind", "reason", "reason_code") if k in t}})
        for a in attrs or []:
            items.append({"kind": "attribute", **{k: a[k] for k in ("condition_id", "object_ref", "attribute", "value", "truth", "model_ref", "score",
                                                                    "score_kind", "threshold", "reason", "reason_code") if k in a}})
        for o in objs:
            pr = preds.get(o["object_id"])
            if pr:
                items.append({"kind": "predicate", **{k: pr[k] for k in ("object_ref", "value", "condition_results", "reason", "reason_code") if k in pr}})
        counted = {r["track_id"] for r in (cnt or {}).get("track_refs") or []}
        if cnt is not None:
            evs = []
            for o in objs:
                if o["track_ref"]["track_id"] in counted:
                    evs += [e for e in [ev_of.get(o["object_id"])] + [seg_ev.get((o["object_id"], j)) for j in range(1, len(o.get("segments") or []) + 1)] if e]
            done = bool(((getattr(self, "video_info", {}) or {}).get("processed") or {}).get("complete", True)) and not _awaiting_confirmation(preds, attrs)
            c = {"kind": "count", "role_id": cnt["role_id"], "scope": cnt["scope"], "value": cnt["value"], "complete": done,   # if it stopped at a cap or there are candidates awaiting confirmation, the count is not finished
                 "evidence_ids": list(dict.fromkeys(evs))}
            for k in ("input_id", "session_id", "track_refs", "frame_ref"):
                if k in cnt:
                    c[k] = cnt[k]
            items.append(c)
        tracks = []
        for o in objs:
            pv = (preds.get(o["object_id"]) or {}).get("value")
            tracks.append({"track_ref": o["track_ref"], "object_id": o["object_id"], "label": o["label"], "match": pv,
                           "counted": (o["track_ref"]["track_id"] in counted) if cnt is not None else None,
                           **({"selected": True} if o.get("selected") else {}),
                           "first_s": o["first_pts"], "last_s": o["last_pts"], "frames_seen": o["frames_seen"], "fragments": o.get("fragments", 1),
                           "visible_s": round(sum(sg["end_s"] - sg["start_s"] for sg in o.get("segments") or []), 2),   # total visible time (dwell time)
                           "evidence_id": ev_of.get(o["object_id"]),
                           "segments": [{"start_s": sg["start_s"], "end_s": sg["end_s"], "frame_index": sg["frame_index"], "pts_s": sg["pts_s"],
                                         "bbox": sg["bbox"], "evidence_id": seg_ev.get((o["object_id"], j))}
                                        for j, sg in enumerate(o.get("segments") or [], start=1)]})
        info = getattr(self, "video_info", {}) or {}
        proc = info.get("processed") or {}
        edge = 1.5 / float(info.get("effective_fps") or 5.0)             # segments touching the start·end of the processed range are range boundaries, not 'appear·disappear'
        events = []
        for t in tracks:
            for j, sg in enumerate(t["segments"], start=1):
                at_start = proc.get("first_pts_s") is not None and sg["start_s"] <= proc["first_pts_s"] + edge
                at_end = proc.get("last_pts_s") is not None and sg["end_s"] >= proc["last_pts_s"] - edge
                events.append({"type": "appeared" if j == 1 else "reappeared", "pts_s": sg["start_s"], "track_ref": t["track_ref"], "segment": j,
                               **({"at_range_start": True} if j == 1 and at_start else {}),
                               **({"gap_s": round(sg["start_s"] - t["segments"][j - 2]["end_s"], 2)} if j > 1 else {}), "evidence_id": sg["evidence_id"]})
                if not at_end:
                    events.append({"type": "disappeared", "pts_s": sg["end_s"], "track_ref": t["track_ref"], "segment": j})
        events.sort(key=lambda e: (e["pts_s"], e["type"] != "disappeared"))
        timeline = {"input_id": frame["ref"]["input_id"], "session_id": self.run_id, "role_id": objs[0]["role_id"] if objs else (cnt or {}).get("role_id"),
                    "selection": getattr(self, "video_selection", None), "events": events[:EVENTS_MAX], "events_total": len(events),
                    "duration_s": info.get("duration_s"), "effective_fps": info.get("effective_fps"), "link": info.get("link"),
                    "appearance_gap_s": info.get("appearance_gap_s"), "scene_cuts": info.get("scene_cuts") or [], "monochrome": info.get("monochrome"),
                    "processed": info.get("processed"),
                    **({"identity": {"segments": self.identity_segments, "visible_s": round(sum(m["end_s"] - m["start_s"] for m in self.identity_segments), 2),
                                     "note": _segments_note()}} if getattr(self, "identity_segments", None) is not None else {}),
                    "count_scope": (cnt or {}).get("scope"), "tracks": tracks}
        self.result = {"items": items, "evidence": evidence, "extra": {"peak": getattr(self, "video_peak", None), "timeline": timeline}}   # extra is outside the contract
        return {"items": len(items), "evidence": len(evidence), "tracks": len(tracks)}

    def b_detect_within(self, n):
        """Plate candidates = detection on the whole photo ∪ detection on each parent (vehicle) region with an 8% margin (mapped back to original coordinates), merged by NMS.
        - The whole photo alone drops small plates' scores below the threshold (reference photo 0.33 → vehicle region 0.53), and regions alone miss things with small regions like motorcycles (seen on a street video frame).
        - Only those whose center lies inside a parent box count as that parent's children. Each parent keeps only its single highest-scoring plate
          (one plate per viewing direction — prevents the same car's stickers·lights from being caught and producing 'unknown')."""
        frame = self.get_in(n["node_id"], "frame")
        parents = self.get_in(n["node_id"], "parents")
        pd = self.job.get("plate_detector") or {}
        if not pd.get("weights_path") or not Path(pd["weights_path"]).is_file():
            raise NodeError("model_weights_missing", i18n.Msg("run.fail.plate_detector_weights_missing"))
        role, prole = n["params"]["role_id"], n["params"]["parent_role_id"]
        smin = float(n["params"]["score_min"])
        cand_parents = [p for p in parents if p["role_id"] == prole]
        if frame.get("video"):
            return self._detect_within_video(n, frame, cand_parents, pd, role, smin)
        img = frame["image"]
        h, w = img.shape[:2]
        dev = None
        cands = []
        t0 = time.time()
        if cand_parents:
            try:
                import torch
                from PIL import Image
                from transformers import AutoImageProcessor, AutoModelForObjectDetection
                from tasks.device import pinned_revision
                rev = pinned_revision((n.get("model") or {}).get("revision"))          # load at the revision pinned in the plan
                proc = AutoImageProcessor.from_pretrained(pd["hf_id"], revision=rev)
                model = AutoModelForObjectDetection.from_pretrained(pd["hf_id"], revision=rev).eval()
                dev = "cuda" if torch.cuda.is_available() else "cpu"
                model.to(dev)
            except Exception as e:                                      # noqa: BLE001
                raise NodeError("model_load_failed", i18n.clip(i18n.Msg("run.fail.plate_detector_load_failed", error=f"{type(e).__name__}: {e}"), 600), retryable=True) from e
            regions = [(None, (0, 0, w, h))]                             # the whole photo
            for par in cand_parents:
                x1, y1, x2, y2 = par["bbox"]
                mx, my = int(0.08 * (x2 - x1)), int(0.08 * (y2 - y1))
                rx1, ry1, rx2, ry2 = max(0, x1 - mx), max(0, y1 - my), min(w, x2 + mx), min(h, y2 + my)
                if rx2 - rx1 >= 8 and ry2 - ry1 >= 8:
                    regions.append((par, (rx1, ry1, rx2, ry2)))
            for i in range(0, len(regions), 16):
                batch = regions[i:i + 16]
                ims = [Image.fromarray(cv2.cvtColor(img[r[1]:r[3], r[0]:r[2]], cv2.COLOR_BGR2RGB)) for _, r in batch]
                with torch.no_grad():
                    inp = proc(images=ims, return_tensors="pt").to(dev)
                    dets = proc.post_process_object_detection(model(**inp), threshold=smin, target_sizes=[(r[3] - r[1], r[2] - r[0]) for _, r in batch])
                for (par, r), d in zip(batch, dets):
                    for sc, b in zip(d["scores"].tolist(), d["boxes"].tolist()):
                        x1, y1 = max(0, int(round(b[0])) + r[0]), max(0, int(round(b[1])) + r[1])
                        x2, y2 = min(w, int(round(b[2])) + r[0]), min(h, int(round(b[3])) + r[1])
                        if x2 > x1 and y2 > y1:
                            cands.append((float(sc), [x1, y1, x2, y2]))
        keep = []
        for sc, b in sorted(cands, key=lambda x: -x[0]):                  # merge the same plate caught twice in overlapping vehicle regions
            if all(_iou(b, k[1]) < 0.5 for k in keep):
                keep.append((sc, b))
        area = lambda b: (b[2] - b[0]) * (b[3] - b[1])
        out, ambiguous, outside, extra = [], 0, 0, 0
        taken = set()
        for sc, b in keep:
            cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
            inside = sorted([p for p in cand_parents if p["bbox"][0] <= cx < p["bbox"][2] and p["bbox"][1] <= cy < p["bbox"][3]], key=lambda p: area(p["bbox"]))
            if not inside:
                outside += 1                                            # drop those only touching the margin (the next car·signboards)
                continue
            o = {"object_id": f"{role}_{len(out) + 1}", "role_id": role, "label": "license_plate", "bbox": b,
                 "score": round(sc, 4), "model_ref": n["model"], "frame_ref": frame["ref"]}
            if len(inside) >= 2 and area(inside[1]["bbox"]) <= 1.5 * area(inside[0]["bbox"]):
                o["ambiguous_parents"] = [p["object_id"] for p in inside]
                ambiguous += 1
            else:
                if inside[0]["object_id"] in taken:                   # there is already a plate with a higher score (iterating in descending score order)
                    extra += 1
                    continue
                taken.add(inside[0]["object_id"])
                o["parent_id"] = inside[0]["object_id"]
            o["object_id"] = f"{role}_{len(out) + 1}"
            out.append(o)
        self.ports[(n["node_id"], "objects")] = out
        return {"parents": len(cand_parents), "candidates": len(cands), "kept": len(out), "outside_parents": outside, "ambiguous": ambiguous,
                "extra_per_parent_dropped": extra, "device": dev, "infer_ms": round((time.time() - t0) * 1000, 1)}

    def _detect_within_video(self, n, frame, parents, pd, role, smin):
        """Video: for each target (vehicle), looks for plates in up to 5 observation crops caught largest → one child per target (box·frame of the highest-scoring observation).
        OCR reads the plate images cut out per observation (_plates) and reaches a consensus."""
        t0, dev, n_obs, found = time.time(), None, 0, 0
        out = []
        todo = [(p, [ob for ob in (p.get("_obs_big") or p.get("_obs") or []) if ob.get("jpg")]) for p in parents]
        if any(obs for _, obs in todo):
            try:
                import torch
                from PIL import Image
                from transformers import AutoImageProcessor, AutoModelForObjectDetection
                from tasks.device import pinned_revision
                rev = pinned_revision((n.get("model") or {}).get("revision"))
                proc = AutoImageProcessor.from_pretrained(pd["hf_id"], revision=rev)
                model = AutoModelForObjectDetection.from_pretrained(pd["hf_id"], revision=rev).eval()
                dev = "cuda" if torch.cuda.is_available() else "cpu"
                model.to(dev)
            except Exception as e:                                      # noqa: BLE001
                raise NodeError("model_load_failed", i18n.clip(i18n.Msg("run.fail.plate_detector_load_failed", error=f"{type(e).__name__}: {e}"), 600), retryable=True) from e
            for par, obs in todo:
                plates = []
                ims = [cv2.imdecode(np.frombuffer(ob["jpg"], np.uint8), cv2.IMREAD_COLOR) for ob in obs]
                good = [(ob, im) for ob, im in zip(obs, ims) if im is not None]
                n_obs += len(good)
                for i in range(0, len(good), 16):
                    batch = good[i:i + 16]
                    with torch.no_grad():
                        inp = proc(images=[Image.fromarray(cv2.cvtColor(im, cv2.COLOR_BGR2RGB)) for _, im in batch], return_tensors="pt").to(dev)
                        dets = proc.post_process_object_detection(model(**inp), threshold=smin, target_sizes=[im.shape[:2] for _, im in batch])
                    for (ob, im), d in zip(batch, dets):
                        lx1, ly1, lx2, ly2 = ob["bbox"]
                        best = None
                        for sc, b in zip(d["scores"].tolist(), d["boxes"].tolist()):
                            x1, y1, x2, y2 = max(0, int(round(b[0]))), max(0, int(round(b[1]))), min(im.shape[1], int(round(b[2]))), min(im.shape[0], int(round(b[3])))
                            cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
                            if x2 > x1 and y2 > y1 and lx1 <= cx < lx2 and ly1 <= cy < ly2 and (best is None or sc > best[0]):   # the top score among those whose center is inside that target's box
                                best = (float(sc), [x1, y1, x2, y2])
                        if best:
                            (ox, oy), sca = ob.get("origin", [0, 0]), float(ob.get("scale", 1.0)) or 1.0
                            x1, y1, x2, y2 = best[1]
                            plates.append({"score": best[0], "crop": im[y1:y2, x1:x2].copy(), "fi": ob["fi"], "pts": ob["pts"],
                                           "bbox": _in_frame([int(ox + x1 / sca), int(oy + y1 / sca), int(np.ceil(ox + x2 / sca)), int(np.ceil(oy + y2 / sca))], frame)})
                if not plates:
                    continue
                found += 1
                top = max(plates, key=lambda q: q["score"])
                tid = par["track_ref"]["track_id"]
                out.append({"object_id": f"{role}_{tid}", "role_id": role, "label": "license_plate", "bbox": top["bbox"], "score": round(top["score"], 4),
                            "model_ref": n["model"], "parent_id": par["object_id"],
                            "frame_ref": {**par["frame_ref"], "frame_index": int(top["fi"]), "pts_s": float(top["pts"])},
                            "_plates": plates})
        self.ports[(n["node_id"], "objects")] = out
        return {"parents": len(parents), "observations": n_obs, "kept": len(out), "parents_without_plate": len(parents) - found, "device": dev,
                "infer_ms": round((time.time() - t0) * 1000, 1)}

    def _ocr_engines(self):
        """Two text recognizers (multilingual·Korean) — built only once. Also gives the locations of the text detection·orientation models directly: if not given, RapidOCR looks for the package's default files,
        and if those are missing it tries to download them during the run. Low-scoring readings are also accepted (Global.text_score 0) — whether to drop them is decided by this runner's thresholds."""
        if getattr(self, "_ocr", None) is None:
            ocr = self.job.get("ocr") or {}
            aux = ocr.get("aux") or {}
            extra = {k: v for k, v in (("Det.model_path", (aux.get("det") or {}).get("path")), ("Cls.model_path", (aux.get("cls") or {}).get("path"))) if v}
            try:
                from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR
                multi = RapidOCR(params={"Global.log_level": "error", "Global.text_score": 0.0, **extra, "Rec.model_path": ocr["models"]["multi"]["path"]})
                korean = RapidOCR(params={"Global.log_level": "error", "Global.text_score": 0.0, **extra, "Rec.ocr_version": OCRVersion.PPOCRV5,
                                          "Rec.lang_type": LangRec.KOREAN, "Rec.model_type": ModelType.MOBILE, "Rec.model_path": ocr["models"]["korean"]["path"]})
            except Exception as e:                                      # noqa: BLE001
                raise NodeError("ocr_load_failed", i18n.clip(i18n.Msg("run.fail.ocr_load_failed", error=f"{type(e).__name__}: {e}"), 600), retryable=True) from e
            self._ocr = (multi, korean)
        return self._ocr

    def _text_lines(self, img, smin: float) -> list:
        """Text line locations in one image [(score, four corners float32 4×2)]. Calls the detection model directly — going through RapidOCR's call re-sorts only the boxes
        into reading order while the scores stay as they are, so lines and scores get mismatched (confirmed in 3.9.2). The threshold is also applied only here
        (RapidOCR's internal default 0.5 filtered first, so lowering the plan's threshold found nothing more). Images whose long side exceeds 2000 are shrunk first."""
        multi, _ = self._ocr_engines()
        h, w = img.shape[:2]
        k = min(1.0, 2000.0 / max(h, w))
        src = cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1.0 else img
        try:
            det = multi.text_det
            det.postprocess_op.box_thresh = float(smin)
            x = det.get_preprocess(max(src.shape[:2]))(src)
            if x is None:
                return []
            boxes, scores = det.postprocess_op(det.session(x), (src.shape[0], src.shape[1]))
        except Exception as e:                                          # noqa: BLE001  if the package's internal names change, stop here instead of going quietly wrong
            raise NodeError("ocr_failed", i18n.clip(i18n.Msg("run.fail.text_location_failed", error=f"{type(e).__name__}: {e}"), 600), retryable=True) from e
        return [(float(sc), np.asarray(q, np.float32) / k) for q, sc in zip(boxes, scores) if float(sc) >= smin]

    @staticmethod
    def _reading_order(items: list, box=lambda it: it[1]) -> list:
        """Reading order: those whose vertical centers overlap are grouped into one line (top → bottom), and within a line left → right.
        Sorting by the top edge alone flips pieces of the same line over a 1-pixel difference."""
        rows = []
        for it in sorted(items, key=lambda it: (box(it)[1] + box(it)[3]) / 2):
            b = box(it)
            cy, hh = (b[1] + b[3]) / 2, b[3] - b[1]
            if rows and abs(cy - rows[-1][0]) <= 0.5 * min(hh, rows[-1][1]):
                rows[-1][2].append(it)
            else:
                rows.append((cy, hh, [it]))
        return [it for _, _, row in rows for it in sorted(row, key=lambda it: box(it)[0])]

    def b_detect_text(self, n):
        """Finds the locations of text lines. One object = one text line (label 'text') — reading is done by ocr.text.
        Searched once over the whole frame (lines are caught whole). Given parents, they are linked by the same rules as plates: a line is a child of the parent containing its center,
        lines only touching the margin are dropped, and if it falls inside two or more parents of similar size it is not decided whose it is (ambiguous_parents → the condition verdict is unknown).
        Parents that got no text at all from the whole frame have just their box looked at again (small text) — the enlarged image is padded so the detection model does not enlarge it once more.
        (Looking only at the cropped and enlarged parent box split one line into word fragments and gave text in the margin outside the box to that parent.)"""
        nid, P = n["node_id"], n["params"]
        frame = self.get_in(nid, "frame")
        if frame.get("video"):
            raise NodeError("block_not_supported", i18n.Msg("run.fail.video_text_lines_not_supported"))
        role, prole = P["role_id"], P.get("parent_role_id")
        parents = [p for p in (self.get_in(nid, "parents", required=False) or []) if p["role_id"] == prole] if prole else None
        if not ((self.job.get("ocr") or {}).get("aux") or {}).get("det", {}).get("path"):
            raise NodeError("ocr_model_missing", i18n.Msg("run.fail.text_locator_missing"))
        img = frame["image"]
        h, w = img.shape[:2]
        smin, cap = float(P["score_min"]), int(P.get("max_regions") or 200)
        t0 = time.time()

        def boxed(lines, k=1.0, off=(0, 0)):                             # corners → (score, upright box, corners) in original coordinates
            out = []
            for sc, q in lines:
                q = q / k + np.float32(off)
                x1, y1 = max(0, int(np.floor(q[:, 0].min()))), max(0, int(np.floor(q[:, 1].min())))
                x2, y2 = min(w, int(np.ceil(q[:, 0].max()))), min(h, int(np.ceil(q[:, 1].max())))
                if x2 - x1 >= 4 and y2 - y1 >= 4:
                    out.append((sc, [x1, y1, x2, y2], [[round(float(a), 1), round(float(b), 1)] for a, b in q]))
            return out

        found = boxed(self._text_lines(img, smin)) if (parents is None or parents) else []
        rechecked = 0
        if parents:
            area = lambda b: (b[2] - b[0]) * (b[3] - b[1])               # noqa: E731

            def owners(b):                                              # parents containing the line's center (smallest first)
                cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
                return sorted([p for p in parents if p["bbox"][0] <= cx < p["bbox"][2] and p["bbox"][1] <= cy < p["bbox"][3]], key=lambda p: area(p["bbox"]))
            has = {p["object_id"] for _, b, _ in found for p in owners(b)}
            for par in parents:                                         # only parents that got no text from the whole frame have their box looked at again
                if par["object_id"] in has:
                    continue
                x1, y1, x2, y2 = par["bbox"]
                mx, my = int(0.08 * (x2 - x1)), int(0.08 * (y2 - y1))
                rx1, ry1, rx2, ry2 = max(0, x1 - mx), max(0, y1 - my), min(w, x2 + mx), min(h, y2 + my)
                crop = img[ry1:ry2, rx1:rx2]
                if crop.shape[0] < 8 or crop.shape[1] < 8:
                    continue
                k = min(4.0, max(1.0, 256.0 / min(crop.shape[:2])))      # small boxes are enlarged (text a few pixels tall cannot be found)
                big = cv2.resize(crop, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC) if k > 1.0 else crop
                side = 736                                               # the detection model enlarges by itself when the short side is smaller than this — padding prevents that enlargement
                canvas = np.full((max(side, big.shape[0]), max(side, big.shape[1]), 3), [int(v) for v in big.reshape(-1, 3).mean(0)], np.uint8)
                canvas[:big.shape[0], :big.shape[1]] = big
                rechecked += 1
                found += boxed(self._text_lines(canvas, smin), k, (rx1, ry1))
        keep = []
        for it in sorted(found, key=lambda x: -x[0]):                     # merge the same line caught twice because re-examined regions overlap
            if all(_iou(it[1], k2[1]) < 0.5 for k2 in keep):
                keep.append(it)
        dropped, outside, ambiguous, rows = max(0, len(keep) - cap), 0, 0, []
        for sc, b, quad in keep[:cap]:
            o = {"role_id": role, "label": "text", "bbox": b, "score": round(sc, 4), "score_kind": "probability",
                 "model_ref": n["model"], "frame_ref": frame["ref"], "_quad": quad}
            if parents is not None:
                ins = owners(b) if parents else []
                if not ins:
                    outside += 1                                        # text outside the parent box (margin·other things) does not belong to that parent
                    continue
                if len(ins) >= 2 and area(ins[1]["bbox"]) <= 1.5 * area(ins[0]["bbox"]):
                    o["ambiguous_parents"] = [p["object_id"] for p in ins]
                    ambiguous += 1
                else:
                    o["parent_id"] = ins[0]["object_id"]
            rows.append((sc, b, o))
        out = []
        for i, (_, _, o) in enumerate(self._reading_order(rows)):
            out.append({"object_id": f"{role}_{i + 1}", **o})
        self.ports[(nid, "objects")] = out
        return {"regions": len(out), "dropped": dropped, "outside_parents": outside, "ambiguous": ambiguous,
                "searched": 1 + rechecked if (parents is None or parents) else 0, "rechecked_parents": rechecked, "ms": int(1000 * (time.time() - t0))}

    def b_ocr_text(self, n):
        frame = self.get_in(n["node_id"], "frame")
        objs = self.get_in(n["node_id"], "objects")
        smin, cmin = float(n["params"]["score_min"]), int(n["params"]["min_chars"])
        texts = []
        if objs:
            multi, korean = self._ocr_engines()

        def quad_crop(img, quad):                                        # straighten tilted text lines. Lay vertically long lines on their side
            q = np.asarray(quad, np.float32)
            wd = int(round(max(np.linalg.norm(q[0] - q[1]), np.linalg.norm(q[2] - q[3]))))
            ht = int(round(max(np.linalg.norm(q[0] - q[3]), np.linalg.norm(q[1] - q[2]))))
            if wd < 6 or ht < 4:
                return None
            M = cv2.getPerspectiveTransform(q, np.float32([[0, 0], [wd, 0], [wd, ht], [0, ht]]))
            c = cv2.warpPerspective(img, M, (wd, ht), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
            return np.ascontiguousarray(np.rot90(c)) if ht > 1.5 * wd else c

        def read(crop, t):                                               # one plate image → text item (read·unreadable)
            if crop is None or crop.size == 0 or crop.shape[0] < 4 or crop.shape[1] < 6:
                return {**t, "status": "unreadable", "text": None, "reason": i18n.forms(KO["Runner.b_ocr_text.read.1"], i18n.Msg("run.reason.ocr_region_too_small")),
                        "reason_code": "region_missing"}
            s = max(1.0, 64 / crop.shape[0])
            crop = cv2.resize(crop, None, fx=s, fy=s, interpolation=cv2.INTER_CUBIC)
            got = {}
            for name, eng in (("multi", multi), ("korean", korean)):
                r = eng(crop, use_det=False, use_cls=False, use_rec=True)
                txt = "".join(r.txts or []) if getattr(r, "txts", None) else ""
                sc = float(min(r.scores)) if getattr(r, "scores", None) else 0.0
                got[name] = (txt, sc)
            ko_txt, ko_sc = got["korean"]
            name = "korean" if HANGUL.search(ko_txt) and ko_sc >= smin else "multi"
            txt, sc = got[name]
            nt = norm_text(txt)
            base = {**t, "score": round(sc, 4), "score_kind": "probability", "engine": name}
            if sc < smin:
                return {**base, "status": "unreadable", "text": None, "raw": txt,
                        "reason": i18n.forms(f"{KO['Runner.b_ocr_text.read.2']}{sc:.2f}{KO['Runner.b_ocr_text.read.3']}{smin}{KO['Runner.b_ocr_text.read.4']}", i18n.Msg("run.reason.ocr_low_score", score=f"{sc:.2f}", min=str(smin))),
                        "reason_code": "ocr_low_confidence"}
            if len(nt) < cmin:
                return {**base, "status": "unreadable", "text": None, "raw": txt,
                        "reason": i18n.forms(f"{KO['Runner.b_ocr_text.read.5']}{len(nt)}{KO['Runner.b_ocr_text.read.6']}{cmin}{KO['Runner.b_ocr_text.read.7']}", i18n.Msg("run.reason.ocr_too_few_chars", count=str(len(nt)), min=str(cmin))),
                        "reason_code": "format_mismatch"}
            return {**base, "status": "read", "text": txt.strip()}

        img = frame["image"]
        for o in objs:
            ref = {"input_id": frame["ref"]["input_id"], "frame_index": int(o["frame_ref"].get("frame_index", 0)), "object_id": o["object_id"]}
            t = {"object_id": o["object_id"], "object_ref": ref, "model_ref": n["model"]}
            if "_plates" not in o:                                       # photo: that box once (for a text line, the straightened image)
                x1, y1, x2, y2 = o["bbox"]
                texts.append(read(quad_crop(img, o["_quad"]) if o.get("_quad") else img[y1:y2, x1:x2], t))
                continue
            reads = [read(q["crop"], t) for q in o["_plates"]]            # video: read per observation and reach a consensus
            ok = [r for r in reads if r["status"] == "read"]
            tally = defaultdict(list)
            for r in ok:
                tally[norm_text(r["text"])].append(r)
            if not ok:
                best = max(reads, key=lambda r: r.get("score", 0.0))
                texts.append({**best, "reason": i18n.forms(f"{i18n.ko_text(best['reason'])}{KO['Runner.b_ocr_text.1']}{len(reads)}{KO['Runner.b_ocr_text.2']}",
                                                           i18n.Msg("run.reason.ocr_none_read", reason=best["reason"], count=str(len(reads))))})
                continue
            top = max(tally.values(), key=lambda rs: (len(rs), max(r["score"] for r in rs)))
            if len(top) == 1 and len(tally) > 1:                         # read differently in every scene with no overlapping readings — none is chosen
                seen = " / ".join(sorted(r["text"] for r in ok)[:4])
                texts.append({**t, "status": "unreadable", "text": None, "score": round(max(r["score"] for r in ok), 4), "score_kind": "probability",
                              "reason": i18n.forms(f"{KO['Runner.b_ocr_text.3']}{seen}{KO['Runner.b_ocr_text.4']}{len(reads)}{KO['Runner.b_ocr_text.5']}",
                                                   i18n.Msg("run.reason.ocr_observations_disagree", seen=str(seen), count=str(len(reads)))),
                              "reason_code": "observations_disagree"})
                continue
            pick = max(top, key=lambda r: r["score"])
            texts.append({**pick, "votes": {"agree": len(top), "read": len(ok), "observations": len(reads)}})
        self.ports[(n["node_id"], "texts")] = texts
        return {"read": sum(1 for t in texts if t["status"] == "read"), "unreadable": sum(1 for t in texts if t["status"] == "unreadable")}

    def b_predicate_text(self, n):
        texts = self.get_in(n["node_id"], "texts")
        preds = []
        if n["params"].get("join_by_parent"):                           # a phrase spanning several lines (or split fragments) written on one target: also compare against the text joined in reading order
            par = {o["object_id"]: o.get("parent_id") for o in (self.get_in(n["node_id"], "objects", required=False) or [])}
            groups = defaultdict(list)
            for t in texts:                                              # texts is in the order of the text line objects (reading order) as-is
                if par.get(t["object_id"]) and t["status"] == "read":
                    groups[par[t["object_id"]]].append(t["text"])

            def spaced(v, cs):                                           # keep spaces between words (symbols become spaces) — text joined across lines is compared word by word
                u = " ".join(re.sub(r"[^\w\s]|_", " ", unicodedata.normalize("NFKC", str(v or ""))).split())
                return u if cs else u.upper()
            for pid, lines in groups.items():
                if len(lines) < 2:
                    continue
                hits = []
                for c in n["params"]["conditions"]:                      # multi-word values only — single-word values do not join lines ('1' and '2' must not join into '12')
                    a, b = spaced(" ".join(lines), c["case_sensitive"]), spaced(c["value"], c["case_sensitive"])
                    if " " in b and ((b in a) if c["operator"] == "contains" else (a == b)):
                        hits.append({"condition_id": c["condition_id"], "value": "true"})
                if hits:
                    preds.append({"object_id": f"{pid}:lines", "joined_parent": pid, "value": "true", "condition_results": hits})
        for t in texts:
            results = []
            for c in n["params"]["conditions"]:
                if t["status"] != "read":
                    results.append({"condition_id": c["condition_id"], "value": UNKNOWN,
                                    "reason": i18n.forms(f"{KO['Runner.b_predicate_text.1']}{i18n.ko_text(t['reason'])}", i18n.Msg("run.reason.ocr_unreadable", reason=t["reason"])),
                                    "reason_code": t["reason_code"]})
                    continue
                a, b = norm_text(t["text"], c["case_sensitive"]), norm_text(c["value"], c["case_sensitive"])
                hit = (b in a) if c["operator"] == "contains" else (a == b)
                results.append({"condition_id": c["condition_id"], "value": "true" if hit else "false"})
            v = t_all(r["value"] for r in results)
            p = {"object_id": t["object_id"], "object_ref": t["object_ref"], "value": v, "condition_results": results}
            if v == UNKNOWN:
                u = next(r for r in results if r["value"] == UNKNOWN)
                p.update(reason=u["reason"], reason_code=u["reason_code"])
            preds.append(p)
        self.ports[(n["node_id"], "predicates")] = preds
        return {v: sum(1 for p in preds if p["value"] == v) for v in ("true", "false", "unknown")}

    def b_match_parent(self, n):
        """For each output target, collects the leaves (condition → three-valued) and evaluates the expression. Own attributes = only observations of the same object from attribute.clip, child text = any over the children."""
        P = n["params"]
        parents = [o for o in self.get_in(n["node_id"], "objects") if o["role_id"] == P["role_id"]]
        children = self.get_in(n["node_id"], "children", required=False) or []
        preds = {p["object_id"]: p for p in (self.get_in(n["node_id"], "predicates", required=False) or [])}
        attrs = {}
        for a in self.get_in(n["node_id"], "attributes", required=False) or []:
            attrs[(a["object_id"], a["condition_id"])] = a
        kids, amb = defaultdict(list), defaultdict(list)
        for c in children:
            if c.get("parent_id"):
                kids[c["parent_id"]].append(c)
            for pid in c.get("ambiguous_parents") or []:
                amb[pid].append(c["object_id"])
        joined = defaultdict(set)                                        # conditions matched in the parent's joined line text (join_by_parent of predicate.text)
        for p in preds.values():
            if p.get("joined_parent"):
                joined[p["joined_parent"]] |= {r["condition_id"] for r in p["condition_results"] if r["value"] == "true"}
        as_text = P.get("child_kind") == "text"
        result_of = lambda oid, cid: next((r for r in (preds.get(oid) or {}).get("condition_results", []) if r["condition_id"] == cid), None)   # noqa: E731
        out = []
        for par in parents:
            leaf, why = {}, {}
            for cid in P.get("self_conditions") or []:
                a = attrs.get((par["object_id"], cid))
                if a is None:
                    leaf[cid], why[cid] = UNKNOWN, ("region_missing", i18n.forms(KO["Runner.b_match_parent.1"], i18n.Msg("run.reason.no_attribute_judgment")))
                else:
                    leaf[cid] = a["truth"]
                    if a["truth"] == UNKNOWN:
                        why[cid] = (a.get("reason_code") or "attribute_low_confidence",
                                    a.get("reason") or i18n.forms(KO["Runner.b_match_parent.2"], i18n.Msg("run.reason.attribute_not_judged")))
            for cid in P.get("self_text_conditions") or []:              # when the output target is a text line: that line's own text conditions
                pr = preds.get(par["object_id"])
                r = next((x for x in pr["condition_results"] if x["condition_id"] == cid), None) if pr else None
                if r is None:
                    leaf[cid], why[cid] = UNKNOWN, ("text_not_read", i18n.forms(KO["Runner.b_match_parent.3"], i18n.Msg("run.reason.no_text_line_reading")))
                else:
                    leaf[cid] = r["value"]
                    if r["value"] == UNKNOWN:
                        why[cid] = (r.get("reason_code") or "ocr_low_confidence",
                                    r.get("reason") or i18n.forms(KO["Runner.b_match_parent.4"], i18n.Msg("run.reason.text_not_read")))
            for cid in P.get("child_conditions") or []:
                ks = kids.get(par["object_id"], [])
                shared = [r for r in (result_of(oid, cid) for oid in amb.get(par["object_id"], [])) if r]   # a line where it overlaps another target — it might belong to this target
                if not ks:
                    leaf[cid] = UNKNOWN
                    if as_text:
                        why[cid] = (("parent_ambiguous", i18n.forms(KO["Runner.b_match_parent.5"], i18n.Msg("run.reason.text_spans_targets")))
                                    if amb.get(par["object_id"])
                                    else ("text_not_found", i18n.forms(KO["Runner.b_match_parent.6"], i18n.Msg("run.reason.text_not_found_on_target"))))
                    else:
                        why[cid] = (("parent_ambiguous", i18n.forms(KO["Runner.b_match_parent.7"], i18n.Msg("run.reason.plate_spans_vehicles")))
                                    if amb.get(par["object_id"])
                                    else ("plate_not_found", i18n.forms(KO["Runner.b_match_parent.8"], i18n.Msg("run.reason.plate_not_found_on_vehicle"))))
                    continue
                rs = [next(r for r in preds[k["object_id"]]["condition_results"] if r["condition_id"] == cid) for k in ks if k["object_id"] in preds]
                leaf[cid] = t_any(r["value"] for r in rs) if rs else UNKNOWN
                if as_text and leaf[cid] != "true" and cid in joined.get(par["object_id"], ()):
                    leaf[cid] = "true"                                    # not in any single line, but joining this target's lines in reading order gives the phrase
                if as_text and leaf[cid] == "false" and any(r["value"] != "false" for r in shared):
                    leaf[cid], why[cid] = UNKNOWN, ("parent_ambiguous", i18n.forms(KO["Runner.b_match_parent.9"],
                                                                                   i18n.Msg("run.reason.text_in_overlap")))
                elif leaf[cid] == UNKNOWN:
                    u = next((r for r in rs if r["value"] == UNKNOWN), None)
                    why[cid] = (u["reason_code"], u["reason"]) if u else (("text_not_read", i18n.forms(KO["Runner.b_match_parent.10"], i18n.Msg("run.reason.no_text_judgment"))) if as_text
                                                                          else ("plate_not_found", i18n.forms(KO["Runner.b_match_parent.11"], i18n.Msg("run.reason.no_plate_judgment"))))
            v = evaluate_match(P["match"], leaf)
            order = list(P.get("self_conditions") or []) + list(P.get("self_text_conditions") or []) + list(P.get("child_conditions") or [])
            cr = [{"condition_id": cid, "value": leaf[cid], **({"reason": why[cid][1], "reason_code": why[cid][0]} if leaf[cid] == UNKNOWN else {})}
                  for cid in order]
            p = {"object_id": par["object_id"], "object_ref": {"input_id": par["frame_ref"]["input_id"], "frame_index": int(par["frame_ref"].get("frame_index", 0)),
                                                               "object_id": par["object_id"]},
                 "value": v, "condition_results": cr}
            if v == UNKNOWN:
                u = next((r for r in cr if r["value"] == UNKNOWN), None) or {"reason": i18n.forms(KO["Runner.b_match_parent.12"], i18n.Msg("run.reason.insufficient")),
                                                                              "reason_code": "insufficient"}
                p.update(reason=u["reason"], reason_code=u["reason_code"])
            out.append(p)
        self.ports[(n["node_id"], "predicates")] = out
        return {v: sum(1 for p in out if p["value"] == v) for v in ("true", "false", "unknown")}

    def b_select_track(self, n):
        """Selected-target condition: the target marked by track.video is true, the rest false. If it could not be found again in that scene, all are unknown (selection_not_found).
        Incoming attribute verdicts (attributes), if any, are merged into the output as-is."""
        P = n["params"]
        objs = [o for o in self.get_in(n["node_id"], "objects") if o["role_id"] == P["role_id"]]
        items = list(self.get_in(n["node_id"], "attributes", required=False) or [])
        st = getattr(self, "video_selection", None) or {"matched": False}
        c = {"condition_id": P["condition_id"], "attribute": P["attribute"]}
        for o in objs:
            if not st.get("matched"):
                truth, main, why = UNKNOWN, None, ("selection_not_found", i18n.forms(
                    f"{KO['Runner.b_select_track.1']}{P['selection']['pts_s']:.1f}{KO['Runner.b_select_track.2']}",
                    i18n.Msg("run.reason.selection_not_found", pts=f"{P['selection']['pts_s']:.1f}")))
            else:
                hit = bool(o.get("selected"))
                truth = "true" if hit else "false"
                main = ({"label": o["track_ref"]["track_id"], "prob": st["iou"]}, SELECT_IOU) if hit else None
                why = None
            if P["operator"] == "not_equals":
                truth = t_not(truth)
            items.append(self._attr_item(n, o, c, truth, main, why, score_kind="heuristic"))
        self.ports[(n["node_id"], "attributes")] = items
        return {"objects": len(objs), "matched": bool(st.get("matched")), "track_id": st.get("track_id"), "iou": st.get("iou")}

    def b_attribute_color(self, n):
        """Object color: three-valued per condition from pixel color ratios. Photos once per object, videos by majority vote over several observation crops per target."""
        frame = self.get_in(n["node_id"], "frame")
        objs = self.get_in(n["node_id"], "objects")
        P = n["params"]
        targets = [o for o in objs if o["role_id"] == P["role_id"]]
        video = bool(frame.get("video"))
        pmin, amax = float(P["present_min"]), float(P["absent_max"])
        items, t0, n_obs = [], time.time(), 0

        def judge(img, bbox) -> dict:                                   # one observation → {condition: (value, (result, threshold)|None, reason|None)}
            fr, npx = _pixel_colors(img, bbox)
            out = {}
            if npx < 200:
                for c in P["conditions"]:
                    out[c["condition_id"]] = (UNKNOWN, None, ("region_missing", i18n.forms(KO["Runner.b_attribute_color.judge.1"], i18n.Msg("run.reason.color_too_few_pixels"))))
                return out
            top = sorted(fr, key=lambda k: -fr[k])
            ratios = "·".join(f"{k} {fr[k]:.0%}" for k in top[:3] if fr[k] >= 0.03)
            desc = KO["Runner.b_attribute_color.judge.2"] + ratios
            for c in P["conditions"]:
                truths, reason, main = [], None, None
                for part in c["parts"]:
                    want = "gray" if part["label"] == "silver" else part["label"]
                    f = fr.get(want, 0.0)
                    if f >= pmin and want in top[:2]:
                        v = "true"
                    elif f < amax:
                        v = "false"
                    else:
                        v = UNKNOWN
                        reason = reason or ("attribute_low_confidence", i18n.forms(
                            f"'{part['label']}{KO['Runner.b_attribute_color.judge.3']}{f:.0%}{KO['Runner.b_attribute_color.judge.4']}{pmin:.0%}{KO['Runner.b_attribute_color.judge.5']}{amax:.0%}{KO['Runner.b_attribute_color.judge.6']}{desc}",
                            i18n.Msg("run.reason.color_unsure", label=str(part['label']), share=f"{f:.0%}", present_min=f"{pmin:.0%}", absent_max=f"{amax:.0%}",
                                     desc=i18n.Msg("run.reason.part.color_ratios", ratios=str(ratios)))))
                    main = ({"label": "+".join([k for k in top[:2] if fr[k] >= pmin] or top[:1]), "prob": round(f, 4)}, pmin)   # value = colors at or above the threshold (two-colored fur is black+brown)
                    truths.append(t_not(v) if part["negate"] else v)
                truth = t_all(truths)
                if c["operator"] == "not_equals":
                    truth = t_not(truth)
                out[c["condition_id"]] = (truth, main, reason or ("unmeasured", i18n.forms(f"{desc}{KO['Runner.b_attribute_color.judge.7']}",
                                                                                         i18n.Msg("run.reason.color_unmeasured",
                                                                                                  desc=i18n.Msg("run.reason.part.color_ratios", ratios=str(ratios))))))
            return out

        for o in targets:
            if not video:
                per = [judge(frame["image"], o["bbox"])]
            else:
                per = []
                for ob in (o.get("_obs") or []):
                    im = cv2.imdecode(np.frombuffer(ob["jpg"], np.uint8), cv2.IMREAD_COLOR) if ob.get("jpg") else None
                    if im is not None:
                        per.append(judge(im, ob["bbox"]))
                n_obs += len(per)
            for c in P["conditions"]:
                got = [p[c["condition_id"]] for p in per]
                res = got[0] if not video and got else self._vote_cond(c, got)
                items.append(self._attr_item(n, o, c, *res, score_kind="heuristic"))
        self.ports[(n["node_id"], "attributes")] = items
        return {"objects": len(targets), "judged": len(items), "ms": round((time.time() - t0) * 1000, 1), **({"observations": n_obs} if video else {}),
                **{v: sum(1 for i in items if i["truth"] == v) for v in ("true", "false", "unknown")}}

    def b_attribute_clip(self, n):
        """Builds the domain groups into a query npz (make_query — text embeddings are cached) and judges with the search runner's ClipMatcher → three-valued per condition.
        Photo: once per object. Video (frame is source.video): judges several observation crops (up to 5) per target and takes the majority — if split, unknown (observations_disagree)."""
        frame = self.get_in(n["node_id"], "frame")
        objs = self.get_in(n["node_id"], "objects")
        P = n["params"]
        mt = self.job.get("matcher") or {}
        dom = self.job.get("domain_groups") or {}
        regions = self.job.get("domain_regions") or {}
        if P["target_type"] == "object":                               # things that are not people·vehicles: one color group, one region of the whole box
            from tasks import attributes as _attrs
            dom, regions = _attrs.object_groups(P.get("object_noun") or "object"), {"full": 1.0}
        targets = [o for o in objs if o["role_id"] == P["role_id"]]
        video = bool(frame.get("video"))
        needed = []
        for c in P["conditions"]:
            for part in c["parts"]:
                if part["group"] not in needed:
                    needed.append(part["group"])
        items, t0, n_obs = [], time.time(), 0
        if targets:
            if not mt.get("engine_path") or not Path(mt["engine_path"]).is_file():
                raise NodeError("model_artifact_missing", i18n.Msg("run.fail.attribute_matcher_engine_missing"))
            want = (n.get("model") or {}).get("artifact_sha256")
            if want and contract.sha256_file(Path(mt["engine_path"])) != want:
                raise NodeError("model_changed", i18n.Msg("run.fail.attribute_matcher_changed"))
            groups = []
            for g in needed:
                G = dom.get(g) or {}
                if not G.get("labels"):
                    raise NodeError("domain_group_missing", i18n.Msg("run.fail.domain_group_missing", group=str(g)))
                groups.append({"name": g, "region": G.get("region", "full"), "template": G["template"], "labels": G["labels"], "target": G["labels"][0],
                               **({"min_prob": G["min_prob"]} if G.get("min_prob") is not None else {})})
            spec = {"query_id": self.run_id, "model": mt["hf_id"], "target_type": P["target_type"], "groups": groups,
                    "match_rule": {"min_groups": 1, "min_prob": 0.5},
                    "domain_runtime": {"targets": {P["target_type"]: {"regions": regions}}}}
            vf = P.get("verifier")
            vprefix = (re.sub(r"[^A-Za-z0-9._-]+", "__", vf["hf_id"]) + "__") if vf else None
            npz = self._query_npz(spec, [(vprefix, vf["hf_id"])] if vf else [])
            try:
                from clip_matcher import ClipMatcher
                cm = ClipMatcher(mt["engine_path"], str(npz))
            except Exception as e:                                      # noqa: BLE001
                raise NodeError("model_load_failed", i18n.clip(i18n.Msg("run.fail.attribute_matcher_load_failed", error=f"{type(e).__name__}: {e}"), 600), retryable=True) from e
            vgroups = set((vf or {}).get("groups") or [])
            vm = None
            if vf and vgroups:                                          # only the groups that were more accurate in the quantitative evaluation are overwritten with the ViT-L verdict (search chain groups policy)
                try:
                    from tasks.device import pinned_revision
                    vm = ClipMatcher(None, str(npz), runner=_TorchClipRunner(vf["hf_id"], pinned_revision(vf.get("revision"))), prefix=vprefix)
                except Exception as e:                                  # noqa: BLE001
                    raise NodeError("model_load_failed", i18n.clip(i18n.Msg("run.fail.attribute_verifier_load_failed", error=f"{type(e).__name__}: {e}"), 600), retryable=True) from e
            minp = {g["name"]: float(g.get("min_prob", 0.5)) for g in groups}
            tt = P["target_type"]

            def judge(img, boxes):                                      # boxes of one image → per box {condition: (value, (result, threshold)|None, reason|None)}
                res = cm.match_many(img, boxes, [tt] * len(boxes))
                if vm is not None:
                    for r1, r2 in zip(res, vm.match_many(img, boxes, [tt] * len(boxes))):
                        for g in vgroups:
                            if g in (r2.get("groups") or {}):
                                r1.setdefault("groups", {})[g] = {**r2["groups"][g], "by": "verifier"}
                            elif g in (r2.get("unjudged") or []):
                                (r1.get("groups") or {}).pop(g, None)
                                r1["unjudged"] = sorted(set(r1.get("unjudged") or []) | {g})
                return [self._cond_truths(P, r, minp) for r in res]

            if not video:
                for o, per in zip(targets, judge(frame["image"], [o["bbox"] for o in targets])):
                    for c in P["conditions"]:
                        items.append(self._attr_item(n, o, c, *per[c["condition_id"]]))
            else:
                for o in targets:
                    obs = [ob for ob in (o.get("_obs") or []) if ob.get("jpg")]
                    pers = []
                    for ob in obs:
                        im = cv2.imdecode(np.frombuffer(ob["jpg"], np.uint8), cv2.IMREAD_COLOR)
                        if im is not None:
                            pers.append(judge(im, [ob["bbox"]])[0])
                    n_obs += len(pers)
                    for c in P["conditions"]:
                        items.append(self._attr_item(n, o, c, *self._vote_cond(c, [p[c["condition_id"]] for p in pers])))
        self.ports[(n["node_id"], "attributes")] = items
        return {"objects": len(targets), "groups": needed, "judged": len(items), "ms": round((time.time() - t0) * 1000, 1),
                **({"observations": n_obs} if video else {}), **{v: sum(1 for i in items if i["truth"] == v) for v in ("true", "false", "unknown")}}

    def _phrase_runner(self):
        """CLIP image engine for measuring similarity to phrases (the same file as the attribute matcher) — loaded only once"""
        if getattr(self, "_clip_rt", None) is None:
            mt = self.job.get("matcher") or {}
            if not mt.get("engine_path") or not Path(mt["engine_path"]).is_file():
                raise NodeError("model_artifact_missing", i18n.Msg("run.fail.attribute_matcher_clip_engine_missing"))
            try:
                from clip_matcher import _TrtRunner
                self._clip_rt = _TrtRunner(mt["engine_path"])
            except Exception as e:                                      # noqa: BLE001
                raise NodeError("model_load_failed", i18n.clip(i18n.Msg("run.fail.attribute_matcher_load_failed", error=f"{type(e).__name__}: {e}"), 600), retryable=True) from e
        return self._clip_rt

    @staticmethod
    def _square(crop):
        """Fits the image to a square so the whole target is visible (the short side filled with the mean color). CLIP preprocessing crops only the center square matching the short side,
        so as-is the head and feet of a tall person get cut off — phrases like shoes·hats could then not be ranked."""
        h, w = crop.shape[:2]
        if h == w:
            return crop
        side = max(h, w)
        out = np.full((side, side, 3), [int(v) for v in crop.reshape(-1, 3).mean(0)], np.uint8)
        y0, x0 = (side - h) // 2, (side - w) // 2
        out[y0:y0 + h, x0:x0 + w] = crop
        return out

    def b_attribute_phrase(self, n):
        """Words not in the attribute vocabulary (free phrases) — **no verdict is given**. Measures each target's CLIP similarity to the phrase and outputs every target as 'unknown (needs_confirmation)'.
        The similarity is used only to set the order of confirmation (the result's score, score_kind similarity). Whether it matches is decided by the confirmation step after the run (people·a model).
        Photo·current scene: the target box once. Video: the median over each target's observation crops (up to 5).
        Sentence embeddings are not kept in the disk cache — so phrases describing people do not remain in cache files (rebuilt every run)."""
        from tasks import attributes as _attrs
        nid, P = n["node_id"], n["params"]
        frame = self.get_in(nid, "frame")
        objs = self.get_in(nid, "objects")
        prev = self.get_in(nid, "attributes", required=False) or []
        targets = [o for o in objs if o["role_id"] == P["role_id"]]
        mt = self.job.get("matcher") or {}
        video = bool(frame.get("video"))
        items, t0, n_obs = [], time.time(), 0
        if targets:
            want = (n.get("model") or {}).get("artifact_sha256")
            if want and mt.get("engine_path") and Path(mt["engine_path"]).is_file() and contract.sha256_file(Path(mt["engine_path"])) != want:
                raise NodeError("model_changed", i18n.Msg("run.fail.attribute_matcher_changed"))
            runner = self._phrase_runner()
            guard = P.get("about") != "person"                          # not planned as being about people → check whether the actual targets look like people (below)
            texts = [c["text"] for c in P["conditions"]] + ([*PERSON_LOOK, *OTHER_LOOK] if guard else [])
            groups = [{"name": f"free_{i}", "region": "full", "template": "{}", "labels": [t], "target": t} for i, t in enumerate(texts)]
            spec = {"query_id": "free", "model": mt["hf_id"], "target_type": "object", "groups": groups, "match_rule": {"min_groups": 1, "min_prob": 0.5},
                    "domain_runtime": {"targets": {"object": {"regions": {"full": 1.0}}}}}
            try:
                import make_query
                arrays = make_query.build(spec, extra_models=[], detector_owl="")
                temb = np.stack([np.asarray(arrays[f"free_{i}_emb"], np.float32)[0] for i in range(len(groups))])
            except Exception as e:                                      # noqa: BLE001
                raise NodeError("text_embedding_failed", i18n.clip(i18n.Msg("run.fail.phrase_embedding_failed", error=f"{type(e).__name__}: {e}"), 600), retryable=True) from e
            temb = temb / np.maximum(np.linalg.norm(temb, axis=1, keepdims=True), 1e-6)
            from clip_matcher import preprocess

            nc = len(P["conditions"])

            def sims(crops):                                            # crops → [number of crops, number of sentences] cosine similarities (the first nc are the conditions' phrases)
                if not crops:
                    return np.zeros((0, len(groups)), np.float32)
                blob = np.ascontiguousarray(np.concatenate([preprocess(self._square(c), runner.u8, runner.size) for c in crops]))
                e = np.asarray(runner.run(blob), np.float32)
                e = e / np.maximum(np.linalg.norm(e, axis=1, keepdims=True), 1e-6)
                return e @ temb.T

            per = []                                                    # per target, the similarity per condition (None if missing)
            if not video:
                img = frame["image"]
                crops, ok = [], []
                for o in targets:
                    x1, y1, x2, y2 = o["bbox"]
                    c = img[max(0, y1):y2, max(0, x1):x2]
                    ok.append(c.size > 0 and min(c.shape[:2]) >= 4)
                    if ok[-1]:
                        crops.append(c)
                sm = iter(sims(crops))
                per = [next(sm) if good else None for good in ok]
            else:
                for o in targets:
                    crops = []
                    for ob in (o.get("_obs") or []):
                        im = cv2.imdecode(np.frombuffer(ob["jpg"], np.uint8), cv2.IMREAD_COLOR) if ob.get("jpg") else None
                        if im is None:
                            continue
                        x1, y1, x2, y2 = [int(v) for v in ob["bbox"]]
                        c = im[max(0, y1):y2, max(0, x1):x2]
                        if c.size > 0 and min(c.shape[:2]) >= 4:
                            crops.append(c)
                    n_obs += len(crops)
                    sm = sims(crops)
                    per.append(np.median(sm, axis=0) if len(sm) else None)
            if guard:
                # the person switch's last gate: whether a target name refers to people can only be told from words, so some words slip through (words like 'someone', search by reference image).
                # so the actual targets are examined — if half or more of the ranked targets look like people, this run, not planned as being about people, does not use free phrases.
                # threshold, for this engine: the similarity difference between 'person' sentences and other sentences was +0.023 ~ +0.073 for 31 person crops, −0.104 ~ +0.012 for 26 cars·dogs·umbrellas·bags.
                ranked = [sm for sm in per if sm is not None]
                looks = sum(1 for sm in ranked if float(sm[nc:nc + len(PERSON_LOOK)].max() - sm[nc + len(PERSON_LOOK):].max()) > PERSON_LOOK_MARGIN)
                if ranked and looks * 2 >= len(ranked):
                    raise NodeError("person_targets_in_object_plan",
                                    i18n.Msg("run.fail.person_targets_in_object_plan", looks=str(looks), count=str(len(ranked))))
            for o, sm in zip(targets, per):
                for i, c in enumerate(P["conditions"]):
                    if sm is None:
                        items.append(self._attr_item(n, o, c, UNKNOWN, None, (_attrs.FREE_REASON, i18n.forms(
                            KO["Runner.b_attribute_phrase.1"],
                            i18n.Msg("run.reason.phrase_not_ranked")))))
                        continue
                    items.append(self._attr_item(n, o, c, UNKNOWN, ({"label": None, "prob": round(float(sm[i]), 4)}, None),
                                                 (_attrs.FREE_REASON, i18n.forms(KO["Runner.b_attribute_phrase.2"],
                                                                                 i18n.Msg("run.reason.phrase_similarity"))),
                                                 score_kind="similarity"))
        self.ports[(nid, "attributes")] = [*prev, *items]
        return {"objects": len(targets), "conditions": len(P["conditions"]), "needs_confirmation": sum(1 for i in items if i.get("reason_code") == _attrs.FREE_REASON),
                "ms": round((time.time() - t0) * 1000, 1), **({"observations": n_obs} if video else {})}

    def _cond_truths(self, P: dict, r: dict, minp: dict) -> dict:
        """One observation's matcher result → {condition: (value, (group result, threshold)|None, (reason code, reason)|None)}"""
        gates = r.get("gates") or {}
        out = {}
        for c in P["conditions"]:
            truths, reason, main, unknown_why = [], None, None, None
            for part in c["parts"]:
                g = part["group"]
                gr = (r.get("groups") or {}).get(g)
                if gr is None:
                    if g in (r.get("unjudged") or []):
                        code = "region_missing" if gates.get("head_in_frame") is False else "occluded"
                        msg = (i18n.forms(KO["Runner._cond_truths.1"], i18n.Msg("run.reason.head_out_of_frame")) if code == "region_missing"
                               else i18n.forms(KO["Runner._cond_truths.2"], i18n.Msg("run.reason.head_hidden")))
                    else:
                        code, msg = "region_missing", i18n.forms(KO["Runner._cond_truths.3"], i18n.Msg("run.reason.region_not_cropped"))
                    truths.append(UNKNOWN)
                    reason = reason or (code, msg)
                    unknown_why = unknown_why or (code, msg)
                    continue
                v, why, thr = self._decide(P["target_type"], g, part["label"], gr, minp[g])
                main = (gr, thr)
                if why and (v == UNKNOWN or why[0] == "unmeasured"):
                    reason = reason or why
                if why and v == UNKNOWN:
                    unknown_why = unknown_why or why
                truths.append(t_not(v) if part["negate"] else v)
            truth = t_all(truths)
            if c["operator"] == "not_equals":
                truth = t_not(truth)
            if truth == UNKNOWN and unknown_why:                          # if unknown, the reason for the unknown part — so the earlier part's 'no measurement' (a verdict was made) does not cover the later part's specific reason (occluded, etc.)
                reason = unknown_why                                      # with the generic sentence of _attr_item (run.reason.attribute_not_judged — "could not judge the attribute")
            out[c["condition_id"]] = (truth, main, reason)
        return out

    @staticmethod
    def _vote_cond(c: dict, per: list) -> tuple:
        """Video: per-observation (value, main result, reason) → one majority set. The representative = the observation on the same side with the highest probability."""
        if not per:
            return UNKNOWN, None, ("region_missing", i18n.forms(KO["Runner._vote_cond.1"], i18n.Msg("run.reason.no_observation_crops")))
        truths = [x[0] for x in per]
        v, side, mixed = _vote(truths)
        tally = f"{KO['Runner._vote_cond.2']}{len(per)}{KO['Runner._vote_cond.3']}{truths.count('true')}{KO['Runner._vote_cond.4']}{truths.count('false')}{KO['Runner._vote_cond.5']}{truths.count(UNKNOWN)}"
        if v == UNKNOWN:
            if mixed:
                return UNKNOWN, None, ("observations_disagree", i18n.forms(f"{KO['Runner._vote_cond.6']}{tally}).",
                                                                           i18n.Msg("run.reason.observations_disagree", tally=i18n.Msg("run.reason.part.tally", count=str(len(per)), true=str(truths.count("true")), false=str(truths.count("false")), unknown=str(truths.count(UNKNOWN))))))
            best = max((x for x in per if x[1]), key=lambda x: x[1][0]["prob"], default=None)    # value·reason from the same observation — so they do not diverge
            why = (best[2] if best and best[2] and best[2][0] != "unmeasured" else None) \
                or next((x[2] for x in per if x[2] and x[2][0] != "unmeasured"), None) \
                or ("attribute_low_confidence", i18n.forms(KO["Runner._vote_cond.7"], i18n.Msg("run.reason.attribute_not_judged")))
            return UNKNOWN, best[1] if best else None, (why[0], i18n.forms(f"{i18n.ko_text(why[1])} ({tally})",
                                                                           i18n.Msg("run.reason.vote_unknown", reason=why[1], tally=i18n.Msg("run.reason.part.tally", count=str(len(per)), true=str(truths.count("true")), false=str(truths.count("false")), unknown=str(truths.count(UNKNOWN))))))
        best = max((per[i] for i in side), key=lambda x: (x[1][0]["prob"] if x[1] else -1.0))
        why = best[2]
        if why and why[0] == "unmeasured":
            return v, best[1], ("unmeasured", i18n.forms(f"{i18n.ko_text(why[1])} {tally}{KO['Runner._vote_cond.8']}",
                                                         i18n.Msg("run.reason.vote_unmeasured", reason=why[1], tally=i18n.Msg("run.reason.part.tally", count=str(len(per)), true=str(truths.count("true")), false=str(truths.count("false")), unknown=str(truths.count(UNKNOWN))))))
        if mixed:
            return v, best[1], ("majority_vote", i18n.forms(f"{tally}{KO['Runner._vote_cond.9']}", i18n.Msg("run.reason.majority_vote", tally=i18n.Msg("run.reason.part.tally", count=str(len(per)), true=str(truths.count("true")), false=str(truths.count("false")), unknown=str(truths.count(UNKNOWN))))))
        return v, best[1], None

    def _attr_item(self, n: dict, o: dict, c: dict, truth: str, main, reason, score_kind: str = "probability") -> dict:
        """The attribute item (Data) for one condition. object_ref is the target's representative frame — the same as the detection item."""
        vf = n["params"].get("verifier")
        by_verifier = bool(main and main[0].get("by") == "verifier")
        mref = ({"card_id": vf["card_id"], "revision": vf["revision"], "runtime": vf["runtime"]} if by_verifier else n["model"])
        it = {"object_id": o["object_id"], "condition_id": c["condition_id"], "attribute": c["attribute"],
              "object_ref": {"input_id": o["frame_ref"]["input_id"], "frame_index": int(o["frame_ref"].get("frame_index", 0)), "object_id": o["object_id"]},
              "value": main[0]["label"] if main else None, "truth": truth, "model_ref": mref}
        if main:
            it.update(score=main[0]["prob"], score_kind=score_kind, **({"threshold": main[1]} if main[1] is not None else {}))
        if truth == UNKNOWN:
            code, msg = reason if (reason and reason[0] != "unmeasured") else ("attribute_low_confidence",
                                                                                i18n.forms(KO["Runner._attr_item.1"], i18n.Msg("run.reason.attribute_not_judged")))
            it.update(reason=msg, reason_code=code)
        elif reason and reason[0] in ("unmeasured", "majority_vote", "unverified_identity"):    # a verdict was made but there is no measurement basis or the observations were split — not hidden
            it.update(reason=reason[1], reason_code=reason[0])
        return it

    def _decide(self, target: str, group: str, label: str, gr: dict, default_min: float):
        """Three-valued verdict from the measured threshold table → (value, (reason code, reason)|None, threshold used). If the top-1 is the goal, the 'true'-side threshold is used, otherwise the 'false'-side one."""
        cal = (((self.job.get("calibration") or {}).get("targets") or {}).get(target) or {}).get(group) or {}
        ent = (cal.get("labels") or {}).get(label)
        side = "true" if gr["label"] == label else "false"
        st = (ent or {}).get(side) or {"state": "unmeasured"}
        p = gr["prob"]
        if st.get("state") == "measured":
            thr = st["min_prob"]
            if p >= thr:
                return side, None, thr
            return UNKNOWN, ("attribute_low_confidence", i18n.forms(
                f"{group}: '{gr['label']}{KO['Runner._decide.1']}{p:.2f}{KO['Runner._decide.2']}{thr}{KO['Runner._decide.3']}{st.get('precision')}{KO['Runner._decide.4']}",
                i18n.Msg("run.reason.below_measured_threshold", group=str(group), label=str(gr['label']), prob=f"{p:.2f}", threshold=str(thr),
                         precision=str(st.get('precision'))))), thr
        if st.get("state") == "unreliable":
            what = f"'{label}' {(KO['Runner._decide.5'] if side == 'true' else KO['Runner._decide.6'])}"
            return UNKNOWN, ("attribute_unreliable", i18n.forms(
                f"{what}{KO['Runner._decide.7']}{(ent or {}).get('dataset') or cal.get('dataset')}{KO['Runner._decide.8']}{st.get('best_precision')}{KO['Runner._decide.9']}",
                i18n.Msg("run.reason.unreliable_present" if side == "true" else "run.reason.unreliable_absent", label=str(label),
                         dataset=str((ent or {}).get('dataset') or cal.get('dataset')), best=str(st.get('best_precision'))))), None
        if p >= default_min:
            return side, ("unmeasured", i18n.forms(f"{group}='{label}{KO['Runner._decide.10']}{default_min}{KO['Runner._decide.11']}",
                                                   i18n.Msg("run.reason.default_threshold_unmeasured", group=str(group), label=str(label), threshold=str(default_min)))), default_min
        return UNKNOWN, ("attribute_low_confidence", i18n.forms(f"{group}{KO['Runner._decide.12']}{gr['label']}{KO['Runner._decide.13']}{p:.2f}{KO['Runner._decide.14']}{default_min}{KO['Runner._decide.15']}",
                                                                i18n.Msg("run.reason.below_default_threshold", group=str(group), label=str(gr['label']), prob=f"{p:.2f}",
                                                                         threshold=str(default_min)))), default_min

    def _query_npz(self, spec: dict, extra: list | None = None) -> Path:
        """Query npz — cached for the same model·same groups (the text model is not loaded every time). Cache: ~/.efantas/cache/attr_query/"""
        import hashlib
        import numpy as _np
        extra = list(extra or [])
        key_src = json.dumps({"model": spec["model"], "groups": spec["groups"], "regions": spec["domain_runtime"], "extra": extra},
                             sort_keys=True, ensure_ascii=False)
        key = hashlib.sha256(key_src.encode()).hexdigest()[:24]
        cache = Path(os.environ.get("EFANTAS_ATTR_CACHE") or Path.home() / ".efantas" / "cache" / "attr_query")
        f = cache / f"{key}.npz"
        if not f.is_file():
            try:
                import make_query
                arrays = make_query.build(spec, extra_models=[tuple(x) for x in extra], detector_owl="")
            except Exception as e:                                      # noqa: BLE001
                raise NodeError("text_embedding_failed", i18n.clip(i18n.Msg("run.fail.attribute_text_embedding_failed", error=f"{type(e).__name__}: {e}"), 600), retryable=True) from e
            cache.mkdir(parents=True, exist_ok=True)
            tmp = f.with_name(f".{f.name}.{os.getpid()}.npz")
            _np.savez(tmp, **arrays)
            os.replace(tmp, f)
        return f

    def b_objects_filter(self, n):
        objs = self.get_in(n["node_id"], "objects")
        ok = {p["object_id"] for p in self.get_in(n["node_id"], "predicates") if p["value"] == "true"}
        keep = [o for o in objs if o["object_id"] in ok]
        self.ports[(n["node_id"], "objects")] = keep
        return {"in": len(objs), "kept": len(keep)}

    def b_output_matches(self, n):
        nid = n["node_id"]
        objs = self.get_in(nid, "objects")
        preds = {p["object_id"]: p for p in self.get_in(nid, "predicates")}
        frame = self.get_in(nid, "frame", required=False)
        children = self.get_in(nid, "children", required=False) or []
        texts = {t["object_id"]: t for t in (self.get_in(nid, "texts", required=False) or [])}
        attrs = self.get_in(nid, "attributes", required=False) or []
        cnt = self.get_in(nid, "count", required=False)
        if frame is not None and frame.get("video"):
            return self._output_video(cnt, objs, frame, preds, attrs, children, texts)
        parents = {p["object_id"]: p for p in (self.get_in(nid, "parents", required=False) or [])}      # the targets the output targets (text lines) are written on
        ppreds = {p["object_id"]: p for p in (self.get_in(nid, "parent_predicates", required=False) or [])}   # the verdict when that target was selected by an attribute condition
        items, evidence = [], self._snapshot_evidence(frame)
        det_item = lambda o: {"kind": "detection", "object_ref": {"input_id": o["frame_ref"]["input_id"], "frame_index": o["frame_ref"]["frame_index"], "object_id": o["object_id"]},
                              "frame_ref": o["frame_ref"], "role_id": o["role_id"], "label": o["label"], "bbox": o["bbox"], "score": o["score"],
                              "score_kind": o.get("score_kind", "probability"), "model_ref": o["model_ref"]}
        for p in parents.values():
            if p["object_id"] in ppreds or any(o.get("parent_id") == p["object_id"] or p["object_id"] in (o.get("ambiguous_parents") or []) for o in objs):
                items.append(det_item(p))
        for o in objs:
            d = det_item(o)
            if o.get("parent_id") in parents:
                d["parent_ref"] = {"input_id": o["frame_ref"]["input_id"], "frame_index": o["frame_ref"]["frame_index"], "object_id": o["parent_id"]}
            items.append(d)
        for c in children:
            d = det_item(c)
            if c.get("parent_id"):
                d["parent_ref"] = {"input_id": c["frame_ref"]["input_id"], "frame_index": c["frame_ref"]["frame_index"], "object_id": c["parent_id"]}
            items.append(d)
        for c in [*children, *objs]:                                      # the text of children (plates·text), and the line's text when the output target is a text line
            t = texts.get(c["object_id"])
            if t:
                items.append({k: t[k] for k in ("object_ref", "model_ref", "status", "text", "score", "score_kind", "reason", "reason_code") if k in t} | {"kind": "text"})
        for a in attrs:
            items.append({"kind": "attribute", **{k: a[k] for k in ("condition_id", "object_ref", "attribute", "value", "truth", "model_ref", "score",
                                                                    "score_kind", "threshold", "reason", "reason_code") if k in a}})
        for o in [*parents.values(), *objs]:
            p = (ppreds if o["object_id"] in parents else preds).get(o["object_id"])
            if p:
                items.append({"kind": "predicate", **{k: p[k] for k in ("object_ref", "value", "condition_results", "reason", "reason_code") if k in p}})
        if frame is not None:
            self.ev_dir.mkdir(parents=True, exist_ok=True)
            img, anon = frame["image"].copy(), None
            for p in parents.values():                                    # targets with text written on them: with the verdict if selected by condition, otherwise just a faint outline
                if p["object_id"] in ppreds:
                    v = ppreds[p["object_id"]].get("value", "unknown")
                    _draw_numbered(img, p["bbox"], p["object_id"], v.upper(), COLORS[v])
                else:
                    cv2.rectangle(img, (p["bbox"][0], p["bbox"][1]), (p["bbox"][2] - 1, p["bbox"][3] - 1), (160, 160, 160), 1)
            if self.job.get("identity"):                                  # identification run: blur per the app screen settings at run time (non-target faces · the target face) + a copy with everything blurred
                from tasks import face_blur
                eng, _, identity = self._faces()
                jid = self.job["identity"]
                faces = eng.detect(img, upscale=True)                            # for blurring — small faces are also searched at double size (the verdict uses b_identity_face's detection)
                anon = img.copy()
                boxes = [o["bbox"] for o in objs]                         # for people without a detected face, the head area is covered
                a = face_blur.blur_frame(eng, identity, anon, boxes, (), True, True, faces=faces)
                anon_n = a["faces"] + a["heads"]
                others = jid.get("blur_others", True) is not False
                m = face_blur.blur_frame(eng, identity, img, boxes, [o["bbox"] for o in objs if o.get("_id_match")], others, jid.get("blur_target") is True,
                                         faces=faces)
                main_view = self._main_record(jid, m, any(o.get("_id_match") for o in objs))
            for o in objs:
                v = (preds.get(o["object_id"]) or {}).get("value", "unknown")
                for pic in (img, anon):
                    if pic is not None:
                        _draw_numbered(pic, o["bbox"], o["object_id"], v.upper(), COLORS[v])
            for c in children:
                x1, y1, x2, y2 = c["bbox"]
                cv2.rectangle(img, (x1, y1), (x2 - 1, y2 - 1), (255, 200, 0), 1)
                t = texts.get(c["object_id"]) or {}
                label = norm_text(t.get("text") or "") if t.get("status") == "read" else "?"
                label = re.sub(r"[^0-9A-Z]", "*", label)                 # the screen font cannot draw Hangul — Hangul becomes *
                cv2.putText(img, label, (x1, min(img.shape[0] - 3, y2 + 14)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 200, 0), 1, cv2.LINE_AA)
            ev_id = f"{self.run_id}.e1"
            if not cv2.imwrite(str(self.ev_dir / f"{ev_id}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 88]) \
                    or (anon is not None and not cv2.imwrite(str(self.ev_dir / f"{ev_id}.anon.jpg"), anon, [cv2.IMWRITE_JPEG_QUALITY, 88])):
                raise NodeError("evidence_write_failed", i18n.Msg("run.fail.evidence_image_not_saved"), retryable=True)
            if anon is not None:
                (self.ev_dir / f"{ev_id}.anon.json").write_text(json.dumps({"faces_blurred": int(anon_n), "generated": "run", "main": main_view}))
            fs = {"width": frame["ref"]["width"], "height": frame["ref"]["height"]}
            evidence.append({"spec_version": contract.SPEC_VERSION["evidence"], "evidence_id": ev_id, "run_id": self.run_id, "input_id": frame["ref"]["input_id"],
                             "frame_index": frame["ref"]["frame_index"], "pts_s": frame["ref"]["pts_s"], "frame_size": fs, "kind": "overlay", "uri": f"/api/v1/evidence/{ev_id}"})
            for k, c in enumerate(children, start=2):
                x1, y1, x2, y2 = c["bbox"]
                ev = f"{self.run_id}.e{k}"
                piece, panon, pmeta = self._crop_privacy(frame["image"][y1:y2, x1:x2])   # in an identification run, faces are blurred in crops too (+ a copy with everything blurred)
                if not cv2.imwrite(str(self.ev_dir / f"{ev}.jpg"), piece, [cv2.IMWRITE_JPEG_QUALITY, 92]) \
                        or (panon is not None and not cv2.imwrite(str(self.ev_dir / f"{ev}.anon.jpg"), panon, [cv2.IMWRITE_JPEG_QUALITY, 92])):
                    raise NodeError("evidence_write_failed", i18n.Msg("run.fail.evidence_crop_not_saved"), retryable=True)
                if pmeta is not None:
                    (self.ev_dir / f"{ev}.anon.json").write_text(json.dumps(pmeta))
                e = {"spec_version": contract.SPEC_VERSION["evidence"], "evidence_id": ev, "run_id": self.run_id, "input_id": frame["ref"]["input_id"],
                     "frame_index": frame["ref"]["frame_index"], "pts_s": frame["ref"]["pts_s"], "frame_size": fs, "kind": "crop", "uri": f"/api/v1/evidence/{ev}", "bbox": c["bbox"],
                     "object_ref": {"input_id": frame["ref"]["input_id"], "frame_index": frame["ref"]["frame_index"], "object_id": c["object_id"]}}
                if c.get("parent_id"):
                    e["parent_ref"] = {"input_id": frame["ref"]["input_id"], "frame_index": frame["ref"]["frame_index"], "object_id": c["parent_id"]}
                evidence.append(e)
        if cnt is not None:
            items.append({"kind": "count", "role_id": cnt["role_id"], "scope": "frame", "value": cnt["value"],
                          "complete": not _awaiting_confirmation(preds, attrs),   # if there are candidates awaiting confirmation, this number is not an answer yet
                          "frame_ref": cnt["frame_ref"],                 # the count's evidence = the image with the verdicts drawn. A 'current scene' run has the original (e0) first, so the first item must not be picked
                          "evidence_ids": [e["evidence_id"] for e in evidence if e["kind"] == "overlay"][:1] or [e["evidence_id"] for e in evidence[:1]]})
        self.result = {"items": items, "evidence": evidence}
        return {"items": len(items), "evidence": len(evidence)}

    def run(self):
        impl = {"source.image": self.b_source_image, "detect": self.b_detect, "objects.deduplicate": self.b_objects_deduplicate,
                "aggregate.count": self.b_aggregate_count, "output.answer": self.b_output_answer,
                "detect.within": self.b_detect_within, "ocr.text": self.b_ocr_text, "predicate.text": self.b_predicate_text,
                "match.parent": self.b_match_parent, "objects.filter": self.b_objects_filter, "output.matches": self.b_output_matches,
                "attribute.clip": self.b_attribute_clip, "attribute.color": self.b_attribute_color, "detect.open": self.b_detect_open,
                "select.track": self.b_select_track, "detect.hf": self.b_detect_hf,
                "detect.example": self.b_detect_example, "attribute.example": self.b_attribute_example, "identity.face": self.b_identity_face,
                "source.video": self.b_source_video, "track.video": self.b_track_video, "source.session": self.b_source_session,
                "source.session_frame": self.b_source_session_frame, "detect.text": self.b_detect_text, "attribute.phrase": self.b_attribute_phrase}
        for nid in topo_order(self.plan):
            n = self.nodes[nid]
            fn = impl.get(n["block"])
            if fn is None:
                raise NodeError("unknown_block", i18n.Msg("run.fail.unknown_block", block=str(n['block'])))
            emit(type="node", node_id=nid, state="running")
            try:
                info = fn(n)
            except NodeError as e:
                e.node_id = nid
                raise
            emit(type="node", node_id=nid, state="succeeded", info=info)
        out, msgs = _result_line(self.result)
        emit(type="result", **out)
        if msgs:                                                          # the reasons' ids and values go separately after the result line — so a translation failure does not change the result
            emit(type="reason_msgs", msgs=msgs)

    def cleanup(self):
        import shutil
        shutil.rmtree(self.ev_dir.parent / "work", ignore_errors=True)   # original representative frames etc. — the evidence was written separately to the evidence folder


def main(argv):
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    job = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    r = Runner(job)
    try:
        r.run()
        return 0
    except NodeError as e:
        emit(type="error", code=e.code, message=e.message, retryable=e.retryable, node_id=getattr(e, "node_id", None),
             **({"msg": e.msg.as_dict()} if e.msg is not None else {}))
        return 1
    except Exception as e:                                              # noqa: BLE001
        emit(type="error", code="internal_error", message=f"{type(e).__name__}: {e}"[:2000], retryable=False, node_id=None)
        return 1
    finally:
        r.cleanup()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
