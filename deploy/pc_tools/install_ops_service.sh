#!/bin/bash
# install_ops_service.sh — registers the PC operations web (ops_web/server.py, edge mode) as a systemd **user** service (the production deployment setup).
#
#   bash deploy/pc_tools/install_ops_service.sh [--aux-candidate <candidate_clip.json>] [--source 0] [--port 8790] [--pc-ip <IP>] [--jetson <user@ip>] [--no-edge] [--uninstall]
#   EFANTAS_PY=<python path> sets the Python to run (default: the development conda env). deploy/install_pc.sh calls this with the venv Python.
#   --no-edge : sample mode without a device (screens · API only). For installing on a PC without a device, without --jetson.
#
# What it does
#  - ~/.config/efantas/ops.env      : the environment for the service (the conda env's PATH · LD_LIBRARY_PATH · CUDA_HOME etc.). No secrets go in it.
#  - ~/.config/systemd/user/efantas-ops.service : Restart=always. Logs: `journalctl --user -u efantas-ops -f`.
#  - loginctl enable-linger         : keeps the service alive after logout/reboot (a polkit prompt may appear).
#  - if a hand-started server holds the same port, it is taken down first (fuser -k). The edge runner is not touched —
#    the runner is started/stopped by the app (or POST /api/search, /api/search/stop), and even when the operations web restarts it restores the state from autostart.json.
#  - no sudo. It is a user service, not a system service.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
PY="${EFANTAS_PY:-$HOME/anaconda3/envs/jetson_orin_1/bin/python}"
AUX="${EFANTAS_AUX_CANDIDATE:-$HOME/efantas_events/datasets/riding/v1/derived/g6/candidate_clip.json}"
SOURCE="0"; PORT="8790"; UNINSTALL=0; NO_EDGE=0; PRINT_UNIT=0
JETSON="${EFANTAS_JETSON:-}"        # the edge device this PC handles. Empty means the server default — a new site given here needs no code change
PC_IP="${EFANTAS_PC_IP:-}"          # the PC address the edge connects to. Empty pins the tailscale ip at install time — if tailscaled is late when the service boots, the server wrongly picks 127.0.0.1
SAY_PY="$REPO/deploy/pc_tools/say.py"
# The scripts speak the system language: Korean for a Korean locale, English otherwise.
# A caller that already chose (the install manager, install_pc.sh) passes it in EFANTAS_SAY_LANG; say.py reads the same variable.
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
# so the system python3 runs it (or the Python this installs the service for). With neither, msg_text; without the files either, the id and the values.
msg() {
  local py
  if [ -f "$SAY_PY" ]; then
    for py in python3 "$PY"; do
      command -v "$py" >/dev/null 2>&1 && "$py" "$SAY_PY" "$@" && return 0
    done
  fi
  msg_text "$@" || printf '%s\n' "$*"
}
while [ $# -gt 0 ]; do
  case "$1" in
    --aux-candidate) AUX="$2"; shift 2;;
    --source) SOURCE="$2"; shift 2;;
    --port) PORT="$2"; shift 2;;
    --pc-ip) PC_IP="$2"; shift 2;;
    --jetson) JETSON="$2"; shift 2;;
    --no-edge) NO_EDGE=1; shift;;
    --print-unit) PRINT_UNIT=1; shift;;                # only prints the unit · env file contents and changes nothing (for installer checks)
    --uninstall) UNINSTALL=1; shift;;
    *) msg install_ops_service.unknown_arg arg="$1"; exit 2;;
  esac
done
UNIT_DIR="$HOME/.config/systemd/user"; ENV_DIR="$HOME/.config/efantas"
UNIT="$UNIT_DIR/efantas-ops.service"; ENVF="$ENV_DIR/ops.env"

if [ "$UNINSTALL" = 1 ]; then
  systemctl --user disable --now efantas-ops.service 2>/dev/null || true
  rm -f "$UNIT"; systemctl --user daemon-reload
  msg install_ops_service.removed unit="$UNIT" env_file="$ENVF"; exit 0
fi

[ -x "$PY" ] || { msg install_ops_service.no_python python="$PY"; exit 1; }
# the auxiliary candidate (riding aux) is optional at the development site — without it, start without it
if [ -f "$AUX" ]; then AUX_ARG=" --aux-candidate $AUX"; else msg install_ops_service.no_aux path="$AUX"; AUX_ARG=""; AUX=""; fi
if [ ! -f "$REPO/deploy/ops_web/server.py" ]; then          # without the repository there may be no sentence file either: then a fixed English line
  if [ -f "$SAY_LANG" ]; then msg install_ops_service.repo_not_found repo="$REPO"; else echo "repository not found: $REPO"; fi
  exit 1
fi
if [ "$NO_EDGE" = 1 ]; then
  EDGE_ARGS=" --no-edge"; [ -z "$PC_IP" ] && PC_IP="127.0.0.1"
  msg install_ops_service.sample_mode
else
  if [ -z "$PC_IP" ] && [ "$JETSON" = "local" ]; then PC_IP="127.0.0.1"; fi
  if [ -z "$PC_IP" ]; then
    PC_IP="$(tailscale ip -4 2>/dev/null | head -1 || true)"
    [ -n "$PC_IP" ] || { msg install_ops_service.no_pc_ip; exit 1; }
  fi
  [ -n "$JETSON" ] || { msg install_ops_service.no_edge_device; exit 1; }
  EDGE_ARGS=" --jetson $JETSON"
  msg install_ops_service.edge_setup pc_ip="$PC_IP" device="$JETSON"
fi
[ "$PRINT_UNIT" = 1 ] || systemctl --user is-system-running >/dev/null 2>&1 || { msg install_ops_service.no_systemd_user; exit 1; }

# carries over only the Python environment's runtime environment (so the service finds the same libraries without activate). No secrets · tokens go in.
if [ "$PRINT_UNIT" = 1 ]; then ENVF="/dev/stdout"; UNIT="/dev/stdout"; else mkdir -p "$ENV_DIR" "$UNIT_DIR"; fi
PY_PREFIX_DIR="$(dirname "$(dirname "$PY")")"
{
  echo "PATH=$PY_PREFIX_DIR/bin:/usr/local/bin:/usr/bin:/bin"
  if [ -f "$PY_PREFIX_DIR/conda-meta/history" ]; then                       # only for a conda env — a venv uses the system libraries as is
    echo "CONDA_PREFIX=$PY_PREFIX_DIR"
    echo "LD_LIBRARY_PATH=$PY_PREFIX_DIR/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
  fi
  [ -n "${CUDA_HOME:-}" ] && echo "CUDA_HOME=$CUDA_HOME"
  echo "PYTHONUNBUFFERED=1"
  [ -n "$AUX" ] && echo "EFANTAS_AUX_CANDIDATE=$AUX"
  [ -n "${EFANTAS_HOME:-}" ] && echo "EFANTAS_HOME=$EFANTAS_HOME"
  [ -n "${EFANTAS_DEVICE:-}" ] && echo "EFANTAS_DEVICE=$EFANTAS_DEVICE"             # PC local runtime: pc-local
  [ -n "${EFANTAS_RUNTIME_DIR:-}" ] && echo "EFANTAS_RUNTIME_DIR=$EFANTAS_RUNTIME_DIR"
  [ -n "${EFANTAS_LLAMA_SERVER:-}" ] && echo "EFANTAS_LLAMA_SERVER=$EFANTAS_LLAMA_SERVER"   # llama-server path for the PC local runtime
} > "$ENVF"; [ "$PRINT_UNIT" = 1 ] || chmod 600 "$ENVF"

cat > "$UNIT" <<EOF
[Unit]
Description=Efantas ops web (edge mode, port $PORT)
After=network-online.target

[Service]
WorkingDirectory=$REPO
EnvironmentFile=%h/.config/efantas/ops.env
ExecStart=$PY -u deploy/ops_web/server.py --source $SOURCE --port $PORT --pc-ip $PC_IP$EDGE_ARGS$AUX_ARG
Restart=always
RestartSec=5
KillSignal=SIGINT
# stopping · restarting the service stops only the server process — the PC local runner · sLLM are left so the search continues, and the restarted server picks them up again
KillMode=process
TimeoutStopSec=20

[Install]
WantedBy=default.target
EOF
[ "$PRINT_UNIT" = 1 ] && exit 0

systemctl --user daemon-reload
# if a hand-started server holds the same port, take it down (the runner stays — the operations web restores the state from autostart.json)
if fuser -s "$PORT/tcp" 2>/dev/null; then
  msg install_ops_service.stop_existing port="$PORT"; fuser -k -TERM "$PORT/tcp" >/dev/null 2>&1 || true
  for _ in 1 2 3 4 5 6 7 8 9 10; do fuser -s "$PORT/tcp" 2>/dev/null || break; sleep 1; done
fi
systemctl --user enable --now efantas-ops.service
loginctl enable-linger "$USER" 2>/dev/null && msg install_ops_service.linger_on || msg install_ops_service.linger_failed user="$USER"
for _ in $(seq 1 30); do
  if curl -sf -m 2 "http://127.0.0.1:$PORT/api/health" >/dev/null 2>&1; then
    msg install_ops_service.started port="$PORT"
    curl -s -m 3 "http://127.0.0.1:$PORT/api/health" | head -c 300; echo; exit 0
  fi; sleep 1
done
msg install_ops_service.no_health; exit 1
