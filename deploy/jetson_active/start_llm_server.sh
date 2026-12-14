#!/bin/bash
# llama-server startup script — the sLLM for edge report sentences (swappable layer `edge_llm`)
# run in the background: bash start_llm_server.sh &   /   nohup bash start_llm_server.sh > /tmp/llm_server.log 2>&1 &
#
# settings sources (priority): edge_llm.json in the same folder (written by the ops server on model deploy) > environment variables > the defaults below.
#   edge_llm.json example: {"model": "/path/x.gguf", "server": "/path/llama-server", "port": 8080,
#                     "n_gpu_layers": 0, "ctx_size": 1536, "n_parallel": 1, "n_threads": 6, "mmproj": "/path/mmproj.gguf"}
#   mmproj (optional): the projector file of a model that takes images — if present, it is started with --mmproj to accept image questions (confirmation). If absent from the settings, behavior is the same as before.
# the default is Gemma-4-E2B Q4_K_M (CPU) on Jetson — without edge_llm.json it runs exactly as before.
HERE="$(cd "$(dirname "$0")" && pwd)"
CFG="${EFANTAS_LLM_CONFIG:-$HERE/edge_llm.json}"      # for the request-interpretation server (PC), the ops server passes a different config file
STATE="${EFANTAS_SLLM_STATE:-$HERE/.sllm_runtime.json}"   # identity (pid · model · owner) of the runtime this script started — the ops server uses it to tell "the one we started"
OWNER="${EFANTAS_SLLM_OWNER:-manual}"                  # efantas:<server instance> | watchdog | manual (started by a person) — the basis for automatic shutdown permission
OWNER_PID="${EFANTAS_SLLM_OWNER_PID:-}"                # pid of the ops server that started it (only for the image runtime on this PC) — used to tell whether the runtime was left behind after that server died
MODE="${1:-run}"                                        # run | --check (no startup; only the resolved result as JSON)
. "$HERE/texts.sh" 2>/dev/null || msg() { printf '%s\n' "$*"; }   # the sentences (lang/<language>.json); without them the id and the values

MODEL="${EFANTAS_LLM_MODEL:-$HOME/projects/Efantas/sLLM/gemma-4-E2B-it-GGUF/gemma-4-E2B-it-Q4_K_M.gguf}"
SERVER="${EFANTAS_LLAMA_SERVER:-}"
PORT="${EFANTAS_LLM_PORT:-8080}"
# the vision models (TRT engines) occupy the GPU, so on Jetson the LLM runs on CPU and yields the GPU (keep 0 on OOM when running together).
# on a PC (dedicated GPU), n_gpu_layers in edge_llm.json puts everything on the GPU.
N_GPU_LAYERS="${EFANTAS_LLM_GPU_LAYERS:-0}"
CTX_SIZE="${EFANTAS_LLM_CTX:-1536}"        # context length (saves KV cache)
N_PARALLEL="${EFANTAS_LLM_PARALLEL:-1}"    # 1 slot — auto (=4) uses 4x the KV cache and the TRT engines hit OOM
N_THREADS="${EFANTAS_LLM_THREADS:-6}"      # CPU inference, so use all cores
MMPROJ="${EFANTAS_LLM_MMPROJ:-}"           # projector for image input (text only without it)

if [ -f "$CFG" ]; then
  eval "$(python3 - "$CFG" <<'EOF'
import json, shlex, sys
d = json.load(open(sys.argv[1]))
m = {"model": "MODEL", "server": "SERVER", "port": "PORT", "n_gpu_layers": "N_GPU_LAYERS",
     "ctx_size": "CTX_SIZE", "n_parallel": "N_PARALLEL", "n_threads": "N_THREADS", "mmproj": "MMPROJ"}
for k, v in m.items():
    if d.get(k) not in (None, ""):
        print(f"{v}={shlex.quote(str(d[k]))}")
EOF
)"
  msg llm_server.config_applied path="$CFG"
fi
if [ -z "$SERVER" ]; then
  for c in "$HOME/llama.cpp/build/bin/llama-server" \
           "$HOME/.efantas/llama.cpp/bin/llama-server" "$HOME/Jetson_workspace/sLLM/llama.cpp/build/bin/llama-server"; do
    [ -x "$c" ] && { SERVER="$c"; break; }
  done
  [ -n "$SERVER" ] || SERVER="$(command -v llama-server || true)"
fi

if [ "$MODE" = "--check" ]; then                        # pre-preparation check: only resolves the executable, model, size and port
  python3 - "$MODEL" "$SERVER" "$PORT" "$N_GPU_LAYERS" "$CTX_SIZE" "$CFG" "$MMPROJ" <<'EOF'
import glob, json, os, re, sys
model, server, port, ngl, ctx, cfg, mmproj = sys.argv[1:8]
parts = [model]
m = re.match(r"(.*-)0*1-of-(0*\d+)\.gguf$", model)
if m:
    parts = sorted(glob.glob(m.group(1) + "*-of-" + m.group(2) + ".gguf"))
size = sum(os.path.getsize(p) for p in parts if os.path.isfile(p))
print(json.dumps({"model": model, "model_exists": os.path.isfile(model), "model_mb": round(size / 1e6), "parts": len(parts),
                  "server": server or None, "server_ok": bool(server) and os.access(server, os.X_OK),
                  "port": int(port), "n_gpu_layers": int(ngl), "ctx_size": int(ctx), "config": cfg, "config_exists": os.path.isfile(cfg),
                  "mmproj": mmproj or None, "mmproj_exists": bool(mmproj) and os.path.isfile(mmproj),
                  "mmproj_mb": round(os.path.getsize(mmproj) / 1e6) if mmproj and os.path.isfile(mmproj) else 0}))
EOF
  exit 0
fi
if [ ! -f "$MODEL" ]; then
    msg llm_server.no_model model="$MODEL"
    exit 1
fi
if [ -z "$SERVER" ] || [ ! -x "$SERVER" ]; then
    msg llm_server.no_server server="${SERVER:-$(msg llm_server.not_found)}"
    exit 1
fi

msg llm_server.starting port="$PORT" gpu_layers="$N_GPU_LAYERS" ctx="$CTX_SIZE" threads="$N_THREADS"
msg llm_server.model model="$MODEL"
msg llm_server.server server="$SERVER"

# even in CPU-only operation the CUDA backend initializes and tries to allocate GPU memory. With 2 TRT engines occupying the GPU,
# this allocation fails and the server dies with a GGML abort (core dump) on the first request (confirmed in a full-stack bench).
# → with 0 GPU layers, hide the GPU entirely so it runs purely on CPU.
if [ "$N_GPU_LAYERS" = "0" ]; then
  export CUDA_VISIBLE_DEVICES=""
fi

# the official llama.cpp build (the local LLM helper's install) keeps the CUDA runtime libraries next to the executable — make them found before the system CUDA (LD_LIBRARY_PATH)
export LD_LIBRARY_PATH="$(dirname "$SERVER")${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"

# image input: if a projector file is configured and actually exists, start with it. If configured but the file is missing, start with text only —
# better than stopping interpretation and report sentences too. What it was started with is recorded as mmproj in the identity record (the ops server reads "does it take images" from here).
EXTRA=()
LOADED_MMPROJ=""
if [ -n "$MMPROJ" ]; then
  if [ -f "$MMPROJ" ]; then
    EXTRA+=(--mmproj "$MMPROJ"); LOADED_MMPROJ="$MMPROJ"
    msg llm_server.mmproj path="$MMPROJ"
  else
    msg llm_server.no_mmproj path="$MMPROJ"
  fi
fi

# identity record — the PID stays the same after exec (this shell becomes llama-server).
# written as proper JSON: if a path has quotes or backslashes, a line built with printf is no longer JSON, and the ops server cannot recognize "the one we started".
# on devices without python3, it is written with printf as before.
python3 - "$$" "$MODEL" "$SERVER" "$PORT" "$OWNER" "$LOADED_MMPROJ" "$OWNER_PID" > "$STATE" 2>/dev/null <<'EOF' ||
import json, sys, time
pid, model, server, port, owner, mmproj, owner_pid = sys.argv[1:8]
print(json.dumps({"pid": int(pid), "model": model, "server": server, "port": int(port) if port.isdigit() else port, "owner": owner,
                  "started_at": time.strftime("%Y-%m-%d %H:%M:%S"), "mmproj": mmproj, "owner_pid": int(owner_pid) if owner_pid.isdigit() else None}, ensure_ascii=False))
EOF
printf '{"pid": %d, "model": "%s", "server": "%s", "port": %s, "owner": "%s", "started_at": "%s", "mmproj": "%s"}\n' \
  "$$" "$MODEL" "$SERVER" "$PORT" "$OWNER" "$(date '+%F %T')" "$LOADED_MMPROJ" > "$STATE" 2>/dev/null || true

exec "$SERVER" \
    --model "$MODEL" \
    "${EXTRA[@]}" \
    --port "$PORT" \
    --host 127.0.0.1 \
    --n-gpu-layers "$N_GPU_LAYERS" \
    --ctx-size "$CTX_SIZE" \
    --parallel "$N_PARALLEL" \
    --threads "$N_THREADS" \
    --jinja --reasoning-budget 0
# --reasoning-budget 0 : disables thinking (the reasoning process) completely. Otherwise, in free-form answers such as chat, the model spends its token budget
#   on reasoning and the actual answer (content) comes out empty.
