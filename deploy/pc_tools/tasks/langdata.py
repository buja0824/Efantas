"""Language data the code reads: word lists, context patterns and the texts that older records
carry live in deploy/pc_tools/tasks/lang/<language>/<name>.json, not in code. The code reads them here and never writes them.

A data file is part of the program, not an option: a missing or broken file raises (it is not replaced by an empty table)."""
import json
from functools import lru_cache
from pathlib import Path

LANG_DIR = Path(__file__).resolve().parent / "lang"


@lru_cache(maxsize=None)
def load(lang: str, name: str):
    """One data file, parsed (cached for the life of the process). Callers must not change what it returns: it is shared."""
    path = LANG_DIR / lang / f"{name}.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:                                # name the file — the parser's own message has no path
        raise RuntimeError(f"language data file {path} is missing or broken: {type(e).__name__}: {e}") from e
