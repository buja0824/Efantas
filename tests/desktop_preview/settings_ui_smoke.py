"""Shared in-app settings replace the former modal settings entry point.

The current smoke retains native zoom/geometry and draft/capability checks and
adds search, scopes, exact menu destinations and role-card acceptance.
"""
from settings_2_ui_smoke import main

if __name__ == '__main__':
    raise SystemExit(main())
