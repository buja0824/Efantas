#!/usr/bin/env python3
"""Evaluation of natural language → TaskSpec interpretation — compares local LLMs · sLLMs · external APIs on the same sentence set.

  # exactly the operations server path (HTTP, choose a profile)
  python eval_interpret.py --server http://127.0.0.1:8790 --llm local
  # one llama-server directly (for comparing models — one started on another port)
  python eval_interpret.py --llama http://127.0.0.1:8091/v1/chat/completions --name qwen2.5-14b

Each sentence's expectation is checked by rules (lenient on names, strict on meaning). Results: pass/fail reasons · number of attempts · time, with totals at the end.
The result JSON is saved with --out. The ground truth is human judgment — if a rule looks wrong, fix the rule (do not blame the model).
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from tasks import i18n  # noqa: E402  (absolute, not 'from . import': this file is also run as a script)
from tasks import langdata  # noqa: E402

REF = HERE.parent / "assets" / "ref_street.jpg"

_EN, _KO = langdata.load("en", "eval_interpret"), langdata.load("ko", "eval_interpret")   # concept words of the judging rules, per language (tasks/lang/<lang>/eval_interpret.json; glosses: tasks/lang/ko/eval_interpret.md)
PERSON = set(_EN["person"]) | set(_KO["person"])
VEHICLE = set(_EN["vehicle"]) | set(_KO["vehicle"])


def _roles(t):
    return {r["role_id"]: r for r in t.get("roles", [])}


def _concept(t, rid):
    return (_roles(t).get(rid) or {}).get("concept", "").strip().lower()


def _conds(t, kind=None):
    return [c for c in t.get("conditions", []) if kind is None or c["kind"] == kind]


def _ops(expr):
    if not isinstance(expr, dict):
        return set()
    out = {expr.get("op")}
    for a in expr.get("args", []) or []:
        out |= _ops(a)
    if "arg" in expr:
        out |= _ops(expr["arg"])
    return out


def _has_attr(t, part, value=None, op="equals"):
    """part: a prefix such as 'headwear' · 'outerwear' · 'top'…. value is case-insensitive, Korean and English both"""
    vals = {value.lower()} if isinstance(value, str) else set(v.lower() for v in (value or []))
    for c in _conds(t, "attribute"):
        if not c["attribute"].lower().startswith(part):
            continue
        if value is None or str(c["value"]).lower() in vals:
            if op is None or c["operator"] == op:
                return True
    return False


def chk(cond, why):
    return None if cond else why


# (sentence, judging function → failure reason or None). out = {"task": TaskSpec|None, "clarify": bool, "error": code|None}
KO = langdata.load("ko", "eval_interpret")["texts"]   # Korean measurement texts
_CASE_NAME = {v: k for k, v in KO.items() if not k.startswith("<")}   # Korean sentence → its English case name


def failure_names(rows: list) -> list:
    """The failure list a record keeps (llm_verified.json · local_llm_catalog.json): the English names of the cases whose rows did not pass."""
    return [case_name(r["text"]) for r in rows if not r["pass"]]


def case_name(text: str) -> str:
    """The English name of a case (the key of its sentence in tasks/lang/ko/eval_interpret.json) — what the records keep in their failure lists; a
    sentence that is not a case of this suite as it is."""
    return _CASE_NAME.get(text, text)


CASES = [
    (KO["count the people in this photo"], lambda o, t: chk(t and t["action"] == "count" and _concept(t, t["aggregate"]["of"]) in PERSON and not t["conditions"],
                                               KO["<module>.1"])),
    (KO["find the car whose plate contains 7"], lambda o, t: chk(t and t["action"] == "find" and any(c["operator"] == "contains" and c["value"] == "7" for c in _conds(t, "text"))
                                              and _roles(t)[_conds(t, "text")[0]["role_id"]].get("parent_role_id") == t["output"]["role_id"],
                                              KO["<module>.2"])),
    (KO["count the cars whose plate contains 098"], lambda o, t: chk(t and t["action"] == "count" and any(c["value"] == "098" and c["operator"] == "contains" for c in _conds(t, "text"))
                                                and t["aggregate"]["of"] == t["output"]["role_id"] and _concept(t, t["output"]["role_id"]) in VEHICLE,
                                                KO["<module>.3"])),
    (KO["is there a car with plate 12-ga-3456"], lambda o, t: chk(t and any(c["operator"] == "equals" and c["value"].replace(" ", "") == KO["<module>.4"] for c in _conds(t, "text")),
                                             KO["<module>.5"])),
    (KO["find the cars whose plate contains 7 or 8"], lambda o, t: chk(t and {c["value"] for c in _conds(t, "text")} >= {"7", "8"} and "any" in _ops((t.get("match") or {}).get("expr")),
                                                KO["<module>.6"])),
    (KO["find a person in a red hat and a black leather jacket"], lambda o, t: chk(t and _has_attr(t, "headwear", ["red", KO["<module>.7"], KO["<module>.8"]]) and _has_attr(t, "outerwear", ["black", KO["<module>.9"], KO["<module>.10"]])
                                                      and _has_attr(t, "outerwear", ["leather", KO["<module>.11"]]) and "any" not in _ops((t.get("match") or {}).get("expr")),
                                                      KO["<module>.12"])),
    # no-hat values: the 'none' values announced by the capability list all resolve to the same labels (no hat, bare head) — "no hat" is correct too
    (KO["count the people without a hat"], lambda o, t: chk(t and t["action"] == "count" and (
        "not" in _ops((t.get("match") or {}).get("expr")) or _has_attr(t, "headwear", None, "not_equals")
        or _has_attr(t, "headwear", ["none", KO["<module>.13"], "no", "no hat", "bare head"])),
        KO["<module>.14"])),
    (KO["find the white car"], lambda o, t: chk(t and t["action"] == "find" and any(str(c["value"]).lower() in ("white", KO["<module>.15"], KO["<module>.16"], KO["<module>.17"]) for c in _conds(t, "attribute"))
                                  and _concept(t, t["output"]["role_id"]) in VEHICLE, KO["<module>.18"])),
    (KO["is there a bus"], lambda o, t: chk(t and t["action"] == "find" and _concept(t, t["output"]["role_id"]) in ("bus", KO["<module>.19"]) and not t["conditions"], KO["<module>.20"])),
    ("How many cars are in this picture?", lambda o, t: chk(t and t["action"] == "count" and _concept(t, t["aggregate"]["of"]) in VEHICLE | {"cars"}, "count·car")),
    (KO["count the motorcycles with commercial-use models only"], lambda o, t: chk(t and t["action"] == "count" and (t.get("constraints") or {}).get("commercial_only") is True
                                                         and _concept(t, t["aggregate"]["of"]) in (KO["<module>.21"], "motorbike", "motorcycle"), KO["<module>.22"])),
    (KO["count the people in jeans"], lambda o, t: chk(t and t["action"] == "count" and (_has_attr(t, "bottom", ["denim", "jeans", KO["<module>.23"], KO["<module>.24"]])), KO["<module>.25"])),
    (KO["count the bicycles or motorcycles"], lambda o, t: chk(o["clarify"] or o["error"] == "interpretation_invalid", KO["<module>.26"])),
    (KO["what is this"], lambda o, t: chk(o["clarify"], KO["<module>.27"])),
    (KO["find something strange in this photo"], lambda o, t: chk(o["clarify"], KO["<module>.28"])),
]


def run_server(base, llm, text, inp):
    def call(m, p, body=None):
        req = urllib.request.Request(base.rstrip("/") + "/api/v1" + p, method=m, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())
    if inp is None:
        _, j = call("POST", "/inputs", {"path": str(REF)})
        inp = j["data"]["input"]["input_id"]
    st, j = call("POST", "/tasks", {"text": text, "input_id": inp, "llm": llm})
    d = j.get("data") or {}
    return inp, {"status": st, "task": d.get("task"), "clarify": bool(d.get("clarification")), "error": (j.get("error") or {}).get("code"),
                 "interpretation": d.get("interpretation") or (j.get("error") or {}).get("details")}


def make_direct(url, name, max_tokens, grammar=True):
    from tasks import interpret
    schema = interpret.response_schema() if grammar else None           # same as the server's local path: constrain the shape with a generation grammar
    return make_runner((KO["local sLLM label"], url, None, name), max_tokens, schema)


def make_runner(backend, max_tokens=1500, schema=None):
    """Function that runs interpretation over one connection (local · external). External is the same as the server's external path: JSON mode without a generation grammar (_interpret_with)."""
    import llm_router
    from tasks import i18n
    from tasks.service import ServiceError, TaskService
    name = backend[3] or "local"
    root = Path(tempfile.mkdtemp(prefix="eval_interp_"))
    svc = TaskService(root=root, server_instance_id="eval",
                      interpreter=lambda m: (llm_router.chat_text(backend, m, "task_spec", timeout=300,
                                                                  gen={"temperature": 0, "max_tokens": max_tokens, "reasoning_max_completion_tokens": 8000},
                                                                  json_mode=True, schema=schema), name))
    inp = svc.register_path(str(REF))["input_id"]

    def run(text):
        try:
            out, st = svc.interpret(text, inp)
            return {"status": st, "task": out.get("task"), "clarify": bool(out.get("clarification")), "error": None, "interpretation": out.get("interpretation")}
        except ServiceError as e:
            return {"status": e.status, "task": None, "clarify": False, "error": e.code, "interpretation": i18n.resolve(e.details)}   # the details' sentences (the user-facing copy) as text
    return run


def rescore(files: list):
    """Re-apply the current rules to the task · clarify · error in a result file (the model is not called again). The file is rewritten — changed verdicts are printed on screen."""
    judges = dict(CASES)
    for f in files:
        d = json.loads(Path(f).read_text(encoding="utf-8"))
        before = d["passed"]
        for r in d["rows"]:
            judge = judges.get(r["text"])
            if judge is None:
                continue
            o = {"task": r.get("task"), "clarify": r.get("clarify"), "error": r.get("error"), "status": r.get("status")}
            try:
                why = judge(o, o["task"])
            except Exception as e:                                      # noqa: BLE001
                why = i18n.t("eval_interpret.rescore.unjudgeable", etype=str(type(e).__name__), error=str(e))
            if (why is None) != r["pass"]:
                print(f"  {d.get('name')}: [{i18n.t('llm_compat.run.passed') if why is None else i18n.t('llm_compat.run.failed')}] {r['text']}  "
                      f"(before: {i18n.t('llm_compat.run.passed') if r['pass'] else i18n.t('llm_compat.run.failed')})")
            r["pass"], r["why"] = why is None, why
        d["passed"] = sum(r["pass"] for r in d["rows"])
        d["rescored"] = time.strftime("%Y-%m-%d")
        Path(f).write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{d.get('name')}: {before} → {d['passed']}/{d['total']}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server")
    ap.add_argument("--llm", default="local")
    ap.add_argument("--llama")
    ap.add_argument("--name", default="local")
    ap.add_argument("--max-tokens", type=int, default=1500)
    ap.add_argument("--no-grammar", action="store_true", help="without a generation grammar (json_object only) — for comparison")
    ap.add_argument("--out")
    ap.add_argument("--rescore", nargs="+", metavar="JSON", help="re-judge saved results (--out) with the current rules — to keep comparisons aligned after the rules change")
    a = ap.parse_args()
    if a.rescore:
        return rescore(a.rescore)
    if not (a.server or a.llama):
        ap.error("give --server or --llama")
    rows, inp = [], None
    direct = make_direct(a.llama, a.name, a.max_tokens, grammar=not a.no_grammar) if a.llama else None
    for text, judge in CASES:
        t0 = time.time()
        if direct:
            o = direct(text)
        else:
            inp, o = run_server(a.server, a.llm, text, inp)
        dt = time.time() - t0
        try:
            why = judge(o, o["task"])
        except Exception as e:                                          # noqa: BLE001 — if the shape differs and the rule cannot read it, a failure
            why = i18n.t("eval_interpret.rescore.unjudgeable", etype=str(type(e).__name__), error=str(e))
        it = o.get("interpretation") or {}
        rows.append({"text": text, "pass": why is None, "why": why, "status": o["status"], "error": o["error"], "clarify": o["clarify"],
                     "attempts": it.get("attempts"), "repairs": it.get("repairs"), "fallback": it.get("fallback"), "model": it.get("model"),
                     "seconds": round(dt, 1), "task": o["task"], "errors": (it or {}).get("errors")})
        mark = i18n.t("llm_compat.run.passed") if why is None else i18n.t("llm_compat.run.failed")
        print(f"[{mark}] {text}  ({o['status']}, {dt:.1f}s, attempts {it.get('attempts')}){'' if why is None else '  — ' + why}"
              + (f"  [error {o['error']}: {json.dumps((it.get('errors') or [])[:2], ensure_ascii=False)[:200]}]" if o["error"] else ""), flush=True)
    n = sum(r["pass"] for r in rows)
    print(f"\ntotal {n}/{len(rows)} passed · mean {sum(r['seconds'] for r in rows) / len(rows):.1f}s · model {rows[0].get('model')}")
    if a.out:
        Path(a.out).write_text(json.dumps({"name": a.name if a.llama else f"server:{a.llm}", "passed": n, "total": len(rows), "rows": rows},
                                          ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
