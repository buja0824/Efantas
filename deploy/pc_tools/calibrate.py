"""calibrate.py — search calibration: judges real alarms and fixes attribute labels and thresholds.

Turns the conclusions of an offline experiment directly into a procedure.
  - Having the LLM add comparison labels in advance without seeing the video is harmful (taxi true positives 10 → 0: 'a yellow car' overlapped the target).
  - Fixing based on the verdicts of real alarms works (sedan false positives 13 → 0, true positives 16 → 11).
So calibration takes four steps.
  1) Judge: a VLM (purpose judge) judges alarm crops as 'correct / wrong / unclear + what it really is'. A user verdict (feedback), if present, takes precedence.
  2) Propose: an LLM (purpose calibration) proposes changes **only within fixed knobs** — adding/removing comparison labels, min_prob, min_score, excluding the person's own body.
  3) Verify: on the PC, runs the same verdict code as the edge (ClipMatcher) with the same CLIP and rescores the current settings and the proposal.
     The proposal is discarded if it loses true positives (keeps less than 90% of them, by default) or does not reduce false positives.
  4) Apply: the server rebuilds the query npz and restarts the runner (no recompilation). It applies only to that search and is not written to the domain pack.
This module does only 1–3 and the recording of results. Applying (restarting the runner) is done by server.py.

No domain names or classes are hard-coded — only the request sentence, the groups of the query spec and the verdicts are used.
"""
from __future__ import annotations

import base64
import concurrent.futures as cf
import copy
import json
import math
import re
import sys
import time
from pathlib import Path

import numpy as np

from tasks import i18n, langdata  # standard-library-only modules

# Language of the texts here: verdicts · changes · reasons · progress lines go into the calibration record (result.json), the server's shared
# calibration state and the search spec, so they are the source text whatever thread or request runs this. Console lines follow i18n.t.
# criteria() is a fragment of the VLM prompt and stays as it is: its Korean words are read verbatim from tasks/lang/ko/calibrate.json.
_CRITERIA_KO = langdata.load("ko", "calibrate")["texts"]

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "jetson_active"))

LABEL_MAX = 60                  # length of one comparison label
LABELS_PER_GROUP_MAX = 16
KEEP_TP_MIN = 0.9               # verify: share of 'correct'-judged alarms the proposal must still catch
MIN_TP_FOR_AUTO = 3             # auto-apply needs at least this many 'correct' verdicts (a basis to judge recall)
JUDGE_BATCH = 6
JUDGE_GEN = {"reasoning_max_completion_tokens": 6000, "max_tokens": 800, "temperature": 0.0}
PROPOSE_GEN = {"reasoning_max_completion_tokens": 8000, "max_tokens": 1200, "temperature": 0.2}   # with 2000, reasoning used it all up on long observations and the response came back empty
RANGES = {"min_prob": (0.3, 0.9), "min_score": (0.0, 0.9), "exclude_self_body": (0.01, 0.3)}


# ─────────────────────────── images ───────────────────────────
def blank_label(img: np.ndarray, bbox) -> np.ndarray:
    """Grays out the 'MATCH 0.69' text band drawn on the edge snapshot — so the verdict of the VLM is not swayed by reading the text.
    Edge _draw: the text band sits above the box (inside the top of the box if there is no room), a rectangle with background (20,20,20). Its width is as far as the dark columns continue."""
    import cv2
    out = img.copy()
    x1, y1, x2, y2 = [int(v) for v in bbox]
    (_, th), base = cv2.getTextSize("MATCH 0.00", cv2.FONT_HERSHEY_SIMPLEX, 0.55, 2)
    ty = y1 - 6 if y1 - th - 10 > 0 else y1 + th + 6
    r0, r1 = max(0, ty - th - 4), min(out.shape[0], ty + base + 1)
    if r1 <= r0:
        return out
    dark = (out[r0:r1] < 45).all(axis=2)                    # text band background (20,20,20). Even columns with text strokes are background at the top and bottom
    x, stop = max(0, x1), min(out.shape[1], x1 + 700)
    while x < stop and float(dark[:, x].mean()) >= 0.3:
        x += 1
    out[r0:r1, max(0, x1 - 1):min(out.shape[1], x + 2)] = 128
    return out


def margin_crop(frame: np.ndarray, bbox, margin: float = 0.3, min_side: int = 64):
    """A crop with a margin around the box + the box coordinates inside the crop."""
    H, W = frame.shape[:2]
    x1, y1, x2, y2 = [int(v) for v in bbox]
    w, h = max(x2 - x1, 1), max(y2 - y1, 1)
    mx, my = max(int(w * margin), (min_side - w) // 2, 8), max(int(h * margin), (min_side - h) // 2, 8)
    cx1, cy1, cx2, cy2 = max(0, x1 - mx), max(0, y1 - my), min(W, x2 + mx), min(H, y2 + my)
    return frame[cy1:cy2, cx1:cx2].copy(), [x1 - cx1, y1 - cy1, x2 - cx1, y2 - cy1]


def vlm_jpeg(crop: np.ndarray, box, long_side: int = 448) -> str:
    """The image to send to the VLM: a JPEG (base64) with the target box marked by a red line, scaled to long_side on the long edge."""
    import cv2
    im = crop.copy()
    x1, y1, x2, y2 = [int(v) for v in box]
    cv2.rectangle(im, (x1, y1), (x2 - 1, y2 - 1), (0, 0, 255), 2)
    s = long_side / max(im.shape[:2])
    im = cv2.resize(im, (max(1, int(im.shape[1] * s)), max(1, int(im.shape[0] * s))), interpolation=cv2.INTER_CUBIC if s > 1 else cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, 88])
    return base64.b64encode(buf.tobytes()).decode("ascii") if ok else ""


# ─────────────────────────── 1) judge ───────────────────────────
def criteria(spec: dict) -> str:
    """Query spec → human-readable verdict criteria (gate groups excluded, negated conditions marked)."""
    def one(groups, rule):
        parts = []
        for g in groups:
            if g.get("gate"):
                continue
            parts.append(f"{g['name']}: {'NOT ' if g.get('negate') else ''}{g['target']}")
        need = (rule or {}).get("min_groups", len(parts))
        return (f"{', '.join(parts)}{_CRITERIA_KO['criteria.one.1']}{len(parts)}{_CRITERIA_KO['criteria.one.2']}{need}{_CRITERIA_KO['criteria.one.3']}" if parts
                else _CRITERIA_KO["criteria.one.4"])
    if spec.get("target_type") == "compound":
        return " / ".join(f"[{t['type']}] " + one(t["groups"], t.get("match_rule")) for t in spec.get("targets") or [])
    return f"[{spec.get('target_type')}] " + one(spec.get("groups") or [], spec.get("match_rule"))


JUDGE_SYS = ("You review the alarms of a video search. For each image, judge whether the target inside the red box satisfies the user's request. Gray bands are masks; ignore them.\n"
             "- If the part needed to check the request's condition (e.g. the head for a head attribute) is cut off or hidden inside the box, it is no_match — an alarm that cannot be checked is a wrong alarm. "
             "Do not judge something you cannot see as 'absent'.\n"
             "- If the box holds several targets, judge by the main target that looks largest. A piece of a target (part of an arm, a leg, a wheel) or something that is not a target is no_match.\n"
             "- Use unclear only when the part is visible but the image quality (blur, darkness, too small) does not allow a judgment.")


def _judge_batch(backend, request: str, crit: str, batch: list) -> dict:
    import llm_router
    import llm_status
    content = [{"type": "text", "text":
                f"Request: {request}\nCriteria: {crit}\nImages: {len(batch)}. One item per image.\n"
                'JSON only: {"items": [{"i": number, "verdict": "match|no_match|unclear", '
                '"actual": "what the target in the box really is, as a short English noun phrase (e.g. yellow bus, white hatchback, worker wearing a hard hat)", '
                '"why": "in Korean, at most 15 characters"}]}'}]
    for i, s in enumerate(batch, 1):
        content.append({"type": "text", "text": f"#{i}"})
        content.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + s["jpeg"], "detail": "high"}})
    msgs = [{"role": "system", "content": JUDGE_SYS}, {"role": "user", "content": content}]
    rb = llm_router.route(backend, "judge")
    try:
        txt = llm_router.chat_text(backend, msgs, "judge", timeout=180, gen=JUDGE_GEN, json_mode=True)
    except Exception as e:                                     # noqa: BLE001
        llm_status.record("judge", rb, False, e)
        raise
    llm_status.record("judge", rb, True)
    items = _json_obj(txt).get("items") or []
    out = {}
    for it in items:
        try:
            k = int(it.get("i")) - 1
        except (TypeError, ValueError):
            continue
        if 0 <= k < len(batch):
            v = str(it.get("verdict") or "").strip().lower()
            out[batch[k]["id"]] = {"verdict": v if v in ("match", "no_match", "unclear") else "unclear",
                                   "actual": str(it.get("actual") or "")[:LABEL_MAX], "why": str(it.get("why") or "")[:40], "by": "vlm", "model": rb[3]}
    return out


def judge(backend, request: str, spec: dict, samples: list, workers: int = 4, batch: int = JUDGE_BATCH) -> dict:
    """samples[i] = {id, jpeg(base64)} → {id: {verdict, actual, why, by}}. Samples with a user verdict are not sent to the VLM."""
    out = {}
    todo = []
    for s in samples:
        fb = s.get("feedback") or {}
        if fb.get("verdict") in ("true_positive", "false_positive"):
            actual = ", ".join(f"{k}={v}" for k, v in (fb.get("groups") or {}).items()) or (fb.get("reason") or "")
            out[s["id"]] = {"verdict": "match" if fb["verdict"] == "true_positive" else "no_match", "actual": actual[:LABEL_MAX],
                            "why": i18n.source_text(i18n.Msg("calibrate.judge.user_verdict")), "by": "user"}
        elif s.get("jpeg"):
            todo.append(s)
    crit = criteria(spec)
    chunks = [todo[i:i + batch] for i in range(0, len(todo), batch)]
    with cf.ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        futs = [ex.submit(_judge_batch, backend, request, crit, c) for c in chunks]
        for f in cf.as_completed(futs):
            try:
                out.update(f.result())
            except Exception as e:                             # noqa: BLE001  even if one batch fails, move on to the rest
                print(i18n.t("calibrate.judge.batch_failed", etype=str(type(e).__name__), error=str(str(e)[:160])))
    return out


# ─────────────────────────── 2) propose ───────────────────────────
PROPOSE_SYS = (
    "You are the engineer who tunes the settings of a zero-shot video judge. The judge crops each detection box for CLIP, and a group matches when its softmax top label among labels is the target"
    " (a negate group matches when the target is not the top label). Looking at the alarms a person has checked, propose only changes that cut false alarms while keeping the true ones.\n"
    "Rules:\n"
    "1. Add what the 'actual' of a false alarm shows as a comparison label: a short English noun phrase that fits the group's template (e.g. 'a bus', 'a truck' for a group whose target is 'a taxi').\n"
    "2. Never add a label whose meaning overlaps the target (no 'a yellow car' for the target 'a taxi' — it would steal true alarms too). Do not change the target string.\n"
    "3. If an existing label seems to steal true alarms, take it out with remove_labels. The target cannot be removed.\n"
    "4. Raise min_prob (lower bound of the group's top probability, 0.3–0.9) or min_score (lower bound of the mean target probability, 0–0.9) only when false-alarm scores are clearly lower than true ones.\n"
    "5. If the wearer's own arm or body keeps showing up as false alarms on a first-person camera, propose options.exclude_self_body (0.05–0.2).\n"
    "6. If the evidence is weak, change nothing. Do not change group names, templates or the number of groups.\n"
    'JSON only: {"groups": [{"name": "...", "add_labels": [], "remove_labels": [], "min_prob": null}], '
    '"match_rule": {"min_prob": null, "min_score": null}, "options": {"exclude_self_body": null}, "reason": "one or two sentences in Korean"}')


def _groups_view(spec: dict) -> list:
    gs = spec.get("groups") or []
    return [{"name": g["name"], "template": g["template"], "labels": g["labels"], "target": g["target"],
             **({"negate": True} if g.get("negate") else {}), **({"min_prob": g["min_prob"]} if g.get("min_prob") is not None else {})}
            for g in gs if not g.get("gate")]


def propose(backend, request: str, spec: dict, samples: list, verdicts: dict, options: dict | None = None) -> dict:
    import llm_router
    import llm_status
    obs = []
    for s in samples:
        v = verdicts.get(s["id"])
        if not v or v["verdict"] == "unclear":
            continue
        obs.append({"verdict": "TP" if v["verdict"] == "match" else "FP", "actual": v.get("actual"), "score": s.get("score"),
                    "edge": {k: f"{a.get('label')} {a.get('prob')}" for k, a in (s.get("attributes") or {}).items()}})
    user = json.dumps({"request": request, "groups": _groups_view(spec), "match_rule": spec.get("match_rule"),
                       "options": {"exclude_self_body": (options or {}).get("exclude_self_body")}, "observations": obs}, ensure_ascii=False)
    msgs = [{"role": "system", "content": PROPOSE_SYS}, {"role": "user", "content": user}]
    rb = llm_router.route(backend, "calibration")
    try:
        txt = llm_router.chat_text(backend, msgs, "calibration", timeout=240, gen=PROPOSE_GEN, json_mode=True)
    except Exception as e:                                     # noqa: BLE001
        llm_status.record("calibration", rb, False, e)
        raise
    llm_status.record("calibration", rb, True)
    return {**_json_obj(txt), "_model": rb[3], "_n_obs": len(obs)}


def _num(x, lo, hi):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) else round(max(lo, min(hi, v)), 3)


def apply_proposal(spec: dict, prop: dict, atoms_out: list | None = None) -> tuple[dict, list, dict]:
    """Checks the proposal and turns it into a new spec. Returns (new spec, list of changes (human-readable sentences), option changes).
    Given atoms_out, fills it with atomic changes ({kind, group?, label?, key?, value?, text}) that can each be verified separately."""
    new = copy.deepcopy(spec)
    changes, opts = [], {}
    atoms = atoms_out if atoms_out is not None else []
    by = {g["name"]: g for g in new.get("groups") or [] if not g.get("gate")}
    for pg in prop.get("groups") or []:
        g = by.get(pg.get("name")) if isinstance(pg, dict) else None
        if g is None:
            continue
        tgt = g["target"].strip().lower()
        for lb in pg.get("remove_labels") or []:
            if isinstance(lb, str) and lb in g["labels"] and lb.strip().lower() != tgt:
                g["labels"].remove(lb); changes.append(i18n.source_text(i18n.Msg("calibrate.apply_proposal.label_removed", group=str(g['name']), label=str(lb))))
                atoms.append({"kind": "remove_label", "group": g["name"], "label": lb, "text": changes[-1]})
        for lb in pg.get("add_labels") or []:
            if not isinstance(lb, str):
                continue
            lb = re.sub(r"\s+", " ", lb).strip()[:LABEL_MAX]
            low = lb.lower()
            if not lb or low == tgt or low in (x.lower() for x in g["labels"]) or len(g["labels"]) >= LABELS_PER_GROUP_MAX:
                continue
            core = re.sub(r"^(a|an|the)\s+", "", tgt)
            if core and re.search(r"(^|\W)" + re.escape(core) + r"($|\W)", low):   # a label containing the target word ('a yellow taxi') overlaps
                continue
            g["labels"].append(lb); changes.append(i18n.source_text(i18n.Msg("calibrate.apply_proposal.label_added", group=str(g['name']), label=str(lb))))
            atoms.append({"kind": "add_label", "group": g["name"], "label": lb, "text": changes[-1]})
        mp = _num(pg.get("min_prob"), *RANGES["min_prob"]) if pg.get("min_prob") is not None else None
        if mp is not None and mp != g.get("min_prob"):
            changes.append(f"{g['name']}: min_prob {g.get('min_prob', i18n.source_text(i18n.Msg('calibrate.apply_proposal.rule_value')))} → {mp}"); g["min_prob"] = mp
            atoms.append({"kind": "group_min_prob", "group": g["name"], "value": mp, "text": changes[-1]})
    mr = prop.get("match_rule") or {}
    rule = new.setdefault("match_rule", {})
    for k in ("min_prob", "min_score"):
        v = _num(mr.get(k), *RANGES[k]) if mr.get(k) is not None else None
        if v is not None and v != rule.get(k):
            changes.append(i18n.source_text(i18n.Msg("calibrate.apply_proposal.rule_changed", key=str(k),
                                                     old=str(rule.get(k, i18n.source_text(i18n.Msg("calibrate.apply_proposal.none")))), new=str(v)))); rule[k] = v
            atoms.append({"kind": "rule", "key": k, "value": v, "text": changes[-1]})
    sb = (prop.get("options") or {}).get("exclude_self_body")
    if sb is not None:
        v = _num(sb, *RANGES["exclude_self_body"])
        if v is not None:
            opts["exclude_self_body"] = v; changes.append(i18n.source_text(i18n.Msg("calibrate.apply_proposal.self_body", value=str(v))))
    return new, changes, opts


# ─────────────────────────── 3) verify ───────────────────────────
class HfClipRunner:
    """PC runner injected into ClipMatcher — the image encoder of the same CLIP checkpoint as the edge TRT engine (normalized output)."""
    size, u8 = 224, False

    def __init__(self, model_name: str):
        import torch
        from transformers import AutoModel
        self.torch = torch
        self.dev = "cuda" if torch.cuda.is_available() else "cpu"
        self.model = AutoModel.from_pretrained(model_name, dtype=torch.float32).eval().to(self.dev)
        self.cache: dict = {}

    def run(self, blob: np.ndarray) -> np.ndarray:
        key = hash(blob.tobytes())                             # the same crop is encoded only once even when scored twice (current settings and proposal)
        if key in self.cache:
            return self.cache[key]
        x = self.torch.from_numpy(np.ascontiguousarray(blob)).to(self.dev)
        with self.torch.no_grad():
            f = self.model.get_image_features(pixel_values=x)
            f = f.pooler_output if hasattr(f, "pooler_output") else f
            f = self.torch.nn.functional.normalize(f, dim=-1).cpu().numpy().astype(np.float32)
        self.cache[key] = f
        return f


_RUNNERS: dict = {}


def _runner(model_name: str) -> HfClipRunner:
    if model_name not in _RUNNERS:
        _RUNNERS[model_name] = HfClipRunner(model_name)
    return _RUNNERS[model_name]


def _matcher(spec: dict, runner, workdir: Path):
    """Spec → temporary npz → ClipMatcher (the same verdict code as the edge: region crops · gates · top cut-off · negation · min_prob)."""
    from clip_matcher import ClipMatcher
    from make_query import build
    workdir.mkdir(parents=True, exist_ok=True)
    p = workdir / f"calib_{abs(hash(json.dumps(spec, sort_keys=True, ensure_ascii=False))) % 10**10}.npz"
    np.savez(p, **build(copy.deepcopy(spec), extra_models=[], detector_owl=""))   # only the verdict group embeddings — detector (OWL) sentences and extra layers are not used for verification
    return ClipMatcher(None, str(p), runner=runner)


def rescore(spec: dict, samples: list, runner, workdir: Path) -> dict:
    """Whether each sample matches under this spec → {id: (matched, score)}. min_score applies here too (same rule as the edge)."""
    m = _matcher(spec, runner, workdir)
    out = {}
    for s in samples:
        if s.get("crop") is None:
            continue
        r = m.match_many(s["crop"], [s["box"]], [s.get("type")] if spec.get("target_type") == "compound" else None)[0]
        out[s["id"]] = (bool(r["matched"]), float(r["score"]))
    return out


def verify(spec: dict, new_spec: dict, samples: list, verdicts: dict, workdir: Path, model_name: str | None = None) -> dict:
    runner = _runner(model_name or spec.get("model"))
    cur, new = rescore(spec, samples, runner, workdir), rescore(new_spec, samples, runner, workdir)
    def tally(res):
        tp = sum(1 for k, (m, _) in res.items() if m and (verdicts.get(k) or {}).get("verdict") == "match")
        fp = sum(1 for k, (m, _) in res.items() if m and (verdicts.get(k) or {}).get("verdict") == "no_match")
        return {"tp": tp, "fp": fp}
    a, b = tally(cur), tally(new)
    lost = [k for k, (m, _) in cur.items() if m and not new.get(k, (False,))[0] and (verdicts.get(k) or {}).get("verdict") == "match"]
    keep_ok = a["tp"] == 0 or b["tp"] >= math.ceil(KEEP_TP_MIN * a["tp"])
    fp_down = b["fp"] < a["fp"]
    ok = keep_ok and fp_down
    why = (i18n.source_text(i18n.Msg("calibrate.verify.passed")) if ok else (i18n.source_text(i18n.Msg("calibrate.verify.loses_tp")) if not keep_ok
                                                                           else i18n.source_text(i18n.Msg("calibrate.verify.fp_not_reduced"))))
    # auto-apply is stricter: only when not a single judged true positive is lost. In a simulation, true positives in the later section dropped 16 → 11 even though the calibration section held
    auto_ok = ok and not lost and a["tp"] >= MIN_TP_FOR_AUTO
    return {"current": a, "proposed": b, "lost_tp": lost, "ok": ok, "auto_ok": auto_ok, "why": why,
            "judged": len([v for v in verdicts.values() if v["verdict"] != "unclear"]),
            "rescored": len(cur), "model": model_name or spec.get("model"),
            "recall_checkable": a["tp"] >= MIN_TP_FOR_AUTO}


TP_DROP_MAX = 0.05             # refuse an atomic change if it cuts the target probability (score) of 'correct'-judged alarms by more than this on average — risk of losing later true positives


def apply_atoms(spec: dict, atoms: list) -> dict:
    new = copy.deepcopy(spec)
    by = {g["name"]: g for g in new.get("groups") or []}
    for a in atoms:
        g = by.get(a.get("group"))
        if a["kind"] == "add_label" and g is not None and a["label"] not in g["labels"]:
            g["labels"].append(a["label"])
        elif a["kind"] == "remove_label" and g is not None and a["label"] in g["labels"] and a["label"] != g["target"]:
            g["labels"].remove(a["label"])
        elif a["kind"] == "group_min_prob" and g is not None:
            g["min_prob"] = a["value"]
        elif a["kind"] == "rule":
            new.setdefault("match_rule", {})[a["key"]] = a["value"]
    return new


def _variant(M, sp: dict):
    """A matcher that uses only the labels and rules of spec sp, taken from matcher M built once with the union spec (no text embedding recomputation)."""
    V = copy.copy(M)
    byname = {g["name"]: g for g in sp.get("groups") or []}
    groups, temb = [], {}
    for g in M.groups:
        src = byname.get(g["name"])
        labels = list(src["labels"]) if (src is not None and not g.get("gate")) else list(g["labels"])
        ng = {**g, "labels": labels}
        ng.pop("min_prob", None)
        if src is not None and src.get("min_prob") is not None:
            ng["min_prob"] = src["min_prob"]
        groups.append(ng)
        temb[g["name"]] = M.text_emb[g["name"]][[g["labels"].index(lb) for lb in labels]]
    V.groups, V.groups_by_type, V.text_emb = groups, {None: groups}, temb
    V.rule = {**M.rule, **(sp.get("match_rule") or {})}
    V.rule_by_type = {None: V.rule}
    return V


def _score_all(V, samples) -> dict:
    return {s["id"]: (bool(r["matched"]), float(r["score"])) for s in samples if s.get("crop") is not None
            for r in [V.match_many(s["crop"], [s["box"]], None)[0]]}


def select_atoms(spec: dict, atoms: list, samples: list, verdicts: dict, workdir: Path, model_name: str | None = None) -> dict:
    """Scores each atomic change separately and keeps only those that 'reduce false positives and neither lose nor lower true positives'. If the combination loses true positives, the most harmful ones are removed first."""
    runner = _runner(model_name or spec.get("model"))
    union = apply_atoms(spec, [a for a in atoms if a["kind"] == "add_label"])
    M = _matcher(union, runner, workdir)
    base = _score_all(_variant(M, spec), samples)
    tps = [k for k, v in verdicts.items() if v["verdict"] == "match" and base.get(k, (False,))[0]]
    fps = [k for k, v in verdicts.items() if v["verdict"] == "no_match" and base.get(k, (False,))[0]]

    def effect(sp):
        r = _score_all(_variant(M, sp), samples)
        drop = [base[k][1] - r[k][1] for k in tps if k in r]
        return {"fp_removed": sum(1 for k in fps if not r[k][0]), "tp_lost": sum(1 for k in tps if not r[k][0]),
                "tp_drop": round(sum(drop) / len(drop), 3) if drop else 0.0}
    rows, keep = [], []
    for a in atoms:
        e = effect(apply_atoms(spec, [a]))
        ok = e["fp_removed"] >= 1 and e["tp_lost"] == 0 and e["tp_drop"] <= TP_DROP_MAX
        rows.append({**{k: v for k, v in a.items()}, **e, "kept": ok})
        if ok:
            keep.append(a)
    while keep:
        e = effect(apply_atoms(spec, keep))
        if e["tp_lost"] == 0:
            break
        worst = max(keep, key=lambda a: next(r["tp_drop"] for r in rows if r["text"] == a["text"]))
        keep.remove(worst)
        next(r for r in rows if r["text"] == worst["text"])["kept"] = False
    return {"atoms": rows, "kept": keep, "base": {"tp": len(tps), "fp": len(fps)}}


# ─────────────────────────── all at once ───────────────────────────
def run(backend, request: str, spec: dict, samples: list, workdir: Path, options: dict | None = None, log=print) -> dict:
    """Judge → propose → verify. Does not apply. Returns: a dict for the record (including new_spec)."""
    t0 = time.time()
    res = {"started_at": time.strftime("%Y-%m-%d %H:%M:%S"), "n_samples": len(samples)}
    log(i18n.source_text(i18n.Msg("calibrate.run.judging", n=len(samples))))
    verdicts = judge(backend, request, spec, samples)
    res["verdicts"] = verdicts
    n = {k: sum(1 for v in verdicts.values() if v["verdict"] == k) for k in ("match", "no_match", "unclear")}
    res["judged"] = n
    if n["no_match"] == 0:
        res.update(status="no_change", why=i18n.source_text(i18n.Msg("calibrate.run.no_false_positive", match=str(n['match']), unclear=str(n['unclear']))),
                   elapsed_s=round(time.time() - t0, 1))
        return res
    log(i18n.source_text(i18n.Msg("calibrate.run.judged", match=str(n['match']), no_match=str(n['no_match']), unclear=str(n['unclear']))))
    prop = propose(backend, request, spec, samples, verdicts, options)
    atoms: list = []
    new_spec, changes, opts = apply_proposal(spec, prop, atoms)
    res.update(proposal={k: v for k, v in prop.items() if not k.startswith("_")}, proposal_model=prop.get("_model"), proposed_changes=changes,
               changes=changes, option_changes=opts)
    if not changes:
        res.update(status="no_change", changes=[], why=i18n.source_text(i18n.Msg("calibrate.run.no_proposal")) + str(prop.get("reason") or ""),
                   elapsed_s=round(time.time() - t0, 1))
        return res
    log(i18n.source_text(i18n.Msg("calibrate.run.selecting", n=len(changes))))
    try:
        sel = select_atoms(spec, atoms, samples, verdicts, workdir)
        res["selection"] = sel["atoms"]
        new_spec = apply_atoms(spec, sel["kept"])
        changes = [a["text"] for a in sel["kept"]]
        res["changes"] = changes
        if not changes:
            res.update(status="rejected", why=i18n.source_text(i18n.Msg("calibrate.run.none_kept")), elapsed_s=round(time.time() - t0, 1))
            return res
        ver = verify(spec, new_spec, samples, verdicts, workdir)
    except Exception as e:                                     # noqa: BLE001  without verification, no auto-apply
        ver = {"ok": False, "why": i18n.source_text(i18n.Msg("calibrate.run.verify_failed", etype=str(type(e).__name__), error=str(str(e)[:120]))), "error": True}
    res["verification"] = ver
    res["new_spec"] = new_spec
    res.update(status="proposed" if ver.get("ok") else "rejected", why=ver.get("why"), elapsed_s=round(time.time() - t0, 1))
    return res


def _json_obj(txt: str) -> dict:
    try:
        return json.loads(txt[txt.index("{"):txt.rindex("}") + 1])
    except ValueError:
        return {}


def self_test() -> bool:
    import json as _fx_json
    from pathlib import Path as _FxPath
    KO = _fx_json.loads((_FxPath(__file__).resolve().parent / "fixtures" / "ko" / (_FxPath(__file__).stem + ".json")).read_text(encoding="utf-8"))   # Korean test inputs
    ok = True

    def chk(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print(f"  FAIL {name}: {got!r} != {want!r}")
        else:
            print(f"  ok   {name}")
    spec = {"target_type": "vehicle", "groups": [
        {"name": "color", "template": "a photo of a {} car", "labels": ["white", "black", "yellow"], "target": "yellow"},
        {"name": "body", "template": "a photo of {}", "labels": ["a taxi", "a sedan", "an SUV"], "target": "a taxi"},
        {"name": "_head_visible", "template": "{}", "labels": ["head", "hand"], "target": "head", "gate": {"kind": "head_visible"}}],
        "match_rule": {"min_groups": 2, "min_prob": 0.45}}
    prop = {"groups": [{"name": "body", "add_labels": ["a bus", "a yellow taxi", "a taxi", "a truck"], "remove_labels": ["a taxi", "an SUV"]},
                       {"name": "_head_visible", "add_labels": ["x"]}, {"name": "nope", "add_labels": ["y"]}],
            "match_rule": {"min_prob": 0.95, "min_score": 0.6}, "options": {"exclude_self_body": 0.1}}
    new, ch, opts = apply_proposal(spec, prop)
    body = next(g for g in new["groups"] if g["name"] == "body")
    chk("comparison label added · overlap refused · target kept", body["labels"], ["a taxi", "a sedan", "a bus", "a truck"])
    chk("gates · missing groups are not touched", next(g for g in new["groups"] if g["name"] == "_head_visible")["labels"], ["head", "hand"])
    chk("an out-of-range min_prob goes to the upper limit", new["match_rule"]["min_prob"], 0.9)
    chk("min_score", new["match_rule"]["min_score"], 0.6)
    chk("options", opts, {"exclude_self_body": 0.1})
    chk("the original is left as is", spec["groups"][1]["labels"], ["a taxi", "a sedan", "an SUV"])
    chk("the decision criteria sentence", criteria(spec), KO["self_test.7"])
    fb = judge(None, "r", spec, [{"id": 1, "feedback": {"verdict": "false_positive", "groups": {"body": "a bus"}}}])
    chk("the user's decision wins over the VLM", (fb[1]["verdict"], fb[1]["by"], fb[1]["actual"]), ("no_match", "user", "body=a bus"))
    img = np.full((100, 200, 3), 200, np.uint8)
    img[18:46, 50:130] = 20                                   # mock text band
    img[28:32, 60:120] = (0, 0, 255)                          # text stroke
    out = blank_label(img, [50, 45, 120, 90])
    chk("the text band is removed", int(out[30, 60, 0]), 128)
    c, b = margin_crop(np.zeros((720, 1280, 3), np.uint8), [0, 0, 40, 40])
    chk("the margin crop stays inside the frame", (b[0], b[1]) == (0, 0) and c.shape[0] > 40, True)
    print("calibrate self_test:", "OK" if ok else "FAIL")
    return ok


if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
    raise SystemExit(0 if self_test() else 1)
