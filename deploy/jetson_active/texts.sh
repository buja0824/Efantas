# texts.sh — the sentences of the device's shell scripts. Sourced, not run:
#   . "<this folder>/texts.sh"; msg <id> [name=value ...]
# Prints sentence <id> of lang/<TEXTS_LANG>.json with each {name} filled in one pass, as texts.t does in Python (a value is not
# filled again; a placeholder without a value stays as it is). TEXTS_LANG is the device's language, read as texts.py reads it: the
# word in lang/device-language (ko or en) that the PC writes when it deploys the folder — a regular file, its first 64 bytes without
# spaces —, Korean without it or with any other word.
# Pure shell, no Python: the sentences the scripts print are one-line JSON strings without escapes (python3 texts.py --self-test
# keeps them so). An id missing from the device's language falls back to the source (en.json), then to the id and the values as they are.
TEXTS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lang"
TEXTS_LANG=ko
if [ -f "$TEXTS_DIR/device-language" ] && [ -r "$TEXTS_DIR/device-language" ]; then   # a regular file only: a FIFO would block every script
  case "$(head -c 64 "$TEXTS_DIR/device-language" 2>/dev/null | tr '\000' '#' | tr -d '[:space:]')" in en) TEXTS_LANG=en;; ko) TEXTS_LANG=ko;; esac
fi                                                                                       # (a NUL byte counts as a letter, as in texts.py)
msg_text() {
  local file="$1" id="$2" line text out="" name pair val hit; shift 2
  line=$(grep -F -m1 -- "  \"$id\": \"" "$file" 2>/dev/null) || return 1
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
msg() {
  if [ -z "${TEXTS_WARNED:-}" ] && [ ! -r "$TEXTS_DIR/$TEXTS_LANG.json" ]; then   # on stderr, once per shell (the scripts source this file with 2>/dev/null; a $(msg …) runs in its own shell and warns again)
    TEXTS_WARNED=1
    printf 'texts.sh: %s is missing — copy lang/ with the runner (deploy/pc_tools/provision_jetson.sh does); sentences print as ids\n' "$TEXTS_DIR/$TEXTS_LANG.json" >&2
  fi
  msg_text "$TEXTS_DIR/$TEXTS_LANG.json" "$@" || msg_text "$TEXTS_DIR/en.json" "$@" || printf '%s\n' "$*"
}
