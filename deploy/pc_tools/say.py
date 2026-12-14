#!/usr/bin/env python3
"""One sentence of the server's translation machinery, for the shell scripts.

    python3 deploy/pc_tools/say.py <id> [name=value ...]

Prints sentence <id> of the language files (deploy/pc_tools/i18n/<language>.json) with the values put into its {name}
placeholders, followed by a newline: the same text as i18n.t(id, lang=<the scripts' language>, **values) — EFANTAS_SAY_LANG
(ko or en, which the scripts set), else the system language: Korean for a Korean locale (the first of LC_ALL, LC_MESSAGES
and LANG that is set), English otherwise. The server's own language (i18n.DEFAULT) is not used. An argument is split at its first '=', so a value may contain '='. A value
may have any name, even lang or default (the sentence is built as an i18n.Msg).

Standard library only: the install scripts run it with the system python3 before any virtual environment exists
(tasks/__init__.py imports nothing and tasks/i18n.py uses only the standard library). Bytes pass through unchanged:
each value is taken back as the bytes the shell passed, and the text is written as UTF-8 whatever the locale says.
No bytecode is written, so running it leaves the source tree as it was.

Exit codes: 0 printed · 1 nothing printed (the machinery could not be loaded, or no language file has the id: the
calling script then prints the id and the values as they are) · 2 usage error.
"""
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))


def _shell_text(arg: str) -> str:
    """An argument → the text of the bytes the shell passed (Python decoded them with the locale's encoding)."""
    return os.fsencode(arg).decode("utf-8", "surrogateescape")


def _language() -> str:
    """The scripts' language: EFANTAS_SAY_LANG if it is ko or en, else the system language rule."""
    chosen = os.environ.get("EFANTAS_SAY_LANG")
    if chosen in ("ko", "en"):
        return chosen
    for name in ("LC_ALL", "LC_MESSAGES", "LANG"):
        value = os.environ.get(name)
        if value:                                             # ko, ko_*, ko.*, ko@* or glibc's korean alias — as the scripts' case pattern
            return "ko" if value in ("ko", "korean") or value.startswith(("ko_", "ko.", "ko@", "korean.")) else "en"
    return "en"


def main(argv) -> int:
    if not argv or "=" in argv[0]:
        sys.stderr.write("usage: say.py <id> [name=value ...]\n")
        return 2
    values = {}
    for arg in argv[1:]:
        name, eq, value = arg.partition("=")
        if not eq or not name:
            sys.stderr.write(f"say.py: not name=value: {arg!r}\n")
            return 2
        values[_shell_text(name)] = _shell_text(value)
    try:
        from tasks import i18n
        msg = i18n.Msg(_shell_text(argv[0]))
        msg.params = values                                   # set directly, so no value name is reserved
        if not msg.known():
            sys.stderr.write(f"say.py: no language file has the sentence {msg.id!r}\n")
            return 1
        line = msg.text(_language())
    except Exception as e:                                    # noqa: BLE001 — the calling script prints the id and the values instead
        sys.stderr.write(f"say.py: {type(e).__name__}: {e}\n")
        return 1
    sys.stdout.buffer.write(line.encode("utf-8", "surrogateescape") + b"\n")
    sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
