"""
collect.py — training collector

Turned on with the runner's `--collect DIR`. OFF by default (applies only to training collection — event snapshots and live frames do not depend on this setting).
In the session folder `DIR/sessions/<session_id>/`:
  session.json   source · camera · policy · runner policy values · runner file sha256 · start/end · counters
  trace.jsonl    1 line per processed frame: capture_seq/processed_seq/pts/t_wall, all of seen (person and vehicle tracks), this frame's judgments,
                 relation candidates (geometry) · riding exclusions, actual reports (events), save-drop counters, relation window (window/fps)
  crops/         **largest-candidate (0.5/0.8) context crops** of judged person tracks (original resolution, head area masked per policy) JPEG
  crops.jsonl    crop metadata: bbox · context_bbox · coordinates of the three candidates (frame/crop coordinates) · frame size · masking · quality · round-trip reference
  emb/           embeddings of the three candidates float16[3,512] (computed at judgment time from the unmasked original frame) + encoder lineage metadata
  keyframes/     full frames downscaled 1/2 for review (policy applied) — every keyframe_s + frames where pairs occur (at most one per second)

Saving goes through a separate thread queue (capped at queue_max). When the queue is full, processing continues, only saving is skipped, and the drops are counted.
Head-area masking (head_mask) blurs **the top 35% of detected person boxes** — it is not face detection, and faces of undetected people may remain.
"""
import hashlib
import json
import queue
import sys
import threading
import time
from pathlib import Path

import cv2
import numpy as np

from clip_matcher import preprocess
import texts

SCHEMA_VERSION = "1"
VARIANTS = (("c0.2_0.3", 0.2, 0.3), ("c0.3_0.5", 0.3, 0.5), ("c0.5_0.8", 0.5, 0.8))   # (name, left/right width multiple, downward height multiple)
MAX_VARIANT = VARIANTS[-1]
HEAD_FRAC = 0.35
HERE = Path(__file__).resolve().parent


def context_box(bbox, sx: float, sy: float, W: int, H: int) -> list:
    """The person box widened by sx·w left and right and sy·h downward (not widened upward), clipped to the frame."""
    x1, y1, x2, y2 = [float(v) for v in bbox]
    w, h = max(x2 - x1, 1.0), max(y2 - y1, 1.0)
    return [max(0, int(round(x1 - sx * w))), max(0, int(round(y1))), min(W, int(round(x2 + sx * w))), min(H, int(round(y2 + sy * h)))]


def head_mask(img: np.ndarray, person_boxes, offset=(0, 0), scale: float = 1.0, frac: float = HEAD_FRAC) -> np.ndarray:
    """Blurs the top frac area of every person box that falls inside img. person_boxes are in frame coordinates, offset is img's origin within the frame,
    scale is the factor when img is a downscaled copy. Modifies in place and returns it."""
    Hh, Ww = img.shape[:2]
    for b in person_boxes:
        x1 = int((b[0] - offset[0]) * scale); x2 = int((b[2] - offset[0]) * scale)
        y1 = int((b[1] - offset[1]) * scale); y2 = y1 + max(int((b[3] - b[1]) * scale * frac), 1)
        x1, x2 = max(0, x1), min(Ww, x2); y1, y2 = max(0, y1), min(Hh, y2)
        if x2 - x1 < 2 or y2 - y1 < 2:
            continue
        region = img[y1:y2, x1:x2]
        k = max(7, ((x2 - x1) // 3) | 1)
        img[y1:y2, x1:x2] = cv2.GaussianBlur(region, (k, k), 0)
    return img


def _files_sha256(paths) -> dict:
    out = {}
    for p in paths:
        try:
            out[p.relative_to(HERE).as_posix() if p.is_relative_to(HERE) else p.name] = hashlib.sha256(p.read_bytes()).hexdigest()
        except OSError:
            pass
    return out


def runner_files() -> list:
    """The files that decide what the runner does: the .py files, then texts.sh and the sentences and prompts in lang/*.json."""
    return sorted(HERE.glob("*.py")) + sorted(HERE.glob("texts.sh")) + sorted(HERE.glob("lang/*.json"))


class Collector:
    def __init__(self, out_dir: str, cam_id: str, segment: str = "default", head_mask: bool = True, emb: bool = True,
                 keyframe_s: float = 3.0, types=("person",), jpeg_q: int = 90, queue_max: int = 256, roundtrip_every: int = 10,
                 min_track_frames: int = 0):
        self.cam_id, self.segment = cam_id, segment
        self.min_track_frames = int(min_track_frames)
        self.use_mask, self.use_emb, self.keyframe_s = bool(head_mask), bool(emb), float(keyframe_s)
        self.types, self.jpeg_q, self.roundtrip_every = set(types), int(jpeg_q), int(roundtrip_every)
        self.session_id = f"{time.strftime('%Y%m%d_%H%M%S')}_{cam_id}"
        self.dir = Path(out_dir) / "sessions" / self.session_id
        for sub in ("crops", "emb", "keyframes"):
            (self.dir / sub).mkdir(parents=True, exist_ok=True)
        self._trace = open(self.dir / "trace.jsonl", "a", encoding="utf-8")
        self._crops = open(self.dir / "crops.jsonl", "a", encoding="utf-8")
        self.q = queue.Queue(maxsize=queue_max)
        self.drops = {"save_queue_dropped": 0, "by_kind": {}}
        self.saved = {"crops": 0, "emb": 0, "keyframes": 0, "trace_lines": 0}
        self.n_crops = 0
        self.matcher = None                      # attached by the runner (main matcher for embeddings: runner.u8/size, runner.run)
        self.encoder_meta = {}
        self._last_key_t = float("-inf"); self._last_pair_key_t = float("-inf"); self._last_flush = time.monotonic()
        self._last_capture = 0
        self.session = {}
        self._thr = threading.Thread(target=self._writer, daemon=True, name="collect-writer"); self._thr.start()

    # ── Session ──
    def start(self, source: str, query: dict, params: dict, runner_args: list, frame_size=None):
        self.session = {
            "schema_version": SCHEMA_VERSION, "session_id": self.session_id, "camera": self.cam_id,
            "source": {"kind": "camera_replay" if str(source).isdigit() else ("file" if not str(source).startswith("rtsp") else "rtsp"),
                       "spec": str(source), "video_id": None, "sha256": None, "user_label": self.segment},
            "source_segment_id": self.segment, "started_at": time.strftime("%Y-%m-%d %H:%M:%S"), "frame_size": frame_size,
            "query": query, "params": params, "runner_args": runner_args,
            "runner_files_sha256": _files_sha256(runner_files()),
            "policy": {"collect.enabled": True, "collect.head_mask": self.use_mask, "collect.emb": self.use_emb,
                       "collect.keyframe_s": self.keyframe_s, "collect.types": sorted(self.types), "collect.min_track_frames": self.min_track_frames},
            "preprocess": {"head_mask": self.use_mask, "head_frac": HEAD_FRAC, "jpeg_quality": self.jpeg_q,
                           "variants": [{"name": n, "sx": sx, "sy": sy} for n, sx, sy in VARIANTS], "keyframe_scale": 0.5},
            "encoder": self.encoder_meta,
        }
        self._write_session()

    def _write_session(self):
        s = dict(self.session); s["saved"] = dict(self.saved); s["drops"] = json.loads(json.dumps(self.drops))
        (self.dir / "session.json").write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")

    # ── Save queue ──
    def _enqueue(self, kind: str, fn, *args):
        try:
            self.q.put_nowait((kind, fn, args))
        except queue.Full:
            self.drops["save_queue_dropped"] += 1
            self.drops["by_kind"][kind] = self.drops["by_kind"].get(kind, 0) + 1

    def _writer(self):
        while True:
            item = self.q.get()
            if item is None:
                self.q.task_done(); break
            kind, fn, args = item
            try:
                fn(*args); self.saved[kind] = self.saved.get(kind, 0) + 1
            except Exception as e:                       # save errors are only counted, without affecting processing
                self.drops["by_kind"][f"{kind}_error"] = self.drops["by_kind"].get(f"{kind}_error", 0) + 1
                print(texts.t("collect.save_error", kind=kind, error_type=type(e).__name__, error=e), file=sys.stderr)
            finally:
                self.q.task_done()

    # ── Embeddings ──
    def _embed_batch(self, imgs: list) -> np.ndarray | None:
        m = self.matcher
        if m is None or not imgs:
            return None
        blobs = [preprocess(im, m.u8, m.size)[0] for im in imgs]
        e = np.asarray(m.runner.run(np.ascontiguousarray(np.stack(blobs))), dtype=np.float32)
        e /= np.maximum(np.linalg.norm(e, axis=1, keepdims=True), 1e-8)
        return e

    # ── Frames ──
    def on_frame(self, frame: np.ndarray, meta: dict, seen: dict, judgments: list, judged_tracks: list,
                 rel: dict, events: list, person_boxes: list):
        """frame: original (unmasked) BGR. meta: capture_seq/processed_seq/pts/t_wall. seen: {"persons": [...], "vehicles": [...]}.
        judgments: new judgments in this frame. judged_tracks: [(track_id, bbox, type)]. rel: relation candidates · exclusions · window. events: actual reports.
        person_boxes: all person boxes detected in this frame (for masking, before the size filter)."""
        H, W = frame.shape[:2]
        crop_refs = []
        for tid, bbox, ttype in judged_tracks:
            if ttype not in self.types:
                continue
            self.n_crops += 1
            mb = context_box(bbox, MAX_VARIANT[1], MAX_VARIANT[2], W, H)
            if mb[2] - mb[0] < 8 or mb[3] - mb[1] < 8:
                continue
            variants = {}
            for name, sx, sy in VARIANTS:
                vb = context_box(bbox, sx, sy, W, H)
                variants[name] = {"frame": vb, "in_crop": [vb[0] - mb[0], vb[1] - mb[1], vb[2] - mb[0], vb[3] - mb[1]]}
            stem = f"{tid}_{meta['processed_seq']}"
            rec = {"track": tid, "type": ttype, "processed_seq": meta["processed_seq"], "capture_seq": meta.get("capture_seq"),
                   "pts": meta.get("pts"), "bbox": [int(v) for v in bbox], "context_bbox": mb,
                   "bbox_in_crop": [int(bbox[0]) - mb[0], int(bbox[1]) - mb[1], int(bbox[2]) - mb[0], int(bbox[3]) - mb[1]],
                   "variants": variants, "frame_size": [W, H], "head_mask": self.use_mask, "jpeg_quality": self.jpeg_q,
                   "crop": f"crops/{stem}.jpg", "emb": None, "roundtrip": None}
            # embeddings: the three candidates from the original frame (only on judgment frames — a cost limited to collection sessions)
            if self.use_emb and self.matcher is not None:
                try:
                    imgs = [frame[v["frame"][1]:v["frame"][3], v["frame"][0]:v["frame"][2]] for v in variants.values()]
                    e = self._embed_batch(imgs)
                    if e is not None and e.shape[0] == len(VARIANTS):
                        rec["emb"] = f"emb/{stem}.npz"
                        self._enqueue("emb", self._save_emb, self.dir / rec["emb"], e.astype(np.float16), stem)
                except Exception as ex:
                    self.drops["by_kind"]["emb_compute_error"] = self.drops["by_kind"].get("emb_compute_error", 0) + 1
                    print(texts.t("collect.embed_error", error_type=type(ex).__name__, error=ex), file=sys.stderr)
            crop = frame[mb[1]:mb[3], mb[0]:mb[2]].copy()
            if self.use_mask:
                head_mask(crop, person_boxes, offset=(mb[0], mb[1]))
            # round-trip reference: for 1 in every 10, also compute the largest-candidate embedding from the same pixels as the saved copy (JPEG encode→decode)
            if self.use_emb and self.matcher is not None and self.n_crops % self.roundtrip_every == 0:
                try:
                    ok, buf = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, self.jpeg_q])
                    if ok:
                        dec = cv2.imdecode(buf, cv2.IMREAD_COLOR)
                        e2 = self._embed_batch([dec])
                        if e2 is not None:
                            rec["roundtrip"] = {"variant": MAX_VARIANT[0], "input": "stored_jpeg_decoded", "emb": f"emb/{stem}_rt.npz"}
                            self._enqueue("emb", self._save_emb, self.dir / rec["roundtrip"]["emb"], e2.astype(np.float16), stem + "_rt",
                                          {"input": "stored_jpeg_decoded", "head_mask": self.use_mask})
                except Exception as ex:
                    print(texts.t("collect.roundtrip_error", error_type=type(ex).__name__, error=ex), file=sys.stderr)
            self._enqueue("crops", self._save_crop, self.dir / rec["crop"], crop, rec)
            crop_refs.append(rec["crop"])
        # keyframes: every keyframe_s + frames where a pair appeared (at most one per second)
        now = time.monotonic()
        want = (now - self._last_key_t) >= self.keyframe_s or (rel.get("candidates") and (now - self._last_pair_key_t) >= 1.0)
        if want:
            self._last_key_t = now
            if rel.get("candidates"):
                self._last_pair_key_t = now
            small = cv2.resize(frame, (W // 2, H // 2), interpolation=cv2.INTER_AREA)
            if self.use_mask:
                head_mask(small, person_boxes, offset=(0, 0), scale=0.5)
            self._enqueue("keyframes", self._save_jpeg, self.dir / "keyframes" / f"{meta['processed_seq']}.jpg", small)
        # trace
        cap = meta.get("capture_seq") or 0
        line = {"capture_seq": cap, "processed_seq": meta["processed_seq"], "pts": meta.get("pts"), "t_wall": round(meta.get("t_wall", now), 3),
                "frame_size": [W, H], "source_segment_id": self.segment, "seen": seen, "judgments": judgments,
                "rel": rel, "events": events, "crops": crop_refs,
                "drops": {"capture_since_last": max(cap - self._last_capture - 1, 0) if self._last_capture else 0,
                          "save_queue_dropped": self.drops["save_queue_dropped"], "queue_len": self.q.qsize()}}
        self._last_capture = cap
        self._trace.write(json.dumps(line, ensure_ascii=False) + "\n"); self.saved["trace_lines"] += 1
        if now - self._last_flush >= 2.0:
            self._trace.flush(); self._crops.flush(); self._last_flush = now
            if now - getattr(self, "_last_session_write", 0.0) >= 30.0:
                self._last_session_write = now; self._write_session()

    # ── Save functions (writer thread) ──
    def _save_crop(self, path: Path, img, rec: dict):
        cv2.imwrite(str(path), img, [cv2.IMWRITE_JPEG_QUALITY, self.jpeg_q])
        self._crops.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def _save_jpeg(self, path: Path, img):
        cv2.imwrite(str(path), img, [cv2.IMWRITE_JPEG_QUALITY, self.jpeg_q])

    def _save_emb(self, path: Path, e: np.ndarray, stem: str, extra: dict | None = None):
        meta = {"variants": [v[0] for v in VARIANTS] if e.shape[0] == len(VARIANTS) else [MAX_VARIANT[0]],
                "normalized": True, "source": "raw_frame", "head_mask": False, "dim": int(e.shape[1]), "dtype_stored": "float16",
                **self.encoder_meta, **(extra or {})}
        np.savez(str(path), emb=e, meta=json.dumps(meta, ensure_ascii=False))

    # ── Shutdown ──
    def close(self, timeout: float = 30.0):
        self.q.put(None)
        self._thr.join(timeout=timeout)
        self._trace.flush(); self._crops.flush(); self._trace.close(); self._crops.close()
        self.session["ended_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        self._write_session()
        return {"session_id": self.session_id, "dir": str(self.dir), "saved": dict(self.saved), "drops": self.drops}


if __name__ == "__main__":
    # self-test: feed 3 frames with a fake matcher (random embeddings) and check that the files get created
    import tempfile

    class _FakeRunner:
        u8, size = True, 224
        def run(self, blob):
            return np.random.rand(blob.shape[0], 512).astype(np.float32)

    class _FakeMatcher:
        runner = _FakeRunner(); u8 = True; size = 224

    d = tempfile.mkdtemp()
    c = Collector(d, "cam1", "selftest", roundtrip_every=1)
    c.matcher = _FakeMatcher(); c.encoder_meta = {"encoder_card": "fake", "engine_sha256": "0"}
    c.start("0", {"query_id": "t"}, {"report_cooldown_s": 15}, ["--x"], [640, 360])
    frame = (np.random.rand(360, 640, 3) * 255).astype(np.uint8)
    for f in range(3):
        c.on_frame(frame, {"capture_seq": f * 2 + 1, "processed_seq": f + 1, "pts": f / 30, "t_wall": time.monotonic()},
                   {"persons": [{"track": 1, "bbox": [100, 100, 140, 200]}], "vehicles": []},
                   [{"ref": f"j:1:{f + 1}", "track": 1}], [(1, [100, 100, 140, 200], "person")],
                   {"candidates": [{"p": 1, "v": 2, "near": True}], "riding_excluded": [], "window": 60, "fps": 12.0}, [],
                   [[100, 100, 140, 200], [300, 50, 330, 120]])
    r = c.close()
    assert r["saved"]["crops"] == 3 and r["saved"]["emb"] == 6 and r["saved"]["trace_lines"] == 3 and r["saved"]["keyframes"] >= 1, r
    meta = json.loads(np.load(str(Path(r["dir"]) / "emb" / "1_1.npz"))["meta"].item()) if False else None
    z = np.load(str(Path(r["dir"]) / "emb" / "1_1.npz")); assert z["emb"].shape == (3, 512) and z["emb"].dtype == np.float16
    cr = [json.loads(l) for l in open(Path(r["dir"]) / "crops.jsonl", encoding="utf-8")]
    assert cr[0]["variants"]["c0.5_0.8"]["frame"][0] <= cr[0]["bbox"][0] and cr[0]["roundtrip"]["variant"] == "c0.5_0.8"
    im = cv2.imread(str(Path(r["dir"]) / cr[0]["crop"])); assert im is not None and im.shape[0] > 8
    sess = json.loads((Path(r["dir"]) / "session.json").read_text(encoding="utf-8")); assert sess["ended_at"] and sess["policy"]["collect.head_mask"]
    print("✓ collect self-test passed:", r["saved"], "| dropped", r["drops"]["save_queue_dropped"], "|", r["dir"])
