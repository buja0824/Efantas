#!/bin/bash
# provision_jetson.sh — brings up a new Jetson as an Efantas edge node from the PC.
#
#   bash deploy/pc_tools/provision_jetson.sh --host user@<jetson-ip> [--check] [--with-pip] [--no-watchdog] [--dir <remote path>] [--language ko|en]
#
# What it does
#   ① check ssh key login (stops here if it asks for a password — automated deployment would not work)
#   ② flat runner deploy: sends jetson_active's code·language files (lang/)·self-test inputs (fixtures/ko)·ops·requirements + the real-photo reference for verification (ref_street.jpg)
#      and writes the device's language to lang/device-language: --language, else the running server's (asked at EFANTAS_OPS_URL,
#      by default http://127.0.0.1:8790), else what this PC's settings give. What the device prints and reports reads in it; what its model
#      reads stays Korean. The server tells the device again each time it starts a search there.
#   ③ runs ops/install_jetson.sh on the device (readiness check · directories · watchdog registration)
#   ④ prints a result summary and **the next line to run** (the model deploy command)
#
# What it does not do (honest disclosure)
#   - apt installs needing sudo (GStreamer bindings etc.)·JetPack·llama.cpp builds: a person does these when the device check reports them 'missing'
#   - model engine builds: done after this script with `fetch_deploy.py --layer detector` (because the ONNX·cards are on the PC)
#   - ssh key distribution: `ssh-copy-id` asks for a password, so a person does it first
#
# safe to run again (idempotent). --check only looks at the device state without transferring·changing anything.
set -u
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
SRC="$REPO/deploy/jetson_active"
HOST=""; RDIR="~/projects/Efantas/jetson_alpha"; CHECK=0; EXTRA=""; DLANG=""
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
# msg <id> [name=value ...]: prints one sentence of the translation machinery (deploy/pc_tools/i18n) through say.py (standard library only,
# system python3). Without python3, msg_text; without the files either, the id and the values. Only for lines printed on this PC — the device has no say.py.
msg() {
  [ -f "$SAY_PY" ] && command -v python3 >/dev/null 2>&1 && python3 "$SAY_PY" "$@" && return 0
  msg_text "$@" || printf '%s\n' "$*"
}
while [ $# -gt 0 ]; do
  case "$1" in
    --host) HOST="$2"; shift 2;;
    --dir) RDIR="$2"; shift 2;;
    --check) CHECK=1; shift;;
    --with-pip) EXTRA="$EXTRA --with-pip"; shift;;
    --no-watchdog) EXTRA="$EXTRA --no-watchdog"; shift;;
    --language) DLANG="${2:-}"; case "$DLANG" in ko|en) ;; *) msg provision_jetson.bad_language value="$DLANG" >&2; exit 2;; esac; shift 2;;
    -h|--help) sed -n '2,/^[^#]/{/^#/p}' "$0"; exit 0;;
    *) msg provision_jetson.unknown_arg arg="$1" >&2; exit 2;;
  esac
done
[ -n "$HOST" ] || { msg provision_jetson.need_host >&2; exit 2; }
OPS_URL="${EFANTAS_OPS_URL:-http://127.0.0.1:8790}"
DFROM=chosen
if [ -z "$DLANG" ]; then                                    # the running server's language; without an answer, the one this PC's settings give (tasks.i18n.DEFAULT)
  read -r DLANG DFROM < <(python3 - "$REPO/deploy/pc_tools" "$OPS_URL" 2>/dev/null <<'PY'
import json, signal, sys, urllib.request
def give_up(*_):
    raise TimeoutError
signal.signal(signal.SIGALRM, give_up)
signal.alarm(5)                                             # the whole question: a server that answers a byte at a time still ends here
lang = None
try:
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(sys.argv[2].rstrip("/") + "/api/v1/languages", timeout=2) as r:
        data = json.loads(r.read(1 << 20)).get("data")
    lang = data.get("default") if isinstance(data, dict) else None
except Exception:
    pass
signal.alarm(0)
if lang in ("ko", "en"):
    print(lang, "server")
else:
    sys.path.insert(0, sys.argv[1])
    from tasks import i18n
    print(i18n.DEFAULT, "guessed")
PY
)
  case "$DLANG" in ko|en) ;; *) DLANG=ko; DFROM=fallback;; esac   # no python3, or it failed: neither answer was read
  case "$DFROM" in server|fallback) ;; *) DFROM=guessed;; esac
fi
if [ ! -d "$SRC" ]; then                                    # without the repository there may be no sentence file either: then a fixed English line
  if [ -f "$SAY_LANG" ]; then msg provision_jetson.repo_not_found path="$SRC" >&2; else echo "device code not found: $SRC" >&2; fi
  exit 1
fi

SSH_OPTS=(-o BatchMode=yes -o ConnectTimeout=10 -o StrictHostKeyChecking=accept-new)
run() { ssh -n "${SSH_OPTS[@]}" "$HOST" "$1"; }

msg provision_jetson.ssh_check host="$HOST"
if ! WHO=$(run 'echo $USER@$(hostname)' 2>&1); then
  msg provision_jetson.ssh_failed output="$WHO" >&2
  case "$WHO" in
    *"Permission denied"*|*"publickey"*)
      msg provision_jetson.ssh_key host="$HOST" >&2;;
    *"Connection timed out"*|*"No route to host"*|*"Name or service not known"*|*"Connection refused"*)
      msg provision_jetson.ssh_unreachable >&2;;
    *)
      msg provision_jetson.ssh_other >&2;;
  esac
  exit 1
fi
msg provision_jetson.ssh_ok who="$WHO"

if [ "$CHECK" = 0 ]; then
  msg provision_jetson.deploy host="$HOST" dir="$RDIR"
  run "mkdir -p $RDIR/ops $RDIR/lang $RDIR/fixtures/ko" || { msg provision_jetson.mkdir_failed >&2; exit 1; }
  # the runner is a **flat copy** — on the device, modules in the same folder are imported by top-level names
  scp "${SSH_OPTS[@]}" -q "$SRC"/*.py "$SRC"/*.sh "$SRC"/requirements_jetson.txt "$SRC"/README.md "$HOST:$RDIR/" \
    || { msg provision_jetson.code_failed >&2; exit 1; }
  scp "${SSH_OPTS[@]}" -q "$SRC"/lang/*.json "$HOST:$RDIR/lang/" || { msg provision_jetson.code_failed >&2; exit 1; }   # the sentences of the code (texts.py · texts.sh)
  # the language they speak: written to a file of its own beside it and moved into place (a reader never sees half a word), else a regular file in place
  run "cd $RDIR/lang && "'{ T=$(mktemp .device-language.XXXXXX 2>/dev/null) && printf "%s\n" '"$DLANG"' > "$T" && chmod 644 "$T" && mv -fT "$T" device-language || { rm -f "$T"; [ -f device-language ] && printf "%s\n" '"$DLANG"' > device-language; }; }' \
    || { msg provision_jetson.device_language_failed >&2; exit 1; }
  scp "${SSH_OPTS[@]}" -q "$SRC"/fixtures/ko/*.json "$HOST:$RDIR/fixtures/ko/" || { msg provision_jetson.code_failed >&2; exit 1; }   # the Korean inputs of the modules' self tests
  scp "${SSH_OPTS[@]}" -q "$SRC"/ops/* "$HOST:$RDIR/ops/" || { msg provision_jetson.ops_failed >&2; exit 1; }
  # real-photo reference for verification — verify_engine --smoke and the export determinism comparison use the same image
  [ -f "$REPO/deploy/pc_tools/assets/ref_street.jpg" ] \
    && scp "${SSH_OPTS[@]}" -q "$REPO/deploy/pc_tools/assets/ref_street.jpg" "$HOST:$RDIR/"
  N=$(run "ls $RDIR/*.py $RDIR/ops/* 2>/dev/null | wc -l")
  msg provision_jetson.sent count="${N}"
  case "$DFROM" in
    server) msg provision_jetson.device_language_server lang="$DLANG";;
    guessed) msg provision_jetson.device_language_guessed lang="$DLANG" url="$OPS_URL";;
    fallback) msg provision_jetson.device_language_fallback lang="$DLANG" url="$OPS_URL";;
    *) msg provision_jetson.device_language lang="$DLANG";;
  esac
else
  msg provision_jetson.check_no_send
fi

msg provision_jetson.install_run
if ! run "test -f $RDIR/ops/install_jetson.sh" 2>/dev/null; then
  msg provision_jetson.no_installer dir="$RDIR" >&2
  [ "$CHECK" = 1 ] && msg provision_jetson.not_deployed >&2
  exit 1
fi
OUT=$(run "bash $RDIR/ops/install_jetson.sh --dir $RDIR $([ "$CHECK" = 1 ] && echo --check)$EXTRA" 2>&1)
RC=$?
echo "$OUT" | sed '$d' | sed 's/^/   /'
JSON=$(echo "$OUT" | tail -1)

msg provision_jetson.result
python3 - "$JSON" "$HOST" "$REPO/deploy/pc_tools" <<'PYEOF'
import json, os, sys
sys.path.insert(0, sys.argv[3])
from tasks import i18n
L = os.environ.get("EFANTAS_SAY_LANG")                         # the scripts' language (picked above), not the server's
try:
    r = json.loads(sys.argv[1])
except Exception:
    print(i18n.t("provision_jetson.no_json", lang=L))
    print("     " + (sys.argv[1].strip() or i18n.t("provision_jetson.empty_output", lang=L)))
    raise SystemExit(1)
bad = [c for c in r["checks"] if c["status"] == "fail"]
warn = [c for c in r["checks"] if c["status"] == "warn"]
print(i18n.t("provision_jetson.device_line", lang=L, host=str(r['host']), dir=str(r['dir']), engines=str(r['engines'])))
print(i18n.t("provision_jetson.ready_line", lang=L, ready=i18n.t("provision_jetson.yes", lang=L) if r['ready'] else i18n.t("provision_jetson.no", lang=L),
             required_failed=str(r['required_failed']), warnings=str(r['warnings'])))
for c in bad:
    print(i18n.t("provision_jetson.check_fail", lang=L, item=str(c['item']), detail=str(c['detail'])))
for c in warn:
    print(i18n.t("provision_jetson.check_warn", lang=L, item=str(c['item']), detail=str(c['detail'])))
if r["ready"] and r["engines"] == 0:
    host = sys.argv[2] if len(sys.argv) > 2 else "<user@ip>"
    print(i18n.t("provision_jetson.next", lang=L))
    print(i18n.t("provision_jetson.next_models", lang=L))
    print(f"        python3 deploy/pc_tools/fetch_deploy.py --jetson {host} --pick PekingU/rtdetr_r18vd_coco_o365 --layer detector")
    print(f"        python3 deploy/pc_tools/fetch_deploy.py --jetson {host} --pick flavour/CLIP-ViT-B-16-DataComp.XL-s13B-b90K --layer matcher")
    print(i18n.t("provision_jetson.next_service", lang=L))
    print(f"        bash deploy/pc_tools/install_ops_service.sh --jetson {host}")
raise SystemExit(0 if r["ready"] else 1)
PYEOF
PRC=$?
[ "$RC" -eq 0 ] || true
exit $PRC
