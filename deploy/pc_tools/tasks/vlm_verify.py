#!/usr/bin/env python3
"""Trial of a direction for improving 'unknown' — asks an external LLM that can see images (VLM) about attribute conditions (2026-10-09).

Two uses:
  1) User-selected improvement (improve.py): only when the user picks them, crops of 'unknown' objects from a run result are sent to an external VLM for an advisory verdict.
  2) Improvement-direction trial (trial): with measurement data (sample folders of calib_attributes), measures and records the precision, recall and cost of VLM verdicts.
     Record: tasks/calibration/improvement_trials.json — keeps a running record of which direction reduces 'unknown' reliably.

  ~/.efantas/venv/bin/python vlm_verify.py trial --samples <cuhk_wear samples> --neg-samples <pa100k_hat samples> \\
      --group headwear_style --label "a knit beanie" --provider gemini [--model M] [--n 80]

What goes out: person crop images (at most 512px on a side) and the question sentence. The key is read from the project .env (config.provider_settings) and never printed.
"""
from __future__ import annotations

import argparse
import base64
import json
import random
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent / "jetson_active"))
from tasks import i18n as _i18n  # noqa: E402  (works run as a script too; _jpeg_data_uri binds the local name i18n itself)

TRIALS = HERE / "calibration" / "improvement_trials.json"
MAX_SIDE = 512
SYSTEM = ("You check one visual attribute of the main person (or object) in a photo for a video-search tool. "
          "Answer only from what is visible. If the relevant part is hidden, too small or blurry, answer \"unsure\". "
          'Reply with JSON only: {"answer": "yes" | "no" | "unsure", "reason": "<= 12 words"}')


def statement(template: str, label: str) -> str:
    """Turns a domain sentence template into a question sentence: 'a photo of a person wearing {}' + 'a knit beanie' → 'the person is wearing a knit beanie'"""
    s = template.format(label)
    for pre in ("a surveillance photo of a pedestrian ", "a photo of a person ", "a photo of a "):
        if s.startswith(pre):
            rest = s[len(pre):]
            if "person" not in pre and "pedestrian" not in pre:
                return "this is a " + rest
            if rest.startswith("with "):
                return "the person has " + rest[5:]
            return "the person is " + rest
    return s


def _jpeg_data_uri(img) -> str:
    import cv2
    h, w = img.shape[:2]
    s = MAX_SIDE / max(h, w)
    if s < 1:
        img = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 88])
    if not ok:
        e = ValueError(_i18n.source_text(_i18n.Msg("quick.frame_encode_failed")))   # source text and error name as before (the improvement record keeps the same text); the sentence goes to .msg
        try:
            from . import i18n
            e.msg = i18n.Msg("quick.frame_encode_failed")
        except ImportError:                                             # when run as a script (outside the package) — text only
            pass
        raise e
    return "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode()


def ask(backend, img, claim: str, timeout: float = 60) -> dict:
    """→ {"answer": yes|no|unsure, "reason", "model"}. Failures are raised as exceptions (the caller leaves it as 'unknown')."""
    import llm_router
    body = {"messages": [{"role": "system", "content": SYSTEM},
                         {"role": "user", "content": [{"type": "text", "text": f"Is this true? \"{claim}\""},
                                                      {"type": "image_url", "image_url": {"url": _jpeg_data_uri(img)}}]}],
            "max_tokens": 120, "temperature": 0, "response_format": {"type": "json_object"}}
    r, rb = llm_router.post_chat(backend, body, "vlm_verify", timeout)
    text = llm_router.json_text((r.json()["choices"][0]["message"]["content"] or "").strip())
    bad = None
    try:
        d = json.loads(text)
    except ValueError:
        d, bad = {"answer": "unsure", "reason": _i18n.source_text(_i18n.Msg("improve.reply_not_json", reply=str(text[:60])))}, text[:60]
    a = str(d.get("answer", "unsure")).strip().lower()
    return {"answer": a if a in ("yes", "no", "unsure") else "unsure", "reason": str(d.get("reason") or "")[:120], "model": rb[3],
            **({"reason_code": "reply_not_json", "reply": bad} if bad is not None else {})}   # a non-JSON reply: the reason name and the received text (the improvement record renders it back as a sentence)


def _rows(samples: Path, group: str):
    meta = json.loads((samples / "labels.json").read_text(encoding="utf-8"))
    return [(samples / r["file"], r["labels"][group]) for r in meta["rows"] if group in r["labels"]]


def trial(a) -> dict:
    import cv2
    import llm_router
    from llm_verify import external_backend
    import domains
    backend, prov = external_backend(a.provider, a.model)
    g = domains.load("urban_street")["targets"]["person"]["groups"][a.group]
    neg_mode = a.label.startswith("!")                     # '!X' = asks whether 'not X' is true (e.g. '!no hat, bare head' = wearing a hat)
    claim = a.claim or statement(g["template"], a.label)
    rng = random.Random(a.seed)
    rows = _rows(Path(a.samples), a.group) + (_rows(Path(a.neg_samples), a.group) if a.neg_samples else [])
    if neg_mode:
        pos = [r for r in rows if r[1] == a.label or (not r[1].startswith("!") and r[1] != a.label[1:])]
        neg = [r for r in rows if r[1] == a.label[1:]]
    else:
        pos = [r for r in rows if r[1] == a.label]
        neg = [r for r in rows if not r[1].startswith("!") and r[1] != a.label]
    rng.shuffle(pos); rng.shuffle(neg)
    pos, neg = pos[:a.n], neg[:a.n]
    snap0 = llm_router.usage_snapshot()
    out, t0 = [], time.time()
    for path, gt in [(p, True) for p in pos] + [(n, False) for n in neg]:
        img = cv2.imread(str(path[0]), cv2.IMREAD_COLOR)
        try:
            r = ask(backend, img, claim)
        except Exception as e:                                          # noqa: BLE001
            r = {"answer": "error", "reason": f"{type(e).__name__}: {str(e)[:80]}", "model": backend[3]}
        out.append({"gt": gt, "answer": r["answer"], "gt_label": path[1]})
    from llm_verify import _cost
    cost, calls, unpriced = _cost(snap0, llm_router.usage_snapshot())
    yes = [o for o in out if o["answer"] == "yes"]
    no = [o for o in out if o["answer"] == "no"]
    res = {"date": time.strftime("%Y-%m-%d"), "direction": "external_vlm", "provider": prov, "model": backend[3], "group": a.group, "label": a.label,
           "claim": claim, "samples": {"positives": len(pos), "negatives": len(neg), "source": f"{Path(a.samples).name}" + (f"+{Path(a.neg_samples).name}" if a.neg_samples else "")},
           "yes_precision": round(sum(o["gt"] for o in yes) / len(yes), 3) if yes else None,
           "yes_recall": round(sum(o["gt"] for o in yes) / max(len(pos), 1), 3),
           "no_precision": round(sum(not o["gt"] for o in no) / len(no), 3) if no else None,
           "unsure_rate": round(sum(o["answer"] in ("unsure", "error") for o in out) / max(len(out), 1), 3),
           "errors": sum(o["answer"] == "error" for o in out),
           "cost_usd": round(cost, 5), "calls": calls, "unpriced_calls": unpriced, "seconds": round(time.time() - t0, 1),
           "false_yes_by_label": {lb: sum(1 for o in yes if not o["gt"] and o["gt_label"] == lb) for lb in sorted({o["gt_label"] for o in yes if not o["gt"]})}}
    print(json.dumps(res, ensure_ascii=False, indent=1))
    if not a.no_record:
        reg = json.loads(TRIALS.read_text(encoding="utf-8")) if TRIALS.is_file() else {"note": _i18n.t("vlm_verify.trial.trials_note"), "trials": []}
        reg["trials"].append(res)
        TRIALS.write_text(json.dumps(reg, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return res


def main():
    ap = argparse.ArgumentParser(description="Improvement trial for 'unknown' results — external VLM confirmation")
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("trial")
    t.add_argument("--samples", required=True); t.add_argument("--neg-samples")
    t.add_argument("--group", required=True); t.add_argument("--label", required=True, help="'!X' asks whether it is not X")
    t.add_argument("--claim", help="give the question sentence directly (default: from the domain's sentence template)")
    t.add_argument("--provider", default="gemini", choices=["gemini", "anthropic", "claude", "openai"]); t.add_argument("--model")
    t.add_argument("--n", type=int, default=80); t.add_argument("--seed", type=int, default=7); t.add_argument("--no-record", action="store_true")
    a = ap.parse_args()
    import os
    os.environ.setdefault("LLM_ROUTING", "off")
    if a.cmd == "trial":
        trial(a)


if __name__ == "__main__":
    main()
