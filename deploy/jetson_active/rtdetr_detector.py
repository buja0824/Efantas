"""
RT-DETR TensorRT inference engine (Jetson Orin Nano)

- Detects the TRT 10.x / 8.x API automatically
- The CUDA context is initialized lazily when the first instance is created (no import side effects)
- Output tensors are identified as logits/boxes by name (no assumption about enumeration order)

Public contract (used by gstreamer_inference.py — do not change):
  RTDETRDetector(engine_path, conf_thresh=, classes=)
  .detect(frame) -> [{"bbox":[x1,y1,x2,y2], "class_id", "class_name", "confidence"}]
  .draw(frame, detections), .draw_workers(frame, workers)
  CLASSES_A, CLASSES_B  (re-exported from config — keeps the existing import path)
"""
import atexit
import ctypes
import os
import time
from pathlib import Path

import cv2
import numpy as np
import pycuda.driver as cuda
import tensorrt as trt

from config import CLASSES_A, CLASSES_B, INPUT_HW  # noqa: F401 (includes re-exports)
import texts

TRT_LOGGER = trt.Logger(trt.Logger.WARNING)

MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
STD  = np.array([0.229, 0.224, 0.225], dtype=np.float32)

# bounding box colors (BGR) — a module constant to avoid rebuilding the dict every frame
BOX_COLORS = {
    "Worker":           (0, 255, 0),
    "Safety_Object":    (255, 255, 0),
    "Unsafe_Action":    (0, 0, 255),
    "Unsafe_Condition": (0, 128, 255),
    "Person":           (0, 255, 0),
    "Forklift":         (255, 0, 255),
    "Pallet":           (128, 255, 128),
}
BOX_COLOR_DEFAULT = (200, 200, 200)
_FONT = cv2.FONT_HERSHEY_SIMPLEX

_PLUGINS_LOADED = False
_cuda_ctx = None



def evict_page_cache(extra_dirs=()) -> int:
    """Drops the page cache without root — fadvise(DONTNEED) on our files (engines · ONNX · videos · HF cache · snapshots, 1 MB or more).

    On Jetson, when the cache fills past 4 GB and no large contiguous block is left (tegrastats lfb at the 4 MB level), a large NvMap allocation —
    engine deserialization (ViT-L 600 MB) — fails with error 12 (even with enough free memory). A remedy that works without sudo.
    Returns: number of files processed."""
    dirs = [Path(__file__).resolve().parent, Path.home() / ".cache", Path.home() / "safety_snapshots", *map(Path, extra_dirs)]
    n = 0
    for d in dirs:
        if not d.is_dir():
            continue
        for f in d.rglob("*"):
            try:
                if not f.is_file() or f.stat().st_size < (1 << 20):
                    continue
                fd = os.open(f, os.O_RDONLY)
                try:
                    os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
                finally:
                    os.close(fd)
                n += 1
            except OSError:
                pass
    return n


def load_engine(runtime, engine_path: str, tries: int = 4, wait_s: float = 2.0):
    """Engine deserialization. On failure (None), drops the page cache and retries after a moment — absorbs the intermittent failures from memory fragmentation · the previous process's GPU memory
    being released late. RuntimeError if it still fails."""
    data = Path(engine_path).read_bytes()
    for i in range(tries):
        eng = runtime.deserialize_cuda_engine(data)
        if eng is not None:
            return eng
        n = evict_page_cache()
        print(texts.t("rtdetr.deserialize_retry", attempt=i + 1, tries=tries, n=n, wait_s=f"{wait_s:.0f}", name=Path(engine_path).name))
        time.sleep(wait_s)
    raise RuntimeError(texts.t("rtdetr.deserialize_failed", engine_path=engine_path))

def _ensure_cuda_ctx():
    """Lazy CUDA context initialization — no side effects at import time; created once on first use."""
    global _cuda_ctx
    if _cuda_ctx is None:
        cuda.init()
        _cuda_ctx = cuda.Device(0).make_context()
        atexit.register(_cuda_ctx.pop)
    return _cuda_ctx


def _load_plugins():
    global _PLUGINS_LOADED
    if _PLUGINS_LOADED:
        return
    trt.init_libnvinfer_plugins(TRT_LOGGER, "")
    for path in [
        "/usr/lib/aarch64-linux-gnu/libnvinfer_plugin.so",
        "/usr/local/lib/python3.10/dist-packages/tensorrt_libs/libnvinfer_plugin.so",
    ]:
        if os.path.exists(path):
            ctypes.CDLL(path)
            break
    _PLUGINS_LOADED = True


class RTDETRDetector:
    def __init__(self, engine_path: str, input_hw=INPUT_HW,
                 conf_thresh=0.5, classes: list | None = None, normalize: bool = True):
        self.input_h, self.input_w = input_hw
        self.conf_thresh = conf_thresh
        self.classes = classes or CLASSES_B
        # TAO RT-DETR engines use ImageNet mean/std normalization, HF (transformers) RT-DETR only /255 (do_normalize=False).
        # set by the manifest's io_contract.normalize — if wrong, detection silently falls apart.
        self.normalize = normalize
        self.u8 = False

        _ensure_cuda_ctx()
        _load_plugins()

        self.engine = load_engine(trt.Runtime(TRT_LOGGER), engine_path)
        self.context = self.engine.create_execution_context()
        self.stream = cuda.Stream()

        self._alloc_buffers()

    def _alloc_buffers(self):
        self.input_names  = []
        self.output_names = []
        self.host_inputs,  self.cuda_inputs  = [], []
        self.host_outputs, self.cuda_outputs = [], []
        self.output_shapes = []

        # TRT 10.x API (num_io_tensors / get_tensor_name)
        use_new_api = hasattr(self.engine, "num_io_tensors")

        if use_new_api:
            n = self.engine.num_io_tensors
            for i in range(n):
                name  = self.engine.get_tensor_name(i)
                shape = tuple(self.engine.get_tensor_shape(name))
                dtype = trt.nptype(self.engine.get_tensor_dtype(name))
                size  = int(np.prod(shape))
                host_mem = cuda.pagelocked_empty(size, dtype)
                cuda_mem = cuda.mem_alloc(host_mem.nbytes)
                self.context.set_tensor_address(name, int(cuda_mem))

                if self.engine.get_tensor_mode(name) == trt.TensorIOMode.INPUT:
                    self.input_names.append(name)
                    self.host_inputs.append(host_mem)
                    self.cuda_inputs.append(cuda_mem)
                    # uint8 NHWC engine (export_detector --u8): /255 · NCHW are inside the graph — preprocessing is only resize · RGB conversion (2026-09-06)
                    self.u8 = bool(np.dtype(dtype) == np.uint8 and len(shape) == 4 and shape[-1] == 3)
                    eh, ew = (shape[1], shape[2]) if self.u8 else (shape[2], shape[3]) if len(shape) == 4 else (self.input_h, self.input_w)
                    # match the preprocessing size to the engine's actual input shape (engines built at a resolution other than the constructor default still work)
                    if (eh, ew) != (self.input_h, self.input_w):
                        print(texts.t("rtdetr.input_resize", eh=eh, ew=ew, input_h=self.input_h, input_w=self.input_w))
                        self.input_h, self.input_w = eh, ew
                    if self.u8:
                        print(texts.t("rtdetr.u8_engine"))
                else:
                    self.output_names.append(name)
                    self.host_outputs.append(host_mem)
                    self.cuda_outputs.append(cuda_mem)
                    self.output_shapes.append(shape)
        else:
            # TRT 8.x backward compatibility
            for i in range(self.engine.num_bindings):
                shape = tuple(self.engine.get_binding_shape(i))
                dtype = trt.nptype(self.engine.get_binding_dtype(i))
                size  = int(np.prod(shape))
                host_mem = cuda.pagelocked_empty(size, dtype)
                cuda_mem = cuda.mem_alloc(host_mem.nbytes)
                if self.engine.binding_is_input(i):
                    self.host_inputs.append(host_mem)
                    self.cuda_inputs.append(cuda_mem)
                else:
                    self.host_outputs.append(host_mem)
                    self.cuda_outputs.append(cuda_mem)
                    self.output_shapes.append(shape)

        self._use_new_api = use_new_api
        self._resolve_output_indices()

    def _resolve_output_indices(self):
        """Identifies the logits/boxes indices among the output tensors by name.

        The old code assumed 'enumeration order 0=logits, 1=boxes', but when an ONNX re-export
        or a TRT rebuild changes the order, garbage detections with sigmoid applied to boxes come out
        silently (both tensors have the same shape [1,300,4], so a shape check cannot catch it either).
        Falls back to the old order only when name matching fails."""
        self._logits_i, self._boxes_i = 0, 1
        li = bi = None
        for i, name in enumerate(self.output_names):
            n = name.lower()
            if "logit" in n:
                li = i
            elif "box" in n:
                bi = i
        if li is not None and bi is not None:
            self._logits_i, self._boxes_i = li, bi
        elif self.output_names:
            print(texts.t("rtdetr.output_names_guess", output_names=self.output_names))

    def preprocess(self, frame: np.ndarray) -> np.ndarray:
        img = cv2.resize(frame, (self.input_w, self.input_h))
        if getattr(self, "u8", False):
            return np.ascontiguousarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)[np.newaxis])     # uint8 [1,H,W,3]
        img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        if self.normalize:
            img = (img - MEAN) / STD
        return np.ascontiguousarray(img.transpose(2, 0, 1)[np.newaxis])

    def infer(self, frame: np.ndarray):
        """Note: the returned arrays are views of internal page-locked buffers, so the next infer overwrites them.
        Call .copy() if you need to keep them across frames."""
        _cuda_ctx.push()
        try:
            blob = self.preprocess(frame)
            np.copyto(self.host_inputs[0], blob.ravel())
            cuda.memcpy_htod_async(self.cuda_inputs[0], self.host_inputs[0], self.stream)

            if self._use_new_api:
                self.context.execute_async_v3(self.stream.handle)
            else:
                bindings = [int(c) for c in self.cuda_inputs + self.cuda_outputs]
                self.context.execute_async_v2(bindings, self.stream.handle)

            for ho, co in zip(self.host_outputs, self.cuda_outputs):
                cuda.memcpy_dtoh_async(ho, co, self.stream)
            self.stream.synchronize()
            return [o.reshape(s) for o, s in zip(self.host_outputs, self.output_shapes)]
        finally:
            _cuda_ctx.pop()

    def postprocess(self, outputs, orig_h, orig_w):
        # logits [1, 300, num_classes], boxes [1, 300, 4] (cx, cy, w, h normalized)
        logits     = outputs[self._logits_i][0]
        boxes_norm = outputs[self._boxes_i][0]
        # clip prevents exp overflow warnings on large negative logits (the result is the same)
        scores     = 1.0 / (1.0 + np.exp(-np.clip(logits, -50.0, 50.0)))
        class_ids  = scores.argmax(axis=1)
        confidences = scores[np.arange(len(scores)), class_ids]

        mask = confidences >= self.conf_thresh
        boxes_norm  = boxes_norm[mask]
        class_ids   = class_ids[mask]
        confidences = confidences[mask]

        detections = []
        for (cx, cy, w, h), cls, conf in zip(boxes_norm, class_ids, confidences):
            x1 = int(np.clip((cx - w / 2) * orig_w, 0, orig_w))
            y1 = int(np.clip((cy - h / 2) * orig_h, 0, orig_h))
            x2 = int(np.clip((cx + w / 2) * orig_w, 0, orig_w))
            y2 = int(np.clip((cy + h / 2) * orig_h, 0, orig_h))
            detections.append({
                "bbox":       [x1, y1, x2, y2],
                "class_id":   int(cls),
                "class_name": self.classes[int(cls)] if int(cls) < len(self.classes) else f"cls{int(cls)}",
                "confidence": float(conf),
            })
        return detections

    def detect(self, frame: np.ndarray):
        h, w = frame.shape[:2]
        return self.postprocess(self.infer(frame), h, w)

    # ──────────────── drawing ────────────────
    @staticmethod
    def _draw_box(frame, bbox, label, color):
        x1, y1, x2, y2 = bbox
        cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)
        cv2.putText(frame, label, (x1, max(y1 - 6, 10)), _FONT, 0.6, color, 2)

    def draw(self, frame: np.ndarray, detections: list) -> np.ndarray:
        for d in detections:
            color = BOX_COLORS.get(d["class_name"], BOX_COLOR_DEFAULT)
            self._draw_box(frame, d["bbox"],
                           f"{d['class_name']} {d['confidence']:.2f}", color)
        return frame

    def draw_workers(self, frame: np.ndarray, workers: list) -> np.ndarray:
        """Draws Model A's Person detections with the 'Worker' label."""
        for d in workers:
            self._draw_box(frame, d["bbox"],
                           f"Worker {d['confidence']:.2f}", BOX_COLORS["Worker"])
        return frame
