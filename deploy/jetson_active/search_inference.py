"""
Layered CV search runner — multi-channel (one layer chain per camera channel, weights shared inside the process)

  #1 layer: detector (manifest detector — HF COCO RT-DETR etc., fallback warehouse Model A)
  #2 layer: CLIP zero-shot attribute matching (clip_matcher)     — crop of the target bbox → judge the query attributes
  #3.. layers: conditional layers of the manifest chain (e.g. re-verify only matched targets with ViT-L)
  report   : on a match, save a snapshot + the local sLLM writes the finding report sentence (reuses llm_alert) + wake (Channel #2)

Multi-channel: one process runs several sources, as in --source "0,testvids/cars.mp4" --camera-id "cam1,cam2".
Each channel has its own GStreamer pipeline · FPS · cooldown · monitor thread, but the TRT engines (detector · matcher · re-verifier) and
the CUDA context are loaded only once — on an Orin Nano 8GB, one process per channel (≈2.7GB) runs out of memory from the 2nd one on (measured).
One inference worker goes round-robin over the channels and always processes only each channel's latest frame (older frames are dropped).

Queries (query_*.npz) are made by pc_tools/make_query.py on the PC — architecturally, the output of the
"LLM compiles the user request and deploys it to the edge" step.

Usage:
  python3 search_inference.py --query query_scenario1.npz --source 0 --no-display --verbose
  python3 search_inference.py --query q.npz --source "0,testvids/cars.mp4" --camera-id "cam1,cam2" --loop
"""
import argparse
from collections import deque
from pathlib import Path
import base64
import socket
import sys
import threading
import time
import uuid

import cv2
import json
import os
import re

import numpy as np
import requests
import texts
# GStreamer is optional: the Jetson uses nvv4l2 hardware decoding, and a PC without gi runs the same
# pipeline (ingest → worker → judgment → report) with OpenCV capture. The inference code (TensorRT) is the same in both cases.
try:
    import gi
    gi.require_version("Gst", "1.0")
    from gi.repository import Gst, GLib  # noqa: E402
    HAVE_GST = True
except (ImportError, ValueError):                            # ValueError: when gi exists but the Gst typelib does not
    Gst = GLib = None
    HAVE_GST = False

import llm_alert
from clip_matcher import ClipMatcher, preprocess
from collect import VARIANTS as CTX_VARIANTS, context_box
import combine_policy
import config
from config import CONF_A, ENGINE_A, SAVE_FPS, SCENE_INFO, SNAPSHOT_DIR, TRIGGER_A_CLASS, TS_FMT
import latency
from latency import FpsMeter
from rtdetr_detector import RTDETRDetector, CLASSES_A  # noqa: F401 (the adapter imports lazily; CLASSES_A is for the fallback)
from model_adapters import make_detector, make_matcher, unsupported_reason, detect_layers
from termui import BOLD_GREEN, BOLD_YELLOW, RESET, dim
from tracker import IouTracker, report_candidates
from det_filter import suppress_group_boxes
import relations                          # 2D geometry for combined queries (shared by live · replay)

TARGET_KO = {"person": texts.p("target.person"), "vehicle": texts.p("target.vehicle")}   # former defaults. If there is a domain snapshot, its display_name is used
# Edge sLLM report prompt (shortened): it only writes the sentence; severity is set by code from the judgment probability (llm_alert.search_severity).
# A/B on 25 real report inputs (Jetson Gemma E2B): before (40 chars · with severity) p50 8.2 s → 5.1 s. The 2B model could not follow the numeric severity criteria (19/25 high).
# As the device's model reads them (texts.p: lang/ko.json prompt.search · prompt.search_det and the tails and target names below, whatever the
# device's language). The Korean texts are the ones tuned on the device's 2B model, kept verbatim: an English prompt asking for Korean reports
# measured worse there (it copied the request and dropped the position). {target} is filled per query (no .format(): JSON braces).
SEARCH_PROMPT = texts.p("prompt.search")
# For targets without attribute conditions (kind=object — license plates etc., score_kind=detection) the detection itself is the match. With the prompt above as-is,
# the model reads attributes={} · matched_groups=0 as "different from the request" (measured) — choose per event by score_kind
SEARCH_PROMPT_DET = texts.p("prompt.search_det")
# The edge block of the query spec (generated per request by the upper LLM) provides the scene description and report guidelines — Channel #1.
# The warehouse instance's SCENE_INFO.location is not used here (prevents domain leakage). Only camera is used, as device information.
EDGE_DEFAULT_SCENE = texts.p("search.default_scene")          # the server sends its default scene as this sentence (compile_query.device_edge)

VERBOSE_INTERVAL = 1.0


DET_DEDUP_IOU = 0.6      # overlap threshold for merging into one when 2 detectors output the same object
STREAM_FIRST_FRAME_S = 20.0   # live input: upper limit for waiting for the first frame
STREAM_RETRY_S = 15.0         # live input: total time for reconnect attempts after a drop — beyond it the channel ends as input lost
STREAM_STALL_S = 30.0         # live (gst): if frames stop without an error for this long, hand over to reconnect
RUNNER_DIR = Path(__file__).resolve().parent
OUTBOX = RUNNER_DIR / "outbox" / "wake.jsonl"   # match notifications not delivered to the PC — resent in order once connected (survives reboots)
OUTBOX_MAX = 500                                # when more than this pile up, the oldest are dropped first (thumbnail ≈ 50KB → at most ≈ 25MB)
OUTBOX_FLUSH_S = 10.0
EXIT_MARK = RUNNER_DIR / ".runner_exit.json"    # **normal exit** marker (end of file · input lost · stop signal). Ending without it is an abnormal exit — the watchdog revives it


def classify_source(src: str, hint: str = "auto") -> str:
    """Input kind: camera | stream | file — same rules as pc_tools/orchestrator.classify_source (server · runner give the same answer)."""
    src = (src or "").strip(); hint = (hint or "auto").lower()
    if src.isdigit():
        return "camera"
    if src.startswith(("rtsp://", "rtp://")) or src.endswith(".sdp"):
        return "stream"
    if src.startswith(("http://", "https://")):
        if hint in ("live", "stream"):
            return "stream"
        if hint == "file":
            return "file"
        low = src.lower().split("#", 1)[0]
        path, _, query = low.partition("?")
        if path.endswith((".mjpg", ".mjpeg", ".m3u8")) or "live" in query or "/live" in path or "/stream" in path or "/screen/" in path:
            return "stream"
        return "file"
    return "file"
LAYER_STAT_WINDOW = 2.0  # window (s) for per-layer call counts · times — latency.LayerStats


def layer_stat(ch, name: str, ms: float):
    """Record one layer call. The measuring core is latency.LayerStats — it can be unit-tested on the PC."""
    if not hasattr(ch, "layer_stats"):
        ch.layer_stats = latency.LayerStats(LAYER_STAT_WINDOW)
    ch.layer_stats.record(name, ms)


def layer_stats_public(ch) -> dict:
    ls = getattr(ch, "layer_stats", None)
    return ls.public() if ls is not None else {}


def dedup_detections(dets: list, iou_thr: float = DET_DEDUP_IOU) -> list:
    """With two or more detectors, the same object can come out twice (e.g. COCO 'person' and warehouse 'Person').
    Overlap is checked **only within the same target type** and only the one with higher confidence is kept — if the tracker sees one person as two,
    judgments · reports go out twice. With different types (person ∧ license plate) both are kept even if they overlap."""
    out = []
    for d in sorted(dets, key=lambda x: -float(x.get("confidence") or 0)):
        x1, y1, x2, y2 = d["bbox"]
        dup = False
        for k in out:
            if k.get("type") != d.get("type"):
                continue
            a1, b1, a2, b2 = k["bbox"]
            iw, ih = max(0, min(x2, a2) - max(x1, a1)), max(0, min(y2, b2) - max(y1, b1))
            inter = iw * ih
            union = max((x2 - x1) * (y2 - y1) + (a2 - a1) * (b2 - b1) - inter, 1)
            if inter / union >= iou_thr:
                dup = True
                break
        if not dup:
            out.append(d)
    return out


def _abs(path: str) -> str:
    return path if os.path.isabs(path) else os.path.join(os.path.dirname(os.path.abspath(__file__)), path)


class _SimpleLoop:
    """Stand-in for GLib.MainLoop (OpenCV backend): run() waits until quit(). Wakes every 0.5 s to give signal handlers a chance to run."""

    def __init__(self):
        self._ev = threading.Event()

    def run(self):
        while not self._ev.is_set():
            self._ev.wait(timeout=0.5)

    def quit(self):
        self._ev.set()


class Channel:
    """State of one camera channel: GStreamer pipeline, latest frame, FPS · stats · cooldown, buffer for the monitor thread"""

    def __init__(self, cam_id: str, source: str, loop: bool, sync=None, capture: str = "gst", kind: str | None = None):
        self.id, self.source, self.loop, self.capture, self.sync = cam_id, source, loop, capture, sync
        self.kind = kind or classify_source(source)            # camera | stream | file (reflects the source_kind given by the server)
        self.input_state = "waiting"                           # waiting | receiving | reconnecting | lost
        self.retry_t0 = None                                   # start time of the live (gst) reconnect window
        self.retry_pending = False                             # whether a live (gst) restart timer is pending (one drop brings several error messages)
        self.t_start = time.monotonic()                        # time of PLAYING — reference for the first-frame budget (watch timer)
        self.last_frame_t = None                               # time the last frame was received — stall detection
        if capture == "gst":
            if source.startswith(("http://", "https://")) and self.kind == "file":
                raise ValueError(texts.t("runner.gst_http_unsupported", source=source))
            from gstreamer_inference import build_gst_pipeline           # gi is required only here
            self.pipeline = Gst.parse_launch(build_gst_pipeline(source, sync=sync))
            self.sink = self.pipeline.get_by_name("sink")
        else:                                                             # opencv: run() starts the reader thread
            self.pipeline = self.sink = None
        self.fps = FpsMeter()
        self.stats = {"frames": 0, "persons": 0, "matches": 0, "clip_ms": [],
                      "verify_runs": 0, "verify_rejected": 0, "verify_ms": [], "dropped": 0,
                      "judged_fresh": 0, "judged_cached": 0, "detected": 0}
        self.tracker = None       # attached by SearchPipeline depending on the track option
        self.pairs_reported = set()   # combined query: reported (person, vehicle) track pairs
        self.near_hist = {}           # (pid, vid) → last proximity frame (enter/exit judgment)
        self.last_report_t = float("-inf")
        self.recent_reports = deque(maxlen=20)   # for detecting repeated alarms (monotonic time, identity embedding, box, type, track)
        self.last_accept_t = 0.0          # last accepted time for the --max-fps low-power mode
        self.last_det_t = float("-inf")   # time a target was last detected (adaptive FPS boost)
        self.latest_pts = None            # video time of the latest frame (s, buffer pts of file/RTSP sources)
        self.cur_pts = None               # video time of the frame being processed now
        self.duration_s, self.total_frames, self.src_fps = 0.0, 0, 0.0   # for offline (file) analysis progress
        self.verbose_t = time.monotonic()
        self.frame_w = self.frame_h = 0
        self.latest = None            # latest frame the worker has not taken yet (overwriting = dropping older frames)
        self.capture_seq = 0          # received frame sequence number (dropped ones included) — capture_seq of the collection trace
        self.latest_cap = 0; self.cur_cap = 0
        self.rel_trace = {}           # this frame's relation candidates · exclusions · windows (for the collection trace)
        self.trace_events = []        # this frame's actual reports (for the collection trace)
        self.mon_latest, self.mon_cv = None, threading.Condition()
        self.writer = None
        self.alive = True


class SearchPipeline:
    def __init__(self, channels, query_npz, clip_engine, show=False, verbose=False,
                 conf_a=CONF_A, max_persons=3, report_cooldown=15.0, min_person_h=80, report_policy=None, riding_aux="auto",
                 wake_url=None, save_path=None, monitor_url=None, monitor_fps=0.0, offline_dir=None, offline_stride=2, max_fps=0.0,
                 idle_fps=0.0, boost_s=10.0, confirm_n=None, collect=None,
                 monitor_width=1280, monitor_quality=88, track=True, rejudge_every=30, track_ttl=15, track_iou=0.5,
                 sync=None, run_id=None, capture: str = "auto", latency_log=None, self_body=0.0,
                 report_scope="track", report_gap=3.0, group_boxes="suppress", dedupe=(8.0, 0.85, 0.9)):
        self.show, self.verbose = show, verbose
        # per-frame latency log (for benchmarks, off by default): one JSONL line per processed frame + one line per sLLM generation
        self.latency_log = Path(latency_log) if latency_log else None
        # exclude the wearer's body in first-person (bodycam) footage (off by default): a large 'person' box touching the bottom edge of the frame (within the self_body fraction at the bottom)
        # is taken to be the wearer's own arms · legs and left out of judgment. Other people right in front of the camera can be left out too, so it is an option.
        self.self_body = float(self_body or 0.0)
        self._lat_f, self._lat_lock = None, threading.Lock()
        self.conf_a = conf_a
        self.run_id = run_id                 # owner mark of this run (assigned by the PC). Carried in monitor frames · events to record 'which run the video belongs to'
        # IoU tracking + judgment cache: the per-frame cap (max_persons) becomes 'the number of tracks to judge anew', and the other tracks reuse their last judgment.
        # Since the same person is not fed to CLIP every frame, everyone on screen gets a label while the call count drops. With --no-track, the previous method.
        self.track, self.rejudge_every, self.track_ttl, self.track_iou = track, rejudge_every, track_ttl, track_iou
        self.monitor_url, self.monitor_fps = monitor_url, monitor_fps
        self._mon_width, self._mon_quality = monitor_width, monitor_quality
        self.max_persons = max_persons
        self.min_person_h = min_person_h   # skip attribute judgment for targets smaller than this (far away = noise)
        self.report_cooldown = report_cooldown
        # report spacing: track (default) = once per target (track), with only a minimum of report_gap seconds between alarms on the channel, highest-scoring candidates first.
        # channel = the former method (once per report_cooldown seconds on the channel). With tracking off (--no-track) there are no tracks, so it behaves as channel.
        # With the former method one false positive took up 15 s, pushing back the reports of real targets in the meantime (about 7 taxis) (seen in a street test).
        self.report_scope = report_scope if track else "channel"
        self.report_gap = float(report_gap)
        self.group_boxes = group_boxes            # suppress (default) = drop group boxes that contain 2 or more boxes of the same type (det_filter) / keep = former behavior
        # repeated-alarm suppression: when tracking breaks and the same target alarms again as a new track. Only right before a report, the whole candidate box is
        # embedded once with CLIP and compared with recent reports — within the window (s) · center distance ≤ box width×dist · similarity ≥ sim means the same target, and no alert is sent.
        # Checked against 312 alarms: caught 8 of 24 same-target repeats with 0 wrongly grouped pairs (CLIP similarity alone overlaps with other white cars · workers in the same vest)
        self.dedupe_window, self.dedupe_sim, self.dedupe_dist = (float(x) for x in dedupe)
        self._report_policy_cli = report_policy   # if given, the CLI (JSON) takes precedence over the query spec's report_policy
        self._riding_aux = riding_aux             # rollback switch: off = geometry only, auto = use auxiliary groups if the npz has them, on = warn if it does not
        self.wake_url = wake_url          # Channel #2: POST match events to the upper LLM (orchestrator)
        # offline (recorded video) analysis: full speed, no cooldown (once per track), JSONL + thumbnail per match instead of sLLM · wake,
        # and at the end summary.json plus one 'offline_done' wake
        self.max_fps = float(max_fps or 0.0)      # 0 = no limit
        self.idle_fps = float(idle_fps or 0.0)    # adaptive: cap when there is no target (0 = off)
        self.confirm_n = int(confirm_n) if confirm_n else 1      # default 1 (recall first; offline results are also reviewed by a person via thumbnails). 2 = 2 of the last 3 (precision first)
        self.boost_s = float(boost_s)
        self.offline = Path(offline_dir) if offline_dir else None
        self.offline_stride = max(1, int(offline_stride))
        self.offline_rows, self.offline_t0 = [], time.time()
        self._offline_last_progress = 0.0
        self.save_path = save_path        # bounding-box video for demos (suffix _<cam>.mp4 when there are several channels)
        self._stopped = False
        self._worker_thread, self._mon_threads = None, []       # threads to join at shutdown

        # ── shared models (one set per process) — built with per-family adapters (model_adapters) ──
        _mlay = config.manifest_layer("attribute_matcher") or {}
        self.matcher = make_matcher(_mlay or {"family": "clip"}, clip_engine, query_npz)
        self.matcher_layer, self.matcher_engine = dict(_mlay or {}), clip_engine      # for the startup report
        self.collectors = {}
        if collect:                                      # collection for training (OFF by default, --collect DIR)
            from collect import Collector
            import hashlib
            lay = config.manifest_layer("attribute_matcher") or {}
            eng = Path(_abs(lay["engine"])) if lay.get("engine") else (Path(clip_engine) if clip_engine else None)
            enc_meta = {"encoder_card": lay.get("card_id") or lay.get("hf_id"), "engine": eng.name if eng else None,
                        "engine_sha256": hashlib.sha256(eng.read_bytes()).hexdigest() if eng and eng.exists() else None,
                        "preprocess": lay.get("preprocess"), "image_size": lay.get("image_size")}
            for cdef in channels:                        # at this point channels is the dict list from parse_channels (Channel objects are created later)
                cid = cdef["id"] if isinstance(cdef, dict) else cdef.id
                c = Collector(collect["dir"], cid, collect.get("segment") or "default", head_mask=collect.get("head_mask", True),
                              emb=collect.get("emb", True), keyframe_s=collect.get("keyframe_s", 3.0), types=collect.get("types") or ("person",),
                              min_track_frames=collect.get("min_track_frames", 0))
                c.matcher = self.matcher; c.encoder_meta = enc_meta
                self.collectors[cid] = c
            print(texts.t("runner.collect_on", dir=collect['dir'], sessions=', '.join(c.session_id for c in self.collectors.values()), head_mask='ON' if collect.get('head_mask', True) else 'OFF', emb='ON' if collect.get('emb', True) else 'OFF'))
        q = self.matcher.spec
        # domain run snapshot — embedded in the query. Old queries without one keep the former city-road behavior.
        self.domain_rt = q.get("domain_runtime") or {}
        # per-target minimum judgment height (px): the pack's targets[].min_h — the person default (--min-person-h) does not suit small objects such as license plates
        self.min_h_by_type = {t: int(v["min_h"]) for t, v in (self.domain_rt.get("targets") or {}).items() if v.get("min_h")}
        # per-target detection confidence floor (pack targets[].min_conf): the pack decides which targets need a higher threshold than the detector's global conf (e.g. scene false positives of the license-plate model)
        self.min_conf_by_type = {t: float(v["min_conf"]) for t, v in (self.domain_rt.get("targets") or {}).items() if v.get("min_conf")}
        self.domain_name = q.get("domain") or (texts.t("runner.no_domain_snapshot") if not self.domain_rt else None)
        self.target_ko = {t: ((v.get("display_name") or {}).get(texts.PROMPT_LANG) or TARGET_KO.get(t) or t)     # names in the prompt
                          for t, v in ((self.domain_rt.get("targets") or {})).items()} or dict(TARGET_KO)
        self.target_type = q.get("target_type", "person")
        self.compound = self.target_type == "compound"          # combined query: 2 target kinds + a relation (person ∧ vehicle)
        self.target_types = [t["type"] for t in q["targets"]] if self.compound else [self.target_type]
        self.relation = q.get("relation") if self.compound else None
        # report priority policy: CLI > query spec (written by the LLM to fit the domain) > default. Within the cooldown, candidate pairs are sorted in this order and the first pair is reported
        self.report_policy = relations.normalize_policy(self._report_policy_cli or q.get("report_policy") or relations.DEFAULT_REPORT_POLICY) if self.compound else None
        if self.compound:
            print(texts.t("runner.report_priority", priority=self.report_policy['priority']) + (texts.t("runner.report_class_order", order=self.report_policy['object_class_order']) if self.report_policy['object_class_order'] else ""))
        # ── auxiliary group riding: the text vectors of approved candidates (candidate_clip.json) come embedded in the npz (attach_aux.py).
        #    per person track: context-crop (variant) embedding → p(riding) → τ·δ judgment → combined with geometry (geo_priority: if geometry says riding it stands; the model only adds exclusions).
        #    A judgment is valid only within valid_s. With --riding-aux off, geometry only (rollback).
        #    Auxiliary groups **take the name as a parameter**: aux_groups.<name> in the npz meta + array aux_<name>_emb.
        #    The default group riding keeps the existing array names, so old query files work as-is.
        #    Currently only riding is used to select the subject of the near relation; the other groups are judged and only recorded on the track.
        self.aux_groups = {}
        self.aux = None
        if self.compound and self._riding_aux != "off":
            qn = np.load(query_npz)
            for gname, ag in sorted((q.get("aux_groups") or {}).items()):
                key = f"aux_{gname}_emb"
                if not (ag and ag.get("enabled", True)):
                    continue
                if key not in qn.files:
                    print(texts.t("runner.aux_missing_array", gname=gname, key=key)); continue
                vn = ag.get("variant", "c0.5_0.8"); sx, sy = next(((x, y) for n, x, y in CTX_VARIANTS if n == vn), (0.5, 0.8))
                # subject · parameters: the attached block first (what was actually attached), else the domain snapshot, else person (former behavior).
                # merged **field by field** so the domain's rule of the same name does not overwrite the candidate · threshold meta.
                drule = ((self.domain_rt.get("aux_groups") or {}).get(gname)) or {}
                self.aux_groups[gname] = {
                    "name": gname, "emb": qn[key].astype(np.float32), "variant": vn, "sx": sx, "sy": sy,
                    "tau": float(ag.get("tau", 0.5)), "delta": float(ag.get("delta", 0.0)),
                    "policy": ag.get("combine_policy", "geo_priority"), "valid_s": float(ag.get("valid_s", 5.0)),
                    "candidate_id": ag.get("candidate_id"), "labels": ag.get("labels", [gname, f"not_{gname}"]),
                    "subject": ag.get("subject") or drule.get("subject") or "person",
                    "params": drule.get("params") or {}}
                a = self.aux_groups[gname]
                print(texts.t("runner.aux_on", gname=gname, candidate_id=a['candidate_id'], subject=a['subject'], vn=vn, tau=a['tau'], delta=a['delta'], policy=a['policy'], valid_s=a['valid_s']))
            self.aux = self.aux_groups.get("riding")     # group used to select the near subject (a name the relation rules know)
            if not self.aux_groups and self._riding_aux == "on":
                print(texts.t("runner.aux_absent"))
        elif self.compound:
            print(texts.t("runner.aux_off"))
        # ── **multiple** detectors: load every detect layer of the chain.
        #    Why: with a single detector slot, the moment a license-plate model goes in, person · vehicle drop out, and combined requests such as "the license plate of the white SUV" become impossible.
        #    Each detector sets its triggers only from **its own layer's targets/detection phrases**, and the results are merged with per-type duplicates removed.
        det_layers = detect_layers(config.manifest())
        if det_layers:
            from rtdetr_detector import evict_page_cache
            print(texts.t("runner.cache_evicted", count=evict_page_cache()))
            self.detectors = []                            # [(layer name, detector, class→target type)]
            skipped = []
            self.detector_layers = {name: L for name, L in det_layers}   # layer meta for the startup report
            for name, L in det_layers:
                # Check **before loading the engine** whether this detector can output this query's targets — so the engines of unrelated detectors
                # are not loaded onto the GPU (the rule already used for attribute layers). So even with two detectors installed,
                # a query that uses only one of them costs nothing extra.
                if L.get("open_vocab"):
                    # open-vocabulary detector: trigger = the detection phrases of the query npz (pack prompts → make_query). The manifest targets are empty.
                    try:
                        from owl_detector import load_detector_queries
                        prompts, ptypes, _emb = load_detector_queries(query_npz)
                        c2t = {p: t for p, t in zip(prompts, ptypes) if t in self.target_types}
                    except SystemExit as e:
                        skipped.append(f"{name}: {e}")
                        print(texts.t("runner.detector_skipped_error", name=name, error=e))
                        continue
                else:
                    targets = L.get("targets") or {}
                    c2t = {c: tt for tt in self.target_types for c in (targets.get(tt) or [])}
                if not c2t:
                    skipped.append(texts.t("runner.detector_cannot_target", name=name, targets=','.join(self.target_types)))
                    print(texts.t("runner.detector_skipped_target", name=name))
                    continue
                obj = make_detector(L, _abs(L["engine"]), conf_a, query_npz=query_npz)
                if L.get("open_vocab"):
                    print(texts.t("runner.detector_open_vocab", name=name, model=L.get('hf_id') or L['engine'], size=getattr(obj, 'size', '?'), sentences=len(obj.prompts), conf=obj.conf_thresh, types=sorted(c2t)))
                else:
                    hw = tuple(L.get("input_hw") or (640, 640))
                    print(texts.t("runner.detector_info", name=name, model=L.get('hf_id') or L['engine'], classes=len(L.get('classes') or []), w=hw[1], h=hw[0], types=sorted(c2t)))
                self.detectors.append((name, obj, c2t))
            self.skipped_detectors = list(skipped)          # startup report: detectors not loaded and the reasons
            if not self.detectors:
                raise SystemExit(texts.t("runner.no_detector_for_query") + "; ".join(skipped))
            self.cls_to_type = {}
            for _, _, c2t in self.detectors:
                self.cls_to_type.update(c2t)
            covered = set(self.cls_to_type.values())
            missing = [tt for tt in self.target_types if tt not in covered]
            if missing:
                raise SystemExit(texts.t("runner.detectors_cannot_cover", detectors=[n for n, _, _ in self.detectors], missing=missing, covered=sorted(covered)))
            self.trigger_classes = set(self.cls_to_type)
            self.detector = self.detectors[0][1]           # compatibility with old code that used a single reference
            if len(self.detectors) > 1:
                print(texts.t("runner.detectors_parallel", count=len(self.detectors), iou=DET_DEDUP_IOU))
        else:
            self.detector = make_detector({"family": "rtdetr", "engine": ENGINE_A, "classes": CLASSES_A}, ENGINE_A, conf_a)
            self.cls_to_type = {TRIGGER_A_CLASS: "person"}
            self.trigger_classes = {TRIGGER_A_CLASS}
            self.detectors = [("model_a", self.detector, dict(self.cls_to_type))]
            self.detector_layers, self.skipped_detectors = {"model_a": {"engine": ENGINE_A, "classes": CLASSES_A}}, []
            if self.target_types != ["person"]:
                raise SystemExit(texts.t("runner.model_a_person_only", target_types=self.target_types))
        if self.compound:
            print(texts.t("runner.compound_query", targets=' ∧ '.join(self.target_types), relation=self.relation.get('type'), description=self.relation.get('description', '')))
        print(texts.t("runner.search_query", query_id=q['query_id'], description=q['description']))
        print(texts.t("runner.attribute_groups") + ", ".join(f"{g.get('type', '')[:1]}:{g['name']}={g['target']}" for g in q["groups"])
              + (texts.t("runner.rule", rule=self.matcher.rule) if not self.compound else ""))
        # layer chain — of the attribute layers in manifest chain order, the first is the main matcher (self.matcher); the rest
        # run after it under a when(always|matched|not_matched) condition. Layers are added · removed just by editing the manifest.
        self.stages = []
        man = config.manifest(); layers = man.get("layers", {})
        self.llm_layer = next(({"name": n, **L} for n, L in layers.items() if (L or {}).get("type") == "llm"), None)   # edge sLLM (edge_llm) — not part of the CV chain
        layers = {n: L for n, L in layers.items() if (L or {}).get("type") != "llm"}
        chain = man.get("chain") or [n for n in ("detector", "attribute_matcher", "verifier") if n in layers]
        attr = [n for n in chain if n in layers and
                (layers[n].get("type") or ("detect" if n in ("detector", "person_detector") else "attribute")) == "attribute"]
        self.inactive = {}                         # layer name → reason it is inactive (manual OFF / target type mismatch)
        self.stage_layers = {}                     # layer meta of the loaded re-verifiers (for the startup report)
        for n in attr[1:]:
            L = layers[n]
            # layer ON/OFF (manifest enabled) + applicable target types (target_types): layers for another domain are skipped automatically
            if not L.get("enabled", True):
                self.inactive[n] = texts.t("runner.layer_off_manual"); print(texts.t("runner.layer_disabled", n=n)); continue
            tt = L.get("target_types")
            if tt and not set(tt) & set(self.target_types):
                self.inactive[n] = texts.t("runner.layer_type_mismatch", layer_types=','.join(tt), query_types=','.join(self.target_types))
                print(texts.t("runner.layer_type_mismatch_log", n=n, tt=tt, target_types=self.target_types)); continue
            prefix = re.sub(r"[^A-Za-z0-9._-]+", "__", L.get("hf_id", n)) + "__"
            comb = L.get("combine") or None          # combine policy (combine_policy: replace/groups/avg/vote)
            # With the groups policy (overwrite only the groups that were more accurate in quantitative evaluation), running it for target types that do not ask about those groups
            # changes nothing → skipped per type. E.g. in a helmet∧motorcycle query, OWLv2 (gender,bag) is irrelevant to both → skipped entirely,
            # ViT-L (gender,headwear,hair) only on person crops. (measured on road footage: L3 took 450ms~1.1 s per frame, dropping to 2 FPS)
            # Deciding this **before** loading the engine keeps unrelated layers (OWLv2 184MB) off the GPU.
            skip_types, lg = set(), set()
            if combine_policy.policy_of(comb) == "groups":
                lg = set(comb.get("groups_from_layer") or [])
                for tt in self.target_types:
                    qg = {g["name"] for g in self.matcher.groups_by_type.get(tt if self.compound else None, self.matcher.groups)}
                    if not lg & qg:
                        skip_types.add(tt)
            if skip_types == set(self.target_types):
                self.inactive[n] = texts.t("runner.layer_unrelated", groups=','.join(sorted(lg)))
                print(texts.t("runner.layer_unrelated_log", n=n, groups=sorted(lg))); continue
            try:
                why = unsupported_reason(L, "attribute")   # if unsupported, record the reason instead of skipping silently
                if why:
                    self.inactive[n] = why
                    print(texts.t("runner.layer_skipped", n=n, why=why)); continue
                vm = make_matcher(L, _abs(L["engine"]), query_npz, prefix=prefix)
                self.stages.append((n, vm, L.get("when", "matched"), comb, skip_types))
                self.stage_layers[n] = L                        # for the startup report
                print(texts.t("runner.layer_added", n=n, model=L.get('hf_id'), when=L.get('when', 'matched'), combine=combine_policy.describe(comb))
                      + (texts.t("runner.layer_skip_types", types=','.join(sorted(skip_types))) if skip_types else "") + ")")
            except KeyError as e:
                print(texts.t("runner.layer_skipped_error", n=n, error=e))
        self.chain_names = [n for n in chain if n in layers and n not in self.inactive]
        # matcher layer name = the first non-detector layer in the chain. chain_names[1] is wrong with two detectors, since it is the second detector
        self.matcher_name = next((n for n in self.chain_names if n not in self.detector_layers), "attribute_matcher")
        det_layer = layers.get(chain[0]) if chain else None
        if det_layer is not None and not det_layer.get("enabled", True):
            print(texts.t("runner.base_detector_disabled", name=chain[0]))
        edge = q.get("edge") or {}
        self.scene = (edge.get("scene") or "").strip() or EDGE_DEFAULT_SCENE
        style = (edge.get("report_style") or "").strip()
        # no .format() — the JSON braces in the prompt body would be read as placeholders (KeyError observed)
        tko = texts.p("prompt.search_target_relation", targets="+".join(self.target_ko.get(t, t) for t in self.target_types)) if self.compound \
            else self.target_ko.get(self.target_type, texts.p("prompt.search_target_default"))
        _tail = ((texts.p("prompt.search_compound_tail") if self.compound else "")
                 + (texts.p("prompt.search_style_tail", style=style) if style else ""))
        self.search_prompt = SEARCH_PROMPT.replace("{target}", tko) + _tail
        self.search_prompt_det = SEARCH_PROMPT_DET.replace("{target}", tko) + _tail     # for detection events without attributes
        print(texts.t("runner.edge_prompt", scene=self.scene) + (texts.t("runner.edge_style", style=style) if style else texts.t("runner.edge_no_style")))

        # ── channels ──
        self.capture = capture if capture != "auto" else ("gst" if HAVE_GST else "opencv")
        if self.capture == "gst" and not HAVE_GST:
            raise SystemExit(texts.t("runner.no_gi"))
        self.channels = [Channel(c["id"], c["source"], c.get("loop", False), sync=sync, capture=self.capture, kind=c.get("kind")) for c in channels]
        print(texts.t("runner.capture_backend", capture=self.capture) + ("" if self.capture == "gst" else texts.t("runner.capture_opencv")))
        if self.offline:
            self.offline.mkdir(parents=True, exist_ok=True)
            self.report_cooldown = 0.0
            self.report_gap = 0.0                          # offline runs at full speed — no wall-clock spacing (once per track still applies)
            for ch in self.channels:
                try:
                    cap = cv2.VideoCapture(ch.source)
                    if cap.isOpened():
                        ch.total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)); ch.src_fps = float(cap.get(cv2.CAP_PROP_FPS) or 0)
                        ch.duration_s = ch.total_frames / ch.src_fps if ch.src_fps else 0.0
                    cap.release()
                except Exception:
                    pass
            print(texts.t("runner.offline_start", offline=self.offline) + ", ".join(f"{ch.id}: {ch.source} {ch.duration_s:.1f}s/{ch.total_frames}f@{ch.src_fps:.0f}" for ch in self.channels))
        if self.track:
            for ch in self.channels:
                ch.tracker = IouTracker(self.track_iou, self.track_ttl)
            print(texts.t("runner.tracking", track_iou=self.track_iou, track_ttl=self.track_ttl, rejudge_every=self.rejudge_every, max_persons=max_persons))
        self._frame_cv = threading.Condition()
        for ch in self.channels:
            if ch.sink is not None:
                ch.sink.connect("new-sample", self._on_frame, ch)
            if monitor_url:
                _t = threading.Thread(target=self._monitor_loop, args=(ch,), daemon=True, name=f"monitor-{ch.id}"); _t.start()
                self._mon_threads.append(_t)
        print(texts.t("runner.channels", count=len(self.channels)) + ", ".join(f"{c.id}={c.source}{' (loop)' if c.loop else ''}" for c in self.channels))
        self.loop = GLib.MainLoop() if self.capture == "gst" else _SimpleLoop()

    # ── frame reception (GStreamer streaming thread) → kept only as the channel's latest frame ──
    def _on_frame(self, sink, ch: Channel):
        """GStreamer appsink callback — unpacks the buffer to BGR and hands it to the shared _ingest."""
        sample = sink.emit("pull-sample")
        if sample is None:
            return Gst.FlowReturn.OK
        buf, caps = sample.get_buffer(), sample.get_caps()
        w = caps.get_structure(0).get_value("width")
        h = caps.get_structure(0).get_value("height")
        ok, info = buf.map(Gst.MapFlags.READ)
        if not ok:
            ch.capture_seq += 1
            return Gst.FlowReturn.OK
        stride = info.size // h
        if stride == w * 3:
            frame = np.ndarray((h, w, 3), buffer=info.data, dtype=np.uint8).copy()
        else:
            frame = (np.frombuffer(info.data, dtype=np.uint8, count=stride * h)
                     .reshape(h, stride)[:, :w * 3].reshape(h, w, 3).copy())
        pts = buf.pts
        buf.unmap(info)
        ch.last_frame_t = time.monotonic()
        if ch.input_state != "receiving":                      # first frame / first frame after reconnecting — reported from the main loop
            was, ch.input_state, ch.retry_t0 = ch.input_state, "receiving", None
            if was == "reconnecting":
                GLib.idle_add(self._post_input_state, ch, "reconnected", None)
        self._ingest(ch, frame, (pts / 1e9) if pts is not None and pts != Gst.CLOCK_TIME_NONE else None)
        return Gst.FlowReturn.OK

    def _ingest(self, ch: Channel, frame, pts_s):
        """Shared by the capture backends: receive sequence number · size · offline stride · low-power fps cap · latest-frame replacement (used by both the Gst callback and the OpenCV thread)."""
        ch.capture_seq += 1                                   # receive sequence number: counted even if dropped below (for computing gaps in the trace)
        ch.frame_h, ch.frame_w = frame.shape[0], frame.shape[1]
        if self.offline:
            ch.ingest_n = getattr(ch, "ingest_n", 0) + 1
            if (ch.ingest_n - 1) % self.offline_stride:        # process only every stride-th frame (the others are decoded and skipped)
                return
        cap = self._fps_cap(ch)
        if cap and not self.offline:                              # low power: processing rate cap — excess frames are dropped here so the worker · GPU can rest
            now = time.monotonic()
            if now - ch.last_accept_t < 1.0 / cap:
                ch.stats["dropped"] += 1
                return
            ch.last_accept_t = now
        with self._frame_cv:
            if self.offline:                                    # offline: wait until the worker consumes it → 0 dropped (accuracy first)
                while ch.latest is not None and not self._stopped:
                    self._frame_cv.wait(timeout=0.5)
            elif ch.latest is not None:
                ch.stats["dropped"] += 1        # if the worker cannot keep up, older frames are dropped (real time first)
            ch.latest = frame; ch.latest_cap = ch.capture_seq
            ch.latest_pts = pts_s; ch.latest_t = time.monotonic()      # receive time — reference for the wait (q_ms) in the latency log
            self._frame_cv.notify()

    def _post_input_state(self, ch: Channel, state: str, reason: str | None = None):
        """Notify the server of input state changes (lost/reconnecting/reconnected) — no silent death. The runner continues even if this fails.
        State values are only waiting|receiving|reconnecting|lost — 'reconnected' is just a report event and does not change the state (a frame raises it to receiving).
        HTTP is sent from a separate thread — so the GLib main loop (bus · timers · signals) is not blocked for 3 s at a time."""
        if state != "reconnected":
            ch.input_state = state
        print(texts.t("runner.input_state", id=ch.id, state=state) + (f" — {reason}" if reason else ""), flush=True)
        base = None
        for u in (self.monitor_url, getattr(self, "wake_url", None)):
            if u:
                base = u.rsplit("/monitor/", 1)[0] if "/monitor/" in u else u.rsplit("/event", 1)[0]; break
        if not base:
            return
        payload = {"run_id": self.run_id, "camera": ch.id, "source": ch.source, "kind": ch.kind, "state": state, "reason": reason, "at": time.strftime(TS_FMT)}

        def _send():
            try:
                requests.post(base + "/monitor/input", json=payload, timeout=3)
            except requests.RequestException:
                pass
        threading.Thread(target=_send, daemon=True, name=f"input-state-{ch.id}").start()

    def _cv_reader(self, ch: Channel):
        """OpenCV capture thread (one per channel, PC local runtime). number = camera index, path = file, rtsp/rtp/.sdp/http live = stream.
        Files play at the original fps (full speed with --no-sync or offline); at EOS, rewind with --loop, otherwise close the channel.
        Live (stream/camera) is processed by **receive time**, without pacing · rewinding · file PTS; on a drop it tries to reconnect for STREAM_RETRY_S, then
        closes the channel as input lost — without file-rewind retries or log floods."""
        src = int(ch.source) if ch.source.isdigit() else ch.source
        is_stream = ch.kind == "stream"
        is_file = ch.kind == "file"
        if ch.source.endswith(".sdp"):                        # receiving RTP push (.sdp): the ffmpeg backend opens it only if rtp/udp is allowed (camera node)
            os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "protocol_whitelist;file,rtp,udp")

        if ch.source.startswith(("http://", "https://")):     # http live: 5 s cap on socket I/O — without it read() blocks indefinitely and the reconnect budget is meaningless
            os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "timeout;5000000|rw_timeout;5000000")   # process-wide: the value of the channel opened first stays

        def _open():
            return cv2.VideoCapture(src, cv2.CAP_FFMPEG) if is_stream else cv2.VideoCapture(src)

        cap = _open()
        if not cap.isOpened():
            if is_file:
                self._post_input_state(ch, "lost", texts.t("runner.cannot_open", source=ch.source))
                self._channel_done(ch); return
            print(texts.t("runner.cannot_open_retry", id=ch.id, budget=f"{STREAM_FIRST_FRAME_S:.0f}", source=ch.source), flush=True)   # live sources retry, as on the gst path
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0) if cap.isOpened() else 0.0
        pace = (1.0 / fps) if (is_file and fps > 0 and ch.sync is not False and not self.offline) else 0.0
        n, t0 = 0, time.monotonic()
        print(texts.t("runner.opencv_capture", id=ch.id, source=ch.source, kind=ch.kind, w=int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
                      h=int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)), fps=f" @{fps:.1f}fps" if fps else "",
                      pace=texts.t("runner.realtime_pace") if pace else ""), flush=True)
        first = True; retry_t0 = None
        while not self._stopped and ch.alive:
            ok, frame = cap.read()
            if not ok:
                if is_file:
                    if ch.loop:
                        cap.set(cv2.CAP_PROP_POS_FRAMES, 0); n, t0 = 0, time.monotonic()
                        print(texts.t("runner.eos_rewind", id=ch.id, result="ok")); continue
                    print(f"[INFO] [{ch.id}] End of stream"); break
                # live: first-frame limit / reconnect window
                now = time.monotonic()
                budget = STREAM_FIRST_FRAME_S if first else STREAM_RETRY_S
                if retry_t0 is None:
                    retry_t0 = now
                    if not first:
                        self._post_input_state(ch, "reconnecting", texts.t("runner.frames_stopped"))
                if now - retry_t0 > budget:
                    self._post_input_state(ch, "lost", (texts.t("runner.no_first_frame") if first else texts.t("runner.reconnect_failed")) + f" ({budget:.0f}s)")
                    break
                time.sleep(2.0)
                cap.release(); cap = _open()
                if not cap.isOpened():
                    continue
                continue
            n += 1
            if retry_t0 is not None and not first:
                self._post_input_state(ch, "reconnected", None)
            if first:
                ch.input_state = "receiving"; first = False
            retry_t0 = None
            pts_s = (n / fps) if (is_file and fps > 0) else (time.monotonic() - t0)   # live uses the receive time (not file PTS)
            if frame.ndim == 2:
                frame = cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
            self._ingest(ch, np.ascontiguousarray(frame), pts_s)
            if pace:
                lag = (t0 + n * pace) - time.monotonic()
                if lag > 0:
                    time.sleep(lag)
        cap.release()
        if not self._stopped:
            self._channel_done(ch)

    def _fps_cap(self, ch: Channel) -> float:
        """Adaptive FPS: rest at idle_fps while no target is visible, and raise to max_fps (0=unlimited) for boost_s seconds after a detection"""
        if self.idle_fps and (time.monotonic() - ch.last_det_t) >= self.boost_s:
            return self.idle_fps
        return self.max_fps

    # ── inference worker: channel round-robin, shared engines ──
    def _worker(self):
        i = 0
        while not self._stopped:
            with self._frame_cv:
                if not any(c.latest is not None for c in self.channels) and not self._frame_cv.wait(timeout=1.0):
                    continue
                n = len(self.channels); pick = None
                for k in range(n):                      # in order, starting after the last processed channel
                    ch = self.channels[(i + 1 + k) % n]
                    if ch.latest is not None:
                        pick, i = ch, (i + 1 + k) % n
                        break
                if pick is None:
                    continue
                frame, pick.latest = pick.latest, None
                pick.cur_pts = pick.latest_pts; pick.cur_cap = pick.latest_cap
                t_in = getattr(pick, "latest_t", None)
                self._frame_cv.notify_all()                    # release offline back-pressure
            t_start = time.monotonic()
            try:
                self._process(frame, pick)
            except Exception as e:                      # so an error in one channel does not kill everything
                print(texts.t("runner.process_error", id=pick.id, error_type=type(e).__name__, error=e))
            if self.latency_log is not None:
                self._lat_frame(pick, t_in, t_start, time.monotonic())

    def _process(self, frame, ch: Channel):
        ch.fps.tick(); ch.stats["frames"] += 1
        if self.offline and time.monotonic() - self._offline_last_progress >= 2.0:
            self._offline_last_progress = time.monotonic()
            t = ch.cur_pts or 0.0
            pct = f" ({t / ch.duration_s:.0%})" if ch.duration_s else ""
            print(texts.t("runner.offline_progress", id=ch.id, t=f"{t:.1f}", duration=f"{ch.duration_s:.1f}", pct=pct, frames=ch.stats['frames'], dropped=ch.stats['dropped'], matches=ch.stats['matches'], fps=f"{ch.fps.value:.1f}"), flush=True)
        t0 = time.perf_counter()
        detected = []
        ch.lat = {"det": {}}
        for _name, _dobj, _c2t in self.detectors:          # each detector picks triggers only with **its own** mapping (unrelated detectors were never loaded)
            _td = time.perf_counter()
            _dets = _dobj.detect(frame)
            _dms = (time.perf_counter() - _td) * 1000
            layer_stat(ch, _name, _dms)   # per-detector time — the total (ms_a) is not split arbitrarily
            ch.lat["det"][_name] = round(_dms, 2)
            for d in _dets:
                if d["class_name"] in _c2t:
                    d["type"], d["det_layer"] = _c2t[d["class_name"]], _name
                    detected.append(d)
        if len(self.detectors) > 1:
            detected = dedup_detections(detected)          # merge into one when two detectors output the same object
        if self.group_boxes == "suppress" and len(detected) > 2:
            detected, _grp = suppress_group_boxes(detected)   # detections that group several objects into one box are not judged (the individual boxes inside remain)
            if _grp:
                ch.stats["group_boxes"] = ch.stats.get("group_boxes", 0) + len(_grp)
        if self.min_conf_by_type:                              # per-target confidence floor set by the pack (applied on top of the detector's global conf)
            detected = [d for d in detected if float(d.get("confidence") or 0) >= self.min_conf_by_type.get(d["type"], 0.0)]
        ms_a = (time.perf_counter() - t0) * 1000
        # attribute judgment only for large enough targets — a 20px far-away crop gives only noise, even from CLIP
        persons = [d for d in detected if (d["bbox"][3] - d["bbox"][1]) >= self.min_h_by_type.get(d.get("type"), self.min_person_h)]
        if self.self_body > 0 and persons:
            H, W = ch.frame_h, ch.frame_w
            keep = [d for d in persons if not (d.get("type") == "person" and d["bbox"][3] >= H * (1 - self.self_body)
                                               and ((d["bbox"][3] - d["bbox"][1]) >= 0.15 * H or (d["bbox"][2] - d["bbox"][0]) >= 0.15 * W))]
            ch.stats["self_body_excluded"] = ch.stats.get("self_body_excluded", 0) + len(persons) - len(keep)
            persons = keep
        if persons:
            ch.last_det_t = time.monotonic()           # adaptive FPS: boost only while a target big enough to judge is visible (small far-away detections excluded)
        ch.stats["detected"] += len(detected)
        results, ms_clip, ms_verify, fresh_n = [], 0.0, 0.0, 0
        new_judgments, seen, picks, pairs = [], [], [], []
        ch.rel_trace, ch.trace_events = {}, []
        if ch.tracker is not None:
            seen = ch.tracker.update(persons)
            picks = ch.tracker.pick_for_judgment(seen, self.max_persons, self.rejudge_every)
            if picks:
                rs, ms_clip, ms_verify = self._judge_many(frame, [t.det["bbox"] for t in picks], ch,
                                                          [t.det.get("type") for t in picks] if self.compound else None)
                for t, r in zip(picks, rs):
                    t.mark(r, ch.tracker.frame)
                if self.aux_groups:
                    ms_aux = self._aux_judge(frame, picks, ch)
                    ch.stats.setdefault("aux_ms", []).append(ms_aux)
                    for _g in self.aux_groups:                      # instrumentation of the auxiliary heads — no longer uninstrumented
                        layer_stat(ch, f"aux_{_g}", ms_aux / max(len(self.aux_groups), 1))
                if self.collectors:                     # collection trace: only this frame's new judgments (cache reuse is the result_ref in seen)
                    new_judgments = [{"ref": f"j:{t.id}:{ch.tracker.frame}", "track": t.id, "type": t.det.get("type"),
                                      "matched": bool(r["matched"]), "score": r["score"], "hits": r["hits"],
                                      "groups": {k: {"label": g["label"], "prob": g["prob"], "hit": bool(g["hit"])} for k, g in r["groups"].items()},
                                      "aux": r.get("aux"), "rejected_by": r.get("rejected_by")} for t, r in zip(picks, rs)]
            fresh_ids = {t.id for t in picks}
            for t in seen:
                if t.result is not None:
                    r = dict(t.result); r["track"] = t.id; r["cached"] = t.id not in fresh_ids
                    results.append((t.det, r))
            fresh_n = len(picks)
            ch.stats["judged_fresh"] += fresh_n
            ch.stats["judged_cached"] += len(results) - fresh_n
            # report only 'newly judged, matching tracks' not yet reported — the same person is not reported again every cooldown
            # multi-view confirmation: with confirm_n>1, only tracks that matched confirm_n of the last 3 judgments (offline default 2) — the reported result is the best-scoring judgment (best)
            # track method: from all tracks visible in this frame (cached judgments included) — so a target that waited because of the spacing does not drop out of the candidates until its next judgment
            _track = self.report_scope == "track"
            report_cands = [(t.det, (t.best or t.result), t)
                            for t in report_candidates(seen if _track else picks, self.confirm_n, by_score=_track)]
        else:
            # attribute judgment for at most N targets, largest first (latency cap) — the previous method without tracking
            persons.sort(key=lambda d: (d["bbox"][2] - d["bbox"][0]) * (d["bbox"][3] - d["bbox"][1]), reverse=True)
            top = persons[:self.max_persons]
            if top:
                rs, ms_clip, ms_verify = self._judge_many(frame, [d["bbox"] for d in top], ch,
                                                          [d.get("type") for d in top] if self.compound else None)
                results.extend(zip(top, rs))
            fresh_n = len(results)
            ch.stats["judged_fresh"] += fresh_n
            report_cands = [(d, r, None) for d, r in results if r["matched"]]
        if ms_verify:
            ch.stats["verify_ms"].append(ms_verify)
        ch.stats["persons"] += len(results)
        if fresh_n:
            ch.stats["clip_ms"].append(ms_clip / fresh_n)
        judged = {id(d) for d, _ in results}
        others = [d for d in detected if id(d) not in judged]   # targets detected but without a judgment (cache included) (drawn in gray)

        matched = [(d, r) for d, r in results if r["matched"]]
        now = time.monotonic()
        pairs = []
        if self.compound and ch.tracker is not None:
            _tr = time.perf_counter()
            pairs = self._relations(ch, seen)
            layer_stat(ch, "relation", (time.perf_counter() - _tr) * 1000)   # instrumentation of relation judgment
            f_ = ch.tracker.frame
            ranked = relations.rank_candidates(
                [{"subject": {"bbox": p.bbox, "matched": p.last_matched == f_, "age": f_ - p.born, "state_margin": float(getattr(p, "state_margin", 1.0))},
                  "object": {"bbox": v.bbox, "class": v.det.get("class_name")}, "gap": relations.h_gap(p.bbox, v.bbox), "pv": (p, v, rel)}
                 for p, v, rel in pairs if (p.id, v.id) not in ch.pairs_reported], self.report_policy)
            report_cands = [(c["pv"][0].det, self._pair_result(c["pv"][0], c["pv"][1], c["pv"][2]), (c["pv"][0], c["pv"][1])) for c in ranked]
            matched = [(p.det, p.result) for p, v, rel in pairs]        # only pairs that also satisfy the relation are a 'match'
        elif self.compound:
            report_cands = []; matched = []          # combined queries need tracking (no relation judgment with --no-track)
        _gap = self.report_gap if self.report_scope == "track" else self.report_cooldown
        if report_cands and (now - ch.last_report_t) >= _gap:
            pick = self._pick_non_repeat(frame, ch, report_cands, now)
        else:
            pick = None
        if pick is not None:
            ch.last_report_t = now
            ch.stats["matches"] += 1
            d, r, t = pick
            if isinstance(t, tuple):                  # combined pair (person, vehicle)
                ch.pairs_reported.add((t[0].id, t[1].id))
                ch.trace_events.append({"ref": f"{ch.id}:{ch.tracker.frame}:{t[0].id}:{t[1].id}", "p": t[0].id, "v": t[1].id,
                                        "rel": r.get("relation", {}).get("type"), "pts": ch.cur_pts, "t_wall": round(time.monotonic(), 3),
                                        "wall_clock": time.strftime("%Y-%m-%d %H:%M:%S")})
            elif t is not None:
                t.reported = True
                ch.trace_events.append({"ref": f"{ch.id}:{ch.tracker.frame}:{t.id}", "track": t.id, "pts": ch.cur_pts,
                                        "t_wall": round(time.monotonic(), 3), "wall_clock": time.strftime("%Y-%m-%d %H:%M:%S")})
            # pass along which track · session the report belongs to — needed to link user feedback to training material later
            ch.lat["report"] = True
            self._report(frame, (d, r), ch, t)

        ch.lat.update(det_ms=round(ms_a, 2), clip_ms=round(ms_clip, 2), verify_ms=round(ms_verify, 2), n_det=len(detected),
                      n_fresh=fresh_n, n_cached=len(results) - fresh_n, matched=bool(matched))
        self._emit_verbose(ch, results, ms_a, ms_clip, matched, ms_verify)
        if pairs:
            ch.stats["pairs"] = ch.stats.get("pairs", 0) + len(pairs)
            for p, v, rel in pairs:                     # for drawing: attach pair information to the results
                for d, r in results:
                    if d is p.det:
                        r["pair"] = {"with": v.id, "rel": rel, "bbox": v.det["bbox"]}
        if self.collectors and ch.tracker is not None:   # collection for training: original frame + this frame's seen/judgments/relations/reports
            col = self.collectors.get(ch.id)
            if col is not None:
                f_ = ch.tracker.frame
                def _tr(t):
                    return {"track": t.id, "bbox": [round(float(x), 2) for x in t.bbox], "type": t.det.get("type"), "class": t.det.get("class_name"),
                            "conf": round(float(t.det.get("confidence", 0.0)), 3), "born": t.born, "judged_at": t.judged_at,
                            "last_matched": t.last_matched, "matched": bool(t.result["matched"]) if t.result else None,
                            "result_ref": f"j:{t.id}:{t.judged_at}" if t.result else None, "reported": bool(t.reported),
                            **({"riding_model": t.riding_model, "riding_p": (round(t.riding_p, 4) if t.riding_p is not None else None), "riding_at": t.riding_at} if self.aux is not None and t.det.get("type") == "person" else {})}
                seen_d = {"persons": [_tr(t) for t in seen if t.det.get("type") == "person"],
                          "vehicles": [_tr(t) for t in seen if t.det.get("type") == "vehicle"]}
                try:
                    col.on_frame(frame, {"capture_seq": ch.cur_cap, "processed_seq": f_, "pts": ch.cur_pts, "t_wall": now},   # now = the time used for the cooldown decision
                                 seen_d, new_judgments, [(t.id, t.det["bbox"], t.det.get("type")) for t in picks if (f_ - t.born) >= col.min_track_frames],
                                 ch.rel_trace or {}, ch.trace_events, [d["bbox"] for d in detected if d.get("type") == "person"])
                except Exception as e:
                    print(texts.t("runner.collect_frame_error", error_type=type(e).__name__, error=e))
        if self.monitor_url:
            with ch.mon_cv:
                ch.mon_latest = (frame, results, others, ms_a, ms_clip, ms_verify)   # frame is not modified afterwards (draw works on a copy)
                ch.mon_cv.notify()
        if self.show or self.save_path:
            vis = self._draw(frame.copy(), results, others)
            if self.save_path:
                if ch.writer is None:
                    h, w = vis.shape[:2]
                    path = self.save_path if len(self.channels) == 1 else self.save_path.replace(".mp4", f"_{ch.id}.mp4")
                    ch.writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), SAVE_FPS, (w, h))
                    if not ch.writer.isOpened():
                        print(texts.t("runner.writer_failed", path=path)); ch.writer = None
                if ch.writer:
                    ch.writer.write(vis)
            if self.show:
                cv2.imshow(f"Search {ch.id}", vis)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    self.loop.quit()

    # ── combined query: relation judgment (spatial: inside/near, temporal: enter/exit — the tracker's track disappearance · appearance + recent proximity history) ──
    @staticmethod
    def _spatial(pb, vb, frame_w: int = 0):
        """→ relations.spatial (live · trace replay use the same code)"""
        return relations.spatial(pb, vb, frame_w)

    def _riding(self, p, all_vehicles, frame_w: int, f: int | None = None, fps: float = 15.0) -> bool:
        """Is the person 'riding' some vehicle → relations.riding (geometry). If the auxiliary group is on, combined with the last model judgment within valid_s:
        geo_priority = if geometry says riding, excluded as-is; the model can only add exclusions · model_only = the model judgment if there is one, otherwise geometry.
        (on road footage, most of the 13 'pedestrian next to a vehicle' cases were riders → a person who is riding is not a pedestrian)"""
        tw = ((self.aux or {}).get("params") or {}).get("two_wheelers")          # two-wheeler classes set by the domain (default if none)
        geo = relations.riding(p.bbox, [(v.bbox, v.det.get("class_name")) for v in all_vehicles], frame_w, tw)
        if self.aux is None or f is None:
            p.state_margin = 1.0
            return geo
        valid = p.riding_at >= 0 and (f - p.riding_at) <= int(round(self.aux["valid_s"] * fps))
        model = p.riding_model if valid else None
        p.state_margin = float(1.0 - p.riding_p) if (valid and p.riding_p is not None) else 1.0     # report priority: confidence in 'not riding'
        if self.aux["policy"] == "model_only":
            return model if model is not None else geo
        return geo or (model is True)

    def _aux_judge(self, frame, picks, ch: Channel) -> float:
        """Judge every auxiliary group that is on (the group name is a parameter).
        Per group: encode the context crops (variant) of the person tracks in one batch → p(first label) → τ·δ judgment → record on the track. Returns ms.
        Results go into `t.aux[<group>] = {model, p, at}`, and **riding is also written to the existing fields, keeping the trace contract.**"""
        t0 = time.perf_counter()
        H, W = frame.shape[:2]
        f = ch.tracker.frame
        for gname, a in self.aux_groups.items():
            tracks = [t for t in picks if t.det.get("type") == a["subject"]]     # each group has its own subject
            blobs, keep = [], []
            for t in tracks:
                cb = context_box(t.det["bbox"], a["sx"], a["sy"], W, H)
                if cb[2] - cb[0] < 8 or cb[3] - cb[1] < 8:
                    continue
                crop = frame[cb[1]:cb[3], cb[0]:cb[2]]
                blobs.append(preprocess(crop, self.matcher.u8, self.matcher.size)[0]); keep.append(t)
            if not blobs:
                continue
            E = self.matcher.runner.run(np.ascontiguousarray(np.stack(blobs)))
            E = E / np.maximum(np.linalg.norm(E, axis=1, keepdims=True), 1e-8)
            Wt = a["emb"]; Wn = Wt / np.maximum(np.linalg.norm(Wt, axis=1, keepdims=True), 1e-8)
            sims = E @ Wn.T; logits = 100.0 * sims; logits -= logits.max(1, keepdims=True); pr = np.exp(logits); pr /= pr.sum(1, keepdims=True)
            for t, prow, srow in zip(keep, pr, sims):
                k = int(prow.argmax()); top = float(prow[k]); margin = float(abs(srow[0] - srow[1]))
                abstain = top < a["tau"] or margin < a["delta"]
                model, pp = (None if abstain else (k == 0)), float(prow[0])
                if t.aux is None:
                    t.aux = {}
                t.aux[gname] = {"model": model, "p": pp, "at": f}
                if gname == "riding":                    # existing fields read by the trace · analysis tools (contract kept)
                    t.riding_model, t.riding_p, t.riding_at = model, pp, f
        return (time.perf_counter() - t0) * 1000

    def _rel_roles(self, rel: str) -> tuple:
        """(subject type, counterpart type, auxiliary groups to exclude) of the relation. Given by the domain snapshot; without one, the former behavior."""
        r = ((self.domain_rt.get("relations") or {}).get(rel)) or {}
        subj = r.get("subject") or "person"
        obj = r.get("object") or "vehicle"
        excl = list(r.get("exclude_aux") or ([] if self.domain_rt else (["riding"] if rel == "near" else [])))
        if not self.domain_rt and rel == "near":
            excl = ["riding"]                            # old queries without a snapshot: exclude riding, as before
        return subj, obj, excl

    def _relations(self, ch: Channel, seen):
        """List of (subject track, counterpart track, relation) that satisfy a relation in this frame.
        The subject · counterpart types and 'which auxiliary judgment filters the subject' are given by the **domain snapshot**."""
        rel = (self.relation or {}).get("type", "near")
        subj_t, obj_t, exclude_aux = self._rel_roles(rel)
        fps = max(ch.fps.value, 5.0)
        window = int((self.relation or {}).get("window_s", 5.0) * fps)
        f = ch.tracker.frame
        # not 'matches now' but 'matched within the recent window' — judgments on crops taken while overlapping a vehicle are unstable
        persons = [t for t in seen if t.det.get("type") == subj_t and t.recently_matched(f, window)]
        vehicles = [t for t in seen if t.det.get("type") == obj_t and t.recently_matched(f, window)]
        trace = {"type": rel, "window": window, "fps": round(fps, 2), "riding_excluded": [], "candidates": []} if self.collectors else None
        if exclude_aux:                                 # e.g. the 'pedestrian' of near = a person who is not riding (the domain says so via exclude_aux)
            all_vehicles = [t for t in seen if t.det.get("type") == obj_t]
            riding_ids = {p.id for p in persons if self._riding(p, all_vehicles, ch.frame_w, f, fps)}
            if trace is not None:
                trace["riding_excluded"] = sorted(riding_ids)
                if self.aux is not None:                # for replay verification: record the geometry-only judgment and the model judgment separately (riding_excluded is the combined result)
                    vs = [(v.bbox, v.det.get("class_name")) for v in all_vehicles]
                    tw = ((self.aux or {}).get("params") or {}).get("two_wheelers")
                    trace["riding_geo"] = sorted(p.id for p in persons if relations.riding(p.bbox, vs, ch.frame_w, tw))
                    trace["riding_model"] = sorted(p.id for p in persons if p.id in riding_ids and p.riding_model is True)
            persons = [p for p in persons if p.id not in riding_ids]
        out = []
        for p in persons:
            for v in vehicles:
                inside, near = self._spatial(p.bbox, v.bbox, ch.frame_w)
                if trace is not None and (inside or near):
                    trace["candidates"].append({"p": p.id, "v": v.id, "inside": inside, "near": near})
                if inside or near:
                    ch.near_hist[(p.id, v.id)] = f                     # recent proximity history (for enter/exit)
                if rel == "inside" and inside:
                    out.append((p, v, "inside"))
                elif rel == "near" and near:                       # inside (on board · through a window) does not count as 'next to' (offline measurement)
                    out.append((p, v, "near"))
                elif rel == "exit" and (near or inside) and f - p.born <= window and v.n_judged > 0 and (f - v.born) > window:
                    out.append((p, v, "exit"))          # the vehicle was there before, and a person newly appeared next to it
        if rel == "enter":                              # a person who was near the vehicle within the recent window disappeared (the vehicle remains)
            vmap = {v.id: v for v in vehicles}
            for p in ch.tracker.dropped:
                if p.det.get("type") != "person":
                    continue
                hist = [(vid, f - last) for (pid, vid), last in ch.near_hist.items() if pid == p.id]
                if self.verbose:
                    print(texts.t("runner.relation_track_gone", id=p.id, f=f, recent=p.recently_matched(f, window), hist=hist, vehicles=sorted(vmap)))
                if not p.recently_matched(f, window):
                    continue
                for vid, age in hist:
                    if vid in vmap and age <= window:
                        out.append((p, vmap[vid], "enter"))
        # clean up old history
        for k in [k for k, last in ch.near_hist.items() if f - last > 10 * window]:
            del ch.near_hist[k]
        if trace is not None:
            hits = {(p.id, v.id): r for p, v, r in out}
            for c in trace["candidates"]:
                c["hit"] = hits.get((c["p"], c["v"]))
            ch.rel_trace = trace
        return out

    def _pair_result(self, p, v, rel: str) -> dict:
        """Merged judgment of a pair: attributes are combined as '<subject type>.x' / '<counterpart type>.x' and the score is the average.

        Type names are taken **from the tracks**. They used to be hard-coded as person/vehicle, so combinations other than person · vehicle
        (license plate ∧ vehicle etc.) got false type names in reports."""
        pr, vr = (p.best or p.result), (v.best or v.result)
        pt = p.det.get("type") or "subject"
        vt = v.det.get("type") or "object"
        groups = {**{f"{pt}.{k}": x for k, x in pr["groups"].items()}, **{f"{vt}.{k}": x for k, x in vr["groups"].items()}}
        scored = [r["score"] for r in (pr, vr) if r["groups"]]         # targets without attribute conditions (relation only) are left out of the score average
        return {"groups": groups, "hits": pr["hits"] + vr["hits"], "matched": True,
                "score": round(sum(scored) / len(scored), 3) if scored else 1.0, "chain": pr.get("chain"),
                "relation": {"type": rel, "description": (self.relation or {}).get("description", ""),
                             "subject": pt, "object": vt},
                "targets": [{"type": pt, "track": p.id, "bbox": p.bbox, "score": pr["score"], "groups": pr["groups"]},
                            {"type": vt, "track": v.id, "bbox": v.bbox, "score": vr["score"], "groups": vr["groups"]}],
                "track": p.id, "pair": {"with": v.id, "rel": rel, "bbox": v.bbox}}

    def _judge_many(self, frame, bboxes, ch: Channel, types=None):
        """Attribute judgment of several targets as a **batch**: the main matcher takes the region crops of all targets at once, and the chain's conditional layers
        take only the subset meeting their condition, again at once. Returns (result list, CLIP ms, re-verification ms)"""
        t1 = time.perf_counter()
        rs = self.matcher.match_many(frame, bboxes, types)
        c_ms = (time.perf_counter() - t1) * 1000
        first = self.matcher_name
        layer_stat(ch, first, c_ms)
        for r in rs:
            r["chain"] = [{"stage": first, "matched": r["matched"], "score": r["score"]}]
        v_ms = 0.0
        for name, vm, when, comb, skip_types in self.stages:      # additional conditional layers (e.g. re-verify only matched targets with a larger model)
            idx = [i for i, r in enumerate(rs) if (when == "always" or (when == "matched" and r["matched"])
                   or (when == "not_matched" and not r["matched"]))
                   and not (types and types[i] in skip_types)]
            if not idx:
                continue
            t2 = time.perf_counter()
            r2s = vm.match_many(frame, [bboxes[i] for i in idx], [types[i] for i in idx] if types else None)
            _ms2 = (time.perf_counter() - t2) * 1000
            v_ms += _ms2
            layer_stat(ch, name, _ms2)                                  # per-stage time
            ch.stats["verify_runs"] += len(idx)
            for i, r2 in zip(idx, r2s):
                r = rs[i]
                merged = combine_policy.combine(r, r2, comb, vm.rule_by_type.get(r.get("type"), vm.rule))
                if r["matched"] and not merged["matched"]:
                    ch.stats["verify_rejected"] += 1
                merged["chain"] = r["chain"] + [{"stage": name, "matched": r2["matched"], "score": r2["score"],
                                                 "final_matched": merged["matched"], "final_score": merged["score"]}]
                merged["rejected_by"] = name if (r["matched"] and not merged["matched"]) else None
                if r.get("gates") and "gates" not in merged:       # so the first layer's gate observations (head visible etc.) are not lost
                    merged["gates"] = r["gates"]
                rs[i] = merged                  # final judgment = the combined result (with replace, the last layer as-is)
        return rs, c_ms, v_ms

    def _ident_emb(self, frame, bbox):
        """Identity embedding for repeat detection — one crop of the whole box through the main matcher engine (called only for report candidates)."""
        try:
            x1, y1, x2, y2 = [int(v) for v in bbox]
            c = frame[max(0, y1):max(y2, y1 + 8), max(0, x1):max(x2, x1 + 8)]
            if not c.size:
                return None
            e = np.asarray(self.matcher.runner.run(preprocess(c, self.matcher.u8, self.matcher.size))[0], np.float32)
            return e / max(float(np.linalg.norm(e)), 1e-8)
        except Exception:                                      # noqa: BLE001  a failed check does not block the report
            return None

    def _pick_non_repeat(self, frame, ch: Channel, cands, now):
        """The first 'non-repeat' candidate among the report candidates. If it is a repeat, that track counts as reported and the next candidate (up to 3) is examined. For combined pairs · off · offline, simply the first candidate."""
        if self.dedupe_window <= 0 or self.offline or ch.tracker is None:
            return cands[0]
        for d, r, t in cands[:3]:
            if isinstance(t, tuple) or t is None:
                return (d, r, t)
            emb = self._ident_emb(frame, d["bbox"])
            rep_of = None
            if emb is not None:
                x1, y1, x2, y2 = d["bbox"]; cx, cy, w = (x1 + x2) / 2, (y1 + y2) / 2, max(x2 - x1, 1)
                for (pt, pe, pb, ptype, ptrack) in reversed(ch.recent_reports):
                    if now - pt > self.dedupe_window or ptype != d.get("type") or pe is None:
                        continue
                    dist = float(np.hypot(cx - (pb[0] + pb[2]) / 2, cy - (pb[1] + pb[3]) / 2)) / max(w, pb[2] - pb[0], 1)
                    if dist <= self.dedupe_dist and float(pe @ emb) >= self.dedupe_sim:
                        rep_of = ptrack; break
            if rep_of is None:
                ch.recent_reports.append((now, emb, list(d["bbox"]), d.get("type"), t.id))
                return (d, r, t)
            t.reported = True                                  # a new track of the same target — do not alert again
            ch.stats["repeat_suppressed"] = ch.stats.get("repeat_suppressed", 0) + 1   # not added to the collection trace's report list (trace_events) — it is not a report
            if self.verbose:
                print(dim(texts.t("runner.repeat_suppressed", id=t.id, rep_of=rep_of)))
        return None

    def _save_evidence(self, frame, d, ch: Channel):
        """Clean target crop for correction · review (30% margin around the box, no drawings). Returns: {crop, box (box within the crop), bbox, frame_size} or None."""
        try:
            H, W = frame.shape[:2]
            x1, y1, x2, y2 = [int(v) for v in d["bbox"]]
            w, h = max(x2 - x1, 1), max(y2 - y1, 1)
            mx, my = max(int(w * 0.3), (64 - w) // 2, 8), max(int(h * 0.3), (64 - h) // 2, 8)
            cx1, cy1, cx2, cy2 = max(0, x1 - mx), max(0, y1 - my), min(W, x2 + mx), min(H, y2 + my)
            SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
            path = SNAPSHOT_DIR / f"search_{ch.id}_{time.strftime('%Y%m%d_%H%M%S')}_{int(time.time() * 1000) % 1000:03d}_crop.jpg"
            cv2.imwrite(str(path), frame[cy1:cy2, cx1:cx2], [cv2.IMWRITE_JPEG_QUALITY, 90])
            return {"crop": str(path), "box": [x1 - cx1, y1 - cy1, x2 - cx1, y2 - cy1], "bbox": [x1, y1, x2, y2], "frame_size": [W, H]}
        except (OSError, cv2.error, ValueError) as e:
            print(f"[EVIDENCE ERROR] {e}")
            return None

    def _report(self, frame, hit, ch: Channel, t=None):
        d, r = hit
        snap = self._save_snapshot(frame, d, r, ch)
        payload = {
            "query":      self.matcher.spec["description"],
            "location":   self.scene,
            "position":   llm_alert._frame_position(d["bbox"], ch.frame_w, ch.frame_h),
            "attributes": {k: {"label": v["label"], "prob": v["prob"], "hit": v["hit"],
                               **({"target": v["target"]} if v.get("target") is not None else {}),
                               **({"target_prob": v["target_prob"]} if v.get("target_prob") is not None else {}),
                               **({"negate": True} if v.get("negate") else {})}
                           for k, v in r["groups"].items()},
            "matched_groups": r["hits"],
            # gates (head visible etc.) · unjudged groups are not attribute judgments — carried separately
            **({"gates": r["gates"]} if r.get("gates") else {}),
            **({"unjudged": r["unjudged"]} if r.get("unjudged") else {}),
            # object targets without attribute conditions (kind=object, license plates etc.) have no attribute score → score = detection confidence, told apart by score_kind (the report LLM used to read 0.0 as a false positive)
            "score":      r["score"] if r["groups"] else round(float(d.get("confidence") or 0.0), 3),
            "score_kind": "attribute" if r["groups"] else "detection",
            "chain":      r.get("chain"),
            # evidence linking: the edge sLLM log (safety_alerts.jsonl) and PC events share the same run ID
            "query_id":   self.matcher.spec.get("query_id"),
            "run_id":     self.run_id,
            **({"relation": r["relation"], "targets": r["targets"]} if r.get("relation") else {}),
            # log only
            "timestamp":  time.strftime(TS_FMT),
            "camera":     ch.id,
            "frame_size": [ch.frame_w, ch.frame_h],
            "raw":        {"bbox": d["bbox"], "person_conf": round(d["confidence"], 3)},
            # coordinates for linking feedback to training material. With collection off there is no session.
            "origin": {"tracks": ([t[0].id, t[1].id] if isinstance(t, tuple) else ([t.id] if t is not None else [])),
                       "processed_seq": ch.tracker.frame, "pts": ch.cur_pts,
                       "session": (self.collectors.get(ch.id).session_id if self.collectors.get(ch.id) else None)},
        }
        if snap:
            payload["snapshot"] = snap
        evd = None if self.offline else self._save_evidence(frame, d, ch)
        if evd:
            payload["evidence"] = evd                        # taken by correction for VLM judgment · rescoring
        if self.offline:
            self._offline_record(payload, frame, d, ch)
            return
        _llm_name = (self.llm_layer or {}).get("name", "edge_llm")
        llm_alert.ON_DONE = lambda ms, _ch=ch, _n=_llm_name: self._on_llm_done(_ch, _n, ms)   # layer instrumentation on every completed generation (basis for running/idle)
        llm_alert.trigger_async(payload, system_prompt=self.search_prompt if r["groups"] else self.search_prompt_det, kind="search")
        if self.wake_url:
            self._send_wake(payload, frame, d)

    def _offline_record(self, payload, frame, d, ch: Channel):
        """One offline analysis match: append the video time · attributes · relation · thumbnail (640px) to matches.jsonl"""
        n = len(self.offline_rows) + 1
        thumb = self._thumb_jpeg(frame, d, payload)
        tpath = self.offline / f"m{n:04d}.jpg"
        if thumb:
            tpath.write_bytes(thumb)
        t = ch.cur_pts if ch.cur_pts is not None else (ch.stats["frames"] + ch.stats["dropped"]) / max(ch.src_fps, 1)
        row = {"n": n, "video_time_s": round(t, 2), "video_time": f"{int(t // 60):02d}:{t % 60:04.1f}", "camera": ch.id, "source": ch.source,
               "position": payload["position"], "score": payload["score"], "score_kind": payload.get("score_kind"), "matched_groups": payload["matched_groups"],
               "attributes": payload["attributes"], "chain": payload.get("chain"), "relation": payload.get("relation"),
               "targets": payload.get("targets"), "bbox": d["bbox"], "thumb": tpath.name if thumb else None,
               "snapshot": payload.get("snapshot"), "origin": payload.get("origin")}
        self.offline_rows.append(row)
        with open(self.offline / "matches.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
        print(texts.t("runner.offline_match", n=n, video_time=row['video_time'], position=payload['position'], score=payload['score'])
              + ", ".join(f"{k}={v['label']}" for k, v in payload["attributes"].items()), flush=True)

    def _thumb_jpeg(self, frame, d, payload):
        """Evidence thumbnail (640px, target box · relation counterpart box) JPEG bytes — shared by wake · offline"""
        try:
            x1, y1, x2, y2 = d["bbox"]
            vis = frame.copy()
            cv2.rectangle(vis, (x1, y1), (x2, y2), (0, 0, 255), 2)
            for t in (payload.get("targets") or []):
                bx = t["bbox"]; cv2.rectangle(vis, (bx[0], bx[1]), (bx[2], bx[3]), (255, 0, 255) if t["type"] == "vehicle" else (0, 0, 255), 2)
            h, w = vis.shape[:2]
            if w > 640:
                vis = cv2.resize(vis, (640, int(h * 640 / w)))
            ok, buf = cv2.imencode(".jpg", vis, [cv2.IMWRITE_JPEG_QUALITY, 80])
            return buf.tobytes() if ok else None
        except cv2.error:
            return None

    # ── Channel #2: edge → upper LLM wake ──
    def _send_wake(self, payload, frame, d):
        """Asynchronously POST a domain-neutral 'query match event' to the orchestrator.
        Sent immediately without waiting for the sLLM sentence (the upper LLM writes its own report).
        Evidence is enclosed as a 640px thumbnail (JPEG, base64) so the PC can store it locally."""
        raw = self._thumb_jpeg(frame, d, payload)
        thumb = base64.b64encode(raw).decode("ascii") if raw else None
        event = {
            "event":      "query_match",                 # domain-neutral event kind
            "device":     socket.gethostname(),
            "query_id":   self.matcher.spec.get("query_id"),
            "run_id":     payload.get("run_id"),          # run identifier — the key linking frames · events · edge logs (query_id can change with every recompile)
            "description": payload["query"],
            "timestamp":  payload["timestamp"],
            "camera":     payload["camera"],
            "location":   payload["location"],
            "position":   payload["position"],
            "score":      payload["score"],
            "score_kind": payload.get("score_kind"),      # attribute (attribute match probability) | detection (object target without attributes: detection confidence)
            "matched_groups": payload["matched_groups"],
            "chain":      payload.get("chain"),
            "relation":   payload.get("relation"),
            "targets":    payload.get("targets"),
            "attributes": payload["attributes"],
            "gates":      payload.get("gates"),           # head visible · inside the frame
            "unjudged":   payload.get("unjudged"),        # groups not judged because occluded
            "snapshot":   payload.get("snapshot"),
            "evidence":   payload.get("evidence"),        # clean target crop path · box within the crop (correction)
            "bbox":       d["bbox"],                      # box in the original frame (correction · review)
            "type":       d.get("type"),
            "origin":     payload.get("origin"),          # track · session · frame (coordinates linking feedback to training material)
            "thumbnail_jpeg_b64": thumb,
            "event_uid":  uuid.uuid4().hex,              # for de-duplicating resends (the server accepts the same uid only once)
        }

        def _post():
            if self._outbox_pending():                  # if there are undelivered ones, append to keep the order and try flushing right away
                self._outbox_put(event); self._outbox_flush(); return
            try:
                r = requests.post(self.wake_url, json=event, timeout=5)
                if self.verbose:
                    print(dim(f"[wake] → {self.wake_url} {r.status_code}"))
                if r.status_code >= 500:
                    self._outbox_put(event)
            except requests.RequestException as e:
                print(texts.t("runner.wake_error_kept", error_type=type(e).__name__, error=e))
                self._outbox_put(event)
        threading.Thread(target=_post, daemon=True).start()

    # ── keeping · resending undelivered notifications (store-and-forward) ──
    def _outbox_pending(self) -> bool:
        try:
            return OUTBOX.is_file() and OUTBOX.stat().st_size > 0
        except OSError:
            return False

    def _outbox_put(self, event: dict) -> None:
        with self._outbox_lock:
            try:
                OUTBOX.parent.mkdir(parents=True, exist_ok=True)
                with open(OUTBOX, "a", encoding="utf-8") as f:
                    f.write(json.dumps({**event, "queued_at": time.strftime(TS_FMT)}, ensure_ascii=False) + "\n")
                lines = OUTBOX.read_text(encoding="utf-8").splitlines()
                if len(lines) > OUTBOX_MAX:              # drop the oldest first
                    tmp = OUTBOX.with_suffix(".tmp"); tmp.write_text("\n".join(lines[-OUTBOX_MAX:]) + "\n", encoding="utf-8"); tmp.replace(OUTBOX)
                    print(texts.t("runner.outbox_cap", cap=OUTBOX_MAX, dropped=len(lines) - OUTBOX_MAX), flush=True)
            except OSError as e:
                print(texts.t("runner.outbox_failed", error=e), flush=True)

    def _outbox_flush(self) -> int:
        """Send the stored notifications from the front — stops at the first failure. Returns the number sent. Ones appended while sending remain."""
        if not self.wake_url or not self._outbox_pending():
            return 0
        with self._outbox_flush_lock:
            try:
                with self._outbox_lock:
                    lines = [ln for ln in OUTBOX.read_text(encoding="utf-8").splitlines() if ln.strip()]
            except OSError:
                return 0
            sent = 0
            for ln in lines:
                try:
                    ev = json.loads(ln)
                except ValueError:
                    sent += 1; continue                  # broken lines are discarded
                ev["replayed"] = True
                try:
                    r = requests.post(self.wake_url, json=ev, timeout=5)
                except requests.RequestException:
                    break
                if r.status_code >= 500:
                    break
                sent += 1
            if sent:
                with self._outbox_lock:
                    try:
                        cur = [ln for ln in OUTBOX.read_text(encoding="utf-8").splitlines() if ln.strip()]
                        rest = cur[sent:]
                        tmp = OUTBOX.with_suffix(".tmp"); tmp.write_text(("\n".join(rest) + "\n") if rest else "", encoding="utf-8"); tmp.replace(OUTBOX)
                    except OSError:
                        pass
                print(texts.t("runner.outbox_resent", sent=sent) + (texts.t("runner.outbox_left", left=len(lines) - sent) if len(lines) > sent else ""), flush=True)
            return sent

    def _outbox_loop(self) -> None:
        while not self._stopped:
            time.sleep(OUTBOX_FLUSH_S)
            try:
                self._outbox_flush()
            except Exception as e:                      # noqa: BLE001  a failed resend does not stop the runner
                print(texts.t("runner.resend_loop_error", error_type=type(e).__name__, error=e), flush=True)

    def _save_snapshot(self, frame, d, r, ch: Channel):
        try:
            SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
            vis = self._draw(frame.copy(), [(d, r)])
            path = SNAPSHOT_DIR / f"search_{ch.id}_{time.strftime('%Y%m%d_%H%M%S')}.jpg"
            cv2.imwrite(str(path), vis, [cv2.IMWRITE_JPEG_QUALITY, 90])
            if self.verbose:
                print(dim(texts.t("snapshot.saved", path=path)))
            return str(path)
        except (OSError, cv2.error) as e:
            print(f"[SNAPSHOT ERROR] {e}")
            return None

    def _monitor_loop(self, ch: Channel):
        """One per channel. Each time a new frame arrives (or at the fps-cap interval), draw the latest frame and POST it as JPEG.
        The body is raw JPEG, the numbers go in the X-Efantas-Stats header (JSON). POST failures are reported only once per 30 s."""
        min_gap = 1.0 / self.monitor_fps if self.monitor_fps and self.monitor_fps > 0 else 0.0
        fail_t, last_t = float("-inf"), 0.0
        sess = requests.Session()
        while not self._stopped:
            with ch.mon_cv:
                if ch.mon_latest is None and not ch.mon_cv.wait(timeout=1.0):
                    continue
                item, ch.mon_latest = ch.mon_latest, None
            if item is None:
                continue
            if min_gap and (time.monotonic() - last_t) < min_gap:
                continue
            last_t = time.monotonic()
            frame, results, others, ms_a, ms_clip, ms_verify = item
            ch.mon_seq = getattr(ch, "mon_seq", 0) + 1          # per-channel send sequence number — monotonically increasing within a run
            try:
                vis = self._draw(frame.copy(), results, others)
                h, w = vis.shape[:2]
                if w > self._mon_width:
                    vis = cv2.resize(vis, (self._mon_width, int(h * self._mon_width / w)), interpolation=cv2.INTER_AREA)
                ok, buf = cv2.imencode(".jpg", vis, [cv2.IMWRITE_JPEG_QUALITY, self._mon_quality])
                if not ok:
                    continue
                s = ch.stats
                stats = {"device": socket.gethostname(), "camera": ch.id, "query_id": self.matcher.spec.get("query_id"),
                         "ts": round(time.time(), 3), "fps": round(ch.fps.value, 1),
                         "ms_a": round(ms_a, 1), "ms_clip": round(ms_clip, 1),
                         "persons": len(results), "detected": len(results) + len(others),
                         "fresh": sum(1 for _, r in results if not r.get("cached")),
                         "tracks": ch.tracker.stats()["tracks"] if ch.tracker else None,
                         "matched": sum(1 for _, r in results if r["matched"]),
                         "max_persons": self.max_persons, "min_person_h": self.min_person_h,
                         "chain": self.chain_names, "ms_verify": round(ms_verify, 1) if self.stages else None,
                         "compound": self.compound, "pairs": s.get("pairs", 0),
                         "verify_runs": s["verify_runs"], "verify_rejected": s["verify_rejected"],
                         "frames": s["frames"], "dropped": s["dropped"], "matches_total": s["matches"],
                         "channels": len(self.channels),
                         "frame_size": [ch.frame_w, ch.frame_h], "sent_size": [vis.shape[1], vis.shape[0]],
                         "quality": self._mon_quality,
                         # frame identification: which run (run_id) and which frame (seq) is stamped **on the sending side** —
                         # if the server attached its 'current query' later, old frames right after a query switch would pass for the new query's
                         "run_id": self.run_id, "seq": ch.mon_seq,
                         "layer_stats": layer_stats_public(ch)}       # per-layer call counts · times
                sess.post(self.monitor_url, data=buf.tobytes(), timeout=3,
                          headers={"Content-Type": "image/jpeg", "X-Efantas-Stats": json.dumps(stats)})
            except requests.RequestException as e:
                if time.monotonic() - fail_t > 30:
                    fail_t = time.monotonic()
                    print(texts.t("runner.monitor_post_failed", error_type=type(e).__name__, monitor_url=self.monitor_url))
            except cv2.error:
                pass

    def _draw(self, vis, results, others=()):
        for d in others:                     # detected-only targets: thin gray — "we do see it"
            x1, y1, x2, y2 = d["bbox"]
            cv2.rectangle(vis, (x1, y1), (x2, y2), (150, 150, 150), 1)
        for d, r in results:
            x1, y1, x2, y2 = d["bbox"]
            rejected = bool(r.get("rejected_by"))
            color = (0, 0, 255) if r["matched"] else ((0, 165, 255) if rejected else (0, 255, 0))
            cv2.rectangle(vis, (x1, y1), (x2, y2), color, 1 if r.get("cached") else 2)
            label = " ".join(f"{k}:{v['label']}" for k, v in r["groups"].items())
            tag = "MATCH " if r["matched"] else ("REJECT(L3) " if rejected else "")
            tid = f"#{r['track']} " if r.get("track") else ""
            text = f"{tid}{tag}{r['score']:.2f} {label}"
            if r.get("pair"):
                vb = r["pair"]["bbox"]
                cv2.rectangle(vis, (vb[0], vb[1]), (vb[2], vb[3]), (255, 0, 255), 2)
                cv2.line(vis, ((x1 + x2) // 2, (y1 + y2) // 2), ((vb[0] + vb[2]) // 2, (vb[1] + vb[3]) // 2), (255, 0, 255), 2)
                text = f"PAIR {r['pair']['rel']} #{r['pair']['with']} " + text
            # readable on the 1280px live view too: background box + bold text (above the box, inside it if that would be off screen)
            (tw, th), base = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 2)
            ty = y1 - 6 if y1 - th - 10 > 0 else y1 + th + 6
            cv2.rectangle(vis, (x1, ty - th - 4), (x1 + tw + 6, ty + base), (20, 20, 20), -1)
            cv2.putText(vis, text, (x1 + 3, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.55, color, 2)
        return vis

    def _on_llm_done(self, ch: Channel, name: str, ms: float):
        layer_stat(ch, name, ms)
        self._lat_write({"type": "llm", "t": round(time.time(), 3), "cam": ch.id, "layer": name, "ms": round(ms, 1)})

    def _lat_frame(self, ch: Channel, t_in, t_start: float, t_end: float):
        """Latency of one processed frame: q_ms = receive → start of processing (waiting as latest frame), proc_ms = processing, e2e_ms = receive → end of judgment."""
        lat = getattr(ch, "lat", None) or {}
        q = (t_start - t_in) * 1000 if t_in is not None else None
        proc = (t_end - t_start) * 1000
        self._lat_write({"type": "frame", "t": round(time.time(), 3), "cam": ch.id, "seq": ch.cur_cap, "fps": round(ch.fps.value, 2),
                         "q_ms": round(q, 2) if q is not None else None, "proc_ms": round(proc, 2),
                         "e2e_ms": round(q + proc, 2) if q is not None else None, "dropped": ch.stats.get("dropped", 0), **lat})
        ch.lat = None

    def _lat_write(self, row: dict):
        if self.latency_log is None:
            return
        try:
            with self._lat_lock:
                if self._lat_f is None:
                    self.latency_log.parent.mkdir(parents=True, exist_ok=True)
                    self._lat_f = open(self.latency_log, "a", encoding="utf-8", buffering=1)
                self._lat_f.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError as e:                                   # a logging failure does not block the search
            print(texts.t("runner.latency_log_failed", error=e), flush=True)
            self.latency_log = None

    def _emit_verbose(self, ch: Channel, results, ms_a, ms_clip, matched, ms_verify=0.0):
        now = time.monotonic()
        if not self.verbose or (now - ch.verbose_t) < VERBOSE_INTERVAL:
            return
        ch.verbose_t = now

        def one(r):
            mark = "★" if r["matched"] else ("✗" if r.get("rejected_by") else "·")
            chain = "→".join(f"{c['score']:.2f}" for c in r.get("chain", [])) if len(r.get("chain", [])) > 1 else ""
            return (f"{mark}{r['score']:.2f}{'(' + chain + ')' if chain else ''} "
                    + " ".join(f"{k}={v['label']}({v['prob']:.2f})" for k, v in r["groups"].items()))
        desc = " | ".join(one(r) for _, r in results) or texts.t("runner.no_targets")
        col = BOLD_YELLOW if matched else BOLD_GREEN
        tag = f"[{ch.id}] " if len(self.channels) > 1 else ""
        print(f"[{time.strftime('%H:%M:%S')}] {tag}FPS:{ch.fps.value:4.1f} "
              f"A {ms_a:3.0f}ms CLIP {ms_clip:3.0f}ms{f' L3 {ms_verify:3.0f}ms' if self.stages else ''} | {col}{desc}{RESET}")

    def _code_hash(self) -> dict:
        """Runner code identification: sha256 over the files that decide what the runner does — the .py files of this directory
        in name order, then texts.sh and the sentences and prompts in lang/*.json — so the manifest can tell which code ran."""
        import hashlib
        here = os.path.dirname(os.path.abspath(__file__))
        names = sorted(fn for fn in os.listdir(here) if fn.endswith(".py")) + ["texts.sh"]
        lang = os.path.join(here, "lang")
        if os.path.isdir(lang):
            names += [f"lang/{fn}" for fn in sorted(os.listdir(lang)) if fn.endswith(".json")]
        h, n = hashlib.sha256(), 0
        for fn in names:
            try:
                with open(os.path.join(here, fn), "rb") as f:
                    h.update(fn.encode()); h.update(f.read()); n += 1
            except OSError:
                pass
        return {"sha256": h.hexdigest()[:16], "files": n, "dir": here}

    def _input_identity(self, ch) -> dict:
        """Input identification: file = size · mtime · sha8 of the first 1MB · length/frames, camera = node · resolution · fps, rtsp = URL. It does not say whether capture succeeded."""
        import hashlib
        src = ch.source
        d = {"camera": ch.id, "source": src}
        if ch.kind == "camera":
            d.update(kind="camera", node=f"/dev/video{src}", width=ch.frame_w or None, height=ch.frame_h or None, range="live")
        elif ch.kind == "stream":
            d.update(kind="stream", range="live", url=src)
            if src.endswith(".sdp"):
                try:
                    d["sdp"] = open(src, encoding="utf-8", errors="ignore").read()[:400]
                except OSError:
                    pass
        else:
            d["kind"] = "file"
            try:
                if src.startswith(("http://", "https://")):     # remote file — not something to stat
                    d.update(url=src, range="remote-file"); return d
                st = os.stat(src)
                with open(src, "rb") as f:
                    head = f.read(1 << 20)
                d.update(size=st.st_size, mtime=time.strftime(TS_FMT, time.localtime(st.st_mtime)), sha8_head=hashlib.sha256(head).hexdigest()[:8],
                         hash_note=texts.t("runner.hash_note"))
                cap = cv2.VideoCapture(src)
                if cap.isOpened():
                    fps = float(cap.get(cv2.CAP_PROP_FPS) or 0); nf = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
                    d.update(frames=nf, fps=round(fps, 2), duration_s=round(nf / fps, 2) if fps else None, loop=bool(ch.loop),
                             range=f"0..{round(nf / fps, 2) if fps else '?'}s" + (" (loop)" if ch.loop else ""))
                cap.release()
            except OSError as e:
                d["error"] = f"{type(e).__name__}"
        return d

    def runtime_report(self) -> dict:
        """Startup report: the layers the runner **actually** loaded · their order · reasons for skips · applied values, and the execution graph.
        Built from self.detectors / self.stages / self.inactive, not from the registration order — these are the values the runtime settled on.
        'loaded' means no more than that this process has deserialized the engine and holds it (there is no way to observe GPU residency · individual inference progress)."""
        q = getattr(self.matcher, "spec", None) or {}
        layers, order = [], 0
        for name, obj, c2t in self.detectors:
            L = self.detector_layers.get(name) or {}
            targets = {}
            for cls, tt in c2t.items():
                targets.setdefault(tt, []).append(cls)
            order += 1
            layers.append({"name": name, "role": "detect", "order": order, "load_state": "loaded", "reason": None, "instrumented": True,
                           "identity": {"hf_id": L.get("hf_id"), "card_id": L.get("card_id"), "engine": L.get("engine")},
                           "applied": {"conf_thresh": float(getattr(obj, "conf_thresh", self.conf_a)), "open_vocab": bool(L.get("open_vocab")),
                                       "prompts": list(getattr(obj, "prompts", []) or []) or None, "targets": targets,
                                       "input": ([getattr(obj, "size", None)] * 2 if L.get("open_vocab") else list(L.get("input_hw") or [])) or None}})
        for sk in self.skipped_detectors:
            name, _, reason = sk.partition(": ")
            L = self.detector_layers.get(name) or {}
            layers.append({"name": name, "role": "detect", "order": None, "load_state": "skipped", "reason": reason or sk,
                           "identity": {"hf_id": L.get("hf_id"), "card_id": L.get("card_id"), "engine": L.get("engine")}, "applied": None})
        mname = self.matcher_name
        order += 1
        layers.append({"name": mname, "role": "attribute", "order": order, "load_state": "loaded", "reason": None, "instrumented": True,
                       "identity": {"hf_id": self.matcher_layer.get("hf_id"), "card_id": self.matcher_layer.get("card_id"),
                                    "engine": self.matcher_layer.get("engine") or self.matcher_engine},
                       "applied": {"rule": getattr(self.matcher, "rule", None),
                                   "rule_by_type": {str(k): v for k, v in (getattr(self.matcher, "rule_by_type", None) or {}).items()},
                                   "groups": [g.get("name") for g in (getattr(self.matcher, "groups", None) or [])] or None}})
        for name, vm, when, comb, skip_types in self.stages:
            L = self.stage_layers.get(name) or {}
            order += 1
            layers.append({"name": name, "role": "attribute", "order": order, "load_state": "loaded", "reason": None, "instrumented": True,
                           "identity": {"hf_id": L.get("hf_id"), "card_id": L.get("card_id"), "engine": L.get("engine")},
                           "applied": {"when": when, "skip_types": sorted(skip_types), "combine": combine_policy.describe(comb),
                                       "rule": getattr(vm, "rule", None), "target_types": L.get("target_types")}})
        for name, reason in self.inactive.items():
            L = (config.manifest_layer(name) or {})
            layers.append({"name": name, "role": "attribute", "order": None, "load_state": "skipped", "reason": reason,
                           "identity": {"hf_id": L.get("hf_id"), "card_id": L.get("card_id"), "engine": L.get("engine")}, "applied": None})
        for gname, a in (self.aux_groups or {}).items():
            layers.append({"name": f"aux_{gname}", "role": "aux", "order": None, "load_state": "loaded", "reason": None, "parent": mname,
                           "instrumented": True,                # instrumented on every judged frame (with several groups, the time is split among them)
                           "identity": {"candidate_id": a.get("candidate_id")},
                           "applied": {"tau": a.get("tau"), "delta": a.get("delta"), "policy": a.get("policy"), "valid_s": a.get("valid_s"),
                                       "subject": a.get("subject"), "variant": a.get("variant")}})
        # edge sLLM: a separate process (llama-server) — not loaded by this runner but observed through health (swappable edge_llm layer)
        llm_state, llm_applied, llm_reason = "unknown", None, None
        try:
            import urllib.request as _ur
            with _ur.urlopen(f"http://127.0.0.1:{(self.llm_layer or {}).get('port', 8080)}/props", timeout=1.5) as _r:
                _p = json.loads(_r.read().decode("utf-8"))
            llm_state, llm_applied = "loaded", {"model_path": _p.get("model_path"), "n_ctx": (_p.get("default_generation_settings") or {}).get("n_ctx"),
                                                "slots": _p.get("total_slots")}
        except Exception as _e:                                # noqa: BLE001
            llm_state, llm_reason = "failed", texts.t("runner.llm_no_response", error_type=type(_e).__name__)
        layers.append({"name": (self.llm_layer or {}).get("name", "edge_llm"), "role": "report", "order": None, "load_state": llm_state,
                       "reason": llm_reason, "process": texts.t("runner.llm_process"), "instrumented": True,
                       "identity": {"hf_id": (self.llm_layer or {}).get("hf_id"), "card_id": (self.llm_layer or {}).get("card_id"),
                                    "engine": (self.llm_layer or {}).get("engine")} if self.llm_layer else {"note": texts.t("runner.llm_no_layer")},
                       "applied": llm_applied})
        if self.compound:
            layers.append({"name": "relation", "role": "relation", "order": None, "load_state": "loaded", "reason": None, "parent": "tracker",
                           "instrumented": True,                # relation-judgment time is measured on every combined-query frame
                           "identity": None, "applied": {"type": (self.relation or {}).get("type"), "subject": self._rel_roles((self.relation or {}).get("type", "near"))[0],
                                                          "object": self._rel_roles((self.relation or {}).get("type", "near"))[1], "policy": self.report_policy}})
        det_names = [n for n, _, _ in self.detectors]
        edges = [{"from": n, "to": mname, "when": "always", "via": "tracker"} for n in det_names]
        # re-verification stages are a **sequential merge** (_judge_many): each stage's when is evaluated on the judgment merged up to the previous stage,
        # and if the condition does not hold or the type is in skip_types, the previous judgment passes to the next stage unchanged — not independent branches off the matcher
        prev = mname
        for n, _, when, _, st in self.stages:
            edges.append({"from": prev, "to": n, "when": when, "skip_types": sorted(st), "basis": "merged",
                          "bypass": texts.t("runner.bypass_note")})
            prev = n
        edges += [{"from": mname, "to": f"aux_{g}", "when": "always", "basis": "matcher_embedding"} for g in (self.aux_groups or {})]
        if self.compound:
            edges += [{"from": prev, "to": "relation", "when": "matched", "basis": "merged"}]
        return {"run_id": self.run_id, "query_id": q.get("query_id"), "target_types": self.target_types, "compound": self.compound,
                "started_at": time.strftime(TS_FMT), "device": socket.gethostname(),
                "code_hash": self._code_hash(), "inputs": [self._input_identity(ch) for ch in self.channels],   # run identification
                "options": {"conf_a": self.conf_a, "min_person_h": self.min_person_h, "max_persons": self.max_persons,
                            "report_cooldown": self.report_cooldown, "report_scope": self.report_scope, "report_gap": self.report_gap,
                            "group_boxes": self.group_boxes,
                            "dedupe": {"window_s": self.dedupe_window, "sim": self.dedupe_sim, "dist": self.dedupe_dist},
                            "self_body": self.self_body, "max_fps": self.max_fps, "idle_fps": self.idle_fps},
                "layers": layers,
                "graph": {"nodes": [L["name"] for L in layers if L["load_state"] == "loaded"], "edges": edges,
                          "parents": {L["name"]: L["parent"] for L in layers if L.get("parent")},
                          "ordered_stages": [mname] + [n for n, _, _, _, _ in self.stages],
                          "control_flow": "sequential-merge",
                          "note": texts.t("runner.runtime_note")},
                "chain_names": self.chain_names, "unknown": ["gpu_residency", "per_inference_progress"]}

    def _post_runtime_report(self):
        """POST the startup report to the PC once (once more after 30 s if it fails). Background thread — does not block the pipeline."""
        base = None
        for u in (self.monitor_url, getattr(self, "wake_url", None)):
            if u:
                base = u.rsplit("/monitor/", 1)[0] if "/monitor/" in u else u.rsplit("/event", 1)[0]
                break
        if not base:
            return
        url = base + "/monitor/runtime"
        _t0 = time.monotonic()                                 # once the first frame arrives, the input identification carries the resolution — wait at most 3 s
        while time.monotonic() - _t0 < 3.0 and not any(ch.frame_w for ch in self.channels) and not self._stopped:
            time.sleep(0.2)
        try:
            rep = self.runtime_report()
        except Exception as e:                                 # noqa: BLE001  a failed report must not kill the runner
            print(texts.t("runner.runtime_report_failed", error_type=type(e).__name__, error=e)); return
        for attempt in (1, 2):
            try:
                requests.post(url, json=rep, timeout=5)
                print(texts.t("runner.runtime_report_sent", url=url, layers=len(rep['layers']), run_id=rep['run_id'])); return
            except requests.RequestException as e:
                print(texts.t("runner.runtime_report_post_failed", attempt=attempt, error_type=type(e).__name__))
                if attempt == 1:
                    time.sleep(30)

    def run(self):
        self._cv_threads = []
        self._exit_reason = getattr(self, "_exit_reason", None)
        self._outbox_lock = threading.Lock(); self._outbox_flush_lock = threading.Lock()
        try:
            EXIT_MARK.unlink(missing_ok=True)          # so the previous run's normal-exit marker does not describe this run
        except OSError:
            pass
        if self.wake_url and not self.offline:
            threading.Thread(target=self._outbox_loop, daemon=True, name="wake-outbox").start()
        for ch in self.channels:
            if ch.pipeline is not None:
                if ch.pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
                    raise RuntimeError(f"GStreamer pipeline failed to start: {ch.id} ({ch.source})")
                bus = ch.pipeline.get_bus(); bus.add_signal_watch()
                bus.connect("message::error", self._on_error, ch)
                bus.connect("message::eos", self._on_eos, ch)
                if ch.kind in ("stream", "camera"):
                    ch.t_start = time.monotonic()
                    GLib.timeout_add(1000, self._gst_live_watchdog, ch)
            else:
                _t = threading.Thread(target=self._cv_reader, args=(ch,), daemon=True, name=f"capture-{ch.id}"); _t.start()
                self._cv_threads.append(_t)
        print(f"[INFO] Pipeline PLAYING ({len(self.channels)} channel{'s' if len(self.channels) > 1 else ''})")
        threading.Thread(target=self._post_runtime_report, daemon=True).start()   # startup report — does not block the pipeline
        for ch in self.channels:
            col = self.collectors.get(ch.id)
            if col is not None:
                q = self.matcher.spec
                col.start(ch.source, {"query_id": q.get("query_id"), "target_type": q.get("target_type"), "target_types": self.target_types,
                                      "relation": self.relation, "description": q.get("description")},
                          {"report_cooldown_s": self.report_cooldown, "report_scope": self.report_scope, "report_gap_s": self.report_gap, "once_per_track": True, "confirm_n": self.confirm_n, "report_policy": self.report_policy,
                           "riding_aux": self._riding_aux,
                           "aux_groups": ({g: {k: v for k, v in a.items() if k != "emb"} for g, a in self.aux_groups.items()} or None),
                           "rejudge_every": self.rejudge_every, "track_iou": self.track_iou, "track_ttl": self.track_ttl,
                           "min_person_h": self.min_person_h, "max_persons": self.max_persons, "max_fps": self.max_fps,
                           "idle_fps": self.idle_fps, "boost_s": self.boost_s, "chain": self.chain_names, "inactive": self.inactive},
                          sys.argv[1:])
        self._worker_thread = threading.Thread(target=self._worker, daemon=True, name="infer-worker"); self._worker_thread.start()
        import signal
        if self.capture == "gst":
            GLib.unix_signal_add(GLib.PRIORITY_HIGH, signal.SIGINT, self._on_signal, "SIGINT")   # clean up, then exit (close the collection session · summary). SIGTERM still exits immediately
        else:
            signal.signal(signal.SIGINT, lambda *_: self._on_signal("SIGINT"))
        try:
            self.loop.run()
        except KeyboardInterrupt:
            pass
        finally:
            self.stop()
            if getattr(self, "_exit_reason", None):     # only a normal exit leaves the marker — leaving through an exception is abnormal (the watchdog revives it)
                try:
                    EXIT_MARK.write_text(json.dumps({"run_id": getattr(self, "run_id", None), "reason": self._exit_reason,
                                                     "at": time.strftime(TS_FMT)}), encoding="utf-8")
                except OSError:
                    pass

    def _on_error(self, bus, msg, ch: Channel):
        print(f"[GST ERROR] [{ch.id}] {msg.parse_error()}")
        if ch.kind in ("stream", "camera") and not self._stopped:
            self._gst_live_retry(ch, texts.t("runner.retry_error")); return
        self._channel_done(ch)

    def _gst_live_retry(self, ch: Channel, why: str):
        """EOS/error on a live (gst) input: within STREAM_FIRST_FRAME_S (before the first frame)/STREAM_RETRY_S, bring the pipeline up again every 2 s;
        past that, report input lost and close the channel (no rewinding like a file, and no silent death either)."""
        if not ch.alive:
            return
        now = time.monotonic(); first = ch.input_state == "waiting"
        if ch.retry_t0 is None:
            ch.retry_t0 = now
            if not first:
                self._post_input_state(ch, "reconnecting", texts.t("runner.reconnecting", why=why))
        if ch.retry_pending:                                   # follow-up error messages of the same drop — only one timer
            return
        t_null = time.monotonic()
        ch.pipeline.set_state(Gst.State.NULL)
        if time.monotonic() - t_null > 1.0:                    # if the NULL transition takes long, the main loop (timers · watch) was stalled meanwhile — log it
            print(texts.t("runner.pipeline_null_slow", id=ch.id, seconds=f"{time.monotonic() - t_null:.1f}"), flush=True)
        budget = STREAM_FIRST_FRAME_S if first else STREAM_RETRY_S
        if now - ch.retry_t0 > budget:
            self._post_input_state(ch, "lost", (texts.t("runner.no_first_frame") if first else texts.t("runner.reconnect_failed")) + f" ({budget:.0f}s)")
            self._channel_done(ch); return
        ch.retry_pending = True
        GLib.timeout_add(2000, self._gst_live_reopen, ch)

    def _gst_live_reopen(self, ch: Channel) -> bool:
        ch.retry_pending = False
        if ch.alive and not self._stopped and not self._gst_rebuild(ch):
            self._gst_live_retry(ch, texts.t("runner.restart_failed"))
        return False                                           # one-shot timer

    def _gst_rebuild(self, ch: Channel) -> bool:
        """**Rebuild** the live channel's pipeline — reusing it via NULL→PLAYING ends in 'Internal data stream error' because the dynamic pads of
        multipartdemux/rtspsrc do not reconnect (measured). The old pipeline's bus watch is removed so errors do not get mixed in."""
        from gstreamer_inference import build_gst_pipeline
        old = ch.pipeline
        if old is not None:
            try:
                old.get_bus().remove_signal_watch()
            except Exception:
                pass
            old.set_state(Gst.State.NULL)
        try:
            ch.pipeline = Gst.parse_launch(build_gst_pipeline(ch.source, sync=ch.sync))
        except Exception as e:
            print(texts.t("runner.pipeline_rebuild_failed", id=ch.id, error=e), flush=True); return False
        ch.sink = ch.pipeline.get_by_name("sink")
        ch.sink.connect("new-sample", self._on_frame, ch)
        bus = ch.pipeline.get_bus(); bus.add_signal_watch()
        bus.connect("message::error", self._on_error, ch)
        bus.connect("message::eos", self._on_eos, ch)
        t_play = time.monotonic()
        ret = ch.pipeline.set_state(Gst.State.PLAYING)
        print(texts.t("runner.pipeline_rebuilt", id=ch.id, state=ret.value_nick, seconds=f"{time.monotonic() - t_play:.1f}"), flush=True)
        return ret != Gst.StateChangeReturn.FAILURE

    def _gst_live_watchdog(self, ch: Channel) -> bool:
        """1-second watch of a live (gst) channel: enforces the first-frame/reconnect budget even without bus errors, and when frames alone stop
        for STREAM_STALL_S, hands over to reconnect — so the runner does not linger silently even if a rebuilt pipeline stalls silently."""
        if not ch.alive or self._stopped:
            return False
        now = time.monotonic()
        if ch.input_state == "receiving" and ch.retry_t0 is None:
            if ch.last_frame_t is not None and now - ch.last_frame_t > STREAM_STALL_S and not ch.retry_pending:
                self._gst_live_retry(ch, texts.t("runner.stalled", seconds=f"{STREAM_STALL_S:.0f}"))
            return ch.alive
        first = ch.input_state == "waiting"
        t0 = ch.retry_t0 if ch.retry_t0 is not None else ch.t_start
        budget = STREAM_FIRST_FRAME_S if first else STREAM_RETRY_S
        if now - t0 > budget + 2.0:                            # 2 s of slack for the error path to handle it first
            self._post_input_state(ch, "lost", (texts.t("runner.no_first_frame") if first else texts.t("runner.reconnect_failed")) + texts.t("runner.budget_watch", budget=f"{budget:.0f}"))
            self._channel_done(ch); return False
        return True

    def _on_eos(self, bus, msg, ch: Channel):
        if ch.kind in ("stream", "camera") and not self._stopped:
            self._gst_live_retry(ch, "EOS"); return
        if ch.loop:
            ok = ch.pipeline.seek_simple(Gst.Format.TIME, Gst.SeekFlags.FLUSH | Gst.SeekFlags.KEY_UNIT, 0)
            print(texts.t("runner.eos_rewind", id=ch.id, result="ok" if ok else texts.t("runner.eos_rewind_failed")))
            if ok:
                return
        else:
            print(f"[INFO] [{ch.id}] End of stream")
        self._channel_done(ch)

    def _channel_done(self, ch: Channel):
        ch.alive = False
        if ch.pipeline is not None:
            ch.pipeline.set_state(Gst.State.NULL)
        if not any(c.alive for c in self.channels):    # end the process when the last channel ends
            if getattr(self, "_exit_reason", None) is None:
                self._exit_reason = "input_lost" if any(c.input_state == "lost" for c in self.channels) else "eos"
            self.loop.quit()

    def _on_signal(self, name):
        # keep the handler (True) so a second SIGINT does not fall through to Python's default handling (KeyboardInterrupt) and cut stop() short
        # (seen in a collection run: the Jetson timer and the PC job sent it twice 20 s apart, interrupting close(), and ended_at was missing)
        if getattr(self, "_signalled", False):
            print(texts.t("runner.signal_again", name=name), flush=True); return True
        self._signalled = True
        self._exit_reason = "signal"
        print(texts.t("runner.signal_cleanup", name=name), flush=True)
        self.loop.quit()
        return True

    def stop(self):
        if self._stopped:
            return
        self._stopped = True
        # if the process ends while the inference thread is in the middle of a TensorRT/CUDA call, runtime cleanup cuts that thread off and
        # "FATAL: exception not rethrown" occurs (reproduced by stopping a file runner). Before tearing down the pipeline,
        # wake the worker threads, let them run to the end, and wait — inference on one frame takes under 1 s, so a 10 s limit is enough.
        with self._frame_cv:
            self._frame_cv.notify_all()
        if self._worker_thread is not None and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=10.0)
            if self._worker_thread.is_alive():
                print(texts.t("runner.thread_timeout"), flush=True)
        with self._lat_lock:
            if self._lat_f is not None:
                self._lat_f.close(); self._lat_f = None
        for ch in self.channels:
            with ch.mon_cv:
                ch.mon_cv.notify_all()
        for t in self._mon_threads:
            t.join(timeout=5.0)
        for t in getattr(self, "_cv_threads", []):
            t.join(timeout=5.0)
        for ch in self.channels:
            if ch.pipeline is not None:
                ch.pipeline.set_state(Gst.State.NULL)
            if ch.writer:
                ch.writer.release()
        try:
            cv2.destroyAllWindows()
        except cv2.error:                                      # headless OpenCV (opencv-python-headless of the PC local runtime) has no window functions — do not block the summary
            pass
        if not self.offline:
            llm_alert.wait_pending(timeout=20.0)
        for ch in self.channels:
            s = ch.stats
            avg_clip = sum(s["clip_ms"]) / len(s["clip_ms"]) if s["clip_ms"] else 0
            if s.get("aux_ms"):
                names = ", ".join(sorted(self.aux_groups)) or "-"
                print(texts.t("runner.aux_summary", names=names, count=len(s['aux_ms']), avg=f"{sum(s['aux_ms']) / len(s['aux_ms']):.1f}", groups=len(self.aux_groups)))
            avg_v = sum(s["verify_ms"]) / len(s["verify_ms"]) if s["verify_ms"] else 0
            cov = s["persons"] / s["detected"] if s["detected"] else 0
            print(texts.t("runner.summary", id=ch.id, frames=s['frames'], dropped=s['dropped'], detected=s['detected'], persons=s['persons'], judged_fresh=s['judged_fresh'], judged_cached=s['judged_cached'], cov=f"{cov:.0%}", matches=s['matches'], avg_clip=f"{avg_clip:.1f}")
                  + (texts.t("runner.summary_verify", runs=s['verify_runs'], rejected=s['verify_rejected'], avg=f"{avg_v:.1f}") if self.stages else "")
                  + (texts.t("runner.summary_group_boxes", count=s['group_boxes']) if s.get("group_boxes") else "")
                  + (texts.t("runner.summary_self_body", count=s['self_body_excluded']) if s.get("self_body_excluded") else "")
                  + (texts.t("runner.summary_repeat", count=s['repeat_suppressed']) if s.get("repeat_suppressed") else ""))
        for cid, col in self.collectors.items():
            try:
                r = col.close()
                print(texts.t("runner.collect_closed", session_id=r['session_id'], saved=r['saved'], dropped=r['drops']['save_queue_dropped'], dir=r['dir']))
            except Exception as e:
                print(texts.t("runner.collect_close_error", cid=cid, error_type=type(e).__name__, error=e))
        if self.offline:
            self._offline_finish()

    def _offline_finish(self):
        elapsed = round(time.time() - self.offline_t0, 1)
        chs = [{"camera": ch.id, "source": ch.source, "duration_s": round(ch.duration_s, 1), "total_frames": ch.total_frames,
                "processed": ch.stats["frames"], "dropped": ch.stats["dropped"], "detected": ch.stats["detected"]} for ch in self.channels]
        summary = {"event": "offline_done", "device": socket.gethostname(), "query_id": self.matcher.spec.get("query_id"),
                   "description": self.matcher.spec.get("description"), "target_type": self.target_type,
                   "relation": self.relation, "out_dir": str(self.offline), "elapsed_s": elapsed,
                   "speed_x": round(sum(c["duration_s"] for c in chs) / elapsed, 1) if elapsed else None,
                   "channels": chs, "n_matches": len(self.offline_rows),
                   "matches": [{k: r.get(k) for k in ("n", "video_time_s", "video_time", "camera", "position", "score", "score_kind", "attributes", "relation", "thumb")} for r in self.offline_rows],
                   "finished_at": time.strftime(TS_FMT)}
        (self.offline / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        print(texts.t("runner.offline_done", matches=len(self.offline_rows), elapsed=elapsed, speed=summary['speed_x'], summary=self.offline / 'summary.json'), flush=True)
        if self.wake_url:
            try:
                r = requests.post(self.wake_url, json=summary, timeout=10)
                print(dim(f"[wake] offline_done → {self.wake_url} {r.status_code}"))
            except requests.RequestException as e:
                print(texts.t("runner.offline_done_failed", error=e))
        print("[INFO] Pipeline stopped.")


def parse_channels(source: str, camera_id: str | None, loop: bool, source_kind: str = "auto") -> list[dict]:
    """--source 'a,b' + --camera-id 'x,y' → channel list. If IDs run short, cam<n>; with a single one, SCENE_INFO.camera. loop applies only to files."""
    sources = [s.strip() for s in str(source).split(",") if s.strip()]
    ids = [c.strip() for c in (camera_id or "").split(",") if c.strip()]
    out = []
    for i, src in enumerate(sources):
        cid = ids[i] if i < len(ids) else (SCENE_INFO.get("camera", "CAM_01") if len(sources) == 1 and not ids else f"cam{i + 1}")
        kind = classify_source(src, source_kind)
        out.append({"id": cid, "source": src, "kind": kind, "loop": bool(loop and kind == "file")})
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--query", required=True, help="Query npz produced by make_query.py")
    ap.add_argument("--clip", default=None, help="CLIP image encoder TRT engine (default: the attribute_matcher of deploy_manifest.json)")
    ap.add_argument("--source", default="0", help="Camera number / file / rtsp URL. Separate several channels with commas")
    ap.add_argument("--no-display", action="store_true")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--conf-a", type=float, default=CONF_A)
    ap.add_argument("--max-persons", type=int, default=3)
    ap.add_argument("--report-scope", choices=["track", "channel"], default="track",
                    help="Report spacing: track (default) = once per target · at least --report-gap seconds between alarms on a channel · highest-scoring candidates first / channel = former behavior (once per --report-cooldown seconds on the channel)")
    ap.add_argument("--group-boxes", choices=["suppress", "keep"], default="suppress",
                    help="Detections that group several targets into one box: suppress (default) = drop boxes that contain 2 or more boxes of the same type / keep = former behavior")
    ap.add_argument("--report-gap", type=float, default=3.0, help="track mode: minimum gap between alarms on one channel (seconds, default 3)")
    ap.add_argument("--dedupe-window", type=float, default=8.0, help="Repeated-alarm suppression window (seconds). 0 = off (default 8)")
    ap.add_argument("--dedupe-sim", type=float, default=0.85, help="Minimum CLIP similarity of the whole-box crop to count as the same target (default 0.85)")
    ap.add_argument("--dedupe-dist", type=float, default=0.9, help="Maximum center distance to count as the same target (multiple of the box width, default 0.9)")
    ap.add_argument("--report-cooldown", type=float, default=15.0, help="channel mode only: alarm interval on a channel (seconds). 15, the same as the server default (the former runner default was 20)")
    ap.add_argument("--riding-aux", choices=["auto", "on", "off"], default="auto", help="Auxiliary group riding: auto = use it if the query npz has it, off = geometry only (rollback), on = warn if it is missing")
    ap.add_argument("--report-policy", default=None, metavar="JSON", help='Report priority policy JSON — e.g. {"priority": ["state_margin","recent_match","size","track_age"], "object_class_order": ["bus","truck"]}. Default: the report_policy of the query spec')
    ap.add_argument("--min-person-h", type=int, default=80, help="Minimum target height for attribute judgment (px)")
    ap.add_argument("--wake-url", default=None, help="Orchestrator URL to POST match events to (Channel #2)")
    ap.add_argument("--save", default=None, metavar="OUT.mp4", help="Save a video with bounding boxes and judgment labels (for demos)")
    ap.add_argument("--monitor-url", default=None, help="Operations web live monitor URL (periodic POST of a bounding-box JPEG + numbers)")
    ap.add_argument("--monitor-fps", type=float, default=0.0, help="Maximum monitor send FPS (0 = every inference frame, the default)")
    ap.add_argument("--monitor-width", type=int, default=1280, help="Maximum monitor send width in px (default 1280 = original)")
    ap.add_argument("--monitor-quality", type=int, default=88, help="Monitor JPEG quality (default 88)")
    ap.add_argument("--camera-id", default=None, help="Channel IDs (comma-separated, in source order). Default cam1.. / with a single source, config.SCENE_INFO.camera")
    ap.add_argument("--loop", action="store_true", help="Rewind file sources at EOS")
    ap.add_argument("--no-track", action="store_true", help="Turn off IoU tracking and the judgment cache (former method: the N largest per frame)")
    ap.add_argument("--rejudge-every", type=int, default=None, help="With tracking, how often the same track is judged again (processed frames). Default 30 (live) / offline max(4, 15//stride) ≈ 1 s")
    ap.add_argument("--track-ttl", type=int, default=15, help="Frames to keep a track that is no longer seen")
    ap.add_argument("--no-sync", action="store_true", help="Play file sources at maximum speed instead of real time (for throughput benchmarks)")
    ap.add_argument("--source-kind", choices=["auto", "live", "file"], default="auto",
                    help="Input kind hint: whether an http(s) URL is treated as live or as a file. auto treats only .mjpg/.m3u8/live/stream/screen as live")
    ap.add_argument("--capture", choices=["auto", "gst", "opencv"], default="auto",
                    help="Video input backend: auto = gst (Jetson) if GStreamer is available, otherwise opencv (PC local runtime)")
    ap.add_argument("--offline", default=None, metavar="OUT_DIR",
                    help="Offline analysis of recorded video: full speed · no rewinding · no cooldown, OUT_DIR/matches.jsonl + a thumbnail per match, summary.json at the end (+ offline_done wake)")
    ap.add_argument("--run-id", default=None,
                    help="Owner mark of this run (assigned by the PC orchestrator). The runner does not use it; it only leaves it on the command line — "
                         "that is how an old worker's cleanup stops 'only its own runner'. The query name is not a run identifier")
    ap.add_argument("--exclude-self-body", type=float, default=0.0, metavar="FRAC",
                    help="First-person video: leave out of judgment large person boxes (the wearer's body) that reach into the bottom FRAC of the frame. E.g. 0.08. Default 0 = off")
    ap.add_argument("--latency-log", default=None, metavar="JSONL", help="Benchmark: log the latency of every processed frame (receive wait · per detector · attributes · re-verification · E2E) and the sLLM generation time as JSONL (off by default)")
    ap.add_argument("--max-fps", type=float, default=0.0, help="Low power: processing FPS cap (0 = no limit). Around 5 in normal operation lets the GPU rest and lowers power use")
    ap.add_argument("--idle-fps", type=float, default=0.0, help="Adaptive low power: FPS cap while no target is visible (0 = off). After a detection, raised to --max-fps for --boost-s")
    ap.add_argument("--boost-s", type=float, default=10.0, help="Adaptive: seconds the boost is kept after the last detection")
    ap.add_argument("--tts", action="store_true", help="Synthesize the sLLM report sentence with Piper (offline Korean voice) and play it on the speaker (the original goal)")
    ap.add_argument("--tts-device", default="default", help="ALSA output device (e.g. default, plughw:1,3=HDMI)")
    ap.add_argument("--tts-min-severity", default="low", choices=["low", "medium", "high"], help="Read aloud only at this severity or higher")
    ap.add_argument("--confirm-n", type=int, default=None, help="Matches required among the last 3 judgments before a track is reported (default 1). 2 cuts single-frame false positives but misses briefly visible targets (warehouse clip: 2 → 0 matches)")
    ap.add_argument("--collect", default=None, metavar="DIR", help="Collection for training ON: session folders (trace · crops · emb · keyframes) under DIR/sessions/ (default OFF)")
    ap.add_argument("--collect-segment", default=None, help="Name of the collected source segment (e.g. vn1-a) — source_segment_id in session.json / trace")
    ap.add_argument("--collect-no-mask", action="store_true", help="Turn off head-region masking in saved copies (default ON; blurs the top 35%% of detected person boxes, not face detection)")
    ap.add_argument("--collect-no-emb", action="store_true", help="Turn off saving the context embeddings of the three candidates (default ON)")
    ap.add_argument("--collect-keyframe-s", type=float, default=3.0, help="Keyframe interval for review, in seconds (default 3)")
    ap.add_argument("--collect-min-track-frames", type=int, default=0, help="Crops and embeddings only for judgments of tracks that have lived at least this many frames (0 = every judgment; smoke test: 2,166 crops · 53MB in 2 minutes)")
    ap.add_argument("--offline-stride", type=int, default=2, help="Offline: process 1 frame in every N (nothing dropped; default 2 = a 7.5fps sample of 15fps video)")
    args = ap.parse_args()
    EXIT_MARK.unlink(missing_ok=True)   # remove the previous run's normal-exit marker **before loading** — when it died during loading (engine OOM etc.), the watchdog read the old marker as this run's normal exit and removed autostart
    layer = config.manifest_layer("attribute_matcher") or {}
    if not args.clip:
        args.clip = layer.get("engine")
        if not args.clip:
            ap.error(texts.t("runner.no_matcher_layer"))
    # if the text embeddings (model in the npz) and the image encoder (manifest hf_id) differ, matching is meaningless — stop rather than be silently wrong
    try:
        q_model = json.loads(str(np.load(args.query)["meta"])).get("model")
    except Exception:
        q_model = None
    if layer.get("hf_id") and q_model and q_model != layer["hf_id"]:
        msg = texts.t("runner.query_model_mismatch", q_model=q_model, hf_id=layer['hf_id'])
        if args.clip == layer.get("engine"):
            ap.error(msg)
        print(texts.t("runner.query_model_warning", msg=msg))
    if HAVE_GST and args.capture != "opencv":
        Gst.init(None)
    if args.tts:
        llm_alert.TTS.update({"enabled": True, "device": args.tts_device, "min_severity": args.tts_min_severity})
        print(texts.t("runner.tts_on", model=llm_alert.TTS['model'], device=args.tts_device, min_severity=args.tts_min_severity))
    if args.offline:
        args.no_sync, args.loop = True, False
    if args.rejudge_every is None:
        # offline, the stride lowers the sampled fps, so a 30-frame (=4 s) period is too long — if the first judgment falls on a small/occluded moment it is missed (measured: 1 → 0 matches)
        args.rejudge_every = max(4, 15 // max(1, args.offline_stride)) if args.offline else 30
    SearchPipeline(parse_channels(args.source, args.camera_id, args.loop, args.source_kind), args.query, args.clip,
                   show=not args.no_display, verbose=args.verbose, conf_a=args.conf_a, max_persons=args.max_persons,
                   report_cooldown=args.report_cooldown, min_person_h=args.min_person_h,
                   report_policy=(json.loads(args.report_policy) if args.report_policy else None), riding_aux=args.riding_aux,
                   wake_url=args.wake_url, save_path=args.save, offline_dir=args.offline, offline_stride=args.offline_stride,
                   max_fps=args.max_fps, idle_fps=args.idle_fps, boost_s=args.boost_s, confirm_n=args.confirm_n,
                   collect=({"dir": args.collect, "segment": args.collect_segment, "head_mask": not args.collect_no_mask,
                             "emb": not args.collect_no_emb, "keyframe_s": args.collect_keyframe_s,
                             "min_track_frames": args.collect_min_track_frames} if args.collect else None),
                   monitor_url=args.monitor_url, monitor_fps=args.monitor_fps,
                   monitor_width=args.monitor_width, monitor_quality=args.monitor_quality,
                   track=not args.no_track, rejudge_every=args.rejudge_every, track_ttl=args.track_ttl,
                   sync=False if args.no_sync else None, run_id=args.run_id, capture=args.capture,
                   latency_log=args.latency_log, self_body=args.exclude_self_body,
                   report_scope=args.report_scope, report_gap=args.report_gap, group_boxes=args.group_boxes,
                   dedupe=(args.dedupe_window, args.dedupe_sim, args.dedupe_dist)).run()
