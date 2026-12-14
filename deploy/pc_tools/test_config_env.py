#!/usr/bin/env python3
"""Blocking env files (EFANTAS_NO_ENV_FILES=1) — when tests · probes import the server, real env files (user settings folder · source · .env in home) are not read.

  ~/.efantas/venv/bin/python -m unittest test_config_env        (from deploy/pc_tools)

Only fake key files are placed in a temporary HOME and a temporary tree (a copy of config.py) — no real settings folder · key file is opened. No outside connections.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG = HERE.parent / "jetson_active" / "config.py"
PROBE = """
import json, sys
sys.path.insert(0, sys.argv[1])
import config
if len(sys.argv) > 2:
    config.reload_llm(sys.argv[2])
files = [str(p) for p in config.env_files()] if hasattr(config, "env_files") else None   # the old version (the revert check) does not have it
print(json.dumps({"sources": sorted(set(config.ENV_SOURCES.values())), "key": config.EXT_KEY, "files": files}))
"""


class NoEnvFiles(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cfgenv_"))
        self.tree = self.tmp / "tree"
        (self.tree / "deploy" / "jetson_active").mkdir(parents=True)
        shutil.copy(CONFIG, self.tree / "deploy" / "jetson_active" / "config.py")
        shutil.copy(CONFIG.parent / "texts.py", self.tree / "deploy" / "jetson_active" / "texts.py")   # config reads its default site name from the language files
        shutil.copytree(CONFIG.parent / "lang", self.tree / "deploy" / "jetson_active" / "lang")
        self.home = self.tmp / "home"
        files = {self.home / ".config" / "efantas" / "llm.env": "LLM_API_KEY=dummy-user-file",       # user settings folder
                 self.tree / ".env": "OPENAI_API_KEY=dummy-tree-dotenv",                            # source folder (where the workspace .env goes)
                 self.tree / "deploy" / "jetson_active" / ".env": "OPENAPI_KEY=dummy-runner-dotenv",
                 self.home / ".env": "OPENAI_KEY=dummy-home-dotenv",
                 self.home / "projects" / "Efantas" / ".env": "GEMINI_API_KEY=dummy-projects-dotenv",
                 self.tmp / "cfg" / "llm.env": "LLM_API_KEY=dummy-sandbox-cfg",                     # settings folder set by the test
                 self.tmp / "cfg2" / "llm.env": "LLM_API_KEY=dummy-sandbox-cfg2"}
        for p, text in files.items():
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text + "\n", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_probe(self, extra_env: dict, *args) -> dict:
        env = {"PATH": "/usr/bin:/bin", "HOME": str(self.home), "LANG": "C.UTF-8", **extra_env}
        r = subprocess.run([sys.executable, "-B", "-c", PROBE, str(self.tree / "deploy" / "jetson_active"), *args],
                           env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-500:])
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_without_the_flag_every_candidate_is_read(self):
        """Without blocking (the same conditions as production), the five locations are read as now — first confirming that this test's fake files sit where they are actually read"""
        got = self.run_probe({})
        self.assertEqual(got["key"], "dummy-user-file")                                     # the user file comes first
        self.assertEqual(len(got["sources"]), 5, got["sources"])

    def test_the_flag_reads_no_real_file(self):
        got = self.run_probe({"EFANTAS_NO_ENV_FILES": "1"})
        self.assertEqual((got["sources"], got["key"], got["files"]), ([], None, []))

    def test_the_flag_reads_only_the_given_config_folder(self):
        got = self.run_probe({"EFANTAS_NO_ENV_FILES": "1", "EFANTAS_CONFIG_DIR": str(self.tmp / "cfg")})
        self.assertEqual((got["sources"], got["key"]), ([str(self.tmp / "cfg" / "llm.env")], "dummy-sandbox-cfg"))

    def test_a_folder_given_later_is_the_only_file_read(self):
        """If the settings folder is moved later, as the sample-mode server does (reload_llm(config_dir)), only that folder's llm.env is read"""
        got = self.run_probe({"EFANTAS_NO_ENV_FILES": "1"}, str(self.tmp / "cfg2"))
        self.assertEqual((got["sources"], got["key"]), ([str(self.tmp / "cfg2" / "llm.env")], "dummy-sandbox-cfg2"))

    def test_process_environment_still_wins(self):
        got = self.run_probe({"EFANTAS_NO_ENV_FILES": "1", "LLM_API_KEY": "dummy-process-env"})
        self.assertEqual((got["sources"], got["key"]), (["environment"], "dummy-process-env"))


if __name__ == "__main__":
    unittest.main()
