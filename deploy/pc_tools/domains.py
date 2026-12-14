"""domains.py — domain definition loader · validation.

A domain is **data** that states "what can be found, and what the attributes · regions · relations of those targets are".
One `scenarios/<name>.json` (or `scenarios/<name>/domain.json`) is one domain, and adding a new domain is just adding a file — scenarios are data, not code.

  python3 domains.py --list
  python3 domains.py --show urban_street
  python3 domains.py --self-test

Contract
- **`impl` is the name of a registered implementation, not code.** Domain files hold no Python · import paths.
- **`regions` are crop ratios** — full width × height ratio from the top (0 < f <= 1). Not arbitrary rectangles.
- **`detector_classes` is an expectation**; the actual trigger is `detector.targets` of the deployed detector.
  The capability check reports when the two disagree. But this is not a guarantee that "it runs even if something is missing" — the runner does not start without a target mapping.
- **Definition errors (unregistered impl · references to missing regions · duplicate group ids) are errors.** They are not turned into 'no evidence' or 'run anyway'.
- Global dictionaries are not modified — the domain is passed **as a function argument** (so concurrent compiles do not contaminate each other).
- **The packs are written in English; the words of the server's language are an overlay**: display names,
  aliases · request keywords, descriptions, notes and report guidance live in `tasks/lang/<language>/domains/` at the path the file has under
  `scenarios/`, and are merged in when a file of the built-in folder is read (`merge`, `overlay_of`; `overlay_drift` names what does not
  fit). A user's pack has no overlay. The server language's overlay is merged whole; every other shipped language gives its words only — its
  display names and the lists a request is matched against (`with_overlay`) — so a Korean request is understood on an English
  server and the merged words (and the attribute configuration hash) are the same on every server.
  Rules: scenarios/README.md ("Language overlays").
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
from pathlib import Path

from tasks import i18n, langdata

HERE = Path(__file__).resolve().parent
DOMAIN_DIR = HERE.parent.parent / "scenarios"   # home of the scenario packs (data). The module-global name stays — tests override it
# definitions the user registered in the app: kept under the data root without polluting the repository (scenarios/). On a name clash, the built-in one wins.
USER_DOMAIN_DIR = Path(os.environ.get("EFANTAS_HOME") or (Path.home() / "efantas_events")) / "domains"
DEFAULT_DOMAIN = "urban_street"
NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")

# registered implementation names — domain files can choose only from these.
# if a new algorithm is needed, implement it in code and register its name here (same approach as the adapter table).
RELATION_IMPLS = {
    "spatial.near":   "near of relations.spatial() — 2D boxes close · on the same ground",
    "spatial.inside": "inside of relations.spatial() — the center is inside, or a rider's upper body sticks out of a two-wheeler",
    "temporal.enter": "a track ends + was recently close (presumed getting in)",
    "temporal.exit":  "a track appears + the other was there before (presumed getting out)",
}
# target kinds: attributed = judged by attribute groups (people · vehicles), object = an object that is a target by detection alone (no attributes, e.g. license plates).
MAX_PROMPTS = 8          # cap on open-vocabulary prompts per target (up to 3 kinds of targets within the engine query profile of 24)


def target_prompts(t: dict, tname: str = "") -> list:
    """English prompts the open-vocabulary detector (the OWLv2 default detector) uses to find this target.
    If the pack lists `prompts`, they are used as is; otherwise they are built from display_name.en and detector_classes ("a license plate"; abbreviations like "a n p" are excluded)."""
    pr = [x.strip() for x in (t.get("prompts") or []) if isinstance(x, str) and x.strip()]
    if pr:
        return pr[:MAX_PROMPTS]
    out, seen = [], set()
    def add(text):
        text = " ".join(text.replace("_", " ").split()).lower()
        if not text or text in seen:
            return
        seen.add(text); out.append(text if text.startswith(("a ", "an ")) else ("an " if text[0] in "aeiou" else "a ") + text)
    en = (t.get("display_name") or {}).get("en") or ""
    if en:
        add(en)
    for c in t.get("detector_classes") or []:
        w = c.replace("_", " ").strip()
        words = w.split()
        if words and any(len(x) >= 3 and any(ch.isalpha() for ch in x) for x in words):   # model class abbreviations like 'n_p'·'p_p' (every word 1~2 letters) cannot be prompts. 'car'·'bus' are prompts
            add(w)
    if not out and tname:
        add(tname)
    return out[:MAX_PROMPTS]


TARGET_KINDS = {"attributed", "object"}

AUX_IMPLS = {
    "relations.riding": "relations.riding() — judges 'riding' by geometry. params.two_wheelers names the two-wheeler classes",
}


class DomainError(ValueError):
    """Domain definition error — never silently replaced with defaults. Its text can always be sent (_sendable): it reaches the list, API
    responses and command records as it is."""
    def __init__(self, *args):
        super().__init__(*(_sendable(a) if isinstance(a, str) else a for a in args))


def _number(v):
    """A JSON number as a float — None for anything else, or an integer too large for a float (it would raise OverflowError)."""
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return None
    try:
        return float(v)
    except OverflowError:
        return None


def _num_frac(v) -> bool:
    f = _number(v)
    return f is not None and f == f and 0 < f <= 1.0


NAME_MAX, TEXT_MAX = 200, 4000   # listed ids and display names · listed descriptions (the built-in packs stay far below); a whole summary: SUMMARY_MAX


def _name_text(v) -> bool:
    """A name the app accepts: text that is not blank once the byte-order mark is counted as space (JavaScript's trim drops it too)."""
    return isinstance(v, str) and v.replace("\ufeff", " ").strip() != ""


def _named(value, names) -> bool:
    """Is value one of names — a name is text, so anything else (a list, an object, a number) is simply not one (and cannot fail the lookup)."""
    return isinstance(value, str) and value in names


def _texts(where: str, obj) -> list:
    """The places the app reads as text (a description, display names) that hold something else, or text over the length limits: null and a
    missing key are fine; any other non-text value makes the app refuse the whole domain list — so the pack is refused here, with its place
    named. label_ko and a target's description, which the list does not send, are checked the same way as schema tidying."""
    out = []
    if not isinstance(obj, dict):
        return out
    for key in ("description", "label_ko"):
        if obj.get(key) is not None and not isinstance(obj.get(key), str):
            out.append(i18n.source_text(i18n.Msg("domains.validate.text_value", where=f"{where}{key}", value=repr(obj.get(key))[:80])))
        elif isinstance(obj.get(key), str) and len(obj[key]) > TEXT_MAX:
            out.append(i18n.source_text(i18n.Msg("domains.validate.too_long", where=f"{where}{key}", n=str(TEXT_MAX))))
    names = obj.get("display_name")
    if isinstance(names, dict):
        out += [i18n.source_text(i18n.Msg("domains.validate.text_value", where=f"{where}display_name.{k}", value=repr(v)[:80]))
                for k, v in names.items() if not isinstance(v, str)]
        out += [i18n.source_text(i18n.Msg("domains.validate.too_long", where=f"{where}display_name.{k}", n=str(NAME_MAX)))
                for k, v in names.items() if isinstance(v, str) and len(v) > NAME_MAX]
    return out


def _ids(where: str, obj) -> list:
    """The ids of one container (targets, relations, aux_groups) must be names the app accepts (_name_text, at most NAME_MAX characters)."""
    return [i18n.source_text(i18n.Msg("domains.validate.bad_id", where=str(where), value=repr(k)[:80]))
            for k in (obj if isinstance(obj, dict) else {}) if not (_name_text(k) and len(k) <= NAME_MAX)]


def checked(d, name) -> list:
    """validate(d) — and a definition the checks themselves cannot read (an error inside them) is refused like any invalid one (DomainError),
    so one odd file never takes the whole list down with it."""
    try:
        return validate(d)
    except Exception as e:                                      # noqa: BLE001
        raise DomainError(i18n.source_text(i18n.Msg("domains.load.check_failed", name=str(name), error=f"{type(e).__name__}: {e}"[:200]))) from e


def validate(d: dict) -> list:
    """List of definition errors. An empty list means valid."""
    errs = []
    if not d.get("domain"):
        errs.append(i18n.source_text(i18n.Msg("domains.validate.no_name")))
    elif not (_name_text(d["domain"]) and len(d["domain"]) <= NAME_MAX):     # the app takes the id as a name: text, not blank, not too long
        errs.append(i18n.source_text(i18n.Msg("domains.validate.bad_id", where="domain", value=repr(d["domain"])[:80])))
    if not str(d.get("version") or "").replace("\ufeff", " ").strip():
        errs.append(i18n.source_text(i18n.Msg("domains.validate.no_version")))
    for key in ("targets", "relations", "aux_groups"):
        errs += _ids(key, d.get(key))
    if d.get("display_name") is not None and not isinstance(d.get("display_name"), dict):
        errs.append(i18n.source_text(i18n.Msg("domains.validate.display_name_object")))
    errs += _texts("", d)
    targets = d.get("targets") or {}
    if not isinstance(targets, dict):
        errs.append(i18n.source_text(i18n.Msg("domains.validate.targets_object"))); targets = {}
    if not targets:
        errs.append(i18n.source_text(i18n.Msg("domains.validate.targets_empty")))
    for key in ("relations", "aux_groups", "report"):
        if d.get(key) is not None and not isinstance(d.get(key), dict):
            errs.append(i18n.source_text(i18n.Msg("domains.validate.key_object", key=str(key))))
    seen_groups = {}
    for tname, t in targets.items():
        if not isinstance(t, dict):
            errs.append(i18n.source_text(i18n.Msg("domains.validate.target_object", target=str(tname)))); continue
        if t.get("display_name") is not None and not isinstance(t.get("display_name"), dict):
            errs.append(i18n.source_text(i18n.Msg("domains.validate.target_display_name_object", target=str(tname))))
        errs += _texts(f"targets.{tname}.", t)
        if t.get("groups") is not None and not isinstance(t.get("groups"), dict):
            errs.append(i18n.source_text(i18n.Msg("domains.validate.groups_object", target=str(tname))))
        if t.get("regions") is not None and not isinstance(t.get("regions"), dict):
            errs.append(i18n.source_text(i18n.Msg("domains.validate.regions_object", target=str(tname))))
        dc = t.get("detector_classes")
        if dc is not None and not (isinstance(dc, list) and all(isinstance(x, str) for x in dc)):
            errs.append(i18n.source_text(i18n.Msg("domains.validate.detector_classes_list", target=str(tname))))
        kind = t.get("kind") or "attributed"
        if not _named(kind, TARGET_KINDS):
            errs.append(i18n.source_text(i18n.Msg("domains.validate.kind_one_of", target=str(tname), kind=str(kind), kinds=', '.join(sorted(TARGET_KINDS)))))
        if not (t.get("detector_classes") or []):
            errs.append(i18n.source_text(i18n.Msg("domains.validate.detector_classes_empty", target=str(tname))))
        regions = t.get("regions") if isinstance(t.get("regions"), dict) else {}
        if not regions:
            errs.append(i18n.source_text(i18n.Msg("domains.validate.regions_empty", target=str(tname))) + (i18n.source_text(i18n.Msg("domains.validate.regions_empty_object")) if kind == "object" else ""))
        if kind != "object" and not (t.get("groups") or {}):
            errs.append(i18n.source_text(i18n.Msg("domains.validate.groups_empty", target=str(tname))))
        mh = t.get("min_h")
        if mh is not None and not (_number(mh) is not None and 1 <= _number(mh) <= 2000):
            errs.append(i18n.source_text(i18n.Msg("domains.validate.min_h", target=str(tname), value=repr(mh))))
        mc = t.get("min_conf")
        if mc is not None and not _num_frac(mc):
            errs.append(i18n.source_text(i18n.Msg("domains.validate.min_conf", target=str(tname), value=repr(mc))))
        al = t.get("aliases")
        if al is not None and not (isinstance(al, list) and all(isinstance(x, str) and x.strip() for x in al)):
            errs.append(i18n.source_text(i18n.Msg("domains.validate.aliases_list", target=str(tname), value=repr(al))))
        pr = t.get("prompts")
        if pr is not None:
            if not (isinstance(pr, list) and pr and all(isinstance(x, str) and x.strip() for x in pr)):
                errs.append(i18n.source_text(i18n.Msg("domains.validate.prompts_list", target=str(tname), value=repr(pr))))
            elif len(pr) > MAX_PROMPTS:
                errs.append(i18n.source_text(i18n.Msg("domains.validate.prompts_max", target=str(tname), max=str(MAX_PROMPTS), n=len(pr))))
        for rn, rv in regions.items():
            if not _num_frac(rv):
                errs.append(i18n.source_text(i18n.Msg("domains.validate.region_ratio", target=str(tname), region=str(rn), value=repr(rv))))
        for gname, g in (t.get("groups") if isinstance(t.get("groups"), dict) else {}).items():
            if not isinstance(g, dict):
                errs.append(i18n.source_text(i18n.Msg("domains.validate.group_object", target=str(tname), group=str(gname)))); continue
            if not (isinstance(g.get("labels"), list) and all(isinstance(x, str) and x.strip() for x in (g.get("labels") or []))):
                errs.append(i18n.source_text(i18n.Msg("domains.validate.labels_list", target=str(tname), group=str(gname))))
            if gname in seen_groups:                      # the array key is <group>_emb, so it must be unique within the query
                errs.append(i18n.source_text(i18n.Msg("domains.validate.group_duplicate", group=str(gname), first=str(seen_groups[gname]), target=str(tname))))
            seen_groups[gname] = tname
            if not _named(g.get("region"), regions):
                errs.append(i18n.source_text(i18n.Msg("domains.validate.region_missing", target=str(tname), group=str(gname), region=str(g.get('region')))))
            if not (g.get("labels") or []):
                errs.append(i18n.source_text(i18n.Msg("domains.validate.labels_empty", target=str(tname), group=str(gname))))
            if not (isinstance(g.get("template"), str) and "{}" in g.get("template")):
                errs.append(i18n.source_text(i18n.Msg("domains.validate.template_placeholder", target=str(tname), group=str(gname))))
            mp = g.get("min_prob")
            if mp is not None and not _num_frac(mp):
                errs.append(i18n.source_text(i18n.Msg("domains.validate.min_prob", target=str(tname), group=str(gname), value=repr(mp))))
            rk = g.get("request_keywords")                   # if the request contains these words, the query must contain this group (check for omissions in query compilation)
            if rk is not None and not (isinstance(rk, list) and all(isinstance(x, str) and x.strip() for x in rk)):
                errs.append(i18n.source_text(i18n.Msg("domains.validate.request_keywords_list", target=str(tname), group=str(gname), value=repr(rk))))
    aux = d.get("aux_groups") if isinstance(d.get("aux_groups"), dict) else {}
    for rname, r in (d.get("relations") if isinstance(d.get("relations"), dict) else {}).items():
        if not isinstance(r, dict):
            errs.append(i18n.source_text(i18n.Msg("domains.validate.relation_object", relation=str(rname)))); continue
        for side in ("subject", "object"):
            if not _named(r.get(side), targets):
                errs.append(i18n.source_text(i18n.Msg("domains.validate.relation_side_missing", relation=str(rname), side=str(side), target=str(r.get(side)))))
        if r.get("subject") and r.get("subject") == r.get("object"):
            errs.append(i18n.source_text(i18n.Msg("domains.validate.relation_same_type", relation=str(rname))))
        if not _named(r.get("impl"), RELATION_IMPLS):
            errs.append(i18n.source_text(i18n.Msg("domains.validate.relation_impl", relation=str(rname), impl=str(r.get('impl')), available=', '.join(sorted(RELATION_IMPLS)))))
        excluded = r.get("exclude_aux") or []
        if isinstance(excluded, dict):                            # an object of aux names: the device reads its keys (search_inference)
            excluded = list(excluded)
        if not isinstance(excluded, list):
            errs.append(i18n.source_text(i18n.Msg("domains.validate.exclude_aux_list", relation=str(rname), value=repr(excluded)[:80])))
            excluded = []
        errs += _texts(f"relations.{rname}.", {"description": r.get("description")})
        for a in excluded:
            if not _named(a, aux):
                errs.append(i18n.source_text(i18n.Msg("domains.validate.relation_exclude_aux", relation=str(rname), aux=str(a))))
    for aname, a in aux.items():
        if not isinstance(a, dict):
            errs.append(i18n.source_text(i18n.Msg("domains.validate.aux_object", aux=str(aname)))); continue
        errs += _texts(f"aux_groups.{aname}.", {"description": a.get("description")})
        if not _named(a.get("subject"), targets):
            errs.append(i18n.source_text(i18n.Msg("domains.validate.aux_subject_missing", aux=str(aname), subject=str(a.get('subject')))))
        if not _named(a.get("impl"), AUX_IMPLS):
            errs.append(i18n.source_text(i18n.Msg("domains.validate.aux_impl", aux=str(aname), impl=str(a.get('impl')), available=', '.join(sorted(AUX_IMPLS)))))
    return errs


OVERLAY_FOLDER = "domains"      # tasks/lang/<language>/domains/ mirrors scenarios/: urban_street.json, urban_street/queries/scenario1.json …


PACK_ENTRIES = "$pack"          # in an overlay list: the pack's own entries (its English words) go in here, in the pack's order


def _scalar(v) -> bool:
    return v is None or isinstance(v, (str, int, float, bool))


def merge(base, overlay, _key=None):
    """base with overlay laid over it. The overlay gives the words of the server's language; it never changes a pack's shape.
    - Two dicts merge key by key: a key of base keeps its place and takes the overlay's value, merged the same way. A key only the overlay has
      is taken only inside a display_name — a name in the server's language that the pack has no slot for (display_name.ko) — and goes in
      front of base's keys, in the overlay's order (so a pack's Korean name stays ahead of its English one, as in the packs written before the
      split). Any other part only the overlay has (the words of a removed or renamed target, group or relation, a text the pack no longer has)
      is left out, so it cannot make the pack invalid or keep a removed text; overlay_drift() names it.
    - A list replaces base's list whole (a translation, such as the example requests), unless it holds PACK_ENTRIES: then base's entries go in
      at the first such place, in base's order (an entry the overlay lists itself is not repeated), so English words added to or removed from
      the pack count.
    - Text, numbers, true/false and null replace base's value when that is one of those too. When the kinds differ (an object over a list, a
      list over text …), base's value stands; overlay_drift() names it.
    base itself is not changed (the result shares its untouched values); what comes from the overlay is copied."""
    if isinstance(base, dict) and isinstance(overlay, dict):
        out = {k: v for k, v in overlay.items() if k not in base and isinstance(v, str) and _key == "display_name"}
        for k, v in base.items():
            out[k] = merge(v, overlay[k], k) if k in overlay else v
        return out
    if isinstance(base, list) and isinstance(overlay, list):
        if PACK_ENTRIES not in overlay:
            return copy.deepcopy(overlay)
        own = [x for x in overlay if x != PACK_ENTRIES]
        out, placed = [], False
        for x in overlay:
            if x == PACK_ENTRIES:
                if not placed:
                    out.extend(y for y in base if y not in own)
                placed = True
            else:
                out.append(copy.deepcopy(x))
        return out
    if _scalar(base) and _scalar(overlay):
        return overlay
    return base


def _kind(v) -> str:
    return "object" if isinstance(v, dict) else "list" if isinstance(v, list) else "value"


WORD_LISTS = ("aliases", "request_keywords")     # the lists a request is matched against: an overlay gives its own words and marks the pack's with PACK_ENTRIES


def overlay_drift(base, overlay, where: str = "", _key=None) -> list:
    """The parts of overlay that merge() cannot apply to base as written — empty when the overlay fits its pack. Each is one line: a part whose
    place the pack does not have (left out — a name inside display_name is the one part the pack needs no place for), a part of another kind
    than the pack's (the pack's value stands), a word list without PACK_ENTRIES (the pack's own words would be left out) or with it twice, and
    a word-list entry the pack's list has too (an English word belongs in the pack only). A translated list (no PACK_ENTRIES) may repeat the
    pack's entries — an acronym is the same in both languages."""
    out = []
    if isinstance(base, dict) and isinstance(overlay, dict):
        for k, v in overlay.items():
            at = f"{where}.{k}" if where else str(k)
            if k in base:
                out += overlay_drift(base[k], v, at, k)
            elif not (isinstance(v, str) and _key == "display_name"):
                out.append(f"{at}: not in the pack (left out)")
        return out
    if isinstance(base, list) and isinstance(overlay, list):
        marks = overlay.count(PACK_ENTRIES)
        if marks > 1:
            return [f"{where}: {PACK_ENTRIES!r} more than once"]
        if marks == 0:
            return [f"{where}: no {PACK_ENTRIES!r} (the pack's own words are left out)"] if _key in WORD_LISTS else []
        return [f"{where}: {x!r} is in the pack's list too" for x in overlay if x != PACK_ENTRIES and x in base]
    if (_scalar(base) and _scalar(overlay)) or _kind(base) == _kind(overlay):
        return []
    return [f"{where}: the pack has {_kind(base)}, the overlay {_kind(overlay)} (the pack's value stands)"]


def overlay_file(path, root: Path | None = None, lang: str | None = None) -> Path | None:
    """Where the overlay of a JSON file under the built-in folder root (default scenarios/) would be: tasks/lang/<lang — the server's language
    unless given>/domains/<the file's path under root>. None for a file outside root (the user folder, any other place): a user's own pack is read as it is.
    What counts is where the file is, not what a link points to: a pack file in root that is a link keeps its overlay, and a link in the user
    folder that points into root gets none. The place is taken as written first, then with its folders resolved (root reached another way)."""
    root, p = Path(root or DOMAIN_DIR), Path(path)
    rel = None
    try:
        for a, b in ((Path(os.path.abspath(p)), Path(os.path.abspath(root))), (p.parent.resolve() / p.name, root.resolve())):
            try:
                rel = a.relative_to(b)
                break
            except ValueError:
                continue
    except OSError:
        return None
    if rel is None or rel.suffix != ".json" or ".." in rel.parts:
        return None
    return langdata.LANG_DIR / (lang or i18n.DEFAULT) / OVERLAY_FOLDER / rel


def shipped_overlay_languages() -> list:
    """The languages whose folder ships pack overlays (tasks/lang/<language>/domains/), in name order — read each time, like the overlays."""
    try:
        return sorted(d.name for d in langdata.LANG_DIR.iterdir() if (d / OVERLAY_FOLDER).is_dir())
    except OSError:
        return []


def overlay_of(path, root: Path | None = None, lang: str | None = None):
    """The overlay of a JSON file under the built-in folder root in lang (the server's language unless given), parsed — or None when there is
    none (see overlay_file). It is read each time, like the pack itself, so an edit counts without a restart. A broken overlay raises
    DomainError (the pack it belongs to is left out of the list, as a broken pack is); it is never silently skipped."""
    f = overlay_file(path, root, lang)
    if f is None or not f.is_file():
        return None
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        try:
            shown = f.relative_to(langdata.LANG_DIR.parent.parent).as_posix()
        except ValueError:
            shown = f.name
        raise DomainError(i18n.source_text(i18n.Msg("domains.load.overlay_error", path=str(shown), error=f"{type(e).__name__}: {e}"))) from e


ID_CONTAINERS = ("targets", "relations", "aux_groups", "groups")   # objects whose keys are ids — a part may be named display_name there


def words_only(overlay, lang: str | None = None, _ids: bool = False):
    """The part of an overlay that is not prose: its display names in its own language (display_name.<lang>; every name when lang is None)
    and the lists a request is matched against (WORD_LISTS), at their places — what a language other than the server's adds to a pack, so
    one language's overlay cannot replace another language's name. Descriptions, notes, report guidance and example requests stay in the
    server's language. Inside targets, relations, aux_groups and groups every key is an id, whatever it is called (a part whose id is
    display_name, aliases or groups is a part). None when nothing is left."""
    if not isinstance(overlay, dict):
        return None
    out = {}
    for k, v in overlay.items():
        if _ids:                                                  # an id: its value is the part
            inner = words_only(v, lang)
        elif k in WORD_LISTS and isinstance(v, list):
            out[k] = v
            continue
        elif k == "display_name" and isinstance(v, dict):
            names = {n: s for n, s in v.items() if isinstance(s, str) and (lang is None or n == lang)}
            if names:
                out[k] = names
            continue
        else:
            inner = words_only(v, lang, k in ID_CONTAINERS)
        if inner:
            out[k] = inner
    return out or None


def with_overlay(obj, path, root: Path | None = None):
    """obj — the parsed file at path — with that file's overlays merged in, every language in name order on every server: the server language's
    whole (its names, words and prose), every other shipped language's words only (words_only — its request words and its own names) — so the
    request words and names a Korean server merges are merged on every server in the same order (the attribute hash keeps list order), and only
    the prose follows the server's language. obj itself when the file has no overlay or obj is not a dict."""
    if not isinstance(obj, dict):
        return obj
    out = obj
    for lang in sorted({i18n.DEFAULT, *shipped_overlay_languages()}):  # the same order on every server: the merged word lists (and the
        over = overlay_of(path, root, lang)                           # attribute hash, which keeps list order) never depend on the server's language
        part = over if lang == i18n.DEFAULT else words_only(over, lang)
        if isinstance(part, dict):
            out = merge(out, part)
    return out


def read_json(path, root: Path | None = None):
    """A JSON file read with its overlay — for the files under scenarios/ that are not packs (the query examples make_query.py compiles);
    load() reads the packs."""
    p = Path(path)
    return with_overlay(json.loads(p.read_text(encoding="utf-8")), p, root)


def _dirs(directory: Path) -> list:
    """Order of folders to search: the given folder (built-in) → the user folder (on a name clash with a built-in one, the built-in wins)."""
    out = [directory]
    if USER_DOMAIN_DIR.is_dir() and USER_DOMAIN_DIR.resolve() != Path(directory).resolve():
        out.append(USER_DOMAIN_DIR)
    return out


def _plain_name(name) -> bool:
    """A domain name is one file name — no folder part ('/' or '\\'), not '.' or '..', no NUL, and on Windows no drive (':') — so a name from a
    request body cannot reach a file outside the domain folders. Any other file name is a name, a hidden one too."""
    return (isinstance(name, str) and name not in ("", ".", "..") and not any(c in name for c in "/\\\x00")
            and len(name) <= NAME_MAX and not (os.name == "nt" and ":" in name))


def _domain_file(name: str, directory: Path) -> Path | None:
    """Look at `<name>.json` (flat) first, otherwise `<name>/domain.json` (pack folder). The user folder after the built-in folder. None if neither exists
    (also for a name that is not a plain file name)."""
    if not _plain_name(name):
        return None
    for d in _dirs(directory):
        for f in (d / f"{name}.json", d / name / "domain.json"):
            try:
                if f.is_file():
                    return f
            except OSError:                                       # a name the file system refuses (too long for it, …): not a pack
                continue
    return None


def _domain_files(directory: Path) -> list:
    """List of (name, file) — flat files and pack folders merged, sorted by name. If both exist under the same name, the flat file wins, and built-in beats user."""
    found = {}
    for d in reversed(_dirs(directory)):                      # put the user folder in first and overlay the built-ins
        for f in sorted(d.glob("*/domain.json")):
            found[f.parent.name] = f
        for f in sorted(d.glob("*.json")):
            found[f.stem] = f
    return sorted(found.items())


def origin(name: str, directory: Path | None = None) -> str | None:
    """Where the definition came from: builtin (repository scenarios/) | user (data root domains/) | None (absent)."""
    f = _domain_file(name, directory or DOMAIN_DIR)
    if f is None:
        return None
    try:
        return "user" if (f.parent.resolve() / f.name).is_relative_to(USER_DOMAIN_DIR.resolve()) else "builtin"   # where the file is, as overlay_file decides
    except (OSError, ValueError):
        return "builtin"


def save_user(d: dict, replace: bool = False, directory: Path | None = None) -> Path:
    """Save a user definition — passes validation + no name clash with a built-in + (unless replace) no existing user definition. Atomic write."""
    errs = checked(d, d.get("domain") if isinstance(d, dict) else "")
    if errs:
        raise DomainError(i18n.source_text(i18n.Msg("domains.save_user.errors_head")) + str(len(errs)) + i18n.source_text(i18n.Msg("domains.save_user.errors_tail")) + "\n  - ".join(errs))
    name = str(d.get("domain"))
    if not NAME_RE.match(name):
        raise DomainError(i18n.source_text(i18n.Msg("domains.save_user.bad_name", value=repr(name))))
    builtin = _domain_file(name, directory or DOMAIN_DIR)
    if builtin is not None and origin(name, directory) == "builtin":
        raise DomainError(i18n.source_text(i18n.Msg("domains.save_user.builtin_name", name=str(name))))
    USER_DOMAIN_DIR.mkdir(parents=True, exist_ok=True)
    out = USER_DOMAIN_DIR / f"{name}.json"
    if out.exists() and not replace:
        raise DomainError(i18n.source_text(i18n.Msg("domains.save_user.exists", name=str(name))))
    _listable(d, name)                                            # what the list will send for it (load() asks the same)
    try:                                                          # the whole file is made before anything is written
        data = json.dumps(d, ensure_ascii=False, indent=1, allow_nan=False).encode("utf-8")
    except (ValueError, TypeError, RecursionError, UnicodeEncodeError) as e:
        raise DomainError(i18n.source_text(i18n.Msg("domains.load.check_failed", name=str(name), error=f"{type(e).__name__}: {e}"[:200]))) from e
    tmp = out.with_suffix(".json.tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, out)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise
    return out


def delete_user(name: str) -> bool:
    out = USER_DOMAIN_DIR / f"{name}.json"
    if out.is_file():
        out.unlink(); return True
    return False


def load(name: str = DEFAULT_DOMAIN, directory: Path | None = None) -> dict:
    """Read one domain (with its language overlay) and validate it. DomainError on errors — never silently replaced with defaults."""
    f = _domain_file(name, directory or DOMAIN_DIR)
    if f is None:
        raise DomainError(i18n.source_text(i18n.Msg("domains.load.not_found", name=str(name), path=str((directory or DOMAIN_DIR) / (str(name) + '.json')))))
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as e:         # broken JSON (too deep included), not UTF-8, unreadable: this pack is left out, the others stay
        raise DomainError(i18n.source_text(i18n.Msg("domains.load.json_error", name=str(name), error=str(e)))) from e
    if not isinstance(d, dict):                                 # valid JSON that is no pack (a list, a string, a number, null): left out the same way —
        kind = {list: "array", str: "string", bool: "boolean", int: "number", float: "number"}.get(type(d), "null")   # validate() would raise
        raise DomainError(i18n.source_text(i18n.Msg("domains.load.json_error", name=str(name), error=f"the file holds a JSON {kind}, not an object")))
    d = with_overlay(d, f, directory or DOMAIN_DIR)              # the server language's words and the other languages' request words — only a file of the built-in folder has them
    errs = checked(d, name)
    if errs:
        shown = errs[:20] + ([f"… +{len(errs) - 20}"] if len(errs) > 20 else [])   # the reason stays short (the app reads only the file name)
        raise DomainError(i18n.source_text(i18n.Msg("domains.load.definition_errors", name=str(name), n=len(errs))) + "\n  - ".join(shown))
    _listable(d, name)
    return d


def _listable(d, name) -> None:
    """What the list sends for d must be sendable — no lone surrogate, NaN or Infinity — not nested too deep for the server's response encoder
    and not past the app's read limit; DomainError otherwise. load() and save_user() both ask (a pack registered is a pack listed)."""
    try:
        listed = summary(d)
        blob = json.dumps(listed, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (ValueError, TypeError, RecursionError, UnicodeEncodeError) as e:
        raise DomainError(i18n.source_text(i18n.Msg("domains.load.check_failed", name=str(name), error=f"{type(e).__name__}: {e}"[:200]))) from e
    if _deeper_than(listed, DEPTH_MAX):
        raise DomainError(i18n.source_text(i18n.Msg("domains.load.too_deep", name=str(name), n=str(DEPTH_MAX))))
    if len(blob) > SUMMARY_MAX:
        raise DomainError(i18n.source_text(i18n.Msg("domains.load.too_large", name=str(name), size=str(len(blob)), n=str(SUMMARY_MAX))))


DEPTH_MAX = 32                    # levels of one listed summary — the server's response encoder recurses (about a thousand levels in a bare process)
SUMMARY_MAX = 1024 * 1024         # bytes of one listed summary — the app reads the whole list up to 2 MiB


def _deeper_than(obj, limit: int) -> bool:
    """Is obj nested more than limit levels (lists and objects), walked without recursion"""
    stack = [(obj, 1)]
    while stack:
        v, depth = stack.pop()
        if isinstance(v, (dict, list)):
            if depth > limit:
                return True
            stack.extend((x, depth + 1) for x in (v.values() if isinstance(v, dict) else v))
    return False


REASON_MAX = 8000                 # characters of one listed refusal (its lines are cut to 20 already; a quoted value can still be long)
_SURROGATE = re.compile("[\ud800-\udfff]")


def _sendable(text, cap: int = REASON_MAX) -> str:
    """A file name or refusal as it can be sent: a byte of a file name that is not UTF-8 becomes %XX (two such files keep apart; no backslash —
    the app cuts a name at one) and any other lone surrogate (a JSON escape such as "\\ud83d") the replacement character — UTF-8 cannot encode
    them and the whole response would fail — and it is at most cap characters. Ordinary text is unchanged."""
    out = _SURROGATE.sub(lambda m: f"%{ord(m[0]) - 0xDC00:02X}" if 0xDC80 <= ord(m[0]) <= 0xDCFF else "\ufffd", str(text))
    return out if len(out) <= cap else out[:cap - 1] + "…"


APP_READ_MAX = 2 * 1024 * 1024    # the app reads the whole list response up to this many bytes (desktop_preview read_api.py · chain_control.py)
INVALID_MAX = 256 * 1024          # bytes of the excluded files in a list that had to be cut


def sent_size(value) -> int:
    """Bytes of value in a response as the server sends it — Starlette's JSONResponse: UTF-8, no space after , or : — plus one for the
    comma after it in a list."""
    return len(json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")) + 1


def _left_out(entry: dict) -> dict:
    name = str(entry.get("domain"))
    return {"file": _sendable(f"{name}.json", NAME_MAX * 4),
            "error": _sendable(i18n.source_text(i18n.Msg("domains.list.left_out", name=str(name), n=str(APP_READ_MAX))))}


def _more_left_out(count: int) -> dict:
    return {"file": "\u2026", "error": _sendable(i18n.source_text(i18n.Msg("domains.list.more_left_out", count=str(count))))}


def fit_list(entries: list, bad: list, room: int, first=(), bad_max: int = INVALID_MAX) -> tuple:
    """(entries, bad) as the list response sends them, within room bytes (what the app reads less the rest of the response): each pack is
    at most SUMMARY_MAX, but many of them could pass it, and the app would then read no list at all. Unchanged when everything fits.
    Otherwise packs are kept by preference while they fit — the ids in first (the default and the current pack), then the built-in packs,
    then the user's, each in list order — and stay in list order. Room is kept for naming each pack left out with the reason (up to
    bad_max, with the count line); the excluded files get what the packs leave, after those notes, and one last entry counts what the
    excluded part could not hold."""
    sizes = [sent_size(e) for e in entries]
    if sum(sizes) + sum(sent_size(b) for b in bad) <= room:
        return entries, bad
    notes = [_left_out(e) for e in entries]
    note_sizes = [sent_size(n) for n in notes]
    count_line = sent_size(_more_left_out(len(entries) + len(bad)))          # the longest it can be
    named = max(0, bad_max - count_line)                                     # the notes of the packs left out are named within this
    rank = {d: i for i, d in enumerate(dict.fromkeys(x for x in first if isinstance(x, str) and x))}
    def preference(i):
        d = entries[i].get("domain")
        return rank.get(d, len(rank)) if isinstance(d, str) else len(rank), entries[i].get("origin") != "builtin", i
    keep, used, unkept = set(), 0, sum(note_sizes)                           # unkept: the notes still to name if nothing more is kept
    for i in sorted(range(len(entries)), key=preference):
        if used + sizes[i] + min(unkept - note_sizes[i], named) + count_line <= room:
            keep.add(i)
            used += sizes[i]
            unkept -= note_sizes[i]
    shown, taken, budget = [], 0, min(bad_max, room - used) - count_line
    for b in [n for i, n in enumerate(notes) if i not in keep] + list(bad):
        n = sent_size(b)
        if taken + n <= budget:
            shown.append(b)
            taken += n
    rest = len(entries) - len(keep) + len(bad) - len(shown)
    if rest:
        shown.append(_more_left_out(rest))
    return [e for i, e in enumerate(entries) if i in keep], shown


def list_domains(directory: Path | None = None):
    """(valid definitions, excluded ones with reasons). Invalid files are never put into the valid list; every excluded
    entry is sendable (_sendable)."""
    loaded, bad = [], []
    for name, f in _domain_files(directory or DOMAIN_DIR):
        try:
            loaded.append((name, f, load(name, directory)))
        except DomainError as e:
            bad.append({"file": _sendable(f.name, NAME_MAX * 4), "error": _sendable(e)})
    keep = {}                                                     # each id once (the app refuses a list with two): the pack whose file is named
    for i, (name, f, d) in enumerate(loaded):                     # after its id stays, else the first; a copy that kept another pack's id is left out
        j = keep.get(d["domain"])
        if j is None or (loaded[j][0] != d["domain"] and name == d["domain"]):
            keep[d["domain"]] = i
    for i, (name, f, d) in enumerate(loaded):
        if keep[d["domain"]] != i:
            bad.append({"file": _sendable(f.name, NAME_MAX * 4),
                        "error": _sendable(i18n.source_text(i18n.Msg("domains.load.duplicate_id", name=str(name), id=repr(d["domain"])[:80])))})
    return [d for i, (name, f, d) in enumerate(loaded) if keep[d["domain"]] == i], bad


def display_name(obj: dict, lang: str | None = None) -> str:
    """In order: the language asked for (the server's language unless given) → English → Korean → label_ko (compatibility) → id. Korean asks
    only Korean before label_ko, as it always did (a Korean server names things as before)."""
    dn = obj.get("display_name") or {}
    lang = i18n.normalize(lang) or i18n.DEFAULT                     # 'ko-KR' is Korean
    found = (dn.get("ko") if lang == "ko" else dn.get(lang) or dn.get("en") or dn.get("ko")) if isinstance(dn, dict) else None
    return found or obj.get("label_ko") or obj.get("domain") or ""


def summary(d: dict) -> dict:
    """Summary for the list API — does not expose the full definition."""
    return {"domain": d["domain"], "version": str(d["version"]),
            "display_name": d.get("display_name") or {}, "description": d.get("description", ""),
            "targets": {t: {"display_name": v.get("display_name") or {}, "kind": v.get("kind") or "attributed",
                            "detector_classes": list(v.get("detector_classes") or []), "prompts": target_prompts(v, t),
                            "aliases": list(v.get("aliases") or []),                # words in the request text that refer to this target (e.g. 'car' → vehicle)
                            "groups": sorted((v.get("groups") or {}))}
                        for t, v in (d.get("targets") or {}).items()},
            "relations": {r: {k: v.get(k) for k in ("subject", "object", "impl", "exclude_aux", "description")}
                          for r, v in (d.get("relations") or {}).items()},
            "aux_groups": {a: {k: v.get(k) for k in ("subject", "impl", "description")}
                           for a, v in (d.get("aux_groups") or {}).items()}}


def source_words(name: str, directory: Path | None = None) -> dict | None:
    """The pack's descriptions in the other language than the server's, for the list API: the pack description and the relation and
    auxiliary-group descriptions, with that language. An app in that language shows these instead of the listed ones (both ways — the
    names already come in every language, display_name):
    - on a Korean server, the pack's own words (English, the language packs are written in — the Korean overlay replaces them in the list);
    - on a server in another language, the Korean ones: the pack with its Korean overlay, as a Korean server lists it.
    Only for a pack that has that overlay: a user pack has none, so its listed words are already its own. The file is read as load() reads
    it; None when there is nothing to add or the file cannot be read (load() has already left a broken pack or overlay out of the list)."""
    directory = directory or DOMAIN_DIR
    f = _domain_file(name, directory)
    if f is None:
        return None
    theirs = i18n.SOURCE if i18n.DEFAULT == i18n.KO else i18n.KO
    try:
        over = overlay_of(f, directory) if theirs == i18n.SOURCE else overlay_of(f, directory, lang=i18n.KO)
        if over is None:
            return None
        d = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError, DomainError):
        return None
    if not isinstance(d, dict):
        return None
    if theirs != i18n.SOURCE and isinstance(over, dict):
        d = merge(d, over)                                        # the Korean descriptions, as a Korean server lists them
    # read from the files here, not through load(): what load() asks of the listed texts is asked again — sendable (a lone surrogate from a
    # JSON escape would fail the whole response) and bounded; the whole list is bounded by fit_list
    said = lambda value: _sendable(value, TEXT_MAX) if isinstance(value, str) else ""
    def parts(key):
        found = d.get(key)
        return {_sendable(k, NAME_MAX * 4): said(v.get("description")) for k, v in found.items() if isinstance(v, dict)} if isinstance(found, dict) else {}
    return {"language": theirs, "description": said(d.get("description")),
            "relations": parts("relations"), "aux_groups": parts("aux_groups")}


def list_entry(d: dict, directory: Path | None = None) -> dict:
    """One pack in the list API (/api/domains): its summary, where it came from and, for a built-in pack, its own words (source_words).
    Both are found by the pack's id, as a search finds the pack — not by the file the list read it from. They differ only for a hand-made
    file in the user folder whose id is not its file name (save_user names the file after the id; a shipped pack's id is its file name,
    checked by the self-test). Such a file whose id is a built-in pack's is listed as built-in: with the built-in's words when that pack
    reads but does not validate, without them when it does not read; when it is valid, both are listed under that id."""
    entry = {**summary(d), "origin": origin(d["domain"], directory)}
    words = source_words(d["domain"], directory)
    if words is not None:
        entry["source"] = words
    return entry


def runtime_snapshot(d: dict) -> dict:
    """Run snapshot to **embed** in the query. Keeps the meaning of an already compiled query from changing even if the JSON on the PC is edited later
   . Holds only what the runner actually uses — the whole vocabulary already goes in as group embeddings."""
    return {"domain": d["domain"], "version": str(d["version"]),
            "targets": {t: {"display_name": v.get("display_name") or {}, "kind": v.get("kind") or "attributed",
                            "detector_classes": list(v.get("detector_classes") or []),
                            **({"min_h": v["min_h"]} if v.get("min_h") is not None else {}),   # minimum height per target (px) — the verdict threshold of the runner
                            **({"min_conf": v["min_conf"]} if v.get("min_conf") is not None else {}),   # lower bound of detection confidence per target — the runner filters after detection
                            "prompts": target_prompts(v, t),                                              # prompts for the open-vocabulary detector (resolved values)
                            "regions": dict(v.get("regions") or {}),
                            "group_regions": {g: gv.get("region") for g, gv in (v.get("groups") or {}).items()}}
                        for t, v in (d.get("targets") or {}).items()},
            "relations": {r: {k: v.get(k) for k in ("subject", "object", "impl", "exclude_aux")}
                          for r, v in (d.get("relations") or {}).items()},
            "aux_groups": {a: {k: v.get(k) for k in ("subject", "impl", "params")}
                           for a, v in (d.get("aux_groups") or {}).items()},
            "report": dict(d.get("report") or {})}


def vocab_of(d: dict, target_type: str) -> dict:
    """Attribute group dictionary of a target type — same shape as the existing VOCABS[tt]."""
    return dict(((d.get("targets") or {}).get(target_type) or {}).get("groups") or {})


def vocabs_of(d: dict) -> dict:
    return {t: vocab_of(d, t) for t in (d.get("targets") or {})}


def self_test():
    """The checks below, with the data root's own packs out of the way (they are not part of what is checked). Their files go in one
    temporary folder that is removed afterwards."""
    global USER_DOMAIN_DIR
    import shutil
    import tempfile
    keep = USER_DOMAIN_DIR
    scratch = Path(tempfile.mkdtemp(prefix="domains_self_test_"))
    USER_DOMAIN_DIR = scratch / "no_user_folder"
    try:
        return _self_test(scratch)
    finally:
        USER_DOMAIN_DIR = keep
        shutil.rmtree(scratch, ignore_errors=True)


def _self_test(scratch: Path):
    import json as _fx_json
    from pathlib import Path as _FxPath
    KO = _fx_json.loads((_FxPath(__file__).resolve().parent / "fixtures" / "ko" / (_FxPath(__file__).stem + ".json")).read_text(encoding="utf-8"))   # Korean test inputs
    import shutil
    import tempfile
    import sys as _sys
    _sys.path.insert(0, str(HERE))
    ok = True
    def chk(name, got, want):
        nonlocal ok
        if got != want: ok = False; print(f"  FAIL {name}: {got} != {want}")
        else: print(f"  ok   {name}: {got}")
    d = load(DEFAULT_DOMAIN)
    chk("the base domain loads", (d["domain"], str(d["version"])), ("urban_street", "1"))
    chk("passes validation", validate(d), [])
    chk("display name", (display_name(d, "ko"), display_name(d["targets"]["person"], "ko")), (KO["self_test.4"], KO["self_test.5"]))   # the Korean names, on any server
    chk("area per target", sorted(d["targets"]["vehicle"]["regions"]), ["full"])
    snap = runtime_snapshot(d)
    chk("group → area in the snapshot", snap["targets"]["person"]["group_regions"]["hair"], "head")
    chk("relation subjects in the snapshot", (snap["relations"]["near"]["subject"], snap["relations"]["near"]["exclude_aux"]), ("person", ["riding"]))
    chk("aux parameters in the snapshot", "motorbike" in snap["aux_groups"]["riding"]["params"]["two_wheelers"], True)
    import compile_query as cq
    # the base pack started as a copy of the built-in vocabulary; it has since gained request words and groups, so the check is that
    # every built-in group is still in the pack as it was, apart from its request words
    def builtin_kept(t, voc):
        g = vocab_of(d, t)
        return [k for k, v in voc.items() if {a: b for a, b in (g.get(k) or {}).items() if a != "request_keywords"} != v]
    chk("person vocabulary: every group of VOCAB_PERSON, unchanged", builtin_kept("person", cq.VOCAB_PERSON), [])
    chk("vehicle vocabulary: every group of VOCAB_VEHICLE, unchanged", builtin_kept("vehicle", cq.VOCAB_VEHICLE), [])
    td = Path(tempfile.mkdtemp(prefix="domains_", dir=scratch))
    def write(name, obj):
        (td / f"{name}.json").write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    base = json.loads(json.dumps(d))
    # each refusal as the server words it (in any language)
    cases = [
        ("bad_impl", lambda b: b["relations"]["near"].__setitem__("impl", KO["self_test.12"]),
         i18n.source_text(i18n.Msg("domains.validate.relation_impl", relation="near", impl=str(KO["self_test.12"]), available=", ".join(sorted(RELATION_IMPLS))))),
        ("bad_region", lambda b: b["targets"]["person"]["groups"]["hair"].__setitem__("region", KO["self_test.14"]),
         i18n.source_text(i18n.Msg("domains.validate.region_missing", target="person", group="hair", region=str(KO["self_test.14"])))),
        ("bad_frac", lambda b: b["targets"]["person"]["regions"].__setitem__("upper", 1.5), "0<f<=1"),
        ("same_type", lambda b: b["relations"]["near"].__setitem__("object", "person"), i18n.source_text(i18n.Msg("domains.validate.relation_same_type", relation="near"))),
    ]
    for name, mut, msg in cases:
        b = json.loads(json.dumps(base)); mut(b); write(name, b)
        try:
            load(name, td); chk(f"{name} refused", KO["self_test.18"], KO["self_test.19"])
        except DomainError as e:
            chk(f"{name} refused", msg in str(e), True)
    b = json.loads(json.dumps(base))
    b["targets"]["vehicle"]["regions"]["head"] = 0.35
    b["targets"]["vehicle"]["groups"]["hair"] = dict(base["targets"]["person"]["groups"]["hair"])
    write("dup_group", b)
    try:
        load("dup_group", td); chk("duplicate group id refused", KO["self_test.22"], KO["self_test.23"])
    except DomainError as e:
        chk("duplicate group id refused", i18n.source_text(i18n.Msg("domains.validate.group_duplicate", group="hair", first="person", target="vehicle")) in str(e), True)
    # does a new domain pass without changing compiler code
    wd = load("warehouse_demo")
    spec = {"query_id": "t", "target_type": "compound",
            "targets": [{"type": "person", "groups": [{"name": "vest", "target": "a hi-vis safety vest"}]},
                        {"type": "forklift", "groups": []}],
            "relation": {"type": "near"}}
    chk("a new domain passes validation", cq.validate(spec, wd), [])
    e = cq.expand(spec, wd)
    chk("a new domain compiles", (e["domain"], e["domain_version"], [g["name"] for g in e["groups"]]), ("warehouse_demo", "1", ["vest"]))
    chk("refused with urban street", bool(cq.validate(spec)), True)
    chk("the built-in vocabulary gives the base prompt unchanged",
        cq.system_prompt({"targets": {"person": {"groups": cq.VOCAB_PERSON}, "vehicle": {"groups": cq.VOCAB_VEHICLE}}}) == cq.SYSTEM_PROMPT, True)
    write("ok_copy", base)
    good, bads = list_domains(td)
    chk("list: valid ones only", (sorted(g["domain"] for g in good), len(bads)), (["urban_street"], 5))
    # scenario pack folder: <name>/domain.json is read too, and a flat file with the same name wins
    (td / "packed").mkdir(); (td / "packed" / "domain.json").write_text(json.dumps({**base, "domain": "packed"}, ensure_ascii=False), encoding="utf-8")
    write("flatwins", {**base, "domain": "flatwins", "version": "1"})
    (td / "flatwins").mkdir(); (td / "flatwins" / "domain.json").write_text(json.dumps({**base, "domain": "flatwins", "version": "99"}, ensure_ascii=False), encoding="utf-8")
    good2, _ = list_domains(td)
    chk("a pack folder's domain.json is in the list too", "packed" in {g["domain"] for g in good2}, True)
    chk("a pack folder loads", load("packed", td)["domain"], "packed")
    chk("with the same name the flat file wins", str(load("flatwins", td)["version"]), "1")
    chk("only once in the list too", sum(1 for g in good2 if g["domain"] == "flatwins"), 1)
    real, realbad = list_domains()
    chk("the real domain folder", (sorted(d["domain"] for d in real), realbad),
        (["license_plate", "urban_street", "vehicle_plate", "warehouse_demo"], []))
    # language overlays: English packs, and the words of the server's language merged in when read
    m = merge({"a": 1, "display_name": {"en": "E"}, "l": [1, 2]}, {"display_name": {"ko": "K"}, "l": [3], "n": "N"})
    chk("merge: base keys keep their place, a name only the overlay has goes first, other overlay-only parts are left out, lists are replaced",
        (list(m), list(m["display_name"]), m["l"]), (["a", "display_name", "l"], ["ko", "en"], [3]))
    m = merge({"l": ["car", "SUV"], "e": []}, {"l": ["K-car", PACK_ENTRIES, "K-bus", PACK_ENTRIES], "e": ["K-word", PACK_ENTRIES]})
    chk("merge: the pack's entries go in at the (first) marker", (m["l"], m["e"]), (["K-car", "car", "SUV", "K-bus"], ["K-word"]))
    m = merge({"g": {"keep": {"w": ["a"]}}, "t": "x", "o": {"k": 1}}, {"g": {"keep": {"w": ["K-a", PACK_ENTRIES]}, "gone": {"w": ["K-b"]}}, "gone_list": ["K-c"], "t": ["K-d"], "o": "K-e"})
    chk("merge: a part whose place the pack lacks is left out, and another kind leaves the pack's value", m, {"g": {"keep": {"w": ["K-a", "a"]}}, "t": "x", "o": {"k": 1}})
    chk("overlay_drift names those parts", overlay_drift(
            {"g": {"keep": {"aliases": ["a"]}, "two": {"aliases": []}, "none": {"request_keywords": ["b"]}}, "t": "x", "o": {"k": 1}, "requests": ["CCTV x"]},
            {"g": {"keep": {"aliases": ["K-a", PACK_ENTRIES, "a"]}, "two": {"aliases": [PACK_ENTRIES, PACK_ENTRIES]}, "none": {"request_keywords": ["K-b"]}, "gone": {}},
             "t": ["K-d"], "o": "K-e", "n": "N", "requests": ["CCTV x"], "display_name": {"ko": "K"}}),
        ["g.keep.aliases: 'a' is in the pack's list too", "g.two.aliases: '$pack' more than once", "g.none.request_keywords: no '$pack' (the pack's own words are left out)",
         "g.gone: not in the pack (left out)", "t: the pack has value, the overlay list (the pack's value stands)",
         "o: the pack has object, the overlay value (the pack's value stands)", "n: not in the pack (left out)", "display_name: not in the pack (left out)"])
    hangul = re.compile("[\uac00-\ud7a3\u3131-\u318e]")
    shipped = [(n, f) for n, f in _domain_files(DOMAIN_DIR) if origin(n) == "builtin"]
    langs = shipped_overlay_languages()
    chk("shipped packs: English files that validate alone, each with an overlay in every shipped overlay language",
        [(n, bool(hangul.search(f.read_text(encoding="utf-8"))), validate(raw) if isinstance(raw, dict) else ["not a JSON object"],
          bool(langs) and all(overlay_of(f, lang=lg) is not None for lg in langs))
         for n, f in shipped for raw in [json.loads(f.read_text(encoding="utf-8"))]],
        [(n, False, [], True) for n, f in shipped])
    chk("shipped packs: each id is its file or folder name, in the pack and with its overlay (the list, its source words and a search find a pack by its id)",
        [(n, raw.get("domain"), with_overlay(raw, f).get("domain")) if isinstance(raw, dict) else (n, None, None)
         for n, f in shipped for raw in [json.loads(f.read_text(encoding="utf-8"))]],
        [(n, n, n) for n, f in shipped])
    def own_words_missing(pack, over):
        """Descriptions an English app would show in the overlay's words: the listed pack (merge(), as load() merges) has text there and
        the pack has no English text of its own (the app falls back on the listed words). Taken from merge() itself, so it follows its
        rules exactly; what merge() leaves out (a place only the overlay has, an overlay that is not an object) is named by overlay_drift()."""
        pack, over = (pack if isinstance(pack, dict) else {}), (over if isinstance(over, dict) else {})
        listed = merge(pack, over)
        said = lambda obj: isinstance(obj, dict) and isinstance(obj.get("description"), str) and obj["description"].strip() != ""
        out = ["description"] if said(listed) and not said(pack) else []
        for key in ("relations", "aux_groups"):
            shown, mine = listed.get(key), pack.get(key)
            if isinstance(shown, dict):
                out += [f"{key}.{i}" for i, v in shown.items() if said(v) and not said(mine.get(i) if isinstance(mine, dict) else None)]
        return out
    chk("shipped packs: English words of their own wherever an overlay has a description (list API source, 2026-11-30 — any language can be the server's)",
        {n if lg == i18n.DEFAULT else f"{n} ({lg})": missing for n, f in shipped for lg in langs
         for missing in [own_words_missing(json.loads(f.read_text(encoding="utf-8")), overlay_of(f, lang=lg) or {})] if missing}, {})
    shutil.copy(DOMAIN_DIR / "urban_street.json", td / "urban_street.json")
    chk("a pack of the same name outside the built-in folder has no overlay", (overlay_file(td / "urban_street.json"), overlay_of(td / "urban_street.json")), (None, None))
    chk("every shipped overlay fits its pack", {rel if lg == i18n.DEFAULT else f"{lg}/{rel}": overlay_drift(json.loads((DOMAIN_DIR / rel).read_text(encoding="utf-8")), json.loads(f.read_text(encoding="utf-8")))
        for lg in langs for f in sorted((langdata.LANG_DIR / lg / OVERLAY_FOLDER).rglob("*.json")) for rel in [f.relative_to(langdata.LANG_DIR / lg / OVERLAY_FOLDER).as_posix()]
        if overlay_drift(json.loads((DOMAIN_DIR / rel).read_text(encoding="utf-8")), json.loads(f.read_text(encoding="utf-8")))}, {})
    chk("another language's overlay gives only its names and request words (words_only)",
        words_only({"display_name": {"ko": "K", "x": 1}, "description": "D", "targets": {"person": {"aliases": ["K-p", PACK_ENTRIES], "description": "D",
                    "groups": {"g": {"request_keywords": ["K-g"], "note": "N"}, "h": {"note": "N"}}}}, "requests": ["R"], "report": {"scene": "S"}}),
        {"display_name": {"ko": "K"}, "targets": {"person": {"aliases": ["K-p", PACK_ENTRIES], "groups": {"g": {"request_keywords": ["K-g"]}}}}})
    ex = DOMAIN_DIR / "urban_street" / "queries" / "scenario1.json"
    if overlay_of(ex) is not None:                                     # a server language with prose for the example (Korean); an English server reads it as written
        chk("a query example is read with its overlay", read_json(ex)["description"] != json.loads(ex.read_text(encoding="utf-8"))["description"], True)
    # object targets (kind=object): a target by detection alone, without attributes — license plate pack
    obj = {"domain": "objtest", "version": "1", "targets": {"plate": {"kind": "object", "detector_classes": ["license_plate"], "regions": {"full": 1.0}, "groups": {}}}}
    chk("an object target is valid without groups", validate(obj), [])
    chk("an attribute target without groups is an error", i18n.source_text(i18n.Msg("domains.validate.groups_empty", target="p"))
        in validate({**obj, "targets": {"p": {"detector_classes": ["x"], "regions": {"full": 1.0}, "groups": {}}}}), True)
    chk("an unknown kind is an error", any("kind" in e for e in validate({**obj, "targets": {"p": {"kind": KO["self_test.40"], "detector_classes": ["x"], "regions": {"full": 1.0}}}})), True)
    chk("kind in the snapshot", runtime_snapshot(obj)["targets"]["plate"]["kind"], "object")
    chk("min_h validation", any("min_h" in e for e in validate({**obj, "targets": {"p": {"kind": "object", "detector_classes": ["x"], "regions": {"full": 1.0}, "min_h": 0}}})), True)
    chk("min_h in the snapshot", runtime_snapshot({**obj, "targets": {"p": {**obj["targets"]["plate"], "min_h": 20}}})["targets"]["p"]["min_h"], 20)
    chk("min_conf validation", any("min_conf" in e for e in validate({**obj, "targets": {"p": {**obj["targets"]["plate"], "min_conf": 1.5}}})), True)
    chk("min_conf in the snapshot", runtime_snapshot({**obj, "targets": {"p": {**obj["targets"]["plate"], "min_conf": 0.7}}})["targets"]["p"]["min_conf"], 0.7)
    # open-vocabulary detector prompts (prompts): used as is if the pack lists them, otherwise derived from the name · classes
    chk("prompts derived (from the classes)", target_prompts({"detector_classes": ["license_plate", "n_p"]}, "plate"), ["a license plate"])
    chk("prompts derived (short classes car · bus are kept)", target_prompts({"detector_classes": ["car", "bus", "p_p"]}, "vehicle"), ["a car", "a bus"])
    chk("prompts derived (English name first)", target_prompts({"display_name": {"en": "Fire extinguisher"}, "detector_classes": ["extinguisher"]}), ["a fire extinguisher", "an extinguisher"])
    chk("explicit prompts win", target_prompts({"prompts": ["a pothole on the road"], "detector_classes": ["pothole"]}), ["a pothole on the road"])
    chk("prompts validation (empty string)", any("prompts" in e for e in validate({**obj, "targets": {"p": {**obj["targets"]["plate"], "prompts": [""]}}})), True)
    chk("prompts validation (upper limit)", i18n.source_text(i18n.Msg("domains.validate.prompts_max", target="p", max=str(MAX_PROMPTS), n="9"))
        in validate({**obj, "targets": {"p": {**obj["targets"]["plate"], "prompts": [f"a thing {i}" for i in range(9)]}}}), True)
    chk("prompts in the snapshot", runtime_snapshot(obj)["targets"]["plate"]["prompts"], ["a license plate"])
    chk("the person sentence of the real pack urban_street", runtime_snapshot(d)["targets"]["person"]["prompts"][:1], ["a person"])
    chk("aliases validation", any("aliases" in e for e in validate({**obj, "targets": {"p": {**obj["targets"]["plate"], "aliases": ["", 1]}}})), True)
    chk("aliases in the summary", summary({**obj, "targets": {"p": {**obj["targets"]["plate"], "aliases": [KO["self_test.57"], "plate"]}}})["targets"]["p"]["aliases"], [KO["self_test.58"], "plate"])
    chk("car in the vehicle sentence of the real pack urban_street", "a car" in runtime_snapshot(d)["targets"]["vehicle"]["prompts"], True)
    print("self-test", "ok" if ok else "FAILED")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true"); ap.add_argument("--show", default=None)
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if a.show:
        print(json.dumps(load(a.show), ensure_ascii=False, indent=1)); return 0
    good, bad = list_domains()
    for d in good:
        print(f"{d['domain']:16} v{d['version']}  {display_name(d):12} targets {sorted(d['targets'])} "
              f"relations {sorted(d.get('relations') or {})} auxiliary {sorted(d.get('aux_groups') or {})}")
    for b in bad:
        print(f"  ✖ Excluded {b['file']}: {b['error'].splitlines()[0]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
