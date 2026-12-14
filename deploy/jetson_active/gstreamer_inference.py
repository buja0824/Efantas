"""
RT-DETR Safety Detection — GStreamer inference (Jetson Orin Nano)

Division of roles:
  Model A (always on)  →  detects Person → shown as "Worker" on screen + triggers Model B
  Model B (on demand)  →  detects Unsafe_Action / Unsafe_Condition / Safety_Object
                          (the Worker class is ignored because Model A handles it)
  llm_alert module     →  on a hazard, saves a snapshot + local sLLM alert (background)

See config.py for settings constants, termui.py for terminal output, latency.py for latency measurement.

Usage:
  python gstreamer_inference.py --source 0              # USB camera
  python gstreamer_inference.py --source rtsp://...     # RTSP stream
  python gstreamer_inference.py --source video.mp4      # file
"""

import argparse
import time

import cv2
import numpy as np
import gi
gi.require_version("Gst", "1.0")
from gi.repository import Gst, GLib  # noqa: E402

import llm_alert
import texts
from config import (
    ACTIVITY_INTERVAL,
    ALERT_COOLDOWN,
    CONF_A,
    CONF_B,
    ENGINE_A,
    ENGINE_B,
    IGNORE_B_CLASSES,
    LATENCY_LOG,
    SAVE_FPS,
    SCENE_INFO,
    SNAPSHOT_DIR,
    TRIGGER_A_CLASS,
    TRIGGER_B_UNSAFE,
)
from latency import FpsMeter, LatencyTracker
from rtdetr_detector import RTDETRDetector, CLASSES_A, CLASSES_B
from termui import BOLD_CYAN, RESET, dim, latency_line

Gst.init(None)

VERBOSE_INTERVAL = 1.0   # seconds — interval between verbose status lines
SNAPSHOT_JPEG_QUALITY = 90


def build_gst_pipeline(source: str, width: int = 1280, height: int = 720, sync: bool | None = None) -> str:
    """sync: whether a file source plays at real-time speed (True, default) or at maximum speed (False, throughput benchmark). Irrelevant for camera/RTSP."""
    if source.isdigit():
        # USB webcams such as the ABKO APC930 support high resolutions at 30fps only in MJPG
        src = (
            f"v4l2src device=/dev/video{source} "
            f"! image/jpeg,width={width},height={height},framerate=30/1 "
            f"! jpegdec"
        )
        converter = "videoconvert"
    elif source.startswith(("http://", "https://")):
        # HTTP MJPEG live (PC screen capture etc.). Not file playback but software jpeg decoding — souphttpsrc · multipartdemux · jpegdec confirmed on Jetson
        src = f"souphttpsrc location={source} is-live=true do-timestamp=true ! multipartdemux ! jpegdec"
        converter = "videoconvert"
    elif source.startswith("rtsp://"):
        # nvvidconv does not support direct 3-channel BGR output, so
        # take BGRx out and convert to BGR with videoconvert
        src = (f"rtspsrc location={source} latency=100 "
               "! rtph264depay ! h264parse ! nvv4l2decoder")
        converter = "nvvidconv ! video/x-raw,format=BGRx ! videoconvert"
    else:
        # if decodebin picks the Jetson HW decoder (NVMM memory output), videoconvert
        # cannot take it directly and dies with not-negotiated. Bring it down to system-memory BGRx with nvvidconv
        # and then convert to BGR (if a SW decoder is picked, nvvidconv just passes through).
        src = f"filesrc location={source} ! decodebin"
        converter = "nvvidconv ! video/x-raw,format=BGRx ! videoconvert"

    if sync is None:                      # files play in real time (so relation · time verdicts are meaningful); camera · RTSP are real time anyway
        sync = not (source.isdigit() or source.startswith("rtsp://"))
    return (
        f"{src} ! {converter} ! "
        "video/x-raw,format=BGR ! appsink name=sink "
        f"emit-signals=true max-buffers=1 drop=true sync={'true' if sync else 'false'}"
    )


class SafetyPipeline:
    def __init__(self, source: str, show: bool = True,
                 verbose: bool = False, save_path: str | None = None,
                 conf_a: float = CONF_A, conf_b: float = CONF_B,
                 activity_interval: float = ACTIVITY_INTERVAL):
        self.show = show
        self.verbose = verbose
        self.activity_interval = activity_interval
        self.save_path = save_path

        # cooldown/interval checks use the monotonic clock (so NTP time jumps do not suppress alerts).
        # monotonic is near 0 right after boot, so an initial value of 0.0 could suppress the first alert; hence -inf.
        self.last_alert_t = float("-inf")
        self.last_activity_t = float("-inf")
        self._verbose_t = time.monotonic()
        self._stopped = False

        self.tracker = LatencyTracker()
        self.fps = FpsMeter()
        self.frame_w = 0
        self.frame_h = 0
        self.writer = None            # created lazily at the actual resolution on the first frame

        self._init_detectors(conf_a, conf_b)

        pipeline_str = build_gst_pipeline(source)
        print(f"[GStreamer] {pipeline_str}\n")
        self.pipeline = Gst.parse_launch(pipeline_str)
        self.sink = self.pipeline.get_by_name("sink")
        self.sink.connect("new-sample", self._on_frame)
        self.loop = GLib.MainLoop()

    def _init_detectors(self, conf_a: float, conf_b: float):
        self.detector_b = RTDETRDetector(ENGINE_B, conf_thresh=conf_b, classes=CLASSES_B)
        try:
            self.detector_a = RTDETRDetector(ENGINE_A, conf_thresh=conf_a, classes=CLASSES_A)
            self.use_model_a = True
            print(f"[INFO] Model A (7-class) + Model B (4-class) pipeline active "
                  f"(conf_a={conf_a}, conf_b={conf_b})")
        except FileNotFoundError:
            self.use_model_a = False
            print(texts.t("gst.model_a_missing", engine_a=ENGINE_A))
        except Exception as e:
            # OOM/version mismatch etc. — the cause is recorded separately from 'file missing'
            self.use_model_a = False
            print(texts.t("gst.model_a_failed", error_type=type(e).__name__, error=e))

    # ──────────────── frame processing ────────────────
    def _on_frame(self, sink):
        sample = sink.emit("pull-sample")
        if sample is None:
            return Gst.FlowReturn.OK

        buf  = sample.get_buffer()
        caps = sample.get_caps()
        w = caps.get_structure(0).get_value("width")
        h = caps.get_structure(0).get_value("height")
        self.frame_w, self.frame_h = w, h

        ok, info = buf.map(Gst.MapFlags.READ)
        if not ok:
            return Gst.FlowReturn.OK

        # the BGR row stride may be padded to 4-byte alignment (e.g. odd-width video).
        # width 1280 gives 3840 = a multiple of 4, so no padding, but file/RTSP sources may differ,
        # so the stride is computed and the padding cut off — ignoring it shears the frame diagonally.
        stride = info.size // h
        if stride == w * 3:
            frame = np.ndarray((h, w, 3), buffer=info.data, dtype=np.uint8).copy()
        else:
            frame = (np.frombuffer(info.data, dtype=np.uint8, count=stride * h)
                     .reshape(h, stride)[:, :w * 3].reshape(h, w, 3).copy())
        buf.unmap(info)

        self._process(frame)
        return Gst.FlowReturn.OK

    def _process(self, frame: np.ndarray):
        """Per-frame orchestration: detection → measurement → events → output"""
        t0 = time.perf_counter()
        self.fps.tick()

        workers, detections_b, ms_a, ms_b = self._detect(frame)

        ms_e2e = (time.perf_counter() - t0) * 1000
        self.tracker.record(ms_a, ms_b, ms_e2e)
        lat = self.tracker.snapshot(ms_a, ms_b, ms_e2e)

        self._handle_events(frame, workers, detections_b, lat)
        self._emit_verbose(workers, detections_b, ms_a, ms_b, ms_e2e)
        self._render(frame, workers, detections_b)

    def _detect(self, frame: np.ndarray):
        """Model A → (if there is a Person) Model B cascade inference"""
        workers, detections_b = [], []
        ms_a = ms_b = 0.0

        if self.use_model_a:
            t = time.perf_counter()
            dets_a = self.detector_a.detect(frame)
            ms_a = (time.perf_counter() - t) * 1000
            # Model A Person → Worker label conversion (for display/logging)
            workers = [dict(d, class_name="Worker") for d in dets_a
                       if d["class_name"] == TRIGGER_A_CLASS]
            if workers:
                t = time.perf_counter()
                raw_b = self.detector_b.detect(frame)
                ms_b = (time.perf_counter() - t) * 1000
                # classes handled by Model A are excluded from Model B results
                detections_b = [d for d in raw_b
                                if d["class_name"] not in IGNORE_B_CLASSES]
        else:
            t = time.perf_counter()
            detections_b = self.detector_b.detect(frame)
            ms_b = (time.perf_counter() - t) * 1000

        return workers, detections_b, ms_a, ms_b

    def _handle_events(self, frame, workers: list, detections_b: list, lat: dict):
        """Decides hazard alerts (cooldown) + informational activity logs (interval)"""
        now = time.monotonic()

        unsafe = [d for d in detections_b if d["class_name"] in TRIGGER_B_UNSAFE]
        if unsafe and (now - self.last_alert_t) >= ALERT_COOLDOWN:
            self.last_alert_t = now
            snap = self._save_snapshot(frame, workers, detections_b)
            self._trigger_llm(unsafe, workers, snap, lat)

        if (self.activity_interval > 0 and (workers or detections_b)
                and (now - self.last_activity_t) >= self.activity_interval):
            self.last_activity_t = now
            self._log_activity(workers, detections_b, lat)

    def _emit_verbose(self, workers, detections_b, ms_a, ms_b, ms_e2e):
        """Prints detection results + latency gauges to the terminal every second"""
        now = time.monotonic()
        if not self.verbose or (now - self._verbose_t) < VERBOSE_INTERVAL:
            return
        self._verbose_t = now
        w_str = texts.t("gst.workers", count=len(workers)) if workers else texts.t("gst.none")
        b_str = ", ".join(f"{d['class_name']}:{d['confidence']:.2f}"
                          for d in detections_b) or texts.t("gst.none")
        print(f"[{time.strftime('%H:%M:%S')}] "
              f"{latency_line(ms_a, ms_b, ms_e2e, self.fps.value)}  "
              f"Worker={w_str}  Safety={b_str}")

    def _render(self, frame: np.ndarray, workers: list, detections_b: list):
        """Bounding box rendering → video saving / on-screen display"""
        if not (self.show or self.save_path):
            return
        vis = self.detector_b.draw(frame.copy(), detections_b)   # safety events first
        vis = self.detector_b.draw_workers(vis, workers)          # Workers drawn on top
        cv2.putText(vis, f"FPS: {self.fps.value:.1f}", (10, 30),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 255, 0), 2)

        if self.save_path:
            if self.writer is None:
                # created at the first frame's actual resolution. fps is based on the measured processing rate
                # (SAVE_FPS) — the old fixed 15fps made saved videos play back at ~2x speed.
                h, w = vis.shape[:2]
                fourcc = cv2.VideoWriter_fourcc(*"mp4v")
                self.writer = cv2.VideoWriter(self.save_path, fourcc, SAVE_FPS, (w, h))
                if not self.writer.isOpened():
                    # prevents silently ending up with an empty result on a wrong path/codec
                    print(texts.t("gst.writer_failed", save_path=self.save_path))
                    self.writer = None
                    self.save_path = None
                    return
                print(f"[INFO] Saving output to {self.save_path} ({w}x{h}@{SAVE_FPS:.0f}fps)")
            self.writer.write(vis)

        if self.show:
            cv2.imshow("Safety Monitor", vis)
            if cv2.waitKey(1) & 0xFF == ord("q"):
                self.loop.quit()   # main loop ends → stop() runs once in run()'s finally

    # ──────────────── event outputs ────────────────
    def _save_snapshot(self, frame: np.ndarray, workers: list, detections: list) -> str | None:
        """Saves the frame at the moment of a hazard event with bounding boxes (evidence image)"""
        try:
            SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
            vis = self.detector_b.draw(frame.copy(), detections)
            vis = self.detector_b.draw_workers(vis, workers)
            path = SNAPSHOT_DIR / f"alert_{time.strftime('%Y%m%d_%H%M%S')}.jpg"
            cv2.imwrite(str(path), vis, [cv2.IMWRITE_JPEG_QUALITY, SNAPSHOT_JPEG_QUALITY])
            if self.verbose:
                print(dim(texts.t("snapshot.saved", path=path)))
            return str(path)
        except (OSError, cv2.error) as e:
            print(f"[SNAPSHOT ERROR] {e}")
            return None

    def _trigger_llm(self, unsafe_dets: list, workers: list,
                     snapshot: str | None = None, latency: dict | None = None):
        payload = llm_alert.build_payload(
            unsafe_dets=unsafe_dets,
            workers=workers,
            frame_w=self.frame_w,
            frame_h=self.frame_h,
            scene_info=SCENE_INFO,
        )
        if snapshot:
            payload["snapshot"] = snapshot   # records the evidence image path in the log
        if latency:
            payload["latency"] = latency
        llm_alert.trigger_async(payload)

    def _log_activity(self, workers: list, detections: list, latency: dict | None = None):
        """Records detections as information (no LLM call → zero cost/latency)"""
        payload = llm_alert.build_activity_payload(
            workers=workers,
            detections=detections,
            frame_w=self.frame_w,
            frame_h=self.frame_h,
            scene_info=SCENE_INFO,
        )
        if latency:
            payload["latency"] = latency
        llm_alert.log_activity(payload)
        if self.verbose:
            objs = ", ".join(f"{d['type']}:{d['confidence']:.2f}"
                             for d in payload["detections"]) or texts.t("gst.none")
            print(dim(texts.t("gst.activity", worker_count=payload['worker_count'], objs=objs)))

    # ──────────────── lifecycle ────────────────
    def run(self):
        ret = self.pipeline.set_state(Gst.State.PLAYING)
        if ret == Gst.StateChangeReturn.FAILURE:
            raise RuntimeError(texts.t("gst.pipeline_failed"))
        print("[INFO] Pipeline PLAYING")
        bus = self.pipeline.get_bus()
        bus.add_signal_watch()
        bus.connect("message::error", lambda b, m: (
            print(f"[GST ERROR] {m.parse_error()}"), self.loop.quit()
        ))
        # so the process exits instead of hanging when file playback ends (EOS)
        bus.connect("message::eos", lambda b, m: (
            print("[INFO] End of stream"), self.loop.quit()
        ))
        try:
            self.loop.run()
        except KeyboardInterrupt:
            pass
        finally:
            self.stop()

    def stop(self):
        # runs only once whichever path it comes from: 'q' quit · EOS · Ctrl+C (avoids duplicate reports)
        if self._stopped:
            return
        self._stopped = True

        self.pipeline.set_state(Gst.State.NULL)
        if self.writer:
            self.writer.release()
        cv2.destroyAllWindows()
        # if an alert is being generated, wait a moment — if the daemon thread is killed
        # instantly by process exit, that alert's JSONL record is lost.
        # 20 seconds, allowing for a cold first generation (~9s) + CPU contention (measured in a bench)
        llm_alert.wait_pending(timeout=20.0)

        lines = self.tracker.report_lines()
        print(f"\n{BOLD_CYAN}{lines[0]}{RESET}")
        for ln in lines[1:]:
            print(ln)
        if self.tracker.save_report(LATENCY_LOG):
            print(dim(texts.t("gst.latency_saved", latency_log=LATENCY_LOG)))
        print("\n[INFO] Pipeline stopped.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default="0",
                    help="camera number / RTSP URL / file path")
    ap.add_argument("--no-display", action="store_true")
    ap.add_argument("--verbose",    action="store_true",
                    help="print the detection results to the terminal every second")
    ap.add_argument("--save",       default=None, metavar="OUTPUT.mp4",
                    help="save the video with bounding boxes to a file")
    ap.add_argument("--conf-a", type=float, default=CONF_A,
                    help=f"Model A (Person) threshold (default {CONF_A})")
    ap.add_argument("--conf-b", type=float, default=CONF_B,
                    help=f"Model B (Safety/Unsafe) threshold (default {CONF_B}). "
                         "Lowering it for a demo makes Unsafe detections easier")
    ap.add_argument("--activity-interval", type=float, default=ACTIVITY_INTERVAL,
                    help=f"activity log interval (seconds). 0=off (default {ACTIVITY_INTERVAL})")
    args = ap.parse_args()

    SafetyPipeline(
        args.source,
        show=not args.no_display,
        verbose=args.verbose,
        save_path=args.save,
        conf_a=args.conf_a,
        conf_b=args.conf_b,
        activity_interval=args.activity_interval,
    ).run()
