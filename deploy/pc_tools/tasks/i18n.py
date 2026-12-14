"""Multilingual machinery for the sentences the server emits.

- Supported languages: Korean (ko) · English (en) · Japanese (ja) · Simplified Chinese (zh-Hans) · Traditional Chinese (zh-Hant) · French (fr) · Spanish (es) · Russian (ru) · Arabic (ar).
- The request language comes from Accept-Language. If a sentence is missing in that language, it falls back to English, then Korean.
- Three languages have three jobs: SOURCE (English) is the language the sentences are first written in —
  en.json is the source and the other files translate it; DEFAULT is the server's own language — what a request without a language gets,
  and what records · logs · shared state are written in: Korean on a Korean system, English otherwise, or the language chosen at install
  (_default_language); KO (Korean) is the language whose original text is kept byte for byte (its cuts,
  FORMS' ko side, cuts made only in it) — a Korean server writes exactly what it wrote before the server language could change.
- Sentences live in per-language files (deploy/pc_tools/i18n/<language>.json) under ids. Each value is one line of text with {name} placeholders.
- Translations are machine-translated drafts: the file's _meta.translated_by records who translated it and reviewed whether a person checked it, and this is advertised as-is.
- The code does not build sentences but leaves **ids and values** (Msg). What gets stored (plan reasons·result summaries) is ids and values too — rendered in the requested language when read.
- The Korean stays identical, character for character, to the original sentences — the text Korean users see and the existing tests are unchanged. English is written separately in forms safe for numbers · plurals.
- The request language exists only in the context handling the request (not in background threads · work processes). Sentences built there are kept as ids and values and rendered when read.
- Sentences of the device search (the old path) are not moved here; it was decided to support only Korean·English there.

To avoid problems with numbers and particles, **translations** use a shape that puts the name and value side by side, like "People: 11" (plural forms differ by language — 3 in Russian, 6 in Arabic). The Korean is left as it was.
"""
from __future__ import annotations

import contextvars
import json
import os
import re
import tempfile
from collections import Counter
from functools import lru_cache
from pathlib import Path

CATALOG_DIR = Path(__file__).resolve().parent.parent / "i18n"
SOURCE = "en"                                                    # the language sentences are first written in (en.json); the other files translate it
KO = "ko"                                                        # the original language: its text is kept byte for byte (cuts, FORMS' ko side, cuts only in it)
FALLBACK = ("en", "ko")                                          # fallback order when missing
LANGS = {                                                        # language → (its name in English, writing direction); each file names itself in its _meta.name
    "ko": ("Korean", "ltr"), "en": ("English", "ltr"), "ja": ("Japanese", "ltr"), "zh-Hans": ("Simplified Chinese", "ltr"), "zh-Hant": ("Traditional Chinese", "ltr"),
    "fr": ("French", "ltr"), "es": ("Spanish", "ltr"), "ru": ("Russian", "ltr"), "ar": ("Arabic", "rtl"),
}
_HANT_REGIONS = {"tw", "hk", "mo"}
_PLACE = re.compile(r"\{([a-z_][a-z0-9_]*)\}")
JOIN, JOIN_FRAME = "text.join", "{first} {rest}"                  # template for joining sentences — it has no words, so even if missing from a language file this default template joins them (to join without a space, write it in that language file)
CLIP = "text.clip"                                               # a sentence cut to n characters (values: text · n) — the places that used to cut and insert with '…[:n]' in records. Not kept in language files (it has no words)
LIST, LIST_FRAME = "text.list", "{first}{sep}{rest}"             # several sentences joined with a given separator (values: first · sep · rest) — it has no words, so even if missing from a language file this template joins them
FORMS = "text.forms"                                             # one value whose form differs between the source and other languages (values: ko · other) — e.g. numbers with Korean particles · counter words. No template is used
SOURCE_CLIP = "text.source_clip"                                 # cut to n characters only in the source (Korean) (values: text · n) — a cut that existed only in the source, kept to preserve the original text byte for byte. Other languages are not cut


def normalize(tag) -> str | None:
    """Language tag → supported language. For zh, the script (Hans·Hant) or region (TW·HK·MO) decides Simplified vs Traditional. Unknown languages give None.
    (A POSIX locale name is read by server_language, which drops its codeset and modifier first.)"""
    if not isinstance(tag, str) or not tag.strip():
        return None
    parts = [p for p in re.split(r"[-_]", tag.strip().lower()) if p]
    if not parts:
        return None
    if parts[0] == "zh":
        rest = set(parts[1:])
        return "zh-Hant" if "hant" in rest or (rest & _HANT_REGIONS and "hans" not in rest) else "zh-Hans"
    return parts[0] if parts[0] in LANGS else None


SERVER_LANGUAGES = (KO, "en")                                    # what DEFAULT can be: Korean, or English for every other system
LANGUAGE_FILE = "server_language.json"                           # {"language": "ko" | "en"} in the data root (EFANTAS_HOME or ~/efantas_events) — the language chosen at install
HELD_RECORDS = ("v1", "ops")                                     # folders a server writes in its data root (task store · operation events)


def korean_locale(value) -> bool:
    """A POSIX locale name for Korean: ko, ko_<territory>, ko.<codeset>, ko@<modifier>, or glibc's korean alias (case-sensitive) — the rule of the app,
    the installer and the install scripts (installer_locale.korean_locale, app_locale.system_language, LOCALE_PICK)."""
    return isinstance(value, str) and (value in ("ko", "korean") or value.startswith(("ko_", "ko.", "ko@", "korean.")))


def server_language(value) -> str | None:
    """A configured language (a tag such as 'ko' · 'en-US' or a locale name such as 'ko_KR.UTF-8') → 'ko' or 'en'; None when it names no supported language.
    Korean stays Korean and every other supported language becomes English — the server writes its own text in one of the two."""
    if not isinstance(value, str):
        return None
    if korean_locale(value.strip()):                                  # glibc's 'korean' alias and ko_KR.UTF-8 · ko@x, as LANG reads them
        return KO
    lang = normalize(value.strip().split(".", 1)[0].split("@", 1)[0])   # 'zh_TW.UTF-8' → zh_TW: a codeset or modifier is never part of a tag
    return None if lang is None else KO if lang == KO else "en"


def data_root(environ=None) -> Path:
    """The data root every server process shares — the same rule as the stores (EFANTAS_HOME, else ~/efantas_events)."""
    env = os.environ if environ is None else environ
    return Path(env.get("EFANTAS_HOME") or (Path.home() / "efantas_events"))


def _kept_language(env) -> tuple:
    """(the language kept in the data root or None, whether a regular language file is there at all)."""
    present = False
    try:
        f = data_root(env) / LANGUAGE_FILE
        raw = b""
        if f.is_file():                                               # a regular file only — a pipe or a folder there must not hang or stop an import
            present = True
            with open(f, "rb") as fh:
                raw = fh.read(4097)
        doc = json.loads(raw.decode("utf-8-sig")) if 0 < len(raw) <= 4096 else None   # a one-line file; a BOM is allowed
        return (server_language(doc.get("language")) if isinstance(doc, dict) else None), present
    except (OSError, ValueError, RuntimeError):                       # unreadable · not JSON (RecursionError included) · no home directory
        return None, present


def _default_language(environ=None) -> str:
    """The server's own language (DEFAULT) — fixed when this module is imported, so changing it takes a restart (only the MCP program sets it
    once more, when its server first answers — mcp_server._settle_language). In order:
      1. EFANTAS_LANG (tests · development · a server that passes its language on to the processes it starts);
      2. the language kept in the data root (LANGUAGE_FILE: chosen at install, or written by the server at its first start — keep_language) — so the
         server, its work processes, the command-line tools and MCP agree;
      3. Korean for a data root that already holds records (HELD_RECORDS) but no language file — written before the server language could change
         (a language file that names no language — left empty by a crash, edited by hand — skips this step: a server that had chosen a language wrote
         those records, so the system language decides and keep_language writes it down again);
      4. the system language: the first of LC_ALL, LC_MESSAGES and LANG that is set — Korean when it is Korean, otherwise English (as the app and the installer);
      5. English.
    A Korean server writes exactly what it wrote before (kept records carry the language they were written in — keep(); the Korean side
    of forms() is the Korean text — ko_text(); domain packs take their request words from every language — domains.load)."""
    env = os.environ if environ is None else environ
    lang = server_language(env.get("EFANTAS_LANG"))
    if lang:
        return lang
    lang, present = _kept_language(env)
    if lang:
        return lang
    try:
        if not present and any((data_root(env) / d).is_dir() for d in HELD_RECORDS):   # records but no language file: written before the server
            return KO                                                 # language could change — Korean, as its records are (keep_language writes it down)
    except (OSError, RuntimeError):
        pass
    for name in ("LC_ALL", "LC_MESSAGES", "LANG"):
        value = env.get(name)
        if isinstance(value, str) and value:
            return KO if korean_locale(value) else "en"
    return "en"


def keep_language(environ=None) -> bool:
    """The server, when it starts: keep the language it resolved in the data root when none is kept there (LANGUAGE_FILE), so every process
    sharing that data root (command-line tools, MCP, a job started with another locale) speaks the same language — and a later start in
    another environment does too. True when it wrote the file; nothing changes when EFANTAS_LANG chose the language (a test, a child process)."""
    env = os.environ if environ is None else environ
    if (env.get("EFANTAS_LANG") or "").strip():
        return False
    tmp = None
    try:
        root = data_root(env)
        f = root / LANGUAGE_FILE
        lang, present = _kept_language(env)
        if lang or (f.exists() and not present):                      # a language is kept · something else (a folder, a pipe) is there: leave it
            return False
        root.mkdir(parents=True, exist_ok=True)                       # none, or a file that names no language (empty after a crash): write it whole
        fd, tmp = tempfile.mkstemp(prefix="." + LANGUAGE_FILE + ".", suffix=".tmp", dir=root)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:              # a temporary file, flushed to disk, then renamed: never left half written
            fh.write(json.dumps({"language": DEFAULT}) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, f)
        tmp = None
        try:
            dfd = os.open(root, os.O_RDONLY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
        except OSError:
            pass
        return True
    except (OSError, RuntimeError):
        return False
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass


DEFAULT = _default_language()                                    # what a request without a language gets, and what records · logs · shared state are written in
_current: contextvars.ContextVar = contextvars.ContextVar("efantas_lang")      # a request's language (use); without one, DEFAULT as it is now


def _korean(lang) -> bool:
    """Is this rendering Korean — the language whose original text is kept byte for byte. A language not supported renders in DEFAULT."""
    lg = normalize(lang) if lang else current()
    return (lg or DEFAULT) == KO


def negotiate(header) -> str:
    """Accept-Language header → one supported language. Checked in preference order (q); if none match, English; with no header, the server's language (DEFAULT)."""
    if not isinstance(header, str) or not header.strip():
        return DEFAULT
    wants = []
    for i, part in enumerate(header.split(",")[:20]):
        seg = part.strip().split(";")
        q = 1.0
        for p in seg[1:]:
            p = p.strip()
            if p.startswith("q="):
                try:
                    q = float(p[2:])
                except ValueError:
                    q = 0.0
        if seg[0].strip() and q > 0:
            wants.append((-q, i, seg[0].strip()))
    for _, _, tag in sorted(wants):
        lang = normalize(tag)
        if lang:
            return lang
    return FALLBACK[0] if wants else DEFAULT


def current() -> str:
    """The language of this request (use) — else DEFAULT, read at each call: a program that learns its server's language after it started
    (mcp_server._settle_language) speaks it from then on."""
    return _current.get(DEFAULT)


def use(lang):
    """Sets the language of this request (context) → a token for restoring it"""
    return _current.set(normalize(lang) or DEFAULT)


def reset(token):
    _current.reset(token)


@lru_cache(maxsize=None)
def _catalog(lang: str) -> dict:
    doc = json.loads((CATALOG_DIR / f"{lang}.json").read_text(encoding="utf-8"))      # raises if unreadable — failures are not cached
    if not isinstance(doc, dict) or not isinstance(doc.get("messages"), dict):
        raise ValueError("not a catalog")                              # a file of the wrong shape also counts as unreadable (not cached as empty)
    return {"_meta": doc["_meta"] if isinstance(doc.get("_meta"), dict) else {},
            "messages": {k: v for k, v in doc["messages"].items() if isinstance(k, str) and isinstance(v, str)}}


def catalog(lang: str) -> dict:
    """One language file: {"_meta": {...}, "messages": {id: sentence}}. Missing or broken gives an empty one — then it is read again next time
    (so that a single read made while the file was being written does not leave that language empty until the server shuts down)."""
    try:
        return _catalog(lang)
    except (OSError, ValueError):
        return {"_meta": {}, "messages": {}}


def _clear_catalogs():
    """Used by tests to force a re-read after changing the files — also clears the template counts (_frame_uses)"""
    _catalog.cache_clear()
    _FRAME_USES.clear()


catalog.cache_clear = _clear_catalogs


def chain(lang=None) -> list:
    """Order of languages to look in: the requested language → English → Korean"""
    first = normalize(lang) if lang else current()
    return list(dict.fromkeys([first or DEFAULT, *FALLBACK]))


def _fill(text: str, params: dict, lang=None) -> str:
    """Puts values into {name} placeholders. Placeholders without a value are left as they are (so the sentence looks broken — not hidden). Braces inside values are not expanded again.
    If a value is a sentence (Msg), it is rendered **in the same language** — so no Korean sentence ends up inside an English one."""
    def val(m):
        v = params.get(m.group(1))
        return m.group(0) if v is None else v.text(lang) if isinstance(v, Msg) else str(v)
    return _PLACE.sub(val, text)


def _frame(msg_id: str, lg: str) -> "str | None":
    """This language's sentence template. The join template (text.join) falls back to the default when missing from the file — so that if every sentence is translated but this template alone is left out, joined sentences do not fall back to English wholesale"""
    text = catalog(lg)["messages"].get(msg_id)
    if text is None and msg_id in (JOIN, LIST, CLIP, FORMS, SOURCE_CLIP):
        return {JOIN: JOIN_FRAME, LIST: LIST_FRAME, CLIP: "{text}", FORMS: "{ko}{other}", SOURCE_CLIP: "{text}"}[msg_id]
    return text


def _has(msg_id: str, params: dict, lg: str) -> bool:
    """Does this language file have this sentence and all sentences nested in it"""
    return _frame(msg_id, lg) is not None and all(_has(v.id, v.params, lg) for v in params.values() if isinstance(v, Msg))


def _cut(s: str, n, lang=None) -> str:
    """Cuts to n characters. Korean is cut right at that point as in the original code; other languages, if cut, are cut one character earlier with '…' appended (so a cut mid-word is visible — the length cap is the same)."""
    if not (isinstance(n, int) and n > 0) or len(s) <= n:
        return s
    return s[:n] if _korean(lang) else s[:n - 1].rstrip() + "…"


def _cut_middle(s: str, n, lang=None) -> str:
    """Shortens to n characters keeping the start and the end and taking out the middle (' … '). Korean is cut at the end as in the original code — so the caution sentence at the very end of a long description
    (such as person identification's 'do not disadvantage anyone based on the result alone') does not drop out in longer other languages. Start ⅓ · end ⅔."""
    if not (isinstance(n, int) and n > 0) or len(s) <= n:
        return s
    if _korean(lang):
        return s[:n]
    head = n // 3
    if n - head - 3 < 1:                                              # a cap too short to fit start · end · ' … ' — cut the end (so the length is not exceeded)
        return _cut(s, n, lang)
    return s[:head].rstrip() + " … " + s[len(s) - (n - head - 3):].lstrip()


def _text(msg_id: str, lang, default, params: dict) -> str:
    if msg_id == FORMS:                                               # ko for Korean, other for other languages — rendered in that language (follows the language the outer sentence fell back to)
        pick = params.get("ko") if _korean(lang) else params.get("other")
        return pick.text(lang) if isinstance(pick, Msg) else "" if pick is None else str(pick)
    if msg_id in (CLIP, SOURCE_CLIP):                                 # a cut-and-inserted sentence — render the inner one in that language and cut to n characters (Korean is cut as in the original code)
        inner, n = params.get("text"), params.get("n")
        s = inner.text(lang) if isinstance(inner, Msg) else "" if inner is None else str(inner)
        if msg_id == SOURCE_CLIP and not _korean(lang):
            return s                                                  # a cut that existed only in Korean — other languages are not cut (the length is checked where it goes out)
        return _cut(s, n, lang)
    langs = chain(lang)
    for lg in langs:                                                  # the first language that has both the outer and inner sentences — two languages are not mixed in one sentence
        if _has(msg_id, params, lg):
            return _fill(_frame(msg_id, lg), params, lg)
    for lg in langs:                                                  # no language has everything (e.g. an inner sentence without an id yet) — the outer one in the first language that has it, the inner ones in their own order
        text = _frame(msg_id, lg)
        if text is not None:
            return _fill(text, params, lang)
    return _fill(default, params, lang) if default is not None else msg_id


def t(msg_id: str, lang=None, default: str | None = None, **params) -> str:
    """id → sentence. If no language has it, returns default (the original Korean sentence), and failing that the id itself.
    If a value name collides with lang · default · msg_id, use Msg (in this function those names are parameters)."""
    return _text(msg_id, lang, default, params)


def language_with(*msg_ids, lang=None) -> str | None:
    """The first language that has all these ids (the requested language → English → Korean), otherwise None. Used to render both in the same language when one sentence is rendered to text and put into another as a value
    (if the sentences can be nested as Msg, that is better — then the machinery matches them on its own)."""
    return next((lg for lg in chain(lang) if all(k in catalog(lg)["messages"] for k in msg_ids)), None)


def used_language(msg_id: str, lang=None) -> str | None:
    """Which language this id actually goes out in (None if missing) — used to report the 'fallback language' in responses"""
    return next((lg for lg in chain(lang) if msg_id in catalog(lg)["messages"]), None)


class Msg:
    """One sentence made of an id and values. as_dict() for storing, text(lang) for output. Values are text · numbers or other sentences (Msg).
    Value names are free (lang · msg_id are fine too) — only default is a parameter of this class and cannot be used as a value name."""
    __slots__ = ("id", "params", "default")

    def __init__(self, msg_id: str, /, default: str | None = None, **params):
        self.id, self.params, self.default = msg_id, params, default

    def text(self, lang=None) -> str:
        return _text(self.id, lang, self.default, self.params)

    def as_dict(self) -> dict:
        """For storage — keeps only what can be written as JSON (a sentence value is wrapped as {"$msg": …}). The original sentence (default), if any, is kept too."""
        return {"id": self.id, **({"params": {k: _dump(v) for k, v in self.params.items()}} if self.params else {}),
                **({"default": self.default} if isinstance(self.default, str) else {})}

    @classmethod
    def from_dict(cls, d) -> "Msg | None":
        """What as_dict() stored → Msg. None if the shape is wrong"""
        if not (isinstance(d, dict) and isinstance(d.get("id"), str)):
            return None
        m = cls(d["id"], d.get("default") if isinstance(d.get("default"), str) else None)
        m.params = {str(k): _load(v) for k, v in (d.get("params") if isinstance(d.get("params"), dict) else {}).items()}
        return m

    def known(self) -> bool:
        """Can this sentence be rendered now — its id is in a fallback language (English · Korean) file or it carries the original sentence, and the same holds for the sentences nested in it.
        (An id left only in other translation files is not rendered for Korean · English requests, so it does not count as known.)"""
        here = self.default is not None or any(_frame(self.id, lg) is not None for lg in dict.fromkeys((DEFAULT, *FALLBACK)))
        return here and all(v.known() for v in self.params.values() if isinstance(v, Msg))

    def __str__(self) -> str:
        return self.text()


def _dump(v):
    return {"$msg": v.as_dict()} if isinstance(v, Msg) else v if v is None or isinstance(v, (str, int, float, bool)) else str(v)


def _load(v):
    if isinstance(v, dict):                                           # the only dict allowed in a value slot is a wrapped sentence — if unreadable, treat it as a missing value (so the placeholder shows)
        return Msg.from_dict(v.get("$msg"))
    return v


STORED_DEPTH, STORED_NODES, STORED_FILLS, STORED_WORK, STORED_CHARS = 240, 1000, 2000, 200_000, 200_000
# caps for one stored sentence (_within): nesting depth · number of nested sentences · render count · work spent rendering · length of the rendered text.
# among 996 stored records the largest were depth 15 · 37 nested sentences · 37 renders · work 1,020 · 2,118 characters of text. A test joining 200 plan sentences (depth 202 · work about 60,000) passes too.
# beyond depth 240 rendering overflows the recursion (_text stacks four Python calls per level) — a depth the original code could not render either.


_FRAME_USES: dict = {}                                                # id → template counts (_frame_uses). Cleared together when the language files are re-read (catalog.cache_clear)


def _frame_uses(msg_id: str) -> tuple:
    """Templates of one id (all languages) → ((value name, highest use count) …, length of the longest template). Cached only after the Korean · English files have been read (up to 4096 entries) —
    keeping a count taken from an empty file read mid-write would undercount and let the size cap leak."""
    hit = _FRAME_USES.get(msg_id)
    if hit is not None:
        return hit
    whole = all(catalog(lg)["messages"] for lg in dict.fromkeys((SOURCE, DEFAULT, *FALLBACK)))   # checked before counting — if the files finish being written while counting, it errs toward not caching
    counts, longest = {}, 0
    for f in (_frame(msg_id, lg) for lg in LANGS):
        if isinstance(f, str):
            longest = max(longest, len(f))
            for name, n in Counter(_PLACE.findall(f)).items():
                counts[name] = max(counts.get(name, 0), n)
    out = (tuple(counts.items()), longest)
    if whole and len(_FRAME_USES) < 4096:
        _FRAME_USES[msg_id] = out
    return out


def _uses(m: Msg) -> tuple:
    """When rendering sentence m → (upper bound on how many times each value is rendered, length of the longest template) — whichever language's template (or the default written in the record) uses it most · longest.
    Values not in the template are not rendered (missing = 0)."""
    if m.id in (FORMS, CLIP, SOURCE_CLIP):                            # renders just one value without a template (_text)
        return dict.fromkeys(m.params, 1), 0
    pairs, longest = _frame_uses(m.id)
    counts = dict(pairs)
    if isinstance(m.default, str):
        longest = max(longest, len(m.default))
        for name, n in Counter(_PLACE.findall(m.default)).items():
            counts[name] = max(counts.get(name, 0), n)
    return counts, longest


def _within(m: Msg) -> bool:
    """Is a stored sentence of a size worth rendering — if a hand-edited record nests sentences endlessly (templates using the same value twice · a default written in the record), render counts and rendered text grow multiplicatively,
    and very deep nesting overflows the recursion. Counts depth · nested sentences · render count (twice if the same value appears twice in a template) · rendering work (render count × the number of sentences inspected each time —
    _has of _text, up to three languages) · rendered text length (as many times as the template and text values are used). Not recursive."""
    order, stack, fills, chars = [], [(m, 1, 1, -1)], 0, 0            # (sentence, render count, depth, position of the outer sentence)
    while stack:
        cur, times, depth, parent = stack.pop()
        fills += times
        if depth > STORED_DEPTH or len(order) >= STORED_NODES or fills > STORED_FILLS:
            return False
        uses, longest = _uses(cur)
        chars += times * (longest + sum(uses.get(k, 0) * len(str(v)) for k, v in cur.params.items() if v is not None and not isinstance(v, Msg)))
        if chars > STORED_CHARS:
            return False
        order.append((times, parent))
        here = len(order) - 1
        for k, v in cur.params.items():
            if isinstance(v, Msg):
                stack.append((v, times * uses.get(k, 0), depth + 1, here))
    size = [1] * len(order)
    for i in range(len(order) - 1, 0, -1):                            # inner sentences come after the outer ones — propagate sizes outward from the back
        size[order[i][1]] += size[i]
    return 3 * sum(times * n for (times, _), n in zip(order, size)) <= STORED_WORK


def stored(msg) -> "Msg | None":
    """Stored id and values → a Msg that can still be rendered now. None if the shape is wrong or the id disappeared in the meantime — the caller then uses the text stored alongside as-is.
    Endlessly nested sentences (hand-edited records — _within) are None too."""
    try:
        m = Msg.from_dict(msg)
        return m if m is not None and _within(m) and m.known() else None
    except (RecursionError, ValueError):                              # so deep that restoring alone overflows the recursion · values that cannot be turned into text
        return None


def split(message) -> tuple:
    """The message an error class received (text or Msg) → (Msg | None, its text in the server's language). That text (DEFAULT) is what
    records · logs · tests see, the same regardless of the request language; it is rendered in the requested language only when put
    into a response (service.ServiceError.text)."""
    return (message, message.text(DEFAULT)) if isinstance(message, Msg) else (None, str(message))


def source_text(message) -> str:
    """Sentence (Msg) or text → its text in the server's language (DEFAULT). Used where the text must be the same regardless of the request language, like stored records · logs ·
    shared state. (The name dates from an earlier design in which the server's language was also the source of the sentences.)"""
    return split(message)[1]


def ko_text(message) -> str:
    """Sentence (Msg) or text → its Korean text, whatever the server's language: the ko side of forms() — a Korean reader must get Korean there,
    never the server-language text (forms(source_text(m), …) gave English to Korean readers of an English server). On a Korean server it is
    exactly source_text(message). Text (a value without ids) is used as-is."""
    return message.text(KO) if isinstance(message, Msg) else str(message)


def text_of(message, lang=None) -> str:
    """Sentence (Msg) or text → text for the response. A sentence is rendered in the requested language; text (a source without ids) is used as-is."""
    return message.text(lang) if isinstance(message, Msg) else str(message)


def sentences(*parts) -> "Msg | None":
    """One block of several sentences joined in order (None is skipped). Joined with a single space and rendered together in one language (template text.join) — if any one is missing in that language, the whole block falls back to the next language."""
    out = None
    for p in reversed([p for p in parts if p is not None]):
        out = p if out is None else Msg("text.join", first=p, rest=out)
    return out


def forms(ko, other):
    """One value rendered as ko in the source (Korean) and as other in other languages — to use values carrying Korean-only grammar (particles (josa) · counter words) in a single sentence template
    (for example '3' with a Korean counter word and object particle on the Korean side, plain '3' on the other). Both are text or sentences (Msg). If the outer sentence falls back to another language, it follows that language."""
    return Msg("text.forms", ko=ko, other=other)


def other_side(message):
    """A new copy with forms(ko, other) replaced by the other-language side (other) (nested ones included — the original sentence is unchanged). Used to avoid carrying the source text twice when keeping it in a side field
    that source-language requests do not use: in other languages it is the same text as rendering the forms. Text stays as-is (if the top level becomes text, no side field is kept)."""
    if not isinstance(message, Msg):
        return message
    if message.id == FORMS:
        return other_side(message.params.get("other"))
    out = Msg.__new__(Msg)
    out.id, out.default, out.params = message.id, message.default, {k: other_side(v) for k, v in message.params.items()}
    return out


def joined(parts, sep: str):
    """One block of several sentences (Msg) · texts joined with sep (None is skipped) — rendered together in one language (template text.list). A single one gives itself, none gives empty text.
    For places that used to join with '; '.join(…): the source (Korean) becomes the same text as in the original code."""
    parts = [p for p in parts if p is not None]
    if not parts:
        return ""
    out = parts[-1]
    for p in reversed(parts[:-1]):
        out = Msg("text.list", first=p, sep=str(sep), rest=out)
    return out


def _bounded(message, keep_chars: int):
    """A copy with the text values inside a sentence (Msg) shortened to keep_chars characters (nested sentences included) — so a sentence that will be cut does not carry endlessly long values (Python error text, etc.) when stored or sent.
    Give keep_chars as 'cut length + 1': then the cut result is the same as before shortening in any language — the cut (_cut) looks only at the leading characters and 'is it longer than the cut length',
    and if a value was shortened, that value alone already exceeds the cut length, while the leading characters are the start of the shortened value as-is.
    Nested cuts (text.clip) are shortened to the larger of their own length + 1 and keep_chars — the inner cut's '…' and trailing-space removal must happen as before shortening
    for the text that follows to land in the same place (when a longer cut sits inside a shorter cut with text after it)."""
    if isinstance(message, Msg):
        n = message.params.get("n") if message.id in (CLIP, SOURCE_CLIP) else None
        inner = max(keep_chars, n + 1) if isinstance(n, int) and not isinstance(n, bool) and n > 0 else keep_chars
        out = Msg.__new__(Msg)                                        # same id · original sentence, shortened values (the original is unchanged)
        out.id, out.default, out.params = message.id, message.default, {k: _bounded(v, inner) for k, v in message.params.items()}
        return out
    return str(message)[:keep_chars] if isinstance(message, str) else message     # with str() as when filling (a value that subclasses str becomes the same text)


def clip(message, n: int):
    """A sentence (Msg) or text cut to n characters — for places that cut another sentence and inserted it inside a record's sentence. Text gives the cut text right away; a sentence gives a sentence that, when rendered, cuts that language's text to n characters
    (the text values inside hold at most n+1 characters — the cut result is the same, and stored · report lines do not grow endlessly)."""
    if int(n) <= 0:
        return message if isinstance(message, Msg) else str(message)
    return Msg("text.clip", text=_bounded(message, int(n) + 1), n=int(n)) if isinstance(message, Msg) else str(message)[:int(n)]


def source_clip(message, n: int):
    """A sentence cut to n characters only in the source (Korean) — keeps byte for byte the places where the original code cut the source text with [:n]. Other languages are not cut:
    cutting the usually longer other languages at the end at every intermediate place would drop the caution sentence at the very end — that text's length is checked where it goes out (cut · middle of keep).
    Text gives the cut text right away (a language-independent value)."""
    if int(n) <= 0:
        return message if isinstance(message, Msg) else str(message)
    return Msg("text.source_clip", text=_bounded(message, int(n) + 1), n=int(n)) if isinstance(message, Msg) else str(message)[:int(n)]


def resolve(obj, lang=None):
    """A copy of data going out in a response with its sentences (Msg) turned into text in the requested language. Descends into dict · list · tuple and leaves other values as they are.
    Sentences travel as ids and values (so the source can be used when raising errors or storing) and are rendered with this where they go out."""
    if isinstance(obj, Msg):
        return obj.text(lang)
    if isinstance(obj, dict):
        return {k: resolve(v, lang) for k, v in obj.items()}
    if isinstance(obj, list):
        return [resolve(v, lang) for v in obj]
    if isinstance(obj, tuple):                                        # subclasses like named tuples become plain tuples too (their constructors differ, so they cannot be rebuilt as-is — in JSON it is the same list)
        return tuple(resolve(v, lang) for v in obj)
    return obj


def resolve_source(obj):
    """A copy of data to be stored with its sentences (Msg) turned into text in the server's language (DEFAULT) — records are the same regardless of the request language."""
    return resolve(obj, DEFAULT)


def filled(message) -> bool:
    """Does a sentence (Msg) render in the server's language (DEFAULT) with no empty placeholders — every placeholder in the template has a value, and the same for nested sentences (always true for text).
    Checked before using ids and values sent by another process (possibly another version): even with a known id, a missing value lets the placeholder ('{ops}') go out as-is."""
    if not isinstance(message, Msg):
        return True
    p = message.params
    if message.id == FORMS:
        return p.get("ko") is not None and p.get("other") is not None and filled(p.get("ko")) and filled(p.get("other"))
    if message.id in (CLIP, SOURCE_CLIP):
        n = p.get("n")
        return isinstance(n, int) and not isinstance(n, bool) and p.get("text") is not None and filled(p.get("text"))
    frame = next((f for f in (_frame(message.id, lg) for lg in chain(DEFAULT)) if f is not None), message.default)   # template picked in the same order as when rendering (_text)
    if frame is None or any(p.get(k) is None for k in _PLACE.findall(frame)):
        return False
    return all(filled(v) for v in p.values() if isinstance(v, Msg))


def has_msg(obj) -> bool:
    """Is there at least one sentence (Msg) in the data (following dict · list · tuple — not recursive). If not, the data is used as-is without making rendered · packed copies."""
    stack = [obj]
    while stack:
        o = stack.pop()
        if isinstance(o, Msg):
            return True
        if isinstance(o, dict):
            stack.extend(o.values())
        elif isinstance(o, (list, tuple)):
            stack.extend(o)
    return False


PACKED_KEYS = ({"$msg"}, {"$dict"})                                    # dict shapes that mean something in packed data — dicts whose only key is one of these


def pack(obj):
    """A copy of data to be stored with its sentences (Msg) packed as {"$msg": id and values} (writable as JSON). Kept beside the source-text copy (resolve_source), and on reading restored with unpack and rendered in the requested language.
    None if there are no sentences at all — nothing to keep separately. A dict whose only key is "$msg" is the shape of a packed sentence: if the data already contains such a dict (or a dict whose only key is "$dict"),
    it is wrapped once more as {"$dict": …} — so it can be told apart from sentences when restoring (e.g. the label_map of a model with a class named '$msg')."""
    found = []

    def walk(o):
        if isinstance(o, Msg):
            found.append(1)
            return {"$msg": o.as_dict()}
        if isinstance(o, dict):
            inner = {k: walk(v) for k, v in o.items()}
            return {"$dict": inner} if set(o) in PACKED_KEYS else inner
        if isinstance(o, (list, tuple)):
            return [walk(v) for v in o]
        return o
    out = walk(obj)
    return out if found else None


def unpack(packed):
    """Packed data → a copy with its sentences (Msg) restored. None if even one sentence cannot be restored (its id disappeared meanwhile · wrong shape) — the caller uses the source text stored alongside."""
    class _Gone(Exception):
        pass

    def walk(o):
        if isinstance(o, dict):
            if set(o) == {"$msg"}:                                    # a packed sentence
                m = stored(o["$msg"])
                if m is None:
                    raise _Gone()
                return m
            if set(o) == {"$dict"} and isinstance(o["$dict"], dict):  # a wrapped data dict (whose only key is '$msg' · '$dict') — not read as a sentence
                return {k: walk(v) for k, v in o["$dict"].items()}
            return {k: walk(v) for k, v in o.items()}
        if isinstance(o, list):
            return [walk(v) for v in o]
        return o
    try:
        return walk(packed) if packed is not None else None
    except _Gone:
        return None


def render(msg, lang=None, default: str | None = None) -> str | None:
    """A stored {"id", "params"} as a sentence. If the shape is wrong or the id disappeared, returns default (the text stored alongside) **as-is** — it is text with the values already filled in, so it is not filled again."""
    if isinstance(msg, Msg):
        return msg.text(lang)
    m = stored(msg)
    return m.text(lang) if m is not None else default


# ── sentences of stored records ──
# records (confirmation jobs · quick answers · improvements · runs) get the source (Korean) text written in place, and the ids and values are kept per place in a side field (SIDE) — records are always JSON.
# when read (show) the side field is removed, and if a kept id still renders, that place's text is changed to the requested language. Old records without ids · records whose ids disappeared keep the stored source text.
# contract documents (run.json etc. — no fields can be added) keep a side field of the same shape in a side file and pass it as show(record, side).
SIDE = "_msgs"


def _digest(text: str) -> str:
    import hashlib
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


text_digest = _digest                                                 # src of the side field (the fingerprint of that place's text) — for when another process builds and sends the same fingerprint (verdict reasons of the work process)


def msg_of(e) -> "Msg | None":
    """The sentence (Msg) an error carries — only if it is a sentence. Errors from other libraries can have .msg too (JSONDecodeError's .msg is text) — that is not a sentence."""
    m = getattr(e, "msg", None)
    return m if isinstance(m, Msg) else None


def _slot(obj, path: str, create: bool = False):
    """'a.b.0.c' → (parent, key) of that place. (None, None) if there is no such place. create: the last key may not exist in the dict yet (the writing side — keep)."""
    parts, cur = path.split("."), obj
    num = lambda p: p.isascii() and p.isdigit() and (p == "0" or not p.startswith("0"))   # noqa: E731 — list indexes are ASCII digits only (leading zeros · digits of other scripts would become aliases of the same place)
    for p in parts[:-1]:
        if isinstance(cur, list) and num(p) and int(p) < len(cur):
            cur = cur[int(p)]
        elif isinstance(cur, dict) and p in cur:
            cur = cur[p]
        else:
            return None, None
    last = parts[-1]
    if isinstance(cur, list) and num(last) and int(last) < len(cur):
        return cur, int(last)
    return (cur, last) if isinstance(cur, dict) and (create or last in cur) else (None, None)


def keep(record: dict, path: str, message, cut: int | None = None, side: dict | None = None, source: str | None = None, middle: bool = False) -> str:
    """Writes a sentence at one place in a record (path — dot-joined keys · list indexes; the fields above must exist): that place gets the source text (cut to that length if cut is given),
    and for a sentence (Msg), the id and values go into the side field (side — record[SIDE] if not given). For text, that place in the side field is cleared (so an id kept earlier does not override the new text). Returns the source text written.
    source: when the source text for that place is given separately (when it differs from the sentence's source — e.g. a source with id-less text appended). Source-language requests get this text, other languages the sentence.
    middle: if the other-language text exceeds cut, take out the middle instead of the end (_cut_middle — keeps the caution sentence at the end of long descriptions). Korean is always cut at the end.
    The side entry names the language the place was written in ("lang") unless it is Korean — records written before the server language could change
    carry none, and none means Korean (show() then knows which readers already have their language)."""
    text = source_text(message) if source is None else str(source)
    if cut:
        text = text[:cut] if DEFAULT == KO else (_cut_middle if middle else _cut)(text, cut, DEFAULT)   # a Korean server cuts as it always did
    parent, key = _slot(record, path, create=True)
    if parent is None:
        raise KeyError(path)
    parent[key] = text
    box = side
    if box is None:
        box = record.get(SIDE)
        if not isinstance(box, dict):                                   # missing or tampered record (null · list) — set a new one
            box = record[SIDE] = {}
    if isinstance(message, Msg):
        kept_msg = _bounded(message, int(cut) + 1) if isinstance(cut, int) and cut > 0 else message   # a place written with a cut — text values keep only cut length + 1 characters (the output text is the same)
        box[path] = {"msg": kept_msg.as_dict(), "src": _digest(text), **({"cut": int(cut)} if cut else {}), **({"mode": "middle"} if middle and cut else {}),
                     **({} if DEFAULT == KO else {"lang": DEFAULT})}
    else:
        box.pop(path, None)
    if side is None and not box:
        record.pop(SIDE, None)
    return text


def kept(record: dict, path: str, side: dict | None = None):
    """One place in a record → the kept sentence (Msg — when its id still renders and that place's text is unchanged since it was kept) or that place's text. Used to insert a sentence from a record into another sentence."""
    parent, key = _slot(record, path)
    text = parent[key] if parent is not None else None
    box = side if side is not None else record.get(SIDE) if isinstance(record, dict) else None
    ent = box.get(path) if isinstance(box, dict) else None
    m = stored(ent.get("msg")) if isinstance(ent, dict) else None
    if m is not None and isinstance(text, str) and ent.get("src") == _digest(text):
        cut = ent.get("cut")
        if not (isinstance(cut, int) and cut > 0):
            return m
        return source_clip(m, cut) if ent.get("mode") == "middle" else clip(m, cut)    # places that take out the middle pass other languages on without cutting at the end
    return "" if text is None else text


def written_in(entry) -> str:
    """The language one side entry's place was written in: its "lang", and Korean when it has none (every record from before the server language could change).
    An unreadable value names no language — that place is then re-rendered for every reader whose sentence still renders."""
    value = entry.get("lang", KO) if isinstance(entry, dict) else KO
    return normalize(value) or "" if isinstance(value, str) else ""


def in_reader_language(side, lang=None) -> bool:
    """Was every place of a side field written in the reader's language (lang, else this request's) — then show() changes nothing and the record
    can go out as it is (a record without ids; a Korean reader of what a Korean server wrote). A side field that is not a dict holds no places."""
    want = (normalize(lang) if lang else current()) or DEFAULT
    return all(written_in(e) == want for e in side.values()) if isinstance(side, dict) else True


def show(record, side: dict | None = None, lang=None):
    """Stored record → a copy for the response. Removes the side field (SIDE), and if a kept id still renders and that place's text is the same text as when it was kept (fingerprint), changes it to text in the requested language
    (with the length limit cut from when it was kept). Otherwise the kept text as-is — a reader in the language a place was written in (written_in) gets the kept text as-is,
    so on a Korean server Korean readers get exactly the original text.
    side: a side field kept outside the record (side file)."""
    if not isinstance(record, dict):
        return record
    out = json.loads(json.dumps(record, ensure_ascii=False))           # a copy taken in one go — a record a worker thread is modifying is not walked in Python (only json reads it, as in the original code)
    own = out.pop(SIDE, None)
    box = side if side is not None else own
    want = (normalize(lang) if lang else current()) or DEFAULT
    for path, ent in (box.items() if isinstance(box, dict) else ()):
        if written_in(ent) == want:                                   # this place already holds the reader's language
            continue
        try:                                                          # all the work for one place — so one tampered side field (deep sentence · odd path) does not break the whole response (that place keeps its stored text)
            m = stored(ent.get("msg")) if isinstance(ent, dict) and isinstance(path, str) else None
            parent, key = _slot(out, path) if m is not None else (None, None)
            if parent is None or not isinstance(parent[key], str) or ent.get("src") != _digest(parent[key]):
                continue                                              # the id disappeared · the place is missing · the place changed to other text meanwhile
            shown = (_cut_middle if ent.get("mode") == "middle" else _cut)(m.text(lang), ent.get("cut"), lang)
        except Exception:                                             # noqa: BLE001
            continue
        if isinstance(shown, str) and shown.strip():                  # if it renders to empty text, keep the stored text (the contract's text fields must not be empty)
            parent[key] = shown
    return out


def languages() -> list:
    """For advertising: per supported language, its own name (the file's _meta.name)·direction·who translated it·whether a person reviewed it·how complete its sentences are·
    whether it is the server's language (DEFAULT)"""
    total = len(catalog(SOURCE)["messages"])
    out = []
    for lang, (english_name, direction) in LANGS.items():
        c = catalog(lang)
        meta = c["_meta"]
        have = len(set(c["messages"]) & set(catalog(SOURCE)["messages"])) if lang != SOURCE else total
        out.append({"language": lang, "name": meta.get("name") if isinstance(meta.get("name"), str) and meta.get("name") else english_name,
                    "direction": meta.get("direction") if meta.get("direction") in ("ltr", "rtl") else direction, "source": lang == SOURCE, "default": lang == DEFAULT,
                    "translated_by": None if lang == SOURCE else meta.get("translated_by"), "reviewed": bool(meta.get("reviewed")),
                    "messages": have, "of": total, "coverage": round(have / total, 3) if total else 0.0})
    return out


def problems() -> list:
    """Language file check (tests·before export): ids not in the source, sentences whose placeholders differ from the source, missing _meta"""
    src = catalog(SOURCE)["messages"]
    out = []
    for lang in FALLBACK:                                             # if a fallback language is missing ids, Korean goes out for requests in that language
        lack = sorted(set(src) - set(catalog(lang)["messages"])) if lang != SOURCE else []
        if lack:
            out.append({"language": lang, "problem": "missing_ids", "detail": f"{len(lack)} missing: {', '.join(lack[:5])}"})
    for lang in LANGS:
        c = catalog(lang)
        if lang != SOURCE and c["messages"] and not c["_meta"].get("translated_by"):
            out.append({"language": lang, "problem": "meta_missing", "detail": "_meta.translated_by is missing"})
        for k, v in c["messages"].items():
            if k not in src:
                out.append({"language": lang, "problem": "unknown_id", "id": k})
            elif set(_PLACE.findall(v)) != set(_PLACE.findall(src[k])):
                out.append({"language": lang, "problem": "placeholders_differ", "id": k, "detail": f"{sorted(set(_PLACE.findall(v)))} != {sorted(set(_PLACE.findall(src[k])))}"})
    return out
