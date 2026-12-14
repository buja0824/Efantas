#!/bin/bash
# Step 2: Convert ONNX → TensorRT engine (run on Jetson)
# Usage: bash step2_convert_trt.sh
# Requires: JetPack 6.x (TensorRT 10.x)
#
# NOTE: RT-DETR ONNX uses MultiscaleDeformableAttnPlugin_TRT (NVIDIA custom op)
#       This plugin is included in JetPack TensorRT — no extra install needed.

ONNX_FILE="./rtdetr_warehouse.onnx"
ENGINE_FILE="./rtdetr_warehouse_fp16.engine"
INPUT_H=544
INPUT_W=960

if [ ! -f "$ONNX_FILE" ]; then
    echo "✗ $ONNX_FILE not found. Copy from desktop first:"
    echo "  scp <desktop>:<path>/rtdetr_warehouse.onnx ./"
    exit 1
fi

echo "=== Converting ONNX → TensorRT FP16 ==="
echo "  Input shape : 1x3x${INPUT_H}x${INPUT_W}"
echo "  Precision   : FP16"

trtexec \
    --onnx="$ONNX_FILE" \
    --saveEngine="$ENGINE_FILE" \
    --fp16 \
    --minShapes=inputs:1x3x${INPUT_H}x${INPUT_W} \
    --optShapes=inputs:1x3x${INPUT_H}x${INPUT_W} \
    --maxShapes=inputs:1x3x${INPUT_H}x${INPUT_W} \
    --memPoolSize=workspace:4096MiB \
    --plugins=/usr/lib/aarch64-linux-gnu/libnvinfer_plugin.so \
    2>&1 | grep -E "Engine|error|warning|throughput|latency|Build|TensorRT" | tail -20

if [ -f "$ENGINE_FILE" ]; then
    echo ""
    echo "✓ Engine saved: $ENGINE_FILE"
    echo "  Size: $(du -sh $ENGINE_FILE | cut -f1)"
else
    echo ""
    echo "✗ trtexec failed. Trying Python TensorRT API..."
    python3 convert_trt_python.py --onnx "$ONNX_FILE" --output "$ENGINE_FILE"
fi
