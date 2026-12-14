#!/bin/bash
# install_pc.sh — installs Efantas on one Ubuntu PC in one go: Python environment + server dependencies + LLM settings + desktop app + operations server service.
#
#   bash deploy/install_pc.sh --jetson user@ip [--pc-ip IP] [--app <release folder|tar.gz>] [--llm-url U --llm-model M --llm-key K]
#   external LLM provider: [--llm-provider gemini|anthropic|openai] --llm-key K [--llm-model M] — with a provider, its variable (GEMINI_API_KEY etc.)·LLM_PROVIDER are used
#   bash deploy/install_pc.sh --local [--app ...]                         # this PC is the analysis device (NVIDIA GPU required) — PC local runtime
#   bash deploy/install_pc.sh --no-edge [--app ...]                       # a PC with no analysis device and no GPU: screens·API only (sample mode)
#   options: --venv DIR (default ~/.efantas/venv) · --port 8790 · --skip-service · --print-plan
#   language: --language ko|en — this script's messages and the server's own language (its records and logs); without it both follow the
#     system language (Korean for a Korean locale, English otherwise): a service this script sets up on a new data root keeps the language of
#     these messages, otherwise the server keeps the language it first starts in (a data root with records from an earlier version stays Korean)
#   local LLM (no external LLM key·fees): --local-llm [auto|<model id>] — recommends·downloads·applies a measured model that fits this PC's specs
#     (official llama.cpp build + GGUF, revision·SHA-256 pinned — deploy/pc_tools/local_llm.py · list: local_llm.py list)
#
# What it does (no sudo — things that need apt are only reported as 'to do')
#  ① Python environment (Python 3.11 or 3.12 — onnxruntime needs 3.11+, numpy at most 3.12): with uv, a 3.12 venv via uv; otherwise python3 -m venv
#     (python3 must then be 3.11 or 3.12 — checked before anything is downloaded; if python3-venv is missing, it shows the apt command and stops)
#  ② server dependencies: deploy/requirements-pc.txt (about 5.5GB including torch, a few minutes on first install)
#     + the language analyzers for request checks (requirements-pc-lang*.txt, about 640MB, spaCy model wheels from GitHub), the OCR models
#     (deploy/pc_tools/install_ocr.sh, ModelScope), the face detector for blurring (YuNet, pinned) and the default model cards (cards only, no weights)
#  ③ LLM settings: the repository's .env — written if --llm-* is given, otherwise the existing one is left alone. If neither, it reports that query compilation will not work
#  ④ desktop app: copies dist/EfantasDesktop from --app to ~/.local/opt/efantas/desktop and registers an app menu launcher (.desktop)
#  ⑤ operations server: systemd user service efantas-ops (deploy/pc_tools/install_ops_service.sh)
#  ⑥ (--local-llm) local LLM: through the operations server's install job (POST /api/llm/local/install) — the same progress·verification·rollback to the previous model on failure
#  with --local, additionally: requirements-pc-local.txt (TensorRT·pycuda) + flat copy of the runner (~/.efantas/runtime) + service --jetson local.
#  Prerequisites: Ubuntu 24.04 x86_64 (on 22.04, or where python3 is 3.13+, install uv first), internet (PyPI · Hugging Face · GitHub · ModelScope). With --jetson a GPU is optional; with --local an NVIDIA GPU·driver·CUDA toolkit (pycuda build) are required.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
VENV="${EFANTAS_VENV:-$HOME/.efantas/venv}"
APP_DIR="$HOME/.local/opt/efantas/desktop"
JETSON=""; PC_IP=""; APP=""; LLM_URL=""; LLM_MODEL=""; LLM_KEY=""; LLM_PROVIDER=""; PORT="8790"; NO_EDGE=0; SKIP_SERVICE=0; PLAN=0; LOCAL=0; LOCAL_LLM=""
RUNTIME_DIR="${EFANTAS_RUNTIME_DIR:-$HOME/.efantas/runtime}"
SAY_PY="$REPO/deploy/pc_tools/say.py"
# The scripts speak the system language: Korean for a Korean locale, English otherwise.
# A caller that already chose (the install manager, install_pc.sh) passes it in EFANTAS_SAY_LANG; say.py reads the same variable.
LANG_CHOSEN=""; case "${EFANTAS_SAY_LANG:-}" in ko|en) LANG_CHOSEN=$EFANTAS_SAY_LANG;; esac   # a language the caller chose (or --language below): the server keeps it too
case "${EFANTAS_SAY_LANG:-}" in ko|en) ;; *) case "${LC_ALL:-${LC_MESSAGES:-${LANG:-}}}" in ko|ko_*|ko.*|ko@*|korean|korean.*) EFANTAS_SAY_LANG=ko;; *) EFANTAS_SAY_LANG=en;; esac;; esac
export EFANTAS_SAY_LANG
SAY_LANG="$REPO/deploy/pc_tools/i18n/$EFANTAS_SAY_LANG.json"   # the language file msg_text reads
# msg_text <id> [name=value ...]: the same sentence without any Python — read from the language file by the shell (the sentences
# these scripts print are one-line JSON strings without escapes; tasks/test_i18n.InstallScriptSentences keeps them so) and {name}
# filled in one pass, as say.py does (a value is not filled again; a placeholder without a value stays as it is).
msg_text() {
  local id="$1" line text out="" name pair val hit; shift
  line=$(grep -F -m1 -- "  \"$id\": \"" "$SAY_LANG" 2>/dev/null) || return 1
  text=${line#*\": \"}; text=${text%\"*}
  while [[ "$text" == *"{"* ]]; do
    out+=${text%%\{*}; text=${text#*\{}; name=${text%%\}*}
    case "$text" in *"}"*) ;; *) name="";; esac
    case "$name" in ""|[!a-z_]*|*[!a-z0-9_]*) out+="{"; continue;; esac
    hit=0
    for pair in "$@"; do [ "${pair%%=*}" = "$name" ] && { val=${pair#*=}; hit=1; }; done
    if [ "$hit" = 1 ]; then out+=$val; else out+="{$name}"; fi
    text=${text#*\}}
  done
  printf '%s\n' "$out$text"
}
# msg <id> [name=value ...]: prints one sentence of the translation machinery (deploy/pc_tools/i18n) through say.py — standard library only,
# so the system python3 runs it before the venv exists (then the venv's python). Without any Python, msg_text; without the files either, the id and the values.
msg() {
  local py
  if [ -f "$SAY_PY" ]; then
    for py in python3 "$VENV/bin/python"; do
      command -v "$py" >/dev/null 2>&1 && "$py" "$SAY_PY" "$@" && return 0
    done
  fi
  msg_text "$@" || printf '%s\n' "$*"
}
while [ $# -gt 0 ]; do
  case "$1" in
    --jetson) JETSON="$2"; shift 2;;
    --pc-ip) PC_IP="$2"; shift 2;;
    --app) APP="$2"; shift 2;;
    --llm-url) LLM_URL="$2"; shift 2;;
    --llm-model) LLM_MODEL="$2"; shift 2;;
    --llm-key) LLM_KEY="$2"; shift 2;;
    --llm-provider) LLM_PROVIDER="$2"; shift 2;;
    --venv) VENV="$2"; shift 2;;
    --port) PORT="$2"; shift 2;;
    --no-edge) NO_EDGE=1; shift;;
    --local) LOCAL=1; JETSON="local"; shift;;
    --skip-service) SKIP_SERVICE=1; shift;;
    --local-llm) if [ $# -ge 2 ] && [[ "$2" != --* ]]; then LOCAL_LLM="$2"; shift 2; else LOCAL_LLM="auto"; shift; fi;;
    --print-plan) PLAN=1; shift;;
    --language) case "${2:-}" in ko|en) EFANTAS_SAY_LANG="$2"; LANG_CHOSEN="$2"; SAY_LANG="$REPO/deploy/pc_tools/i18n/$2.json";; *) msg install_pc.unknown_arg arg="$1 ${2:-}"; exit 2;; esac; shift 2;;
    -h|--help) sed -n '2,/^[^#]/{/^#/p;}' "$0"; exit 0;;   # the whole leading comment block, however long it gets
    *) msg install_pc.unknown_arg arg="$1"; exit 2;;
  esac
done
say() { printf '%s' '[install_pc] '; msg "$@"; }
todo=()

if [ ! -f "$REPO/deploy/ops_web/server.py" ]; then          # without the repository there may be no sentence file either: then a fixed English line
  if [ -f "$SAY_LANG" ]; then say install_pc.repo_not_found repo="$REPO"; else echo "[install_pc] repository not found: $REPO"; fi
  exit 1
fi
[ "$(uname -m)" = "x86_64" ] || say install_pc.not_x86_64 arch="$(uname -m)"
# the server's requirements install only on Python 3.11 or 3.12 (onnxruntime 1.30 needs 3.11+, numpy 1.26 at most 3.12): check the Python that will
# install them before anything is downloaded — an existing venv, otherwise the system python3 when uv is not there (with uv the venv is Python 3.12).
# Ubuntu 22.04's python3 is 3.10; newer systems ship 3.13+.
PYCHK=""
if [ -x "$VENV/bin/python" ]; then PYCHK="$VENV/bin/python"; elif ! command -v uv >/dev/null 2>&1; then PYCHK="python3"; fi
if [ -n "$PYCHK" ] && command -v "$PYCHK" >/dev/null 2>&1 && ! "$PYCHK" -c 'import sys; sys.exit(0 if (3, 11) <= sys.version_info[:2] <= (3, 12) else 1)' 2>/dev/null; then
  if [ "$PYCHK" = python3 ]; then
    say install_pc.python_unsupported version="$(python3 --version 2>&1)"
    echo "    curl -LsSf https://astral.sh/uv/install.sh | sh"
  else
    say install_pc.python_unsupported_venv venv="$VENV" version="$("$PYCHK" --version 2>&1)"
  fi
  [ "$PLAN" = 1 ] || exit 1
fi
if [ "$NO_EDGE" = 0 ] && [ -z "$JETSON" ] && [ "$SKIP_SERVICE" = 0 ]; then
  say install_pc.need_device; exit 2
fi
if [ "$LOCAL" = 1 ]; then
  command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi -L 2>/dev/null | head -1 | sed 's/^/[install_pc] GPU: /' \
    || { say install_pc.local_needs_gpu; exit 1; }
  ls /usr/local/cuda*/bin/nvcc >/dev/null 2>&1 || command -v nvcc >/dev/null 2>&1 || todo+=("$(msg install_pc.todo_cuda)")
  # pycuda is a source build: without a C++ compiler and Python headers it ends in a long error only after downloading several GB — check before downloading
  need=()
  command -v g++ >/dev/null 2>&1 || need+=(build-essential)
  command -v fuser >/dev/null 2>&1 || need+=(psmisc)          # finds and stops the local LLM server by port (fuser) — missing from minimal install images
  command -v curl >/dev/null 2>&1 || need+=(curl)             # health check
  if [ ! -x "$VENV/bin/python" ] && ! command -v uv >/dev/null 2>&1; then                      # when making the venv with the system Python: on Ubuntu python3-venv is separate
    python3 -c 'import ensurepip, venv' 2>/dev/null || need+=(python3-venv python3-pip)
  fi
  HPY=""                                                     # the Python to check headers with: the venv if already made, otherwise the system Python that will make the venv (uv's Python comes with headers)
  if [ -x "$VENV/bin/python" ]; then HPY="$VENV/bin/python"; elif ! command -v uv >/dev/null 2>&1; then HPY="python3"; fi
  if [ -n "$HPY" ]; then
    "$HPY" -c 'import os, sys, sysconfig; sys.exit(0 if os.path.exists(os.path.join(sysconfig.get_paths()["include"], "Python.h")) else 1)' 2>/dev/null || need+=(python3-dev)
  fi
  if [ ${#need[@]} -gt 0 ] && [ "$PLAN" = 0 ]; then
    say install_pc.local_missing_packages
    echo "    sudo apt install -y ${need[*]}"; exit 1
  fi
  # the pycuda build finds CUDA via nvcc on PATH — installs started by the app·service (systemd user manager PATH) lack /usr/local/cuda*/bin
  if ! command -v nvcc >/dev/null 2>&1; then
    CUDA_BIN="$( (ls -d /usr/local/cuda/bin /usr/local/cuda-*/bin 2>/dev/null || true) | sort -V | tail -1)"   # under pipefail a missing path must not end the script
    [ -n "$CUDA_BIN" ] && [ -x "$CUDA_BIN/nvcc" ] && export PATH="$CUDA_BIN:$PATH" && say install_pc.cuda_path_added path="$CUDA_BIN"
  fi
fi
if [ "$PLAN" = 1 ]; then
  msg install_pc.plan venv="$VENV" app="${APP:-$(msg install_pc.plan_none)}" app_dir="$APP_DIR" service="$([ "$SKIP_SERVICE" = 1 ] && msg install_pc.plan_skipped || echo "efantas-ops:$PORT $([ "$NO_EDGE" = 1 ] && echo '(--no-edge)' || echo "--jetson $JETSON")")" llm="$([ -n "$LLM_URL$LLM_KEY" ] && msg install_pc.plan_llm_args || ([ -f "$REPO/.env" ] && msg install_pc.plan_llm_env || msg install_pc.plan_none))" local_llm="${LOCAL_LLM:-$(msg install_pc.plan_none)}"
  exit 0
fi

# ── ① Python environment ──────────────────────────────────────────────────────
if [ -x "$VENV/bin/python" ]; then
  say install_pc.venv_reused venv="$VENV" version="$("$VENV/bin/python" --version 2>&1)"
elif command -v uv >/dev/null 2>&1; then
  say install_pc.venv_uv venv="$VENV"; uv venv --python 3.12 "$VENV" >/dev/null
else
  say install_pc.venv_create venv="$VENV"
  if ! python3 -m venv "$VENV" >/dev/null 2>&1; then
    rm -rf "$VENV"
    say install_pc.venv_failed
    echo "    sudo apt install -y python3-venv python3-pip"
    msg install_pc.venv_or_uv; exit 1
  fi
fi
PY="$VENV/bin/python"

# The server's own language — its records, logs and MCP answers (deploy/pc_tools/tasks/i18n.py _default_language), kept in the data root
# once the checks above and the Python environment have passed (a run that stops at a prerequisite leaves nothing; ② seeds the cards in it):
# the language chosen with --language or by the caller (EFANTAS_SAY_LANG — the install manager); without a choice, when this script sets up
# the service on a new data root (no kept language, no records), the language of these messages — so the service does not take another
# locale from the service manager. Otherwise the server keeps the language of its first start (an older data root with records stays Korean).
DATA_ROOT="${EFANTAS_HOME:-$HOME/efantas_events}"
KEEP_LANG="$LANG_CHOSEN"
if [ -z "$KEEP_LANG" ] && [ "$SKIP_SERVICE" = 0 ] && [ ! -e "$DATA_ROOT/server_language.json" ] && [ ! -d "$DATA_ROOT/v1" ] && [ ! -d "$DATA_ROOT/ops" ]; then
  KEEP_LANG="$EFANTAS_SAY_LANG"
fi
if [ -n "$KEEP_LANG" ] && [ ! -d "$DATA_ROOT/server_language.json" ]; then
  mkdir -p "$DATA_ROOT" && printf '{"language": "%s"}\n' "$KEEP_LANG" > "$DATA_ROOT/server_language.json.tmp" \
    && mv -f "$DATA_ROOT/server_language.json.tmp" "$DATA_ROOT/server_language.json"
fi

# ── ② server dependencies ─────────────────────────────────────────────────────
say install_pc.deps_install
if command -v uv >/dev/null 2>&1; then
  uv pip install --python "$PY" -r "$REPO/deploy/requirements-pc.txt"
else
  "$PY" -m pip install --upgrade pip >/dev/null
  "$PY" -m pip install -r "$REPO/deploy/requirements-pc.txt"
fi
"$PY" - "$REPO/deploy/pc_tools" <<'EOF' || { say install_pc.deps_import_failed; exit 1; }
import fastapi, uvicorn, torch, transformers, onnx, onnxruntime, mcp, cv2, numpy, huggingface_hub, PIL, requests, onnxconverter_common
import os, sys; sys.path.insert(0, sys.argv[1]); from tasks import i18n
L = os.environ.get("EFANTAS_SAY_LANG")                         # the scripts' language (picked above), not the server's
print("[install_pc] " + i18n.t("install_pc.deps_ok", lang=L, python=str(sys.version.split()[0]), torch=str(torch.__version__),
                               cuda=i18n.t("install_pc.deps_cuda_yes", lang=L) if torch.cuda.is_available() else i18n.t("install_pc.deps_cuda_no", lang=L),
                               transformers=str(transformers.__version__)))
EOF
# analyzers for the request-sentence modifier check (English · Chinese · Russian · Japanese, about 640MB installed) — installation continues even if this fails (requests in that language just skip that check).
# two steps: ① spaCy · English · Chinese · Japanese (requirements-pc-lang.txt) ② the Russian model **without dependencies** (requirements-pc-lang-nodeps.txt).
# installing ② without --no-deps pulls in the lemma dictionary (pymorphy3-dicts-ru — its data is CC BY-SA 3.0). To skip: EFANTAS_SKIP_LANG=1
if [ "${EFANTAS_SKIP_LANG:-0}" != 1 ]; then
  say install_pc.lang_install
  if command -v uv >/dev/null 2>&1; then PIPI=(uv pip install --python "$PY"); PIPU="uv pip uninstall --python $PY"; else PIPI=("$PY" -m pip install); PIPU="$PY -m pip uninstall -y"; fi
  retry="$(msg install_pc.lang_retry pip="${PIPI[*]}")"
  if "${PIPI[@]}" -r "$REPO/deploy/requirements-pc-lang.txt"; then
    "${PIPI[@]}" --no-deps -r "$REPO/deploy/requirements-pc-lang-nodeps.txt" \
      || todo+=("$(msg install_pc.todo_lang_ru retry="$retry")")
  else
    todo+=("$(msg install_pc.todo_lang retry="$retry")")
  fi
  # guard: report if the Russian lemma dictionary is installed (this project does not use it — someone installed without --no-deps)
  "$PY" -c "import importlib.metadata as m; m.version('pymorphy3-dicts-ru')" >/dev/null 2>&1 \
    && todo+=("$(msg install_pc.todo_pymorphy uninstall="$PIPU")")
fi
# plate reading (OCR) for the common task API: rapidocr without dependencies + 2 models (SHA-256 checked) — installation continues even if this fails (only plate plans become needs_setup)
say install_pc.ocr_prepare
bash "$REPO/deploy/pc_tools/install_ocr.sh" --python "$PY" || todo+=("$(msg install_pc.todo_ocr python="$PY")")
if [ "$LOCAL" = 1 ]; then
  say install_pc.local_deps_install
  if command -v uv >/dev/null 2>&1; then uv pip install --python "$PY" -r "$REPO/deploy/requirements-pc-local.txt"
  else "$PY" -m pip install -r "$REPO/deploy/requirements-pc-local.txt"; fi || {
    say install_pc.local_deps_failed; exit 1; }
  # the check runs in **the same environment as the service** — so it cannot pass thanks to the caller's LD_LIBRARY_PATH and then fail in the service
  env -u LD_LIBRARY_PATH -u PYTHONPATH "$PY" - "$REPO/deploy/pc_tools" <<'EOF' || { say install_pc.trt_import_failed; exit 1; }
import tensorrt as trt, pycuda.driver as cuda; cuda.init()
import os, sys; sys.path.insert(0, sys.argv[1]); from tasks import i18n
L = os.environ.get("EFANTAS_SAY_LANG")                         # the scripts' language (picked above), not the server's
print("[install_pc] " + i18n.t("install_pc.local_runtime_ok", lang=L, tensorrt=str(trt.__version__), gpu=str(cuda.Device(0).name())))
EOF
  mkdir -p "$RUNTIME_DIR"
  cp "$REPO"/deploy/jetson_active/*.py "$REPO"/deploy/jetson_active/start_llm_server.sh "$REPO"/deploy/jetson_active/texts.sh "$RUNTIME_DIR/"   # flat runner deploy — the same shape as jetson_alpha on the Jetson
  mkdir -p "$RUNTIME_DIR/lang" && cp "$REPO"/deploy/jetson_active/lang/*.json "$RUNTIME_DIR/lang/"                # the runner's sentences (texts.py · texts.sh)
  # the language the runner speaks: the server's (its model still reads Korean — texts.p). The server tells it again at each start (orchestrator)
  WHICH_LANG='import sys; sys.path.insert(0, sys.argv[1]); from tasks import i18n; print(i18n.DEFAULT)'
  if [ -n "$KEEP_LANG" ]; then
    DEVICE_LANG="$KEEP_LANG"                      # the language the server keeps (server_language.json, above)
  elif [ "$SKIP_SERVICE" = 0 ]; then              # what the service will settle on: it does not get this shell's EFANTAS_LANG
    DEVICE_LANG=$(env -u PYTHONPATH -u EFANTAS_LANG EFANTAS_HOME="$DATA_ROOT" "$PY" -c "$WHICH_LANG" "$REPO/deploy/pc_tools" 2>/dev/null) || DEVICE_LANG=ko
  else                                            # a server started by hand, from a shell like this one
    DEVICE_LANG=$(env -u PYTHONPATH EFANTAS_HOME="$DATA_ROOT" "$PY" -c "$WHICH_LANG" "$REPO/deploy/pc_tools" 2>/dev/null) || DEVICE_LANG=ko
  fi
  case "$DEVICE_LANG" in ko|en) ;; *) DEVICE_LANG=ko;; esac
  DL="$RUNTIME_DIR/lang/device-language"         # written to a file of its own beside it and moved into place (a reader never sees half a word),
  T=$(mktemp "$RUNTIME_DIR/lang/.device-language.XXXXXX" 2>/dev/null) && printf '%s\n' "$DEVICE_LANG" > "$T" && chmod 644 "$T" && mv -fT "$T" "$DL" 2>/dev/null \
    || { rm -f "${T:-}"; [ -f "$DL" ] && printf '%s\n' "$DEVICE_LANG" > "$DL"; } 2>/dev/null || true   # else in place; the server tells it again at each start
  mkdir -p "$RUNTIME_DIR/fixtures/ko" && cp "$REPO"/deploy/jetson_active/fixtures/ko/*.json "$RUNTIME_DIR/fixtures/ko/"   # the Korean inputs of the modules' self tests
  mkdir -p "$RUNTIME_DIR/ops" && cp "$REPO"/deploy/jetson_active/ops/*.sh "$RUNTIME_DIR/ops/"                # camera node (stream_camera.sh) etc.
  [ -f "$REPO/deploy/pc_tools/assets/ref_street.jpg" ] && cp "$REPO/deploy/pc_tools/assets/ref_street.jpg" "$RUNTIME_DIR/"
  say install_pc.runner_copied dir="$RUNTIME_DIR" count="$(ls "$RUNTIME_DIR"/*.py | wc -l)"
  # edge sLLM (llama-server): if present, the model can be swapped by deploying the edge_llm layer. If absent, only the edge sentences are missing (server reports use the external LLM)
  LS="${EFANTAS_LLAMA_SERVER:-}"
  for c in "$HOME/.efantas/llama.cpp/bin/llama-server" "$HOME/llama.cpp/build/bin/llama-server" "$HOME/Jetson_workspace/sLLM/llama.cpp/build/bin/llama-server"; do
    [ -z "$LS" ] && [ -x "$c" ] && LS="$c"; done
  [ -z "$LS" ] && LS="$(command -v llama-server 2>/dev/null || true)"
  HELPER_LS="$(ls -d "$HOME"/.efantas/llama.cpp/*/llama-server 2>/dev/null | sort -V | tail -1 || true)"    # the runtime the local LLM helper (--local-llm) downloaded
  if [ -n "$LS" ]; then say install_pc.llama_server path="$LS"; export EFANTAS_LLAMA_SERVER="$LS"
  elif [ -n "$HELPER_LS" ]; then say install_pc.llama_server_helper path="$HELPER_LS"
  elif [ -z "$LOCAL_LLM" ]; then todo+=("$(msg install_pc.todo_no_edge_llm)"); fi
  export EFANTAS_DEVICE="${EFANTAS_DEVICE:-pc-local}" EFANTAS_RUNTIME_DIR="$RUNTIME_DIR"
fi

# default model cards: registers only the missing ones among the public model cards shipped with the repository (deploy/pc_tools/catalog/cards) — cards only (weights are downloaded at deploy time)
"$PY" "$REPO/deploy/pc_tools/model_registry.py" seed | sed 's/^/[install_pc] /' || todo+=("$(msg install_pc.todo_seed python="$PY")")

# face blurring (on by default): only the face detection model (YuNet, MIT, about 0.2MB) is downloaded at a pinned revision and its hash checked — without it, images that must be blurred are not shown or sent (the original is not substituted).
# the face feature model for person identification is not downloaded (it is downloaded in the app when that feature is turned on)
(cd "$REPO/deploy/pc_tools" && "$PY" -c 'import os; from tasks import identity as i, i18n; L = os.environ.get("EFANTAS_SAY_LANG"); s = i.install_models(only=("detector",)); print("[install_pc] " + i18n.t("install_pc.face_model", lang=L, state=i18n.t("install_pc.face_model_ready", lang=L) if s["detector"]["verified"] else i18n.t("install_pc.face_model_unverified", lang=L)))') \
  || todo+=("$(msg install_pc.todo_face_model)")

# ── ③ LLM settings (.env) ─────────────────────────────────────────────────────
ENVF="$REPO/.env"
# provider: with --llm-provider gemini|anthropic|openai, writes that provider's variable and sets LLM_PROVIDER (the same names as the server's config.PROVIDERS)
case "${LLM_PROVIDER,,}" in
  gemini|google) PV=(LLM_PROVIDER=gemini "GEMINI_API_URL=$LLM_URL" "GEMINI_MODEL=$LLM_MODEL" "GEMINI_API_KEY=$LLM_KEY");;
  anthropic|claude) PV=(LLM_PROVIDER=anthropic "ANTHROPIC_API_URL=$LLM_URL" "ANTHROPIC_MODEL=$LLM_MODEL" "ANTHROPIC_API_KEY=$LLM_KEY");;
  ""|openai) PV=("LLM_API_URL=$LLM_URL" "LLM_API_MODEL=$LLM_MODEL" "LLM_API_KEY=$LLM_KEY")   # set -e: use if so a failing exit code of a command substitution does not stop it
             if [ -n "$LLM_PROVIDER" ]; then PV=(LLM_PROVIDER=openai "${PV[@]}"); fi;;
  *) say install_pc.bad_provider; exit 2;;
esac
if [ -n "$LLM_URL$LLM_MODEL$LLM_KEY" ]; then
  touch "$ENVF"; chmod 600 "$ENVF"
  for kv in "${PV[@]}"; do
    k="${kv%%=*}"; v="${kv#*=}"; [ -n "$v" ] || continue
    if grep -q "^$k=" "$ENVF"; then sed -i "s|^$k=.*|$k=$v|" "$ENVF"; else echo "$k=$v" >> "$ENVF"; fi
  done
  say install_pc.env_updated keys="$(grep -oE '^(LLM_[A-Z_]*|GEMINI_[A-Z_]*|ANTHROPIC_[A-Z_]*)' "$ENVF" | tr '\n' ' ')"
elif [ -f "$ENVF" ] && grep -qE "^(LLM_API_KEY|OPENAI_API_KEY|OPENAPI_KEY|GEMINI_API_KEY|GEMINIAPI_KEY|ANTHROPIC_API_KEY|CLAUDEAPI_KEY)=" "$ENVF"; then
  say install_pc.env_kept
elif [ -z "$LOCAL_LLM" ]; then
  REC="$("$PY" "$REPO/deploy/pc_tools/local_llm.py" recommend --short 2>/dev/null || true)"
  todo+=("$(msg install_pc.todo_no_llm recommended="${REC:+$(msg install_pc.todo_no_llm_recommended model="$REC")}" env_file="$ENVF")")
fi

# ── ④ desktop app ─────────────────────────────────────────────────────────────
if [ -n "$APP" ]; then
  src=""
  if [ -f "$APP" ] && [[ "$APP" == *.tar.gz ]]; then
    tmp="$(mktemp -d)"; tar -xzf "$APP" -C "$tmp"
    src="$(find "$tmp" -maxdepth 4 -type f -name EfantasDesktop -perm -u+x | head -1 | xargs -r dirname)"
  elif [ -x "$APP/EfantasDesktop" ]; then src="$APP"
  elif [ -x "$APP/dist/EfantasDesktop/EfantasDesktop" ]; then src="$APP/dist/EfantasDesktop"
  fi
  [ -n "$src" ] || { say install_pc.app_not_found app="$APP"; exit 1; }
  mkdir -p "$(dirname "$APP_DIR")"; rm -rf "$APP_DIR"; cp -a "$src" "$APP_DIR"
  mkdir -p "$HOME/.local/share/applications"
  # the icon·window class are set by the app bundle: if an icon PNG exists, Icon=; window class DesktopPreview links the menu entry and the window
  ICON_LINE=""; [ -f "$APP_DIR/_internal/desktop-ui/assets/app-icon.png" ] && ICON_LINE="Icon=$APP_DIR/_internal/desktop-ui/assets/app-icon.png"
  cat > "$HOME/.local/share/applications/efantas-desktop.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Efantas Desktop
Comment=$(msg install_pc.desktop_comment port="$PORT")
Exec=$APP_DIR/EfantasDesktop
Path=$APP_DIR
Terminal=false
Categories=Utility;
StartupWMClass=DesktopPreview
${ICON_LINE}
EOF
  command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
  say install_pc.app_installed dir="$APP_DIR" size="$(du -sh "$APP_DIR" | cut -f1)"
else
  todo+=("$(msg install_pc.todo_no_app)")
fi

# ── ⑤ operations server service ───────────────────────────────────────────────
if [ "$SKIP_SERVICE" = 1 ]; then
  say install_pc.service_skipped command="$([ "$LOCAL" = 1 ] && echo "EFANTAS_DEVICE=pc-local EFANTAS_RUNTIME_DIR=$RUNTIME_DIR ")$PY -u deploy/ops_web/server.py --port $PORT $([ "$NO_EDGE" = 1 ] && echo --no-edge || echo "--jetson ${JETSON:-user@ip}")"
else
  args=(--port "$PORT")
  [ "$NO_EDGE" = 1 ] && args+=(--no-edge) || args+=(--jetson "$JETSON")
  [ -n "$PC_IP" ] && args+=(--pc-ip "$PC_IP")
  EFANTAS_PY="$PY" bash "$REPO/deploy/pc_tools/install_ops_service.sh" "${args[@]}"
fi

# ── ⑥ local LLM (optional) ────────────────────────────────────────────────────
if [ -n "$LOCAL_LLM" ]; then
  "$PY" "$REPO/deploy/pc_tools/local_llm.py" list || true
  if [ "$NO_EDGE" = 1 ]; then
    todo+=("$(msg install_pc.todo_sample_no_llm)")
  elif [ "$SKIP_SERVICE" = 1 ]; then                        # without the server: the same helper directly (applied too in PC local mode, download only in remote device mode)
    say install_pc.llm_install_cli model="$LOCAL_LLM"
    "$PY" "$REPO/deploy/pc_tools/local_llm.py" install "$LOCAL_LLM" --yes $([ "$LOCAL" = 1 ] || echo --no-apply) \
      || todo+=("$(msg install_pc.todo_llm_cli_failed python="$PY" model="$LOCAL_LLM")")
  else                                                      # through the service's install job — the same progress·verification·rollback as the app
    CID="install_pc_llm_$(date +%s)"
    say install_pc.llm_install_job command_id="$CID" model="$LOCAL_LLM"
    curl -sf -m 10 -X POST "http://127.0.0.1:$PORT/api/llm/local/install" -H 'Content-Type: application/json' \
         -d "{\"model\": \"$LOCAL_LLM\", \"command_id\": \"$CID\"}" >/dev/null \
      || { todo+=("$(msg install_pc.todo_llm_request_failed)"); CID=""; }
    while [ -n "$CID" ]; do
      sleep 5
      ST="$(curl -s -m 5 "http://127.0.0.1:$PORT/api/device/command/$CID" | "$PY" -c 'import json,sys; print(json.load(sys.stdin).get("state",""))' 2>/dev/null || true)"
      curl -s -m 5 "http://127.0.0.1:$PORT/api/device/job" | "$PY" -c '
import json, sys
j = json.load(sys.stdin); p = j["job"].get("progress") or {}; msg = (j.get("lines") or [{}])[-1].get("msg", "")
if p.get("pct") is not None and p["pct"] < 100:
    msg = "%s: %s%% (%s/%sMB, %sMB/s)" % (p.get("label"), p["pct"], p.get("done_mb"), p.get("total_mb"), p.get("rate_mb_s"))
print("[install_pc]   " + str(msg)[:160])' 2>/dev/null || true
      case "$ST" in
        done) say install_pc.llm_install_done; break;;
        failed|rejected|cancelled|unknown) todo+=("$(msg install_pc.todo_llm_state state="$ST" command_id="$CID")"); break;;
      esac
    done
  fi
fi

# ── summary ───────────────────────────────────────────────────────────────────
echo
say install_pc.done venv="$VENV" port="$PORT" app="$([ -n "$APP" ] && echo "$APP_DIR" || msg install_pc.done_no_app)"
if [ "$NO_EDGE" = 0 ] && [ -n "$JETSON" ] && [ "$LOCAL" = 0 ]; then
  msg install_pc.next_device device="$JETSON"
fi
[ "$LOCAL" = 1 ] && msg install_pc.local_device
for t in "${todo[@]:-}"; do [ -n "$t" ] && msg install_pc.todo_line item="$t"; done
exit 0
