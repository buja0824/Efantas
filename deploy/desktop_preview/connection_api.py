"""Connection descriptions and a separate GET-only health check for the desktop UI."""
import json
from PySide6.QtCore import QObject, Signal, Slot


from importlib.util import module_from_spec as _locale_module, spec_from_file_location as _locale_spec_for
from pathlib import Path as _LocalePath
_locale_spec = _locale_spec_for("efantas_connection_api_locale", _LocalePath(__file__).with_name("app_locale.py"))
_locale = _locale_module(_locale_spec)
_locale_spec.loader.exec_module(_locale)


def _copy(key, fallback, values=None, *, locale=None):
    return _locale.text(key, values, locale=locale, fallback=fallback)

class ConnectionClient(QObject):
    stateChanged = Signal(str)

    def __init__(self, profile, origin, probe, parent=None):
        super().__init__(parent)
        self.profile, self.origin, self.probe = profile, origin, probe
        self.state = 'loading' if origin else 'preview'
        self.message = ''
        self.message_key = None
        self.health_keys = {}
        self.health = None
        self.checked = False
        self.busy = self.closed = False
        # A lambda, not the bound method: wired straight, received(bool, QString, PyObject) becomes a method the page can
        # call, to forge a passed check or crash the app with a wrong argument type. The probe goes with the same window.
        probe.finished.connect(lambda ok, message, value: self.received(ok, message, value))

    def connection(self, raw):
        value = json.loads(raw)
        self.state = value.get('status', value.get('state', 'loading'))
        self.publish()

    def publish(self):
        self.stateChanged.emit(json.dumps({'profile':self.profile, 'origin':self.origin,
            'state':self.state, 'message':self.message, 'message_key':self.message_key, 'health':self.health, 'health_keys':self.health_keys,
            'checked':self.checked, 'busy':self.busy, 'closed':self.closed}, ensure_ascii=False))

    @Slot()
    def refresh(self):
        self.publish()

    @Slot()
    def check(self):
        if self.closed or self.busy or not self.origin:
            return
        self.busy = True
        self.message = _copy('connection.native.dialog.checking', 'Checking the server response…')
        self.message_key = 'connection_view.health_checking'
        self.publish()
        self.probe.start(self.origin)

    def received(self, ok, message, value):
        if self.closed:
            return
        self.busy = False
        self.checked = ok is True
        self.message = message
        # HealthProbe validates the response before emitting its boolean result.
        # Its localized message remains original diagnostic text, never authority.
        self.message_key = ('connection.native.dialog.probe_ok' if ok is True else
                            'connection.native.dialog.probe_failed' if ok is False else None)
        value = value if isinstance(value, dict) else {}
        device = value.get('device') if isinstance(value.get('device'), dict) else {}
        self.health = {'mode':str(value.get('mode',_copy('setup.model.no_info', 'No information')))[:80],
            'device_host':str(device.get('host') or _copy('setup.model.no_info', 'No information'))[:200],
            'last_ok_at':str(device.get('last_ok_at') or _copy('device_operations.no_record', 'No record'))[:100],
            'last_error':str(device.get('last_error') or '')[:300]} if self.checked else None
        self.health_keys = {field:key for field,key,missing in (
            ('mode','connection_view.health_unknown',not value.get('mode')),
            ('device_host','connection_view.health_unknown',not device.get('host')),
            ('last_ok_at','connection_view.health_no_record',not device.get('last_ok_at'))) if self.checked and missing}
        self.publish()

    def lost(self, message):
        self.probe.cancel()
        self.closed, self.busy, self.checked = True, False, False
        self.state, self.message = 'offline', message
        self.message_key = None
        self.publish()

    def close(self):
        self.closed = True
        self.probe.cancel()
