"""morph.py — finds 'modifiers before the target' in request sentences by morphological analysis.

Why: the interpreting LLM sometimes counts all cars instead of writing the modifier 'parked' of 'how many parked cars?' as a condition. The server states that such words were 'not reflected'
(interpret.uncovered_modifiers). At first it looked at word shapes (a word ending in the final consonant n is a modifying form) and word lists, but that leaked both ways — it took nouns (photo · during) · adverbs (first) ·
the ending -myeon (if) · contracted pronouns (this one) for modifiers, and missed words written together (parked-car) and stacked modifiers (fallen red bicycle). Looking at parts of speech removes that guessing:
if what comes right before the target name is a predicate ending in an adnominal ending (ETM), that predicate is a modifier.

Korean only for now (Kiwi — kiwipiepy, Apache-2.0). If the analyzer is not installed it returns None and the caller falls back to the shape check.
For other languages the usable analyzers and licenses differ by language.
The Korean stems, forms and word lists the rules compare with are in tasks/lang/ko/morph.json (the code only reads them, under the same names in lower case);
the Korean examples behind the comments of this file are in tasks/lang/ko/morph.md.

Measured (five sentence sets — target names given both as the request's words and as English names. false alarms / misses, shape check → analyzer):
  220 sentences written blind: 1 · 35 → 0 · 2   |  159 sentences written blind after the fix was settled: 0 · 18 → 0 · 2
  669 sentences written to break it (shape-check side): 1 · 48 → 1 · 17   |  542 sentences written to break it (analyzer side): 41 · 77 → 24 · 18
  Ordinary sentences give no false alarms (0/183 in the two blind sets). The remaining false alarms are in sentences written to break it (a person shown on screen · more than 10 people).
One analysis takes about 0.1ms; the model is loaded on the first call (about 0.6 s · about 320MB of memory).

Remaining limits (not decidable by part of speech): modification by nouns (striped cat · illegally parked vehicle), conditions stated as predicates (how many cars are parked?),
short sentences the analyzer misreads ('running' in 'the other running cars too' read as an adverb).
"""
from __future__ import annotations

import os
import threading

from . import attributes, i18n, langdata

_LOCK = threading.Lock()
COLOR_NOUNS = {k for k in attributes.COLOR if not k.isascii()}      # nouns naming colors (white · red …) — colors are checked by the attribute vocabulary check
_KIWI: list = [None, None]                  # [analyzer, failure reason] — loaded only once
_KO = langdata.load("ko", "morph")          # the Korean stems · determiners · nouns below (tasks/lang/ko/morph.json, keys = these names in lower case; examples: tasks/lang/ko/morph.md)

# predicates (stems) that do not modify the target but mean 'is there · is seen · was captured · passes by'. They are stems, not surface forms, so not every inflected form is listed.
EXIST = set(_KO["exist"])
MOVING = set(_KO["moving"])                 # still mean being there even with the progressive '-go itneun' (-ing) attached
TRANS = set(_KO["trans"])                   # with an object they are actions (looking at a phone · taking photos), without one 'seen earlier · that I took'
PAST_REF = set(_KO["past_ref"])             # 'the person you recognized' · 'the car mentioned earlier' — referring words only in the past form (-n) without an object
HERE_AUX = set(_KO["here_aux"])             # shown · captured · contained (with '-eo itneun') — mean being there
PASS_STEM = set(_KO["pass_stem"])           # words that sit in between — look further before them
PASS_MM = set(_KO["pass_mm"])
DESC_MM = set(_KO["desc_mm"])               # determiners (MM) that modify the target
TIME_ADV = set(_KO["time_adv"])
COUNT_NOUN = set(_KO["count_noun"])         # 'the number of parked cars' — even with these after it, the modifier belongs to the target
PLACE_NOUN = set(_KO["place_noun"])
NAME_TAIL = COUNT_NOUN | PLACE_NOUN | set(_KO["name_tail"])        # written attached to the target name it is still that target: 'among parked cars' · 'next to the fallen person'
NAME_SUFFIX = set(_KO["name_suffix"])
INTERROG = set(_KO["interrog"])
MEDIUM = set(_KO["medium"])
DEGREE = set(_KO["degree"])
ME = set(_KO["me"])
ASK_STEM = set(_KO["ask_stem"])             # predicates of sentences asking about the target ('is there …?' · 'can you see …?')
FALLBACK_HEAD = set(_KO["fallback_head"])
NUMERAL_MM = set(_KO["numeral_mm"])
MAX_TEXT = 2000
# single Kiwi forms (stems without -da · endings · particles · determiners) the rules below compare with — same file, same names in lower case
CAMERA_WORDS = tuple(_KO["camera_words"])   # camera names added to the analyzer's dictionary: cam · home cam · pet cam · webcam · body cam · action cam · dashcam
NEG_ADV = tuple(_KO["neg_adv"])             # the adverbs 'not' · 'cannot' (MAG)
TOPIC_PARTICLE = _KO["topic_particle"]      # the topic particle -neun (JX)
DEFAULT_LINK = _KO["default_link"]          # the connective ending -eo, recorded where the analyzer gave none
BE_STEM = _KO["be_stem"]                    # the stem of itda (to be there) — also the auxiliary of '-eo itda' (a resulting state) · '-go itda' (progressive)
MOTION_AUX = tuple(_KO["motion_aux"])       # go · come · go around after another verb with -go (taking along · bringing)
LIGHT_VERBS = tuple(_KO["light_verbs"])     # the stems of hada (to do) · doeda (to become) attached to a noun
INDEFINITE = _KO["indefinite"]              # the ending -n-ga of 'something' · 'someone' (not a question)
ADVERBIAL_LINK = tuple(_KO["adverbial_link"])   # the connective ending -ge, which does not close the clause
SUBJECT_PASS = tuple(_KO["subject_pass"])   # PASS_STEM words that take their own subject: many · same · different
NOUN_PASS = tuple(_KO["noun_pass"])         # PASS_STEM words that take a bare noun before them: many · same
PAST_ADNOMINAL = tuple(_KO["past_adnominal"])   # the past adnominal ending -n / -eun
EO_LINKS = tuple(_KO["eo_links"])           # the connective endings -eo · -a · -yeo
PROGRESSIVE_LINK = _KO["progressive_link"]  # the connective ending -go
BE_STEMS = tuple(_KO["be_stems"])           # the stems of itda · eopda (to be there · not to be there)
SUFFIX_JEOK = _KO["suffix_jeok"]            # the suffix -jeok (-ic)
COLOR_WORDS = tuple(_KO["color_words"])     # the nouns for 'color'
PRESENT_ADNOMINAL = _KO["present_adnominal"]    # the present adnominal ending -neun (ETM)
AUX_JI = _KO["aux_ji"]                      # the auxiliary jida (to become · passive)
SEEN_STEM = _KO["seen_stem"]                # the stem of boida (to be seen · to look)
LIKE_PARTICLE = _KO["like_particle"]        # the particle cheoreom (like)
GO_COME = tuple(_KO["go_come"])             # the stems of go · come · come out
FROM_TOWARD = tuple(_KO["from_toward"])     # the particles eseo (from) · euro · ro (toward)
HOW_MANY = _KO["how_many"]                  # myeot (how many)
WHO = _KO["who"]                            # nugu (who)
HAN = _KO["han"]                            # han: the numeral 'one' or the adnominal form of hada


def _kiwi():
    """The Kiwi analyzer (None if missing). The typo dictionary · multi-word dictionary are not loaded — this check gives the same results and memory goes 510 → 320MB (measured)."""
    if _KIWI[0] is None and _KIWI[1] is None:
        with _LOCK:
            if _KIWI[0] is None and _KIWI[1] is None:
                try:
                    if (os.environ.get("EFANTAS_MORPH") or "").strip().lower() in ("off", "0", "no", "false"):      # same values as morph_ud.off
                        raise RuntimeError(KIWI_OFF_ERROR.split(": ", 1)[1])
                    from kiwipiepy import Kiwi
                    kw = Kiwi(load_typo_dict=False, load_multi_dict=False, num_workers=1)
                    for w in CAMERA_WORDS:      # camera names the analyzer does not know — it reads 'cam' as an inflection of the verb 'to dig' (they serve as anchors when telling the background apart)
                        kw.add_user_word(w, "NNG")
                    _KIWI[0] = kw
                except Exception as e:                                # noqa: BLE001 — if missing or the model cannot be loaded, fall back to the shape check
                    _KIWI[1] = f"{type(e).__name__}: {str(e)[:160]}"
    return _KIWI[0]


KO = langdata.load("ko", "morph")["texts"]   # Korean texts kept verbatim
KIWI_OFF_ERROR = KO["analyzer off error"] if i18n.DEFAULT == i18n.KO else i18n.t("morph.unavailable.off_error", lang=i18n.DEFAULT)   # the reason left when the analyzer was turned off and not loaded
                                              # (exception text, in the server's language) — the capability list recognizes only this text and renders it in the request language


def status(msgs: bool = False) -> dict:
    """Which analyzer is installed for each language — checks only the packages without loading models (goes into the capability list).
    msgs: give reasons as sentences carrying the same source text (when the capability list renders them in the request language) — otherwise the source text (as now). Exception text from loading is left as-is."""
    def why(text, msg):                                               # the Korean side is the Korean (a Korean reader of an English server), on a Korean server the text itself
        return i18n.forms(text if i18n.DEFAULT == i18n.KO else msg.text(i18n.KO), msg) if msgs else text
    import importlib.metadata as md
    try:
        ver = md.version("kiwipiepy")
    except Exception:                                                 # noqa: BLE001
        ver = None
    ok = bool(ver) and not _KIWI[1]
    out = {"ko": {"analyzer": "kiwipiepy" if ver else None, "version": ver, "available": ok,
                  "why_unavailable": None if ok else (why(_KIWI[1], i18n.Msg("morph.unavailable.off_error")) if _KIWI[1] == KIWI_OFF_ERROR else _KIWI[1]
                                                       or why(i18n.source_text(i18n.Msg("morph.unavailable.kiwi_missing")), i18n.Msg("morph.unavailable.kiwi_missing")))}}
    from . import morph_ud
    off = morph_ud.off()
    if off and out["ko"]["available"]:
        out["ko"].update(available=False, why_unavailable=why(i18n.source_text(i18n.Msg("morph.unavailable.off_shape")), i18n.Msg("morph.unavailable.off_shape")))
    try:
        spacy_ver = md.version("spacy")
    except Exception:                                                 # noqa: BLE001
        spacy_ver = None
    for lang in morph_ud.MODELS:                                      # check whether the packages are installed (models are not loaded). If loading failed before, include that reason
        name, v = morph_ud.installed(lang)
        got = morph_ud.load_failure(lang)                             # a loading failure reason becomes a sentence carrying the same source text (the exception text is a value) — read in one go
        failed = None if got is None else got[0] if got[1] is None else why(got[0], i18n.Msg("morph.unavailable.load_failed", name=str(name), error=str(got[1])))
        good = bool(v) and bool(spacy_ver) and not off and not failed
        out[lang] = {"analyzer": name if v else None, "version": v, "available": good,
                     "why_unavailable": None if good else ("EFANTAS_MORPH=off" if off else failed or why(i18n.source_text(i18n.Msg("morph.unavailable.model_missing", name=str(name))),
                                                                                                 i18n.Msg("morph.unavailable.model_missing", name=str(name))))}
    return out


def lang_of(text) -> str | None:
    """Language of the request sentence (ko · en · zh · ru · ja) — told apart by script. None if undecidable"""
    from . import morph_ud
    return morph_ud.lang_of(text)


def other_noun_modifiers(lang: str, text: str, names: set, single_target: bool = False, extra_words: int = 0) -> list | None:
    """Words that narrow the target in non-Korean request sentences (English · Chinese · Russian · Japanese) — by dependency parsing (morph_ud). None if no analyzer"""
    from . import morph_ud
    try:
        return morph_ud.noun_modifiers(lang, text, names, single_target, extra_words)
    except Exception:                                                 # noqa: BLE001 — an analyzer error must not kill the interpretation
        return None


def capture_context(text) -> list:
    """Parts of the request sentence that state where · when the photo · video was taken → [(start, end)] (character positions). Korean only — [] if there is no analyzer or for other languages (morph_ctx)"""
    kw = _kiwi() if has_hangul(text) else None
    if kw is None:
        return []
    from . import morph_ctx
    try:
        text = text[:MAX_TEXT]
        with _LOCK:
            toks = kw.tokenize(text)
        return morph_ctx.capture_context(toks, text)
    except Exception:                                                 # noqa: BLE001
        return []


def scene_narrowing(text, ctx=()) -> list:
    """Words in the request sentence that narrow the target by place · time within the scene → [phrases]. Korean only. ctx: the spans from capture_context (inside them is background)"""
    kw = _kiwi() if has_hangul(text) else None
    if kw is None:
        return []
    from . import morph_ctx
    try:
        text = text[:MAX_TEXT]
        with _LOCK:
            toks = kw.tokenize(text)
        return morph_ctx.scene_narrowing(toks, text, tuple(ctx))
    except Exception:                                                 # noqa: BLE001
        return []


def has_hangul(text) -> bool:
    return isinstance(text, str) and any("\uac00" <= ch <= "\ud7a3" for ch in text)       # Hangul syllables (U+AC00–U+D7A3)


def _did(toks, j):
    """Where the phrase starts when HAN is not the number 'one' but the adnominal form of hada (to do · to wear) (otherwise None): 'a dog wearing a leash' · 'a person not wearing a mask'.
    Checked only when a noun with an object particle (JKO) comes before — without the particle ('one woman') it cannot be told whether it is a number. Examples: tasks/lang/ko/morph.md"""
    k = j - 1
    if k >= 0 and toks[k].tag == "MAG" and toks[k].form in NEG_ADV:
        k -= 1
    if k >= 1 and toks[k].tag == "JKO" and toks[k - 1].tag.startswith(("NN", "SL")):
        return k - 1
    return None


def _repair_topic(kw, text, toks, guard):
    """When the analyzer reads the predicate of 'a crying child' · 'children playing' as noun + the topic particle (JX): if another analysis (among the top five) reads the same span as predicate + adnominal form, that analysis is used.
    Only stems with the final consonant l (cry · play · doze · push) — without that restriction it turns 'the sun is behind the person' · 'no car behind?' into predicates.
    If the noun is a target name · a noun for the photo, it is left alone ('the dog is next to the person'). Examples: tasks/lang/ko/morph.md"""
    hit = None
    for n in range(len(toks) - 2):
        a, b, c = toks[n], toks[n + 1], toks[n + 2]
        if b.tag == "JX" and b.form == TOPIC_PARTICLE and a.start + a.len == b.start and a.tag in ("NNG", "NNP", "MAG") and a.form not in guard \
                and c.tag.startswith(("NNG", "NNP", "SL")) and c.start > b.start + b.len:
            hit = (a.start, b.start, b.len)
            break
    if hit is None:
        return toks
    with _LOCK:
        alts = kw.analyze(text, top_n=5)
    for cand, _score in alts[1:]:
        for m in range(1, len(cand)):
            if cand[m].tag == "ETM" and cand[m].start == hit[1] and cand[m].len == hit[2] and cand[m - 1].tag.startswith("VV") and cand[m - 1].start == hit[0]:
                stem = cand[m - 1].form
                if stem and "\uac00" <= stem[-1] <= "\ud7a3" and (ord(stem[-1]) - 0xAC00) % 28 == 8:     # Hangul syllables (U+AC00–U+D7A3); final consonant 8 = l
                    return cand
                return toks
    return toks


def _clause(toks, j, text, context_nouns, counted=False, asked_what=False):
    """When toks[j] is an adnominal ending, examines its predicate → ("mod", phrase, where the phrase starts) | ("pass", where to look next) | None (not a modifier)
    counted: a count noun (number · count) follows the target name · asked_what: the copula 'is it' follows the target name ('what is that person doing?'). Examples of each branch: tasks/lang/ko/morph.md"""
    k = j - 1
    while k >= 1 and toks[k].tag == "EP":
        k -= 1                                                        # had parked · had fallen · wore (honorific) — tense · honorific endings are skipped
    aux = []                                                          # (auxiliary predicate (VX), connective ending (EC)) — nearest to the ending first
    while k >= 1 and toks[k].tag == "VX":
        if toks[k - 1].tag == "EC" and k >= 2:
            aux.append((toks[k].form, toks[k - 1].form)); k -= 2
        elif toks[k - 1].tag.startswith(("VV", "VA", "XSV", "XSA")):
            aux.append((toks[k].form, DEFAULT_LINK)); k -= 1          # a form missing the connective ending: a misspelled 'parked'
        else:
            break
    if not aux and k >= 1 and toks[k].form == BE_STEM and toks[k].tag.startswith(("VV", "VA")) \
            and toks[k - 1].tag.startswith(("VV", "XSV")) and toks[k - 1].start + toks[k - 1].len == toks[k].start:
        aux.append((BE_STEM, DEFAULT_LINK)); k -= 1                   # when the analyzer reads that misspelled 'parked' as become/VV + be/VV
    if k >= 2 and toks[k].tag.startswith("VV") and toks[k].form in MOTION_AUX and toks[k - 1].tag == "EC" and toks[k - 2].tag.startswith("VV"):
        aux.append((toks[k].form, toks[k - 1].form)); k -= 2          # taking along · bringing — the earlier predicate is the main predicate
    if k < 0 or not toks[k].tag.startswith(("VV", "VA", "XSV", "XSA", "VCP", "VCN", "VX")):
        return None
    head, stem, tag = k, toks[k].form, toks[k].tag
    if tag.startswith("VV") and tag != "VV-R" and stem in LIGHT_VERBS and k >= 1 and toks[k - 1].tag.startswith("NN") and toks[k - 1].start + toks[k - 1].len == toks[k].start:
        head, stem = k - 1, toks[k - 1].form + toks[k].form           # when the analyzer reads an attached noun + doe (parking + become) as doe/VV
    if tag in ("XSV", "XSA") and k >= 1 and toks[k - 1].tag.startswith(("NN", "XR", "MAG")):
        head, stem = k - 1, toks[k - 1].form + toks[k].form           # parking + become · exact + do (noun + verb stem)
    prev = toks[head - 1] if head >= 1 else None
    start, begin = toks[head].start, head
    if asked_what:
        for b in range(head - 1, max(head - 4, -1), -1):              # 'what is that person doing?' · 'what does the car look like?' — questions about the target, not modifiers
            tb = toks[b]
            if tb.form in INTERROG and tb.tag.startswith(("NP", "MM", "MAG", "VA")):
                if not (b + 2 < len(toks) and toks[b + 1].tag == "VCP" and toks[b + 2].form.endswith(INDEFINITE)):      # 'something' · 'someone' are not questions
                    return None
            if tb.tag in ("ETM", "EF", "SF") or (tb.tag == "EC" and tb.form not in ADVERBIAL_LINK):
                break
    if stem in PASS_STEM and not aux:
        if stem in SUBJECT_PASS and prev is not None:
            if prev.tag == "JKS" and head >= 2 and toks[head - 2].tag in ("NNG", "NNP") and toks[head - 2].form not in context_nouns:
                b = head - 2
                return ("mod", text[toks[b].start:toks[j].start + toks[j].len].strip(), b)      # with a lot of luggage · of the same color
            if prev.tag in ("NNG", "NNP") and prev.form not in context_nouns and prev.form not in DEGREE and stem in NOUN_PASS:
                return ("mod", text[prev.start:toks[j].start + toks[j].len].strip(), head - 1)   # old · toy-like
        return ("pass", head - 1)
    if stem in PAST_REF and not aux and toks[j].form in PAST_ADNOMINAL and toks[k + 1] is toks[j] \
            and not (prev is not None and (prev.tag == "JKO" or (prev.tag.startswith("NN") and prev.form not in context_nouns))):
        return None                                                   # the detected vehicle · the car mentioned earlier (a speaking person · the person who filmed the car stay modifiers)
    resultative = any(a == BE_STEM and e in EO_LINKS for a, e in aux)
    progressive = any(a == BE_STEM and e == PROGRESSIVE_LINK for a, e in aux)
    if (stem in BE_STEMS and not aux) or tag == "VCN":
        if prev is not None and prev.tag in ("JKS", "JKC") and head >= 2 and toks[head - 2].tag.startswith(("NN", "SL")) and toks[head - 2].tag != "NNB":
            start, begin = toks[head - 2].start, head - 2             # without a plate · with luggage · not red
        elif prev is not None and prev.tag.startswith("NN") and prev.tag != "NNB" and prev.form not in context_nouns:
            start, begin = prev.start, head - 1                       # alone · ownerless (not the bound nouns of 'can see' · 'have seen')
        elif prev is not None and prev.tag == "MAG" and prev.form not in TIME_ADV:
            start, begin = prev.start, head - 1                       # together · standing still
        else:
            return None                                               # in the photo · here · present now
    elif tag == "VCP":
        b = head - 1
        if b >= 0 and toks[b].tag in ("XSN", "NNB") and b >= 1 and toks[b - 1].tag.startswith(("NN", "XR", "SL")):
            if toks[b].form == SUFFIX_JEOK and counted:
                return None                                           # the approximate number of people · the overall number of vehicles — modifies the count noun (number)
            b -= 1                                                    # being parked · exotic
        if b >= 0 and toks[b].tag.startswith(("NN", "SL", "XR", "SN")):
            if toks[b].form in COLOR_NOUNS or toks[b].form in COLOR_WORDS:
                return None                                           # a car that is white · a car of what color — colors are checked by another check
            start, begin = toks[b].start, b                           # from the noun before, not just the copula: 'being parked'
    elif stem in EXIST:
        obj = prev is not None and (prev.tag == "JKO" or (prev.tag.startswith("NN") and prev.form not in context_nouns))
        if prev is not None and not obj and stem in TRANS:
            obj = prev.tag == "SL" or (prev.tag.startswith("NN") and prev.tag != "NNB" and toks[j].form == PRESENT_ADNOMINAL)       # watching TV · taking photos — an action happening now
        if stem in TRANS and obj:
            start, begin = (toks[head - 2].start, head - 2) if prev.tag == "JKO" and head >= 2 else (prev.start, head - 1)      # looking at a phone · taking a photo
        elif progressive and stem not in MOVING:
            pass                                                      # going · looking
        elif aux and not progressive and not resultative and len(aux) > (1 if any(a == AUX_JI for a, _ in aux) else 0):
            pass                                                      # gone away · found for someone — with another auxiliary predicate attached it does not mean being there
        elif not aux and stem not in TRANS and prev is not None and prev.tag == "JKS" and head >= 2 \
                and toks[head - 2].tag in ("NNG", "NNP") and toks[head - 2].form not in context_nouns:
            start, begin = toks[head - 2].start, head - 2             # face visible · plate visible · filled with water · cracked — the predicate has its own subject
        elif not aux and stem == SEEN_STEM and prev is not None and prev.tag == "EC" and prev.form in EO_LINKS and head >= 2 \
                and toks[head - 2].tag.startswith(("VA", "VV", "XSA", "XSV")):
            b = head - 2
            if toks[b].tag.startswith("XS") and b >= 1:
                b -= 1
            start, begin = toks[b].start, b                           # looking angry · looking tired
        elif not aux and stem == SEEN_STEM and prev is not None and prev.tag == "JKB" and prev.form == LIKE_PARTICLE and head >= 2:
            start, begin = toks[head - 2].start, head - 2             # looking like police
        elif not aux and stem in GO_COME and prev is not None and prev.tag == "JKB" and prev.form in FROM_TOWARD \
                and head >= 2 and toks[head - 2].tag.startswith(("NN", "SL")) and toks[head - 2].form not in MEDIUM:
            start, begin = toks[head - 2].start, head - 2             # coming out of a building · going left (places other than the photo · video · screen)
        else:
            return None                                               # seen on screen · caught on camera · seen earlier · being shown
    elif stem in HERE_AUX and resultative:
        return None                                                   # shown in the photo · inside a box
    w = text[start:toks[j].start + toks[j].len].strip()
    return ("mod", w, begin) if w else None


_LAST: list = [None, None, None]            # [text, guarded names (left untouched), morphemes] — not re-analyzed for each target of one request


def _tokens(kw, text, guard):
    key = frozenset(guard)
    with _LOCK:
        if _LAST[0] == text and _LAST[1] == key:
            return _LAST[2]
        toks = kw.tokenize(text)
    toks = _repair_topic(kw, text, toks, guard)
    with _LOCK:
        _LAST[:] = [text, key, toks]
    return toks


def ko_noun_modifiers(text: str, names: set, single_target: bool = False, context_nouns: frozenset | set = frozenset(), other_names: frozenset | set = frozenset()) -> list | None:
    """Returns, as phrases, the modifiers before names (the names used for the target, lower case) in a Korean request sentence. None if there is no analyzer.
    single_target: a task with only one target — if the name is not found in the request sentence (the model wrote 'man' as person), the modified noun is taken as the target.
    context_nouns: nouns referring not to the target but to the photo · place · time (photo · screen · here …) · other_names: names of the other targets (not touched when fixing the analysis).
    Examples of each branch: tasks/lang/ko/morph.md"""
    kw = _kiwi()
    if kw is None:
        return None
    if not isinstance(text, str) or not text.strip():
        return []
    text = text[:MAX_TEXT]
    toks = _tokens(kw, text, set(names) | set(context_nouns) | set(other_names))
    low = text.lower()
    at_start, at_end = {}, {}
    for n, tk in enumerate(toks):
        at_start.setdefault(tk.start, n)                              # if morphemes overlap on one character (a stem and an ending written as one syllable), the first one is the head of the word
        if tk.len:
            at_end[tk.start + tk.len] = n                             # so a zero-length morpheme (the copula of 'it is a cat') does not overwrite the end of the name
    spans = set()
    for name in names:
        if not name:
            continue
        p = low.find(name)
        while p >= 0:
            e = p + len(name)
            if e in at_end:
                i1 = at_end[e]
                if p in at_start:
                    spans.add((at_start[p], i1))
                elif len(name) >= 2 and not name.isascii() and toks[i1].tag.startswith("NN") and toks[i1].start < p:
                    spans.add((i1, i1))                               # stray cat · police vehicle — one word ending in a name of two or more characters
            p = low.find(name, p + 1)
    if any(toks[a].tag in ("NNG", "NNP", "SL") for a, _ in spans):
        num = lambda t: t.tag in ("SN", "NR") or (t.tag == "MM" and t.form in NUMERAL_MM)   # noqa: E731
        spans = {(a, b) for a, b in spans if not (toks[a].tag == "NNB" and a >= 1 and num(toks[a - 1]))}          # the word for 'dog' in 'one ball' is a counter word
    if not spans and single_target:
        asked = None
        for n in range(len(toks) - 1):                                # the asked-about name: 'how many staff' · 'how many taxis'
            m = n + 1
            if toks[m].tag in ("JX", "JKS") and m + 1 < len(toks):
                m += 1
            if toks[n].tag.startswith(("NNG", "NNP", "SL", "XSN")) and toks[m].form == HOW_MANY and m + 1 < len(toks) and toks[m + 1].tag == "NNB":
                asked = n
        for n in range(1, len(toks)):
            head_ok = toks[n].tag.startswith(("NNG", "NNP", "SL")) or (toks[n].tag == "NNB" and toks[n].form in FALLBACK_HEAD) or (toks[n].tag == "NP" and toks[n].form == WHO)
            if not (toks[n - 1].tag == "ETM" and head_ok and toks[n].form not in context_nouns):
                continue
            e = n
            while e + 1 < len(toks) and toks[e + 1].tag.startswith(("NN", "XSN")) and toks[e + 1].start == toks[e].start + toks[e].len:
                e += 1
            while e + 1 < len(toks) and toks[e + 1].tag.startswith(("NNG", "NNP")) and toks[e + 1].form not in PLACE_NOUN:
                e += 1                                                # noun groups written with spaces: weekend photo · parking spot — judged by the last noun
            if toks[e].form in context_nouns:
                continue                                              # a [photo] from last weekend · in a [video] from last month
            nx = toks[e + 1] if e + 1 < len(toks) else None
            nx2 = toks[e + 2] if e + 2 < len(toks) else None
            if nx is not None:
                if nx.tag in ("JKB", "JKG") or (nx.tag.startswith("NN") and nx.form in PLACE_NOUN):
                    continue                                          # in a wide parking lot · of a big building · on a high shelf — a place, not a target
                if nx.tag == "VCP" and nx2 is not None and nx2.tag == "EC":
                    continue                                          # on a cloudy day · as it is a dark night — clauses stating the background
                if nx.tag in ("SF", "SP") and nx2 is not None:
                    continue                                          # 'good morning[!] how many guests …'
                if nx.tag in ("XSV", "XSA"):
                    continue                                          # 'a quick answer please'
                if nx.tag.startswith(("VV", "VA")) and nx.form not in ASK_STEM:
                    continue                                          # there was a loud noise · carrying a big bag
                if asked is not None and not (n <= asked <= e + 1):
                    continue                                          # a separate asked-about name exists: 'many parked cars, but [how many staff]'
            spans.add((n, e))
    out = []
    for i0, i1 in sorted(spans):
        before = toks[i0 - 1] if i0 >= 1 else None
        if not toks[i0].tag.startswith(("NN", "SL", "NP")) and not (before is not None and before.tag in ("ETM", "MM")):
            continue                                                  # non-noun uses ('kicking a ball', where 'kick' is written like 'car') — after an adnominal form it is taken as a noun (the analyzer reads 'is there a car with its door open' with the verb 'to kick')
        nxt = toks[i1 + 1] if i1 + 1 < len(toks) else None
        if nxt is not None and ((nxt.tag == "XSN" and nxt.form not in NAME_SUFFIX)
                                or (nxt.tag.startswith("NN") and nxt.start == toks[i1].start + toks[i1].len and nxt.form not in NAME_TAIL)):
            continue                                                  # for vehicles · doghouse — the front part of another word
        counted = nxt is not None and nxt.tag.startswith("NN") and nxt.form in COUNT_NOUN
        asked_what = toks[i1].tag == "VCP" or (nxt is not None and nxt.tag == "VCP")      # 'is it a … person?' · 'is it a … car?' (after a vowel the copula has zero length, so it overlaps the end of the name)
        j = i0 - 1
        for _ in range(5):                                            # follow stacked modifiers to the left: a parked old truck · a fallen red bicycle
            while j >= 0:
                t = toks[j]
                if (t.tag == "MM" and t.form in PASS_MM and not (t.form == HAN and _did(toks, j) is not None)) or t.tag in ("SN", "NR"):
                    j -= 1                                            # [all] parked cars · [one] fallen person
                elif t.tag in ("NNG", "NNP") and t.form in COLOR_NOUNS:
                    j -= 1                                            # a parked [white] car
                elif t.tag in ("NNG", "NNP", "SL") and t.start + t.len == toks[j + 1].start and t.form not in context_nouns:
                    j -= 1                                            # a parked [compact]car — a compound noun written together
                elif t.tag == "NP" and t.form in ME:
                    j -= 1                                            # [our] puppy that fell
                elif t.tag == "JKG" and j >= 1 and toks[j - 1].tag == "NP" and toks[j - 1].form in ME:
                    j -= 2                                            # [my] parked car
                elif t.tag == "JKG" and j >= 2 and toks[j - 1].tag == "NNB" and (toks[j - 2].tag in ("SN", "NR") or (toks[j - 2].tag == "MM" and toks[j - 2].form in PASS_MM)):
                    j -= 3                                            # [two] people who fell
                else:
                    break
            if j < 0:
                break
            if toks[j].tag == "MM" and toks[j].form in DESC_MM:
                got = ("mod", toks[j].form, j)
            elif toks[j].tag == "MM" and toks[j].form == HAN and _did(toks, j) is not None:
                b = _did(toks, j)
                got = ("mod", text[toks[b].start:toks[j].start + toks[j].len].strip(), b)
            elif toks[j].tag == "ETM":
                got = _clause(toks, j, text, context_nouns, counted, asked_what)
            else:
                got = None
            if not got:
                break
            if got[0] == "pass":
                j = got[1]
                continue
            if got[1] not in out:
                out.append(got[1])
            j = got[2] - 1                                            # if right before this modifier there is another adnominal form, it also modifies the same target
    return out
