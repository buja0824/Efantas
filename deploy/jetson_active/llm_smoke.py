#!/usr/bin/env python3
"""llm_smoke.py — verification of an edge sLLM (llama-server) swap: sends one real search-report prompt and measures **format and latency** (2026-09-22).

    python3 llm_smoke.py [--port 8080] [--timeout 120] [--expect-file x.gguf]

Output: one JSON line
  { ok, health_s, model_path, model_matches, latency_s, json_ok, keys_ok, alert_text, severity, tokens, tokens_per_s, error }
Pass criteria (ok): health responds · (with expect-file) the model file in /props matches · the response is a JSON object · the alert_text and severity keys exist.
The **meaning** of the sentence is not judged here — alert_text is returned as is for a human to look at (kept in the verified.sample of the card).
Uses only the standard library (runs on the device or the PC).
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request
import texts

# the same contract as search_inference.SEARCH_PROMPT (input fields · 40 characters · JSON) — duplicated here to avoid importing the runner.
# As the device's model reads it (texts.p: lang/ko.json prompt.smoke, whatever the device's language), as llm_alert's prompt
SYSTEM = texts.p("prompt.smoke")
SAMPLE = {"query": texts.p("smoke.sample_query"), "location": texts.p("search.default_scene"), "position": texts.p("position.center_bottom"),
          "attributes": {"top_color": {"label": "black", "prob": 0.91, "hit": True}}, "matched_groups": 1,
          "score": 0.91, "score_kind": "attribute"}


def _get(url: str, timeout: float):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--timeout", type=float, default=120.0)
    ap.add_argument("--expect-file", default=None, help="the model_path in /props must end with this file name")
    a = ap.parse_args()
    base = f"http://127.0.0.1:{a.port}"
    out = {"ok": False, "health_s": None, "model_path": None, "model_matches": None, "latency_s": None, "json_ok": False,
           "keys_ok": False, "alert_text": None, "severity": None, "tokens": None, "tokens_per_s": None, "error": None}
    t0 = time.time()
    try:
        while True:                                            # wait for health (when called right after startup)
            try:
                h = _get(f"{base}/health", 3)
                if h.get("status") == "ok":
                    break
            except (urllib.error.URLError, OSError, ValueError):
                pass
            if time.time() - t0 > a.timeout:
                out["error"] = texts.t("smoke.health_timeout", timeout=a.timeout); print(json.dumps(out, ensure_ascii=False)); return 1
            time.sleep(2)
        out["health_s"] = round(time.time() - t0, 1)
        try:
            props = _get(f"{base}/props", 5)
            out["model_path"] = props.get("model_path")
            if a.expect_file:
                out["model_matches"] = bool(out["model_path"] and str(out["model_path"]).endswith(a.expect_file))
        except (urllib.error.URLError, OSError, ValueError) as e:
            out["error"] = texts.t("smoke.props_failed", error_type=type(e).__name__)
        body = {"messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": json.dumps(SAMPLE, ensure_ascii=False)}],
                "temperature": 0.3, "max_tokens": 100, "response_format": {"type": "json_object"},
                "chat_template_kwargs": {"enable_thinking": False}}     # the same request shape as production alerts (llm_alert)
        req = urllib.request.Request(f"{base}/v1/chat/completions", data=json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
        t1 = time.time()
        with urllib.request.urlopen(req, timeout=a.timeout) as r:
            resp = json.loads(r.read().decode("utf-8"))
        out["latency_s"] = round(time.time() - t1, 2)
        content = resp["choices"][0]["message"]["content"]
        usage = resp.get("usage") or {}
        out["tokens"] = usage.get("completion_tokens")
        if out["tokens"] and out["latency_s"]:
            out["tokens_per_s"] = round(out["tokens"] / out["latency_s"], 1)
        try:
            parsed = json.loads(content)
            out["json_ok"] = isinstance(parsed, dict)
            if out["json_ok"]:
                out["alert_text"], out["severity"] = parsed.get("alert_text"), parsed.get("severity")
                out["keys_ok"] = bool(out["alert_text"]) and out["severity"] in ("low", "medium", "high")
        except (json.JSONDecodeError, TypeError):
            out["alert_text"] = str(content)[:120]
        out["ok"] = bool(out["json_ok"] and out["keys_ok"] and (out["model_matches"] is not False))
    except Exception as e:                                     # noqa: BLE001  — a verification tool does not die; it reports the result
        out["error"] = f"{type(e).__name__}: {e}"
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
