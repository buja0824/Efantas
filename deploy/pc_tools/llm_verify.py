#!/usr/bin/env python3
"""LLM compatibility verification register — keeps in one place the local · external LLMs **confirmed** to work with this app (the source of the 'confirmed compatible models' list at release).

External models are measured through the external path of the server as is: 15 task-interpretation sentences (tasks/eval_interpret.py, JSON mode) + 13 app-purpose compatibility cases (llm_compat.py).
Local models take the measurements in local_llm_catalog.json (local_llm.py bench --compat). Results go to llm_verified.json, the table to docs/llm_verify_table.md (a Korean table built by this tool).
The public documents docs/llm_compatibility*.md (en · ko · ja) are updated separately from this table and register — this tool does not write to those files.

  python llm_verify.py run --provider gemini --model gemini-3.5-flash-lite          # measure one external model → record
  python llm_verify.py run --provider anthropic --model claude-haiku-5-5
  python llm_verify.py run --provider openai --model gpt-5.4-mini
  python llm_verify.py sync-local                                                   # local catalog measurements into the register
  python llm_verify.py table --write ../../docs/llm_verify_table.md

Keys are read from the project .env (config.provider_settings — aliases such as GEMINIAPI_KEY·CLAUDEAPI_KEY·OPENAPI_KEY) and never printed.
Per-purpose automatic assignment (report→gpt-6-luna in llm_router, etc.) is turned off for the measurement — it looks at the case where this one model handles every purpose.
"""
from __future__ import annotations

import argparse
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

REGISTRY = HERE / "llm_verified.json"
CATALOG = HERE / "local_llm_catalog.json"
# level names and interfaces go into the register and the table — rendered once at import, in the source language (English): the register is shared
# data (the app reads it as it is), not a record of this server
LEVELS = {"verified": i18n.source_text(i18n.Msg("llm_verify.top.level_verified")), "usable": i18n.source_text(i18n.Msg("llm_verify.top.level_usable")),
          "not_recommended": i18n.source_text(i18n.Msg("llm_verify.top.level_not_recommended")), "failed": i18n.source_text(i18n.Msg("llm_verify.top.level_failed"))}
INTERFACES = {"gemini": i18n.Msg("llm_verify.top.interface_openai_compatible", url="generativelanguage.googleapis.com/v1beta/openai").text(i18n.SOURCE),
              "anthropic": i18n.Msg("llm_verify.top.interface_openai_compatible", url="api.anthropic.com/v1").text(i18n.SOURCE),
              "openai": "Chat Completions — api.openai.com/v1", "local": i18n.Msg("llm_verify.top.interface_local").text(i18n.SOURCE)}


def level(interp: dict | None, compat: dict | None) -> str:
    if not interp or not compat or (interp.get("errors") or 0) >= (interp.get("total") or 15):
        return "failed"                                         # no response at all (no model · permissions · format) — the stage before quality judgment
    ip, it = interp.get("passed") or 0, interp.get("total") or 15
    cp, ct = compat.get("passed") or 0, compat.get("total") or 0
    if ip >= it - 1 and cp >= ct:
        return "verified"
    if ip >= 12 and cp >= ct - 2:
        return "usable"
    return "not_recommended"


def load() -> dict:
    try:
        return json.loads(REGISTRY.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"note": i18n.Msg("llm_verify.load.note").text(i18n.SOURCE), "entries": []}   # the register is shared data: English, as the rest of it


def save(reg: dict):
    reg["entries"].sort(key=lambda e: (e["kind"], e.get("provider") or "", e["model"]))
    reg["updated"] = time.strftime("%Y-%m-%d")
    tmp = REGISTRY.with_name(REGISTRY.name + ".tmp")
    tmp.write_text(json.dumps(reg, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(REGISTRY)


def upsert(reg: dict, entry: dict):
    if entry.get("kind") == "external" and "retired" not in entry:
        # a new measurement of a retired model ID keeps the mark, at any reasoning effort (a redirected ID answers with another model) —
        # the mark belongs to provider + model as in retire(), not to the record id that carries the effort; retire --undo clears it
        old = next((e for e in reg["entries"] if e.get("kind") == "external" and e.get("provider") == entry.get("provider")
                    and e.get("model") == entry.get("model") and e.get("retired")), None)
        if old is not None:
            entry = {**entry, "retired": old["retired"]}
    reg["entries"] = [e for e in reg["entries"] if e["id"] != entry["id"]] + [entry]


def retire(reg: dict, provider: str, model: str, date: str, note: str, undo: bool = False) -> int:
    """Mark the external records of one model ID as shut down or redirected by its provider (or clear the mark with undo).
    The records stay as history; the app does not offer a marked model, and the table lists it in its own section. Returns: records changed."""
    prov = "anthropic" if provider == "claude" else provider
    n = 0
    for e in reg["entries"]:
        if e.get("kind") == "external" and e.get("provider") == prov and e.get("model") == model:
            if undo:
                if e.pop("retired", None) is None:
                    continue                                    # nothing to clear: not counted
            else:
                e["retired"] = {"date": date, "note": note}
            n += 1
    return n


def _git_sha() -> str | None:
    try:
        return subprocess.run(["git", "-C", str(HERE), "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=5).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def external_backend(provider: str, model: str | None = None):
    import config
    import safety_chat as sc
    ps = config.provider_settings(provider)
    if not ps["key"]:
        raise SystemExit(i18n.t("llm_verify.external_backend.no_key", provider=str(provider), keys=', '.join(config.PROVIDERS[ps['provider']]['keys'])))
    return (sc.LABEL_EXT, ps["url"], ps["key"], model or ps["model"]), ps["provider"]


def _cost(before: dict, after: dict) -> tuple[float, int, int]:
    def flat(snap):
        out = {}
        for d in snap.get("days", {}).values():
            for p, models in (d.get("by_purpose") or {}).items():
                for m, v in models.items():
                    o = out.setdefault((p, m), {"cost_usd": 0.0, "calls": 0, "unpriced_calls": 0})
                    o["cost_usd"] += v.get("cost_usd") or 0; o["calls"] += v.get("calls") or 0; o["unpriced_calls"] += v.get("unpriced_calls") or 0
        return out
    b, a = flat(before), flat(after)
    cost = sum(v["cost_usd"] - (b.get(k) or {}).get("cost_usd", 0) for k, v in a.items())
    calls = sum(v["calls"] - (b.get(k) or {}).get("calls", 0) for k, v in a.items())
    unpriced = sum(v["unpriced_calls"] - (b.get(k) or {}).get("unpriced_calls", 0) for k, v in a.items())
    return round(cost, 5), calls, unpriced


def run_external(provider: str, model: str | None, effort: str | None = None, out: str | None = None) -> dict:
    os.environ["LLM_ROUTING"] = "off"                          # when this one model handles every purpose
    if effort:
        os.environ["LLM_REASONING_EFFORT"] = effort
    import llm_compat
    import llm_router
    from tasks import eval_interpret as E
    backend, prov = external_backend(provider, model)
    print(f"[verify] {prov} · {backend[3]}" + (f" · reasoning_effort={effort}" if effort else ""), flush=True)
    snap0 = llm_router.usage_snapshot()
    run = E.make_runner(backend)
    rows, t0 = [], time.time()
    for text, judge in E.CASES:
        t1 = time.time()
        o = run(text)
        try:
            why = judge(o, o["task"])
        except Exception as e:                                  # noqa: BLE001
            why = i18n.t("local_llm.check.unjudgeable", error=str(type(e).__name__))
        rows.append({"text": text, "pass": why is None, "why": why, "seconds": round(time.time() - t1, 1), "error": o.get("error"),
                     "warnings": [w.get("code") for w in ((o.get("interpretation") or {}).get("warnings") or [])],
                     "detail": (json.dumps(o.get("interpretation"), ensure_ascii=False)[:300] if o.get("error") else None)})
        print(f"  [interpret] [{i18n.t('llm_compat.run.passed') if why is None else i18n.t('llm_compat.run.failed')}] {text} ({rows[-1]['seconds']}s){'' if why is None else ' — ' + str(why)[:120]}"
              + (f" [{o.get('error')}]" if o.get("error") else ""), flush=True)
    interp = {"passed": sum(r["pass"] for r in rows), "total": len(rows), "avg_s": round(sum(r["seconds"] for r in rows) / len(rows), 1),
              "failures": E.failure_names(rows), "errors": sum(1 for r in rows if r["error"])}
    if interp["errors"]:
        r0 = next(r for r in rows if r["error"])
        interp["error_sample"] = f"{r0['error']}: {r0.get('detail') or ''}"[:200]
    snap1 = llm_router.usage_snapshot()
    c = llm_compat.run(backend)
    compat = {k: c[k] for k in ("passed", "total", "purposes")}
    snap2 = llm_router.usage_snapshot()
    cost_i, calls_i, unp_i = _cost(snap0, snap1)
    cost_c, calls_c, unp_c = _cost(snap1, snap2)
    entry = {"id": f"external:{prov}:{backend[3]}" + (f":{effort}" if effort else ""), "kind": "external", "provider": prov, "model": backend[3],
             "interface": INTERFACES.get(prov), "settings": {"reasoning_effort": effort or (llm_router.GEMINI_EFFORT if prov == "gemini" else None)},
             "date": time.strftime("%Y-%m-%d"), "pipeline": _git_sha(), "interpret": interp, "compat": compat,
             "cost_usd": {"interpret_15": cost_i, "compat": cost_c, "per_interpret": round(cost_i / max(len(rows), 1), 6),
                          "calls": calls_i + calls_c, "unpriced_calls": unp_i + unp_c},
             "seconds": round(time.time() - t0, 1)}
    entry["level"] = level(interp, compat)
    if entry["level"] == "failed":                              # reason: the error sentence of the compatibility case (HTTP status · provider message) is more specific than the interpretation error code
        whys = [str(r["why"]) for rows in c["rows"].values() for r in rows if not r["pass"] and r.get("why")]
        entry["error_sample"] = next((w[:200] for w in whys if re.search(r"HTTP \d{3}", w)), whys[0][:200] if whys else interp.get("error_sample"))
    print(f"\nTotal: interpretation {interp['passed']}/{interp['total']} (avg {interp['avg_s']}s) · compatibility {compat['passed']}/{compat['total']} · "
          f"cost interpretation ${cost_i:.4f} (per request ${entry['cost_usd']['per_interpret']:.5f}) compatibility ${cost_c:.4f} · {LEVELS[entry['level']]}", flush=True)
    if out:
        Path(out).write_text(json.dumps({**entry, "interpret_rows": rows, "compat_rows": c["rows"]}, ensure_ascii=False, indent=1), encoding="utf-8")
    return entry


def sync_local(reg: dict) -> int:
    cat = json.loads(CATALOG.read_text(encoding="utf-8"))
    n = 0
    for m in cat["models"]:
        me = m.get("measured") or {}
        it, c = me.get("interpret"), me.get("compat")
        if not it:
            continue
        e = {"id": f"local:{m['id']}", "kind": "local", "provider": "llama.cpp", "model": m["title"], "hf_id": m["hf_id"], "file": m["file"],
             "revision": m["revision"], "license": m.get("license"), "interface": INTERFACES["local"],
             "settings": {"runtime": f"llama.cpp b{me.get('build')}", "ctx": 8192, "device": me.get("device")},
             "date": me.get("date"), "pipeline": None, "interpret": it, "compat": c, "speed_tok_s": me.get("tokens_per_s"),
             "vram_mb": (m.get("needs") or {}).get("vram_mb")}
        e["level"] = level(it, c)
        upsert(reg, e); n += 1
    return n


def _cfg():
    import config
    return config


def table(reg: dict) -> str:
    lines = [i18n.t("llm_verify.table.title"), "",
             i18n.t("llm_verify.table.intro"), "",
             i18n.t("llm_verify.table.what"),
             i18n.t("llm_verify.table.levels", levels=', '.join(f'{k}={v}' for k, v in LEVELS.items())),
             i18n.t("llm_verify.table.scores"),
             i18n.t("llm_verify.table.settings_head") + "·".join(_cfg().PROVIDERS) + i18n.t("llm_verify.table.settings_mid")
             + ", ".join(f"{n} → `{v['default_model']}`" for n, v in _cfg().PROVIDERS.items())
             + i18n.t("llm_verify.table.settings_tail"), ""]
    for kind, title in (("external", i18n.t("llm_verify.table.external")), ("local", i18n.t("llm_verify.table.local"))):
        es = [e for e in reg["entries"] if e["kind"] == kind and not e.get("retired")]
        gone = [e for e in reg["entries"] if e["kind"] == kind and e.get("retired")]
        if not es and not gone:
            continue
        if es:
            lines += _kind_table(kind, title, es)
        if gone:                                                # shut down or redirected IDs: kept as a record, apart from the models that can be chosen
            lines += [f"## {i18n.t('llm_verify.table.retired')}", "", i18n.t("llm_verify.table.retired_intro"), "",
                      i18n.t("llm_verify.table.retired_header"), "|---|---|---|---|---|"]
            for e in sorted(gone, key=lambda e: (e.get("provider") or "", e["model"], e.get("date") or "")):
                r = e["retired"] if isinstance(e["retired"], dict) else {}
                it, c = e.get("interpret") or {}, e.get("compat") or {}
                eff = (e.get("settings") or {}).get("reasoning_effort")
                when = (i18n.t("llm_verify.table.effort_prefix") + eff + ", " if eff else "") + str(e.get("date"))
                lines.append(f"| {e.get('provider') or '-'} | `{e['model']}` | {r.get('note') or '-'} | {r.get('date') or '-'} | "
                             f"{LEVELS[e['level']]} · {it.get('passed')}/{it.get('total')} · {c.get('passed', '-')}/{c.get('total', '-')} ({when}) |")
            lines.append("")
    lines += [i18n.t("llm_verify.table.cost_note"),
              i18n.t("llm_verify.table.cache_note"), ""]
    return "\n".join(lines)


def _kind_table(kind: str, title: str, es: list) -> list:
    lines = [f"## {title}", ""]
    if kind == "external":
        lines += [i18n.t("llm_verify.table.external_header"), "|---|---|---|---|---|---|---|---|---|"]
    else:
        lines += [i18n.t("llm_verify.table.local_header"), "|---|---|---|---|---|---|---|---|---|---|"]
    order = {"verified": 0, "usable": 1, "not_recommended": 2, "failed": 3}
    for e in sorted(es, key=lambda e: (order[e["level"]], -((e.get("interpret") or {}).get("passed") or 0), e["model"])):
        it, c = e.get("interpret") or {}, e.get("compat") or {}
        bad = ", ".join(f"{p} {v['passed']}/{v['total']}" for p, v in (c.get("purposes") or {}).items() if v["passed"] < v["total"])
        ccell = f"{c.get('passed', '-')}/{c.get('total', '-')}" + (f" ({bad})" if bad else "")
        if e["level"] == "failed" and (e.get("error_sample") or it.get("error_sample")):
            ccell += f" — {(e.get('error_sample') or it['error_sample'])[:90]}"
        if kind == "external":
            eff = (e.get("settings") or {}).get("reasoning_effort")
            lines.append(f"| {e['provider']} | `{e['model']}` | {(i18n.t('llm_verify.table.effort_prefix') + eff) if eff else '-'} | {it.get('passed')}/{it.get('total')} | {it.get('avg_s')}s | {ccell} | "
                         f"${(e.get('cost_usd') or {}).get('per_interpret', 0):.5f} | {LEVELS[e['level']]} | {e.get('date')} |")
        else:
            lines.append(f"| {e['model']} | `{e['hf_id']}` | {e.get('license')} | {it.get('passed')}/{it.get('total')} | {it.get('avg_s')}s | {ccell} | "
                         f"{e.get('speed_tok_s')} tok/s | {((e.get('vram_mb') or 0) / 1024):.1f}GB | {LEVELS[e['level']]} | {e.get('date')} |")
    lines.append("")
    return lines


def main():
    ap = argparse.ArgumentParser(description="LLM compatibility verification records")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run"); p.add_argument("--provider", required=True, choices=["gemini", "anthropic", "claude", "openai"])
    p.add_argument("--model"); p.add_argument("--effort", help="Reasoning effort for Gemini and others (low·none·medium·high)"); p.add_argument("--out")
    p.add_argument("--no-record", action="store_true")
    sub.add_parser("sync-local")
    p = sub.add_parser("table"); p.add_argument("--write")
    p = sub.add_parser("retire", help="Mark a measured external model ID as shut down or redirected by its provider (the record stays; the app stops offering it)")
    p.add_argument("--provider", required=True, choices=["gemini", "anthropic", "claude", "openai"]); p.add_argument("--model", required=True)
    p.add_argument("--date", help="When the provider shut it down or started redirecting it (YYYY-MM-DD)"); p.add_argument("--note", help="What happened, in English")
    p.add_argument("--undo", action="store_true", help="Clear the mark")
    a = ap.parse_args()
    reg = load()
    if a.cmd == "run":
        e = run_external(a.provider, a.model, a.effort, a.out)
        if not a.no_record:
            reg = load()                                        # a measurement takes a few minutes — re-read right before saving so other records written meanwhile (concurrent runs · sync-local) are not overwritten
            upsert(reg, e); save(reg)
    elif a.cmd == "sync-local":
        print(f"{sync_local(reg)} local entries recorded"); save(reg)
    elif a.cmd == "retire":
        if not a.undo:
            if not (a.date and a.note and a.note.strip()):
                raise SystemExit("retire needs --date and --note (or --undo)")
            try:
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", a.date):
                    raise ValueError
                time.strptime(a.date, "%Y-%m-%d")
            except ValueError:
                raise SystemExit(f"not a date (YYYY-MM-DD): {a.date}")
            if re.search(r"[|\r\n]", a.note):
                raise SystemExit("the note goes into one table cell: no '|' and no line breaks")
        n = retire(reg, a.provider, a.model, a.date, (a.note or "").strip(), undo=a.undo)
        if not n:
            raise SystemExit(f"no external record of {a.provider} {a.model}")
        save(reg)
        print(f"{n} record(s) of {a.model} " + ("unmarked" if a.undo else "marked retired"))
    elif a.cmd == "table":
        t = table(reg)
        if a.write:
            Path(a.write).write_text(t, encoding="utf-8")
            print(f"→ {a.write}")
        else:
            print(t)


if __name__ == "__main__":
    main()
