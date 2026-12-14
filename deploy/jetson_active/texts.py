"""Sentences of the device code — standard library only.

    import texts
    texts.t("chat.label_local")                          # in the device's language
    texts.t("collect.save_error", kind=kind, error=err)  # {kind} and {error} filled in

The sentences live in lang/<language>.json next to this file: en.json is the source, ko.json the Korean text — what the device
printed originally, byte for byte. LANG is the device's language: on the device, the word in lang/device-language that the PC
writes when it deploys the folder (the PC server's language), Korean without it (no environment variable is read); in the
repository on a PC, where the PC server imports this module, the PC server's language (_language). The shell scripts read the
same files and the same word through texts.sh (msg <id> name=value ...).

What the device's model reads — its prompts and the lines put into them — is in PROMPT_LANG (Korean) whatever the device's
language, through p(): the Korean texts are the ones tuned and measured on the device's 2B model, and the English ones are
unmeasured translations.

    texts.p("prompt.alert")                              # what the device's model reads: Korean

A {name} placeholder is filled in one pass with str() of the value of that name; a placeholder without a value stays as it is
(so the JSON braces of a prompt are safe, and a value is never filled again). Values are formatted by the caller (f"{x:.1f}").
An id missing from the device's language falls back to the source, then to the id itself. The files of the device's language and of
the source are part of the program: when one is missing or broken, the first sentence asked for raises an error that names the file
(a device copied without lang/ would otherwise send ids instead of its prompts). Any other language falls back to the source.

    python3 texts.py --self-test    # the language files agree with each other and with the code that uses them
"""
import json
import re
import sys
from pathlib import Path

SOURCE = "en"
PROMPT_LANG = "ko"              # what the device's model reads (p): the Korean texts are the ones measured on it
DEVICE_LANGUAGE_FILE = "device-language"   # in lang/: the device's language, one word (ko or en) written by the PC that deployed the folder
# the ids whose text the device's model reads — always through p (the self test fails on a texts.t use of one, and compares what the model
# is sent on a device copy in each language)
MODEL_READ = ("prompt.", "position.", "target.", "chat.line_", "chat.tag_", "chat.log_", "chat.no_objects", "chat.no_events",
              "chat.llm_busy_logged", "chat.question", "search.default_scene", "config.default_location", "smoke.sample_query")


def device_language(folder=None) -> str:
    """The language a device copy speaks: the word in lang/device-language — provision_jetson.sh writes the PC server's language there on a
    Jetson, install_pc.sh in the PC's flat runtime — so what the device prints and reports reads in the server's language. Korean when the file
    is missing (a device deployed before it existed) or holds anything else. Read as texts.sh reads it: a regular file only (a FIFO would block
    every import), its first 64 bytes without spaces."""
    path = Path(folder or Path(__file__).resolve().parent / "lang") / DEVICE_LANGUAGE_FILE
    try:
        if not path.is_file():
            return "ko"
        with open(path, "rb") as f:
            word = b"".join(f.read(64).split())
    except OSError:
        return "ko"
    return {b"ko": "ko", b"en": "en"}.get(word, "ko")


def _language() -> str:
    """The language of these sentences in this process.
    - On the device — a copy of this folder without the PC tools beside it (the Jetson's jetson_alpha, the PC's flat runtime) — device_language():
      the language the PC wrote when it deployed the folder, Korean without it.
    - In the repository on a PC, imported by the PC server or its tools (deploy/pc_tools on the import path): the PC server's language
      (tasks.i18n.DEFAULT) — the PC shows these labels, notes and report-key descriptions to its users. Nothing reads EFANTAS_LANG here.
    Either way the device's model reads PROMPT_LANG (p)."""
    pc = Path(__file__).resolve().parent.parent / "pc_tools"
    if not (pc / "tasks" / "i18n.py").is_file() or not any(Path(p or ".").resolve() == pc for p in sys.path if isinstance(p, str)):
        return device_language()
    try:
        from tasks import i18n as pc_i18n                         # standard library only; the PC tools import it the same way
    except Exception:                                             # noqa: BLE001 — anything else of that name: the device's language
        return device_language()
    lang = getattr(pc_i18n, "DEFAULT", "ko")
    return lang if lang in ("ko", "en") else "ko"


LANG = _language()              # the device's language (texts.sh TEXTS_LANG reads the same word); the PC server's in the repository on a PC
DIR = Path(__file__).resolve().parent / "lang"
_PLACEHOLDER = re.compile(r"\{([a-z_][a-z0-9_]*)\}")
_tables: dict = {}


def table(lang: str) -> dict:
    """The sentences of one language. For the device's language, the prompts' language and the source, a missing or broken file raises;
    for any other language it gives {} (the source is used)."""
    if lang not in _tables:
        path = DIR / f"{lang}.json"
        try:
            got = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(got, dict):
                raise ValueError("not a JSON object")
        except (OSError, ValueError) as e:
            if lang in (LANG, PROMPT_LANG, SOURCE):
                raise RuntimeError(f"device language file {path} is missing or broken ({type(e).__name__}: {e}) — copy lang/ "
                                   "with the runner (deploy/pc_tools/provision_jetson.sh does)") from e
            got = {}
        _tables[lang] = got
    return _tables[lang]


def fill(template: str, values: dict) -> str:
    return _PLACEHOLDER.sub(lambda m: str(values[m.group(1)]) if m.group(1) in values else m.group(0), template)


def t_in(lang: str, id: str, /, **values) -> str:
    text = table(lang).get(id)
    if text is None:
        text = table(SOURCE).get(id, id)
    return fill(text, values)


def t(id: str, /, **values) -> str:
    """Sentence id in the device's language."""
    return t_in(LANG, id, **values)


def p(id: str, /, **values) -> str:
    """Sentence id as the device's model reads it (PROMPT_LANG), whatever the device's language: its prompts, and every line put into them."""
    return t_in(PROMPT_LANG, id, **values)


# ──────────────────── self test ────────────────────
# Run in a fresh process on a device copy (argv[1]): what the model is sent — the alert and search report bodies of llm_alert._call_llm, the
# chat assistant's bodies (whole, cut and empty log), llm_smoke's prompt and sample, the module prompts of search_inference when it loads here.
_MODEL_PROBE = r"""
import contextlib, io, json, sys
sys.path.insert(0, sys.argv[1])
import texts
import requests
sent = []
class Recorded(requests.RequestException):
    pass
def record(url, json=None, **kwargs):
    sent.append(json)
    raise Recorded("recorded")
requests.post = record
import config, llm_alert, safety_chat, llm_smoke
out = {"lang": texts.LANG, "smoke": [llm_smoke.SYSTEM, llm_smoke.SAMPLE], "scene_info": config.SCENE_INFO}
try:
    import search_inference as si
    out["search"] = [si.SEARCH_PROMPT, si.SEARCH_PROMPT_DET, si.EDGE_DEFAULT_SCENE, si.TARGET_KO]
    scene = si.EDGE_DEFAULT_SCENE
except ImportError as e:
    out["search"] = "not importable: " + type(e).__name__ + ": " + str(e)[:120]
    scene = texts.p("search.default_scene")
box = lambda x, y: [x, y, x + 20, y + 20]
workers = [{"bbox": box(x, y), "confidence": 0.9} for x in (10, 150, 280) for y in (10, 150, 280)]
unsafe = [{"bbox": box(x, y), "confidence": c, "class_name": "Unsafe_Action"} for x, y, c in ((12, 12, 0.9), (282, 150, 0.8), (150, 282, 0.7))]
search = {"query": "q", "position": llm_alert._frame_position(box(150, 282), 300, 300), "location": scene, "score": 0.91,
          "attributes": {"top_color": {"label": "black", "hit": True, "prob": 0.91}}, "relation": {"type": "near"}}
entries = [
    {"timestamp": "t1", "kind": "activity", "worker_count": 2, "detections": [{"type": "Worker", "confidence": 0.9}], "latency": {"e2e_ms": 120}},
    {"timestamp": "t2", "kind": "activity", "worker_count": 0, "detections": []},
    {"timestamp": "t3", "kind": "alert", "worker_count": 1, "llm": {"severity": "high", "alert_text": "x"},
     "unsafe_events": [{"type": "Unsafe_Action", "position": "p", "confidence": 0.8}], "snapshot": "/a/b.jpg"},
    {"timestamp": "t4", "kind": "alert", "worker_count": 1, "llm": None, "skip_reason": "llm_busy"},
    {"timestamp": "t5", "kind": "alert", "worker_count": 1},
]
with contextlib.redirect_stdout(io.StringIO()):
    llm_alert._call_llm(llm_alert.build_payload(unsafe, workers, 300, 300, config.SCENE_INFO))
    llm_alert._call_llm(search, "S")
    llm_alert._call_llm(dict(search, location="dock"), "S")
    for budget in (100000, 150):
        safety_chat.ask_stream(safety_chat._build_context(entries, budget), "Q", safety_chat.LOCAL_BACKEND)
    safety_chat.ask_stream(safety_chat._build_context([], 100), "Q", safety_chat.LOCAL_BACKEND)
out["sent"] = sent
print(json.dumps(out, ensure_ascii=False, sort_keys=True, default=str))
"""
_PY_USE = re.compile(r"""\btexts\.([tp])\(\s*f?["']([a-z0-9_.{}]+)["']""")      # an f-string id is a pattern: {name} stands for a word
_LANG_READ = re.compile(r"""\btexts\.LANG\b(?!\s*=(?!=))""")
_SH_USE = re.compile(r"""\bmsg\s+([a-z][a-z0-9_.]+)""")


def self_test() -> int:
    global DIR, LANG
    here = Path(__file__).resolve().parent
    ok = True

    def chk(name, cond, detail=""):
        nonlocal ok
        ok &= bool(cond)
        print(f"  {'ok  ' if cond else 'FAIL'} {name}" + (f": {detail}" if detail and not cond else ""))

    en, ko = table("en"), table("ko")
    chk("language files load", en and ko)
    chk("same ids in en and ko", set(en) == set(ko), sorted(set(en) ^ set(ko))[:8])
    bad = [k for k in en if k in ko and set(_PLACEHOLDER.findall(en[k])) != set(_PLACEHOLDER.findall(ko[k]))]
    chk("same placeholders in en and ko", not bad, bad[:8])
    py_ids, sh_ids, uses, lang_reads = set(), set(), set(), []
    for f in sorted(here.glob("*.py")):
        text = f.read_text(encoding="utf-8")
        for kind, used in _PY_USE.findall(text):
            if "{" in used:                                       # texts.p(f"position.{col}_{row}"): every id of that shape
                shape = re.compile(re.sub(r"\\\{[^}]*\\\}", "[a-z0-9_]+", re.escape(used)))
                uses |= {(kind, i) for i in en if shape.fullmatch(i)} or {(kind, used)}
            else:
                uses.add((kind, used))
        if f.name != "texts.py":
            lang_reads += [f.name for _ in _LANG_READ.finditer(text)]
    py_ids = {i for _, i in uses}
    # a text the model reads, in the device's language, would reach the model untested in English
    wrong = sorted(i for k, i in uses if k == "t" and i.startswith(MODEL_READ))
    chk("what the model reads is read through p", not wrong, wrong)
    chk("the model's texts are all named in MODEL_READ", not sorted(i for k, i in uses if k == "p" and not i.startswith(MODEL_READ)),
        sorted(i for k, i in uses if k == "p" and not i.startswith(MODEL_READ)))
    chk("the device modules ask PROMPT_LANG, not LANG, for the model's words", not lang_reads, lang_reads)
    for f in sorted(list(here.glob("*.sh")) + list(here.glob("ops/*.sh"))):
        if f.name != "texts.sh":
            sh_ids |= set(_SH_USE.findall(f.read_text(encoding="utf-8")))
    py_ids |= {f"position.{c}_{r}" for c in ("left", "center", "right") for r in ("top", "middle", "bottom")}   # llm_alert builds these ids
    missing = sorted(i for i in py_ids | sh_ids if i not in en)
    chk("every id the code uses is in the files", not missing, missing[:8])
    # the shell reads a sentence by grep: one line '  "id": "text",' and prints the text between the quotes as it is written, so the
    # written line itself has no backslash (no escape of any kind: \n, \u…, \", \/) and the text no quote
    lines = {lang: (DIR / f"{lang}.json").read_text(encoding="utf-8").splitlines() for lang in ("en", "ko")}
    def plain(ls, i):
        raw = [ln for ln in ls if ln.startswith(f'  "{i}": "')]
        return len(raw) == 1 and "\\" not in raw[0] and raw[0].rstrip().rstrip(",").endswith('"') and raw[0].count('"') == 4
    bad = [f"{lang}:{i}" for lang, ls in lines.items() for i in sh_ids if not plain(ls, i)]
    chk("shell sentences are plain one-line strings", not bad, bad[:8])
    chk("an escape in a shell line is caught", not plain(['  "a.b": "x\\ny",'], "a.b") and not plain(['  "a.b": "\\u00e9",'], "a.b") and plain(['  "a.b": "x y",'], "a.b"))
    # texts.sh reads the device's language from the same file the same way: run it on a copy with each kind of word
    import os, shutil, subprocess, tempfile
    said = sorted(i for i in sh_ids if i in en and en[i] != ko.get(i))
    bash = shutil.which("bash")
    chk("a shell sentence that differs between en and ko", said and bash, "no bash" if not bash else "none")
    if said and bash:
        seen = []
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "lang").mkdir()
            for lang in ("en", "ko"):
                shutil.copy(DIR / f"{lang}.json", Path(td) / "lang" / f"{lang}.json")
            shutil.copy(here / "texts.sh", Path(td) / "texts.sh")
            word_file = Path(td) / "lang" / DEVICE_LANGUAGE_FILE
            cases = [(b"en\n", "en"), (b"ko\n", "ko"), (b" en \r\n", "en"), (b"e n\n", "en"), (b"fr\n", "ko"), (b"english\n", "ko"),
                     (b"en\x00\n", "ko"), (b"\x00en", "ko"), (b"", "ko"), (None, "ko")] + ([("fifo", "ko")] if hasattr(os, "mkfifo") else [])
            for word, want in cases:
                word_file.unlink(missing_ok=True)
                if word == "fifo":
                    os.mkfifo(word_file)                          # read as missing, never opened (it would block)
                elif word is not None:
                    word_file.write_bytes(word)
                out = subprocess.run(["bash", "-c", '. "$1/texts.sh"; printf "%s|" "$TEXTS_LANG"; msg "$2"', "_", td, said[0]],
                                     capture_output=True, text=True, timeout=30).stdout
                seen.append((word, out, device_language(Path(td) / "lang"), want))
        expect = {"en": en[said[0]], "ko": ko[said[0]]}
        chk("texts.sh and texts.py read lang/device-language alike", all(o == f"{w}|{expect[w]}\n" and py == w for _, o, py, w in seen), seen)
    # what the device's model is sent is the same whatever the device speaks: a device copy (no PC tools beside it) with each word, each in a
    # fresh process — the modules read their prompts when they load — with the model's endpoint replaced by a recorder
    with tempfile.TemporaryDirectory() as td:
        copy = Path(td) / "device"
        (copy / "lang").mkdir(parents=True)
        for f in here.glob("*.py"):
            shutil.copy(f, copy / f.name)
        for f in DIR.glob("*.json"):
            shutil.copy(f, copy / "lang" / f.name)
        sent = {}
        for word in ("en", "ko", None):
            if word:
                (copy / "lang" / DEVICE_LANGUAGE_FILE).write_text(word + "\n", encoding="ascii")
            else:
                (copy / "lang" / DEVICE_LANGUAGE_FILE).unlink()
            r = subprocess.run([sys.executable, "-c", _MODEL_PROBE, str(copy)], capture_output=True, text=True, timeout=300, cwd=str(copy))
            try:
                sent[word] = json.loads(r.stdout.strip().splitlines()[-1])
            except (ValueError, IndexError):
                sent[word] = {"error": (r.stderr or r.stdout)[-600:]}
        langs = {w: v.get("lang") for w, v in sent.items()}
        chk("a device copy speaks the word in lang/device-language", langs == {"en": "en", "ko": "ko", None: "ko"}, langs)
        same = [{k: v for k, v in got.items() if k != "lang"} for got in sent.values()]
        chk("the model is sent the same in every language (alert, search report, chat, smoke)",
            "error" not in sent["en"] and len(sent["en"].get("sent", [])) == 6 and same[0] == same[1] == same[2],
            sent["en"].get("error") or [k for k in same[0] if not same[0].get(k) == same[1].get(k) == same[2].get(k)])
        if isinstance(sent["en"].get("search"), str):
            print(f"  note: search_inference's module prompts not compared here ({sent['en']['search']}); its ids are checked above")
    keep_lang = LANG
    try:
        for LANG in ("en", "ko"):
            chk(f"the device speaks its language, its model reads Korean ({LANG})",
                t("title.alert") == table(LANG)["title.alert"] and p("prompt.alert") == ko["prompt.alert"] and p("position.left_top") == ko["position.left_top"])
    finally:
        LANG = keep_lang
    chk("fill: one pass, unknown names and JSON braces kept", fill('{a} {b} {"k":1} {a}', {"a": "{b}"}) == '{b} {b} {"k":1} {b}')
    chk("missing id falls back to the id", t("no.such.id", x=1) == "no.such.id")
    import tempfile
    keep_dir, keep_tables = DIR, dict(_tables)
    try:
        with tempfile.TemporaryDirectory() as empty:
            DIR = Path(empty)
            _tables.clear()
            try:
                t("chat.label_local")
                raised = ""
            except RuntimeError as e:
                raised = str(e)
            chk("a missing language file raises, naming the file", f"{LANG}.json" in raised and "lang/" in raised, raised)
            chk("another language without a file falls back", table("xx") == {})
    finally:
        DIR = keep_dir
        _tables.clear(); _tables.update(keep_tables)
    print("self-test", "ok" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    import sys
    raise SystemExit(self_test() if "--self-test" in sys.argv[1:] else 2)
