"""Tests for YOLO-style ONNX detection models (onnx_det · the ONNX path of model_library) — without real weights, using small hand-made ONNX files.

  ~/.efantas/venv/bin/python -m unittest tasks.test_onnx_det        (from deploy/pc_tools)

The models built here take an input image but their answer is a fixed constant (the input's mean × 0 is added to keep it connected to the input). So any image gives the same boxes,
and the output forms (raw · with objectness score · already suppressed), mapping coordinates back · suppressing overlapping boxes · rejecting unsupported files can be checked numerically.
"""
from __future__ import annotations
import json as _fx_json
from pathlib import Path as _FxPath
KO = _fx_json.loads((_FxPath(__file__).resolve().parent / "fixtures" / "ko" / (_FxPath(__file__).stem + ".json")).read_text(encoding="utf-8"))   # Korean test inputs

import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
os.environ.setdefault("EFANTAS_LANG", "ko")   # these tests read a Korean server's texts (the server's language is fixed at import), whatever the shell's locale
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent / "jetson_active"))

import numpy as np  # noqa: E402

try:
    import onnx
    import onnxruntime  # noqa: F401
    from onnx import TensorProto, helper, numpy_helper
    HAVE = True
except Exception:                                                       # noqa: BLE001
    HAVE = False

from tasks import model_library as ml  # noqa: E402
from tasks import onnx_det as O  # noqa: E402
from tasks import i18n  # noqa: E402

AGPL_STAMP = "AGPL-3.0 License (https://example.org/license)"



def bound_ack(notice, lang="ko"):
    """Notice → the acknowledgement bound to that notice (the form the app sends — the UTF-8 SHA-256 of the shown text). If the text is a message (Msg), the text rendered in lang"""
    import hashlib
    text = notice["text"]
    shown = text.text(lang) if isinstance(text, i18n.Msg) else str(text)
    return {"version": notice["version"], "target": notice.get("target"), "text_sha256": hashlib.sha256(shown.encode("utf-8")).hexdigest()}


def acked(call, *a, consent=None, **kw):
    """Calls while acknowledging notices — on consent_required, adds the bound acknowledgement of that notice to that field's list and calls again (as the app does). Fails if asked more than four times"""
    consent = dict(consent or {})
    for _ in range(4):
        try:
            return call(*a, consent=consent, **kw)
        except Exception as e:                                              # noqa: BLE001 — anything other than a notice acknowledgement is re-raised as is
            if getattr(e, "code", None) != "consent_required":
                raise
            key = e.details["consent_key"]
            consent[key] = (consent[key] if isinstance(consent.get(key), list) else []) + [bound_ack(e.details["notice"])]
    raise AssertionError("asked for the notice confirmation more than four times")


def make_model(path, out: np.ndarray, hw=(64, 64), names=None, meta=None, elem=None, batch=1, channels=3, dynamic=False,
               extra_inputs=0, extra_nodes=(), opsets=None, functions=False, external=False, sparse=False, meta_list=(), input_name="images"):
    """Writes an ONNX file that outputs the constant out to path. names = class names to write into the file (list), meta = anything else to write."""
    elem = elem or TensorProto.FLOAT
    npdt = np.float16 if elem == TensorProto.FLOAT16 else np.float32
    dims = [batch, channels, ("height" if dynamic else hw[0]), ("width" if dynamic else hw[1])]
    inputs = [helper.make_tensor_value_info(input_name, elem, dims)]
    inputs += [helper.make_tensor_value_info(f"extra{i}", elem, [1]) for i in range(extra_inputs)]
    const = numpy_helper.from_array(np.asarray(out, npdt), name="answer")
    zero = numpy_helper.from_array(np.zeros((), npdt), name="zero")
    nodes = [helper.make_node("ReduceMean", [input_name], ["m"], keepdims=0),
             helper.make_node("Mul", ["m", "zero"], ["z"]),
             helper.make_node("Add", ["answer", "z"], ["output0"]), *extra_nodes]
    g = helper.make_graph(nodes, "g", inputs, [helper.make_tensor_value_info("output0", elem, list(np.asarray(out).shape))], initializer=[const, zero])
    if external:                                                        # a marker telling the runtime to read weights from another file — located outside this folder
        t = g.initializer[0]
        t.ClearField("raw_data")
        t.data_location = TensorProto.EXTERNAL
        for k, v in (("location", "../../../../etc/hostname"), ("offset", "0"), ("length", "8")):
            e = t.external_data.add()
            e.key, e.value = k, v
    if sparse:
        sp = g.sparse_initializer.add()
        sp.values.CopyFrom(numpy_helper.from_array(np.zeros((1,), np.float32), name="sv"))
        sp.indices.CopyFrom(numpy_helper.from_array(np.zeros((1,), np.int64), name="si"))
        sp.dims.extend([4])
    m = helper.make_model(g, opset_imports=opsets or [helper.make_opsetid("", 17)], producer_name="efantas-test")
    m.ir_version = 9
    if functions:
        f = m.functions.add()
        f.name, f.domain = "Fn", "local"
        f.opset_import.add().version = 17
    md = dict(meta or {})
    if names is not None:
        md.setdefault("names", str({i: n for i, n in enumerate(names)}))
    for k, v in [*md.items(), *meta_list]:
        p = m.metadata_props.add()
        p.key, p.value = k, str(v)
    Path(path).write_bytes(m.SerializeToString())
    return str(path)


def raw_out(boxes, nc, channels_first=True, obj=False, rows=8):
    """boxes = [(cx, cy, w, h, class, score)] → raw output (1, 4+nc, rows) or (1, rows, 4+nc). With obj=True, an objectness column (the square root of the score) is added."""
    ch = (5 if obj else 4) + nc
    a = np.zeros((rows, ch), np.float32)
    for i, (cx, cy, w, h, c, s) in enumerate(boxes):
        a[i, :4] = (cx, cy, w, h)
        if obj:
            a[i, 4] = a[i, 5 + c] = np.sqrt(s)
        else:
            a[i, 4 + c] = s
    return (a.T if channels_first else a)[None]


@unittest.skipUnless(HAVE, KO["FileCheck.1"])
class FileCheck(unittest.TestCase):
    """Checks on import — the stage that only parses the file (read_proto) and the stage that runs it once (describe)"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="onnx_det_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def reject(self, code, path, labels=None):
        with self.assertRaises(O.OnnxError) as cm:
            O.describe(str(path), labels)
        self.assertEqual(cm.exception.code, code, cm.exception.message)
        return cm.exception

    def test_three_layouts_and_what_is_read_from_the_file(self):
        names = ["cat", "dog", "bird"]
        for label, out, kind, cf in (("raw", raw_out([(32, 32, 10, 10, 1, 0.9)], 3), "raw", True),
                                     ("raw channels-last", raw_out([(32, 32, 10, 10, 1, 0.9)], 3, channels_first=False), "raw", False),
                                     ("obj", raw_out([(32, 32, 10, 10, 1, 0.9)], 3, channels_first=False, obj=True), "obj", False),
                                     ("e2e", np.array([[[27, 27, 37, 37, 0.9, 1]] + [[0] * 6] * 4], np.float32), "e2e", False)):
            p = make_model(self.tmp / "m.onnx", out, names=names, meta={"license": AGPL_STAMP, "task": "detect", "stride": 32})
            info = O.describe(p)
            self.assertEqual((info["layout"]["kind"], info["layout"]["channels_first"]), (kind, cf), label)
            self.assertEqual((info["names"], info["names_from"], info["imgsz"], info["input"]["dtype"], info["input"]["fixed_size"]),
                             (names, "file", [64, 64], "float32", True), label)
            self.assertEqual(info["meta"]["license"], AGPL_STAMP)
        dyn = make_model(self.tmp / "dyn.onnx", raw_out([(32, 32, 10, 10, 0, 0.9)], 1), names=["x"], dynamic=True, meta={"imgsz": "[96, 128]"})
        self.assertEqual((O.read_proto(Path(dyn))["imgsz"], O.read_proto(Path(dyn))["input"]["fixed_size"]), ([96, 128], False))    # if the size is dynamic, the size written in the file
        half = make_model(self.tmp / "half.onnx", raw_out([(32, 32, 10, 10, 0, 0.9)], 1), names=["x"], elem=TensorProto.FLOAT16)
        self.assertEqual(O.describe(half)["input"]["dtype"], "float16")
        self.assertEqual(O.parse_names("{0: 'a', 1: 'b'}"), ["a", "b"])
        self.assertEqual(O.parse_names("['a', 'b']"), ["a", "b"])
        for bad in ("{0: 'a', 2: 'b'}", "__import__('os').system('true')", "{0: ['a']}", "", "x" * 500000, "{'a': 1}", None):
            self.assertIsNone(O.parse_names(bad), bad)                   # read as literals only — expressions are not executed

    def test_files_that_are_refused(self):
        ok = raw_out([(32, 32, 10, 10, 0, 0.9)], 2)
        n2 = ["a", "b"]
        e = self.reject("onnx_external_data", make_model(self.tmp / "ext.onnx", ok, names=n2, external=True))       # a file that says to read another file
        self.assertIn(KO["FileCheck.test_files_that_are_refused.1"], e.message)
        self.reject("onnx_not_allowed", make_model(self.tmp / "dom.onnx", ok, names=n2, opsets=[helper.make_opsetid("", 17), helper.make_opsetid("com.example", 1)]))
        self.reject("onnx_not_allowed", make_model(self.tmp / "op.onnx", ok, names=n2, extra_nodes=[helper.make_node("Foo", ["z"], ["q"], domain="com.example")]))
        e = self.reject("onnx_not_allowed", make_model(self.tmp / "std.onnx", ok, names=n2, extra_nodes=[helper.make_node("StringNormalizer", ["z"], ["q"])]))
        self.assertEqual(e.details["ops"], ["StringNormalizer"])         # even a standard op is rejected, with its name reported, if it is not on the accepted list
        sub = helper.make_graph([helper.make_node("Identity", ["z"], ["w"])], "sub", [], [helper.make_tensor_value_info("w", TensorProto.FLOAT, [])])
        self.reject("onnx_not_allowed", make_model(self.tmp / "if.onnx", ok, names=n2, extra_nodes=[helper.make_node("Abs", ["z"], ["q"], body=sub)]))   # a graph inside a graph
        self.reject("onnx_not_allowed", make_model(self.tmp / "fn.onnx", ok, names=n2, functions=True))
        self.reject("onnx_not_allowed", make_model(self.tmp / "sp.onnx", ok, names=n2, sparse=True))
        self.reject("format_not_supported", make_model(self.tmp / "in2.onnx", ok, names=n2, extra_inputs=1))
        self.reject("format_not_supported", make_model(self.tmp / "ch1.onnx", ok, names=n2, channels=1))
        self.reject("format_not_supported", make_model(self.tmp / "b4.onnx", ok, names=n2, batch=4))
        self.reject("format_not_supported", make_model(self.tmp / "seg.onnx", ok, names=n2, meta={"task": "segment"}))
        self.reject("format_not_supported", make_model(self.tmp / "big.onnx", ok, names=n2, hw=(4096, 4096)))
        self.reject("format_not_supported", make_model(self.tmp / "logit.onnx", raw_out([(32, 32, 10, 10, 0, 7.5)], 2), names=n2))    # scores outside 0–1
        self.reject("format_not_supported", make_model(self.tmp / "nc.onnx", ok, names=["a", "b", "c", "d", "e"]))            # number of names does not match the output
        self.reject("format_not_supported", make_model(self.tmp / "rank.onnx", np.zeros((1, 6, 4, 4), np.float32), names=n2))  # raw output that cannot be decoded
        self.reject("format_not_supported", make_model(self.tmp / "cls.onnx", np.array([[[1, 1, 9, 9, 0.9, 5]]], np.float32), names=n2))   # class index beyond the number of names
        bad = self.tmp / "cut.onnx"
        bad.write_bytes(Path(make_model(self.tmp / "full.onnx", ok, names=n2)).read_bytes()[:200])
        self.reject("onnx_unreadable", bad)                              # a truncated file
        pt = self.tmp / "model.pt"
        pt.write_bytes(b"not onnx")
        self.reject("format_not_supported", pt)
        self.reject("model_not_found", self.tmp / "none.onnx")
        old = O.MAX_BYTES
        O.MAX_BYTES = 100
        try:
            self.reject("model_too_large", self.tmp / "full.onnx")
        finally:
            O.MAX_BYTES = old

    def test_class_names_missing_from_the_file(self):
        p = make_model(self.tmp / "nn.onnx", raw_out([(32, 32, 10, 10, 0, 0.9)], 3))          # (1, 7, 8) — the shape alone cannot tell 3 classes (raw) from 2 (with objectness)
        e = self.reject("labels_required", p)
        self.assertEqual(e.details["class_count_candidates"], [3, 2, 4])     # along the channel axis (7): 3 · 2; the other orientation (8): 4 · 3
        info = O.describe(p, ["a", "b", "c"])
        self.assertEqual((info["layout"]["kind"], info["names"], info["names_from"]), ("raw", ["a", "b", "c"], "user"))
        self.assertEqual(O.describe(p, ["a", "b"])["layout"]["kind"], "obj")
        self.reject("bad_request", p, ["a", ""])
        self.reject("bad_request", make_model(self.tmp / "nm.onnx", raw_out([(32, 32, 10, 10, 0, 0.9)], 2), names=["a", "b"]), ["x"])    # differs from the number of names in the file

    def test_edge_case_files_are_rejected_or_read_correctly(self):
        """Rejects files with 0–1 coordinates · asks for names (instead of crashing) on a 6-column output without names · reads the orientation correctly with many classes ·
        sees every license field, not only the latter of two · sanitizes text defined by the file"""
        norm = make_model(self.tmp / "norm.onnx", raw_out([(0.5, 0.5, 0.2, 0.1, 0, 0.9), (0.9, 0.9, 0.1, 0.1, 1, 0.8)], 2), names=["a", "b"])
        e = self.reject("format_not_supported", norm)                    # box coordinates in 0–1 — once accepted, it would always 'succeed' with 0 detections
        self.assertIn("0~1", e.message)
        grid = make_model(self.tmp / "grid.onnx", raw_out([(1.5, 1.5, 2, 2, 0, 0.9), (7.5, 7.5, 1, 1, 1, 0.8)], 2), names=["a", "b"])       # grid units not multiplied by the stride (max 7.5 / input 64)
        self.assertIn(KO["FileCheck.test_edge_case_files_are_rejected_or_read_correctly.1"], self.reject("format_not_supported", grid).message)
        e2e = make_model(self.tmp / "e2e.onnx", np.array([[[22, 27, 42, 37, 0.9, 1], [0, 0, 0, 0, 0, 0]]], np.float32))
        self.assertEqual(self.reject("labels_required", e2e).details["output_shape"], [1, 2, 6])     # without names, it asks for names (instead of a TypeError)
        self.assertEqual(O.describe(e2e, ["a", "b"])["layout"]["kind"], "e2e")
        many = make_model(self.tmp / "many.onnx", raw_out([(32, 32, 10, 10, 3, 0.9)], 20, rows=8), names=[f"c{i}" for i in range(20)])   # (1, 24, 8): more channels than positions
        self.assertEqual(O.describe(many)["layout"], {"kind": "raw", "channels_first": True, "rows": 8})
        self.assertEqual(O.layout_of((1, 369, 336), 365, None)["channels_first"], True)
        unit = make_model(self.tmp / "unit.onnx", np.array([[[0.2, 0.3, 0.5, 0.6, 0.9, 1], [0, 0, 0, 0, 0, 0]]], np.float32), names=["a", "b"])
        self.assertIn("0~1", self.reject("format_not_supported", unit).message)                       # also 0–1 coordinates in an already-suppressed output
        self.assertIn("0~1", self.reject("format_not_supported", make_model(self.tmp / "nn.onnx", raw_out([(0.5, 0.5, 0.2, 0.1, 0, 0.9)], 3))).message)   # says so before asking for names
        sq = np.zeros((1, 8, 8), np.float32)                             # channels = positions (4 + 4 classes = 8) — the orientation is chosen as the one whose scores are in 0–1
        sq[0, :4, :] = np.array([[10, 20, 30, 40, 50, 60, 20, 30], [10, 20, 30, 40, 50, 60, 20, 30], [8] * 8, [8] * 8], np.float32)
        sq[0, 4:, :] = 0.1
        self.assertEqual(O.describe(make_model(self.tmp / "sq.onnx", sq, names=list("abcd")))["layout"]["channels_first"], True)
        self.assertEqual(O.describe(make_model(self.tmp / "sqt.onnx", sq.transpose(0, 2, 1), names=list("abcd")))["layout"]["channels_first"], False)
        self.assertEqual(O.parse_names("['cat', 'cat\u200b', '\u200b', 'dog']"), ["cat", "cat#1", "class_2", "dog"])    # separates names that become equal after sanitizing · empty names
        ok = raw_out([(32, 32, 10, 10, 0, 0.9)], 1)
        hid = O.read_proto(Path(make_model(self.tmp / "hid.onnx", ok, names=["x"], meta={"license": "MIT" + " " * 900 + "AGPL-3.0 only"})))
        self.assertEqual((hid["license_full"], hid["license_cut"]), ("MIT AGPL-3.0 only", False))    # a word hidden after a long run of spaces still makes it into the text that is judged
        nine = O.read_proto(Path(make_model(self.tmp / "nine.onnx", ok, names=["x"], meta_list=[("License", f"MIT {i}") for i in range(8)] + [("LICENCE", "AGPL-3.0")])))
        self.assertIn("AGPL-3.0", nine["license_full"])                  # even with a different case · spelling of the field name, even as the ninth field
        huge = O.read_proto(Path(make_model(self.tmp / "huge.onnx", ok, names=["x"], meta={"license": "MIT " + "x" * 50000})))
        self.assertTrue(huge["license_cut"])                             # a notation that could not be read in full — not read as permissive
        two = make_model(self.tmp / "two.onnx", ok, names=["x"], meta={"license": AGPL_STAMP}, meta_list=[("license", "MIT")])
        self.assertEqual(O.read_proto(Path(two))["meta"]["license"], AGPL_STAMP + " | MIT")           # both are shown — the latter does not overwrite the former
        late = make_model(self.tmp / "late.onnx", ok, names=["x"], meta_list=[(f"pad{i}", "v") for i in range(200)] + [("license", "GPL-3.0")])
        self.assertEqual(O.read_proto(Path(late))["meta"]["license"], "GPL-3.0")                      # read wherever it is written
        odd = make_model(self.tmp / "odd.onnx", ok, names=["a\u202eb\u2028c"], input_name="im\u2028ages" + "x" * 5000, meta={"author": "x\x85y\x1b[31m"})
        info = O.check_file(odd)                                         # a name containing line-break characters — the child's result line is not cut
        self.assertEqual((info["names"], len(info["input"]["name"]), info["meta"]["author"]), (["a b c"], 200, "x y [31m"))
        with self.assertRaises(O.OnnxError) as cm:
            O.read_proto(Path(make_model(self.tmp / "dom.onnx", ok, names=["x"], opsets=[helper.make_opsetid("", 17), helper.make_opsetid("evil\u202e" + "D" * 100000, 1)])))
        self.assertLessEqual(len(cm.exception.details["domains"][0]), 80)

    @unittest.skipUnless(os.name == "posix", KO["FileCheck.test_a_tiny_file_cannot_take_all_the_memory_during_the_check.1"])
    def test_a_tiny_file_cannot_take_all_the_memory_during_the_check(self):
        shape = numpy_helper.from_array(np.array([1, 3, 40000, 40000], np.int64), name="big_shape")     # 4.8e9 floats = 19 GB — from a file of a few hundred bytes using only accepted ops
        nodes = [helper.make_node("ConstantOfShape", ["big_shape"], ["big"]), helper.make_node("ReduceMean", ["big"], ["bm"], keepdims=0),
                 helper.make_node("Mul", ["bm", "z"], ["q"])]
        p = make_model(self.tmp / "bomb.onnx", raw_out([(32, 32, 10, 10, 0, 0.9)], 1), names=["x"], extra_nodes=nodes)
        m = onnx.load(p)
        m.graph.initializer.append(shape)
        m.graph.node[2].input[1] = "q"                                   # attached to the answer so the runtime cannot prune it: output0 = answer + q
        Path(p).write_bytes(m.SerializeToString())
        self.assertLess(Path(p).stat().st_size, 2000)
        t0 = time.time()
        with self.assertRaises(O.OnnxError) as cm:
            O.check_file(p)
        self.assertIn(cm.exception.code, ("onnx_run_failed", "onnx_check_failed"))
        self.assertLess(time.time() - t0, 60)

    def test_first_open_runs_in_a_child_process(self):
        p = make_model(self.tmp / "ok.onnx", raw_out([(32, 32, 10, 10, 0, 0.9)], 1), names=["x"])
        self.assertEqual(O.check_file(p)["layout"]["kind"], "raw")
        with self.assertRaises(O.OnnxError) as cm:
            O.check_file(make_model(self.tmp / "ext.onnx", raw_out([(32, 32, 10, 10, 0, 0.9)], 1), names=["x"], external=True))
        self.assertEqual(cm.exception.code, "onnx_external_data")        # the rejection reason from the child comes through as is
        old = O.sys.executable
        O.sys.executable = shutil.which("false") or "/bin/false"         # the checking process died without a result — not accepted
        try:
            with self.assertRaises(O.OnnxError) as cm:
                O.check_file(p)
            self.assertEqual(cm.exception.code, "onnx_check_failed")
        finally:
            O.sys.executable = old


@unittest.skipUnless(HAVE, KO["Decode.1"])
class Decode(unittest.TestCase):
    """Running: resize keeping the aspect ratio → decode the output → suppress overlapping boxes → back to the original image's coordinates"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="onnx_det_"))
        self.img = np.full((64, 128, 3), 90, np.uint8)                   # width 128 · height 64 → into a 64×64 input at 0.5×, padding 16 pixels at top and bottom

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def det(self, out, names, **kw):
        p = make_model(self.tmp / f"m{time.time_ns()}.onnx", out, names=names, **kw)
        return O.Detector(p, O.describe(p), ("CPUExecutionProvider",))

    def test_boxes_come_back_in_the_original_picture(self):
        # box inside the input (64×64): center (32, 32) · width 20 · height 10 → in the original image x 44–84 · y 22–42
        want = [44, 22, 84, 42]
        for label, out in (("raw", raw_out([(32, 32, 20, 10, 1, 0.9)], 2)), ("raw channels-last", raw_out([(32, 32, 20, 10, 1, 0.9)], 2, channels_first=False)),
                           ("obj", raw_out([(32, 32, 20, 10, 1, 0.81)], 2, channels_first=False, obj=True)),
                           ("e2e", np.array([[[22, 27, 42, 37, 0.9, 1], [0, 0, 0, 0, 0, 0]]], np.float32))):
            got = self.det(out, ["a", "b"]).detect(self.img, 0.25)
            self.assertEqual([(c, b) for _, c, b in got], [(1, want)], label)
            self.assertAlmostEqual(got[0][0], 0.81 if label == "obj" else 0.9, places=3, msg=label)
        half = self.det(raw_out([(32, 32, 20, 10, 0, 0.9)], 1), ["a"], elem=TensorProto.FLOAT16).detect(self.img, 0.25)
        self.assertEqual(half[0][2], want)                               # half-precision input · output
        self.assertEqual(self.det(raw_out([(32, 32, 20, 10, 0, 0.2)], 1), ["a"]).detect(self.img, 0.25), [])      # below the threshold
        edge = self.det(raw_out([(2, 32, 20, 10, 0, 0.9)], 1), ["a"]).detect(self.img, 0.25)                         # the part outside the image is clipped
        self.assertEqual(edge[0][2][0], 0)

    def test_non_square_input_dynamic_size_and_the_cut_after_clipping(self):
        img = np.full((64, 64, 3), 90, np.uint8)                         # 64×64 image → input of height 48 · width 64: 0.75×, padding 8 pixels left and right
        wide = self.det(raw_out([(32, 24, 12, 12, 0, 0.9)], 1), ["a"], hw=(48, 64))
        self.assertEqual((wide.h, wide.w), (48, 64))
        self.assertEqual(wide.detect(img, 0.25)[0][2], [24, 24, 40, 40])
        p = make_model(self.tmp / "dyn.onnx", raw_out([(32, 32, 20, 10, 0, 0.9)], 1), names=["a"], dynamic=True, meta={"imgsz": "[64, 64]"})
        dyn = O.Detector(p, O.describe(p), ("CPUExecutionProvider",))    # a file with a dynamic input size — run at the size written in the file
        self.assertEqual(dyn.detect(self.img, 0.25)[0][2], [44, 22, 84, 42])
        old = O.MAX_DET
        O.MAX_DET = 2                                                    # the highest-scoring box lies in the padding (outside the image) — 2 are picked after dropping it
        try:
            got = self.det(raw_out([(32, 5, 10, 6, 0, 0.95), (20, 32, 8, 8, 0, 0.9), (44, 32, 8, 8, 0, 0.8)], 1), ["a"]).detect(self.img, 0.25)
        finally:
            O.MAX_DET = old
        self.assertEqual([round(s, 2) for s, _, _ in got], [0.9, 0.8])

    def test_overlapping_boxes_of_one_class_are_merged_and_other_classes_kept(self):
        d = self.det(raw_out([(32, 32, 20, 10, 0, 0.9), (33, 32, 20, 10, 0, 0.8), (32, 32, 20, 10, 1, 0.7), (10, 40, 6, 6, 0, 0.6)], 2), ["a", "b"])
        got = d.detect(self.img, 0.25)
        self.assertEqual([(c, round(s, 2)) for s, c, _ in got], [(0, 0.9), (1, 0.7), (0, 0.6)])       # only the overlapping 0.8 of the same class is removed
        boxes = np.array([[0, 0, 10, 10], [1, 1, 11, 11], [20, 20, 30, 30]], np.float32)
        self.assertEqual(O.nms(boxes, np.array([0.5, 0.9, 0.7], np.float32)), [1, 2])
        self.assertEqual(O.nms(np.zeros((0, 4), np.float32), np.zeros((0,), np.float32)), [])
        rows = np.array([[1, 1, 9, 9, 0.9, 0], [1, 1, 9, 9, float("nan"), 0], [1, 1, 9, 9, 0.9, 0.5], [1, 1, 9, 9, 0.9, 3]], np.float32)
        b, s, c = O.decode(rows[None], {"kind": "e2e", "channels_first": False}, 1, 0.25)
        self.assertEqual((len(b), c.tolist()), (1, [0]))                 # rows with non-numbers · non-integer class indices · class indices out of range are dropped
        two = self.det(np.array([[[22, 27, 42, 37, 0.9, 1], [0, 0, 0, 0, 0, 0]]], np.float32), ["a", "b"])           # two classes · 6 columns: the sixth column is integers only → an already-suppressed output
        self.assertEqual(two.lay["kind"], "e2e")
        raw2 = self.det(raw_out([(32, 32, 20, 10, 1, 0.9)], 2, channels_first=False), ["a", "b"])                    # same shape but the sixth column is a score → before suppression
        self.assertEqual(raw2.lay["kind"], "raw")

    def test_layout_is_decided_from_shape_and_class_count(self):
        L = O.layout_of
        self.assertEqual(L((1, 84, 8400), 80, None)["kind"], "raw")
        self.assertEqual(L((1, 25200, 85), 80, None)["kind"], "obj")
        self.assertEqual(L((1, 300, 6), 80, None)["kind"], "e2e")
        self.assertEqual(L((1, 6, 8400), 2, None), {"kind": "raw", "channels_first": True, "rows": 8400})
        self.assertEqual(L((1, 300, 6), 2, False)["kind"], "raw")        # if the file says 'before suppression', follow it (a raw output with 2 classes also has 6 columns)
        for shape, nc in (((1, 84), 80), ((2, 84, 8400), 80), ((1, 84, 8400), 3), ((1, 0, 6), 1)):
            with self.assertRaises(O.OnnxError):
                L(shape, nc, None)


class Library(unittest.TestCase):
    """The model library's ONNX path: picking candidates · license notice · class mapping · storing · deleting"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="onnx_lib_"))
        self.old = os.environ.get("EFANTAS_EXTRA_MODELS")
        os.environ["EFANTAS_EXTRA_MODELS"] = str(self.tmp / "models" / "extra.json")

    def tearDown(self):
        if self.old is None:
            os.environ.pop("EFANTAS_EXTRA_MODELS", None)
        else:
            os.environ["EFANTAS_EXTRA_MODELS"] = self.old
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_which_file_of_a_repository(self):
        P = ml.pick_onnx
        self.assertEqual(P({"best.onnx": 10, "best.pt": 9})[0], "best.onnx")
        self.assertEqual(P({"best.onnx": 10, "runs/x/weights/best.onnx": 10})[0], "best.onnx")            # the top-level one
        self.assertEqual(P({"onnx/model.onnx": 10, "onnx/model_fp16.onnx": 5, "onnx/model_quantized.onnx": 3, "onnx/model_int8.onnx": 3})[0], "onnx/model.onnx")
        self.assertIsNone(P({"a/yolo-n.onnx": 10, "a/yolo-s.onnx": 20})[0])                                # cannot pick — the user picks
        self.assertEqual(P({"a/yolo-n.onnx": 10, "a/yolo-s.onnx": 20}, "a/yolo-s.onnx")[0], "a/yolo-s.onnx")
        self.assertIsNone(P({"a.onnx": 10}, "../a.onnx")[0])
        self.assertEqual(P({"../out.onnx": 10, "/abs.onnx": 10, "a/../b.onnx": 10, "a\\b.onnx": 10, "ok.onnx": 10}), ("ok.onnx", ["ok.onnx"]))    # names that escape the repository are not candidates
        self.assertEqual(P({"huge.onnx": 5 << 30, "ok.onnx": 10})[0], "ok.onnx")                           # files over the size limit are not candidates
        self.assertEqual(P({"m_fp16.onnx": 10})[0], "m_fp16.onnx")                                         # if only a reduced version exists, that one

    def test_license_notice_is_needed_for_copyleft_or_unknown(self):
        N = ml.license_notice
        self.assertIsNone(N("apache-2.0"))
        self.assertIsNone(N("mit", "MIT License"))
        for tag, stamp, kind in (("agpl-3.0", None, "copyleft"), ("gpl-3.0", None, "copyleft"), (None, None, "unclear"), ("other", None, "unclear"),
                                 ("apache-2.0", AGPL_STAMP, "copyleft"), (None, "GNU General Public License v3", "copyleft"), ("cc-by-nc-4.0", None, "unclear"),
                                 ("mit", "CC-BY-NC-4.0", "unclear"), ("mit", "GNU Public License v3", "copyleft"), (None, "NOT MIT", "unclear")):
            n = N(tag, stamp)
            self.assertEqual((n["version"], n["kind"], n["consent_key"]), (ml.NOTICE_VERSION, kind, f"license_notice_{kind}"), (tag, stamp))
            self.assertIn(KO["Library.test_license_notice_is_needed_for_copyleft_or_unknown.1"], i18n.source_text(n["text"]))      # the notice text is a message (Msg) — rendered in the requested language in the response
            self.assertIn(KO["Library.test_license_notice_is_needed_for_copyleft_or_unknown.2"], i18n.source_text(n["text"]))
        self.assertIsNone(N("mit", "Apache-2.0"))
        self.assertIsNone(N(None, "MIT License (https://opensource.org/licenses/MIT)"))
        self.assertIn("apache-2.0", i18n.source_text(N("apache-2.0", AGPL_STAMP)["text"]))           # shows both the notation in the repository and the notation inside the file
        self.assertIn("AGPL-3.0 License", i18n.source_text(N("apache-2.0", AGPL_STAMP)["text"]))
        self.assertEqual([ml.stamp_tag(s) for s in (AGPL_STAMP, "GPL-3.0", "LGPL v3", "Apache License 2.0", "MIT", "BSD 3-Clause", "", "weird", "permit")],
                         ["agpl-3.0", "gpl-3.0", "lgpl-3.0", "apache-2.0", "mit", "bsd-3-clause", None, None, None])
        # a permissive license only when the whole phrase is that name — containing the word is not read as permissive (e.g. 'NOT MIT' is not mit)
        for s in ("CC BY-NC-SA 4.0 (non-commercial). NOT MIT. https://x.y", "Research only, non-commercial. Not Apache licensed.", "CC-BY-NC-4.0", "MIT-like", "see LICENSE (MIT?)"):
            self.assertIsNone(ml.stamp_tag(s), s)
        self.assertEqual([ml.stamp_tag(s) for s in ("AGPL-3.0 | MIT", "not MIT; AGPL", "GNU Affero", "AGPLv3", "GNU Public License v3")], ["agpl-3.0"] * 4 + ["gpl-3.0"])
        # also: a URL after a permissive name points to other terms · the tag 'gpl' is recognized · full-width characters · dotted initials · GPL 2 is not read as 3
        self.assertIsNone(ml.stamp_tag("MIT https://creativecommons.org/licenses/by-nc/4.0/"))
        self.assertIsNone(ml.stamp_tag("MIT License (https://example.org/my-terms)"))
        self.assertEqual(ml.stamp_tag("Apache-2.0 (https://www.apache.org/licenses/LICENSE-2.0)"), "apache-2.0")
        self.assertEqual([ml.stamp_tag(s) for s in ("A.G.P.L. v3", "ＡＧＰＬ-3.0", KO["Library.test_license_notice_is_needed_for_copyleft_or_unknown.3"], "GPL-2.0", "GPL-2.0-only", "gpl", "LGPL-2.1", "lgpl", "GPL v3")],
                         ["agpl-3.0", "agpl-3.0", "gpl-3.0", "gpl-2.0", "gpl-2.0", "gpl-3.0", "lgpl-2.1", "lgpl-3.0", "gpl-3.0"])
        for s in ("MIT OR GPL-3.0", "MIT AND CC-BY-NC-4.0", "MIT license with Commons Clause", "BSD-4-Clause", "Apache 1.1", "MIT-0", "Unlicense", "BSD 3-Clause Clear"):
            self.assertNotIn(ml.effective_license(None, s)[1], (None,), s)                    # asks unless it is clearly permissive
        E = ml.effective_license
        self.assertEqual([E("gpl", None), E("GPL-3.0-only", None), E(" agpl-3.0 ", None), E("lgpl-2.1", None), E(5, None), E("mit", "MIT", cut=True), E(None, "MIT", cut=True)],
                         [("gpl-3.0", "copyleft"), ("gpl-3.0", "copyleft"), ("agpl-3.0", "copyleft"), ("lgpl-2.1", "copyleft"), (None, "unclear"), (None, "unclear"), (None, "unclear")])
        self.assertTrue(ml._is_uri("https://example.org/license"))
        for bad in ("https://x.y/%zz", "https://x.y:٣٤/", "https://x.y/#a#b", "https://[x", KO["Library.test_license_notice_is_needed_for_copyleft_or_unknown.4"], "ftp://x.y/z", "https://ex" + "a" * 400):
            self.assertFalse(ml._is_uri(bad), bad)
        self.assertEqual([E("apache-2.0", AGPL_STAMP), E("mit", "CC-BY-NC-4.0"), E(None, "MIT"), E(None, None), E("mit", None), E("other", None)],
                         [("agpl-3.0", "copyleft"), (None, "unclear"), ("mit", None), (None, "unclear"), ("mit", None), ("other", "unclear")])
        h = ml.export_hint(["weights/best.pt"], "ultralytics")
        self.assertIn("model=best.pt format=onnx", h["example"])
        self.assertIn(KO["Library.test_license_notice_is_needed_for_copyleft_or_unknown.5"], h["caution"])
        self.assertNotIn("example", ml.export_hint(["x.pt"], None))                   # no unsuitable command is shown for a .pt from another tool
        self.assertNotIn(";", ml.export_hint(["a; rm -rf x.pt"], "ultralytics")["example"])

    @unittest.skipUnless(HAVE, KO["Library.test_a_server_file_notice_says_there_is_no_repository.1"])
    def test_a_server_file_notice_says_there_is_no_repository(self):
        """A file on the server PC has no repository — the notice says 'no repository' and the notation inside the file (or none), not 'no license stated in the repository'. The repository-side notice is unchanged"""
        bare = make_model(self.tmp / "bare.onnx", raw_out([(32, 32, 20, 10, 0, 0.9)], 1), names=["pothole"])
        stamped = make_model(self.tmp / "stamped.onnx", raw_out([(32, 32, 20, 10, 0, 0.9)], 1), names=["pothole"], meta={"license": AGPL_STAMP})
        got = {}
        for name, src in (("bare", bare), ("stamped", stamped)):
            with self.assertRaises(ml.LibraryError) as cm:
                ml.install_file(src, "pothole")
            text = cm.exception.details["notice"]["text"]
            got[name] = (i18n.source_text(text), text.text("en"))
        self.assertTrue(got["bare"][0].startswith(KO["Library.test_a_server_file_notice_says_there_is_no_repository.2"]), got["bare"][0])
        self.assertTrue(got["bare"][1].startswith("License of this model: no repository (a file on the server PC), no license written in the file. "), got["bare"][1])
        self.assertTrue(got["stamped"][0].startswith(f"{KO['Library.test_a_server_file_notice_says_there_is_no_repository.3']}{AGPL_STAMP}'. "), got["stamped"][0])
        self.assertFalse(any(KO["Library.test_a_server_file_notice_says_there_is_no_repository.4"] in ko or "stated in the repository" in en for ko, en in got.values()))
        self.assertTrue(i18n.source_text(ml.license_notice(None)["text"]).startswith(KO["Library.test_a_server_file_notice_says_there_is_no_repository.5"]))   # models from a repository are unchanged

    @unittest.skipUnless(HAVE, KO["Library.test_onnx_rows_say_which_device_they_are_expected_to_run_on.1"])
    def test_onnx_rows_say_which_device_they_are_expected_to_run_on(self):
        """Registered ONNX rows carry the expected execution device (execution) — only this PC's list of onnxruntime execution providers is consulted (the model is not loaded). So the app does not hard-code 'on CPU' in Korean"""
        import onnxruntime as ort
        from tasks import onnx_det
        src = make_model(self.tmp / "dev.onnx", raw_out([(32, 32, 20, 10, 0, 0.9)], 1), names=["pothole"])
        acked(ml.install_file, src, "pothole")
        old = ort.get_available_providers, ort.InferenceSession
        try:
            ort.InferenceSession = lambda *a, **k: self.fail("read the model to see the expected device")
            for have, want in ((["CUDAExecutionProvider", "CPUExecutionProvider"], {"device": "cuda", "provider": "CUDAExecutionProvider", "basis": "expected"}),
                               (["AzureExecutionProvider", "CPUExecutionProvider"], {"device": "cpu", "provider": "CPUExecutionProvider", "basis": "expected"})):
                ort.get_available_providers = lambda have=have: list(have)
                onnx_det.execution.cache_clear()
                self.assertEqual([r.get("execution") for r in ml.installed()], [want])
        finally:
            ort.get_available_providers, ort.InferenceSession = old
            onnx_det.execution.cache_clear()

    @unittest.skipUnless(HAVE, KO["Library.test_license_consent_can_be_bound_to_the_notice_it_answers.1"])
    def test_license_consent_can_be_bound_to_the_notice_it_answers(self):
        """Binds a notice acknowledgement to the revision · target (file) · SHA-256 of the shown text — only a matching acknowledgement is accepted, and the matched language · fingerprint · target are recorded. It does not match another file · revision · text.
        The old-form true is not accepted."""
        import hashlib
        src = make_model(self.tmp / "bind.onnx", raw_out([(32, 32, 20, 10, 0, 0.9)], 1), names=["pothole"])
        with self.assertRaises(ml.LibraryError) as cm:
            ml.install_file(src, "pothole")
        notice = cm.exception.details["notice"]
        sha = hashlib.sha256(Path(src).read_bytes()).hexdigest()
        self.assertEqual((notice["version"], notice["target"]), (ml.NOTICE_VERSION, {"sha256": sha}))
        dig = lambda lg: hashlib.sha256(notice["text"].text(lg).encode("utf-8")).hexdigest()       # noqa: E731
        ack = lambda **kw: {"license_notice_unclear": {"version": notice["version"], "target": notice["target"], "text_sha256": dig("ko"), **kw}}   # noqa: E731
        for bad in (ack(version="2000-01-01"), ack(target={"sha256": "0" * 64}), ack(text_sha256="0" * 64), ack(text_sha256="x"),
                    {"license_notice_unclear": "yes"}, {"license_notice_copyleft": ack()["license_notice_unclear"]}):
            with self.assertRaises(ml.LibraryError) as cm:
                ml.install_file(src, "pothole", consent=bad)
            self.assertEqual(cm.exception.code, "consent_required", bad)
        self.assertEqual(ml.installed(), [])
        d = ml.install_file(src, "pothole", consent=ack(text_sha256=dig("en").upper(), lang="ja"))   # on a Japanese screen this notice is still English text — the language that produced the text is recorded
        got = next(r for r in ml._load() if r["card_id"] == d["card_id"])["license_ack"]
        self.assertEqual({k: got.get(k) for k in ("version", "kind", "bound", "lang", "text_sha256", "target", "file_sha256")},
                         {"version": ml.NOTICE_VERSION, "kind": "unclear", "bound": True, "lang": "en", "text_sha256": dig("en"), "target": {"sha256": sha}, "file_sha256": sha})
        ml.remove(d["card_id"])
        d = ml.install_file(src, "pothole", consent=ack())                                       # the text as shown in Korean
        self.assertEqual(next(r for r in ml._load() if r["card_id"] == d["card_id"])["license_ack"]["lang"], "ko")
        ml.remove(d["card_id"])
        for legacy in (True, [True], "true", 1):                                                  # the old form is not accepted
            with self.assertRaises(ml.LibraryError) as cm:
                ml.install_file(src, "pothole", consent={"license_notice_unclear": legacy})
            self.assertEqual(cm.exception.code, "consent_required", legacy)
        self.assertEqual(ml.installed(), [])
        self.assertEqual([ml._ack(notice, {"license_notice_unclear": v}) for v in ([True], [1], [], [[ack()["license_notice_unclear"]]])], [None] * 4)   # true · 1 · nested lists inside the list are not acknowledgements
        many = [{"version": "x"}] * 20 + [ack()["license_notice_unclear"]]                       # finds the matching one even in a long list (no truncation)
        self.assertEqual(ml._ack(notice, {"license_notice_unclear": many})["bound"], True)
        from tasks.service import TaskService
        caps = TaskService(root=self.tmp / "svc", server_instance_id="srv_test").capabilities()["model_library"]["license_notice"]
        self.assertEqual((caps["version"], caps["ack"]), (ml.NOTICE_VERSION, {"fields": ["version", "target", "text_sha256"], "forms": ["object", "list"]}))
        other = make_model(self.tmp / "bind2.onnx", raw_out([(32, 32, 20, 10, 0, 0.9)], 2), names=["pothole", "crack"])
        with self.assertRaises(ml.LibraryError) as cm:                                           # the previous file's acknowledgement does not match another file
            ml.install_file(other, "pothole", consent=ack())
        self.assertEqual((cm.exception.code, cm.exception.details["notice"]["target"]), ("consent_required", {"sha256": hashlib.sha256(Path(other).read_bytes()).hexdigest()}))

    @unittest.skipUnless(HAVE, KO["Library.test_local_file_is_checked_noticed_mapped_stored_and_removed.1"])
    def test_local_file_is_checked_noticed_mapped_stored_and_removed(self):
        src = make_model(self.tmp / "my model.onnx", raw_out([(32, 32, 20, 10, 0, 0.9)], 2), names=["License_Plate", "Hardhat"], meta={"license": AGPL_STAMP})
        for bad, code in (("rel/x.onnx", "bad_path"), (str(self.tmp / "none.onnx"), "model_not_found")):
            with self.assertRaises(ml.LibraryError) as cm:
                ml.install_file(bad, "license plate")
            self.assertEqual(cm.exception.code, code)
        with self.assertRaises(ml.LibraryError) as cm:
            ml.install_file(src, "license plate")                        # AGPL notation inside the file — the notice must be acknowledged
        self.assertEqual((cm.exception.code, cm.exception.status), ("consent_required", 400))
        self.assertEqual(cm.exception.details["notice"]["file_license"], AGPL_STAMP)
        self.assertEqual(cm.exception.details["labels"], ["License_Plate", "Hardhat"])
        self.assertEqual(ml.installed(), [])                             # nothing is registered · stored before acknowledgement
        self.assertEqual(list(ml.onnx_dir().glob("*")), [])              # the copy taken for checking does not remain either
        notice = cm.exception.details["notice"]
        with self.assertRaises(ml.LibraryError) as cm:
            ml.install_file(src, "license plate", consent={"license_notice_unclear": bound_ack(notice), "license_notice": True})     # an acknowledgement given to another notice does not stand in for this one
        self.assertEqual((cm.exception.code, cm.exception.details["consent_key"]), ("consent_required", "license_notice_copyleft"))
        d = ml.install_file(src, "license plate", consent={"license_notice_copyleft": bound_ack(notice)})
        self.assertEqual((d["source"], d["runtime"], d["name"], d["license"], d["classes"], d["label_map"], d["score_min"]),
                         ("file", "onnxruntime", "my model.onnx", "agpl-3.0", ["hardhat", "license plate"], {"License_Plate": "license plate", "Hardhat": "hardhat"}, ml.ONNX_SCORE_MIN))
        self.assertTrue(d["card_id"].startswith("file:") and d["weights_cached"])
        self.assertEqual((d["license_ack"]["version"], d["license_ack"]["kind"]), (ml.NOTICE_VERSION, "copyleft"))
        le = d["license_entry"]
        self.assertEqual((le["license"], le["commercial_use"], le["evidence"][0]["url"]), ("agpl-3.0", "conditional", "https://example.org/license"))
        rec = ml._load()[0]
        st = ml.status(rec)
        self.assertEqual(Path(st["weights_path"]).name, rec["sha256"] + ".onnx")
        self.assertEqual(ml.model_ref(rec), {"card_id": d["card_id"], "revision": ml.onnx_revision(rec), "runtime": "onnxruntime", "artifact_sha256": rec["sha256"]})
        self.assertTrue(ml.onnx_revision(rec).startswith(rec["sha256"][:12] + "."))
        self.assertNotEqual(ml.onnx_revision(rec), ml.onnx_revision({**rec, "label_map": {"Hardhat": "license plate"}}))     # a changed class mapping changes the revision too
        self.assertEqual(ml.for_concept("Hardhats")["card_id"], d["card_id"])
        Path(src).write_bytes(b"changed after registration")             # even if the original changes or disappears, what was registered (the checked copy) stays
        self.assertTrue(ml.status(rec)["weights_cached"])
        from tasks import contract
        self.assertEqual(contract.sha256_file(st["weights_path"]), rec["sha256"])
        for bad in ({"label_map": ["License_Plate"]}, {"label_map": {"License_Plate": 3}}, {"score_min": "high"}, {"score_min": 1.5}, {"score_min": True}):
            with self.assertRaises(ml.LibraryError) as cm:
                ml.install_file(st["weights_path"], "license plate", consent={"license_notice_copyleft": bound_ack(notice)}, **bad)
            self.assertIn(cm.exception.code, ("bad_label_map", "bad_request"), bad)
        Path(st["weights_path"]).write_bytes(b"x")                       # if the stored file changes (different size), it counts as not ready
        self.assertFalse(ml.status(rec)["weights_cached"])
        self.assertEqual(ml.remove(d["card_id"]), {"removed": d["card_id"]})
        self.assertEqual(list(ml.onnx_dir().glob("*.onnx")), [])

    @unittest.skipUnless(HAVE, KO["Library.test_nothing_is_left_behind_and_a_broken_registry_does_not_crash.1"])
    def test_nothing_is_left_behind_and_a_broken_registry_does_not_crash(self):
        a = make_model(self.tmp / "a.onnx", raw_out([(32, 32, 20, 10, 0, 0.9)], 2), names=["widget", "gadget"])
        d = acked(ml.install_file, a, "widget", label_map={"widget": "widget"})
        self.assertNotIn("replaced", d)
        self.assertIn("sha256", d)
        d2 = acked(ml.install_file, a, "gadget", label_map={"gadget": "gadget"})        # the same file with another mapping — the record is replaced. Names that went away are reported
        self.assertEqual((d2["card_id"], d2["classes"], d2["replaced"]), (d["card_id"], ["gadget"], {"classes_removed": ["widget"]}))
        self.assertIsNone(ml.for_concept("widget"))
        store = ml.onnx_dir()
        stale, fresh, orphan = store / ".incoming.1.1.onnx", store / ".incoming.2.2.onnx", store / ("0" * 64 + ".onnx")
        mine = store / "my_export.onnx"                                  # a file the user put in this folder — not touched unless the name is one this program made
        for f in (stale, fresh, orphan):
            f.write_bytes(b"x")
        shutil.copyfile(a, mine)
        os.utime(stale, (time.time() - 7200, time.time() - 7200))
        acked(ml.install_file, a, "gadget", label_map={"gadget": "gadget"})
        self.assertEqual(sorted(f.name for f in store.iterdir()), sorted([fresh.name, mine.name, ml._load()[0]["sha256"] + ".onnx"]))     # only orphaned copies · old temporary copies are cleaned up
        d3 = acked(ml.install_file, str(mine), "widget", label_map={"widget": "widget"})         # registering a file inside the storage folder by path leaves the original in place
        self.assertTrue(mine.is_file() and d3["card_id"] == d["card_id"])
        link = self.tmp / "linked.onnx"
        os.symlink(mine, self.tmp / "blob_without_suffix")
        shutil.copyfile(mine, self.tmp / "blobfile")
        os.symlink(self.tmp / "blobfile", link)                          # the name is .onnx but the file it points to is not (the HF cache looks like this)
        self.assertEqual(acked(ml.install_file, str(link), "widget", label_map={"widget": "widget"})["name"], "linked.onnx")
        ml.remove(d["card_id"])
        self.assertEqual(sorted(f.name for f in store.iterdir()), sorted([fresh.name, mine.name]))
        good = acked(ml.install_file, a, "widget")
        rows_before = ml.reg_path().read_text(encoding="utf-8")
        for broken in ('{"detectors": 5}', "not json", "[]"):             # an unreadable registry — treated as an empty list and not overwritten
            ml.reg_path().write_text(broken, encoding="utf-8")
            self.assertEqual((ml.installed(), ml.for_concept("gadget")), ([], None), broken)
            for change in (lambda: acked(ml.install_file, a, "widget"), lambda: ml.remove(good["card_id"])):
                with self.assertRaises(ml.LibraryError) as cm:
                    change()
                self.assertEqual(cm.exception.code, "registry_unreadable")
            self.assertEqual(ml.reg_path().read_text(encoding="utf-8"), broken)
            self.assertTrue((store / (good["sha256"] + ".onnx")).is_file())          # the stored copy stays as well
        ml.reg_path().write_text(rows_before, encoding="utf-8")
        rows = json.loads(rows_before)["detectors"]
        for junk in ({"bytes": "abc"}, {"label_map": ["x"]}, {"license": 5}, {"onnx": "str"}, {"sha256": "zz"}, {"classes": [1]}, {"score_min": "x"}):
            ml.reg_path().write_text(json.dumps({"detectors": [{**rows[0], **junk}, 5, {"card_id": "x"}]}), encoding="utf-8")
            self.assertEqual((ml.installed(), ml.for_concept("widget")), ([], None), junk)                  # malformed rows are treated as absent — no crash

    @unittest.skipUnless(HAVE, KO["Library.test_class_names_and_the_concept_asked_for.1"])
    def test_class_names_and_the_concept_asked_for(self):
        multi = make_model(self.tmp / "a.onnx", raw_out([(32, 32, 20, 10, 0, 0.9)], 3), names=["0", "1", "2"])       # the names are just numbers
        with self.assertRaises(ml.LibraryError) as cm:
            acked(ml.install_file, multi, "pothole")
        self.assertEqual((cm.exception.code, cm.exception.details["labels"], cm.exception.details["generic_labels"]), ("bad_label_map", ["0", "1", "2"], True))
        d = acked(ml.install_file, multi, "pothole", label_map={"1": "Potholes"})
        self.assertEqual((d["label_map"], i18n.source_text(d["label_map_basis"]), d["classes"]), ({"1": "pothole"}, KO["Library.test_class_names_and_the_concept_asked_for.2"], ["pothole"]))
        for lm in ({"9": "pothole"}, {"1": "crack"}, {"1": KO["Library.test_class_names_and_the_concept_asked_for.3"]}):
            with self.assertRaises(ml.LibraryError) as cm:
                acked(ml.install_file, multi, "pothole", label_map=lm)
            self.assertEqual(cm.exception.code, "bad_label_map")
        one = make_model(self.tmp / "b.onnx", raw_out([(32, 32, 20, 10, 0, 0.9)], 1), names=[KO["Library.test_class_names_and_the_concept_asked_for.4"]])                 # only one class — taken to be that (a guess)
        d1 = acked(ml.install_file, one, "pothole")
        self.assertEqual(d1["label_map"], {KO["Library.test_class_names_and_the_concept_asked_for.5"]: "pothole"})
        self.assertIn(KO["Library.test_class_names_and_the_concept_asked_for.6"], i18n.source_text(d1["label_map_basis"]))
        nameless = make_model(self.tmp / "c.onnx", raw_out([(32, 32, 20, 10, 0, 0.9)], 2))
        with self.assertRaises(ml.LibraryError) as cm:
            acked(ml.install_file, nameless, "pothole")
        self.assertEqual((cm.exception.code, cm.exception.status), ("labels_required", 400))
        d2 = acked(ml.install_file, nameless, "pothole", labels=["pothole", "crack"])
        self.assertEqual((d2["classes"], ml._load()[-1]["onnx"]["names_from"]), (["crack", "pothole"], "user"))
        self.assertIsNone(d2["license"])                                 # no license anywhere — stays unknown
        self.assertEqual((d2["license_entry"]["commercial_use"], d2["license_entry"]["evidence"]), ("unknown", []))
        with self.assertRaises(ml.LibraryError) as cm:
            ml.install_file(nameless, "pothole", labels=["pothole", "crack"])      # unknown also needs the notice acknowledged
        self.assertEqual(cm.exception.code, "consent_required")
        with self.assertRaises(ml.LibraryError) as cm:
            acked(ml.install_file, make_model(self.tmp / "ext.onnx", raw_out([(32, 32, 20, 10, 0, 0.9)], 1), names=["x"], external=True), "pothole")
        self.assertEqual((cm.exception.code, cm.exception.status), ("onnx_external_data", 409))
        for path, code in (("/proc/self/\0x.onnx", "bad_path"), ("/" + "a" * 5000 + ".onnx", "bad_path"), ("/root/none.onnx", "model_not_found"), (5, "bad_path")):
            with self.assertRaises(ml.LibraryError) as cm:
                acked(ml.install_file, path, "pothole")
            self.assertEqual(cm.exception.code, code, path)
        with self.assertRaises(ml.LibraryError) as cm:
            acked(ml.install_file, multi, "pothole", label_map={"1": "pothole"}, score_min=10 ** 400)
        self.assertEqual(cm.exception.code, "bad_request")

    def test_transformers_candidates_ask_for_the_notice_before_download(self):
        """The transformers format also gets the notice acknowledged when copyleft · unknown — since the notation inside the file is not read, this happens before downloading, based on the repository's tag.
        Permissive licenses are not asked about. The acknowledgement is bound to that repository · revision · weights file and recorded in the registry. For the old-form true, it tells the app to update to the new version"""
        from tasks import downloads
        card = {"card_id": "hf:someone/detr-pothole", "source": "hf", "hf_id": "someone/detr-pothole", "revision": "c" * 40, "license": "agpl-3.0",
                "model_type": "detr", "labels": ["pothole"], "generic_labels": False, "runnable": True, "why_not": None, "format": "safetensors", "weights_mb": 1.0}
        target = {"hf_id": "someone/detr-pothole", "revision": "c" * 40, "file": "model.safetensors"}
        asked = []
        old = (ml._inspect, downloads.hf_snapshot)
        ml._inspect = lambda hf_id: __import__("copy").deepcopy(card)
        downloads.hf_snapshot = lambda repo, allow, revision=None, progress=None, **kw: (asked.append((repo, list(allow), revision)), str(self.tmp))[1]
        try:
            for tag, key in (("agpl-3.0", "license_notice_copyleft"), ("gpl-3.0", "license_notice_copyleft"), (None, "license_notice_unclear"), ("cc-by-nc-4.0", "license_notice_unclear")):
                card["license"] = tag
                with self.assertRaises(ml.LibraryError) as cm:
                    ml.install("hf:someone/detr-pothole", "pothole", consent={"download": True})
                self.assertEqual((cm.exception.code, cm.exception.msg.id, cm.exception.details["consent_key"], cm.exception.details["notice"]["target"]),
                                 ("consent_required", "model.notice.confirm", key, target), tag)
                for legacy in (True, [True], "true", 1):
                    with self.assertRaises(ml.LibraryError) as cm:
                        ml.install("hf:someone/detr-pothole", "pothole", consent={"download": True, key: legacy})
                    self.assertEqual((cm.exception.code, cm.exception.msg.id),
                                     ("consent_required", "model.notice.legacy_true" if legacy is True else "model.notice.confirm"), (tag, legacy))
            self.assertEqual((asked, ml.installed()), ([], []))                 # nothing is downloaded before acknowledgement
            card["license"] = "agpl-3.0"
            notice = ml.license_notice("agpl-3.0", target=target)
            for stale in ({**target, "revision": "d" * 40}, {**target, "file": "pytorch_model.bin"}, None):   # acknowledgements given for another revision · another file · a notice without a target do not match
                with self.assertRaises(ml.LibraryError) as cm:
                    ml.install("hf:someone/detr-pothole", "pothole", consent={"download": True, "license_notice_copyleft": bound_ack(ml.license_notice("agpl-3.0", target=stale))})
                self.assertEqual(cm.exception.code, "consent_required", stale)
            with self.assertRaises(ml.LibraryError) as cm:                       # an acknowledgement in a field of another kind does not stand in for this notice
                ml.install("hf:someone/detr-pothole", "pothole", consent={"download": True, "license_notice_unclear": bound_ack(notice)})
            self.assertEqual((cm.exception.details["consent_key"], asked), ("license_notice_copyleft", []))
            d = ml.install("hf:someone/detr-pothole", "pothole", consent={"download": True, "license_notice_copyleft": bound_ack(notice, "en")})
            self.assertEqual(asked, [("someone/detr-pothole", ["config.json", "preprocessor_config.json", "model.safetensors"], "c" * 40)])
            got = next(r for r in ml._load() if r["card_id"] == d["card_id"])["license_ack"]
            self.assertEqual({k: got.get(k) for k in ("version", "kind", "bound", "lang", "target")},
                             {"version": ml.NOTICE_VERSION, "kind": "copyleft", "bound": True, "lang": "en", "target": target})
            self.assertEqual((d["license"], d["license_ack"]["kind"], isinstance(got.get("at"), str)), ("agpl-3.0", "copyleft", True))
            ml.remove(d["card_id"])
            card["license"] = "apache-2.0"                                         # permissive licenses are not asked about
            d = ml.install("hf:someone/detr-pothole", "pothole", consent={"download": True})
            self.assertNotIn("license_ack", d)
        finally:
            ml._inspect, downloads.hf_snapshot = old

    def test_a_transformers_card_notice_confirms_its_install(self):
        """An acknowledgement built from the transformers card notice of the real _inspect (only the hub's responses are fake) is accepted by that install — if the revision changes, it asks again before downloading"""
        import types
        import huggingface_hub
        from tasks import downloads
        rev = ["a" * 40]
        files = {"config.json": 1, "preprocessor_config.json": 1, "model.safetensors": 9}
        cfg = {"config.json": {"model_type": "detr", "id2label": {"0": "pothole"}}, "preprocessor_config.json": {"image_processor_type": "DetrImageProcessor"}}

        class Api:
            def model_info(self, hf_id, files_metadata=True):
                return types.SimpleNamespace(siblings=[types.SimpleNamespace(rfilename=k, size=v) for k, v in files.items()], tags=["license:gpl-3.0"], sha=rev[0],
                                             downloads=1, last_modified=None, library_name="transformers")

        def download(hf_id, name, revision=None):
            p = self.tmp / "hub" / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(cfg[name]), encoding="utf-8")
            return str(p)
        asked = []
        old = (huggingface_hub.HfApi, huggingface_hub.hf_hub_download, downloads.hf_snapshot)
        huggingface_hub.HfApi, huggingface_hub.hf_hub_download = Api, download
        downloads.hf_snapshot = lambda repo, allow, revision=None, progress=None, **kw: (asked.append(revision), str(self.tmp))[1]
        try:
            card = ml._inspect("someone/detr-gpl")
            self.assertEqual((card["runnable"], card["format"], card["license_notice"]["consent_key"], card["license_notice"]["target"]),
                             (True, "safetensors", "license_notice_copyleft", {"hf_id": "someone/detr-gpl", "revision": "a" * 40, "file": "model.safetensors"}))
            d = ml.install("hf:someone/detr-gpl", "pothole", consent={"download": True, "license_notice_copyleft": bound_ack(card["license_notice"], "ko")})
            self.assertEqual((asked, d["license_ack"]["lang"]), (["a" * 40], "ko"))
            ml.remove(d["card_id"])
            rev[0] = "b" * 40
            with self.assertRaises(ml.LibraryError) as cm:
                ml.install("hf:someone/detr-gpl", "pothole", consent={"download": True, "license_notice_copyleft": bound_ack(card["license_notice"], "ko")})
            self.assertEqual((cm.exception.code, cm.exception.details["notice"]["target"]["revision"], asked), ("consent_required", "b" * 40, ["a" * 40]))
        finally:
            huggingface_hub.HfApi, huggingface_hub.hf_hub_download, downloads.hf_snapshot = old

    @unittest.skipUnless(HAVE, KO["Library.test_rows_registered_before_bound_consents_still_load_and_go.1"])
    def test_rows_registered_before_bound_consents_still_load_and_go(self):
        """Registry rows written with the old-form true (bound=false) and older rows (version 2026-10-12 — no bound field) are still read · used,
        remain after another model is installed · can be deleted — they are not filtered out when the registry is rewritten"""
        a = make_model(self.tmp / "a.onnx", raw_out([(32, 32, 20, 10, 0, 0.9)], 1), names=["widget"])
        b = make_model(self.tmp / "b.onnx", raw_out([(32, 32, 20, 10, 0, 0.9)], 1), names=["gadget"])
        da, db = acked(ml.install_file, a, "widget"), acked(ml.install_file, b, "gadget")
        rows = ml._load()
        old = {da["card_id"]: {"version": "2026-10-24", "kind": "unclear", "bound": False, "at": "2026-10-24T00:00:00+09:00",
                               "file_sha256": next(r["sha256"] for r in rows if r["card_id"] == da["card_id"])},
               db["card_id"]: {"version": "2026-10-12", "kind": "unclear", "at": "2026-10-12T00:00:00+09:00"}}
        ml._save([{**r, "license_ack": old[r["card_id"]]} for r in rows])
        self.assertEqual(sorted(d["card_id"] for d in ml.installed()), sorted(old))
        self.assertEqual((ml.for_concept("widget")["card_id"], ml.for_concept("gadget")["card_id"]), (da["card_id"], db["card_id"]))
        for r in ml._load():
            self.assertTrue(ml.status(r)["weights_cached"], r["card_id"])
            self.assertEqual(ml.model_ref(r)["artifact_sha256"], r["sha256"])
        dc = acked(ml.install_file, make_model(self.tmp / "c.onnx", raw_out([(32, 32, 20, 10, 0, 0.9)], 1), names=["gizmo"]), "gizmo")   # old rows stay even when another install rewrites the registry
        acks = {r["card_id"]: r["license_ack"] for r in ml._load()}
        self.assertEqual((acks[da["card_id"]], acks[db["card_id"]], acks[dc["card_id"]]["bound"]), (old[da["card_id"]], old[db["card_id"]], True))
        for cid in old:
            self.assertEqual(ml.remove(cid), {"removed": cid})
        self.assertEqual(([r["card_id"] for r in ml._load()], len(list(ml.onnx_dir().glob("*.onnx")))), ([dc["card_id"]], 1))

    @unittest.skipUnless(HAVE, KO["Library.test_the_card_notice_confirms_the_install_it_describes.1"])
    def test_the_card_notice_confirms_the_install_it_describes(self):
        """A bound acknowledgement built from the notice of a search card (real _inspect — only the hub's responses are fake) is accepted by that install — the card and the install have the same text · target.
        If the repository's revision changes after the search, the card's acknowledgement does not match, and it asks with the new revision's notice before downloading"""
        import types
        import huggingface_hub
        from tasks import downloads
        snap = self.tmp / "snap_card"
        snap.mkdir()
        make_model(snap / "model.onnx", raw_out([(32, 32, 20, 10, 0, 0.9)], 1), names=["pothole"])
        size = (snap / "model.onnx").stat().st_size
        rev = ["e" * 40]

        class Api:
            def model_info(self, hf_id, files_metadata=True):
                return types.SimpleNamespace(siblings=[types.SimpleNamespace(rfilename="model.onnx", size=size)], tags=["license:agpl-3.0"], sha=rev[0],
                                             downloads=1, last_modified=None, library_name=None)
        asked = []
        old = (huggingface_hub.HfApi, downloads.hf_snapshot)
        huggingface_hub.HfApi = Api
        downloads.hf_snapshot = lambda repo, allow, revision=None, progress=None, **kw: (asked.append((list(allow), revision)), str(snap))[1]
        try:
            card = ml._inspect("someone/yolo-agpl")
            notice = card["license_notice"]
            self.assertEqual(notice["target"], {"hf_id": "someone/yolo-agpl", "revision": "e" * 40, "file": "model.onnx"})
            for lang in ("en", "ko"):
                d = ml.install("hf:someone/yolo-agpl", "pothole", consent={"download": True, "license_notice_copyleft": bound_ack(notice, lang)})
                got = next(r for r in ml._load() if r["card_id"] == d["card_id"])["license_ack"]
                self.assertEqual((asked[-1], got["bound"], got["lang"], got["target"], isinstance(got.get("at"), str)), ((["model.onnx"], "e" * 40), True, lang, notice["target"], True))
                ml.remove(d["card_id"])
            rev[0] = "f" * 40
            n = len(asked)
            with self.assertRaises(ml.LibraryError) as cm:
                ml.install("hf:someone/yolo-agpl", "pothole", consent={"download": True, "license_notice_copyleft": bound_ack(notice)})
            self.assertEqual((cm.exception.code, cm.exception.details["notice"]["target"]["revision"], len(asked)), ("consent_required", "f" * 40, n))
        finally:
            huggingface_hub.HfApi, downloads.hf_snapshot = old

    @unittest.skipUnless(HAVE, KO["Library.test_candidate_from_the_hub_and_its_install.1"])
    def test_candidate_from_the_hub_and_its_install(self):
        from tasks import downloads
        snap = self.tmp / "snap"
        (snap / "onnx").mkdir(parents=True)
        make_model(snap / "onnx" / "model.onnx", raw_out([(32, 32, 20, 10, 0, 0.9)], 1), names=["pothole"], meta={"license": AGPL_STAMP})
        size = (snap / "onnx" / "model.onnx").stat().st_size
        card = {"card_id": "hf:someone/yolo-pothole", "source": "hf", "hf_id": "someone/yolo-pothole", "revision": "b" * 40, "license": "apache-2.0", "model_type": "yolo-onnx",
                "runnable": True, "why_not": None, "runtime": "onnxruntime", "format": "onnx", "labels": [], "generic_labels": False,
                "onnx": {"file": "onnx/model.onnx", "files": [{"file": "onnx/model.onnx", "mb": 0.1}, {"file": "onnx/model_fp16.onnx", "mb": 0.1}]},
                "_files": {"onnx/model.onnx": size, "onnx/model_fp16.onnx": size}}
        asked = []
        old = (ml._inspect, downloads.hf_snapshot)
        ml._inspect = lambda hf_id: __import__("copy").deepcopy(card)          # the card contains a message (notice Msg) — so it is not copied via JSON
        downloads.hf_snapshot = lambda repo, allow, revision=None, progress=None, **kw: (asked.append((repo, list(allow), revision)), str(snap))[1]
        try:
            with self.assertRaises(ml.LibraryError) as cm:               # the repository tag is apache-2.0 but the file says AGPL — a notice becomes necessary after downloading
                ml.install("hf:someone/yolo-pothole", "pothole", consent={"download": True, "license_notice_unclear": True})
            self.assertEqual((cm.exception.code, cm.exception.details["consent_key"]), ("consent_required", "license_notice_copyleft"))
            self.assertIn("apache-2.0", i18n.source_text(cm.exception.details["notice"]["text"]))
            first = cm.exception.details["notice"]
            with self.assertRaises(ml.LibraryError) as cm:               # the old-form true does not match the post-download notice either — nothing is registered, and it tells the app to update to the new version
                ml.install("hf:someone/yolo-pothole", "pothole", consent={"download": True, "license_notice_copyleft": True})
            self.assertEqual((cm.exception.code, cm.exception.msg.id, cm.exception.details["notice"]["target"], ml.installed()),
                             ("consent_required", "model.notice.legacy_true", first["target"], []))
            d = ml.install("hf:someone/yolo-pothole", "pothole", consent={"download": True, "license_notice_copyleft": bound_ack(cm.exception.details["notice"])})
            self.assertEqual(asked[-1], ("someone/yolo-pothole", ["onnx/model.onnx"], "b" * 40))       # only that one file, at that revision
            self.assertEqual((d["card_id"], d["file"], d["runtime"], d["license"], d["license_tag"], d["revision"]),
                             ("hf:someone/yolo-pothole", "onnx/model.onnx", "onnxruntime", "agpl-3.0", "apache-2.0", "b" * 40))     # the stricter one is recorded
            self.assertEqual(d["license_entry"]["evidence"][0]["url"], "https://huggingface.co/someone/yolo-pothole")
            with self.assertRaises(ml.LibraryError) as cm:
                ml.install("hf:someone/yolo-pothole", "pothole", consent={"download": True, "license_notice_copyleft": True}, file="onnx/other.onnx")
            self.assertEqual((cm.exception.code, cm.exception.msg.id, [f["file"] for f in cm.exception.details["files"]]),       # the chosen file is not in the current revision (renamed after the search) —
                             ("file_required", "model.onnx_file_not_in_repo", ["onnx/model.onnx", "onnx/model_fp16.onnx"]))   # the user is asked to choose again
            card["onnx"]["file"] = None                                  # a repository that cannot be narrowed to one file
            with self.assertRaises(ml.LibraryError) as cm:
                ml.install("hf:someone/yolo-pothole", "pothole", consent={"download": True, "license_notice_copyleft": True})
            self.assertEqual((cm.exception.code, len(cm.exception.details["files"])), ("file_required", 2))
            card["license"], card["license_notice"] = "agpl-3.0", ml.license_notice("agpl-3.0")       # if the tag alone already requires a notice, it asks before downloading
            card["onnx"]["file"] = "onnx/model.onnx"
            n = len(asked)
            with self.assertRaises(ml.LibraryError) as cm:
                ml.install("hf:someone/yolo-pothole", "pothole", consent={"download": True})
            self.assertEqual((cm.exception.code, len(asked)), ("consent_required", n))
            for legacy in (True, [True], "true", 1):                     # the old form is rejected before downloading on the Hugging Face path too (only the server-PC-file path was pinned)
                with self.assertRaises(ml.LibraryError) as cm:
                    ml.install("hf:someone/yolo-pothole", "pothole", consent={"download": True, "license_notice_copyleft": legacy})
                self.assertEqual((cm.exception.code, cm.exception.msg.id, len(asked)),
                                 ("consent_required", "model.notice.legacy_true" if legacy is True else "model.notice.confirm", n), legacy)
            pre = ml.license_notice("agpl-3.0", target={"hf_id": "someone/yolo-pothole", "revision": "b" * 40, "file": "onnx/model.onnx"})
            bound = {"version": pre["version"], "target": pre["target"], "text_sha256": __import__("hashlib").sha256(pre["text"].text("ko").encode()).hexdigest()}
            with self.assertRaises(ml.LibraryError) as cm:                  # a bound acknowledgement given for the pre-download notice (tag only) does not cover the post-download notice that adds the file's own notation
                ml.install("hf:someone/yolo-pothole", "pothole", consent={"download": True, "license_notice_copyleft": bound})
            self.assertEqual((cm.exception.code, cm.exception.details["notice"]["target"]), ("consent_required", pre["target"]))
            self.assertIn(AGPL_STAMP, i18n.source_text(cm.exception.details["notice"]["text"]))
            post = cm.exception.details["notice"]                             # both notices shown are sent as a list — the pre- · post-download gates each find their own and it completes
            both = [bound, {"version": post["version"], "target": post["target"], "text_sha256": __import__("hashlib").sha256(post["text"].text("en").encode()).hexdigest()}]
            d = ml.install("hf:someone/yolo-pothole", "pothole", consent={"download": True, "license_notice_copyleft": both})
            got = next(r for r in ml._load() if r["card_id"] == d["card_id"])["license_ack"]
            self.assertEqual((got["bound"], got["lang"], got["text_sha256"], got["target"]), (True, "en", both[1]["text_sha256"], pre["target"]))
            n = len(asked)                                                   # if the chosen file differs from the default file, an acknowledgement for the default file's notice does not match — it asks before downloading
            with self.assertRaises(ml.LibraryError) as cm:
                ml.install("hf:someone/yolo-pothole", "pothole", consent={"download": True, "license_notice_copyleft": bound}, file="onnx/model_fp16.onnx")
            self.assertEqual((cm.exception.code, cm.exception.details["notice"]["target"]["file"], len(asked)), ("consent_required", "onnx/model_fp16.onnx", n))
            shutil.copyfile(snap / "onnx" / "model.onnx", snap / "onnx" / "model_fp16.onnx")       # all the way with the chosen file — the registry's file · the acknowledgement's target is that file
            sha = lambda n: __import__("hashlib").sha256(n["text"].text("ko").encode()).hexdigest()   # noqa: E731
            pre16 = cm.exception.details["notice"]
            acks = [{"version": pre16["version"], "target": pre16["target"], "text_sha256": sha(pre16)}]
            with self.assertRaises(ml.LibraryError) as cm:
                ml.install("hf:someone/yolo-pothole", "pothole", consent={"download": True, "license_notice_copyleft": acks}, file="onnx/model_fp16.onnx")
            post16 = cm.exception.details["notice"]
            acks.append({"version": post16["version"], "target": post16["target"], "text_sha256": sha(post16)})
            d = ml.install("hf:someone/yolo-pothole", "pothole", consent={"download": True, "license_notice_copyleft": acks}, file="onnx/model_fp16.onnx")
            self.assertEqual(asked[-1], ("someone/yolo-pothole", ["onnx/model_fp16.onnx"], "b" * 40))     # only the chosen file was downloaded
            got = next(r for r in ml._load() if r["card_id"] == d["card_id"])
            self.assertEqual((got["file"], got["license_ack"]["target"]["file"], got["license_ack"]["text_sha256"]), ("onnx/model_fp16.onnx",) * 2 + (acks[1]["text_sha256"],))
            # the file name is not read as a download glob pattern — a name with [ ] used to select other files
            odd = "w[0-9] v1.onnx"
            shutil.copyfile(snap / "onnx" / "model.onnx", snap / odd)
            card["onnx"] = {"file": odd, "files": [{"file": odd, "mb": 0.1}]}
            card["_files"] = {odd: size}
            acked(ml.install, "hf:someone/yolo-pothole", "pothole", consent={"download": True})   # acknowledges the pre-download (tag) · post-download (notation) notices in turn
            self.assertEqual(asked[-1][1], ["w[[]0-9] v1.onnx"])
            snap = self.tmp / "snap_plain"                                 # a repository without tags · a file without notation: the notice for a model from a repository is unchanged (not the server-PC-file text)
            (snap / "onnx").mkdir(parents=True)
            make_model(snap / "onnx" / "model.onnx", raw_out([(32, 32, 20, 10, 0, 0.9)], 1), names=["pothole"])
            card.update(license=None, onnx={"file": "onnx/model.onnx", "files": [{"file": "onnx/model.onnx", "mb": 0.1}]},
                        _files={"onnx/model.onnx": (snap / "onnx" / "model.onnx").stat().st_size})
            card.pop("license_notice", None)
            with self.assertRaises(ml.LibraryError) as cm:
                ml.install("hf:someone/yolo-pothole", "pothole", consent={"download": True})
            self.assertTrue(i18n.source_text(cm.exception.details["notice"]["text"]).startswith(KO["Library.test_candidate_from_the_hub_and_its_install.2"]))
        finally:
            ml._inspect, downloads.hf_snapshot = old

    def test_file_required_names_the_default_beyond_the_list_and_a_changed_format_is_refused(self):
        """file_required gives the first 12 files together with the count of the rest and the current default file (which may be outside the list) · if a request names an ONNX file but the current revision
        is not ONNX, the other format is not accepted and it is rejected with format_changed — a request without a file goes on as before"""
        from tasks import downloads
        files = {f"checkpoints/epoch_{i:02d}.onnx": 1000 for i in range(1, 13)}
        files["model.onnx"] = 1000
        card = {"card_id": "hf:someone/many", "source": "hf", "hf_id": "someone/many", "revision": "c" * 40, "license": "mit", "model_type": "yolo-onnx",
                "runnable": True, "why_not": None, "runtime": "onnxruntime", "format": "onnx", "labels": [], "generic_labels": False,
                "onnx": {"file": "model.onnx", "files": [{"file": f, "mb": 0.0} for f in sorted(files)[:12]], "more_files": 1}, "_files": dict(files)}
        asked = []
        old = (ml._inspect, downloads.hf_snapshot)
        ml._inspect = lambda hf_id: __import__("copy").deepcopy(card)
        downloads.hf_snapshot = lambda repo, allow, revision=None, progress=None, **kw: asked.append((repo, list(allow))) or str(self.tmp)
        try:
            with self.assertRaises(ml.LibraryError) as cm:                  # the chosen file is not in the current revision — the list has the first 12, the current default file is outside it
                ml.install("hf:someone/many", "pothole", consent={"download": True}, file="gone.onnx")
            d = cm.exception.details
            self.assertEqual((cm.exception.code, len(d["files"]), d["more_files"], d["default_file"]), ("file_required", 12, 1, "model.onnx"))
            self.assertNotIn("model.onnx", [f["file"] for f in d["files"]])
            card["onnx"]["file"] = None                                      # a repository that cannot be narrowed to one file · an old-form card without the more_files field
            card["onnx"].pop("more_files")
            with self.assertRaises(ml.LibraryError) as cm:
                ml.install("hf:someone/many", "pothole", consent={"download": True})
            self.assertEqual((cm.exception.code, cm.exception.details["more_files"], cm.exception.details["default_file"]), ("file_required", 0, None))
            card.update({"format": "safetensors", "model_type": "detr", "onnx": None,   # a revision changed to safetensors after the search — no runtime field, like the real form from _inspect
                         "labels": ["car"], "license_notice": None, "weights_mb": 1.0, "revision": "d" * 40})
            card.pop("runtime")
            for named in ("model.onnx", "checkpoints/epoch_01.onnx"):
                with self.assertRaises(ml.LibraryError) as cm:
                    ml.install("hf:someone/many", "pothole", consent={"download": True}, file=named)
                self.assertEqual((cm.exception.code, cm.exception.status, cm.exception.msg.id, cm.exception.details),
                                 ("format_changed", 409, "model.format_changed", {"format": "safetensors", "revision": "d" * 40}))
            for other in (None, "model.safetensors", "123"):                # with no file named, or a non-ONNX name (ignored, as on the old path), it passes the format check and goes its own way
                with self.assertRaises(ml.LibraryError) as cm:
                    ml.install("hf:someone/many", "pothole", consent={"download": True}, label_map={"truck": "pothole"}, file=other)
                self.assertEqual(cm.exception.code, "bad_label_map", other)
            self.assertEqual((asked, ml.installed()), ([], []))              # nothing was downloaded or registered
        finally:
            ml._inspect, downloads.hf_snapshot = old

    def _hub(self, state):
        """A fake hub in front of the real _inspect — state = {rev, files, tags, cfg, library} (changing it makes a new revision from the next lookup on). Counts lookups · attempted downloads"""
        import types
        import huggingface_hub
        from tasks import downloads
        seen = {"info": 0, "snap": []}

        class Api:
            def model_info(self, hf_id, files_metadata=True):
                seen["info"] += 1
                return types.SimpleNamespace(siblings=[types.SimpleNamespace(rfilename=k, size=v) for k, v in state["files"].items()], tags=list(state["tags"]),
                                             sha=state["rev"], downloads=1, last_modified=None, library_name=state.get("library"))

        def download(hf_id, name, revision=None):
            p = self.tmp / "hub" / str(revision) / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(state["cfg"][name]), encoding="utf-8")
            return str(p)

        def snapshot(repo, allow, revision=None, progress=None, **kw):
            seen["snap"].append((list(allow), revision))
            if state.get("snap_dir") is None:
                raise RuntimeError("no snapshot in this test")                   # only checks that it went to download — download_failed
            return str(state["snap_dir"])
        old = (huggingface_hub.HfApi, huggingface_hub.hf_hub_download, downloads.hf_snapshot)
        huggingface_hub.HfApi, huggingface_hub.hf_hub_download, downloads.hf_snapshot = Api, download, snapshot

        def back():
            huggingface_hub.HfApi, huggingface_hub.hf_hub_download, downloads.hf_snapshot = old
        self.addCleanup(back)
        return seen

    ST_FILES = {"config.json": 1, "preprocessor_config.json": 1, "model.safetensors": 9_000_000}
    ST_CFG = {"config.json": {"model_type": "detr", "id2label": {"0": "pothole"}}, "preprocessor_config.json": {"image_processor_type": "DetrImageProcessor"}}

    def test_the_reviewed_format_is_compared_with_the_current_revision(self):
        """If expected_format (the format of the card the user saw) differs from the current revision's format, it is rejected with format_changed in both directions, before download · notice · file selection.
        If equal, it goes on as now (also for a revision where only the README changed) · without the field, as now (the naming rule) · with the field, this replaces the naming rule · the value must be exactly the card's format"""
        st = {"rev": "a" * 40, "files": dict(self.ST_FILES), "tags": ["license:mit"], "cfg": dict(self.ST_CFG), "library": "transformers"}
        seen = self._hub(st)
        card = ml._inspect("someone/flip")                               # the card at search time (real _inspect)
        self.assertEqual((card["runnable"], card["format"], card.get("runtime")), (True, "safetensors", None))
        st.update(rev="b" * 40, files={"model.onnx": 1000}, cfg={}, library=None)   # a revision changed to ONNX after the search
        now = ml._inspect("someone/flip")
        self.assertEqual((now["runnable"], now["format"], now.get("runtime")), (True, "onnx", "onnxruntime"))
        for c in (card, now):                                            # installable cards: the format is one of the two, and runtime is onnxruntime only for ONNX
            self.assertIn(c["format"], ml.INSTALL_FORMATS)
            self.assertEqual(c["format"] == "onnx", c.get("runtime") == ml.ONNX_RUNTIME)
        body = dict(concept="pothole", label_map={"pothole": "pothole"}, consent={"download": True})
        want_st = {"format": "onnx", "revision": "b" * 40, "expected_format": "safetensors"}
        for tags, files in ((["license:mit"], {"model.onnx": 1000}), (["license:agpl-3.0"], {"model.onnx": 1000}), (["license:mit"], {"a.onnx": 1000, "b.onnx": 1000})):
            st.update(tags=tags, files=files)                            # permissive · copyleft (before the notice) · no default file (before file selection)
            with self.assertRaises(ml.LibraryError) as cm:
                ml.install("hf:someone/flip", **body, expected_format="safetensors")
            self.assertEqual((cm.exception.code, cm.exception.status, cm.exception.msg.id, cm.exception.details),
                             ("format_changed", 409, "model.format_changed_now_onnx", want_st), (tags, files))
        self.assertEqual((seen["snap"], ml.installed()), ([], []))
        st.update(tags=["license:mit"], files={"model.onnx": 1000})
        with self.assertRaises(ml.LibraryError) as cm:                   # without the field, as now — it goes to download the current revision's default ONNX (remaining gap: apps · API that do not send the field)
            ml.install("hf:someone/flip", **body)
        self.assertEqual((cm.exception.code, seen["snap"]), ("download_failed", [(["model.onnx"], "b" * 40)]))
        st.update(rev="c" * 40, files=dict(self.ST_FILES), cfg=dict(self.ST_CFG), library="transformers")   # back to safetensors — a user who saw the ONNX card
        want_onnx = {"format": "safetensors", "revision": "c" * 40, "expected_format": "onnx"}
        for named in (None, "model.onnx"):
            with self.assertRaises(ml.LibraryError) as cm:
                ml.install("hf:someone/flip", **body, expected_format="onnx", file=named)
            self.assertEqual((cm.exception.code, cm.exception.status, cm.exception.msg.id, cm.exception.details),
                             ("format_changed", 409, "model.format_changed", want_onnx), named)
        n = len(seen["snap"])
        for tags, lm in ((["license:agpl-3.0"], {"pothole": "pothole"}), ([], {"pothole": "pothole"}), (["license:mit"], {"crack": "pothole"})):
            st.update(tags=tags)                                         # on the transformers path too, before the notice (copyleft · unknown) · label check
            with self.assertRaises(ml.LibraryError) as cm:
                ml.install("hf:someone/flip", "pothole", label_map=lm, consent={"download": True}, expected_format="onnx")
            self.assertEqual((cm.exception.code, cm.exception.status, cm.exception.msg.id, cm.exception.details),
                             ("format_changed", 409, "model.format_changed", want_onnx), (tags, lm))
        st.update(tags=["license:mit"])
        self.assertEqual(len(seen["snap"]), n)
        st["snap_dir"] = self.tmp / "snap_st"
        st["snap_dir"].mkdir()
        st.update(rev="d" * 40)                                          # a revision where only the README changed (same format) — installs as is even with the field
        d = ml.install("hf:someone/flip", **body, expected_format="safetensors", file="x.onnx")   # with the field, the format is checked instead of the naming rule
        self.assertEqual((d["revision"], d.get("runtime"), seen["snap"][n][1]), ("d" * 40, None, "d" * 40))
        ml.remove(d["card_id"])
        st.update(tags=["license:agpl-3.0"])                             # same format but a notice is needed: asks with the revision-bound notice as now
        with self.assertRaises(ml.LibraryError) as cm:
            ml.install("hf:someone/flip", **body, expected_format="safetensors")
        self.assertEqual((cm.exception.code, cm.exception.details["notice"]["target"]["revision"]), ("consent_required", "d" * 40))
        st.update(rev="f" * 40, files={"best.pt": 5000}, cfg={}, library="ultralytics", tags=["license:mit"])   # a revision with only a .pt left — unsupported format comes first
        n = len(seen["snap"])                                            # (the card and the export guidance as is)
        for exp in ("onnx", "safetensors"):
            with self.assertRaises(ml.LibraryError) as cm:
                ml.install("hf:someone/flip", **body, expected_format=exp)
            self.assertEqual((cm.exception.code, cm.exception.status, cm.exception.details["card"]["format"], "export_hint" in cm.exception.details["card"]),
                             ("format_not_supported", 409, "pt", True), exp)
        self.assertEqual(len(seen["snap"]), n)
        calls = seen["info"]
        for bad in ("ONNX", "Onnx", "pt", "unknown", "", 0, 1, True, False, ["onnx"], {"f": "onnx"}):   # exactly the card's format only — 400 before calling the hub
            with self.assertRaises(ml.LibraryError) as cm:
                ml.install("hf:someone/flip", **body, expected_format=bad)
            self.assertEqual((cm.exception.code, cm.exception.status, cm.exception.msg.id), ("bad_request", 400, "model.expected_format_value"), bad)
            self.assertIsNone(cm.exception.details, bad)                 # without details
        for call, code, mid in ((lambda: ml.install("kaggle:x", "pothole", expected_format=5), "source_not_supported", "model.source_not_supported"),
                                (lambda: ml.install("hf:someone/flip", "Pothole!", expected_format=5), "bad_request", "model.concept_english"),
                                (lambda: ml.install("hf:someone/flip", "pothole", label_map="x", expected_format=5), "bad_label_map", "model.label_map.shape"),
                                (lambda: ml.install("hf:someone/flip", "pothole", score_min=2, expected_format=5), "bad_request", "model.score_min_range")):
            with self.assertRaises(ml.LibraryError) as cm:               # the earlier request checks (card_id · concept · label_map · score_min) come before this field's check
                call()
            self.assertEqual((cm.exception.code, cm.exception.msg.id), (code, mid))
        self.assertEqual(seen["info"], calls)

    @unittest.skipUnless(HAVE, KO["Library.test_an_onnx_card_whose_format_still_matches_installs.1"])
    def test_an_onnx_card_whose_format_still_matches_installs(self):
        """When a user who saw an ONNX card sends expected_format='onnx' and the current revision is also ONNX, it installs as now (chosen file · revision unchanged)"""
        snap = self.tmp / "snap_onnx"
        snap.mkdir()
        make_model(snap / "model.onnx", raw_out([(32, 32, 20, 10, 0, 0.9)], 1), names=["pothole"], meta={"license": "MIT License"})
        st = {"rev": "e" * 40, "files": {"model.onnx": (snap / "model.onnx").stat().st_size}, "tags": ["license:mit"], "cfg": {}, "library": None, "snap_dir": snap}
        seen = self._hub(st)
        for named in (None, "model.onnx"):
            d = ml.install("hf:someone/yolo", "pothole", consent={"download": True}, expected_format="onnx", file=named)
            self.assertEqual((d["runtime"], d["revision"], seen["snap"][-1]), ("onnxruntime", "e" * 40, (["model.onnx"], "e" * 40)), named)
            ml.remove(d["card_id"])


@unittest.skipUnless(HAVE, KO["EndToEnd.1"])
class EndToEnd(unittest.TestCase):
    """Plans and runs with a registered ONNX — photo (detect.hf) and video (track.video). With a TaskService on a temporary store."""

    def setUp(self):
        from tasks import device
        from tasks.service import TaskService
        if device.detector() is None:
            self.skipTest("no local runtime manifest")
        self.tmp = Path(tempfile.mkdtemp(prefix="onnx_e2e_"))
        self.old = os.environ.get("EFANTAS_EXTRA_MODELS")
        os.environ["EFANTAS_EXTRA_MODELS"] = str(self.tmp / "models" / "extra.json")
        self.svc = TaskService(root=self.tmp / "store", server_instance_id="srv_onnx").start()
        import cv2
        self.cv2 = cv2
        cv2.imwrite(str(self.tmp / "photo.png"), np.full((64, 128, 3), 120, np.uint8))
        self.src = make_model(self.tmp / "widget.onnx", raw_out([(32, 32, 20, 10, 0, 0.9), (50, 40, 8, 8, 1, 0.8)], 2), names=["widget", "gadget"], meta={"license": "MIT License"})

    def tearDown(self):
        if getattr(self, "svc", None) is not None:
            self.svc.sessions.stop_all()
        if getattr(self, "tmp", None) is not None:
            if self.old is None:
                os.environ.pop("EFANTAS_EXTRA_MODELS", None)
            else:
                os.environ["EFANTAS_EXTRA_MODELS"] = self.old
            shutil.rmtree(self.tmp, ignore_errors=True)

    def task(self, tid, input_id, kind="image", scope="frame"):
        return {"spec_version": "efantas.task/v0", "task_id": tid, "request": KO["EndToEnd.task.1"], "action": "count",
                "inputs": [{"input_id": input_id, "kind": kind}], "roles": [{"role_id": "w", "concept": "widget"}], "conditions": [],
                "aggregate": {"kind": "count", "of": "w", "scope": scope}, "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "w"},
                "constraints": {"execution": "local"}}

    def wait(self, run_id, timeout=180):
        t0 = time.time()
        while time.time() - t0 < timeout:
            r = self.svc.get_run(run_id)
            if r["state"] in ("succeeded", "failed", "cancelled", "interrupted"):
                return r
            time.sleep(0.2)
        self.fail("the run did not finish")

    def test_photo_and_video_through_the_service(self):
        from tasks.service import ServiceError
        with self.assertRaises(ServiceError) as cm:
            self.svc.install_extra_model({"card_id": "hf:x/y", "path": self.src, "concept": "widget"})
        self.assertEqual(cm.exception.code, "bad_request")
        d = self.svc.install_extra_model({"path": self.src, "concept": "widget"})["detector"]      # MIT notation — no notice, no download consent (nothing is downloaded)
        self.assertEqual((d["runtime"], d["license"], d.get("license_ack")), ("onnxruntime", "mit", None))
        caps = self.svc.capabilities()["model_library"]
        self.assertEqual([(x["classes"], x.get("runtime")) for x in caps["installed"]], [(["gadget", "widget"], "onnxruntime")])
        self.assertEqual([f["format"] for f in caps["formats"]], ["safetensors", "onnx"])
        inp = self.svc.register_path(str(self.tmp / "photo.png"))
        self.svc.put_task(self.task("t_w", inp["input_id"]))
        out = self.svc.make_plan("t_w")
        det = next(n for n in out["plan"]["nodes"] if n["block"] == "detect.hf")
        rec = ml._load()[0]
        self.assertEqual(out["readiness"]["state"], "ready", out["readiness"])
        self.assertEqual(det["model"], {"card_id": d["card_id"], "revision": ml.onnx_revision(rec), "runtime": "onnxruntime", "artifact_sha256": rec["sha256"]})
        self.assertEqual((det["params"]["concepts"], det["params"]["score_min"]), (["widget"], ml.ONNX_SCORE_MIN))
        run, _ = self.svc.start_run(out["plan"]["plan_id"], 1, "cmd_w1")
        r = self.wait(run["run_id"])
        self.assertEqual(r["state"], "succeeded", r.get("error"))
        items = r["result"]["data"]["items"]
        self.assertEqual([i["value"] for i in items if i["kind"] == "count"], [1])
        box = next(i for i in items if i["kind"] == "detection")
        self.assertEqual((box["label"], box["bbox"], box["model_ref"]["runtime"]), ("widget", [44, 22, 84, 42], "onnxruntime"))
        # video: the same box at the same place in every frame → 1 distinct target
        vp = self.tmp / "clip.mp4"
        vw = self.cv2.VideoWriter(str(vp), self.cv2.VideoWriter_fourcc(*"mp4v"), 10, (128, 64))
        for i in range(30):
            vw.write(np.full((64, 128, 3), 100 + i, np.uint8))
        vw.release()
        vin = self.svc.register_path(str(vp))
        self.svc.put_task(self.task("t_wv", vin["input_id"], kind="video", scope="unique_tracks"))
        vout = self.svc.make_plan("t_wv")
        trk = next(n for n in vout["plan"]["nodes"] if n["block"] == "track.video")
        self.assertEqual((vout["readiness"]["state"], trk["params"]["detector"], trk["model"]["runtime"]), ("ready", "hf", "onnxruntime"))
        vrun, _ = self.svc.start_run(vout["plan"]["plan_id"], 1, "cmd_w2")
        vr = self.wait(vrun["run_id"])
        self.assertEqual(vr["state"], "succeeded", vr.get("error"))
        self.assertEqual([i["value"] for i in vr["result"]["data"]["items"] if i["kind"] == "count"], [1])
        # the same file was registered again with another class mapping — the old plan stops instead of 'succeeding' with 0
        self.svc.install_extra_model({"path": self.src, "concept": "gadget", "label_map": {"gadget": "gadget"}})
        run5, _ = self.svc.start_run(out["plan"]["plan_id"], 1, "cmd_w5")
        r5 = self.wait(run5["run_id"])
        self.assertEqual((r5["state"], r5["error"]["code"]), ("failed", "model_changed"))
        self.svc.install_extra_model({"path": self.src, "concept": "widget", "label_map": {"gadget": "widget"}})      # same name, but it points to a different class
        run6, _ = self.svc.start_run(out["plan"]["plan_id"], 1, "cmd_w6")
        r6 = self.wait(run6["run_id"])
        self.assertEqual((r6["state"], r6["error"]["code"]), ("failed", "model_changed"))
        self.svc.install_extra_model({"path": self.src, "concept": "widget"})
        # if the stored file is not the one from registration, it is not run (an unchecked file)
        other = make_model(self.tmp / "other.onnx", raw_out([(10, 10, 4, 4, 0, 0.9)], 2), names=["widget", "gadget"])
        stored = Path(ml.status(rec)["weights_path"])
        data = Path(other).read_bytes()
        stored.write_bytes(data + b"\0" * (rec["bytes"] - len(data)) if len(data) <= rec["bytes"] else data[:rec["bytes"]])
        run3, _ = self.svc.start_run(out["plan"]["plan_id"], 1, "cmd_w3")
        r3 = self.wait(run3["run_id"])
        self.assertEqual((r3["state"], r3["error"]["code"]), ("failed", "model_changed"))
        self.svc.remove_extra_model(d["card_id"])
        run4, _ = self.svc.start_run(out["plan"]["plan_id"], 1, "cmd_w4")
        self.assertEqual(self.wait(run4["run_id"])["error"]["code"], "model_weights_missing")


    def test_plans_survive_many_classes_and_an_odd_license_stamp(self):
        names = [f"thing{chr(97 + i // 26)}{chr(97 + i % 26)}" for i in range(300)]              # 300 classes — the plan's quality description does not exceed the character limit
        big = make_model(self.tmp / "big.onnx", raw_out([(32, 32, 20, 10, 7, 0.9)], 300, rows=400), names=names, meta={"license": "MIT https://[x"})
        with self.assertRaises(Exception) as cm:
            self.svc.install_extra_model({"path": big, "concept": names[7]})                      # the notation cannot be confirmed as a permissive license — notice
        self.assertEqual(cm.exception.code, "consent_required")
        d = self.svc.install_extra_model({"path": big, "concept": names[7], "consent": {"license_notice_unclear": bound_ack(cm.exception.details["notice"])}})["detector"]
        self.assertEqual((len(d["classes"]), d["license"], d["license_entry"]["commercial_use"], d["license_entry"]["evidence"]), (300, None, "unknown", []))
        inp = self.svc.register_path(str(self.tmp / "photo.png"))
        t = self.task("t_big", inp["input_id"])
        t["roles"][0]["concept"] = names[7]
        self.svc.put_task(t)
        out = self.svc.make_plan("t_big")
        self.assertEqual(out["readiness"]["state"], "ready", out["readiness"])
        self.assertLess(len(out["plan"]["quality"]["scope"]), 2000)
        self.assertIn(KO["EndToEnd.test_plans_survive_many_classes_and_an_odd_license_stamp.1"], out["plan"]["quality"]["scope"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
