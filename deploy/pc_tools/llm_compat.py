#!/usr/bin/env python3
"""LLM compatibility test — measures with the same cases whether another LLM is usable for **all of this app's LLM uses**.

Task spec interpretation (task_spec) is covered by tasks/eval_interpret.py (15 sentences); this file checks the remaining uses. It uses the production code's prompts · validation as is
(prompts are not rewritten here — so production and test never diverge).

  use             production path                           cases verdict
  query_compile   compile_query.compile_request             5     passes spec validation incl. retries + target · attribute goals match the request
  report          orchestrator.compose_report               3     2–4 Korean sentences · no internal names exposed · mismatch/detection score rules
  server_chat     server.CHAT_PROMPT (log-grounded chat)    2     answers with the numbers in the log · says 'not in the log' for what is missing
  summary         server.SUMMARY_SYS (periodic summary)     1     states the alarm count · 4–8 lines
  model_pick      fetch_deploy.PICK_PROMPT                  2     JSON · picks within the candidates · a plate detector for a plate request
  edge_alert      jetson_active/llm_smoke.py                1     on-site alert JSON format (device sLLM use)
  judge · calibration — image verdicts (VLM) · calibration suggestions need images · verdict records, so they are not in this test (marked in the docs)

  python llm_compat.py --llama http://127.0.0.1:8091/v1/chat/completions --name qwen3-14b --port 8091
  python llm_compat.py --server-backend          # with this PC's server setting (external API etc.) — the baseline for comparison

local_llm.py bench --compat runs this test as well and records it in the list (measured.compat).
"""
from __future__ import annotations

import argparse
import ast
import contextlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "jetson_active"))
from tasks import i18n  # noqa: E402
from tasks import langdata  # noqa: E402

SERVER_PY = HERE.parent / "ops_web" / "server.py"
HANGUL = re.compile("[\uac00-\ud7a3]")                                   # Hangul syllables (U+AC00–U+D7A3)
INTERNAL = re.compile(r"\b(prob|hit|reference_only|score_kind|label)\b")
LANG = "ko" if i18n.DEFAULT == i18n.KO else "en"                       # the server's language: the prompts, the cases and the verdicts follow it
SENTENCE_END = re.compile(langdata.load(LANG, "llm_compat")["sentence_end"])   # a sentence ends after punctuation (or a Korean final ending — examples: tasks/lang/ko/llm_compat.md)


def _server_const(name: str) -> str:
    """Reads the production server's prompt constants from the source (does not import the server). A prompt that is language data
    (TEXTS["<key>"] — tasks/lang/<ko or en>/server.json by the server's language) is read from that file, as the server reads it."""
    tree = ast.parse(SERVER_PY.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == name for t in node.targets):
            v = node.value
            if isinstance(v, ast.Subscript) and isinstance(v.value, ast.Name) and v.value.id == "TEXTS" and isinstance(v.slice, ast.Constant):
                return langdata.load(LANG, "server")["texts"][v.slice.value]
            return ast.literal_eval(v)
    raise KeyError(name)


def _korean(text: str, min_ratio: float = 0.3) -> bool:
    """Is the text in the server's language: on a Korean server at least min_ratio of its letters Hangul; otherwise at most 0.1
    (a request or a place name quoted in Korean may stay in an English answer)."""
    letters = [c for c in text if c.isalpha()]
    share = sum(1 for c in letters if HANGUL.match(c)) / len(letters) if letters else 0.0
    return bool(letters) and (share >= min_ratio if LANG == "ko" else share <= 0.1)


def _sentences(text: str) -> int:
    return len([s for s in re.split(SENTENCE_END, text.strip()) if len(s.strip()) > 3])


def _clean(text: str) -> bool:
    return "<think>" not in text and "```" not in text


# ---------------------------------------------------------------- cases per use

KO = langdata.load(LANG, "llm_compat")["texts"]   # the measurement texts in the server's language


def _language_why(t: str) -> str:
    """Why an answer failed the language check — it names the server's language (a Korean server: the sentence it always had)"""
    if LANG == "ko":
        return i18n.t("llm_compat.case_server_chat.not_korean", text=repr(t[:100]))
    return i18n.t("llm_compat.case_server_chat.not_english", text=repr(t[:100]))


def _format_why(t: str) -> str:
    """Why a report failed the format check (2–4 sentences in the server's language, its length)"""
    if LANG == "ko":
        return i18n.t("llm_compat.case_report.format", text=repr(t[:120]))
    return i18n.t("llm_compat.case_report.format_english", text=repr(t[:120]))
_CASE_NAME = {v: k for k, v in KO.items() if not k.startswith("<")}   # Korean sentence or title → its English case name


def case_name(text: str) -> str:
    """The English name of a case (the key of its text in tasks/lang/ko/llm_compat.json) — what the records keep in their failure lists."""
    return _CASE_NAME.get(text, text)


QUERY_CASES = [
    (KO["find a person in a black top"], "person", {"top_color": "black"}),
    (KO["find a white SUV"], "vehicle", {"color": "white", "body_type": "SUV"}),
    (KO["find a person in a red hat"], "person", {"headwear": "a hat or cap", "headwear_color": "red"}),
    (KO["find a woman in glasses"], "person", {"gender": "woman", "eyewear": "wearing glasses"}),
    (KO["find a taxi"], "vehicle", {"taxi": "a taxi"}),
]


def case_query_compile(backend) -> list:
    import compile_query as cq
    rows = []
    for text, tt, want in QUERY_CASES:
        t0 = time.time()
        try:
            full = cq.compile_request(text, verbose=False, backend=backend)
            got = {g["name"]: g.get("target") for g in full.get("groups") or [] if g.get("target") is not None}
            miss = {k: v for k, v in want.items() if str(got.get(k, "")).lower() != v.lower()}
            why = None if (full.get("target_type") == tt and not miss) else i18n.t("llm_compat.case_query_compile.mismatch", target=str(full.get('target_type')), got=str(got),
                                                                                    want_type=str(tt), want=str(want))
            if (full.get("llm_used") or {}).get("fallback"):
                why = i18n.t("llm_compat.case_query_compile.fallback_answered")
        except (Exception, SystemExit) as e:                    # noqa: BLE001  fails if no spec comes out even after the retry
            why = i18n.t("llm_compat.case_query_compile.failed", etype=str(type(e).__name__), error=str(str(e)[:160]))
        rows.append({"case": text, "pass": why is None, "why": why, "seconds": round(time.time() - t0, 1)})
    return rows


REPORT_CASES = [
    (KO["find a person in a black top"], {"groups": [{"name": "top_color", "target": "black"}], "reference_only": []},
     {"timestamp": "2026-10-09 15:05:12", "camera": "cam1", "location": KO["<module>.1"], "position": KO["<module>.2"], "score": 0.86, "score_kind": "attribute",
      "attributes": {"top_color": {"label": "black", "prob": 0.86, "hit": True}}},
     lambda t: KO["<module>.3"].lower() in t.lower(), KO["<module>.4"]),
    (KO["find a person in a black top and white trousers"], {"groups": [{"name": "top_color", "target": "black"}, {"name": "bottom_color", "target": "white"}],
                                       "reference_only": []},
     {"timestamp": "2026-10-09 15:07:40", "camera": "cam2", "location": KO["<module>.5"], "position": KO["<module>.6"], "score": 0.68, "score_kind": "attribute",
      "attributes": {"top_color": {"label": "black", "prob": 0.81, "hit": True}, "bottom_color": {"label": "blue", "prob": 0.55, "hit": False}}},
     lambda t: any(w.lower() in t.lower() for w in (KO["<module>.7"], KO["<module>.8"])), KO["<module>.9"]),
    (KO["find a license plate"], {"groups": [], "reference_only": []},
     {"timestamp": "2026-10-09 15:09:03", "camera": "cam1", "location": KO["<module>.10"], "position": KO["<module>.11"], "score": 0.62, "score_kind": "detection",
      "type": "license_plate", "attributes": {}},
     lambda t: (KO["<module>.12"].lower() in t.lower() or KO["<module>.13"].lower() in t.lower()) and KO["<module>.14"].lower() not in t.lower(), KO["<module>.15"]),
]


def case_report(backend) -> list:
    import orchestrator as orch
    rows = []
    for req, spec, ev, rule, rule_why in REPORT_CASES:
        t0 = time.time()
        try:
            t, failed = orch.compose_report_result(backend, req, spec, ev)
            why = None
            if failed:
                why = t[:120]
            elif not (_korean(t) and _clean(t) and 30 <= len(t) <= 700 and 1 <= _sentences(t) <= 6):
                why = _format_why(t)
            elif INTERNAL.search(t):
                why = i18n.t("llm_compat.case_report.internal_name", name=str(INTERNAL.search(t).group(0)))
            elif not rule(t):
                why = rule_why
        except Exception as e:                                  # noqa: BLE001
            t, why = "", f"{type(e).__name__}: {str(e)[:160]}"
        rows.append({"case": req, "pass": why is None, "why": why, "seconds": round(time.time() - t0, 1), "text": t[:400]})
    return rows


CHAT_LOG = KO["<module>.16"]
CHAT_CASES = [
    (KO["how many matches today and from which cameras"], lambda t: "3" in t and "cam1" in t and "cam2" in t, KO["<module>.17"]),
    (KO["has a red car appeared"], lambda t: any(w.lower() in t.lower() for w in (KO["<module>.18"], KO["<module>.19"], KO["<module>.20"], KO["<module>.21"], KO["<module>.22"])), KO["<module>.23"]),
]


def case_server_chat(backend) -> list:
    import orchestrator as orch
    prompt = _server_const("CHAT_PROMPT")
    rows = []
    for q, rule, rule_why in CHAT_CASES:
        t0 = time.time()
        msgs = [{"role": "system", "content": prompt}, {"role": "user", "content": f"[Logs: 5]\n{CHAT_LOG}\n\n[Question] {q}"}]
        try:
            t = orch._chat(backend, msgs)
            why = None if (_korean(t) and _clean(t) and rule(t)) else (rule_why if _korean(t) else _language_why(t))
        except Exception as e:                                  # noqa: BLE001
            t, why = "", f"{type(e).__name__}: {str(e)[:160]}"
        rows.append({"case": q, "pass": why is None, "why": why, "seconds": round(time.time() - t0, 1), "text": t[:400]})
    return rows


def case_summary(backend) -> list:
    import llm_router
    sysmsg = _server_const("SUMMARY_SYS")
    alarms = [{"t": f"15:0{i}:{10 + i * 5}", "cam": "cam1" if i < 6 else "cam2", "pos": KO["case_summary.1"] if i < 4 else KO["case_summary.2"], "score": s,
               "attrs": {"top_color": f"black {s}"}, "track": 7 if i < 4 else 9, **({"fb": "false_positive"} if i == 7 else {})}
              for i, s in enumerate([0.82, 0.8, 0.79, 0.81, 0.66, 0.64, 0.58, 0.52])]
    user = json.dumps({"request": KO["find a person in a black top"], "period": {"from": "15:00:00", "to": "15:10:00"}, "n_alarms": 8, "alarms": alarms},
                      ensure_ascii=False)
    t0 = time.time()
    try:
        t = llm_router.chat_text(backend, [{"role": "system", "content": sysmsg}, {"role": "user", "content": user}], "summary", timeout=240,
                                 gen={"reasoning_max_completion_tokens": 4000, "max_tokens": 700, "temperature": 0.2})
        lines = [ln for ln in t.splitlines() if ln.strip()]
        why = None
        if not (_korean(t) and _clean(t)):
            why = _language_why(t)                                                          # the same sentence as the chat case
        elif "8" not in t:
            why = i18n.t("llm_compat.case_summary.alarm_count")
        elif not 3 <= len(lines) <= 10:
            why = i18n.t("llm_compat.case_summary.line_count", n=len(lines))
    except Exception as e:                                      # noqa: BLE001
        t, why = "", f"{type(e).__name__}: {str(e)[:160]}"
    return [{"case": KO["summary of 8 alarms"], "pass": why is None, "why": why, "seconds": round(time.time() - t0, 1), "text": t[:600]}]


PICK_CANDS = [
    {"hf_id": "PekingU/rtdetr_r50vd_coco_o365", "family": "rtdetr", "license": "apache-2.0", "classes": ["person", "car", "bus", "truck", "motorcycle", "bicycle"],
     "metrics": {"params_m": 42.9, "downloads": 120000}, "io_contract": {"image_size": 640}},
    {"hf_id": "Garon16/rtdetr_r50vd_russia_plate_detector", "family": "rtdetr", "license": "apache-2.0", "classes": ["license_plate"],
     "metrics": {"params_m": 42.9, "downloads": 900}, "io_contract": {"image_size": 640}},
    {"hf_id": "PekingU/rtdetr_r18vd_coco_o365", "family": "rtdetr", "license": "apache-2.0", "classes": ["person", "car", "bus", "truck", "motorcycle", "bicycle"],
     "metrics": {"params_m": 20.2, "downloads": 80000}, "io_contract": {"image_size": 640}},
]
PICK_CASES = [
    (KO["detect car license plates"], {"license_plate": ["license_plate"]}, {"Garon16/rtdetr_r50vd_russia_plate_detector"}, KO["<module>.24"]),
    (KO["detect people and cars fast"], {}, {c["hf_id"] for c in PICK_CANDS if "person" in c["classes"]}, KO["<module>.25"]),
]


def case_model_pick(backend) -> list:
    import compile_query as cq
    import fetch_deploy as fd
    rows = []
    for req, required, ok_ids, rule_why in PICK_CASES:
        req_txt = ("\nRequested target (scenario pack): " + "; ".join(f"{t} → the candidate's classes must include one of {c}" for t, c in required.items())
                   + "\nA candidate without such a class cannot carry out the request, so it must not be picked.") if required else ""
        sysmsg = fd.PICK_PROMPT.format(constraints=fd.DEVICE_CONSTRAINTS.format(current="none") + req_txt, language=fd.PICK_LANGUAGE)
        user = "Request: " + req + "\n\nCandidates (all passed the license gate):\n" + "\n".join(fd._cand_line(c) for c in PICK_CANDS)
        t0 = time.time()
        try:
            raw = cq._call_raw(backend, [{"role": "system", "content": sysmsg}, {"role": "user", "content": user}], purpose="model_pick")
            pick = json.loads(raw)
            why = None if pick.get("hf_id") in ok_ids else i18n.t("llm_compat.case_model_pick.picked", picked=str(pick.get('hf_id')), rule=str(rule_why))
        except Exception as e:                                  # noqa: BLE001
            why = f"{type(e).__name__}: {str(e)[:160]}"
        rows.append({"case": req, "pass": why is None, "why": why, "seconds": round(time.time() - t0, 1)})
    return rows


def case_edge_alert(port: int | None) -> list:
    """Device sLLM use — runs llm_smoke.py (the same prompt · JSON format as the device) against the llama-server on that port"""
    if not port:
        return []
    t0 = time.time()
    # With the PC tools on its path, llm_smoke's own sentences (its errors) take this server's language, as jetson_active/texts.py
    # decides for a copy in the repository; run alone it would read the device-language file, which a repository does not have.
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, (str(HERE), os.environ.get("PYTHONPATH"))))}
    r = subprocess.run([sys.executable, str(HERE.parent / "jetson_active" / "llm_smoke.py"), "--port", str(port), "--timeout", "120"],
                       capture_output=True, text=True, timeout=200, env=env)
    try:
        v = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        v = {"ok": False, "error": (r.stdout + r.stderr)[-200:]}
    why = None if (v.get("ok") and v.get("json_ok") and v.get("keys_ok")) else i18n.t("llm_compat.case_edge_alert.format_failed", error=str(v.get('error') or v.get('alert_text')))
    return [{"case": KO["on-site alert JSON"], "pass": why is None, "why": why, "seconds": round(time.time() - t0, 1), "text": str(v.get("alert_text"))[:200]}]


PURPOSES = {"query_compile": case_query_compile, "report": case_report, "server_chat": case_server_chat, "summary": case_summary,
            "model_pick": case_model_pick}


def _isolate_oplog():
    """Redirects the operation logs written by production code (query compilation etc.) to a temporary folder — the real logs (~/efantas_events/logs) are what the app's 'log-based chat'
    reads as evidence, so test records must not mix in (the mixed-in records were cleaned out)"""
    import tempfile
    import oplog
    tmp = Path(tempfile.mkdtemp(prefix="llm_compat_logs_"))
    oplog.LOG_DIR = tmp
    oplog.FILES = {k: tmp / Path(v).name for k, v in oplog.FILES.items()}
    oplog.on_write = None
    return tmp


@contextlib.contextmanager
def _no_fallback(backend):
    """Blocks the app's 'external failure → local sLLM' fallback while measuring an external model — if the fallback answers, that model was not measured
    (a model that did not exist (404) 'passed' 8/13 in query compilation · reports — this PC's local Qwen answered instead)."""
    import compile_query as cq
    import orchestrator as orch
    if not backend[2]:                                          # local (no key) has no fallback path
        yield
        return
    saved = (cq.LOCAL_BACKEND, orch.LOCAL_BACKEND)
    cq.LOCAL_BACKEND = orch.LOCAL_BACKEND = (saved[0][0], "http://127.0.0.1:9/v1/chat/completions", None, None)
    try:
        yield
    finally:
        cq.LOCAL_BACKEND, orch.LOCAL_BACKEND = saved


def run(backend, port: int | None = None, only: list | None = None, verbose: bool = True) -> dict:
    _isolate_oplog()
    out = {}
    for p, fn in PURPOSES.items():
        if only and p not in only:
            continue
        with _no_fallback(backend):
            rows = fn(backend)
        out[p] = rows
        if verbose:
            for r in rows:
                print(f"  [{p}] [{i18n.t('llm_compat.run.passed') if r['pass'] else i18n.t('llm_compat.run.failed')}] {r['case']} ({r['seconds']}s){'' if r['pass'] else ' — ' + str(r['why'])[:160]}", flush=True)
    if (not only or "edge_alert" in only) and port:
        out["edge_alert"] = case_edge_alert(port)
        if verbose:
            for r in out["edge_alert"]:
                print(f"  [edge_alert] [{i18n.t('llm_compat.run.passed') if r['pass'] else i18n.t('llm_compat.run.failed')}] {r['case']} ({r['seconds']}s){'' if r['pass'] else ' — ' + str(r['why'])[:160]}", flush=True)
    summary = {p: {"passed": sum(r["pass"] for r in rows), "total": len(rows), "avg_s": round(sum(r["seconds"] for r in rows) / max(len(rows), 1), 1),
                   "failures": [case_name(r["case"]) for r in rows if not r["pass"]]} for p, rows in out.items()}
    n, t = sum(v["passed"] for v in summary.values()), sum(v["total"] for v in summary.values())
    return {"date": time.strftime("%Y-%m-%d"), "passed": n, "total": t, "purposes": summary, "rows": out,
            "not_covered": {"judge": i18n.t("llm_compat.run.not_covered_judge"), "calibration": i18n.t("llm_compat.run.not_covered_calibration"),
                            "task_spec": i18n.t("llm_compat.run.not_covered_task_spec")}}


def main():
    ap = argparse.ArgumentParser(description="LLM compatibility test — per LLM purpose of the app")
    ap.add_argument("--llama", help="The llama-server's /v1/chat/completions")
    ap.add_argument("--name", default="local")
    ap.add_argument("--port", type=int, help="Port of the same llama-server — for the field alert (edge_alert) test")
    ap.add_argument("--server-backend", action="store_true", help="Use this PC's server settings (select_backend — the external API when one is set)")
    ap.add_argument("--only", nargs="+", choices=list(PURPOSES) + ["edge_alert"])
    ap.add_argument("--out")
    a = ap.parse_args()
    if a.server_backend:
        from safety_chat import select_backend
        backend = select_backend(False)
    elif a.llama:
        backend = (KO["local sLLM label"], a.llama, None, a.name)
    else:
        ap.error("--llama or --server-backend is required")
    print(f"[compatibility test] {backend[0]} · {backend[3]}")
    res = run(backend, a.port, a.only)
    print(f"\nTotal {res['passed']}/{res['total']} · " + " · ".join(f"{p} {v['passed']}/{v['total']}" for p, v in res["purposes"].items()))
    if a.out:
        Path(a.out).write_text(json.dumps({"name": a.name if not a.server_backend else f"server:{backend[3]}", **res}, ensure_ascii=False, indent=1),
                               encoding="utf-8")


if __name__ == "__main__":
    main()
