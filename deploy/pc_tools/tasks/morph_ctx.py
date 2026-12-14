#!/usr/bin/env python3
"""Tells apart the 'background' and the 'narrowing inside the scene' of a Korean request, by morphemes (Kiwi).

(a) Background (capture_context): the part that says **when and where** the photo or video was taken. The anchor is a noun pointing at a photo, video or camera —
     'in this parking-lot photo' · 'in the kitchen video from last evening' · 'on the front-door camera' · 'I took this last week,'. Only words attached to that noun count as background.
     Place words without an anchor ('anyone in the kitchen?' · 'the dog in the yard') are not touched — the sentence alone cannot tell which it is.
     The interpretation does not use this part as a condition, zone or time, nor as a reason to ask back (interpret passes it along with the request as a 'Background:' line).
(b) Narrowing inside the scene (scene_narrowing): the position of the target ('that is in front of the door' · 'on the shelf' · 'in the left row') and words that select by time
     ('during the first 10 seconds' · 'after 3 o'clock'). The task spec has no field for these words — if the interpretation silently drops them, the result becomes wider than the request.
     So they are found up front and disclosed when dropped (the verdict is not changed).

Both are checks that rely on word lists (nouns pointing at photos · position words · time units) and parts of speech. They can leak both ways: the background catches 'only sure cases' (only with an anchor),
and the narrowing 'only discloses'.

The Korean words are data: tasks/lang/ko/morph_ctx.json, read through langdata and rebuilt here under the names the rules use. The comments give English glosses;
the Korean examples behind them are in tasks/lang/ko/morph_ctx.md, under the name of the function or word class.
"""
from __future__ import annotations

import re

from . import langdata

_KO = langdata.load("ko", "morph_ctx")      # the Korean word classes (tasks/lang/ko/morph_ctx.json): a list rebuilds a set or a tuple in its order, a string stays a string

MEDIA = set(_KO["media"])                   # nouns pointing at a photo, a video, a screen or a camera — the anchor of the background
MEDIA_STRICT = MEDIA - set(_KO["media_strict_excludes"])    # nouns that are a photo, video or camera by themselves (the rest are told apart by the particle that follows)
CAPTURE = set(_KO["capture"])               # predicates (stems) of shooting, recording, storing, sending or receiving footage
REQUEST = set(_KO["request"])               # predicates (stems) that ask for something to be done, or whether something is there
ASKW = set(_KO["askw"])                     # question words (how many · how much · where · who · what · which · when · why …)
REL = set(_KO["rel"])                       # position nouns (on · in front of · beside · behind · between · near · left · corner · row · lane …)
SIDE = set(_KO["side"])                     # position nouns that name a side or a part of the frame by themselves (left · right · middle · corner · top · bottom …)
WEAK = set(_KO["weak"])                     # a position word only when preceded by a noun, a number or a lead word ('the very' · 'left' · 'right'; examples: tasks/lang/ko/morph_ctx.md)
INSIDE = set(_KO["inside"])                 # 'in · inside · within'
UNIT = set(_KO["unit"])                     # time units (second · minute · hour · o'clock)
TMARK = set(_KO["tmark"])                   # words after a time that make it a selection (during · after · before · over · within · from · until · about …)
TLEAD = set(_KO["tlead"])                   # words before a time that make it a selection (first · last · early · late · recent · morning · evening · now …)
NOUN = ("NNG", "NNP", "NNB", "NR", "SN", "SL", "XSN", "XPN", "MM", "JKG", "SW", "XR")
# ── further lists — each is one closed word class. The rules that use these lists look at the sentence shape ──
DEVICE = set(_KO["device"])                 # recording devices (they can be mounted in front of / on X). The rest of MEDIA are pictures or screens
SHOOT = set(_KO["shoot"])                   # predicates meaning 'to shoot' — their object can only be the footage
THING_VERB = SHOOT | set(_KO["thing_verb_adds"])    # 'the thing that was …' is a photo/video only after verbs like 'shoot' · 'send' (not 'the thing it holds' · 'the thing left' · 'the thing picked')
SEQ = set(_KO["seq"])                       # order words — 'first scene' · 'last cut' select a piece of the video (not where/when it was shot)
ON_IN = set(_KO["on_in"])                   # contained · placed — 'a photo in X' · 'a monitor on X' are objects placed in the scene
COUNTER = set(_KO["counter"])               # counters for devices and pictures — 'how many cameras' counts the noun itself
COUNT_NOUN = set(_KO["count_noun"])         # nouns meaning a number ('the number of monitors')
SHOW_EXTRA = set(_KO["show_extra"])         # predicates meaning 'appears (in the photo/video)' — on top of REQUEST · CAPTURE
PART_NOUN = set(_KO["part_noun"])           # units that divide the flow of a video
SEQ_PART = set(_KO["seq_part"])             # class: parts of a timeline/sequence
BOUND = set(_KO["bound"])                   # nouns that mean only before/after
CLAUSE_T = set(_KO["clause_t"])             # before/after nouns — after a predicate they express time ('after the door closed' · 'before it ends')
TOD = set(_KO["tod"])                       # times of day
TIME_HEAD = set(_KO["time_head"])           # 'time' nouns that head a time phrase ('at quitting time' · 'in the dawn hours' · 'at lunchtime')
TPOINT = set(_KO["tpoint"])                 # a point or a span in the flow ('the 1 min 15 s point' · 'the 30-second section')
POS_EXTRA = set(_KO["pos_extra"])           # corner synonym · edge nouns ('by the window' · 'roadside' …) · named seats · the SIDE words REL never listed
DIR_STEM = set(_KO["dir_stem"])             # direction stems that a 'side' syllable can follow (_derived)
LATERAL = set(_KO["lateral"])               # left · right · both sides
BODY = set(_KO["body"])                     # paired body parts ('with a cast on the left arm' is not a position in the scene)
BODY_ANY = BODY | set(_KO["body_any_adds"])     # body parts — 'on · behind · beside' them describe the outfit or posture of the target itself
TIERED = set(_KO["tiered"])                 # things counted in floors/decks ('a 3-storey building' · 'a double-decker bus')
_CLOCK = re.compile(r"\d{1,2}:\d{2}(:\d{2})?")
ATTACH = set(_KO["attach"])                 # predicates meaning 'attached to' — the camera in 'the lens on the camera' is the object itself
EXISTV = set(_KO["existv"])                 # predicates of being there or appearing
# ── words that single rules compare.
#    Each one is glossed in tasks/lang/ko/morph_ctx.md ──
DIR_SUFFIX = _KO["dir_suffix"]              # _derived: the 'side' syllables that make a position word of a direction stem (a string; one character is looked up in it)
FLOOR = _KO["floor"]                        # 'floor' (storey)
FLOOR_STEM = tuple(_KO["floor_stem"])       # 'up · upper · down · lower · top' before 'floor'
SEAT_LEAD = _KO["seat_lead"]                # first syllables 'front · back · side · upper' of seat and row words (a string; one character is looked up in it)
SEAT_LEAD_LOWER = _KO["seat_lead_lower"]    # the two first syllables 'lower' of seat and row words
SEAT_TAIL = tuple(_KO["seat_tail"])         # 'seat · place · row · compartment'
CUT_EC = tuple(_KO["cut_ec"])               # _segments: how the connective endings '…, and / but' end — they close a clause
THING = tuple(_KO["thing"])                 # the bound nouns 'thing' (with the contracted topic form)
THING_NNG = _KO["thing_nng"]                # the contracted 'thing' that the analyzer may tag as a common noun
ORDINAL = _KO["ordinal"]                    # the ordinal suffix '-th'
CHAIN_NOUN = tuple(_KO["chain_noun"])       # _chain_end: nouns that continue an anchor ('in · inside · within · on · based on · live · side · no. (two words) · one · sheet · piece')
MEDIA_TAIL = tuple(_KO["media_tail"])       # one-syllable nouns that finish a media word written attached ('copy · portion · material')
OWNER_NP = tuple(_KO["owner_np"])           # _walk_back: pronouns attached to an anchor ('our · this · that · here · my')
WHEN_MAG = tuple(_KO["when_mag"])           # time adverbs attached to an anchor ('yesterday · today · the day before yesterday · just now · a while ago · now · last night · tonight')
MUTE_NOUN = tuple(_KO["mute_noun"])         # _says_something: nouns that say neither where nor when (CHAIN_NOUN without 'one')
SAYS_WHEN_MAG = tuple(_KO["says_when_mag"])     # time adverbs that say when (WHEN_MAG without 'now')
DEMONSTRATIVE = tuple(_KO["demonstrative"])     # 'this · that · that (over there)'
TOPIC = tuple(_KO["topic"])                 # topic particles, with the contracted form in its two code points (U+3134 · U+11AB)
LIGHT_VERB = tuple(_KO["light_verb"])       # _has_request: 'do · become · give · try' — after a capture word they belong to it
SHOT_VERB = tuple(_KO["shot_verb"])         # capture_context: 'shoot · film · record · capture (two spellings)' — a shot was taken, said without an anchor noun
HOW_MANY = _KO["how_many"]                  # 'how many'
LOC_NOUN = tuple(_KO["loc_noun"])           # nouns after an anchor that put a thing in it ('in · inside · within · on · based on')
IN_NOUN = tuple(_KO["in_noun"])             # 'in · inside · within'
MONITOR = _KO["monitor"]                    # 'monitor'
LOC_JKB = tuple(_KO["loc_jkb"])             # place particles after an anchor ('in · at · from · to', with their topic and 'also' forms, 'on …' · 'in …')
FROM_JKB = _KO["from_jkb"]                  # the particle 'in / from' (looked up as a part of the particle)
FROM_JKB_SHORT = _KO["from_jkb_short"]      # its contracted topic form
AT_JKB = tuple(_KO["at_jkb"])               # the particle 'at / on' with its topic and 'also' forms
TOPIC_ALSO = tuple(_KO["topic_also"])       # topic particles and 'also'
WHERE = _KO["where"]                        # 'where'
COPULA_JX = tuple(_KO["copula_jx"])         # forms of the copula 'it is' that the analyzer reads as particles
WATCH_VERB = tuple(_KO["watch_verb"])       # 'watch · replay · check · look over · play'
CUT_EC_TAIL = _KO["cut_ec_tail"]            # the last syllable of the connective endings '…, and / but'
WATCH_VERB_BARE = tuple(_KO["watch_verb_bare"])     # 'watch · replay · look over · play' (WATCH_VERB without 'check')
WATCH_EC = tuple(_KO["watch_ec"])           # connective endings after 'watch' ('if · since · because · when (I) did · and / but')
ADD_TAIL = tuple(_KO["add_tail"])           # scene_narrowing: particles and suffixes a phrase takes along ('at · in · of · to · side · for · -th · only at · only in')
GI_ETN = _KO["gi_etn"]                      # the nominal ending '-ing' (before 'before')
BEFORE = _KO["before"]                      # 'before'
AGO_MAG = tuple(_KO["ago_mag"])             # adverbs that make '… ago' with 'before' ('just · a little · a bit · not long · a long while')
ABOUT = _KO["about"]                        # 'about · around'
SEQ_JKB = tuple(_KO["seq_jkb"])             # particles after a part of the flow ('at · in · only at · only in', with their topic and 'also' forms)
TO_JKB = tuple(_KO["to_jkb"])               # the particle 'to / as'
RANGE_JX = tuple(_KO["range_jx"])           # 'from · until · only'
START_END = tuple(_KO["start_end"])         # 'beginning · end'
PART_LEAD = tuple(_KO["part_lead"])         # words before 'part' ('front · back · end · first · upper · lower · top · bottom · middle · start')
PART = _KO["part"]                          # 'part'
PART_JKB = tuple(_KO["part_jkb"])           # particles after 'part' ('at · in · only at · only in', with the topic form)
FROM_UNTIL = tuple(_KO["from_until"])       # 'from · until'
TOD_JKB = tuple(_KO["tod_jkb"])             # particles after a time of day ('at', with its topic and 'only' forms)
TIME_HEAD_J = tuple(_KO["time_head_j"])     # particles after a TIME_HEAD noun (TOD_JKB and 'from · until')
TIMES = _KO["times"]                        # the bound noun 'time(s) · number' ('the second (one)' · 'once')
DISTANCE = tuple(_KO["distance"])           # 'near · far'
DISTANCE_VERB = tuple(_KO["distance_verb"])     # predicates after 'near / far' that keep it a position ('be · be seen · stand · be apart')
MIDDLE = _KO["middle"]                      # 'middle'
RIGHT_THERE = _KO["right_there"]            # 'right (there)', as in 'right under …'
LEAD_WORD = tuple(_KO["lead_word"])         # words that make a position word select ('the very · most · most · left · right · first · both · right (there)')
HERE_NP = tuple(_KO["here_np"])             # 'here · there · over there · where'
BETWEEN = tuple(_KO["between"])             # 'between · middle · centre'
FRONT = _KO["front"]                        # 'front'
TEAM = tuple(_KO["team"])                   # 'side' as in a team ('our side')
PLURAL = _KO["plural"]                      # the plural suffix '-s'
AMONG = _KO["among"]                        # 'among · middle'
END = _KO["end"]                            # 'end · tip'
UNTIL = _KO["until"]                        # 'until'
BOTH_SIDES = tuple(_KO["both_sides"])       # 'both sides · both flanks · front and back'
ALL_MAG = tuple(_KO["all_mag"])             # 'all'
AT_OR_IN = tuple(_KO["at_or_in"])           # 'at · in'
AT = _KO["at"]                              # the particle 'at / in'
NAMED_LEAD = tuple(_KO["named_lead"])       # determiners a named position takes along ('the very · left · right · first · both · this · that · that (over there)')
FEW_MM = tuple(_KO["few_mm"])               # determiners 'one · two · three · four · half' before a time unit
HALF = _KO["half"]                          # 'half'
NOW = _KO["now"]                            # 'now'
DURING = tuple(_KO["during"])               # 'during · for'
HOUR = _KO["hour"]                          # 'o'clock'
SINCE = tuple(_KO["since"])                 # 'from · after · last · recent'
WITHIN = tuple(_KO["within"])               # 'within · after · later · within · at'
PRESENCE_VERB = tuple(_KO["presence_verb"])     # request predicates that still mean being there ('be · not be · be seen · come out · appear · pass by · appear · become · do')


def _clock(t):
    return t.tag in ("W_SERIAL", "SN", "SL") and bool(_CLOCK.fullmatch(t.form))


def _derived(form):
    """Built position words Kiwi gives as one noun: a direction stem + a 'side' syllable ('upper side' · 'back side'), 'up/down' + 'floor',
    'front/back/side/upper/lower' + 'seat/place/row/compartment' ('back seat' · 'front place'). Examples: tasks/lang/ko/morph_ctx.md"""
    if len(form) < 2:
        return False
    if form[-1] in DIR_SUFFIX and form[:-1] in DIR_STEM:
        return True
    if form[-1] == FLOOR and form[:-1] in FLOOR_STEM:
        return True
    return (form[0] in SEAT_LEAD or form[:2] == SEAT_LEAD_LOWER) and form.endswith(SEAT_TAIL)


def _strict(t):
    return t.form in MEDIA_STRICT or t.form.upper() == "CCTV"


def _device(t):
    return t.form in DEVICE or t.form.upper() == "CCTV"


def _adn(toks, k, n):
    """toks[k:] starts (after at most two adverbs) a predicate in adnominal form → its stem, else None ('that is' · 'that is standing' · 'parked').
    Examples: tasks/lang/ko/morph_ctx.md"""
    z = k
    while z < n and toks[z].tag == "MAG" and z - k < 2:
        z += 1
    if z + 1 < n and toks[z].tag in ("NNG", "XR") and toks[z + 1].tag in ("XSV", "XSA"):
        stem, z = toks[z].form + toks[z + 1].form, z + 2                 # a noun + a verb/adjective suffix is one stem ('to say' · 'to be parked' · 'to be filmed')
    elif z < n and toks[z].tag.startswith(("VV", "VA")):
        stem, z = toks[z].form, z + 1
    else:
        return None
    while z < n and toks[z].tag in ("EP", "VX", "EC"):
        z += 1
    return stem if z < n and toks[z].tag == "ETM" else None


def _end(t):
    return t.start + t.len


def _segments(toks):
    """Split into clauses: after a final ending · a period · a comma · the connective ending '…, and / but' (CUT_EC). Examples: tasks/lang/ko/morph_ctx.md"""
    out, a = [], 0
    for i, t in enumerate(toks):
        cut = t.tag in ("EF", "SF") or (t.tag == "SP" and t.form in (",", "，", "、")) or (t.tag == "EC" and t.form.endswith(CUT_EC) and i >= 1 and toks[i - 1].tag in ("VCP", "ETM", "VA", "VV", "EP", "XSA", "XSV", "VX"))
        if cut:
            j = i + 1
            while j < len(toks) and toks[j].tag in ("SF", "SP", "EF", "JX") and toks[j].start <= _end(toks[j - 1]) + 1:
                j += 1
            if j > a and (not out or out[-1][1] <= a):
                out.append((a, j))
            a = max(a, j)
    if a < len(toks):
        out.append((a, len(toks)))
    return out


def _is_media(toks, i):
    t = toks[i]
    if t.tag in ("NNG", "NNP", "SL", "NNB") and (t.form in MEDIA or t.form.upper() == "CCTV"):
        return True
    if t.tag == "NNB" and t.form in THING or (t.tag == "NNG" and t.form == THING_NNG):        # 'the thing (I) shot' (examples: tasks/lang/ko/morph_ctx.md)
        j = i - 1
        if j >= 1 and toks[j].tag == "ETM":
            k = j - 1
            while k >= 0 and toks[k].tag in ("EP", "VX", "EC"):
                k -= 1
            return k >= 0 and (toks[k].form in THING_VERB or (toks[k].tag in ("XSV", "XSA") and k >= 1 and toks[k - 1].form in THING_VERB))
    return False


def _scene_object(toks, a, m):
    """the media noun at m is a thing IN the scene or a selected part of the footage, not the footage:
    (B) order word before it ('first scene' · 'last cut' · '100th frame'), (D) a side word or 'in/inside/on/under/below X' before a picture/display ('left monitor' · 'photo in a frame' · 'monitor on the desk'),
    (A) a display/ambiguous noun owned by another thing ('TV screen' · 'laptop screen' · 'monitor screen' · 'calendar picture'). Examples: tasks/lang/ko/morph_ctx.md"""
    if m - 1 < a:
        return False
    t, p = toks[m], toks[m - 1]
    if p.tag == "XSN" and p.form == ORDINAL:
        return True
    if p.form in SEQ and p.tag in ("MM", "NNG", "MAG", "NR"):
        return True
    if t.form in THING:
        return False
    if not _device(t) and p.tag in ("NNG", "NNP", "NNB"):
        if p.form in SIDE or p.form in POS_EXTRA or _derived(p.form):
            return True
        if p.form in ON_IN and m - 2 >= a and toks[m - 2].tag in ("NNG", "NNP", "SL", "XSN"):
            return True
    if not _strict(t) and p.tag in ("NNG", "NNP", "SL") and not _strict(p):
        return True
    return False


def _chain_end(toks, m, b):
    j = m
    while j + 1 < b and toks[j + 1].tag in ("NNG", "NNP", "SL", "NNB", "SN", "NR", "XSN") and (_is_media(toks, j + 1) or toks[j + 1].form in CHAIN_NOUN
                                                                                            or toks[j + 1].tag in ("SN", "NR")):
        j += 1                                                           # 'camera live screen' · 'in the photo' · 'by the video' · 'camera no. 2' (examples: tasks/lang/ko/morph_ctx.md)
    if j + 1 < b and toks[j + 1].tag == "NNG" and toks[j + 1].form in MEDIA_TAIL and toks[j + 1].start == _end(toks[j]):
        j += 1                                                           # 'recorded copy' · 'filmed portion' · 'video material' read as two nouns
    return j


def _walk_back(toks, a, m):
    """the start of the words attached to the anchor at m: nouns, 'our/this', time adverbs, and a clause whose verb is a capture verb. Examples: tasks/lang/ko/morph_ctx.md"""
    i = m
    while i - 1 >= a:
        p = toks[i - 1]
        if p.tag in NOUN or (p.tag == "NP" and p.form in OWNER_NP) or (p.tag == "MAG" and p.form in WHEN_MAG):
            i -= 1
        elif p.tag == "ETM":                                             # 'the photo (I) took …' · 'the video shot …' — if the word for shooting is in a modifying clause, the whole clause
            k = i - 2
            while k >= a and toks[k].tag in ("EP", "VX", "EC", "XSV", "XSA"):
                k -= 1
            verb_ok = k >= a and (toks[k].form in CAPTURE or toks[k].tag.startswith("NN") and toks[k].form in CAPTURE)
            if not verb_ok and k >= a and toks[k].tag.startswith(("VV", "VA")):
                verb_ok = any(toks[x].form in CAPTURE for x in range(k, i - 1))      # 'went and shot' · 'stopped by and shot'
            if not verb_ok:
                break
            i = k
            while i - 1 >= a and (toks[i - 1].tag in NOUN or toks[i - 1].tag in ("JKB", "MAG", "JX", "EC", "NP", "JKO", "JKS") or toks[i - 1].tag.startswith(("VV", "VX", "EP")) and toks[i - 1].form not in REQUEST):
                i -= 1
        else:
            break
    return i


def _says_something(toks, lo, hi, skip=()):
    """is there a word in toks[lo:hi] besides the anchor that can say where/when (a noun, a number, a time adverb, a capture verb)? A span with nothing but the anchor
    ('on the camera' · 'this photo (topic)' · 'the screen (object)') tells the interpreter nothing, so dropping it costs nothing — and that is where the anchor is most often an object in the scene.
    Examples: tasks/lang/ko/morph_ctx.md"""
    for k in range(lo, hi):
        if k in skip:
            continue
        t = toks[k]
        if t.tag in ("NNG", "NNP", "SL", "SN", "NR", "XR") and t.form not in MUTE_NOUN:
            return True
        if t.tag == "MAG" and t.form in SAYS_WHEN_MAG:
            return True
        if t.form in CAPTURE and t.tag.startswith(("VV", "NN")):
            return True
    return False


def _subject_noun(toks, a, b):
    """a common noun marked as subject ('the employee' · 'the person in a red cap', as subjects) — someone in the scene is doing the shooting/stamping. Examples: tasks/lang/ko/morph_ctx.md"""
    return any(toks[k].tag == "JKS" and k - 1 >= a and toks[k - 1].tag in ("NNG", "NNP", "XSN") for k in range(a + 1, b))


def _intro(toks, a, b, med):
    """a clause that only introduces the footage → (start token, True) or None. The anchor must be the HEAD of the clause:
    after it come only the copula, particles, endings, plain nouns under a topic ('this video is a rest stop'), or a capture/transfer verb in final form ('sending the video').
    A verb after the anchor that is not a capture verb, or any adnominal ending that does not lead back to the footage, means the anchor sits inside a description of
    something in the scene ('the person holding a camera,' · 'a phone with a cracked screen,' · 'including the person taking photos.'). Examples: tasks/lang/ko/morph_ctx.md"""
    best = None
    for m in med:
        if _scene_object(toks, a, m):
            continue
        j = _chain_end(toks, m, b)
        ok, verb_after, noun_after = True, False, False
        k = j + 1
        while k < b:
            t = toks[k]
            if t.tag.startswith(("VV", "VA")) or t.tag in ("XSV", "XSA"):
                cap = t.form in CAPTURE or (t.tag in ("XSV", "XSA") and toks[k - 1].form in CAPTURE)
                if not cap:
                    ok = False
                    break
                verb_after = True
            elif t.tag == "ETM":
                h = k + 1
                while h < b and toks[h].tag in ("NNG", "NNP", "SL", "SN", "NR", "MM", "XSN") and not _is_media(toks, h):
                    h += 1
                if not (h < b and _is_media(toks, h)):
                    ok = False
                    break
            elif t.tag in ("NNG", "NNP", "SL") and not _is_media(toks, k):
                if not (k == j + 1 and len(t.form) == 1 and t.start == _end(toks[j])):    # when 'recorded copy' is read as 'recording' + 'copy' — a one-syllable noun written attached to the anchor is part of that word
                    noun_after = True
            k += 1
        if not ok:
            continue
        nx = toks[j + 1] if j + 1 < b else None
        if noun_after and not verb_after:                                # 'this photo, a daycare classroom, …' · 'this video is a rest stop' — not 'it is a camera bag, …'
            shown = (m - 1 >= a and (toks[m - 1].tag == "MM" and toks[m - 1].form in DEMONSTRATIVE)) or (nx is not None and nx.tag == "JX" and nx.form in TOPIC)
            if not (shown and _strict(toks[m])):
                continue
        if verb_after and _subject_noun(toks, a, b):                     # 'a person in a red cap takes a photo, …' · 'the employee took a photo.'
            continue
        if nx is None and not _strict(toks[m]) and toks[m].form not in THING:
            continue
        i = _walk_back(toks, a, m)
        start = a if not any(toks[x].tag.startswith(("VV", "VA")) for x in range(a, i)) else i
        thing = toks[m].form in THING and not (toks[m].form in MEDIA)
        if not thing and not _says_something(toks, start, b, skip=range(m, j + 1)):
            continue                                                     # 'this is a photo.' · 'that is a camera.' — says neither where nor when
        best = start if best is None else min(best, start)
    return best


def _has_request(toks, a, b):
    """Does the clause ask for something to be done, or whether something is there? (if not, it is a clause introducing the photo/video). Examples: tasks/lang/ko/morph_ctx.md"""
    for i in range(a, b):
        t = toks[i]
        if t.form in ASKW and t.tag in ("MM", "NP", "MAG", "NNG", "VA", "NR"):
            return True
        if t.tag.startswith(("VV", "VA", "VX")) and t.form in REQUEST and t.form not in CAPTURE:
            nx = toks[i + 1] if i + 1 < b else None
            if nx is None or nx.tag != "ETM":                            # an adnominal form is a modifier ('the photo that shows …')
                if not (t.form in LIGHT_VERB and i >= 1 and (toks[i - 1].form in CAPTURE or toks[i - 1].tag == "EC" and i >= 2 and toks[i - 2].form in CAPTURE)):
                    return True
        if t.tag in ("NNG", "XR") and t.form in REQUEST and i + 1 < b and toks[i + 1].tag in ("XSV", "XSA", "JKO"):
            return True
    return False


def capture_context(toks, text):
    """Parts that say where/when the photo or video was taken → [(start, end)] (character offsets). The anchor is a noun pointing at a photo, video or camera.
    Examples for each rule (the comments give their English glosses): tasks/lang/ko/morph_ctx.md"""
    spans = []
    for a, b in _segments(toks):
        med = [i for i in range(a, b) if _is_media(toks, i)]
        if not med:
            shot = any(toks[i].tag.startswith("VV") and toks[i].form in SHOT_VERB and i + 1 < b and toks[i + 1].tag in ("EP", "EF", "EC")
                       and not (i - 1 >= a and (toks[i - 1].tag in ("NNG", "NNP") or toks[i - 1].tag == "JKO" and i - 2 >= a and toks[i - 2].tag in ("NNG", "NNP"))) for i in range(a, b))
            if shot and not _has_request(toks, a, b) and b < len(toks) and not _subject_noun(toks, a, b):   # 'I just shot this on the balcony. How many flowerpots can you see?' — not 'the employee scanned the barcode.'
                spans.append((toks[a].start, _end(toks[b - 1])))
            continue
        if not _has_request(toks, a, b) and (b < len(toks) or a > 0):   # a clause introducing the photo/video: 'it is a photo of our living room.' · 'I took it last week,'
            st = _intro(toks, a, b, med)
            if st is not None:
                spans.append((toks[st].start, _end(toks[b - 1])))
            continue
        for m in med:
            if _scene_object(toks, a, m):
                continue
            j = _chain_end(toks, m, b)
            nx = toks[j + 1] if j + 1 < b else None
            q = j + 1
            if q < b and toks[q].tag in ("JX", "JKS"):
                q += 1
            if q + 1 < b and toks[q].form == HOW_MANY and toks[q + 1].tag == "NNB" and toks[q + 1].form in COUNTER:
                continue                                                 # 'how many broadcast cameras can you see?' · 'how many cameras are there?' — that noun is what is being counted
            loc = j > m and toks[j].form in LOC_NOUN                     # 'the black car in the photo' · 'going by the video …'
            by_in = loc
            if loc and toks[j].form in IN_NOUN and (_device(toks[m]) or toks[m].form == MONITOR):
                loc = by_in = False                                      # 'the memory card in the camera' — inside the device (not inside the photo)
            sure = False                                                 # forms that point at the photo/video even with the anchor alone ('in the photo' with a place particle · 'inside the photo')
            if loc:
                sure = True
            elif nx is not None:
                if nx.tag == "JKB" and nx.form in LOC_JKB:
                    loc = True
                    sure = FROM_JKB in nx.form or nx.form == FROM_JKB_SHORT
                    if nx.form in AT_JKB:                                # 'the sticker stuck on the camera' · 'the letters shown on the monitor' · 'the child doodling on the picture' — the anchor is that verb's place
                        z = j + 2
                        if z < b and toks[z].tag == "MAG":
                            z += 1
                        shows = lambda w: w in REQUEST or w in CAPTURE or w in SHOW_EXTRA   # noqa: E731
                        if z < b and toks[z].tag.startswith("VV") and (toks[z].form in ATTACH if _strict(toks[m]) else not shows(toks[z].form)):
                            loc = False
                        elif z + 1 < b and toks[z].tag in ("NNG", "XR") and toks[z + 1].tag == "XSV" and not _strict(toks[m]) and not shows(toks[z].form):
                            loc = False
                elif nx.tag == "JX" and nx.form in TOPIC_ALSO and toks[m].form in MEDIA_STRICT:
                    loc = j + 2 < b and toks[j + 2].form != WHERE          # 'this video (topic) …' (but not 'where is the camera?')
                elif nx.tag == "JKG" and j + 2 < b and toks[j + 2].tag in ("NNG", "NNP", "SL", "MM", "SN", "NR") and not _is_media(toks, j + 2):
                    loc = toks[j + 2].form not in COUNT_NOUN              # 'the trays in the cafeteria photo' (but not 'the number of monitors')
                elif nx.tag in ("VCP", "SP") or (nx.tag == "JX" and nx.form in COPULA_JX and toks[m].form in MEDIA_STRICT):
                    loc = True                                           # 'it is a cafeteria photo, count the trays' — the analyzer read the copula 'it is' as a particle
                elif nx.tag == "JKO" and j + 2 < b and toks[j + 2].form in WATCH_VERB:
                    z = j + 3
                    while z < b and toks[z].tag in ("EP", "VX", "EC"):
                        z += 1
                    loc = not (z < b and toks[z].tag == "ETM")           # 'if you watch the video …' — not 'the person looking at the camera' · 'the tablet playing a video'
                elif nx.tag == "EC" and nx.form.endswith(CUT_EC_TAIL):
                    loc = True
                elif nx.tag.startswith("VV") and nx.form in WATCH_VERB_BARE and j + 2 < b and toks[j + 2].tag == "EC" and toks[j + 2].form in WATCH_EC:
                    loc = True                                           # 'if you watch the storage-yard video …' — 'if you watch the video' with the object particle left out
                elif nx.tag in ("NNG", "NNP", "MM", "MAG", "SN", "NR", "NP") and toks[m].form in MEDIA_STRICT:
                    loc = not _is_media(toks, j + 1) and nx.form not in TLEAD and nx.form not in REL    # forms with the particle left out: 'ranch camera no. 2, number of sheep' · 'basement level 2 parking CCTV, how many white cars?'
            elif j + 1 >= b and b < len(toks) and toks[m].form in MEDIA_STRICT:
                loc = True                                               # end of a clause: 'underground parking B1 video, …'
            if not loc:
                continue
            i = _walk_back(toks, a, m)
            objs = [k for k in range(i, m) if toks[k].tag == "JKO"]
            if objs and not any(toks[k].tag in ("NNG", "NNP", "NP", "SL") for k in range(j + 1, b)):
                i = objs[-1] + 1                                         # 'find the person in red clothes | in the video shot yesterday' — 'the person' (object) is the target to find, not what was shot
            if not sure and not _says_something(toks, i, m):
                continue                                                 # the anchor stands alone and the form is ambiguous: 'on the camera' · 'the screen (object)' · 'the photo (topic)' · 'camera (bag)' · 'of the monitor'
            end = _end(toks[j + 1]) if nx is not None and nx.tag in ("JKB", "JX", "VCP", "EC", "JKO", "JKG") and not (j > m and toks[j].form in LOC_NOUN and nx.tag not in ("JKB", "JX")) else _end(toks[j])
            if nx is not None and nx.tag == "VCP" and j + 2 < b and toks[j + 2].tag in ("EC", "EF"):
                end = _end(toks[j + 2])
            spans.append((toks[i].start, end))
    spans.sort()
    out = []
    for s, e in spans:
        if out and s <= out[-1][1] + 1:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def scene_narrowing(toks, text, ctx=()):
    """Words that narrow the position of the target or the time within the scene → [phrase]. ctx: the spans from capture_context (words inside them are background).
    Examples for each rule (ⓐ–ⓗ · ① · ②; the comments give their English glosses): tasks/lang/ko/morph_ctx.md"""
    inside = lambda t: any(s <= t.start < e for s, e in ctx)   # noqa: E731
    out, n = [], len(toks)

    def add(i, j):
        j = min(j, n - 1)
        while j + 1 < n and toks[j + 1].tag in ("JKB", "JKG", "XSN") and toks[j + 1].form in ADD_TAIL:
            j += 1
        k = j + 1                                                       # up to a directly following modifying predicate ('that is at …' · 'placed at …' · 'that passed during …')
        while k < n and toks[k].tag in ("MAG", "JX", "JKB") and k - j <= 2:
            k += 1
        e = k
        while e < n and (toks[e].tag.startswith(("VV", "VA", "VX", "XSV", "XSA", "EP")) or toks[e].tag == "EC" and e + 1 < n and toks[e + 1].tag.startswith(("VX", "VV"))):
            e += 1
        if e < n and toks[e].tag == "ETM" and e > k - 1 and e - j <= 7:
            h = e + 1                                                    # if the noun that clause modifies is a photo/video, it is not the position of the target ('the site photo looking down from the top of the tower crane')
            while h < n and toks[h].tag in ("NNG", "NNP", "SL", "SN", "NR", "NNB", "MM", "XSN"):
                if _is_media(toks, h) and toks[h].form in MEDIA_STRICT:
                    return
                h += 1
            j = e
        s = text[toks[i].start:_end(toks[j])].strip(" ,")
        if s and not any(s in o or o in s for o in out):
            out.append(s)
        elif s:
            out[:] = [o for o in out if o not in s or o == s] + ([s] if not any(s in o for o in out) else [])

    def clause_start(i):
        """the start of the verb clause that ends just before toks[i] ('the door closed | after' · 'it ends | right before') — at most six tokens back, never across another clause or the backdrop"""
        s0, steps = i - 1, 0
        while s0 - 1 >= 0 and steps < 6 and not inside(toks[s0 - 1]) and (toks[s0 - 1].tag in ("NNG", "NNP", "NNB", "SN", "NR", "SL", "JKS", "JKO", "JKB", "MAG", "XSV", "XSA", "EP", "VX", "EC", "XSN")
                                                                          or toks[s0 - 1].tag.startswith(("VV", "VA"))):
            s0 -= 1
            steps += 1
        return s0

    for i, t in enumerate(toks):
        if inside(t):
            continue
        nx = toks[i + 1] if i + 1 < n else None
        pv = toks[i - 1] if i >= 1 else None
        # ⓐ clock notation: 'from 1:30 to 2:00' · 'in the 00:15~00:45 section' (only when followed by a word pointing at time — not 'a 16:9 screen')
        if _clock(t):
            j, k, mark = i, i + 1, False
            while k < n and (toks[k].form in ("~", "-", "∼", "–") or _clock(toks[k]) or (toks[k].form in TMARK or toks[k].form in TPOINT) and toks[k].tag in ("NNG", "NNB", "JX", "JKB", "XSN", "MAG")):
                mark = mark or not _clock(toks[k])
                j, k = k, k + 1
            if mark:
                add(i, j)
            continue
        # ⓑ selecting a piece of the video by order: 'in the first scene' · 'in the last cut' · 'in the 100th frame'
        if t.tag in ("NNG", "NNP") and t.form in PART_NOUN and pv is not None and (pv.form in SEQ or pv.tag == "XSN" and pv.form == ORDINAL):
            s0 = i - 1
            while s0 - 1 >= 0 and not inside(toks[s0 - 1]) and toks[s0 - 1].tag in ("SN", "NR", "MM", "NNB") and i - s0 < 4:
                s0 -= 1
            add(s0, i)
            continue
        # ⓒ nouns that mean only before/after: 'after midnight' · 'after quitting time' · 'right before it ends' · 'since the door closed' (after number + unit, ② handles it)
        if t.tag in ("NNG", "NNB") and t.form in BOUND and not (i >= 2 and toks[i - 1].form in UNIT and toks[i - 2].tag in ("SN", "NR", "MM")):
            s0 = i
            if pv is not None and pv.tag in ("ETM", "ETN"):
                s0 = clause_start(i)
            else:
                while s0 - 1 >= 0 and not inside(toks[s0 - 1]) and toks[s0 - 1].tag in ("NNG", "NNP", "SN", "NR", "NNB", "XSN", "SL") and i - s0 < 6:
                    s0 -= 1
            add(s0, i)
            continue
        # ⓓ 'after · later · before · next' (CLAUSE_T) after a predicate: 'after the lights went out' · 'before it ends' · 'after it passed' / 'just before'
        if t.tag in ("NNG", "NNB") and t.form in CLAUSE_T and pv is not None:
            if pv.tag == "ETM" or (pv.tag == "ETN" and pv.form == GI_ETN):
                add(clause_start(i), i)
                continue
            if t.form == BEFORE and pv.tag == "MAG" and pv.form in AGO_MAG:
                add(i - 1, i)
                continue
        # ⓔ a part of the flow: 'early on' · 'only in the latter part' · 'that appeared at the end' · 'around the middle' · 'in the front part' ('until the end' · 'from the beginning' are not selecting words)
        if t.tag in ("NNG", "MAG") and t.form in SEQ_PART:
            k = i + 1
            if k < n and toks[k].tag == "XSN" and toks[k].form == ABOUT:
                k += 1
            q = toks[k] if k < n else None
            hit = False
            if q is not None and q.tag == "JKB" and q.form in SEQ_JKB:
                hit = True
            elif q is not None and q.tag == "JKB" and q.form in TO_JKB:
                hit = _adn(toks, k + 1, n) is not None                   # 'the person who came in last' — not 'check it one last time'
            elif q is not None and q.tag == "JX" and q.form in RANGE_JX and t.form not in START_END:
                hit = True
            elif q is not None and q.tag in ("NNG", "NNB") and q.form in BOUND:
                hit = False                                              # ⓒ takes it ('after the middle part')
            if hit:
                add(i - 1 if pv is not None and pv.tag in ("NNG", "NNP") and not inside(pv) and _end(pv) >= t.start - 1 else i, k)
                continue
        if t.tag in ("NNG", "MM", "XPN") and t.form in PART_LEAD and nx is not None and nx.tag == "NNG" and nx.form == PART:
            q = toks[i + 2] if i + 2 < n else None                       # 'that briefly appeared in the front part' (if a number follows, ② catches it as 'at 30 s of the front part')
            if q is not None and (q.tag == "JKB" and q.form in PART_JKB or q.tag == "JX" and q.form in RANGE_JX or q.tag == "JKG"):
                add(i, i + 1)
            continue
        # ⓕ times of day: 'from midnight' · 'that came in the morning' · 'that came in at night' · 'in the dawn hours' · 'that left at quitting time' (not 'shot at night', which says when it was shot)
        if t.tag in ("NNG", "NNP") and t.form in TOD and nx is not None:
            if nx.tag == "JX" and nx.form in FROM_UNTIL:
                add(i, i + 1)
                continue
            if nx.tag == "JKB" and nx.form in TOD_JKB:
                v = _adn(toks, i + 2, n)
                if v is not None and v not in CAPTURE:
                    add(i, i + 1)
                    continue
        if t.tag == "NNG" and t.form in TIME_HEAD and pv is not None and pv.tag in ("NNG", "NNP") and not inside(pv) and nx is not None and nx.tag in ("JKB", "JX") and nx.form in TIME_HEAD_J:
            v = _adn(toks, i + 2, n)
            if (v is not None and v not in CAPTURE) or nx.tag == "JX":
                add(i - 1, i)
                continue
        # ⓖ selecting by order: 'the second car' · 'the first person' · 'in the third row' (if a position word follows, ① catches a longer span)
        if t.tag == "XSN" and t.form == ORDINAL and i >= 2 and toks[i - 1].tag == "NNB" and toks[i - 1].form == TIMES and toks[i - 2].tag in ("MM", "NR", "SN") and toks[i - 2].form != HOW_MANY:
            if not (nx is not None and nx.tag in ("NNG", "NNP") and nx.form in PART_NOUN):
                add(i - 2, i)
            continue
        # ⓗ distance: 'the car close by' · 'the person far away'
        if t.tag == "MAG" and t.form in DISTANCE and _adn(toks, i + 1, n) in DISTANCE_VERB:
            add(i, i)
            continue
        # ① position: 'in front of the door' · 'on the shelf' · 'on the desk' · 'that is inside the fence' · 'that is on the left' · 'placed on the very bottom shelf'
        side = t.form in SIDE or t.form in POS_EXTRA or _derived(t.form)
        if t.tag in ("NNG", "NNP", "NNB") and (t.form in REL or side or t.form == MIDDLE):
            if nx is not None and nx.tag in ("NNG", "NNP", "SL") and (nx.form in MEDIA_STRICT or nx.form.upper() == "CCTV") and (_device(nx) or t.form not in ON_IN):
                continue                                                 # 'the camera in front of the elevator' — it is the name of the camera ('the photo in a frame' is an object in the scene)
            weak = t.form in WEAK or t.form == MIDDLE
            p = i - 1
            if p >= 0 and toks[p].tag == "JKG":
                p -= 1
            if p >= 1 and toks[p].tag == "MAG" and toks[p].form == RIGHT_THERE and toks[p - 1].tag in ("NNG", "NNP", "SL"):
                p -= 1                                                   # 'right under the traffic light'
            x = toks[p] if p >= 0 else None
            if x is not None and inside(x):
                x = None
            if x is not None and x.form in ASKW:
                continue                                                 # 'who is standing next to …?' · 'what is it on?' — questions asking for a position
            lead = x is not None and x.tag in ("MM", "MAG", "XPN") and x.form in LEAD_WORD
            named = x is not None and x.tag in ("NNG", "NNP", "SL", "NNB", "NP", "SN", "NR", "XSN") and _end(x) <= t.start and not (x.tag == "NP" and x.form in HERE_NP)
            if x is not None and x.tag == "MM" and x.form in DEMONSTRATIVE and not weak and t.form not in BETWEEN and nx is not None and nx.tag == "JKB" \
                    and i + 2 < n and (toks[i + 2].tag in ("NNG", "NNP", "SL") or _adn(toks, i + 2, n) is not None):
                lead = True                                              # 'next to it' · 'that is back there'
            if named and _is_media(toks, p) and t.form in INSIDE and not _scene_object(toks, 0, p) and not _device(x):
                continue                                                 # 'in the photo' · 'inside the screen' — not narrowing words ('in the TV screen' · 'in front of the camera' · 'at the end of the video' are narrowing words)
            if named and _device(x) and t.form == FRONT and _adn(toks, i + (2 if nx is not None and nx.tag.startswith("J") else 1), n) is None:
                continue                                                 # 'is anyone in front of the camera?' — asks whether someone is on screen ('the person standing in front of the camera' · 'the person who passed in front of the camera' are kept as narrowing words)
            if named and x.tag in ("NNG", "NNP") and x.form in BODY_ANY:
                continue                                                 # 'tied back behind the head' · 'with a bag on the shoulder' — the outfit or posture of the target itself (goes to a free-phrase condition)
            if named and x.tag == "NP" and t.form in TEAM:
                continue                                                 # 'our side'
            if named and x.tag == "XSN" and x.form == PLURAL and t.form == AMONG:
                continue                                                 # 'among the people' — meaning 'among them'
            if t.form == END and nx is not None and nx.tag == "JX" and nx.form == UNTIL:
                continue                                                 # 'until the end' is the end of a range
            if nx is not None and nx.tag == "JKS":
                continue                                                 # 'the tip of the knife' · 'the edge' · 'the front of the door', as subjects — they name that part, not a position
            if t.form in LATERAL and nx is not None and nx.tag == "NNG" and nx.form in BODY_ANY:
                continue                                                 # 'with a cast on the left arm'
            if t.form in LATERAL and not named and nx is not None and nx.tag in ("NNG", "NNP") and i + 2 < n and (toks[i + 2].tag == "JKO" or toks[i + 2].tag.startswith(("VV", "VA"))):
                continue                                                 # 'the car with the left blinker on' · 'the car with the right door open' — which side part of the target it is
            if t.form in BOTH_SIDES and nx is not None and nx.tag == "MAG" and nx.form in ALL_MAG:
                continue
            if t.form == FLOOR and nx is not None and nx.tag == "NNG" and nx.form in TIERED:
                continue                                                 # 'a 3-storey building' · 'a double-decker bus'
            bare_ok = False
            if not named and not lead:
                if t.form == END:
                    bare_ok = nx is not None and nx.tag == "JKB" and nx.form in AT_OR_IN
                elif not weak and not side:
                    v = _adn(toks, i + 2, n) if nx is not None and nx.tag == "JKB" and nx.form == AT else None
                    bare_ok = v is not None and (v not in REQUEST or v in EXISTV)    # 'the car in front' · 'the person sitting next to …' ('is anyone next to …?' · 'the car mentioned before' are left alone)
            if weak and not (named or lead or bare_ok):
                continue
            if not named and not lead and not side and not bare_ok:
                continue                                                 # 'in front' · 'beside' used alone select nothing
            if nx is not None and nx.tag in ("JKO", "JX", "VCP") and not side and not named:
                continue
            if t.form in INSIDE and named and not lead:
                k = i + 1
                if k < n and toks[k].tag == "JKB":
                    k += 1
                adn = (nx is not None and nx.tag == "JKG") or (k < n and toks[k].tag.startswith(("VV", "VA")) and any(toks[z].tag == "ETM" for z in range(k + 1, min(k + 4, n))))
                if not adn and not (nx is not None and nx.tag in ("NNG", "NNP", "SL") and _end(t) <= nx.start) and not ctx:
                    continue                                             # 'how many customers are in the shop?' — it may be the whole scene. If the place of capture was stated separately (ctx), it is a position inside it
            start = p if named else (p if lead else i)
            while named and start - 1 >= 0 and not inside(toks[start - 1]) and (toks[start - 1].tag in ("NNG", "NNP", "SL", "SN", "NR", "XPN") or toks[start - 1].tag == "MM" and toks[start - 1].form in NAMED_LEAD
                                                                                 or toks[start - 1].tag == "NNB" and toks[start - 1].form == TIMES or toks[start - 1].tag == "MM" and toks[start].tag == "NNB" and toks[start].form == TIMES) \
                    and _end(toks[start - 1]) >= toks[start].start - 1:
                start -= 1
            j = i
            if nx is not None and nx.tag in ("NNG", "NNP") and i + 2 < n and toks[i + 2].tag == "JKB" and not _is_media(toks, i + 1):
                j = i + 1                                                # 'on the very bottom shelf' · 'in the left row'
            add(start, j)
            continue
        # ② selecting by time: 'during the first 10 seconds' · 'after 3 o'clock' · 'for over 5 minutes' · 'in the last minute'
        if t.tag in ("NNB", "NNG") and t.form in UNIT and i >= 1 and (toks[i - 1].tag in ("SN", "NR") and toks[i - 1].form != HOW_MANY or toks[i - 1].tag == "MM" and toks[i - 1].form in FEW_MM):   # 'what time did it leave?' asks for a time
            j = i
            if j + 2 < n and toks[j + 1].tag in ("SN", "NR") and toks[j + 2].tag in ("NNB", "NNG") and toks[j + 2].form in UNIT:
                j += 2                                                   # '3:30' written as hour + minute
            if j + 1 < n and toks[j + 1].form == HALF and toks[j + 1].tag in ("NNG", "NR", "MM", "NNB"):
                j += 1                                                   # 'half past two'
            mark = None
            for k in range(j + 1, min(j + 4, n)):
                if toks[k].form in TPOINT and toks[k].tag in ("NNG", "NNB"):
                    mark = k                                             # 'at the 1 min 15 s point' · 'in the 30-second section'
                    break
                if toks[k].form in TMARK and toks[k].tag in ("NNG", "NNB", "JX", "JKB", "XSN", "VV", "MAG", "NNP"):
                    mark = k
                    if toks[k].form != AT:
                        break
                elif toks[k].tag not in ("XSN", "JKB", "JX", "MAG"):
                    break                                                # with another noun in between it is not a time: '10 minutes away' · 'in the 3 o'clock direction' · 'the 5-minute standby team'
            s0 = i - 1
            lead_words = TLEAD | SEQ_PART
            while s0 - 1 >= 0 and not inside(toks[s0 - 1]) and (toks[s0 - 1].form in lead_words or toks[s0 - 1].tag in ("SN", "NR") or toks[s0 - 1].tag == "NNB" and toks[s0 - 1].form in UNIT
                                                                 or toks[s0 - 1].tag in ("NNG", "NNP", "MAG", "MM", "VV", "ETM", "EC", "JX", "JKB") and s0 - 1 >= i - 5 and any(toks[z].form in lead_words for z in range(max(0, i - 5), s0))):
                s0 -= 1
            if s0 - 2 >= 0 and toks[s0 - 1].form == PART and toks[s0 - 2].form in PART_LEAD and not inside(toks[s0 - 2]):
                s0 -= 2
            while s0 < i - 1 and toks[s0].tag in ("EC", "JX", "JKB", "ETM", "VV", "XSV"):
                s0 += 1                                                  # so the phrase does not start in the middle of a word ('30 seconds after it star|ts')
            lead = any(toks[z].form in lead_words and toks[z].form != NOW for z in range(s0, i)) or (s0 + 1 < i and toks[s0 + 1].form == PART)
            if mark is None and not lead:
                continue                                                 # a bare '10 minutes' · '3 o'clock' (may be the time of capture)
            if mark is not None and not lead and toks[mark].form in DURING and t.form != HOUR \
                    and not any(toks[z].form in SINCE for z in range(max(0, i - 5), i)):
                z = mark + 1
                while z < n and toks[z].tag in ("JKB", "JX"):
                    z += 1
                if _adn(toks, z, n) is None:
                    continue                                             # 'how many people passed in 1 minute?' · 'while watching for 30 seconds' — they say how long to watch. Only when modifying the target ('the person who stood for 5 minutes') are they selecting words
            if mark is not None and not lead and toks[mark].form in WITHIN:
                z = mark + 1
                if z < n and toks[z].tag == "JKB" and toks[z].form == AT:
                    z += 1
                if toks[mark].form == AT and z + 1 < n and toks[z].tag in ("MM", "SN", "NR") and toks[z + 1].tag == "NNB" and toks[z + 1].form == TIMES:
                    continue                                             # 'once every 10 minutes' — how often to report
                while z < n and toks[z].tag == "MAG":
                    z += 1
                if z < n and toks[z].form in REQUEST and toks[z].tag.startswith(("VV", "VA", "NNG")) and toks[z].form not in PRESENCE_VERB and _adn(toks, z, n) is None:
                    continue                                             # 'tell me within 5 minutes' · 'count again after 10 seconds' — when to answer, not which targets
            add(s0, mark if mark is not None else j)
    return out
