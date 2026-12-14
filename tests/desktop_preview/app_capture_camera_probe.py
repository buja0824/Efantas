"""Explicit local camera preview probe; never send or save captured pixels."""
import argparse
import json
from pathlib import Path
import tempfile
import time

from PySide6.QtWidgets import QApplication
from deploy.desktop_preview.photo_tasks import PhotoTasks


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path)
    parser.add_argument('--seconds', type=float, default=5)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 15:
        parser.error('--seconds must be between 1 and 15')
    app = QApplication.instance() or QApplication([])
    with tempfile.TemporaryDirectory(prefix='efantas-camera-preview-') as tmp:
        client = PhotoTasks(None, tmp)
        capture = client.app_capture
        devices = [row for row in capture.state['sources'] if row['kind'] == 'camera']
        report = {'schema_version': 1, 'camera_count': len(devices), 'source': 'app_pc_camera',
                  'seconds': args.seconds, 'external_transmission': False, 'pixels_saved': False,
                  'environment': 'Qt local preview only', 'preview_received': False}
        if devices:
            capture.selectSource(devices[0]['id'])
            end = time.monotonic() + args.seconds
            while time.monotonic() < end:
                app.processEvents(); time.sleep(.01)
                if capture.state.get('preview'):
                    report['preview_received'] = True
                    report['source_size'] = capture.state.get('preview_size')
            report['status_before_stop'] = capture.state['status']
            report['error_code'] = (capture.state.get('error') or {}).get('code')
        capture.endPreview(); client.close()
        end = time.monotonic() + .2
        while time.monotonic() < end:
            app.processEvents(); time.sleep(.01)
        report['source_released'] = not capture.active and not capture.timer.isActive()
        report['disk_pixel_files'] = len(list(Path(tmp).rglob('*.jpg')))
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(json.dumps(report, ensure_ascii=False))
        return 0 if report['preview_received'] and report['source_released'] else 1


if __name__ == '__main__': raise SystemExit(main())
