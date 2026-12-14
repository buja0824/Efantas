#!/usr/bin/env python3
"""Find modifiers of the target with dependency parsing — English · Chinese · Russian · Japanese (the four languages whose licenses are clean).

Does the same job as Korean (morph.py, Kiwi part-of-speech tags): given the request text and the target name, it returns the words that narrow that target (attributive modifiers · participles · relative clauses · prepositional phrases · predicative forms).
The server uses it to check on its own whether the interpretation LLM silently dropped those words instead of turning them into conditions — **it only reports** (it does not change the result).

Analyzers: spaCy 3.8 + en_core_web_sm · zh_core_web_sm · ru_core_news_sm (without the lemma dictionary) · ja_ginza. All labeled MIT.
Languages that are not installed are not checked (the server keeps running). Traditional Chinese is converted to Simplified with OpenCC (same character count, so positions still line up).

This file: language detection (lang_of) · loading analyzers (load — keeps at most two loaded) · entry point (noun_modifiers).
The rules of each language are in tasks/morph_rules/<language>.py — each fixed and measured per language.
Dependency parsing often fails on short colloquial sentences (trained on news text). So the rules layer word-order paths on top: prepositional phrases · relative clauses right after the target, the phrase before '的', case (Russian).
"""
from __future__ import annotations

import importlib
import os
import re
import threading

from . import i18n

MODELS = {"en": "en_core_web_sm", "zh": "zh_core_web_sm", "ru": "ru_core_news_sm", "ja": "ja_ginza"}
MAX_PHRASE = 120                             # length of the returned phrases — this text is shown to the user as is


def rules(lang: str):
    """The rule module of that language (tasks/morph_rules/<language>.py)"""
    return importlib.import_module(f".morph_rules.{lang}", __package__)


def modifiers(lang, doc, text, names, single_target=True, extra_words=0, detail=False):
    """Words that narrow the target in the parsed text (doc) — calls the rules of that language (used by the measurement tool)"""
    return rules(lang).modifiers(lang, doc, text, names, single_target, extra_words, detail)


# ---------------------------------------------------------------- loading analyzers · language detection
_NLP: dict = {}                              # language → (analyzer or None, reason)
_USED: list = []                             # order of recently used languages (the end is the most recent) — at most KEEP analyzers stay loaded
_DOC: dict = {}                              # language → (text, parse result) — do not reparse for every target of one request
_LOCK = threading.Lock()
_RUN = {L: threading.Lock() for L in MODELS}  # several threads do not call one analyzer at the same time
_T2S: list = [None, False]
MAX_TEXT = 2000
MAX_TOKENS = 800                             # normal text of 2,000 characters is under 500 tokens. A safety margin in case more rules slow down quickly with the token count
KEEP = 2                                     # number of analyzers kept loaded (100~350 MB per language) — beyond that, the least recently used one is unloaded
RETRY_S = 600.0                              # an analyzer that failed to load is tried again after this long
# function words that indicate English. Short words common in other languages too (i · a · in · to · me · is · do · or · on · at · no · an) are not counted on their own
EN_STRONG = {"the", "are", "how", "many", "much", "find", "show", "count", "there", "any", "this", "that", "these", "those", "what", "where", "who", "which", "with", "without", "and",
             "of", "for", "please", "can", "could", "does", "did", "you", "it", "tell", "look", "see", "people", "person", "not", "have", "has", "was", "were", "my", "your", "their", "all",
             "list", "locate", "track", "search", "check", "number", "total", "pls", "only", "every", "each", "some", "none", "left", "what's", "who's", "where's", "there's", "isn't", "aren't", "don't"}
EN_WEAK = {"i", "a", "an", "in", "to", "me", "is", "do", "or", "on", "at", "no", "be", "we", "us", "so", "up", "as"}
OTHER_FUNC = {"le", "la", "les", "des", "du", "est", "sont", "combien", "dans", "avec", "une", "un", "sur", "qui", "que", "et", "ou", "il", "elle", "y", "ce", "cette", "pas", "au", "aux", "trouve", "montre",   # French
              "el", "los", "las", "cuántos", "cuantos", "cuántas", "cuantas", "hay", "en", "con", "del", "es", "son", "esta", "este", "se", "por", "para", "qué", "dónde", "busca", "mi", "mis", "al",       # Spanish
              "der", "die", "das", "wie", "viele", "ist", "sind", "mit", "ein", "eine", "und", "oder", "auf", "dem", "den", "nicht", "gibt", "im", "zu", "ich", "suche", "finde", "zeig",                    # German
              "lo", "gli", "quanti", "quante", "ci", "sono", "della", "nel", "nella", "che", "non", "di", "da", "per", "tra", "trova", "cerca", "dei", "delle",                                             # Italian
              "os", "quantos", "quantas", "há", "com", "uma", "um", "na", "não", "em", "tem", "encontre", "mostre",                                                                                         # Portuguese
              "het", "een", "van", "hoeveel", "zijn", "met", "op", "zoek", "tel", "de", "och", "og", "hitta", "alla", "bilar", "finn", "på", "är", "er", "hur", "många",                                    # Dutch · Nordic
              "w", "na", "ile", "jest", "znajdz", "znajdź", "si", "sunt", "cate", "câte", "yang", "berapa", "ada", "cari", "kaç", "var", "bul", "có", "bao", "nhiêu", "wo", "ga", "wa", "desu", "ka"}        # Polish · Romanian · Indonesian · Turkish · romanized
RU_FUNC = {"сколько", "найди", "найдите", "есть", "покажи", "покажите", "посчитай", "посчитайте", "где", "что", "кто", "это", "этом", "этой", "тут", "здесь", "ли", "без", "какой", "какие",
           "все", "всех", "мне", "пожалуйста", "или", "который", "которые", "которая", "видно", "нет", "этих", "эти", "там", "отследи", "скажи", "подскажите", "нужно", "можно", "людей", "человек", "машин",
           "ищу", "ищем", "куда", "какого", "какая", "какое", "проходил", "проходит", "идёт", "идет", "стоит", "лежит", "сидит", "мужчина", "женщина", "парень", "девушка", "ребёнок"}
NOT_RU = {"има", "колко", "колико", "колку", "няма", "покажи ми", "це", "є", "що", "як", "де", "та", "або", "су", "је", "нема", "байна", "хэдэн", "бар", "қанша"}      # common words of Bulgarian · Serbian · Ukrainian · Mongolian · Kazakh


def off() -> bool:
    """Whether the analyzers were turned off with EFANTAS_MORPH — Korean (Kiwi) and these four languages share the same value"""
    return os.environ.get("EFANTAS_MORPH", "").strip().lower() in ("off", "0", "no", "false")


def lang_of(text) -> str | None:
    """Language of the request text — decided by the script with the **larger share** (ko · ja · zh · ru · en). None if it cannot be decided or the language is outside these five (not checked).
    One Han-character word mixed into an English request does not make it Chinese. Kana means Japanese (it is written mixed with Han characters). Cyrillic counts as Russian only when Russian function words are present
    (feeding Bulgarian · Mongolian · Ukrainian into the Russian analyzer gives false warnings). Latin script counts as English only with two or more English function words or when they make up a third or more of the words."""
    if not isinstance(text, str):
        return None
    n = {"ko": 0, "kana": 0, "han": 0, "cyr": 0, "lat": 0}
    for ch in text[:MAX_TEXT]:
        o = ord(ch)
        if 0xAC00 <= o <= 0xD7A3:
            n["ko"] += 1
        elif 0x3041 <= o <= 0x309F or 0x30A1 <= o <= 0x30FA or 0x30FD <= o <= 0x30FF:     # the middle dot · prolonged sound mark are not counted (they are used in Chinese text too)
            n["kana"] += 1
        elif 0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF:
            n["han"] += 1
        elif 0x0400 <= o <= 0x04FF:
            n["cyr"] += 1
        elif ch.isascii() and ch.isalpha():
            n["lat"] += 1
    east = n["ko"] + n["kana"] + n["han"]
    total = east + n["cyr"] + n["lat"]
    if total == 0:
        return None
    if n["ko"] and n["ko"] * 3 >= total:                      # Hangul is a third or more of the characters — one Hangul syllable carries as much as two or three Latin letters
        return "ko"                                           # (Korean requests with Latin-script words mixed in are Korean sentences; examples: tasks/lang/ko/morph_ud.md)
    if east * 2 >= total and not n["ko"] * 2 >= east:
        return "ja" if n["kana"] else "zh"                    # a Japanese request written only in Han characters ('駐車場 車 何台') reads as Chinese — it cannot be told apart
    if n["cyr"] * 2 >= total:
        low = text.lower()
        if any(c in low for c in "іїєґўјњљћђѓќѕџәғқңөұүһ"):  # letters of Ukrainian · Belarusian · Serbian · Macedonian · Kazakh · Mongolian
            return None
        words = re.findall(r"[а-яё]+", low)
        return "ru" if any(w in RU_FUNC for w in words) and not any(w in NOT_RU for w in words) else None    # 'на · в · и' also exist in other Slavic languages — a word that indicates Russian must be present
    if n["lat"] * 2 >= total and n["lat"] >= 3:
        low = text.lower()
        accented = any(c in low for c in "àâäáãåçéèêëíìîïñóòôöõúùûüßœæøłąęśźżćńşğıțșăđ¿¡")
        words = re.findall(r"[^\W\d_]+", low) if accented else re.findall(r"[a-z']+", low)       # with diacritic letters, take whole words (so 'jalapeño' is not cut into 'jalape' + 'o')
        strong = sum(w in EN_STRONG or (len(w) >= 5 and w.endswith("ing")) for w in words)      # -ing forms are English (holding · carrying · wearing)
        weak = sum(w in EN_WEAK for w in words)
        other = sum(w in OTHER_FUNC for w in words)
        if strong == 0 or other >= strong:
            return None
        if accented:                                          # 'café' · 'jalapeño' inside an English sentence — only when it is clearly English (two or more function words, no function words of other languages)
            return "en" if strong >= 2 and other == 0 else None
        return "en" if strong >= 2 or (strong + weak) * 3 >= len(words) else None
    return None


def _import_spacy():
    """Import spaCy. thinc also imports torch if it is installed — the ops server already has torch loaded, so it costs nothing more.
    (Hiding torch as 'absent' during the import is not used: if another thread tried to import torch in between and failed, that state would stick.)"""
    import spacy
    return spacy


def load(lang: str):
    """The analyzer of that language → (analyzer or None, reason). Loaded on the first call (about 1 s — spaCy itself about 100 MB, models: English about 20 MB · Russian 160 MB · Japanese 310 MB · Chinese 330 MB).
    At most KEEP stay loaded (the least recently used one is unloaded). With EFANTAS_MORPH=off nothing is loaded. A failure is retried after RETRY_S.
    For Russian the lemma dictionary (its data is CC BY-SA) is not installed, so it is loaded without the lemmatizer."""
    if lang not in MODELS:
        return None, i18n.source_text(i18n.Msg("morph_ud.load.not_checked"))
    import time
    with _LOCK:
        got = _NLP.get(lang)
        if got is not None and (got[0] is not None or time.time() - got[2] < RETRY_S):
            if got[0] is not None:
                if lang in _USED:
                    _USED.remove(lang)
                _USED.append(lang)
            return got[0], got[1]
        if off():
            _NLP[lang] = (None, "EFANTAS_MORPH=off", time.time())
            return None, "EFANTAS_MORPH=off"
        try:
            spacy = _import_spacy()
            nlp = spacy.load(MODELS[lang], exclude=["ner"] + (["lemmatizer"] if lang == "ru" else []))
            _NLP[lang] = (nlp, None, time.time())
            _USED.append(lang)
            while len(_USED) > KEEP:                                   # unload the least recently used analyzer (it is loaded again when that language comes next)
                old = _USED.pop(0)
                _NLP.pop(old, None)
                _DOC.pop(old, None)
        except Exception as e:                                         # noqa: BLE001 — not installed or cannot be loaded: that language is not checked
            err = f"{type(e).__name__}: {str(e)[:120]}"                 # also keep the exception text separately — the capability list inserts it as a value when giving the reason in another language
            _NLP[lang] = (None, i18n.source_text(i18n.Msg("morph.unavailable.load_failed", name=str(MODELS[lang]), error=str(err))), time.time(), err)
        return _NLP[lang][0], _NLP[lang][1]


def load_failure(lang: str):
    """If loading failed, (reason text, exception text or None) — read under a single lock (reading in two steps would let the first failure of another thread slip in between).
    When not loaded because it is turned off, there is no exception text (reason text 'EFANTAS_MORPH=off'). None when loaded · not loaded yet"""
    with _LOCK:
        got = _NLP.get(lang)
    return None if got is None or got[0] is not None else (got[1], got[3] if len(got) > 3 else None)


def load_error(lang: str):
    """Why loading the analyzer of that language failed (None if it did not) — so the capability list does not just say 'installed'"""
    with _LOCK:
        got = _NLP.get(lang)
    return got[1] if got is not None and got[0] is None else None


def installed(lang: str) -> tuple:
    """Is the analyzer package installed — checked without loading the model (goes into the capability list) → (name, version or None). Japanese also needs GiNZA and the Sudachi dictionary"""
    import importlib.metadata as md
    name = MODELS.get(lang)
    try:
        ver = md.version(name.replace("_", "-")) if name else None
        for need in (("ginza", "sudachipy", "sudachidict-core") if lang == "ja" else ("spacy-pkuseg",) if lang == "zh" else ()):
            md.version(need)
        return name, ver
    except Exception:                                                  # noqa: BLE001
        return name, None


def _t2s(text: str) -> str:
    """Traditional → Simplified (character by character, so the length is the same). Unchanged without OpenCC"""
    with _LOCK:
        if not _T2S[1]:
            _T2S[1] = True
            try:
                import opencc
                _T2S[0] = opencc.OpenCC("t2s")
            except Exception:                                          # noqa: BLE001
                _T2S[0] = None
    if _T2S[0] is None:
        return text
    conv = _T2S[0].convert(text)
    return conv if len(conv) == len(text) else text


def noun_modifiers(lang: str, text: str, names: set, single_target: bool = False, extra_words: int = 0) -> list | None:
    """Return, as phrases, the words in the request text that narrow names (the names for the target, lower case). None without an analyzer for that language.
    extra_words: the number of extra words when the concept name of the target has several words ('police car' → 1) — when the name is not found in the request text, that many preceding modifiers count as part of the name."""
    nlp, _ = load(lang)
    if nlp is None:
        return None
    if not isinstance(text, str) or not text.strip():
        return []
    text = text[:MAX_TEXT]
    if any(0xD800 <= ord(ch) <= 0xDFFF for ch in text):          # the analyzer cannot read unpaired surrogates (UnicodeEncodeError) — replace them with spaces (length unchanged)
        text = "".join(" " if 0xD800 <= ord(ch) <= 0xDFFF else ch for ch in text)
    src, names = text, {str(n).lower() for n in (names or ()) if n}
    rule = rules(lang)
    parse = text
    if lang == "zh":
        parse = _t2s(text)
        names = {_t2s(n) for n in names}
    prep = getattr(rule, "prepare", None)                       # per-language cleanup: all-caps text to lower case (English · Russian) · the traditional 著 (Chinese) — used only when the length stays the same
    if prep is not None:
        fixed = prep(parse)
        if isinstance(fixed, str) and len(fixed) == len(parse):
            parse = fixed
    with _RUN[lang]:
        hit = _DOC.get(lang)
        if hit is not None and hit[0] == parse:
            doc = hit[1]
        else:
            doc = nlp(parse)
            _DOC[lang] = (parse, doc)
    if len(doc) > MAX_TOKENS:                                   # text with this many tokens is not one request written by a person (thousands of emoji · symbols) — not checked
        return []
    found = rule.modifiers(lang, doc, src if len(src) == len(parse) else parse, names, single_target, extra_words)
    out = []
    for w in found:                                              # phrases are shown to the user as is — on one line, not too long
        w = re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\u202a-\u202e\u2066-\u2069]", " ", str(w))).strip()
        if w and w not in out:
            out.append(w if len(w) <= MAX_PHRASE else w[:MAX_PHRASE].rstrip() + "…")
    return out
