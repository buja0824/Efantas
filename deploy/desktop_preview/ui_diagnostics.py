"""Bounded local lifecycle/role-switch trace; never records prompts or API keys."""
from datetime import datetime, timezone
import json
import math
import os
import time
from pathlib import Path


class UiDiagnostics:
    def __init__(self, directory):
        self.path = Path(directory) / 'ui-events.jsonl'
        self.timer = None

    def record(self, event, **fields):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if self.path.exists() and self.path.stat().st_size >= 256 * 1024:
                self.path.replace(self.path.with_suffix('.previous.jsonl'))
            with self.path.open('a', encoding='utf-8') as stream:
                stream.write(json.dumps({'at': datetime.now(timezone.utc).isoformat(),
                    'pid': os.getpid(), 'event': event, **fields}, ensure_ascii=False) + '\n')
        except OSError:
            # Diagnostics must not prevent the UI from starting or changing layout.
            pass

    def start_monitor(self, window):
        # Poll native state; global Python Qt event filters previously caused crashes.
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication, QWidget
        previous = time.monotonic()
        heartbeat = previous
        last_popup = None
        self.timer = QTimer(window)
        self.timer.setInterval(500)
        def sample():
            nonlocal previous, heartbeat, last_popup
            now = time.monotonic()
            gap = now - previous
            previous = now
            popup = QApplication.activePopupWidget()
            kind = popup.metaObject().className() if popup is not None else None
            if kind != last_popup:
                self.record('native_popup', present=kind is not None, widget_type=kind)
                last_popup = kind
            if gap > 2:
                self.record('ui_loop_gap', seconds=round(gap, 3))
            if now - heartbeat >= 10:
                self.record('ui_heartbeat', popup=kind is not None,
                            mouse_grab=QWidget.mouseGrabber() is not None,
                            keyboard_grab=QWidget.keyboardGrabber() is not None)
                heartbeat = now
        self.timer.timeout.connect(sample)
        self.timer.start()

    def stop_monitor(self):
        if self.timer:
            self.timer.stop()

    def console(self, message):
        if message.startswith('[model-picker] '):
            try:
                data = json.loads(message[len('[model-picker] '):])
                if data.get('phase') in ('open','close','choose'):
                    count = data.get('count',0)
                    self.record('model_picker_' + data['phase'], count=count if type(count) is int and 0 <= count <= 10000 else 0)
            except (ValueError, AttributeError, TypeError):
                pass
            return
        if not message.startswith('[workspace-layout] '):
            return
        try:
            data = json.loads(message[len('[workspace-layout] '):])
            if data.get('phase') not in ('begin', 'end') or data.get('mode') not in ('beginner', 'general', 'developer', 'researcher'):
                return
            fields = {'mode': data['mode']}
            elapsed = data.get('elapsed_ms')
            if type(elapsed) in (int, float) and math.isfinite(elapsed) and 0 <= elapsed <= 60000:
                fields['elapsed_ms'] = round(elapsed, 2)
            self.record('workspace_' + data['phase'], **fields)
        except (ValueError, AttributeError, TypeError):
            pass
