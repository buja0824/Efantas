#!/bin/bash
# install_ocr.sh — prepares RapidOCR and the 2 models used for plate reading (the ocr.text block) of the common task API.
#
#   bash deploy/pc_tools/install_ocr.sh --python ~/.efantas/venv/bin/python [--dir ~/.efantas/models/ocr]
#
# - rapidocr is installed **without dependencies**. A plain install pulls in numpy 1.26 → 2.x and opencv-python 5.x separately and changes the server environment.
#   Only what is actually needed is added, with pinned versions (pyclipper·shapely·omegaconf·colorlog·antlr4).
#   Versions are written in requirement files: deploy/requirements-pc-ocr-nodeps.txt (rapidocr) · deploy/requirements-pc-ocr.txt (its dependencies) — the package table of the third-party notices reads the requirement files.
# - Models: PP-OCRv6 multilingual recognition (small) · PP-OCRv5 Korean recognition (mobile). Kept only if they match the SHA-256 published by RapidOCR 3.9.2.
#   The multilingual model is copied if it is inside the package, otherwise downloaded from the default RapidOCR download path (modelscope).
# - Planning · running never download — if this cannot prepare them, plate plans stay needs_setup(ocr_model_missing).
# Exit codes: 0 ready · 1 partial failure (reasons printed) · 2 usage error.
set -uo pipefail
PY=""; DIR="${EFANTAS_OCR_MODELS:-$HOME/.efantas/models/ocr}"
SAY_PY="$(dirname "$(readlink -f "${BASH_SOURCE[0]:-$0}")")/say.py"
# The scripts speak the system language: Korean for a Korean locale, English otherwise.
# A caller that already chose (the install manager, install_pc.sh) passes it in EFANTAS_SAY_LANG; say.py reads the same variable.
case "${EFANTAS_SAY_LANG:-}" in ko|en) ;; *) case "${LC_ALL:-${LC_MESSAGES:-${LANG:-}}}" in ko|ko_*|ko.*|ko@*|korean|korean.*) EFANTAS_SAY_LANG=ko;; *) EFANTAS_SAY_LANG=en;; esac;; esac
export EFANTAS_SAY_LANG
SAY_LANG="$(dirname "$SAY_PY")/i18n/$EFANTAS_SAY_LANG.json"   # the language file msg_text reads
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
# so the system python3 runs it (or the --python given). With neither, msg_text; without the files either, the id and the values. say: the same with the [install_ocr] prefix.
msg() {
  local py
  if [ -f "$SAY_PY" ]; then
    for py in python3 "$PY"; do
      [ -n "$py" ] && command -v "$py" >/dev/null 2>&1 && "$py" "$SAY_PY" "$@" && return 0
    done
  fi
  msg_text "$@" || printf '%s\n' "$*"
}
say() { printf '%s' '[install_ocr] '; msg "$@"; }
while [ $# -gt 0 ]; do
  case "$1" in
    --python) PY="$2"; shift 2;;
    --dir) DIR="$2"; shift 2;;
    -h|--help) sed -n 2,12p "$0"; exit 0;;
    *) msg install_ocr.unknown_arg arg="$1" >&2; exit 2;;
  esac
done
[ -x "$PY" ] || { msg install_ocr.need_python >&2; exit 2; }
BASE="https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.9.2/onnx"
SELF="$(readlink -f "${BASH_SOURCE[0]:-$0}")"                       # looks at where the script really is, even when called via a symbolic link
REQ_DIR="$(cd "$(dirname "$SELF")/.." && pwd)"                      # deploy/ — where the requirement files are
REQ_PKG="$REQ_DIR/requirements-pc-ocr-nodeps.txt"; REQ_DEPS="$REQ_DIR/requirements-pc-ocr.txt"
[ -f "$REQ_PKG" ] && [ -f "$REQ_DEPS" ] || { msg install_ocr.no_requirements package_file="$REQ_PKG" deps_file="$REQ_DEPS" >&2; exit 2; }
fail=0

if command -v uv >/dev/null 2>&1; then
  uv pip install -q --python "$PY" --no-deps -r "$REQ_PKG" && uv pip install -q --python "$PY" -r "$REQ_DEPS" || fail=1
else
  "$PY" -m pip install -q --no-deps -r "$REQ_PKG" && "$PY" -m pip install -q -r "$REQ_DEPS" || fail=1
fi
[ "$fail" = 0 ] || say install_ocr.pip_failed version="$("$PY" -c 'import platform; print(platform.python_version())' 2>/dev/null)"
"$PY" -c "import rapidocr, numpy; print(f'[install_ocr] rapidocr {rapidocr.__version__ if hasattr(rapidocr, \"__version__\") else \"3.9.2\"} · numpy {numpy.__version__}')" || fail=1

mkdir -p "$DIR"
PKG_MODELS="$("$PY" -c "import os, rapidocr; print(os.path.join(os.path.dirname(rapidocr.__file__), 'models'))" 2>/dev/null || true)"
ok_sha() { [ -f "$1" ] && echo "$2  $1" | sha256sum -c --status; }
fetch() {   # file SHA-256 subpath
  local f="$1" sha="$2" sub="$3"
  ok_sha "$DIR/$f" "$sha" && { say install_ocr.present file="$f"; return 0; }
  if [ -n "$PKG_MODELS" ] && ok_sha "$PKG_MODELS/$f" "$sha"; then cp "$PKG_MODELS/$f" "$DIR/$f" && say install_ocr.copied file="$f" && return 0; fi
  curl -fsSL --retry 2 -o "$DIR/$f.part" "$BASE/$sub/$f" && ok_sha "$DIR/$f.part" "$sha" && mv "$DIR/$f.part" "$DIR/$f" \
    && { say install_ocr.downloaded file="$f"; return 0; }
  rm -f "$DIR/$f.part"; say install_ocr.fetch_failed file="$f"; return 1
}
fetch PP-OCRv6_rec_small.onnx 6f327246b50388f3c176ae304bd95767ea6dc0c9ae92153ef8cbe210b3c14884 PP-OCRv6/rec || fail=1
fetch korean_PP-OCRv5_rec_mobile.onnx cd6e2ea50f6943ca7271eb8c56a877a5a90720b7047fe9c41a2e541a25773c9b PP-OCRv5/rec || fail=1
# text line localization · orientation models (for reading text other than plates) — bundled in the rapidocr package. Keeping them here means the same files are used even if the package changes
fetch PP-OCRv6_det_small.onnx 090f04abcd9d9a7498bc4ebf677e4cb9bdce1fe4197ddb7e529f1ef44e1ff94f PP-OCRv6/det || fail=1
fetch ch_ppocr_mobile_v2.0_cls_mobile.onnx e47acedf663230f8863ff1ab0e64dd2d82b838fceb5957146dab185a89d6215c PP-OCRv4/cls || fail=1
[ "$fail" = 0 ] && say install_ocr.ready dir="$DIR" || say install_ocr.partial
exit "$fail"
