"""
fetch→deploy vertical slice (CLIP-type only) — swap a model with a one-line request like 'swap the attribute matcher for a more accurate one'

  request → HF search (license grade filter, family clip) → LLM pick → gate (production only)
  → export_clip (ONNX + reference embeddings) → scp → Jetson TRT build → verify_engine (cosine·latency)
  → card update → deploy manifest update (PC + Jetson) → from then on the query compiler·runner read the new model

  python fetch_deploy.py 'swap the attribute matcher for a more accurate model'
  python fetch_deploy.py --pick openai/clip-vit-base-patch16     # skip the LLM pick (also used for rollback)
  python fetch_deploy.py "..." --dry-run                          # only up to search·pick·gate
"""
from __future__ import annotations

import shlex
import argparse
import functools
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

from tasks import i18n
import model_registry as R
from compile_query import KIND_LOCAL, LABEL_LOCAL, LOCAL_BACKEND, _call, backend_kind, select_backend
from orchestrator import JETSON_DIR, ensure_sllm, is_local, scp, ssh

HERE = Path(__file__).resolve().parent
LAYERS = {
    "matcher":  {"task": "zero-shot-image-classification", "query": "clip", "families": {"clip"},
                 "manifest_key": "attribute_matcher", "role": i18n.source_text(i18n.Msg("fetch_deploy.top.role_matcher"))},
    "detector": {"task": "object-detection", "query": "rtdetr", "families": {"rtdetr", "owlvit"},
                 "manifest_key": "detector", "role": i18n.source_text(i18n.Msg("fetch_deploy.top.role_detector")),
                 # the open-vocabulary detector (OWLv2) has HF task zero-shot-object-detection, so the search above misses it — cards registered in the registry are added to the candidates
                 "fallback_cards": {"family": "owlvit", "task": "zero-shot-object-detection"}},
    # second detector: with a single detector slot, putting in a plate model drops people·vehicles.
    # the runner loads all detect layers, so one more line here gives combinations like "COCO + plates".
    "detector2": {"task": "object-detection", "query": "rtdetr", "families": {"rtdetr", "owlvit"},
                  "manifest_key": "detector2", "role": i18n.source_text(i18n.Msg("fetch_deploy.top.role_detector2")),
                  "fallback_cards": {"family": "owlvit", "task": "zero-shot-object-detection"}},
    "verifier": {"task": "zero-shot-image-classification", "query": "clip", "families": {"clip"},
                 "manifest_key": "verifier", "role": i18n.source_text(i18n.Msg("fetch_deploy.top.role_verifier")), "when": "matched"},
    # sLLM for edge report sentences: not part of the CV chain but a separate process (llama-server). The GGUF goes in the device's llm/ and is restarted·verified.
    "edge_llm": {"task": "text-generation", "query": "gguf", "families": {"gguf"},
                 "manifest_key": "edge_llm", "role": i18n.source_text(i18n.Msg("fetch_deploy.top.role_edge_llm")), "type": "llm"},
    "owl_verifier": {"task": "zero-shot-object-detection", "query": "owlv2", "families": {"owlvit"},
                     "manifest_key": "owl_verifier", "role": i18n.source_text(i18n.Msg("fetch_deploy.top.role_owl_verifier")), "when": "matched"},
}
# detector class → query target type mapping (COCO naming). The runner picks trigger classes by target_type
TARGET_CLASS_MAP = {"person": ["person", "Person"], "vehicle": ["car", "truck", "bus", "motorbike", "motorcycle"]}   # fallback when the packs cannot be read


def targets_for_classes(classes: list) -> dict:
    """Detector class list → target type mapping. Built **from targets[].detector_classes of the scenario packs (scenarios/*.json)** — targets of a new domain
    are set by the packs, not the code. If several packs use the same target name, they are merged. If the packs cannot be read, it falls back to the built-in table."""
    cset = set(classes or [])
    out: dict = {}
    try:
        import domains
        packs, _ = domains.list_domains()
    except Exception:                                          # noqa: BLE001
        packs = []
    for d in packs:
        for t, v in (d.get("targets") or {}).items():
            hit = [c for c in (v.get("detector_classes") or []) if c in cset]
            if hit:
                out.setdefault(t, [])
                out[t] += [c for c in hit if c not in out[t]]
    for t, names in TARGET_CLASS_MAP.items():                  # the built-in table only supplements (e.g. 'Person' of the warehouse Model A)
        hit = [c for c in names if c in cset]
        if hit:
            out.setdefault(t, [])
            out[t] += [c for c in hit if c not in out[t]]
    return out
MODELS_DIR = HERE / "models"                      # export outputs (gitignore)
DEVICE = os.environ.get("EFANTAS_DEVICE") or "jetson-orin-nano"      # registry name of the device this server handles (PC local runtime: pc-local)
ENGINE_KEY = f"{DEVICE}/trt10.3/fp16" if DEVICE == "jetson-orin-nano" else f"{DEVICE}/trt/fp16"   # card engines[] key — the old key is kept as-is
DEVICE_CONSTRAINTS = ("Device: Jetson Orin Nano 8GB, TensorRT fp16. The image encoder runs on 3 regions per person (full body / upper body / head), "
                      "so the latency budget of one encoding is about 40 ms or less. The ViT-B size (≈150M parameters, 224px) is safe at 8–20 ms; "
                      "the ViT-L size (≈430M) takes 60 ms+ and loses real time, so choose it only when 'accuracy first' is stated. "
                      "Deployed now: {current}.")
PICK_LANGUAGE = "Korean" if i18n.DEFAULT == i18n.KO else "English"   # the language of the pick's reason and expected change: the server's
PICK_PROMPT = """You are the edge CV deployment orchestrator. From the candidate list, pick the **one** model that best fits the user's request.
Rules: no model outside the candidates. For an accuracy request, prefer, at the same size, the model with the smaller patch (patch16) and the one trained on more data.
For a speed request, patch32. Do not pick the model that is deployed now (it is a replacement request) — but if there is no better candidate, pick the current model and give the reason.
For a detector (object-detection) request: pick **a model that has the detection class of the target the request points at**. If a 'requested target' is given below, only candidates with that class are valid;
if there are several, choose by downloads · training data · size (real time). With no requested target (a general request), pick a general COCO model and avoid models fine-tuned for a specific domain.
On Orin Nano the r18 size (≈20M) is real time; r50 (43M) only when accuracy comes first.
An open-vocabulary detector (owlvit, zero-shot: detects any target from a sentence, no fixed classes) is slow on Orin Nano at ≈4 fps —
pick it when no fine-tuned candidate has the requested target's class, or when the request asks for "any object / zero-shot / by a sentence / many kinds at once".
{constraints}
Output one JSON object: {{"hf_id": "...", "reason": "one or two sentences in {language}", "expected": "expected change (latency · accuracy), in {language}"}}"""


def log(msg: str, status=None):
    print(msg, flush=True)
    if status:
        status(msg)


def _pack_targets_in_request(request: str | None) -> list:
    """Scenario pack targets the request sentence refers to [(pack, target id, target definition)] — when a target's Korean/English name·id appears in the request.
    No domain words are hard-coded: all matching vocabulary comes from scenarios/*.json."""
    if not request:
        return []
    req = request.lower()
    try:
        import domains
        packs, _ = domains.list_domains()
    except Exception:                                          # noqa: BLE001
        return []
    out = []
    for d in packs:
        for t, v in (d.get("targets") or {}).items():
            dn = v.get("display_name") or {}
            # aliases are used for request matching too. But **one-character aliases (the one-syllable Korean word for car) are left out of substring matching** — a Korean
            # request for a car plate used to make vehicles a required target too, so the plate model came out 'insufficient'. One-character aliases are used only in the compile prompt (LLM context judgment).
            keys = [k for k in [dn.get("ko"), dn.get("en"), t] + [a for a in (v.get("aliases") or []) if len(a.strip()) >= 2] if k]
            if any(k.lower() in req for k in keys):
                out.append((d.get("domain"), t, v))
    return out


def search_terms_for_request(request: str | None) -> list[str]:
    """HF search terms from the request sentence — the English names and detection class names of the pack targets the request refers to."""
    terms: list[str] = []
    for _, t, v in _pack_targets_in_request(request):
        dn = v.get("display_name") or {}
        for term in [dn.get("en")] + [c.replace("_", " ") for c in (v.get("detector_classes") or [])]:
            if term and term.lower() not in [x.lower() for x in terms]:
                terms.append(term)
    return terms


def required_targets_for_request(request: str | None) -> dict:
    """Targets the request refers to → the class candidates a model must have to detect them (the packs' detector_classes). Empty means a general request."""
    req: dict = {}
    for _, t, v in _pack_targets_in_request(request):
        req.setdefault(t, [])
        req[t] += [c for c in (v.get("detector_classes") or []) if c not in req[t]]
    return req


def _is_open_vocab(card: dict) -> bool:
    return card.get("family") == "owlvit" or "zero-shot" in str(card.get("task") or "")


def _has_required(card: dict, required: dict) -> bool:
    if _is_open_vocab(card):                                   # detects by sentence — can handle any target even without a class list
        return True
    cls = set(card.get("classes") or [])
    return all(any(c in cls for c in classes) for classes in required.values())


def _fallback_cards(L: dict) -> list[dict]:
    """Fallback-family cards registered in the registry (open-vocabulary detectors) — adds to the candidates those the family search misses because their HF task differs."""
    fb = L.get("fallback_cards")
    if not fb:
        return []
    return [c for c in R.list_cards() if c.get("source") == "hf" and c.get("family") == fb["family"] and c.get("task") == fb["task"]
            and c.get("export_supported") and c.get("license_tier") == "production"]


def defect_reason(card: dict) -> str | None:
    """Models with known defects are removed **from the pick candidates**. They must be filtered before the export-stage rejection
    so the LLM does not 'pick and then fail'. Basis: the architecture defect table (KNOWN_ISSUES) · the card's known_issue · failed compatibility check items."""
    archs = ((card.get("provenance") or {}).get("architectures") or [])
    issue = R.known_issue_for(archs)                           # checked **again against the current defect table**, not the value written on the card — old cards have an empty known_issue
    if issue:
        return f"{', '.join(archs)}: {issue}"
    if card.get("known_issue"):
        return str(card["known_issue"])
    fails = [c for c in ((card.get("compat") or {}).get("checks") or []) if c.get("status") == "fail"]
    if fails:
        return i18n.t("fetch_deploy.defect_reason.compat_failed") + "; ".join(f"{c.get('name')}: {c.get('msg')}" for c in fails)
    return None


def find_candidates(current_hf_id: str | None, layer: str = "matcher", limit: int = 30, request: str | None = None,
                    excluded: list | None = None) -> list[dict]:
    """Union of candidates found by family name + candidates found by **search terms extracted from the request**. Without the request-based search only general COCO models come up,
    and models fitting requests like 'potholes·plates' cannot get into the candidates."""
    L = LAYERS[layer]
    queries = [L["query"]] + [t for t in search_terms_for_request(request) if t.lower() != L["query"].lower()]
    seen, cands = set(), []
    for q in queries:
        for c in R.search_hf(L["task"], q, limit=limit, min_tier="production", families=L["families"]):
            if c["export_supported"] and c["hf_id"] not in seen:
                seen.add(c["hf_id"]); cands.append(c)
    if len(queries) > 1:
        print(i18n.t("fetch_deploy.find_candidates.request_terms", terms=str(queries[1:]), n=str(len(cands))), file=sys.stderr)
    for c in _fallback_cards(L):
        if c["hf_id"] not in seen:
            seen.add(c["hf_id"]); cands.append(c)
    if current_hf_id and not any(c["hf_id"] == current_hf_id for c in cands):
        cands.append(R.hf_card(current_hf_id))
    kept = []
    for c in cands:
        why = defect_reason(c)
        if why:
            print(i18n.t("fetch_deploy.find_candidates.excluded", model=str(c['hf_id']), why=str(why[:90])), file=sys.stderr)
            if excluded is not None:
                excluded.append({"hf_id": c["hf_id"], "reason": why})
        else:
            kept.append(c)
    return kept


def _cand_line(c: dict) -> str:
    m, io = c["metrics"], c["io_contract"]
    if c.get("family") == "rtdetr":
        cls = c.get("classes") or []
        return (f'- {c["hf_id"]}: {m.get("params_m") or "?"}M params, {io.get("image_size") or "?"}px, '
                f'{len(cls)} classes ({", ".join(cls[:6])}…), license={c["license"]}, downloads={m.get("downloads")}')
    if _is_open_vocab(c):
        return (f'- {c["hf_id"]}: {m.get("params_m") or "?"}M params, open-vocabulary (zero-shot) detector — detects any target from a sentence, '
                f'Orin Nano ≈4 fps, license={c["license"]}, downloads={m.get("downloads")}')
    return (f'- {c["hf_id"]}: {m.get("params_m") or "?"}M params, {io.get("image_size") or "?"}px, '
            f'patch{io.get("patch_size") or "?"}, license={c["license"]}, downloads={m.get("downloads")}')


def pick_model(request: str, cands: list[dict], current_hf_id: str | None, local_only: bool, required: dict | None = None) -> dict:
    """LLM pick. If `required` (request targets → required classes, derived from the packs) is given, it goes into the prompt, and if the pick lacks those classes
    **the code corrects it** — a model that cannot carry out the request is not returned as 'the pick' (the LLM has picked COCO for a plate request)."""
    backend = select_backend(local_only)
    required = required or {}
    req_txt = ""
    if required:
        req_txt = "\nRequested target (scenario pack): " + "; ".join(f"{t} → the candidate's classes must include one of {classes}" for t, classes in required.items()) + \
                  "\nA candidate without such a class cannot carry out the request, so it must not be picked."
    sysmsg = PICK_PROMPT.format(constraints=DEVICE_CONSTRAINTS.format(current=current_hf_id or "none") + req_txt, language=PICK_LANGUAGE)
    user = "Request: " + request + "\n\nCandidates (all passed the license gate):\n" + "\n".join(_cand_line(c) for c in cands)
    messages = [{"role": "system", "content": sysmsg}, {"role": "user", "content": user}]
    ids = {c["hf_id"] for c in cands}
    for attempt in range(3):
        try:
            raw = _call(backend, messages, purpose="model_pick")
        except Exception as e:
            if backend_kind(backend) != KIND_LOCAL:
                print(i18n.t("fetch_deploy.pick_model.local_fallback", error=str(type(e).__name__)))
                backend = LOCAL_BACKEND
                continue
            raise
        try:
            pick = json.loads(raw)
        except json.JSONDecodeError:
            pick = {}
        if pick.get("hf_id") in ids:
            pick["backend"] = backend[0]
            chosen = next(c for c in cands if c["hf_id"] == pick["hf_id"])
            if required and not _has_required(chosen, required):
                able = sorted((c for c in cands if _has_required(c, required)),           # fine-tunes that have the classes → open vocabulary (slow), in that order
                              key=lambda c: (_is_open_vocab(c), -((c.get("metrics") or {}).get("downloads") or 0)))
                if not able:
                    raise SystemExit(i18n.t("fetch_deploy.pick_model.no_capable", required=str(list(required)), pick=str(pick['hf_id']), classes=str(chosen.get('classes'))))
                fixed = {"hf_id": able[0]["hf_id"], "backend": backend[0],
                         "reason": i18n.t("fetch_deploy.pick_model.corrected", pick=str(pick['hf_id']), required=str(list(required)), chosen=str(able[0]['hf_id']),
                                   reason=str(pick.get('reason', '')[:80])),
                         "expected": pick.get("expected", ""), "corrected_from": pick["hf_id"]}
                return fixed
            return pick
        messages += [{"role": "assistant", "content": raw},
                     {"role": "user", "content": f"hf_id is not among the candidates: {pick.get('hf_id')!r}. Output only the JSON again, choosing among the candidates."}]
    raise RuntimeError(i18n.t("fetch_deploy.pick_model.no_valid_pick"))


CLIP_U8_INPUT = True     # CLIP types use uint8 NHWC input engines (normalization inside the graph) — edge CPU preprocessing −5.5ms/target. --float-input for the old way
DET_U8_INPUT = True      # HF RT-DETR also takes uint8 NHWC input — CPU preprocessing per frame 12.0→~2ms. Does not apply to TAO (local card) engines


def use_local_runtime() -> tuple[str, str]:
    """Sets up the PC local runtime (this PC is the analysis device): device ID·engine key·runner directory. Values given first through environment variables are kept.
    Shared by the server (--jetson local) and tools that run without the server (local_llm.py install) — without it on the tool side, applying a local LLM without the server
    fails looking for the start script in the remote device's default folder. Returns (device ID, runtime folder)."""
    global DEVICE, ENGINE_KEY
    import orchestrator as orch
    dev = os.environ.get("EFANTAS_DEVICE") or "pc-local"
    given = bool(os.environ.get("EFANTAS_RUNTIME_DIR"))
    rdir = os.environ.get("EFANTAS_RUNTIME_DIR") or "~/.efantas/runtime"
    os.environ["EFANTAS_DEVICE"], os.environ["EFANTAS_RUNTIME_DIR"] = dev, rdir      # children launched afterwards (agents·tools) get the same values
    again = orch.RUNNER_DIR_SOURCE == "local-default" and orch.JETSON_DIR == rdir       # second call: the default written to the environment above is not read as a 'value given by the user'
    orch.set_runner_dir(rdir, "EFANTAS_RUNTIME_DIR" if given and not again else "local-default")   # JETSON_DIR·LLM_DIR as well
    DEVICE = dev
    ENGINE_KEY = f"{dev}/trt10.3/fp16" if dev == "jetson-orin-nano" else f"{dev}/trt/fp16"
    R.DEFAULT_DEVICE = dev
    return dev, rdir


def hf_revision(hf_id: str) -> str | None:
    """The HF commit this PC actually downloaded and used (the snapshot name the cache's main points to). None if unknown — not guessed."""
    try:
        from huggingface_hub import try_to_load_from_cache
        got = try_to_load_from_cache(hf_id, "config.json")
        return Path(got).parent.name if isinstance(got, str) else None
    except Exception:                                          # noqa: BLE001
        return None


def prefetch_text_side(hf_id: str, status=None) -> bool:
    """Attribute sentence embeddings (make_query·common task API) load the text side of the same model together with its preprocessing config·tokenizer. The ONNX export fetches only the weights and
    config, so the rest is fetched here — planning·running do not download (offline), so if it is missing, attribute conditions fail at run time."""
    try:
        from transformers import AutoProcessor
        AutoProcessor.from_pretrained(hf_id)
        return True
    except Exception as e:                                     # noqa: BLE001  the deploy continues — the attribute plan states the reason as 'not ready'
        log(i18n.t("fetch_deploy.prefetch_text_side.failed", etype=str(type(e).__name__), error=str(str(e)[:80])), status)
        return False


def export_model(hf_id: str, family: str = "clip", force: bool = False, u8: bool | None = None) -> tuple[Path, Path, dict]:
    if family == "rtdetr":
        from export_detector import export
        u8 = DET_U8_INPUT if u8 is None else u8
    elif family == "owlvit":
        from export_owl import export
        u8 = False
    else:
        from export_clip import export
        u8 = CLIP_U8_INPUT if u8 is None else u8
    slug = R._slug(hf_id) + ("_u8" if u8 else "")
    out = MODELS_DIR / slug / f"{slug}.onnx"
    meta_p = Path(str(out).replace(".onnx", ".meta.json"))
    ref = Path(str(out).replace(".onnx", "_ref.npz"))
    if out.exists() and ref.exists() and meta_p.exists() and not force:
        return out, ref, json.loads(meta_p.read_text())
    out.parent.mkdir(parents=True, exist_ok=True)
    meta = export(hf_id, out, u8=True) if u8 else export(hf_id, out)
    rev = hf_revision(hf_id)                                   # the commit just downloaded and made into ONNX — kept beside the outputs so later reuse uses the same value
    if rev:
        meta["hf_revision"] = rev
        meta_p.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    return out, ref, meta


def push_manifest(host: str, man: dict):
    """PC manifest to the device's deploy_manifest.json (the two copies are always updated together)"""
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, prefix="deploy_manifest_") as f:
        json.dump(man, f, ensure_ascii=False, indent=2)
    scp(host, Path(f.name), f"{JETSON_DIR}/deploy_manifest.json")
    Path(f.name).unlink()


def commit_manifest(host: str, man: dict):
    """**Upload to the device first, then save on the PC**.
    In the reverse order, a failed transfer would leave only the PC on the new configuration and the two copies would diverge — in that state
    there is no saying what the 'runnable configuration' is. If the transfer fails, the PC also stays as before."""
    push_manifest(host, man)
    R.save_manifest(man)


def _serialized(fn):
    """Runs a function that modifies the manifest within **one read-check-save boundary**.
    If another request changes the configuration after the read and before the save, the write lands on something other than what was checked."""
    @functools.wraps(fn)
    def inner(*a, **k):
        with R.manifest_lock(DEVICE):
            return fn(*a, **k)
    return inner


def restorable(man: dict | None = None, with_changes: bool = False) -> list:
    """Previous configurations that can be restored — the most recent history entry per layer.
    Only entries with an engine file name are candidates (without one it is not a runnable configuration).
    With `with_changes`, each candidate gets **what would change on restoring it** (`changes`), computed against the same manifest —
    a failed computation is marked with `changes: None` + `changes_error` (so the app does not guess)."""
    man = man or R.load_manifest(DEVICE)
    seen, out = set(), []
    for h in reversed(man.get("history") or []):
        name = h.get("layer")
        if not name or name in seen or not h.get("engine"):
            continue
        seen.add(name)
        cur = (man.get("layers") or {}).get(name)
        # candidate token — content hash of the history entry. The configuration revision (layers/chain) **cannot identify history changes**,
        # so the configuration and the candidate are pinned separately.
        tok = hashlib.sha256(json.dumps({"layer": name, **{k: v for k, v in h.items() if k != "layer"}},
                                        sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]
        out.append({"layer": name, "engine": h.get("engine"), "card_id": h.get("card_id"), "hf_id": h.get("hf_id"),
                    "at": h.get("removed_at") or h.get("replaced_at"),
                    "candidate_token": tok,
                    "was": "removed" if h.get("removed_at") else "replaced",
                    "current": ({"card_id": cur.get("card_id"), "hf_id": cur.get("hf_id"), "engine": cur.get("engine")} if cur else None)})
    if with_changes:
        for o in out:
            try:
                o["changes"] = layer_changes(man, restore_plan(man, o["layer"], candidate_token=o["candidate_token"])["manifest"], o["layer"])
            except SystemExit as e:                                # noqa: PERF203 — report per-candidate computation failures as they are
                o["changes"], o["changes_error"] = None, str(e)
    return out




class DeployCancelled(Exception):
    """A cancel request was found at a stage boundary. stage = at which boundary, partial = leftover partial outputs."""

    def __init__(self, stage: str, partial: dict | None = None):
        super().__init__(i18n.source_text(i18n.Msg("device_job.cancelled_before", stage=str(stage))))   # the server's language — in Korean the text this always built
        self.stage, self.partial = stage, partial or {}


class LlmApplyFailed(RuntimeError):
    """Applying the edge sLLM (restart·verification) failed — carries the rollback result. restored_previous: True | False (the restore failed too)"""

    def __init__(self, msg: str, stage: str, restored_previous: bool):
        super().__init__(msg)
        self.stage, self.restored_previous = stage, restored_previous


def _cancel_at(cancel_check, stage: str, **partial):
    """Stage boundary — DeployCancelled if a cancel was requested. Once the record (commit) stage is entered, there is no more cancelling."""
    if cancel_check is not None and cancel_check(stage) and stage != "commit":
        raise DeployCancelled(stage, partial)


class StaleConfig(SystemExit):
    """The configuration·candidate seen on screen differ from the current ones — blocked **before saving**, and the device is unchanged.

    This differs from rejections of a request that is itself wrong (no layer·no engine) in that, after reloading
    and confirming, the user can retry as-is. The API must report the two as different states so the app can decide whether to retry.
    Inherits SystemExit so old callers that do not know this exception still catch it as before."""


def _check_revision(man: dict, expected: str | None, current_hint: str | None = None) -> str | None:
    """Whether the configuration the user saw on screen **is still the same** — judged inside the lock against the manifest read now.

    A value the caller read beforehand (`current_hint`) is not used for the judgment, because it cannot catch changes between that read
    and the save. If that differs, only a notice is printed. Returns the current configuration's revision."""
    now = R.config_revision(man)
    if current_hint and current_hint != now:
        print(i18n.source_text(i18n.Msg("fetch_deploy._check_revision.hint_differs", hint=str(current_hint), now=str(now))))
    if expected and expected != now:
        raise StaleConfig(i18n.source_text(i18n.Msg("fetch_deploy._check_revision.stale", expected=str(expected), now=str(now))))
    return now


def layer_changes(before: dict, after: dict, name: str) -> dict:
    """**What else changes** with this change — before/after per layer setting key and the chain order.
    Even with the same model ID, enabled·when·combine can differ. The post-save report and the pre-save preview use **the same computation**."""
    b = (before.get("layers") or {}).get(name) or {}
    a = (after.get("layers") or {}).get(name) or {}
    diff = {k: {"before": b.get(k), "after": a.get(k)} for k in sorted(set(b) | set(a)) if b.get(k) != a.get(k)}
    cb, ca = R.manifest_chain(before), R.manifest_chain(after)
    return {"layer": diff, "chain": {"before": cb, "after": ca} if cb != ca else None,
            "note": i18n.source_text(i18n.Msg("fetch_deploy.layer_changes.note"))}


def restore_plan(man: dict, name: str, candidate_token: str | None = None, engines: list | None = None) -> dict:
    """**Only computes** how a restore would change the manifest — no save·transfer·runner restart.
    `restore_layer` uses this function as-is, so the preview and the execution cannot diverge. The input `man` is not modified."""
    import copy
    man = copy.deepcopy(man)
    prev = next((h for h in restorable(man) if h["layer"] == name), None)
    if not prev:
        raise SystemExit(i18n.source_text(i18n.Msg("fetch_deploy.restore_plan.nothing_to_restore", name=str(name), available=str([h['layer'] for h in restorable(man)]))))
    if candidate_token and prev.get("candidate_token") != candidate_token:
        raise StaleConfig(i18n.source_text(i18n.Msg("fetch_deploy.restore_plan.candidate_changed", chosen=str(candidate_token), now=str(prev.get('candidate_token')))))
    if engines is not None and prev["engine"] not in engines:
        raise SystemExit(i18n.source_text(i18n.Msg("fetch_deploy.restore_plan.no_engine", engine=str(prev['engine']))))
    hist = man.get("history") or []
    idx = max(i for i, h in enumerate(hist) if h.get("layer") == name and h.get("engine") == prev["engine"])
    entry = dict(hist[idx])
    entry.pop("removed_at", None); entry.pop("replaced_at", None); entry.pop("layer", None)
    cur = (man.get("layers") or {}).get(name)
    if cur:                                            # keep the current one in history and restore (so the restore can be undone too)
        man.setdefault("history", []).append({"layer": name, **cur, "replaced_at": R.now_iso()})
    man.setdefault("layers", {})[name] = entry
    man["chain"] = R.manifest_chain(man)      # save the computed order as-is — so the device manifest explains itself
    return {"manifest": man, "entry": entry, "candidate": prev}


LLM_DIR = f"{JETSON_DIR}/llm"                      # where deployed GGUFs live (shared by device·PC local, under the runner directory)
LLM_PORT = 8080


def llm_params_for_device() -> dict:
    """Per-device llama-server settings. The Jetson cannot share the GPU with the TRT engines, so CPU (0 layers); a PC with a dedicated GPU puts everything on the GPU."""
    jetson = DEVICE.startswith("jetson")
    # ctx: 1536 on the Jetson because of KV cache memory (for alert sentences). 8192 on a PC with a dedicated GPU — so the query compile prompt (about 1900 tokens)
    # can also fall back to this sLLM (1536 gives 400 exceed_context_size). 8192 rather than 4096:
    # natural language → task spec interpretation takes a 2.4k-token prompt·2.7k on retry + a 1.5k response cap, which exceeds 4096
    params = {"n_gpu_layers": 0 if jetson else 99, "ctx_size": 1536 if jetson else 8192, "n_parallel": 1, "n_threads": 6 if jetson else 8, "port": LLM_PORT}
    if not jetson:                                              # PC: if the official build installed by the local LLM helper exists, launch with it (supports new model architectures)
        import local_llm
        rt = local_llm.installed_runtime()
        if rt:
            params["server"] = rt["server"]
    return params


def _llm_write_config(host: str, model_path: str, params: dict):
    cfg = json.dumps({"model": model_path, **params}, ensure_ascii=False)
    ssh(host, f"cat > {JETSON_DIR}/edge_llm.json <<'EOF'\n{cfg}\nEOF", timeout=20)


def _llm_restart(host: str, wait_s: int = 180) -> float:
    """Stops llama-server, brings it back up with start_llm_server.sh, and waits for health. Returns: seconds taken."""
    ssh(host, f"fuser -k {LLM_PORT}/tcp >/dev/null 2>&1; sleep 1; cd {JETSON_DIR} && "
              f"(EFANTAS_SLLM_OWNER={__import__('shlex').quote(__import__('orchestrator').SLLM_OWNER)} setsid nohup bash start_llm_server.sh "
              f"> /tmp/llm_server.log 2>&1 < /dev/null &); echo launched", timeout=30)
    t0 = time.time()
    while time.time() - t0 < wait_s:
        time.sleep(3)
        if "up" in ssh(host, f"curl -sf -m 3 http://127.0.0.1:{LLM_PORT}/health >/dev/null && echo up || echo down", timeout=20):
            return round(time.time() - t0, 1)
    raise RuntimeError(i18n.source_text(i18n.Msg("fetch_deploy._llm_restart.timeout", seconds=str(wait_s))))


def _llm_evict(host: str, path: str | None):
    """Drops a GGUF no longer used after a swap from the page cache (posix_fadvise, no root needed). On the Jetson the CPU·GPU share the same RAM, so
    if a 3GB model's cache remains, the runner start right after can hit cuCtxCreate OOM (seen once)."""
    if not path:
        return
    ssh(host, "python3 -c \"import os,sys\np=sys.argv[1]\n"
              "fd=os.open(p,os.O_RDONLY); os.posix_fadvise(fd,0,0,os.POSIX_FADV_DONTNEED); os.close(fd)\" "
              f"{shlex.quote(str(path))} 2>/dev/null; echo evicted", timeout=20)


def _split_parts(local_gguf: str | None, file: str) -> list:
    """For a split GGUF (…-00001-of-0000N.gguf), all part names in the same folder; otherwise [file]"""
    m = re.match(r"(.*)-(\d{5})-of-(\d{5})\.gguf$", file)
    if not (m and local_gguf):
        return [file]
    return [f"{m.group(1)}-{i:05d}-of-{m.group(3)}.gguf" for i in range(1, int(m.group(3)) + 1)]


def _place_local(src: Path, dst: Path):
    """Same-PC placement — a hard link (same file system), otherwise a copy. GGUFs are never rewritten, so linking is safe"""
    src = Path(os.path.realpath(src))                           # a symbolic link (HF cache) becomes the real file — link() does not follow links
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".placing")
    tmp.unlink(missing_ok=True)
    try:
        os.link(src, tmp)
    except OSError:
        shutil.copy2(src, tmp)
    os.replace(tmp, dst)


def _plain_file_name(name) -> bool:
    """A model file name from a repository listing: path segments of letters, digits, '.', '_', '+' and '-', each starting with a letter or
    digit — no spaces, quotes or shell characters, no '..', no leading '/' or '-'."""
    return isinstance(name, str) and len(name) <= 300 and re.fullmatch(r"[\w][\w.+-]*(/[\w][\w.+-]*)*", name) is not None


def _llm_smoke(host: str, expect_file: str, timeout: int = 180) -> dict:
    raw = ssh(host, f"cd {JETSON_DIR} && python3 llm_smoke.py --expect-file {shlex.quote(str(expect_file))} --timeout {int(timeout)} 2>/dev/null | tail -1",
              timeout=timeout + 30)
    try:
        return json.loads(raw.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"ok": False, "error": i18n.t("fetch_deploy._llm_smoke.unreadable", output=str(raw[-200:]))}


def _deploy_llm(card: dict, pick: dict, host: str, dry_run: bool = False, status=None,
                expected_revision: str | None = None, t0: float | None = None, file: str | None = None, cancel_check=None,
                local_dir: str | None = None, server: str | None = None, overrides: dict | None = None) -> dict:
    """Edge sLLM swap: download the GGUF → check device free memory → transfer → edge_llm.json + llama-server restart →
    verify with one real report prompt (JSON format·latency) → record card·manifest. If verification fails, roll back to the previous settings.
    local_dir: a GGUF folder already downloaded and checked (local LLM helper) — nothing is downloaded. server: the llama-server to use (the official build the helper installed)."""
    t0 = t0 or time.time()
    io = card.get("io_contract") or {}
    file = file or io.get("file")
    files = {f["name"]: f for f in (io.get("files") or [])}
    if local_dir and file and (Path(local_dir) / file).is_file():
        files = {}                                              # files pinned by the helper — may differ from the repository's current list (revision pinned)
    elif not file or (files and file not in files):
        raise RuntimeError(i18n.t("fetch_deploy._deploy_llm.file_needed", files=str(list(files) or i18n.t("fetch_deploy._deploy_llm.no_list"))))
    if not _plain_file_name(file):                             # from the repository's file list: it goes into device commands
        raise RuntimeError(i18n.t("fetch_deploy._deploy_llm.bad_file_name"))
    size_mb = (files.get(file) or {}).get("size_mb") or (round((Path(local_dir) / file).stat().st_size / 1e6) if local_dir else 0)
    params = llm_params_for_device()
    if server and is_local(host):
        params["server"] = server                               # server in the settings file takes precedence over the environment variable (EFANTAS_LLAMA_SERVER)
    params.update({k: v for k, v in (overrides or {}).items() if k in ("n_gpu_layers", "ctx_size", "n_threads")})   # e.g. a model that does not fit the GPU goes to CPU (0 layers)
    man = R.load_manifest(DEVICE)
    cur = man["layers"].get("edge_llm") or {}
    log(i18n.t("fetch_deploy._deploy_llm.start", model=str(card.get('hf_id') or card['card_id']), file=str(file), size_mb=str(size_mb or '?'), device=str(DEVICE),
               gpu_layers=str(params['n_gpu_layers'])), status)
    # free memory — the sLLM and CV engines share the same RAM (Jetson 8GB). The current sLLM's RSS comes back once it is stopped, so it is added
    mem = ssh(host, "awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo; "
                    "ps -o rss= -C llama-server 2>/dev/null | awk '{s+=$1} END{print int(s/1024)}'", timeout=20).split()
    avail = (int(mem[0]) if mem and mem[0].isdigit() else 0) + (int(mem[1]) if len(mem) > 1 and mem[1].isdigit() else 0)
    need = int(size_mb * 1.15 + 400) if size_mb else 0
    if need and avail and avail < need:
        raise RuntimeError(i18n.t("fetch_deploy._deploy_llm.memory_short", need=str(need), size_mb=str(size_mb), avail=str(avail)))
    if dry_run:
        return {"pick": pick, "card": card, "dry_run": True, "file": file, "size_mb": size_mb, "params": params,
                "memory": {"available_mb": avail, "needed_mb": need}, "excluded": []}
    _cancel_at(cancel_check, "download")
    # download (PC cache) → transfer to device (skipped if the size is the same)
    local_gguf = (card.get("artifacts") or {}).get("gguf") if card.get("source") != "hf" else None   # local output: no download
    if local_dir:
        local_gguf = str(Path(local_dir) / file)
    if not local_gguf:
        from huggingface_hub import hf_hub_download
        slug = card["hf_id"].replace("/", "__")
    parts = (files.get(file) or {}).get("parts") or _split_parts(local_gguf, file)  # for a split GGUF, all parts (the main file = part 1)
    if not all(_plain_file_name(x) for x in parts):
        raise RuntimeError(i18n.t("fetch_deploy._deploy_llm.bad_file_name"))
    remote = f"{LLM_DIR}/{file}"
    ssh(host, f"mkdir -p {LLM_DIR}", timeout=20)
    for part in parts:
        if local_gguf:
            local = Path(local_gguf).parent / part
            if not local.is_file():
                raise RuntimeError(i18n.t("fetch_deploy._deploy_llm.part_missing", path=str(local)))
        else:
            local = Path(hf_hub_download(card["hf_id"], part, local_dir=str(MODELS_DIR / slug),
                                         revision=((card.get("provenance") or {}).get("catalog") or {}).get("revision")))   # default catalog cards are downloaded at the verified commit
        if is_local(host):                                      # same PC: a hard link (the disk is not written twice), otherwise a copy
            dst = Path(os.path.expanduser(LLM_DIR)) / part
            if not (dst.is_file() and os.path.samefile(dst, local)):
                log(i18n.t("fetch_deploy._deploy_llm.place", part=str(part), dir=str(LLM_DIR), size_mb=f"{local.stat().st_size / 1e6:.0f}"), status)
                _place_local(local, dst)
            else:
                log(i18n.t("fetch_deploy._deploy_llm.place_skipped", part=str(part)), status)
            continue
        have = ssh(host, f"stat -c %s {LLM_DIR}/{part} 2>/dev/null || echo 0", timeout=20).strip()
        if have != str(local.stat().st_size):
            log(i18n.t("fetch_deploy._deploy_llm.send", part=str(part), host=str(host), dir=str(LLM_DIR), size_mb=f"{local.stat().st_size / 1e6:.0f}"), status)
            scp(host, local, f"{LLM_DIR}/")
        else:
            log(i18n.t("fetch_deploy._deploy_llm.send_skipped", part=str(part)), status)
    remote_abs = ssh(host, f"readlink -f {remote}", timeout=20).strip() or remote
    _cancel_at(cancel_check, "restart", file=file)             # if cancelled here, llama-server stays as it is (not touched yet)
    prev_cfg = ssh(host, f"cat {JETSON_DIR}/edge_llm.json 2>/dev/null", timeout=20).strip()
    # restart + verification
    _llm_write_config(host, remote_abs, params)
    log(i18n.t("fetch_deploy._deploy_llm.restart"), status)
    stage = "restart"
    try:
        up_s = _llm_restart(host)
        stage = "verify"
        ver = _llm_smoke(host, file)
        if not ver.get("ok"):
            raise RuntimeError(i18n.t("fetch_deploy._deploy_llm.verify_failed", error=str(ver.get('error') or (i18n.t("fetch_deploy._deploy_llm.json_mismatch") + str(ver.get('alert_text'))[:80]))))
    except Exception as e:
        # roll back to the previous settings — files that were not there before are left in place (the next attempt skips the transfer)
        if prev_cfg:
            ssh(host, f"cat > {JETSON_DIR}/edge_llm.json <<'EOF'\n{prev_cfg}\nEOF", timeout=20)
        else:
            ssh(host, f"rm -f {JETSON_DIR}/edge_llm.json", timeout=20)
        restored = True
        try:
            _llm_restart(host)
        except Exception as e2:                             # noqa: BLE001
            restored = False
            log(i18n.t("fetch_deploy._deploy_llm.restore_failed_too", error=str(e2)), status)
        raise LlmApplyFailed(f"{e} — " + (i18n.t("fetch_deploy._deploy_llm.restored") if restored else i18n.t("fetch_deploy._deploy_llm.not_restored")),
                             stage, restored) from e
    log(i18n.t("fetch_deploy._deploy_llm.verified", up_s=str(up_s), latency_s=str(ver['latency_s']), tokens_per_s=str(ver.get('tokens_per_s')), sample=str(ver.get('alert_text'))), status)
    # cancelled after restart·verification — roll back to the previous sLLM and record nothing. The record check and the commit entry are decided by the server under the same lock
    if cancel_check is not None and (cancel_check("record") or cancel_check("commit")):
        restored = None
        try:
            if prev_cfg:
                ssh(host, f"cat > {JETSON_DIR}/edge_llm.json <<'EOF'\n{prev_cfg}\nEOF", timeout=20)
            else:
                ssh(host, f"rm -f {JETSON_DIR}/edge_llm.json", timeout=20)
            _llm_restart(host); restored = True
        except Exception as e:                                 # noqa: BLE001  a failed rollback is recorded truthfully too
            restored = i18n.t("fetch_deploy._deploy_llm.restore_failed", etype=str(type(e).__name__), error=str(e))
        raise DeployCancelled("record", {"file": file, "restored_previous": restored})
    if cur.get("path") and cur.get("path") != remote_abs:
        _llm_evict(host, cur["path"])                          # empty the previous model's page cache to give memory back for starting the runner
    # card·manifest
    prev_ver = (card.get("verified") or {}).get(DEVICE) or {}
    card.setdefault("verified", {})[DEVICE] = {"mode": "llm_smoke", "date": time.strftime("%Y-%m-%d"), "file": file, "size_mb": size_mb,
                                               "health_s": up_s, "latency_s": ver["latency_s"], "tokens_per_s": ver.get("tokens_per_s"),
                                               "json_ok": ver["json_ok"], "sample": ver.get("alert_text"), "severity": ver.get("severity"),
                                               "params": params, **{k: prev_ver[k] for k in ("runner_fps", "runner_fps_note") if k in prev_ver}}
    card.setdefault("artifacts", {})["gguf"] = file
    R.save_merged(card)
    with R.manifest_lock(DEVICE):
        man = R.load_manifest(DEVICE)
        _check_revision(man, expected_revision)
        cur = man["layers"].get("edge_llm") or {}
        if cur and cur.get("engine") != file:
            man.setdefault("history", []).append({"layer": "edge_llm", **cur, "replaced_at": R.now_iso()})
        man["layers"]["edge_llm"] = {"card_id": card["card_id"], "hf_id": card["hf_id"], "engine": file, "path": remote_abs,
                                     "type": "llm", "family": "gguf", "runtime": "llama-server", "port": params["port"],
                                     "n_gpu_layers": params["n_gpu_layers"], "ctx_size": params["ctx_size"],
                                     "n_parallel": params["n_parallel"], "n_threads": params["n_threads"],
                                     **({"server": params["server"]} if params.get("server") else {}),
                                     "role": LAYERS["edge_llm"]["role"], "reason": pick.get("reason", ""), "enabled": True}
        man["chain"] = R.manifest_chain(man)
        commit_manifest(host, man)
    _oplog("deploy", layer="edge_llm", hf_id=card["hf_id"], engine=file, seconds=round(time.time() - t0), verified=ver, chain=man["chain"])
    log(i18n.t("fetch_deploy._deploy_llm.done", model=str(card.get('hf_id') or card['card_id']), file=str(file), seconds=f"{time.time() - t0:.0f}"), status)
    return {"pick": pick, "card": card, "verified": ver, "engine": file, "file": file, "params": params}


def llm_apply_layer(host: str, layer: dict | None) -> None:
    """After a restore·removal, sets llama-server to the manifest's edge_llm (if missing, the default = the script's default model)."""
    prev_model = None
    try:
        prev_model = json.loads(ssh(host, f"cat {JETSON_DIR}/edge_llm.json 2>/dev/null", timeout=20) or "{}").get("model")
    except (ValueError, TypeError):
        pass
    if layer and layer.get("path"):
        _llm_write_config(host, layer["path"], {k: layer.get(k, v) for k, v in llm_params_for_device().items()})
    else:
        ssh(host, f"rm -f {JETSON_DIR}/edge_llm.json", timeout=20)
    _llm_restart(host)
    if prev_model and prev_model != (layer or {}).get("path"):
        _llm_evict(host, prev_model)


@_serialized
def restore_layer(name: str, host: str, engines: list | None = None, candidate_token: str | None = None,
                  expected_revision: str | None = None, current_revision: str | None = None) -> dict:
    """Restores a layer to the most recent configuration in history (to return to a runnable configuration after removal/failure).
    Restores only after confirming the engine actually exists on the device — restoring to a missing engine would keep the runner from starting.

    `current_revision` is **no longer used for the judgment**. It is a value the caller read beforehand,
    so it cannot catch changes between that read and the save. The argument stays for old callers, and if its value differs from
    the configuration read now, only that fact is reported (no judgment is made)."""
    man = R.load_manifest(DEVICE)
    # whether the configuration·candidate the user saw on screen are unchanged. If changed, do not save and have them look again.
    # the revision is recomputed from **the manifest read now** — a value the caller read beforehand cannot catch changes
    # after it. This comparison means something only when the check and the save are under the same lock.
    _check_revision(man, expected_revision, current_revision)
    plan = restore_plan(man, name, candidate_token=candidate_token, engines=engines)
    man, entry = plan["manifest"], plan["entry"]
    commit_manifest(host, man)
    # an edge_llm (sLLM) restore takes effect through a llama-server restart, not a runner restart — the caller calls llm_apply_layer() outside the lock (up to 3 minutes)
    _oplog("layer_restore", layer=name, engine=entry.get("engine"), card_id=entry.get("card_id"), chain=man.get("chain"))
    print(i18n.source_text(i18n.Msg("fetch_deploy.restore_layer.restored", name=str(name), model=str(entry.get('hf_id') or entry.get('card_id')), engine=str(entry.get('engine')),
                                    chain=' → '.join(R.manifest_chain(man)))))
    print(i18n.source_text(i18n.Msg("fetch_deploy.restore_layer.restart_needed")))
    return man


@_serialized
def remove_layer(name: str, host: str, expected_revision: str | None = None) -> dict:
    """Layer removal = take it out of the manifest and update chain (engine files are kept — re-adding skips the build).
    With `expected_revision`, it removes only if the configuration seen on screen is unchanged."""
    man = R.load_manifest(DEVICE)
    _check_revision(man, expected_revision)
    if name not in man.get("layers", {}):
        raise SystemExit(i18n.source_text(i18n.Msg("fetch_deploy.remove_layer.no_layer", name=str(name), layers=str(list(man.get('layers', {}))))))
    gone = man["layers"].pop(name)
    man.setdefault("history", []).append({"layer": name, **gone, "removed_at": R.now_iso()})
    man["chain"] = [n for n in R.manifest_chain(man) if n != name]
    commit_manifest(host, man)
    _oplog("layer_remove", layer=name, chain=man["chain"])
    print(i18n.source_text(i18n.Msg("fetch_deploy.remove_layer.removed", name=str(name), chain=' → '.join(man['chain']))))
    return man


@_serialized
def set_combine(layer_name: str, policy: str, host: str, weight: float | None = None,
                groups: list[str] | None = None) -> dict:
    """Changes a conditional layer's combine policy (replace/groups/avg/vote) — updates the PC·Jetson manifests together. Takes effect on runner restart."""
    if policy not in ("replace", "groups", "avg", "vote"):
        raise SystemExit(i18n.t("fetch_deploy.set_combine.bad_policy", policy=str(policy)))
    man = R.load_manifest(DEVICE)
    L = man.get("layers", {}).get(layer_name)
    if not L:
        raise SystemExit(i18n.t("fetch_deploy.remove_layer.no_layer", name=str(layer_name), layers=str(list(man.get('layers', {})))))
    comb = dict(L.get("combine") or {})
    comb["policy"] = policy
    if weight is not None:
        comb["weight"] = float(weight)
    if groups:
        comb["groups_from_layer"] = groups
    if policy == "groups" and not comb.get("groups_from_layer"):
        raise SystemExit(i18n.t("fetch_deploy.set_combine.groups_needed"))
    L["combine"] = comb
    commit_manifest(host, man)
    _oplog("combine_set", layer=layer_name, combine=comb)
    print(i18n.t("fetch_deploy.set_combine.done", layer=str(layer_name), combine=str(json.dumps(comb, ensure_ascii=False))))
    return comb


@_serialized
def set_layer(layer_name: str, host: str, enabled: bool | None = None, base: bool | None = None,
              target_types: list[str] | None = None, expected_revision: str | None = None) -> dict:
    """Layer ON/OFF · Base designation · applicable target types (target_types) — updates the PC·Jetson manifests together, takes effect on runner restart.
    Base (the always-on detector) cannot be turned off, nor can the first attribute layer (the main matcher; the reference model for query embeddings).
    With `expected_revision`, it changes only if the configuration seen on screen is unchanged."""
    man = R.load_manifest(DEVICE)
    _check_revision(man, expected_revision)
    L = man.get("layers", {}).get(layer_name)
    if not L:
        raise SystemExit(i18n.source_text(i18n.Msg("fetch_deploy.remove_layer.no_layer", name=str(layer_name), layers=str(list(man.get('layers', {}))))))
    chain = R.manifest_chain(man)
    if enabled is not None:
        if not enabled and layer_name == R.base_layer(man):
            raise SystemExit(i18n.source_text(i18n.Msg("fetch_deploy.set_layer.base_cannot_off", name=str(layer_name))))
        first_attr = next((n for n in chain if R.layer_type(n, man["layers"][n]) == "attribute"), None)
        if not enabled and layer_name == first_attr:
            raise SystemExit(i18n.source_text(i18n.Msg("fetch_deploy.set_layer.matcher_cannot_off", name=str(layer_name))))
        L["enabled"] = bool(enabled)
    if base:
        if R.layer_type(layer_name, L) != "detect":
            raise SystemExit(i18n.source_text(i18n.Msg("fetch_deploy.set_layer.base_detect_only", name=str(layer_name), type=str(R.layer_type(layer_name, L)))))
        for n in man["layers"]:
            man["layers"][n].pop("base", None)
        L["base"] = True; L["enabled"] = True
    if target_types is not None:
        tt = [t for t in target_types if t]
        if tt:
            L["target_types"] = tt
        else:
            L.pop("target_types", None)
    commit_manifest(host, man)
    _oplog("layer_set", layer=layer_name, enabled=L.get("enabled", True), base=bool(L.get("base")), target_types=L.get("target_types"))
    print(i18n.source_text(i18n.Msg("fetch_deploy.set_layer.done", name=str(layer_name), enabled=str(L.get('enabled', True)), base=str(bool(L.get('base'))),
                                    target_types=str(L.get('target_types')))))
    return L


def show_chain():
    man = R.load_manifest(DEVICE)
    print(i18n.t("fetch_deploy.show_chain.chain"), " → ".join(R.manifest_chain(man)))
    for n in R.manifest_chain(man):
        L = man["layers"][n]
        flags = ("BASE " if n == R.base_layer(man) else "") + ("OFF " if not R.layer_enabled(L) else "") + (f"types={','.join(L['target_types'])} " if L.get("target_types") else "")
        print(f"  {n:<18} {R.layer_type(n, L):<9} when={L.get('when', 'always'):<8} {flags}{L.get('hf_id') or L.get('card_id')}  [{L.get('engine')}]")


def _oplog(kind: str, **fields):
    try:
        import oplog
        oplog.log("llm_cv", kind, **fields)
    except Exception:
        pass


MAX_BATCH_CLIP = 16      # dynamic batch cap of the main matcher (3 regions × 5 new verdicts per frame = 15)
OWL_DET_CONF = 0.15      # global threshold of the open-vocabulary detector (same as the runner adapter default) — per-target floors are the packs' min_conf
OWL_MAX_Q = 24           # the OWL engine's dynamic axis = number of queries (sentences). Both the detector slot (≤3 target kinds × ≤8 sentences) and the re-verifier (total labels) fit within 24
MAX_BATCH_BY_LAYER = {"verifier": 6, "owl_verifier": OWL_MAX_Q}   # owl: batch fixed at 1, the dynamic axis is the query count Q (total labels ≤ 24)   # ViT-L fails with OOM building a 16-batch profile — it only re-verifies the matched subset, so 6 is enough
BIG_ONNX_MB = 500        # above this, convert to an fp16-weight ONNX before sending and shrink the TRT workspace to 1GB


def fp16_onnx(onnx_path: Path) -> Path:
    """fp32 ONNX → fp16-weight ONNX (inputs/outputs in fp16 too). Explicit Casts (→float32) in the export graph cannot be fixed by the converter, so they are set to fp16 directly.
    ViT-L/14 measured: 1216MB → 608MB, onnxruntime cosine 1.0. The only way to avoid the failed 1.2GB fp32 constant allocation on the 8GB Jetson."""
    import onnx
    from onnx import TensorProto
    from onnxconverter_common import float16
    out = onnx_path.with_name(onnx_path.stem + "_fp16w.onnx")
    if out.exists() and out.stat().st_mtime >= onnx_path.stat().st_mtime:
        return out
    m = float16.convert_float_to_float16(onnx.load(str(onnx_path)), keep_io_types=False)
    for node in m.graph.node:
        if node.op_type == "Cast":
            for a in node.attribute:
                if a.name == "to" and a.i == TensorProto.FLOAT:
                    a.i = TensorProto.FLOAT16
    onnx.save(m, str(out))
    onnx.checker.check_model(str(out))
    return out


@_serialized
def _commit_layer(card: dict, pick: dict, meta: dict, engine: str, L: dict,
                  host: str, card_id: str | None, expected_revision: str | None = None) -> dict:
    """Applies a deployed layer to the manifest — **read-modify-save within one lock**.

    Engine build·transfer take long and happen outside the lock. A restore·removal may have slipped in meanwhile,
    so the manifest is **read again** here before applying — overwriting the copy read at deploy start would lose that change."""
    man = R.load_manifest(DEVICE)
    # if someone else changed the configuration between build·transfer, do not silently overwrite — the engine remains, so recheck and call again
    _check_revision(man, expected_revision)
    cur = man.get("layers", {}).get(L["manifest_key"]) or {}
    if cur and (cur.get("hf_id") or cur.get("card_id")) != (pick["hf_id"] if not card_id else card["card_id"]):
        man.setdefault("history", []).append({"layer": L["manifest_key"], **cur, "replaced_at": R.now_iso()})
    if card["family"] == "rtdetr":
        classes = meta.get("classes") or card.get("classes") or []
        cset = set(classes)
        io = card.get("io_contract") or {}
        targets = card.get("targets") or targets_for_classes(classes)   # pack-based target mapping — new targets like plates without code changes
        man["layers"][L["manifest_key"]] = {
            "card_id": card["card_id"], "hf_id": card.get("hf_id"), "engine": engine,
            "preprocess": (meta.get("input") or {}).get("preprocess") or io.get("preprocess", "rtdetr_hf"),   # rtdetr_hf | rtdetr_hf_u8 | tao
            "input_hw": ([meta["input"]["shape"][1], meta["input"]["shape"][2]] if (meta.get("input") or {}).get("dtype") == "uint8"
                         else [meta["input"]["shape"][2], meta["input"]["shape"][3]]), "normalize": bool(io.get("normalize", False)),
            "classes": classes, "targets": {t: [c for c in v if c in cset] for t, v in targets.items()},
            "role": L["role"], "reason": pick.get("reason", ""),
        }
    elif card["family"] == "owlvit" and L["manifest_key"].startswith("detector"):
        # open-vocabulary base detector: there is no class·target mapping — for each query, make_query embeds the packs' sentences (prompts) and sends them,
        # and the runner uses those sentences as trigger classes. An empty targets is normal, and the capability check looks at open_vocab rather than assigning missing_class.
        man["layers"][L["manifest_key"]] = {
            "card_id": card["card_id"], "hf_id": pick["hf_id"], "engine": engine, "family": "owlvit", "preprocess": "owlvit",
            "image_size": meta["input"]["shape"][2], "embed_dim": int(meta["input"].get("query_embeds", [1, 1, 512])[-1]),
            "type": "detect", "open_vocab": True, "classes": [], "targets": {}, "conf_thresh": OWL_DET_CONF,
            "role": L["role"], "reason": pick.get("reason", ""),
            "note": i18n.t("fetch_deploy._commit_layer.owl_note"),
        }
    elif card["family"] == "owlvit":
        man["layers"][L["manifest_key"]] = {
            "card_id": card["card_id"], "hf_id": pick["hf_id"], "engine": engine, "family": "owlvit", "preprocess": "owlvit",
            "image_size": meta["input"]["shape"][2], "embed_dim": int(meta["input"].get("query_embeds", [1, 1, 512])[-1]),
            "type": "attribute", "when": L.get("when", "matched"), "role": L["role"], "reason": pick.get("reason", ""),
            **({"combine": cur["combine"]} if cur.get("combine") else {}),
        }
    else:
        man["layers"][L["manifest_key"]] = {
            "card_id": card["card_id"], "hf_id": pick["hf_id"], "engine": engine,
            "preprocess": meta["input"].get("preprocess", "clip"),          # clip (float NCHW) | clip_u8 (uint8 NHWC, normalization inside the engine)
            "image_size": meta["input"]["shape"][1 if meta["input"].get("dtype") == "uint8" else 2], "embed_dim": meta["output"]["shape"][1],
            "type": "attribute", "when": L.get("when", "always"),
            "role": L["role"], "reason": pick.get("reason", ""),
            **({"combine": cur["combine"]} if cur.get("combine") else {}),   # per-group combine policy survives redeploys
        }
    # record the family·adapter in the manifest — so the runner does not infer them from preprocess
    man["layers"][L["manifest_key"]]["family"] = card.get("family")
    man["layers"][L["manifest_key"]]["adapter"] = card.get("adapter") or R.adapter_for_family(card.get("family"))
    if card.get("known_limits"):
        man["layers"][L["manifest_key"]]["known_limits"] = list(card["known_limits"])
    man["layers"][L["manifest_key"]].setdefault("type", "detect" if L["manifest_key"].startswith("detector") else "attribute")
    for k in ("base", "enabled", "target_types"):        # layer flags survive redeploys (a detector redeploy must not make base disappear)
        if cur.get(k) is not None:
            man["layers"][L["manifest_key"]][k] = cur[k]
    man["chain"] = R.manifest_chain(man)          # execution order of the layers — new layers are inserted automatically
    commit_manifest(host, man)                    # only once — calling it twice was a mistake: device transfer·save twice, and if the second fails the results diverge
    return man



def smoke_verify_cmd(engine: str, card: dict) -> str:
    """The device-side smoke verification of a built engine. The class names come from a registered card or its labels file, so every value
    from the card is quoted for the device's shell, and the input size must be whole numbers."""
    io = card.get("io_contract") or {}
    hw = io.get("input_hw") or [640, 640]
    classes = ",".join(str(c) for c in card.get("classes") or [])
    return (f"python3 verify_engine.py --engine {shlex.quote(str(engine))} --smoke ref_street.jpg --classes {shlex.quote(classes)} "
            f"--input-hw {int(hw[0])},{int(hw[1])} {'--normalize' if io.get('normalize') else ''}")


def deploy(request: str | None, pick_id: str | None = None, host: str | None = None,
           local_only: bool = False, dry_run: bool = False, status=None, layer: str = "matcher",
           card_id: str | None = None, rebuild: bool = False, float_input: bool = False,
           max_batch: int | None = None, skip_check: bool = False,
           expected_revision: str | None = None, cancel_check=None,
           llm_file: str | None = None, llm_local_dir: str | None = None, llm_server: str | None = None,
           llm_params: dict | None = None) -> dict:
    """cancel_check(stage) -> bool: called at each stage boundary (export/transfer/build/verify/commit) — True means DeployCancelled.
    llm_*: edge_llm only — lets it use as-is the files·runtime the local LLM helper (local_llm.py) already downloaded and SHA-256-checked."""
    host = host or os.environ.get("EFANTAS_JETSON", "local")     # default device: the environment variable, otherwise this PC
    t0 = time.time()
    L = LAYERS[layer]
    man = R.load_manifest(DEVICE)
    cur = man["layers"].get(L["manifest_key"]) or {}
    cur_id = cur.get("hf_id")

    # 1) search + 2) pick
    cands = []
    excluded: list = []                                       # candidates removed for defects — kept in the result (pick rationale)
    if card_id:                                    # direct deploy of a registry card (local_training / ngc — the diagram's Dataset folder path)
        card = R.load(card_id)
        if not card:
            raise SystemExit(i18n.t("server.api_promote.no_card", card_id=str(card_id)))
        pick = {"hf_id": card.get("hf_id") or card["name"], "reason": i18n.t("fetch_deploy.deploy.registry_card", source=str(card['source'])), "backend": "-"}
    elif pick_id:
        card = R.load(R.card_id_for("hf", pick_id)) or R.hf_card(pick_id)
        pick = {"hf_id": pick_id, "reason": i18n.t("fetch_deploy.deploy.user_pick"), "backend": "-"}
    else:
        log(i18n.t("fetch_deploy.deploy.search", task=str(L['task']), query=str(L['query'])), status)
        cands = find_candidates(cur_id, layer, request=request, excluded=excluded)
        if excluded:
            log(i18n.t("fetch_deploy.deploy.defects_excluded", n=str(len(excluded))) + "; ".join(f"{e['hf_id']}({e['reason'][:40]})" for e in excluded), status)
        for c in cands:
            print("   " + _cand_line(c))
        log(i18n.t("fetch_deploy.deploy.picking", n=str(len(cands))), status)
        required = required_targets_for_request(request)
        if required:
            log(i18n.t("fetch_deploy.deploy.required", required=str(required)), status)
        pick = pick_model(request or "", cands, cur_id, local_only, required=required)
        card = next(c for c in cands if c["hf_id"] == pick["hf_id"])
    log(f"   → {pick['hf_id']}  [{pick.get('backend')}] {pick.get('reason', '')}  {pick.get('expected', '')}", status)
    # Test Module: compatibility check before deploying (license·family·architecture·classes·ONNX conventions). Abort on failure (--skip-check to force)
    from model_test import check_card, fmt
    compat = check_card(card)
    card["compat"] = compat
    if R.load(card["card_id"]):                                # for a registered card, only the check result is updated inside the lock (the promotion record is not touched)
        R.update_card(card["card_id"], lambda c: c.update(compat=compat))
    fails = [c for c in compat["checks"] if c["status"] == "fail"]
    log(i18n.t("fetch_deploy.deploy.compat", result=i18n.t("fetch_deploy.deploy.passed") if compat['ok'] else i18n.t("fetch_deploy.deploy.failed"),
               warnings=str(compat['warnings'])) + (" — " + "; ".join(f"{c['name']}: {c['msg']}" for c in fails) if fails else ""), status)
    if fails and not skip_check:
        raise SystemExit(i18n.t("fetch_deploy.deploy.compat_failed") + fmt(card["card_id"], compat))
    _oplog("model_pick", layer=layer, request=request, hf_id=pick["hf_id"], backend=pick.get("backend"),
           reason=pick.get("reason"), expected=pick.get("expected"), candidates=len(cands) if cands else None,
           license=card.get("license"), tier=card.get("license_tier"), excluded=[e["hf_id"] for e in excluded] or None)

    # 3) gate
    tier = R.gate(card, "deploy")          # a GateError stops here
    log(i18n.t("fetch_deploy.deploy.gate_passed", license=str(card['license']), tier=str(R.TIER_LABEL[tier])), status)
    if card.get("family") == "gguf" or L.get("type") == "llm":
        if card.get("family") != "gguf":
            raise RuntimeError(i18n.t("fetch_deploy.deploy.gguf_only", family=str(card.get('family'))))
        if layer != "edge_llm":
            raise RuntimeError(i18n.t("fetch_deploy.deploy.edge_llm_only"))
        return _deploy_llm(card, pick, host, dry_run=dry_run, status=status, expected_revision=expected_revision, t0=t0, cancel_check=cancel_check,
                           file=llm_file, local_dir=llm_local_dir, server=llm_server, overrides=llm_params)
    has_local = card["source"] != "hf" and (card.get("artifacts") or {}).get("onnx")
    if not card["export_supported"] and not has_local:      # with a local output (ONNX), no export adapter is needed
        raise RuntimeError(i18n.t("fetch_deploy.deploy.no_adapter", family=str(card['family']), supported=str(sorted(R.EXPORT_ADAPTERS))))
    if dry_run:
        return {"pick": pick, "card": card, "dry_run": True, "excluded": excluded,
                "rationale": {"required_targets": required_targets_for_request(request) if request else {},
                              "candidates": len(cands), "compat": compat, "defect": defect_reason(card)}}
    if pick["hf_id"] == cur_id and cur.get("engine"):
        log(i18n.t("fetch_deploy.deploy.same_model"), status)

    _cancel_at(cancel_check, "export")
    # 4) export — HF cards use the export adapter, local cards artifacts.onnx (no reference → device smoke verification)
    local_art = (card.get("artifacts") or {}).get("onnx") if card["source"] != "hf" else None
    if local_art:
        onnx = Path(local_art) if os.path.isabs(local_art) else HERE.parents[1] / local_art
        if not onnx.exists():
            raise RuntimeError(i18n.t("fetch_deploy.deploy.no_artifact", path=str(onnx)))
        ref = None
        io = card.get("io_contract") or {}
        hw = io.get("input_hw") or [640, 640]
        meta = {"input": {"shape": [1, 3, hw[0], hw[1]], "preprocess": io.get("preprocess")}, "classes": card.get("classes") or [], "num_queries": None,
                "params_m": (card.get("metrics") or {}).get("params_m"), "onnx_sha256": (card.get("artifacts") or {}).get("sha256"), "output": {"shape": [1, 0]}}
        try:                                                   # fill in the actual input dtype/shape·output dims from the graph signature (local output registration)
            import artifacts as _art
            insp = _art.inspect_onnx(onnx)
            i0 = (insp.get("inputs") or [{}])[0]; o0 = (insp.get("outputs") or [{}])[0]
            if all(isinstance(x, int) for x in (i0.get("shape") or [])) and len(i0.get("shape") or []) == 4:
                meta["input"]["shape"] = list(i0["shape"])
                if i0.get("dtype") == "UINT8":
                    meta["input"]["dtype"] = "uint8"
            if all(isinstance(x, int) for x in (o0.get("shape") or [])) and len(o0.get("shape") or []) >= 2:
                meta["output"]["shape"] = list(o0["shape"])
            meta["params_m"] = meta["params_m"] or insp.get("params_m")
        except Exception as e:                                 # noqa: BLE001  a failed inspection does not block the deploy — falls back to the card's io_contract
            log(i18n.t("fetch_deploy.deploy.signature_skipped", etype=str(type(e).__name__), error=str(str(e)[:80])), status)
        log(i18n.t("fetch_deploy.deploy.local_artifact", name=str(onnx.name), size_mb=f"{onnx.stat().st_size / 1e6:.0f}", classes=str(len(meta['classes'])), width=str(hw[1]),
                   height=str(hw[0]), preprocess=str(io.get('preprocess'))), status)
    else:
        log(f"④ ONNX export: {pick['hf_id']} ({card['family']})", status)
        onnx, ref, meta = export_model(pick["hf_id"], card["family"], force=rebuild, u8=(not float_input) if card["family"] in ("clip", "rtdetr") else None)
        if card["family"] == "clip":
            prefetch_text_side(pick["hf_id"], status)          # the text side too (preprocessing config·tokenizer) — checked even when reusing the ONNX
    if not local_art:
        desc = (f"dim {meta['output']['shape'][1]}" if card["family"] == "clip" else
                i18n.t("fetch_deploy.deploy.owl_desc", size=str(meta['input']['shape'][2]), query_embeds=str(meta['input'].get('query_embeds'))) if card["family"] == "owlvit" else
                f"{len(meta.get('classes', []))} classes, Q={meta.get('num_queries')}")
        log(f"   {onnx.name} ({onnx.stat().st_size / 1e6:.0f}MB, {meta['params_m']}M params, {desc})", status)

    # 5) scp + TRT build (skipped if the engine is already on the Jetson). Big models get an fp16-weight ONNX + a small workspace
    engine = (card.get("engines") or {}).get(ENGINE_KEY) if local_art else None
    engine = engine or (onnx.stem + "_fp16.engine")
    big = onnx.stat().st_size > BIG_ONNX_MB * 1e6
    dev = i18n.t("fetch_deploy.deploy.this_pc") if is_local(host) else "Jetson"                     # device name in progress text — in PC local mode, do not write Jetson · scp
    if big:
        log(i18n.t("fetch_deploy.deploy.big_model", size_mb=f"{onnx.stat().st_size / 1e6:.0f}",
                   why=i18n.t("fetch_deploy.deploy.less_build_memory") if is_local(host) else i18n.t("fetch_deploy.deploy.jetson_memory_limit")), status)
        onnx = fp16_onnx(onnx)
    workspace = 1024 if big else 4096
    _cancel_at(cancel_check, "transfer", onnx=str(onnx))
    have = "no" if rebuild else ssh(host, f"cd {JETSON_DIR} && test -f {engine} && echo yes || echo no").strip()
    if ref is not None:
        scp(host, ref, f"{JETSON_DIR}/")
    sllm_was_up = False
    if have == "yes":
        log(i18n.t("fetch_deploy.deploy.engine_present", device=str(dev), engine=str(engine)), status)
    else:
        log(i18n.t("fetch_deploy.deploy.build", scp=str('' if is_local(host) else 'scp '), name=str(onnx.name), device=str(dev)), status)
        remote_size = ssh(host, f"stat -c %s {JETSON_DIR}/{onnx.name} 2>/dev/null || echo 0").strip()
        if remote_size == str(onnx.stat().st_size):
            log(i18n.t("fetch_deploy.deploy.onnx_present"), status)
        else:
            scp(host, onnx, f"{JETSON_DIR}/")
        # the TRT build uses several GB, so the sLLM (about 2.4GB resident) is stopped for a while — OOM measured on 8GB unified memory.
        # brought back up once the build·verification finish (ensure_sllm, non-fatal).
        sllm_was_up = ssh(host, "fuser 8080/tcp >/dev/null 2>&1 && echo up || echo down").strip() == "up"
        if sllm_was_up:
            ssh(host, "fuser -k 8080/tcp >/dev/null 2>&1; sleep 2; echo stopped")
            log(i18n.t("fetch_deploy.deploy.sllm_paused"), status)
        t1 = time.time()
        # the build log stays on the device (/tmp/trt_build_<engine>.log) — on failure its last lines are put in the error
        blog = (f"{JETSON_DIR}/trt_build_{onnx.stem}.log" if is_local(host)   # on the PC local runtime, the runtime folder — writing to a /tmp log created by another account fails the build
                else f"/tmp/trt_build_{onnx.stem}.log")
        mb = (f" --max-batch {max_batch or (OWL_MAX_Q if card['family'] == 'owlvit' else MAX_BATCH_BY_LAYER.get(layer, MAX_BATCH_CLIP))}"
              if card["family"] in ("clip", "owlvit") else "")
        out = ssh(host, f"cd {JETSON_DIR} && python3 convert_trt_python.py --onnx {onnx.name} --output {engine} --workspace-mb {workspace}{mb} > {blog} 2>&1; "
                        f"echo BUILD_EXIT $?; tail -n 12 {blog}", timeout=1800)
        ok = "BUILD_EXIT 0" in out
        log(i18n.t("fetch_deploy.deploy.build_result", seconds=f"{time.time() - t1:.0f}",
                   result=i18n.t("fetch_deploy.deploy.succeeded") if ok else i18n.t("fetch_deploy.deploy.failed")), status)
        if not ok:
            if sllm_was_up:                          # restore the edge sLLM even on failure (non-fatal)
                try:
                    ensure_sllm(host)
                except Exception:
                    pass
            raise RuntimeError(i18n.t("fetch_deploy.deploy.trt_failed") + onnx.name + ")\n" +
                               "\n".join(out.strip().splitlines()[-8:]))
        ssh(host, f"cd {JETSON_DIR} && rm -f {onnx.name}")

    _cancel_at(cancel_check, "verify", engine=engine)
    # 6) device verification
    if ref is not None:
        log(i18n.t("fetch_deploy.deploy.verify_reference"), status)
        vcmd = f"python3 verify_engine.py --engine {engine} --ref {ref.name}"
    else:
        log(i18n.t("fetch_deploy.deploy.verify_smoke"), status)
        vcmd = smoke_verify_cmd(engine, card)
    raw = ssh(host, f"cd {JETSON_DIR} && {vcmd} 2>/dev/null | tail -1", timeout=300)
    try:
        ver = json.loads(raw.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise RuntimeError(i18n.t("fetch_deploy.deploy.unreadable", output=str(raw[-400:])))
    det = ver.get("detections") if isinstance(ver.get("detections"), dict) else None
    if ver.get("mode") == "smoke":
        log(i18n.t("fetch_deploy.deploy.smoke", detections=str(ver.get('detections')), by_class=str(ver.get('by_class')), max_conf=str(ver.get('max_conf')),
                   latency_ms=str(ver.get('latency_ms')), result=str('OK' if ver.get('ok') else 'FAIL')), status)
    else:
        log(f"   cosine={ver.get('cosine')} latency={ver.get('latency_ms')}ms"
        + (i18n.t("fetch_deploy.deploy.agreement", agreement=str(det['agreement']), matched=str(det['matched']), total=str(max(det['ref_dets'], det['engine_dets'])),
                  conf_diff=str(det['mean_conf_diff'])) if det else f" dim={ver.get('out_dim')}")
        + f" → {'OK' if ver.get('ok') else 'FAIL'}", status)
    if sllm_was_up:      # the sLLM is always restored regardless of the verification result
        log(i18n.t("fetch_deploy.deploy.sllm_restart"), status)
        ensure_sllm(host)
    if not ver.get("ok"):
        raise RuntimeError(i18n.t("fetch_deploy._deploy_llm.verify_failed", error=str(ver)))

    _cancel_at(cancel_check, "record", engine=engine, verified=True)
    if cancel_check is not None and cancel_check("commit"):    # a cancel received between the record check and the commit entry — the server decides under the same lock
        raise DeployCancelled("record", {"engine": engine, "verified": True})
    # 7) card update + 8) manifest update (PC → Jetson) — no cancelling from here on
    card["engines"][ENGINE_KEY] = engine
    prev_ver = (card.get("verified") or {}).get(DEVICE) or {}
    card["verified"][DEVICE] = {"cosine": ver.get("cosine"), "latency_ms": ver["latency_ms"], "date": time.strftime("%Y-%m-%d"),
                                "mode": ver.get("mode", "reference"),
                                **({"det_agreement": det["agreement"], "ref_dets": det["ref_dets"]} if det else {}),
                                **({"smoke_detections": ver.get("detections"), "by_class": ver.get("by_class")} if ver.get("mode") == "smoke" else {}),
                                # the runner's measured fps is not a value the engine verification measures — re-verification must not erase it
                                **{k: prev_ver[k] for k in ("runner_fps", "runner_fps_note") if k in prev_ver}}
    if meta.get("onnx_sha256"):
        card["provenance"]["onnx_sha256"] = meta["onnx_sha256"]
    if meta.get("hf_revision"):                                # the card's revision = the actual commit that built this device's engine (reported if it differs from the commit the default catalog verified)
        checked = (card["provenance"].get("catalog") or {}).get("revision")
        card["provenance"]["revision"] = meta["hf_revision"]
        if checked and checked != meta["hf_revision"]:
            log(i18n.t("fetch_deploy.deploy.revision_differs", got=str(meta['hf_revision'][:12]), checked=str(checked[:12])), status)
    R.save_merged(card)                                        # the deploy path does not know about promotion records — the saved promotion is kept
    man = _commit_layer(card, pick, meta, engine, L, host, card_id, expected_revision)
    _oplog("deploy", layer=layer, hf_id=pick["hf_id"], engine=engine, seconds=round(time.time() - t0),
           verified=ver, chain=man["chain"])
    log(i18n.t("fetch_deploy.deploy.done", layer=str(layer), model=str(pick['hf_id']), engine=str(engine), chain=' → '.join(man['chain']), seconds=f"{time.time() - t0:.0f}"), status)
    log(i18n.t("fetch_deploy.deploy.next_queries"), status)
    return {"pick": pick, "card": card, "verified": ver, "engine": engine}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("request", nargs="?", default=None)
    ap.add_argument("--pick", default=None, help="skip the LLM pick and give the HF ID directly (also for rollback)")
    ap.add_argument("--card", default=None, metavar="CARD_ID", help="deploy a registry card directly (local_training:… / ngc:… — the path for locally trained models)")
    ap.add_argument("--jetson", default=os.environ.get("EFANTAS_JETSON", "local"), help="local or user@host (environment variable EFANTAS_JETSON)")
    ap.add_argument("--local-only", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--rebuild", action="store_true", help="export·build again even if the device already has the engine (when the export conventions change)")
    ap.add_argument("--float-input", action="store_true", help="export CLIP-type models the old way (float32 NCHW input, normalization on the CPU) (default: uint8 NHWC)")
    ap.add_argument("--max-batch", type=int, default=None, help="override the TRT dynamic batch cap (default: matcher 16, verifier 6 — lower it if the build runs out of memory)")
    ap.add_argument("--skip-check", action="store_true", help="go ahead even if the Test Module compatibility check fails")
    ap.add_argument("--layer", default="matcher", choices=list(LAYERS), help="layer to swap: matcher(CLIP) / detector(RT-DETR) / verifier(CLIP, re-verifies matched targets)")
    ap.add_argument("--remove-layer", default=None, metavar="NAME", help="remove a layer (taken out of the chain, the engine is kept)")
    ap.add_argument("--show", action="store_true", help="print the current chain")
    ap.add_argument("--set-combine", nargs=2, metavar=("LAYER", "POLICY"), default=None,
                    help="combine policy of a conditional layer: replace | groups | avg | vote (e.g. --set-combine verifier avg --weight 0.5)")
    ap.add_argument("--weight", type=float, default=None, help="weight of the new layer in the avg policy (0~1, default 0.5)")
    ap.add_argument("--enable", default=None, metavar="LAYER", help="turn a layer on")
    ap.add_argument("--disable", default=None, metavar="LAYER", help="turn a layer off (it stays in the chain, the engine is kept; not allowed for Base or the main matcher)")
    ap.add_argument("--set-base", default=None, metavar="LAYER", help="set the Base (always-on detector)")
    ap.add_argument("--target-types", default=None, metavar="LAYER=person,vehicle", help="target types the layer applies to (turned off automatically when the query type differs). 'LAYER=' clears it")
    ap.add_argument("--groups", default=None, help="list of groups the groups policy overwrites (comma-separated)")
    a = ap.parse_args()
    if a.enable or a.disable or a.set_base or a.target_types:
        if a.enable:
            set_layer(a.enable, a.jetson, enabled=True)
        if a.disable:
            set_layer(a.disable, a.jetson, enabled=False)
        if a.set_base:
            set_layer(a.set_base, a.jetson, base=True)
        if a.target_types:
            name, _, types = a.target_types.partition("=")
            set_layer(name, a.jetson, target_types=[t.strip() for t in types.split(",")])
        sys.exit(0)
    if a.set_combine:
        set_combine(a.set_combine[0], a.set_combine[1], a.jetson, a.weight, a.groups.split(',') if a.groups else None)
        sys.exit(0)
    if a.show:
        show_chain(); sys.exit(0)
    if a.remove_layer:
        remove_layer(a.remove_layer, a.jetson); sys.exit(0)
    if not a.request and not a.pick and not a.card:
        ap.error(i18n.t("fetch_deploy.top.request_needed"))
    try:
        deploy(a.request, a.pick, a.jetson, a.local_only, a.dry_run, layer=a.layer, card_id=a.card, rebuild=a.rebuild,
               float_input=a.float_input, max_batch=a.max_batch, skip_check=a.skip_check)
    except R.GateError as e:
        sys.exit(i18n.t("fetch_deploy.top.gate_blocked", error=str(e)))
