"""
ONNX → TensorRT FP16 conversion (Python API)
Usage: python3 convert_trt_python.py --onnx rtdetr_warehouse.onnx --output rtdetr_warehouse_fp16.engine
"""
import argparse
import ctypes
import os
import tensorrt as trt
import texts

TRT_LOGGER = trt.Logger(trt.Logger.INFO)


def load_plugins():
    # initialize the built-in TRT plugins (including MultiscaleDeformableAttnPlugin_TRT)
    trt.init_libnvinfer_plugins(TRT_LOGGER, "")

    # try loading extra plugins from the JetPack paths
    plugin_paths = [
        "/usr/lib/aarch64-linux-gnu/libnvinfer_plugin.so",
        "/usr/local/lib/python3.10/dist-packages/tensorrt_libs/libnvinfer_plugin.so",
        "/usr/local/cuda/lib64/libnvinfer_plugin.so",
    ]
    for path in plugin_paths:
        if os.path.exists(path):
            ctypes.CDLL(path)
            print(f"✓ Plugin loaded: {path}")
            break


def build_engine(onnx_path: str, engine_path: str, fp16: bool = True, workspace_mb: int = 4096, max_batch: int = 16):
    # allocating a large constant region (ViT-L 1.2GB) fails with NvMap error 12 when the page cache is full (measured 2026-09-05) — flush it before building
    try:
        from rtdetr_detector import evict_page_cache
        from pathlib import Path
        # the sLLM GGUF (~1.5GB, ~/projects/Efantas/sLLM) and llama.cpp too — safe, since the sLLM is down during the build
        print(texts.t("convert_trt.cache_evicted", count=evict_page_cache([Path.home() / 'projects', Path.home() / 'llama.cpp'])), flush=True)
    except Exception as e:                       # the build goes on even without it
        print(texts.t("convert_trt.cache_skipped", error_type=type(e).__name__, error=e), flush=True)
    load_plugins()

    builder = trt.Builder(TRT_LOGGER)
    network = builder.create_network(
        1 << int(trt.NetworkDefinitionCreationFlag.EXPLICIT_BATCH)
    )
    parser = trt.OnnxParser(network, TRT_LOGGER)

    with open(onnx_path, "rb") as f:
        if not parser.parse(f.read()):
            for i in range(parser.num_errors):
                print(f"[ERROR] {parser.get_error(i)}")
            raise RuntimeError("ONNX parse failed")

    config = builder.create_builder_config()
    # for large models (ViT-L etc.) constant memory and the workspace compete for the 8GB unified memory — the build succeeds only with a smaller workspace
    config.set_memory_pool_limit(trt.MemoryPoolType.WORKSPACE, workspace_mb * 1024 * 1024)

    if fp16 and builder.platform_has_fast_fp16:
        config.set_flag(trt.BuilderFlag.FP16)
        print("FP16 enabled")
    # an optimization profile for every input with a dynamic dimension (-1) (min 1 / opt min(4,max) / max max_batch) — the same range on any axis.
    # handles both the CLIP batch axis and the OWL-ViT query axis (query_embeds [1,Q,512]). All inputs must be registered in a single profile.
    dyn = [(network.get_input(i).name, list(network.get_input(i).shape)) for i in range(network.num_inputs)]
    dyn = [(n, sh) for n, sh in dyn if any(d == -1 for d in sh)]
    if dyn:
        prof = builder.create_optimization_profile()
        for n, sh in dyn:
            mn = tuple(1 if d == -1 else d for d in sh)
            op = tuple(min(4, max_batch) if d == -1 else d for d in sh)
            mx = tuple(max_batch if d == -1 else d for d in sh)
            prof.set_shape(n, mn, op, mx)
            print(texts.t("convert_trt.dynamic_profile", n=n, sh=sh, mn=mn, op=op, mx=mx))
        for i in range(network.num_inputs):        # static inputs are also registered in the same profile with a fixed shape
            inp = network.get_input(i)
            if not any(d == -1 for d in inp.shape):
                fixed = tuple(inp.shape); prof.set_shape(inp.name, fixed, fixed, fixed)
        config.add_optimization_profile(prof)

    print(texts.t("convert_trt.building", onnx_path=onnx_path, engine_path=engine_path))
    serialized = builder.build_serialized_network(network, config)
    if serialized is None:
        raise RuntimeError("Engine build failed")

    with open(engine_path, "wb") as f:
        f.write(serialized)

    size_mb = os.path.getsize(engine_path) / 1024 / 1024
    print(f"✓ Engine saved: {engine_path}  ({size_mb:.0f}MB)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--onnx",   required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--fp32",   action="store_true")
    ap.add_argument("--workspace-mb", type=int, default=4096, help="TRT workspace limit in MB (1024 recommended for large models)")
    ap.add_argument("--max-batch", type=int, default=16, help="maximum batch for dynamic batch inputs (profile)")
    args = ap.parse_args()

    build_engine(args.onnx, args.output, fp16=not args.fp32, workspace_mb=args.workspace_mb, max_batch=args.max_batch)
