"""test_assistant_endpoint.py — server-side regression tests for POST /api/v1/assistant/messages.
  python3 deploy/ops_web/test_assistant_endpoint.py
Calls it in the same process with FastAPI TestClient — no port is opened, and no network · GPU · real LLM is used (model calls are replaced with fakes).
The pure logic (request checks · grammar · answer reading) is covered by deploy/pc_tools/tasks/test_assistant_chat.py. This covers what lies outside it — releasing the slot · busy marker, disconnect = cancel,
the readiness-wait limit, Retry-After, the capability declaration, and that no text is left in records.
"""
import json as _fx_json
from pathlib import Path as _FxPath
KO = _fx_json.loads((_FxPath(__file__).resolve().parent / "fixtures" / "ko" / (_FxPath(__file__).stem + ".json")).read_text(encoding="utf-8"))   # Korean test inputs
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
home = Path(tempfile.mkdtemp(prefix="efantas_assistant_test_"))
os.environ["EFANTAS_HOME"] = str(home); (home / "ops").mkdir(parents=True, exist_ok=True); (home / "logs").mkdir(exist_ok=True)
os.environ.setdefault("EFANTAS_NO_ENV_FILES", "1")      # does not read the real env files (which hold keys)
sys.argv = ["server.py", "--source", "0", "--port", "8799", "--no-edge", "--pc-ip", "127.0.0.1", "--jetson", "tester@192.0.2.10"]
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parent / "pc_tools"))

_real_run, _popen = subprocess.run, subprocess.Popen
def _blocked(args):
    cmd = args if isinstance(args, (list, tuple)) else [str(args)]
    if any(str(c).split("/")[-1] in ("ssh", "scp", "curl") for c in cmd[:1]):
        raise AssertionError(f"outside call in a test: {cmd[:3]}")
def guard(args, *a, **k):
    _blocked(args)
    return _real_run(args, *a, **k)
class _GuardPopen(_popen):
    def __init__(self, args, *a, **k):
        _blocked(args)
        super().__init__(args, *a, **k)
subprocess.run = guard
subprocess.Popen = _GuardPopen

import server  # noqa: E402
server.build_config(sys.argv[1:])
import requests  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
import llm_router  # noqa: E402
import sllm_runtime as SL  # noqa: E402
from tasks import assistant_chat as AC  # noqa: E402
from tasks import i18n as _i18n_mod  # noqa: E402

fails = []
def check(cond, msg, extra=""):
    if not cond:
        fails.append(msg)
    print(("  ok   " if cond else "  FAIL ") + msg + (f"  [{str(extra)[:300]}]" if extra != "" and not cond else ""))

URL = "/api/v1/assistant/messages"
EN = {"Accept-Language": "en"}
HANGUL = re.compile(KO["<module>.1"])
SID = server.SERVER_INFO["instance_id"]
MARK = "ZZ_TEXT_MARKER_ZZ"                                     # a marker to check that request · answer text is kept nowhere
TOOLS = [{"name": "guide", "description": "d", "input_schema": {"type": "object", "properties": {"step": {"type": "string", "enum": ["a", "b"]}},
                                                                "required": ["step"], "additionalProperties": False}}]
def body(**kw):
    b = {"expected_server_instance_id": SID, "system": "sys " + MARK, "messages": [{"role": "user", "content": "hello " + MARK}], "tools": TOOLS}
    b.update(kw)
    return b


class FakeResp:
    """Imitates llama-server's streamed response — one line every delay seconds"""
    def __init__(self, lines, delay=0.0):
        self.lines, self.delay, self.closed = lines, delay, False
    def iter_lines(self):
        for ln in self.lines:
            if self.closed:
                return
            if self.delay:
                time.sleep(self.delay)
            yield ln
    def close(self):
        self.closed = True


def sse(text, finish="stop", usage=(11, 7)):
    out = [b"data: " + json.dumps({"choices": [{"delta": {"content": ch}}]}).encode() for ch in [text[:5], text[5:]]]
    out.append(b"data: " + json.dumps({"choices": [{"delta": {}, "finish_reason": finish}]}).encode())
    out.append(b"data: " + json.dumps({"choices": [], "usage": {"prompt_tokens": usage[0], "completion_tokens": usage[1]}}).encode())
    out.append(b"data: [DONE]")
    return out


async def asgi(body_bytes, disconnect_after):
    """Calls via ASGI directly — sends the body, then disconnects after disconnect_after seconds (TestClient cannot produce a disconnect)"""
    sent, t0 = [], time.time()
    q = [{"type": "http.request", "body": body_bytes, "more_body": False}]
    async def receive():
        if q:
            return q.pop(0)
        await asyncio.sleep(max(0, disconnect_after - (time.time() - t0)))
        return {"type": "http.disconnect"}
    async def send(m):
        sent.append(m)
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "path": URL, "raw_path": URL.encode(),
             "query_string": b"", "root_path": "", "scheme": "http", "server": ("127.0.0.1", 8799), "client": ("127.0.0.1", 5555),
             "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body_bytes)).encode())]}
    await server.app(scope, receive, send)
    return time.time() - t0, sent


try:
    with TestClient(server.app) as c:
        time.sleep(0.3)
        print("[1] Sample mode — answers that it is not supported")
        cap = c.get("/api/v1/capabilities").json()["data"]["assistant"]
        check(cap["supported"] is False and cap["reason"] == "sample_mode" and cap["state"] == "sample" and cap["target"] == "sample", "capabilities: not supported (sample_mode)", cap)
        check(cap["contract"] == 1 and cap["limits"]["client_timeout_s"] >= cap["limits"]["prepare_wait_s"] + cap["limits"]["timeout_s"]
              and cap["storage"] == {"conversation": "none", "log": "metadata_only"} and cap["external_fallback"] is False, "capabilities: contract number · app time limit · nothing stored · no outside detour", cap)
        r = c.post(URL, json={"messages": []})
        check(r.status_code == 400 and r.json()["error"]["code"] == "bad_request", "no server instance id → 400", r.text)
        r = c.post(URL, json=body(expected_server_instance_id="x"))
        check(r.status_code == 409 and r.json()["error"]["code"] == "server_instance_mismatch", "another instance → 409", r.text)
        r = c.post(URL, json=body())
        check(r.status_code == 501 and r.json()["error"]["details"] == {"reason": "sample_mode"}, "sample mode → 501", r.text)
        r_en = c.post(URL, json=body(), headers=EN)
        e_en = r_en.json()["error"]
        check(r.json()["error"]["message"] == KO["<module>.7"] and r_en.status_code == 501 and r_en.headers.get("content-language") == "en"
              and e_en["details"] == {"reason": "sample_mode"} and e_en["message"] == "In sample mode, the assistant chat does not use the local LLM.",
              "the 501 sentence: the original Korean without the header, English for an English request", r_en.text)
        cap_en = c.get("/api/v1/capabilities", headers=EN).json()["data"]["assistant"]
        check(not HANGUL.search(json.dumps(cap_en, ensure_ascii=False)) and cap_en["tools"]["after_tool_result"]["proposal"] == "tool_choice_none"
              and "{type: none}" in cap_en["tools"]["after_tool_result"]["note"], "capabilities (English request): English down to the notes · rule values unchanged", cap_en.get("note"))
        r = c.post(URL, content=b"[1]", headers={"content-type": "application/json"})
        check(r.status_code == 400 and r.json()["error"]["code"] == "bad_json", "JSON that is not an object → 400 bad_json", r.text)
        r = c.post(URL, content=b"x" * 70000, headers={"content-type": "application/json"})
        check(r.status_code == 413 and r.json()["error"]["details"]["limit"] == "request_bytes", "over 64KB → 413", r.text[:200])
        def chunks():
            for _ in range(40):
                yield b"y" * 5000
        r = c.post(URL, content=chunks(), headers={"content-type": "application/json"})
        check(r.status_code == 411, "a body without a length (chunked) → 411 — not read to the end", r.status_code)

        print("[2] Reading the real state — runs the manager branch with a fake shell")
        cfgfile = home / "request_llm.json"
        cfgfile.write_text(json.dumps({"model": "/m/x.gguf", "ctx_size": 8192}))
        def shell(host, cmd, t):
            return ('__H__200\n__M__{"data":[{"id":"/m/x.gguf"}]}\n__P__123\n__C__123 llama-server --model x\n'
                    '__S__{"pid":123,"owner":"o","model":"/m/x.gguf"}\n__G__{"model":"/m/x.gguf","ctx_size":8192}\n__A__0\n__R__1000 500 2000\n')
        real_sllm, real_no_edge, real_model, real_post = server.SLLM, server.CFG.no_edge, server._request_llm_model, llm_router.post_chat
        real_chat_text, guard_calls = llm_router.chat_text, []
        def never(*a, **k):                                         # this test does not call the model — if it is called in a section without a fake, the call is blocked from reaching this PC's real runtime (127.0.0.1:8080) and counted
            guard_calls.append(str(a[2] if len(a) > 2 else k.get("purpose")))
            raise AssertionError("a real model call in a test")
        llm_router.post_chat = llm_router.chat_text = never
        mgr = SL.Manager(shell, "o", sample=False)
        mgr.configure([SL.Runtime("pc:8080", "local", "/", "/", "/", str(cfgfile), "/", targets=("request_server",))])
        try:
            server.SLLM, server.CFG.no_edge = mgr, False
            server._request_llm_model = lambda: ("/m/x.gguf", [])
            st, cap2 = server._assistant_state(), server._assistant_capability()
            check(st["context_tokens"] == 8192 and st["observed"].get("state") == "ready" and st["mode"] == "on_demand", "state: context 8192 · ready · on_demand", st)
            check(cap2["supported"] and cap2["ready"] and cap2["state"] == "ready" and cap2["model"] == {"file": "x.gguf", "matches_config": True}
                  and cap2["shared_runtime"] is False and cap2["tools"]["after_tool_result"], "capabilities: ready · model file · rules after tool results", cap2)
            def broken():
                raise RuntimeError("observe exploded")
            keep = server._assistant_state
            server._assistant_state = broken
            cap3 = c.get("/api/v1/capabilities")
            r = c.post(URL, json=body())
            r_en = c.post(URL, json=body(), headers=EN)
            server._assistant_state = keep
            check(cap3.status_code == 200 and cap3.json()["data"]["assistant"]["reason"] == "state_unknown" and "blocks" in cap3.json()["data"],
                  "capabilities is 200 even when the state cannot be read (only the helper is state_unknown)", cap3.text[:200])
            check(r.status_code == 503 and r.json()["error"]["retryable"] is True and r.json()["error"]["details"]["code"] == "state_unknown", "a request when the state cannot be read → 503 (can be sent again)", r.text)
            check(r.json()["error"]["message"] == KO["<module>.17"] and r_en.status_code == 503
                  and r_en.json()["error"]["message"] == "The state of the local LLM could not be read. Send it again in a moment.",
                  "the 503 sentence when reading the state raised: Korean as it was · English for an English request", r_en.text)
            real_observe = mgr.observe                                   # when only the runtime observation fails — it must not pass an empty observation along and advertise 'supported · starts on request'
            def no_observe(*a, **k):
                raise RuntimeError("observe failed")
            mgr.observe = no_observe
            cap4 = server._assistant_capability()
            r = c.post(URL, json=body())
            r_en = c.post(URL, json=body(), headers=EN)
            mgr.observe = real_observe
            check((cap4["supported"], cap4["reason"], cap4["state"], cap4["ready"], cap4["starts_on_request"]) == (False, "state_unknown", "unavailable", False, False),
                  "observation failed → capabilities say supported=false · state_unknown (they do not say it starts on request)", cap4)
            check(r.status_code == 503 and r.json()["error"]["details"]["code"] == "state_unknown" and not mgr.leases and not server._ASSISTANT_SLOT.locked(),
                  "a request while observation fails → 503 state_unknown, the slot is freed", r.text)
            check(r_en.status_code == 503 and r_en.json()["error"]["message"] == "The state of the local LLM could not be read. Send it again in a moment."
                  and r.json()["error"]["message"] == KO["<module>.21"], "the 503 state_unknown sentence: Korean as it was · English for an English request", r_en.text)

            print("[3] A ready fake runtime + a fake model")
            calls = []
            def fake_post(backend, b, purpose, timeout, stream=False):
                calls.append({"backend": backend, "body": b, "purpose": purpose, "timeout": timeout, "stream": stream})
                return fake_post.next(), backend
            llm_router.post_chat = fake_post
            good = json.dumps({"text": KO["<module>.23"] + MARK, "tool_calls": [{"name": "guide", "input": {"step": "a"}}]}, ensure_ascii=False)
            fake_post.next = lambda: FakeResp(sse(good))
            r = c.post(URL, json=body(request_id="r1"))
            d = r.json().get("data") or {}
            check(r.status_code == 200 and d.get("stop_reason") == "tool_use" and d["content"][1]["name"] == "guide" and d["usage"] == {"input_tokens": 11, "output_tokens": 7}
                  and d["profile"] == "local" and d["model"] == "x.gguf" and d["request_id"] == "r1" and "fallback" not in d, "200 — text + tool_use, token counts, shown as local", r.text[:300])
            cb = calls[-1]
            check(cb["backend"][1].startswith("http://127.0.0.1:") and cb["backend"][2] is None and cb["stream"] is True and "tools" not in cb["body"]
                  and cb["body"]["response_format"]["type"] == "json_schema" and cb["body"]["max_tokens"] == 1024, "the model call: loopback · no key · grammar · no tools argument", cb["backend"])
            check(not mgr.leases and not server._ASSISTANT_SLOT.locked(), "after the 200 the in-use mark and the slot are freed")
            clocks, real_reply = [], AC.reply
            def reply_spy(rq, generate, timeout_s=None, clock=time.time, new_id=None):
                clocks.append(clock)
                return real_reply(rq, generate, timeout_s, clock=clock, new_id=new_id)
            AC.reply = reply_spy
            try:
                r = c.post(URL, json=body(request_id="r1-clock"))
            finally:
                AC.reply = real_reply
            check(r.status_code == 200 and clocks == [time.monotonic], "the answer's time limit runs on the monotonic clock (a wall-clock step neither cuts it short nor stretches it)",
                  f"{r.status_code} {clocks}")

            def boom():
                raise RuntimeError("upstream exploded " + MARK)
            fake_post.next = boom
            r = c.post(URL, json=body())
            check(r.status_code == 502 and r.json()["error"]["code"] == "llm_failed" and r.json()["error"]["retryable"] is True
                  and not mgr.leases and not server._ASSISTANT_SLOT.locked(), "runtime failure → 502 (can be sent again), freed", r.text[:200])

            class R400:
                status_code = 400
            def grammar():
                raise requests.HTTPError("HTTP 400: number of repetitions exceeds sane defaults, please reduce the number of repetitions", response=R400())
            fake_post.next = grammar
            r = c.post(URL, json=body())
            e = r.json()["error"]
            check(r.status_code == 400 and e["code"] == "bad_request" and e["retryable"] is False and e["details"]["source"] == "local_llm",
                  "the runtime refused the request (400) → 400 and it does not say to send again", f"{r.status_code} {e}")

            def stalled():
                raise requests.ConnectionError("HTTPConnectionPool(host='127.0.0.1', port=8080): Read timed out.")
            fake_post.next = stalled
            r = c.post(URL, json=body())
            check(r.status_code == 504 and r.json()["error"]["code"] == "assistant_timeout", "read timeout → 504", r.text[:200])

            fake_post.next = lambda: FakeResp(sse(json.dumps({"text": "x", "tool_calls": [{"name": "nope", "input": {}}]})))
            n0 = len(calls)
            r = c.post(URL, json=body())
            check(r.status_code == 502 and r.json()["error"]["code"] == "assistant_bad_output" and len(calls) - n0 == 2 and not mgr.leases, "a wrong answer → asked twice, then 502", r.text[:200])
            r_en = c.post(URL, json=body(), headers=EN)
            ko_e, en_e = r.json()["error"], r_en.json()["error"]
            check(ko_e["details"]["problems"] == [KO["<module>.31"]] and en_e["details"]["problems"] == ["tool_calls[0].name: tool that cannot be used: 'nope'"]
                  and en_e["message"] == "The local model's reply is not in the agreed shape. Try sending it again." and len(calls) - n0 == 4 and calls[-1]["body"] == calls[n0]["body"],
                  "the problem list of the 502: Korean as it was · English for an English request — the text sent to the model is the same in every language", r_en.text[:300])

            fake_post.next = lambda: FakeResp(sse(json.dumps({"text": KO["<module>.33"], "tool_calls": []}, ensure_ascii=False)))
            r = c.post(URL, json=body())
            check(r.status_code == 200 and "```" in r.json()["data"]["content"][0]["text"], "an answer with a one-line code fence inside its text is taken as it is", r.text[:200])

            fake_post.next = lambda: FakeResp(sse(good), delay=0.4)
            out = {}
            t = threading.Thread(target=lambda: out.setdefault("r", c.post(URL, json=body())))
            t.start(); time.sleep(0.3)
            r = c.post(URL, json=body())
            t.join()
            check(r.status_code == 429 and r.headers.get("retry-after") == "3" and out["r"].status_code == 200, "a request during processing → 429 + Retry-After", f"{r.status_code} {out['r'].status_code}")

            print("[4] Records — no text is kept")
            blob = ""
            for p in home.rglob("*"):
                if p.is_file():
                    try:
                        blob += p.read_text(errors="replace")
                    except OSError:
                        pass
            check(MARK not in blob, "no request or answer text anywhere in the data folder")
            lines = [json.loads(x) for x in (home / "logs" / "llm_cv.jsonl").read_text().splitlines() if '"assistant_reply"' in x]
            keys = set().union(*[set(x) for x in lines]) if lines else set()
            check(lines and keys <= {"ts", "kind", "purpose", "request_id", "chars", "messages", "tools_offered", "tools_called", "model",
                                     "input_tokens", "output_tokens", "attempts", "ms", "outcome"}, "the log line holds metadata keys only", sorted(keys))

            print("[5] Disconnect = cancel")
            slow = FakeResp([b"data: " + json.dumps({"choices": [{"delta": {"content": "x"}}]}).encode()] * 400, delay=0.05)   # 20 seconds' worth
            fake_post.next = lambda: slow
            dt, _ = asyncio.run(asgi(json.dumps(body()).encode(), 0.6))
            time.sleep(0.3)
            check(dt < 3 and slow.closed and not mgr.leases and not server._ASSISTANT_SLOT.locked(), f"cutting off while streaming stops soon ({dt:.1f} s) — runtime connection closed · freed")
            def blocking():                                      # a runtime stuck for 4 seconds before the first token (queueing · prompt processing)
                time.sleep(4)
                return FakeResp(sse(good))
            fake_post.next = blocking
            async def two():
                t1 = asyncio.ensure_future(asgi(json.dumps(body()).encode(), 0.3))
                await asyncio.sleep(1.0)
                fake_post.next = lambda: FakeResp(sse(good))
                r2 = await asyncio.to_thread(lambda: c.post(URL, json=body()))
                dt1, _ = await t1
                return dt1, r2
            dt1, r2 = asyncio.run(two())
            check(dt1 < 2 and r2.status_code == 200, "cancelling before the first token and sending again at once gets an answer, not a 429", f"{KO['<module>.41']}{dt1:.1f}{KO['<module>.42']}{r2.status_code}")
            llm_router.post_chat = never

            print("[5-1] Cancel while waiting for preparation")
            real_ready = mgr.ensure_ready
            def slow_ready(*a, **k):                             # the runtime is starting — takes 4 seconds
                time.sleep(4)
                return real_ready(*a, **k)
            mgr.ensure_ready = slow_ready
            fake_post.next = lambda: FakeResp(sse(good))
            llm_router.post_chat = fake_post
            dt, _ = asyncio.run(asgi(json.dumps(body()).encode(), 0.3))
            check(dt < 2 and not mgr.leases and not server._ASSISTANT_SLOT.locked(), f"cutting off during preparation returns soon and frees the slot ({dt:.1f} s)")
            mgr.ensure_ready = real_ready
            r = c.post(URL, json=body())
            check(r.status_code == 200, "cancelling during preparation and sending again at once gets an answer", f"{r.status_code} {r.text[:120]}")
            llm_router.post_chat = never

            print("[6] Cold start — wait limit")
            mgr2 = SL.Manager(lambda *a: "", "o", sample=True)
            mgr2.sample_delay = 2.0
            mgr2.configure([SL.Runtime("pc:8080", "local", "/", "/", "/", str(cfgfile), "/", targets=("request_server",))])
            server.SLLM = mgr2
            old = AC.LIMITS["prepare_wait_s"]
            AC.LIMITS["prepare_wait_s"] = 1
            t0 = time.time()
            r = c.post(URL, json=body())
            e = r.json().get("error") or {}
            AC.LIMITS["prepare_wait_s"] = old
            check(r.status_code == 503 and e.get("retryable") is True and r.headers.get("retry-after") == "15" and (e.get("details") or {}).get("state") in ("checking", "starting", "loading")
                  and time.time() - t0 < 3 and not mgr2.leases and not server._ASSISTANT_SLOT.locked(), "at the limit 503 (can be sent again) + Retry-After, freed", f"{r.status_code} {e}")
            jid = ((e.get("details") or {}).get("detail") or {}).get("job_id")
            time.sleep(0.2)
            check(jid and mgr2.job(jid) and mgr2.job(jid)["finished_at"] is None, "the preparation job goes on after the 503")
            AC.LIMITS["prepare_wait_s"] = 2
            try:
                r_en = c.post(URL, json=body(), headers=EN)                # both wait on the same preparation job
            finally:
                AC.LIMITS["prepare_wait_s"] = old
            d_ko, d_en = e.get("details") or {}, (r_en.json().get("error") or {}).get("details") or {}
            check(r_en.status_code == 503 and d_en.get("message") == "Not ready within 2 seconds. Preparation continues in the background." and d_en.get("action") == "Send it again in a moment."
                  and (d_ko.get("message"), d_ko.get("action")) == (KO["<module>.48"], KO["<module>.49"])
                  and r_en.json()["error"]["message"] == "The local LLM is being prepared. Send it again in a moment.", "the detail sentence of the 503 during preparation: Korean as it was · English for an English request", r_en.text[:300])

            print("[7] Sentences for preparation failure · busy — Korean exactly as in the original code, English for English requests")
            def two(path_body=None):
                b = path_body or body()
                ko, en = c.post(URL, json=b), c.post(URL, json=b, headers=EN)
                return (ko.status_code, ko.json().get("error") or {}), (en.status_code, en.json().get("error") or {})
            def no_hangul(x):
                return not HANGUL.search(json.dumps(x, ensure_ascii=False))
            def sample_mgr(fail=None, delay=0.01):
                m = SL.Manager(lambda *a: "", "o", sample=True)
                m.sample_delay = delay
                m.configure([SL.Runtime("pc:8080", "local", "/", "/", "/", str(cfgfile), "/", targets=("request_server",))])
                if fail:
                    m.sample_fail["pc:8080"] = fail
                return m
            server.SLLM = sample_mgr("binary_missing")
            (sk, ek), (se, ee) = two()
            act = SL.ACTIONS["binary_missing"]
            check(sk == se == 503 and ek.get("message") == f"{KO['<module>.51']}{act}"
                  and {k: v for k, v in (ek.get("details") or {}).items() if k != "detail"} == {"code": "binary_missing", "message": act, "action": act}
                  and list((ek.get("details") or {}).get("detail") or {}) == ["job_id"] and ek.get("retryable") is False
                  and ee.get("message", "").startswith("The local sLLM could not be prepared (binary_missing). The program needs to be installed") and no_hangul(ee),
                  "preparation failure 503 (no executable): Korean as it was — English in English", f"{ek} | {ee}")
            server.SLLM = sample_mgr("memory_insufficient")
            from tasks.service import ServiceError
            got = {}
            for lang in (None, "en"):                                    # the v1 interpretation path (_interpret_with) uses the same sentence too
                tok = _i18n_mod.use(lang) if lang else None
                try:
                    server._interpret_with("local", [{"role": "user", "content": "x"}])
                except ServiceError as ex:
                    got[lang] = (ex.code, ex.status, ex.text(), _i18n_mod.resolve(ex.details))
                finally:
                    if tok is not None:
                        _i18n_mod.reset(tok)
            act = SL.ACTIONS["memory_insufficient"]
            check(got.get(None, (None,) * 4)[:3] == ("local_llm_unavailable", 503, f"{KO['<module>.53']}{act}")
                  and {k: v for k, v in got[None][3].items() if k != "detail"} == {"code": "memory_insufficient", "message": act, "action": act}
                  and got.get("en", (None,) * 4)[2].startswith("The local sLLM could not be prepared (memory_insufficient). Not enough memory") and no_hangul(got["en"][3]),
                  "preparation failure 503 on the v1 interpretation path: Korean as it was — English in English", got)
            server.SLLM = sample_mgr()
            real_policy = server._sllm_policy
            server._sllm_policy = lambda: {**real_policy(), "request_server": {**real_policy()["request_server"], "mode": "manual"}}
            try:
                (sk, ek), (se, ee) = two()
            finally:
                server._sllm_policy = real_policy
            act = SL.ACTIONS["manual_mode"]
            check(sk == se == 503 and ek.get("message") == f"{KO['<module>.55']}{act}" and (ek.get("details") or {}).get("action") == act
                  and ee.get("message", "").startswith("The local sLLM could not be prepared (manual_mode). Manual mode") and no_hangul(ee),
                  "manual mode 503: Korean as it was — English in English", f"{ek} | {ee}")
            m5 = SL.Manager(lambda *a: shell(*a), "o", sample=False)       # the request server runtime is not configured — a code without a default sentence
            m5.configure([SL.Runtime("pc:8080", "local", "/", "/", "/", str(cfgfile), "/", targets=("analysis_device",))])
            server.SLLM = m5
            (sk, ek), (se, ee) = two()
            check(sk == se == 503 and ek.get("message") == KO["<module>.57"]
                  and ek.get("details") == {"code": "unavailable", "message": KO["<module>.58"], "action": None}
                  and ee.get("message") == "The local sLLM could not be prepared (unavailable)." and (ee.get("details") or {}).get("message") == "The request_server runtime is not configured.",
                  "a preparation failure without a base sentence: Korean is the original text (up to the trailing ' — ') — English in English", f"{ek} | {ee}")
            port_shell = lambda host, cmd, t: ('__H__000\n__M__\n__P__321\n__C__321 python3 -m http.server 8080\n__S__\n'       # noqa: E731
                                               '__G__{"model":"/m/x.gguf","ctx_size":8192}\n__A__0\n__R__1000 500 2000\n')
            m6 = SL.Manager(port_shell, "o", sample=False)               # another program uses the port — observation → preparation job → raised again
            m6.configure([SL.Runtime("pc:8080", "local", "/", "/", "/", str(cfgfile), "/", targets=("request_server",))])
            server.SLLM = m6
            (sk, ek), (se, ee) = two()
            jid = ((ek.get("details") or {}).get("detail") or {}).get("job_id")
            st = server._sllm_status(True)["runtimes"]["pc:8080"]["error"]
            jv = m6.job(jid) if jid else None
            check(sk == se == 503 and (ek.get("details") or {}).get("message") == KO["<module>.60"]
                  and (ee.get("details") or {}).get("message") == "Another program is using port 8080. Close that program." and no_hangul(ee),
                  "another program uses the port: the detail sentence is Korean as it was — English in English (through observation and the preparation job too)", f"{ek} | {ee}")
            jh, sh = c.get(f"/api/sllm/jobs/{jid}"), c.get("/api/sllm/status?refresh=1")
            HEAD_JOB_KEYS = ["cancel_requested", "error", "finished_at", "job_id", "launched", "purpose", "requested_by", "result", "runtime_id", "stage_message",
                             "started_at", "state", "subscribers", "targets"]
            check(sorted(st) == ["action", "code", "detail", "message"] and jv and sorted(jv) == HEAD_JOB_KEYS and sorted(jv["error"]) == ["action", "code", "message"]
                  and jh.status_code == 200 and sorted(jh.json()) == HEAD_JOB_KEYS and jh.json()["error"] == jv["error"]
                  and all(isinstance(v, str) for v in jh.json()["error"].values())
                  and sh.status_code == 200 and sh.json()["runtimes"]["pc:8080"]["error"] == st and isinstance(st["message"], str),
                  "the non-v1 shape is unchanged: the observation error of /api/sllm/status · the preparation job record (the 14 keys of HEAD) carry no sentence ids, and HTTP is 200 too", f"{st} | {jv} | {jh.status_code} {sh.status_code}")
            server.SLLM = mgr
            server._ASSISTANT_SLOT.acquire()
            try:
                (sk, ek), (se, ee) = two()
            finally:
                server._ASSISTANT_SLOT.release()
            check(sk == se == 429 and ek.get("message") == KO["<module>.63"]
                  and ee.get("message") == "Another assistant request is being answered. Send it again in a moment.", "the busy 429 sentence: Korean as it was — English in English", f"{ek} | {ee}")
            check(not guard_calls, "no model was called in the parts without a stand-in ([2] · [6] · [7])", guard_calls)
            # a task service that cannot be loaded (for example a missing or broken language data file) answers in the v1 error envelope,
            # not with a bare 500 — and says why
            saved_service = sys.modules.get("tasks.service")
            sys.modules["tasks.service"] = None                       # makes "from tasks.service import …" fail inside _v1_call
            try:
                r = c.get("/api/v1/languages", headers={"Accept-Language": "en"})
            finally:
                if saved_service is None:
                    sys.modules.pop("tasks.service", None)
                else:
                    sys.modules["tasks.service"] = saved_service
            err = (r.json().get("error") or {}) if r.headers.get("content-type", "").startswith("application/json") else {}
            check(r.status_code == 503 and err.get("code") == "service_unavailable" and "tasks.service" in err.get("message", "") and no_hangul(err),
                  "v1: a task service that cannot be loaded gives the 503 error envelope (service_unavailable, the cause named, in the request language)", r.text[:300])
            check(c.get("/api/v1/languages").status_code == 200, "v1: the service answers again once it can be loaded")
        finally:
            server.SLLM, server.CFG.no_edge, server._request_llm_model, llm_router.post_chat = real_sllm, real_no_edge, real_model, real_post
            llm_router.chat_text = real_chat_text
finally:
    shutil.rmtree(home, ignore_errors=True)

print("\nRESULT:", "FAIL — " + " / ".join(fails) if fails else "PASS (assistant endpoint)")
sys.stdout.flush()
os._exit(1 if fails else 0)                                    # does not wait for background threads the server started
