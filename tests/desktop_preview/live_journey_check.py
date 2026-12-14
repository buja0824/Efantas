"""Opt-in live journeys using existing checks through current inline Qt forms.

This adapter changes the check harness in memory, never the server-owned files.
It selects the CC0 reference file and clicks only the test window's confirmations.
The local-model journey changes the server model and restores the given home model.
"""
from __future__ import annotations

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'live_journey_check.json').read_text(encoding='utf-8'))


import argparse
import ast
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[2]

INLINE_ADAPTER = '''
    from PySide6.QtCore import QTimer as AuditTimer
    from PySide6.QtWidgets import QFileDialog as AuditFileDialog, QMessageBox as AuditMessageBox, QLineEdit as AuditLineEdit, QDialogButtonBox as AuditButtons
    audit_seen = set()
    def audit_answer_inline():
        current = locals_window[0] if locals_window else None
        # The source check can replace its window while restoring a previous run.
        try:
            current = window
        except NameError:
            pass
        host = getattr(current, 'inline_host', None)
        if not host or not host.entries:
            audit_seen.clear()
            return
        dialog = host.entries[-1]['dialog']
        if id(dialog) in audit_seen:
            return
        if isinstance(dialog, AuditFileDialog):
            audit_seen.add(id(dialog))
            dialog.setDirectory(str(REF.parent))
            # QFileDialog.selectFile does not reliably update its embedded
            # filename editor after reparenting. Enter the path like a user.
            editor = dialog.findChild(AuditLineEdit, 'fileNameEdit')
            if editor is None:
                raise AssertionError('inline filename editor missing')
            editor.setText(str(REF))
            buttons = dialog.findChild(AuditButtons)
            AuditTimer.singleShot(300, lambda: buttons.button(AuditButtons.StandardButton.Open).click())
        elif isinstance(dialog, AuditMessageBox):
            button = dialog.button(AuditMessageBox.StandardButton.Yes)
            if button is None:
                button = dialog.button(AuditMessageBox.StandardButton.Ok)
            if button is not None:
                audit_seen.add(id(dialog))
                if 'approvals' in audit_context:
                    audit_context['approvals'].append(dialog.text())
                button.click()
    locals_window = []
    audit_context = {}
    audit_timer = AuditTimer()
    audit_timer.timeout.connect(audit_answer_inline)
    audit_timer.start(75)
'''

ADVANCED_JOURNEY = ('''
        choose()
        submit(''' + repr(_KO['text_001']) + ''')
        task = state().get("task") or {}
        conditions = task.get("conditions") or []
        attributes = {c.get("attribute") for c in conditions}
        check(''' + repr('Combined clothing: all four conditions are retained') + ''', {"headwear.type", "headwear.color", "outerwear.color", "outerwear.material"} <= attributes,
              attributes=sorted(attributes), conditions=conditions)
        confirm()
        plan = state().get("plan") or {}
        blocks = [n["block"] for n in plan.get("nodes", [])]
        check(''' + repr('Combined clothing: plan joins attributes of the same person') + ''', "attribute.clip" in blocks and "match.parent" in blocks, blocks=blocks)
        run = run_to_end()
        predicates = [i for i in items(run) if i["kind"] == "predicate"]
        check(''' + repr('Combined clothing: actual CLIP and join complete') + ''', run["state"] == "succeeded" and bool(predicates),
              values=[i["value"] for i in predicates], complete=(run.get("result") or {}).get("complete"))
        results(); back()

        reset(); choose()
        submit(''' + repr(_KO['text_002']) + ''')
        check(''' + repr('Plate digit 7: text condition survives natural language interpretation') + ''', "7" in json.dumps((state().get("task") or {}).get("conditions")))
        confirm()
        blocks = [n["block"] for n in (state().get("plan") or {}).get("nodes", [])]
        check(''' + repr('Plate digit 7: vehicle to plate to OCR plan') + ''', {"detect", "detect.within", "ocr.text", "predicate.text", "match.parent"} <= set(blocks), blocks=blocks)
        run = run_to_end()
        predicates = [i for i in items(run) if i["kind"] == "predicate"]
        check(''' + repr('Plate digit 7: actual OCR completes and unknown values remain') + ''', run["state"] == "succeeded" and bool(predicates) and all(i["value"] in ("true", "false", "unknown") for i in predicates),
              values=[i["value"] for i in predicates])
        results(); back()

        reset(); choose()
        submit(''' + repr(_KO['text_003']) + ''')
        confirm()
        previous = state()["plan"]
        js(''' + repr(("document.querySelectorAll('details').forEach(e=>{if(e.textContent.includes(" + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + '))e.open=true});return true')) + ''')
        wait(lambda: js("return !!document.querySelector('#photo-plan-score')"), 20)
        fill("#photo-plan-score", "0.35")
        action("plan-edit-apply")
        wait(lambda: not state()["busy"] and state()["plan"]["plan_revision"] > previous["plan_revision"], 60)
        edited = state()["plan"]
        check(''' + repr('Plan editing: new revision retains inputs and conditions') + ''', edited["inputs"] == previous["inputs"] and edited["task_id"] == previous["task_id"] and state()["plan_confirmed"] is False,
              revision=edited["plan_revision"])
        check(''' + repr('Plan editing: execution is blocked until reconfirmation') + ''', js("return document.querySelector('[data-photo-action=start-run]').disabled"))
        action("confirm-plan")
        check(''' + repr('Plan editing: explicit reconfirmation') + ''', state()["plan_confirmed"])
        run = run_to_end()
        check(''' + repr('Plan editing: actual execution uses the revised score') + ''', run["state"] == "succeeded" and any(n.get("params", {}).get("score_min") == 0.35 for n in edited["nodes"]))
        results(); back()

        reset(); choose()
        submit(''' + repr(_KO['text_005']) + ''')
        if state().get("task"):
            confirm()
        plan = state().get("plan") or {}
        blocks = [n["block"] for n in plan.get("nodes", [])]
        check(''' + repr('Open vocabulary: OWL detection plan') + ''', "detect.open" in blocks, blocks=blocks, readiness=plan.get("readiness"))
        run = run_to_end()
        check(''' + repr('Open vocabulary: actual OWL execution completes') + ''', run["state"] == "succeeded", summary=(run.get("result") or {}).get("summary"))
        results(); back()

        # Dedicated CC0 reference clip, not a user's video or screen.
        import subprocess
        clip = out / "cc0-cancellation.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-loop", "1", "-i", str(REF), "-t", "30", "-r", "6", "-vf", "scale=1280:-2", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-an", "-y", str(clip)], check=True, timeout=45)
        reset()
        globals()["REF"] = clip
        choose()
        submit(''' + repr(_KO['text_006']) + ''')
        confirm()
        action("start-run")
        wait(lambda: (state().get("run") or {}).get("state") in ("queued", "running", "succeeded", "failed"), 30)
        check(''' + repr('Analysis cancellation: run is active') + ''', state()["run"]["state"] in ("queued", "running"))
        js("location.hash='activity';return true")
        wait(lambda: js("const b=document.querySelector('[data-photo-action=cancel-run]');return !!b&&!b.disabled"), 20)
        action("cancel-run")
        wait(lambda: state()["run"]["state"] in ("cancelled", "failed", "succeeded"), 120)
        check(''' + repr('Analysis cancellation: server completion receipt') + ''', state()["run"]["state"] == "cancelled",
              state=state()["run"]["state"], pending=bool(state().get("pending_command")))
''')

VIDEO_JOURNEY = ('''
        import subprocess
        clip = out / "cc0-appearances.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-loop", "1", "-i", str(REF), "-t", "8", "-r", "6", "-vf", "scale=1280:-2", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-an", "-y", str(clip)], check=True, timeout=45)
        globals()["REF"] = clip
        choose()
        js("document.querySelector('[data-photo-disclosure=request-form]').open=true;return true")
        click('[data-photo-action="form-kind"][data-value="video"]')
        click('[data-photo-action="video-scope"][data-value="appearances"]')
        action("submit-form")
        wait(lambda: state().get("task") and not state()["busy"], 30)
        check(''' + repr('Video file: appearance-count condition') + ''', state()["task"]["action"] == "count" and state()["task"]["aggregate"]["scope"] == "appearances")
        confirm()
        run = run_to_end()
        count = next((i for i in items(run) if i["kind"] == "count"), None)
        check(''' + repr('Video file: actual appearance intervals are counted') + ''', run["state"] == "succeeded" and count is not None, count=count)
        results()
        check(''' + repr('Video file: timeline is displayed') + ''', js("return !!document.querySelector('.pt-timeline svg')"))
        back()
        js("document.querySelector('[data-photo-disclosure=video-capture]').open=true;return true")
        fill("#photo-capture-time", "1.5")
        action("capture-input")
        wait(lambda: (state().get("input") or {}).get("kind") == "image" and not state()["busy"], 30)
        check(''' + repr('Video file: scene image at 1.5 seconds is registered') + ''', state()["input"]["kind"] == "image" and state()["input"]["probe"]["decodable"])
        check(''' + repr('Video file: new scene does not reuse previous task or plan approval') + ''', state().get("task") is None and state().get("plan") is None)
''')

SELECTED_JOURNEY = (VIDEO_JOURNEY[:VIDEO_JOURNEY.index('        js("document.querySelector(\'[data-photo-disclosure=request-form]')]
    + VIDEO_JOURNEY[VIDEO_JOURNEY.index('        js("document.querySelector(\'[data-photo-disclosure=video-capture]'):]
    + ('''
        action("capture-find-all")
        wait(lambda: bool(state().get("task")) and not state()["busy"], 30)
        confirm()
        run = run_to_end()
        check(''' + repr('Selected tracking: actual object detection in the capture') + ''', run["state"] == "succeeded")
        wait(lambda: js("return document.querySelectorAll('[data-photo-action=select-object]').length>0"), 30)
        check(''' + repr('Selected tracking: object selection by number') + ''', js("return document.querySelectorAll('[data-photo-action=select-object]').length>0"))
        action("select-object")
        selection = state()["task_options"].get("selection")
        check(''' + repr('Selected tracking: selection binds to the actual run and object') + ''', bool(selection))
        action("captured-source")
        wait(lambda: state()["input"]["kind"] == "video" and not state()["busy"], 30)
        check(''' + repr('Selected tracking: selection survives returning to the source') + ''', state()["task_options"].get("selection") == selection)
        js("document.querySelector('[data-photo-disclosure=request-form]').open=true;return true")
        click('[data-photo-action="form-kind"][data-value="video"]')
        click('[data-photo-action="form-action"][data-value="track"]')
        action("submit-form")
        wait(lambda: state().get("task") and not state()["busy"], 30)
        check(''' + repr('Selected tracking: tracking task contains the user selection') + ''', state()["task"]["action"] == "track")
        confirm()
        check(''' + repr('Selected tracking: selection block plan') + ''', any(n["block"] == "select.track" for n in state()["plan"]["nodes"]))
        run = run_to_end()
        check(''' + repr('Selected tracking: actual source video tracking completes') + ''', run["state"] == "succeeded", summary=(run.get("result") or {}).get("summary"))
    '''))


def replace_journey_body(source, steps):
    """Locate the real journey by executable structure, never translated comments."""
    tree = ast.parse(source)
    main = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'main')
    candidates = [(node, index) for node in main.body if isinstance(node, ast.Try)
                  for index, statement in enumerate(node.body)
                  if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call)
                  and isinstance(statement.value.func, ast.Name) and statement.value.func.id == 'choose']
    if not candidates:
        raise ValueError('Live journey structure changed: no input selection in main try block')
    block, index = candidates[0]
    if not block.handlers or index < 3:
        raise ValueError('Live journey structure changed: readiness checks or error handler missing')
    lines = source.splitlines(keepends=True)
    start = block.body[index].lineno - 1
    while start and (not lines[start - 1].strip() or lines[start - 1].lstrip().startswith('#')):
        start -= 1
    end = block.handlers[0].lineno - 1
    result = ''.join(lines[:start]) + '\n' + steps.rstrip() + '\n' + ''.join(lines[end:])
    ast.parse(result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--journey', choices=['common', 'local-model', 'advanced', 'cancel', 'video', 'selected'], required=True)
    args, remaining = parser.parse_known_args()
    name = 'app_local_llm_real_check.py' if args.journey == 'local-model' else 'app_real_server_check.py'
    path = ROOT / 'deploy/pc_tools/checks' / name
    source = path.read_text(encoding='utf-8')
    needle = '    app = QApplication([])\n'
    if source.count(needle) != 1:
        raise SystemExit('The live check changed; review the inline adapter before use.')
    source = source.replace(needle, needle + INLINE_ADAPTER, 1)
    if args.journey == 'local-model':
        source = source.replace('    checks, approvals = [], []\n',
                                "    checks, approvals = [], []\n    audit_context['approvals'] = approvals\n")
    # Await actual document load before the check starts querying JavaScript.
    if args.journey != 'local-model':
        source = source.replace('        w.show()\n',
                                "        w._audit_loaded = False\n        w.view.loadFinished.connect(lambda ok: setattr(w, '_audit_loaded', bool(ok)))\n        w.show()\n")
    else:
        source = source.replace('    window.show()\n',
                                "    window._audit_loaded = False\n    window.view.loadFinished.connect(lambda ok: setattr(window, '_audit_loaded', bool(ok)))\n    window.show()\n")
    source = source.replace('        wait(lambda: js("return !!window.EfantasDesktop?.ready"), 60)',
                            '        wait(lambda: window._audit_loaded, 60)\n        wait(lambda: js("return !!window.EfantasDesktop?.ready"), 60)')
    if args.journey in ('advanced', 'cancel', 'video', 'selected'):
        steps = VIDEO_JOURNEY if args.journey == 'video' else SELECTED_JOURNEY if args.journey == 'selected' else ADVANCED_JOURNEY
        if args.journey == 'cancel':
            steps = steps[steps.index('        # Dedicated CC0'):]
        source = replace_journey_body(source, steps)
    source = source.replace('    except AssertionError as e:', '    except Exception as e:')
    sys.argv = [str(path), *remaining]
    namespace = {'__name__': '__main__', '__file__': str(path)}
    exec(compile(source, str(path), 'exec'), namespace)


if __name__ == '__main__':
    main()
