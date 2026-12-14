"""Opt-in current desktop journeys against a real, loopback analysis server.

Uses a real local LLM and supplied existing videos. The live case replays a
video file at wall-clock speed; it never opens a camera or captures a screen.
No model selection, installation, server configuration or existing session is
changed. New input/task/run records remain on the explicitly selected server.

Run with the full desktop Python environment, for example::

    QT_QPA_PLATFORM=offscreen QTWEBENGINE_CHROMIUM_FLAGS='--disable-gpu --no-sandbox' \
      python tests/desktop_preview/local_video_journey_check.py --execute \
      --api http://127.0.0.1:8790 --dog dog.mp4 --traffic traffic.mp4 \
      --people people.mp4 --out /tmp/local-video-journey

The report separates faithful interpretation, actual execution, and displayed
results. A successful run or zero matches is not an accuracy measurement.
"""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'local_video_journey_check.json').read_text(encoding='utf-8'))


import argparse
from contextlib import contextmanager
import importlib.util
import ipaddress
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
TERMINAL = {"succeeded", "failed", "cancelled", "interrupted"}
ACTIVE = {"queued", "running", "cancelling"}


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", required=True)
    parser.add_argument("--out", required=True, type=Path)
    for name in ("dog", "traffic", "people"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--execute", action="store_true", help="Explicitly create real server analysis records")
    parser.add_argument("--live-request", default=_KO['text_001'])
    parser.add_argument("--only", nargs="+", choices=("dog", "yellow-car", "plate-7", "clothing", "live"))
    args = parser.parse_args()
    if not args.execute:
        parser.error("--execute is required: this check uses real local inference and creates records")
    parsed = urlsplit(args.api)
    try:
        loopback = ipaddress.ip_address(parsed.hostname or "").is_loopback
    except ValueError:
        loopback = False
    if (parsed.scheme != "http" or not loopback or parsed.username or parsed.password
            or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
        parser.error("--api must be an HTTP loopback origin without credentials, path or query")
    args.api = args.api.rstrip("/")
    for name in ("dog", "traffic", "people"):
        path = getattr(args, name).resolve()
        if not path.is_file() or path.suffix.lower() not in (".mp4", ".mkv", ".webm", ".avi", ".mov", ".m4v"):
            parser.error("--" + name + " must name an existing video file")
        setattr(args, name, path)
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=True)
    return args


def intent_checks(name, task):
    """Evaluate the requested semantics independently of execution readiness."""
    role_rows = task.get("roles", [])
    roles = {row.get("role_id"): row for row in role_rows if isinstance(row, dict)}
    output = roles.get((task.get("output") or {}).get("role_id"), {})
    concept = str(output.get("concept", "")).strip().lower()
    conditions = task.get("conditions", [])
    condition_ids = [row.get("condition_id") for row in conditions]
    checks = {"unique_roles": len(roles) == len(role_rows),
              "unique_conditions": all(isinstance(value, str) and value for value in condition_ids)
                                   and len(set(condition_ids)) == len(condition_ids),
              "answer_output": (task.get("output") or {}).get("kind") == "answer"}

    def positive_ids(expr):
        """Only an AND of positive references can preserve these requests.

        Ignoring an OR/NOT branch would make a matching-looking condition list
        pass even when the actual expression reverses or weakens its meaning.
        """
        if not isinstance(expr, dict):
            return None
        if expr.get("op") == "condition":
            value = expr.get("condition_id")
            return {value} if isinstance(value, str) and value else None
        if expr.get("op") != "all" or not isinstance(expr.get("args"), list) or not expr["args"]:
            return None
        parts = [positive_ids(row) for row in expr["args"]]
        if any(part is None for part in parts):
            return None
        return set().union(*parts)

    def exact_positive_match():
        match = task.get("match") or {}
        return (match.get("semantics") == "strict" and bool(condition_ids)
                and positive_ids(match.get("expr")) == set(condition_ids))

    one_target = len(role_rows) == 1 and bool(output.get("role_id")) and not output.get("parent_role_id")
    if name in ("dog", "live"):
        accepted = {"dog", "dogs", _KO['text_002'], _KO['text_003']} if name == "dog" else {"person", "people", "human", _KO['text_004'], _KO['text_005']}
        aggregate = task.get("aggregate") or {}
        checks.update(target=concept in accepted and one_target, count=task.get("action") == "count",
                      count_of_output=aggregate.get("kind") == "count" and aggregate.get("of") == output.get("role_id"),
                      distinct_tracks=aggregate.get("scope") == "unique_tracks",
                      unconditional=not conditions and not task.get("match"))
    elif name == "yellow-car":
        checks.update({"target": concept in {"car", "cars", _KO['text_006'], _KO['text_007'], _KO['text_008']} and one_target,
                  "find": task.get("action") == "find" and not task.get("aggregate"),
                  "yellow_condition": len(conditions) == 1 and any(row.get("kind") == "attribute"
                                       and row.get("attribute") in {"color", "body.color", "vehicle.color"}
                                       and row.get("operator") == "equals"
                                       and str(row.get("value", "")).lower() in {"yellow", _KO['text_009'], _KO['text_010'], _KO['text_011']}
                                       and row.get("role_id") == output.get("role_id") for row in conditions),
                  "positive_strict_match": exact_positive_match()})
    elif name == "plate-7":
        strings = [row for row in conditions if row.get("kind") == "text"]
        checks.update({"vehicle_output": concept in {"car", "cars", "vehicle", "vehicles", _KO['text_006'], _KO['text_007'], _KO['text_012']}
                                           and len(role_rows) == 2 and not output.get("parent_role_id"),
                  "find": task.get("action") == "find" and not task.get("aggregate"),
                  "plate_child_contains_7": len(conditions) == 1 and any(row.get("value") == "7" and row.get("operator") == "contains"
                      and roles.get(row.get("role_id"), {}).get("parent_role_id") == output.get("role_id")
                      and str(roles.get(row.get("role_id"), {}).get("concept", "")).lower()
                          in {"plate", "license_plate", "license plate", "number plate", _KO['text_013']} for row in strings),
                  "positive_strict_match": exact_positive_match()})
    else:
        expected = {"headwear.type": "beanie", "headwear.color": "red",
                    "outerwear.color": "black", "outerwear.material": "leather"}
        found = {row.get("attribute"): row for row in conditions}
        # The request explicitly names a jacket. Some faithful interpretations
        # encode that noun as a fifth attribute, while others retain it in the
        # outerwear role attributes. If present it must join the same AND.
        if "outerwear.type" in found:
            expected["outerwear.type"] = "jacket"
        checks.update({"person_output": concept in {"person", "people", "human", _KO['text_004']} and one_target,
                  "find": task.get("action") == "find" and not task.get("aggregate"),
                  "four_conditions": all(key in found and found[key].get("value") == value
                      and found[key].get("kind") == "attribute"
                      and found[key].get("operator") == "equals"
                      and found[key].get("role_id") == output.get("role_id") for key, value in expected.items()),
                  "no_extra_conditions": len(conditions) == len(expected) and set(found) == set(expected),
                  "same_person_strict_and": exact_positive_match()})
    return checks


class Journey:
    def __init__(self, args):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication, QDialogButtonBox, QFileDialog, QLineEdit
        from shiboken6 import isValid
        self.args, self.started = args, time.monotonic()
        self.app = QApplication.instance() or QApplication([])
        self.records, self.requests, self.picker_errors, self.error_events = [], [], [], []
        self.current = None
        self.source_head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        self.selected = args.dog
        self.owned_session = None
        self.owned_runs = set()
        self.picked, self.finished = set(), False
        spec = importlib.util.spec_from_file_location("local_video_live_host", ROOT / "deploy/desktop_preview/launch.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.window = module.PreviewWindow(korean_profile(args.out / "profile"), api_url=args.api, allow_search=True)
        self.window.compatibility_client.close()
        self.client = self.window.photo_tasks
        def remember_error(raw):
            state = json.loads(raw)
            if state.get("error"):
                row = {"scenario": self.current and self.current["id"], "error": state["error"]}
                if not self.error_events or self.error_events[-1] != row:
                    self.error_events.append(row)
        self.client.stateChanged.connect(remember_error)
        original = self.client._request
        def guarded(method, path, callback, **kwargs):
            body = kwargs.get("body")
            row = {"method": method, "path": path, "scenario": self.current and self.current["id"]}
            if method == "POST" and path == "/api/v1/tasks" and isinstance(body, dict) and "text" in body:
                row["llm"] = body.get("llm")
                if body.get("llm") != "local":
                    raise RuntimeError("Cloud-call guard: natural-language interpretation must explicitly use local")
            if method == "POST" and ("quick_answer" in path or "improvements" in path or path == "/api/search"):
                raise RuntimeError("Cloud-call guard: unrelated or potentially external operation is forbidden")
            if method == "POST" and path == "/api/v1/sessions":
                source = body.get("source") if isinstance(body, dict) else None
                if not isinstance(source, dict) or set(source) - {"file", "loop"} or not source.get("file"):
                    raise RuntimeError("Capture guard: only video-file replay sessions are permitted")
            self.requests.append(row)
            return original(method, path, callback, **kwargs)
        self.client._request = guarded
        self.window.resize(1440, 960)
        self.loaded = False
        self.window.view.loadFinished.connect(lambda ok: setattr(self, "loaded", bool(ok)))
        self.window.show()
        self.timer = QTimer(self.window)
        def answer_picker():
            for dialog in self.window.findChildren(QFileDialog):
                if not dialog.isVisible() or dialog in self.picked:
                    continue
                self.picked.add(dialog)
                choice = self.selected
                dialog.setDirectory(str(choice.parent))
                def accept(dialog=dialog, choice=choice):
                    if not isValid(dialog) or not dialog.isVisible():
                        return
                    try:
                        editor = dialog.findChild(QLineEdit, "fileNameEdit")
                        buttons = dialog.findChild(QDialogButtonBox)
                        if editor is None or buttons is None:
                            raise AssertionError("Current inline file picker controls are missing")
                        editor.setText(str(choice))
                        button = buttons.button(QDialogButtonBox.StandardButton.Open)
                        if button is None or not button.isEnabled():
                            raise AssertionError("Inline file picker Open is disabled")
                        button.click()
                    except Exception as error:
                        self.picker_errors.append(str(error))
                        dialog.reject()
                QTimer.singleShot(140, accept)
        self.timer.timeout.connect(answer_picker)
        self.timer.start(40)

    def state(self):
        return json.loads(self.client.getState())

    def wait(self, predicate, seconds=30, label="condition"):
        from PySide6.QtTest import QTest
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            if self.picker_errors:
                raise AssertionError(self.picker_errors[-1])
            if predicate():
                return
            QTest.qWait(50)
        raise TimeoutError(label + ": " + json.dumps(self.state().get("error"), ensure_ascii=False))

    def js(self, source):
        values = []
        self.window.page.runJavaScript("JSON.stringify((()=>{try{return {value:(()=>{" + source + "})()}}catch(e){return {error:e.message}}})())", values.append)
        self.wait(lambda: bool(values), 15, "JavaScript response")
        result = json.loads(values[0]) if values[0] else {}
        if result.get("error"):
            raise AssertionError(result["error"])
        return result.get("value")

    def route(self, route):
        self.js("location.hash=" + json.dumps("#" + route) + ";return true")
        self.wait(lambda: self.js("return location.hash") == "#" + route)
        view = {"photo-tasks": "compose", "analysis-results": "results", "activity": "activity"}.get(route)
        if view:
            self.wait(lambda: self.js("return document.querySelector('#photo-tasks-view')?.dataset.analysisView==="
                                     + json.dumps(view)), 30, "rendered " + view + " workspace")

    def click(self, selector):
        self.wait(lambda: self.js("const e=document.querySelector(" + json.dumps(selector)
                  + ");return !!e&&!e.disabled&&e.getAttribute('aria-disabled')!=='true'"),
                  25, "enabled rendered control " + selector)
        self.js("const e=document.querySelector(" + json.dumps(selector) + ");if(!e)throw Error('missing '+" + json.dumps(selector)
                + ");if(e.disabled||e.getAttribute('aria-disabled')==='true')throw Error('disabled '+" + json.dumps(selector) + ");e.scrollIntoView({block:'center'});e.click();return true")

    def action(self, name):
        self.click('[data-photo-action="' + name + '"]')

    def fill(self, selector, value):
        self.js("const e=document.querySelector(" + json.dumps(selector) + ");if(!e)throw Error('missing field');e.value="
                + json.dumps(value) + ";e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}));return true")

    @contextmanager
    def stage(self, name):
        before = time.monotonic()
        try:
            yield
        finally:
            self.current.setdefault("seconds", {})[name] = round(time.monotonic() - before, 3)
            print(json.dumps({"case": self.current["id"], "stage": name, "seconds": self.current["seconds"][name]}, ensure_ascii=False), flush=True)

    def save(self, name, value):
        (self.args.out / name).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")

    def reset(self):
        self.wait(lambda: not self.state().get("busy"), 90, "previous command")
        self.route("photo-tasks")
        # A fresh composition intentionally has no reset control. Waiting for
        # the rendered workspace also prevents a hash change from being
        # mistaken for an already completed UI route transition.
        current = self.state()
        if not any(current.get(key) for key in ("input", "task", "run", "request_text", "session")):
            self.wait(lambda: self.js("return !!document.querySelector('[data-photo-action=choose-input]')"),
                      30, "fresh video input control")
            return
        self.wait(lambda: self.js("return !!document.querySelector('[data-photo-action=reset]')"),
                  30, "new analysis control")
        self.action("reset")
        self.wait(lambda: self.state().get("input") is None and not self.state().get("busy"))

    def choose(self, path):
        self.selected = path
        self.action("choose-input")
        self.wait(lambda: self.state().get("input") is not None and not self.state().get("busy"), 120, "video upload")
        item = self.state()["input"]
        if item.get("kind") != "video" or not item.get("probe", {}).get("decodable"):
            raise AssertionError("Selected video was not registered as a decodable video")

    def interpret(self, text):
        self.click('[data-photo-action="llm-profile"][data-value="local"]')
        self.fill("#photo-request-text", text)
        self.action("submit-text")
        self.wait(lambda: not self.state().get("busy"), 440, "local LLM interpretation")
        state = self.state()
        self.current.update(interpretation=state.get("interpretation"), clarification=state.get("clarification"), error=state.get("error"))
        if not state.get("task"):
            self.current["outcome"] = "clarification_required" if state.get("clarification") else "interpretation_failed"
            return False
        self.current["intent_checks"] = intent_checks(self.current["id"], state["task"])
        meta = state.get("interpretation") or {}
        self.current["local_only_verified"] = meta.get("profile") == "local" and not meta.get("fallback")
        self.save(self.current["id"] + "-task.json", {"task": state["task"], "interpretation": meta})
        if not self.current["local_only_verified"]:
            raise AssertionError("Interpretation did not report the explicit local profile")
        if not all(self.current["intent_checks"].values()):
            self.current["outcome"] = "intent_not_preserved"
            return False
        return True

    def plan(self):
        self.click("#photo-confirm-task")
        self.action("confirm-task")
        self.wait(lambda: not self.state().get("busy"), 120, "plan creation")
        state = self.state()
        plan, readiness = state.get("plan"), state.get("readiness")
        self.current["readiness"] = readiness or (plan or {}).get("readiness")
        self.save(self.current["id"] + "-plan.json", {"plan": plan, "readiness": self.current["readiness"]})
        if not plan or plan.get("readiness", {}).get("state") != "ready":
            self.current["outcome"] = "not_ready"
            self.current["error"] = state.get("error")
            return False
        self.current["blocks"] = [row["block"] for row in plan.get("nodes", [])]
        self.current["models"] = [row.get("model") for row in plan.get("nodes", []) if row.get("model")]
        # An initial plan is bound by confirmTask; Start is the next explicit
        # action. Edited plans alone expose a separate reapproval control.
        if self.state().get("plan_confirmed") is not True:
            self.action("confirm-plan")
            self.wait(lambda: self.state().get("plan_confirmed") is True, 15, "explicit plan approval")
        return True

    def start(self):
        self.action("start-run")
        self.wait(lambda: self.state().get("run") is not None or (not self.state().get("busy") and self.state().get("error")), 90, "run start")
        run = self.state().get("run")
        if not run:
            raise AssertionError("Run start rejected: " + json.dumps(self.state().get("error"), ensure_ascii=False))
        self.owned_runs.add(run["run_id"])
        self.route("activity")

    def completed(self):
        self.wait(lambda: (self.state().get("run") or {}).get("state") in TERMINAL, 360, "real inference completion")
        self.wait(lambda: not self.state().get("busy"), 60, "run receipt")
        run = self.state()["run"]
        self.save(self.current["id"] + "-run.json", run)
        self.current.update(run_id=run["run_id"], run_state=run["state"], error=run.get("error"))
        self.current["execution_completed"] = run["state"] == "succeeded"
        items = ((run.get("result") or {}).get("data") or {}).get("items") or []
        predicates = [row for row in items if row.get("kind") == "predicate"]
        self.current["result"] = {"complete": (run.get("result") or {}).get("complete"),
                                  "summary": (run.get("result") or {}).get("summary"),
                                  "counts": [row for row in items if row.get("kind") == "count"],
                                  "item_kinds": {kind: sum(row.get("kind") == kind for row in items) for kind in sorted({str(row.get("kind")) for row in items})},
                                  "predicates": {value: sum(row.get("value") == value for row in predicates) for value in ("true", "false", "unknown")},
                                  "unknown_reasons": sorted({str(row.get("reason_code")) for row in predicates if row.get("value") == "unknown"})}
        self.route("analysis-results")
        self.wait(lambda: self.js("return document.querySelector('#photo-tasks-view')?.dataset.analysisView==='results'"), 20, "results view")
        self.current["visible_answer"] = self.js("const e=document.querySelector('[data-answer-summary]');if(!e||!e.isConnected||!e.getClientRects().length)return '';const s=getComputedStyle(e);return s.visibility==='hidden'||s.display==='none'||s.opacity==='0'?'':e.innerText||''")[:6000]
        self.current["result_visible"] = bool(self.current["visible_answer"].strip())
        if run["state"] == "succeeded":
            self.wait(lambda: not self.state().get("busy"), 30)
            if (run.get("result") or {}).get("evidence_ids"):
                self.wait(lambda: bool(self.state().get("evidence")) or self.state().get("error"),
                          45, "actual evidence metadata")
            self.current["evidence"] = self.state().get("evidence") or []
            if self.current["evidence"]:
                evidence = self.current["evidence"][0]
                self.client.loadEvidence(evidence["evidence_id"])
                self.wait(lambda: evidence["evidence_id"] in self.state().get("images", {}) or self.state().get("error"), 45, "evidence image")
                self.current["evidence_loaded"] = evidence["evidence_id"] in self.state().get("images", {})
                self.wait(lambda: self.js("const e=document.querySelector('.pt-primary-evidence img');if(e)e.scrollIntoView({block:'center'});return !!e&&e.complete&&e.naturalWidth>0"),
                          35, "decoded evidence in real renderer")
                self.current["evidence_displayed"] = True
                crops = [row for row in self.current["evidence"] if row.get("kind") == "crop" and row.get("parent_ref")]
                if self.current["id"] == "plate-7" and crops:
                    crop = crops[0]
                    selector = '[data-photo-action="load-evidence"][data-value="' + crop["evidence_id"] + '"]'
                    self.js("let e=document.querySelector(" + json.dumps(selector) + ");for(let p=e?.parentElement;p;p=p.parentElement)if(p.tagName==='DETAILS')p.open=true;return !!e")
                    self.click(selector)
                    self.wait(lambda: crop["evidence_id"] in self.state().get("images", {}), 35, "plate crop native bytes")
                    self.wait(lambda: self.js("const e=[...document.querySelectorAll('.pt-evidence.crop img')].find(e=>e.complete&&e.naturalWidth>0);if(e)e.scrollIntoView({block:'center'});return !!e"),
                              35, "decoded plate crop in renderer")
                    self.current["child_crop_displayed"] = True
            elif (run.get("result") or {}).get("evidence_ids"):
                raise AssertionError("Run declares evidence but the app did not load its metadata")
        self.window.grab().save(str(self.args.out / (self.current["id"] + "-result.png")))
        self.current["outcome"] = "executed" if run["state"] == "succeeded" else "execution_" + run["state"]
        return run

    def cleanup_active(self):
        run = self.state().get("run") or {}
        if run.get("run_id") in self.owned_runs and run.get("state") in ACTIVE:
            self.wait(lambda: not self.state().get("busy"), 60, "cleanup command wait")
            self.client.cancelRun()
            self.wait(lambda: (self.state().get("run") or {}).get("state") in TERMINAL, 150, "owned run cleanup")

    def cleanup_session(self):
        if not self.owned_session:
            return
        self.wait(lambda: not self.state().get("busy"), 60, "stop replay command wait")
        if (self.state().get("session") or {}).get("session_id") != self.owned_session:
            raise AssertionError("Refusing to stop an unowned session")
        self.client.stopSession()
        self.wait(lambda: (self.state().get("session") or {}).get("state") == "stopped", 45, "owned replay session stop")
        self.current["session_stopped"] = True
        self.owned_session = None

    def case(self, name, path, text):
        self.current = {"id": name, "request": text, "input_mode": "video_file", "passed": False}
        self.records.append(self.current)
        try:
            self.reset()
            with self.stage("input"):
                self.choose(path)
            with self.stage("interpretation"):
                if not self.interpret(text):
                    return
            with self.stage("plan"):
                if not self.plan():
                    return
            with self.stage("execution"):
                self.start()
                self.completed()
            self.current["passed"] = (self.current["execution_completed"] and self.current["result_visible"]
                                      and not any(row["scenario"] == name for row in self.error_events))
        except Exception as error:
            self.current.update(outcome="harness_or_runtime_error", exception=type(error).__name__ + ": " + str(error)[:1500], error=self.state().get("error"))
        finally:
            try:
                self.cleanup_active()
            except Exception as error:
                self.current["cleanup_error"] = str(error)[:600]
            self.save("report-in-progress.json", self.report())

    def live(self):
        text = self.args.live_request
        self.current = {"id": "live", "request": text, "input_mode": "wall_clock_video_file_replay", "passed": False}
        self.records.append(self.current)
        try:
            self.reset()
            with self.stage("input"):
                self.client.startSession(json.dumps({"kind": "camera", "source": {"file": str(self.args.people), "loop": True},
                                                    "fps": 5, "buffer_s": 15, "consent": {"capture": True}}))
                self.wait(lambda: not self.state().get("busy"), 45, "file replay session creation")
                session = self.state().get("session")
                if not session:
                    raise AssertionError("File replay session was not created")
                self.owned_session = session["session_id"]
                def active():
                    current = self.state().get("session") or {}
                    if current.get("state") == "active" and current.get("frames", 0) > 1:
                        return True
                    self.client.refreshSession()
                    return False
                self.wait(active, 40, "file replay active frames")
                self.current["session_before"] = self.state()["session"]
                self.client.selectSessionInput()
                self.wait(lambda: (self.state().get("input") or {}).get("session_id") == self.owned_session and not self.state().get("busy"), 30, "live input selection")
            with self.stage("interpretation"):
                if not self.interpret(text):
                    return
            with self.stage("plan"):
                if not self.plan():
                    return
                if "source.session" not in self.current["blocks"]:
                    raise AssertionError("Live request did not compile to source.session")
            with self.stage("execution"):
                self.start()
                self.completed()
            # Replay is still running. A second actual execution tests an active
            # stop, without touching any pre-existing session or run.
            with self.stage("cancel"):
                first_id = self.current["run_id"]
                self.save("live-first-task.json", self.state().get("task"))
                self.save("live-first-plan.json", self.state().get("plan"))
                self.reset()
                self.client.selectSessionInput()
                self.wait(lambda: self.state().get("input") and not self.state().get("busy"), 30, "repeat live input")
                if not self.interpret(text) or not self.plan():
                    raise AssertionError("Repeated live request did not retain its interpretation and readiness")
                self.start()
                second = self.state()["run"]
                if second["run_id"] == first_id:
                    raise AssertionError("Cancel test did not create a new explicit run")
                self.current["cancel_run_id"] = second["run_id"]
                self.owned_runs.add(second["run_id"])
                self.route("activity")
                self.wait(lambda: not self.state().get("busy"), 30)
                self.current["cancel_started_active"] = self.state()["run"]["state"] in ("queued", "running")
                if not self.current["cancel_started_active"]:
                    raise AssertionError("Second live run finished before active cancellation could be tested")
                self.action("cancel-run")
                self.wait(lambda: self.state()["run"]["state"] in TERMINAL, 150, "active cancellation receipt")
                self.current["cancel_state"] = self.state()["run"]["state"]
                self.save("live-cancel-run.json", self.state()["run"])
            self.client.refreshSession()
            self.wait(lambda: not self.state().get("busy"), 30)
            self.current["session_after"] = self.state().get("session")
            self.current["passed"] = (self.current.get("execution_completed") is True and self.current.get("result_visible") is True
                                      and self.current.get("cancel_state") == "cancelled"
                                      and not any(row["scenario"] == "live" for row in self.error_events))
        except Exception as error:
            self.current.update(outcome="harness_or_runtime_error", exception=type(error).__name__ + ": " + str(error)[:1500], error=self.state().get("error"))
        finally:
            try:
                self.cleanup_active()
            except Exception as error:
                self.current["passed"] = False
                self.current["cleanup_error"] = str(error)[:600]
            try:
                self.cleanup_session()
            except Exception as error:
                self.current["passed"] = False
                self.current["session_cleanup_error"] = str(error)[:600]
            self.save("report-in-progress.json", self.report())

    def report(self):
        return {"passed": bool(self.records) and all(row.get("passed") for row in self.records),
                "scope": "Current Qt desktop, real server, real local LLM, supplied video files and file-replayed realtime; no physical camera, screen capture or cloud LLM",
                "accuracy_measured": False, "app_execution": "current source (not a frozen binary)",
                "app_source_head": self.source_head, "seconds": round(time.monotonic() - self.started, 3), "api": self.args.api,
                "scenarios": self.records, "request_log": self.requests,
                "error_events": self.error_events,
                "console_errors": getattr(self.window.page, "console_errors", []), "inline_picker_count": len(self.picked)}

    def run(self):
        try:
            self.wait(lambda: self.loaded, 75, "document load")
            self.wait(lambda: self.js("return !!window.EfantasDesktop?.ready"), 75, "native bridge")
            self.wait(lambda: self.state().get("connection") == "ready", 45, "real server capabilities")
            self.client.watch(True)
            cases = [("dog", self.args.dog, _KO['text_014']),
                     ("yellow-car", self.args.traffic, _KO['text_015']),
                     ("plate-7", self.args.traffic, _KO['text_016']),
                     ("clothing", self.args.people, _KO['text_017'])]
            for name, path, text in cases:
                if not self.args.only or name in self.args.only:
                    self.case(name, path, text)
            if not self.args.only or "live" in self.args.only:
                self.live()
        except Exception as error:
            self.records.append({"id": "startup", "passed": False, "exception": type(error).__name__ + ": " + str(error)[:1500]})
        finally:
            self.timer.stop()
            try:
                self.cleanup_active()
            except Exception as error:
                self.records.append({"id": "final-cleanup", "passed": False, "exception": str(error)[:600]})
            try:
                self.cleanup_session()
            except Exception as error:
                self.records.append({"id": "final-session-cleanup", "passed": False, "exception": str(error)[:600]})
            report = self.report()
            report["passed"] = report["passed"] and not report["console_errors"]
            self.save("report.json", report)
            print(json.dumps({"passed": report["passed"], "scenarios": [{"id": row["id"], "passed": row.get("passed"), "outcome": row.get("outcome"), "exception": row.get("exception")} for row in self.records], "report": str(self.args.out / "report.json")}, ensure_ascii=False), flush=True)
            self.client.close()
            self.window.close()
            self.app.processEvents()
            self.app.quit()
        return 0 if report["passed"] else 1


def main():
    args = arguments()
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    return Journey(args).run()


if __name__ == "__main__":
    raise SystemExit(main())
