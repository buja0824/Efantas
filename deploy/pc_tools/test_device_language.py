"""The device language as the PC writes it: install_pc.sh (the PC's own runtime) and provision_jetson.sh (the Jetson) each write one
word to lang/device-language. Their lines are taken from the scripts and run on the folder states of the orchestrator's self-test.

- A file or a FIFO there: the word is written to a file of its own beside it and moved into place, readable by all (0644).
- A read-only lang/ that holds a file: the word is written in place.
- A directory there, a read-only lang/ without a file, with a FIFO or with a read-only file, no lang/: nothing is written and nothing
  waits.
  The install goes on (set -euo pipefail), provisioning stops and says so.

Run: cd deploy/pc_tools && python3 -m unittest test_device_language
"""
import os
import shlex
import signal
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[1]
INSTALL = DEPLOY / "install_pc.sh"
PROVISION = DEPLOY / "pc_tools" / "provision_jetson.sh"
READ_ONLY = os.geteuid() != 0                 # root writes in a read-only folder all the same: those states are left out


def lines(path: Path, first: str, last: str) -> str:
    """The script's lines from the one that starts with `first` through the next one that holds `last`."""
    rows = path.read_text(encoding="utf-8").splitlines()
    start = next(i for i, row in enumerate(rows) if row.strip().startswith(first))
    end = next(i for i in range(start, len(rows)) if last in rows[i])
    return "\n".join(rows[start:end + 1])


def bash(script: str, timeout: float = 10, waited: str = "the write waited (on a FIFO?)"):
    """Runs the script in a session of its own, so a script that waits (a write on a FIFO) is stopped with all it started."""
    p = subprocess.Popen(["bash", "-c", script], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        p.communicate()
        raise AssertionError(f"{waited} and was stopped after {timeout} s")
    return p.returncode, out, err


class Folders:
    """The states of the orchestrator's self-test, each under a folder of its own (its runtime root, with lang/ in it)."""
    WRITTEN = ("with", "fifo") + (("shut_file",) if READ_ONLY else ())
    UNWRITABLE = ("dir", "without") + (("shut", "shut_fifo", "shut_ro_file") if READ_ONLY else ())

    def __init__(self, base: str, other: str):
        self.base = Path(base)
        for case in self.WRITTEN + self.UNWRITABLE:
            (self.root(case) if case == "without" else self.root(case) / "lang").mkdir(parents=True)
        for case in ("fifo", "shut_fifo"):
            if case in self.WRITTEN + self.UNWRITABLE:
                os.mkfifo(self.file(case))
        self.file("with").write_text(other + "\n", encoding="utf-8")
        self.file("dir").mkdir()
        if READ_ONLY:
            self.file("shut_file").write_text(other + "\n", encoding="utf-8")
            self.file("shut_ro_file").write_text(other + "\n", encoding="utf-8")
            self.file("shut_ro_file").chmod(0o444)
        self.shut = [case for case in self.WRITTEN + self.UNWRITABLE if case.startswith("shut")]
        for case in self.shut:
            (self.root(case) / "lang").chmod(0o500)

    def root(self, case: str) -> Path:
        return self.base / case

    def file(self, case: str) -> Path:
        return self.root(case) / "lang" / "device-language"

    def temp_left(self, case: str) -> list:
        lang = self.root(case) / "lang"
        return [f.name for f in lang.iterdir() if f.name.startswith(".device-language")] if lang.is_dir() else []

    def open_up(self):
        for case in self.shut:
            (self.root(case) / "lang").chmod(0o700)


class DeviceLanguageWriters(unittest.TestCase):
    def setUp(self):
        self.install = lines(INSTALL, 'DL="$RUNTIME_DIR/lang/device-language"', "|| true")
        self.provision = lines(PROVISION, 'run "cd $RDIR/lang && "', "device_language_failed")
        for name, text in (("install_pc.sh", self.install), ("provision_jetson.sh", self.provision)):
            self.assertIn("mktemp", text, f"{name}: the lines that write the device language were not found")
            self.assertIn("mv -fT", text, f"{name}: the lines that write the device language were not found")

    def states(self, run, other: str):
        """Runs `run(root, case)` on every state; yields (case, returncode, stdout, stderr, folders) with the folders still there."""
        with tempfile.TemporaryDirectory() as d:
            folders = Folders(d, other)
            try:
                for case in Folders.WRITTEN + Folders.UNWRITABLE:
                    yield (case, *run(folders.root(case)), folders)
            finally:
                folders.open_up()

    def check_written(self, folders, case: str, word: str):
        f = folders.file(case)
        self.assertTrue(f.is_file() and not f.is_symlink(), f"{case}: no regular file was left")
        self.assertEqual(f.read_text(encoding="utf-8"), word + "\n", case)
        if case != "shut_file":
            self.assertEqual(f.stat().st_mode & 0o777, 0o644, f"{case}: not readable by all")
        self.assertEqual(folders.temp_left(case), [], f"{case}: a temp file was left")

    def check_untouched(self, folders, case: str, other: str):
        f = folders.file(case)
        self.assertEqual(folders.temp_left(case), [], f"{case}: a temp file was left")
        if case == "dir":
            self.assertTrue(f.is_dir() and not any(f.iterdir()), "dir: the directory was changed")
        elif case == "shut_fifo":
            self.assertTrue(stat.S_ISFIFO(f.stat().st_mode), "shut_fifo: the FIFO was replaced")
        elif case == "shut":
            self.assertFalse(f.exists(), "shut: a file appeared in a read-only folder")
        elif case == "shut_ro_file":
            self.assertEqual(f.read_text(encoding="utf-8"), other + "\n", "shut_ro_file: the read-only file was changed")
        else:
            self.assertFalse((folders.root(case) / "lang").exists(), "without: lang/ was made")

    def test_install_writes_where_it_can_and_always_goes_on(self):
        for word, other in (("en", "ko"), ("ko", "en")):
            def run(root):
                return bash(f"set -euo pipefail\nRUNTIME_DIR={shlex.quote(str(root))}\nDEVICE_LANG={word}\n{self.install}\necho continued\n")
            for case, code, out, err, folders in self.states(run, other):
                with self.subTest(word=word, case=case):
                    self.assertEqual((code, out, err), (0, "continued\n", ""), f"{case}: the install did not go on quietly")
                    if case in Folders.WRITTEN:
                        self.check_written(folders, case, word)
                    else:
                        self.check_untouched(folders, case, other)

    def test_provisioning_writes_where_it_can_and_stops_where_nothing_can_be_written(self):
        stubs = 'run() { bash -c "$1"; }\nmsg() { echo "MSG $*"; }\n'          # run: the remote shell, here a local one
        for word, other in (("en", "ko"), ("ko", "en")):
            def run(root):
                return bash(f"set -u\n{stubs}RDIR={shlex.quote(str(root))}\nDLANG={word}\n{self.provision}\necho continued\n")
            for case, code, out, err, folders in self.states(run, other):
                with self.subTest(word=word, case=case):
                    if case in Folders.WRITTEN:
                        self.assertEqual((code, out, err), (0, "continued\n", ""), f"{case}: provisioning did not go on quietly")
                        self.check_written(folders, case, word)
                    else:
                        self.assertEqual((code, out), (1, ""), f"{case}: provisioning went on without writing the device language")
                        self.assertIn("MSG provision_jetson.device_language_failed", err, case)
                        self.check_untouched(folders, case, other)


class ProvisioningAsksTheServer(unittest.TestCase):
    """provision_jetson.sh asks the running server for its language. However the answer comes, the question ends within its
    deadline, and the report says where the word came from: the server, this PC's settings, or neither (Korean)."""

    def setUp(self):
        self.block = lines(PROVISION, 'if [ -z "$DLANG" ]; then', 'DFROM=guessed;; esac') + "\nfi\n"

    def ask(self, url: str, stubs: str = ""):
        repo = shlex.quote(str(DEPLOY.parent))
        # Longer than the dripping server's 30 s: without an overall deadline the question ends with the drip, and the test
        # reports that, not the helper's stop.
        return bash(f"set -u\nREPO={repo}\nOPS_URL={shlex.quote(url)}\nDLANG=\nDFROM=chosen\n{stubs}{self.block}echo \"$DLANG $DFROM\"\n",
                    timeout=45, waited="the question to the server had no overall deadline")

    def serve(self, handler):
        import http.server
        import threading
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}"

    def test_the_server_answer_is_taken(self):
        import http.server
        class Answer(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = b'{"data": {"default": "en"}}'
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            def log_message(self, *_):
                pass
        self.assertEqual(self.ask(self.serve(Answer))[:2], (0, "en server\n"))

    def test_a_server_that_answers_a_byte_at_a_time_is_given_up(self):
        import http.server
        import time
        class Drip(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                try:
                    for _ in range(30):                  # each byte inside the 2 s socket timeout, so only a whole deadline ends it
                        self.wfile.write(b" ")
                        self.wfile.flush()
                        time.sleep(1)
                except OSError:
                    pass
            def log_message(self, *_):
                pass
        url = self.serve(Drip)
        started = time.monotonic()
        code, out, _ = self.ask(url)
        self.assertLess(time.monotonic() - started, 9, "the question to the server had no overall deadline")
        self.assertEqual(code, 0)
        self.assertRegex(out, r"^(ko|en) guessed\n$")

    def test_without_python_the_report_does_not_claim_this_pcs_settings(self):
        code, out, _ = self.ask("http://127.0.0.1:9", stubs="python3() { return 127; }\n")
        self.assertEqual((code, out), (0, "ko fallback\n"))


if __name__ == "__main__":
    unittest.main()
