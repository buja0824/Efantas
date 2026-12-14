#!/bin/bash
# install_jetson.sh — turns a new Jetson into an Efantas edge node.
#
#   bash ops/install_jetson.sh [--check] [--dir <path>] [--no-watchdog|--force-watchdog] [--with-pip] [--json]
#
# what it does (no sudo — things that need apt are only reported as 'to do')
#   ① readiness check: python3 / tensorrt / pycuda / cv2 / numpy<2 / requests / GStreamer(gi) / disk / RAM / camera / sLLM
#   ② creates the working directories (engines · queries · offline results · snapshots)
#   ③ registers the watchdog (user systemd timer first, otherwise crontab) — "runs as soon as it is powered on"
#   ④ the result as one JSON line on the last line — provision_jetson.sh on the PC side reads it
#
# what it does not do (honest disclosure)
#   - apt installs (need sudo), JetPack install, llama.cpp build / GGUF download: if missing, it only reports 'missing'
#   - model engine builds: done on the PC with `fetch_deploy.py --layer detector|matcher` (the ONNX is on the PC)
#
# safe to run again (idempotent). --check changes nothing and only reports.
set -u

DIR_DEFAULT="$HOME/projects/Efantas/jetson_alpha"
DIR="$DIR_DEFAULT"
CHECK=0; WATCHDOG=1; PIP=0; JSON_ONLY=0; FORCE_WD=0
. "$(dirname "$0")/../texts.sh" 2>/dev/null || msg() { printf '%s\n' "$*"; }   # the sentences (lang/<language>.json); without them the id and the values
while [ $# -gt 0 ]; do
  case "$1" in
    --check) CHECK=1; shift;;
    --dir) DIR="$2"; shift 2;;
    --no-watchdog) WATCHDOG=0; shift;;
    --force-watchdog) FORCE_WD=1; shift;;
    --with-pip) PIP=1; shift;;
    --json) JSON_ONLY=1; shift;;
    -h|--help) sed -n '2,/^[^#]/{/^#/p}' "$0"; exit 0;;   # the comment block at the top
    *) msg shell.unknown_arg arg="$1" >&2; exit 2;;
  esac
done

say() { [ "$JSON_ONLY" = 1 ] || echo "$@"; }
REQ_FAIL=0; OPT_WARN=0
declare -a ROWS=()
# row <key> <state ok|warn|fail> <description>
row() {
  ROWS+=("$(printf '{"item":"%s","status":"%s","detail":"%s"}' "$1" "$2" "$(echo "$3" | sed 's/\\/\\\\/g; s/"/\\"/g')")")
  case "$2" in
    ok)   say "  ok    $1 — $3";;
    warn) say "$(msg install_jetson.row_warn item="$1" detail="$3")"; OPT_WARN=$((OPT_WARN+1));;
    fail) say "$(msg install_jetson.row_fail item="$1" detail="$3")"; REQ_FAIL=$((REQ_FAIL+1));;
  esac
}

say "$(msg install_jetson.title host="$(hostname)" time="$(date '+%F %T')")"
[ "$CHECK" = 1 ] && say "$(msg install_jetson.check_mode)"
say "$(msg install_jetson.target_dir dir="$DIR")"

# ── ① required runtime ──────────────────────────────────────────────────────
PY=$(command -v python3 || true)
if [ -z "$PY" ]; then
  row python3 fail "$(msg install_jetson.no_python)"
else
  row python3 ok "$($PY -V 2>&1) ($PY)"
fi

pyimport() {   # pyimport <key> <module> <version expression or ''> <required|optional> <hint when missing>
  local key="$1" mod="$2" ver="$3" need="$4" hint="$5" out
  out=$($PY - "$mod" "$ver" <<'PYEOF' 2>&1
import importlib, sys
mod, ver = sys.argv[1], sys.argv[2]
try:
    m = importlib.import_module(mod)
except Exception as e:
    print(f"IMPORT_ERR {type(e).__name__}: {e}"); sys.exit(1)
print(eval(ver, {"m": m}) if ver else (getattr(m, "__version__", "") or "ok"))
PYEOF
)
  if [ $? -eq 0 ]; then
    row "$key" ok "$out"
  elif [ "$need" = required ]; then
    row "$key" fail "$out — $hint"
  else
    row "$key" warn "$out — $hint"
  fi
}

if [ -n "$PY" ]; then
  pyimport tensorrt tensorrt 'm.__version__' required "$(msg install_jetson.hint_tensorrt)"
  pyimport pycuda pycuda.driver '"ok"' required "$(msg install_jetson.hint_pycuda)"
  pyimport numpy numpy 'm.__version__' required "pip3 install --user 'numpy<2'"
  pyimport opencv cv2 'm.__version__' required "pip3 install --user opencv-python-headless"
  pyimport requests requests 'm.__version__' required "pip3 install --user requests"
  # the GStreamer Python bindings come only from apt (need sudo) — the video input of the runner uses them
  if $PY -c "import gi; gi.require_version('Gst','1.0'); from gi.repository import Gst; Gst.init(None)" >/dev/null 2>&1; then
    row gstreamer ok "gi + Gst 1.0"
  else
    row gstreamer fail "$(msg install_jetson.no_gstreamer)"
  fi
fi

# numpy 2.x does not work with pycuda (the reason in requirements_jetson.txt)
if [ -n "$PY" ] && $PY -c "import numpy,sys; sys.exit(0 if numpy.__version__.split('.')[0]=='1' else 1)" >/dev/null 2>&1; then
  :
elif [ -n "$PY" ]; then
  row numpy_major fail "$(msg install_jetson.numpy2)"
fi

# ── ② device resources ──────────────────────────────────────────────────────
MEM_MB=$(awk '/MemTotal/{printf "%d", $2/1024}' /proc/meminfo 2>/dev/null || echo 0)
[ "$MEM_MB" -ge 7000 ] && row ram ok "${MEM_MB}MB" || row ram warn "$(msg install_jetson.ram_small mb="${MEM_MB}")"
FREE_MB=$(df -Pm "$HOME" | awk 'NR==2{print $4}')
[ "$FREE_MB" -ge 8000 ] && row disk ok "$(msg install_jetson.disk_free mb="${FREE_MB}")" || row disk warn "$(msg install_jetson.disk_low mb="${FREE_MB}")"
if ls /dev/video* >/dev/null 2>&1; then
  row camera ok "$(ls /dev/video* | tr '\n' ' ')"
else
  row camera warn "$(msg install_jetson.no_camera)"
fi
if [ -r /etc/nv_tegra_release ]; then
  row jetpack ok "$(head -1 /etc/nv_tegra_release)"
else
  row jetpack warn "$(msg install_jetson.no_jetpack)"
fi

# ── ③ directories · files ───────────────────────────────────────────────────
if [ "$CHECK" = 0 ]; then
  mkdir -p "$DIR" "$HOME/safety_snapshots" "$HOME/offline" 2>/dev/null
fi
for d in "$DIR" "$HOME/safety_snapshots" "$HOME/offline"; do
  [ -d "$d" ] || { row "dir:$(basename "$d")" fail "$(msg install_jetson.dir_missing)"; }
done
MISSING=""
for f in search_inference.py config.py model_adapters.py rtdetr_detector.py clip_matcher.py owl_matcher.py \
         owl_detector.py tracker.py relations.py combine_policy.py llm_alert.py device_agent.py \
         verify_engine.py convert_trt_python.py termui.py latency.py collect.py safety_chat.py texts.py texts.sh lang/en.json lang/ko.json; do
  [ -f "$DIR/$f" ] || MISSING="$MISSING $f"; NFILES=$((${NFILES:-0} + 1))
done
if [ -z "$MISSING" ]; then
  row runner_files ok "$(msg install_jetson.runner_files_ok count="$NFILES")"
else
  row runner_files fail "$(msg install_jetson.runner_files_missing files="$MISSING")"
fi
[ -f "$DIR/ref_street.jpg" ] && row ref_image ok "$(msg install_jetson.ref_image_ok)" \
  || row ref_image warn "$(msg install_jetson.ref_image_missing)"
ENG=$(ls "$DIR"/*.engine 2>/dev/null | wc -l)
[ "$ENG" -gt 0 ] && row engines ok "$(msg install_jetson.engines_count count="${ENG}")" \
  || row engines warn "$(msg install_jetson.no_engines)"
[ -f "$DIR/deploy_manifest.json" ] && row manifest ok "$(msg install_jetson.present)" \
  || row manifest warn "$(msg install_jetson.no_manifest)"

# ── ④ Python dependency install (--with-pip, --user without sudo) ──────────
if [ "$PIP" = 1 ] && [ "$CHECK" = 0 ] && [ -f "$DIR/requirements_jetson.txt" ]; then
  say "$(msg install_jetson.pip_title)"
  if $PY -m pip install --user -q -r "$DIR/requirements_jetson.txt" 2>&1 | tail -3; then
    row pip_install ok "$(msg install_jetson.pip_ok)"
  else
    row pip_install warn "$(msg install_jetson.pip_failed)"
  fi
fi

# ── ⑤ watchdog (runs as soon as it is powered on) ───────────────────────────
if [ "$WATCHDOG" = 1 ]; then
  W="$DIR/ops/efantas_watchdog.sh"
  if [ ! -f "$W" ]; then
    row watchdog fail "$(msg install_jetson.no_watchdog)"
  elif [ "$CHECK" = 1 ]; then
    T=0; C=0
    systemctl --user is-active efantas-watchdog.timer >/dev/null 2>&1 && T=1
    crontab -l 2>/dev/null | grep -q efantas_watchdog && C=1
    if [ $((T + C)) -gt 1 ]; then
      row watchdog warn "$(msg install_jetson.watchdog_twice)"
    elif [ "$T" = 1 ]; then
      row watchdog ok "$(msg install_jetson.watchdog_timer_active)"
    elif [ "$C" = 1 ]; then
      row watchdog ok "$(msg install_jetson.watchdog_cron_registered)"
    else
      row watchdog warn "$(msg install_jetson.watchdog_not_registered)"
    fi
  else
    chmod +x "$W" "$DIR/ops/"*.sh 2>/dev/null
    # **if already registered, leave it as is.** With both methods (cron and the systemd timer) set, the watchdog runs twice a minute
    # and tries to start the same runner twice. To switch methods, say so explicitly with --force-watchdog.
    HAVE_TIMER=0; HAVE_CRON=0
    systemctl --user is-active efantas-watchdog.timer >/dev/null 2>&1 && HAVE_TIMER=1
    crontab -l 2>/dev/null | grep -q efantas_watchdog && HAVE_CRON=1
    if [ "$FORCE_WD" = 0 ] && [ $((HAVE_TIMER + HAVE_CRON)) -gt 0 ]; then
      if [ $((HAVE_TIMER + HAVE_CRON)) -gt 1 ]; then
        row watchdog warn "$(msg install_jetson.watchdog_both)"
      else
        row watchdog ok "$(msg install_jetson.watchdog_already how="$([ "$HAVE_TIMER" = 1 ] && msg install_jetson.how_timer || echo 'crontab')")"
      fi
    elif systemctl --user is-system-running >/dev/null 2>&1 && bash "$DIR/ops/install_user_systemd.sh" >/dev/null 2>&1; then
      [ "$HAVE_CRON" = 1 ] && ( (crontab -l 2>/dev/null || true) | grep -v efantas_watchdog || true ) | crontab -   # remove the old registration when switching methods
      row watchdog ok "$(msg install_jetson.watchdog_timer_added)"
    elif bash "$DIR/ops/install_cron.sh" >/dev/null 2>&1; then
      [ "$HAVE_TIMER" = 1 ] && systemctl --user disable --now efantas-watchdog.timer >/dev/null 2>&1
      row watchdog ok "$(msg install_jetson.watchdog_cron_added)"
    else
      row watchdog fail "$(msg install_jetson.watchdog_failed)"
    fi
  fi
fi

# ── ⑥ edge sLLM (optional) ─────────────────────────────────────────────────
LLAMA="$HOME/llama.cpp/build/bin/llama-server"
GGUF=$(ls "$HOME/projects/Efantas/sLLM"/*/*.gguf 2>/dev/null | head -1)
if [ -x "$LLAMA" ] && [ -n "$GGUF" ]; then
  row sllm ok "$(basename "$GGUF")"
elif [ -x "$LLAMA" ]; then
  row sllm warn "$(msg install_jetson.no_gguf dir="$HOME/projects/Efantas/sLLM")"
else
  row sllm warn "$(msg install_jetson.no_llama_server)"
fi

# ── result ──────────────────────────────────────────────────────────────────
READY=$([ "$REQ_FAIL" -eq 0 ] && echo true || echo false)
say ""
say "$(msg install_jetson.result failed="$REQ_FAIL" warnings="$OPT_WARN" state="$([ "$READY" = true ] && msg install_jetson.ready || msg install_jetson.not_ready)")"
if [ "$READY" = true ] && [ "$ENG" -eq 0 ]; then
  say "$(msg install_jetson.next command="python3 deploy/pc_tools/fetch_deploy.py --pick PekingU/rtdetr_r18vd_coco_o365 --layer detector")"
fi
printf '{"ready":%s,"required_failed":%d,"warnings":%d,"dir":"%s","host":"%s","engines":%d,"checks":[%s]}\n' \
  "$READY" "$REQ_FAIL" "$OPT_WARN" "$DIR" "$(hostname)" "$ENG" "$(IFS=,; echo "${ROWS[*]}")"
[ "$READY" = true ] && exit 0 || exit 1
