"""
CV model library Test Module (minimal) — automatically checks whether a card is compatible with our pipeline (export adapter → TRT → runner layer).
Runs ahead of registration (`model_registry.py register`) and deployment (`fetch_deploy`), and the result is kept in the card's `compat` field.

Checks (each ok / warn / fail):
  common  license present·grade (fail if blocked, warn for test_only), family is a known family, task matches, no known_issue,
          io_contract.preprocess is a value the runner knows, detectors have non-empty classes
  hf      load the HF config → architectures are of an adapter family (CLIPModel / RTDetrForObjectDetection …) and not in KNOWN_ISSUES,
          clip: vision_config.image_size matches io_contract · rtdetr: number of id2label == number of classes
  local   artifacts.onnx exists → ONNX graph check (1 input of rank 4, dtype float32/uint8, H/W match io_contract.input_hw, detector outputs ≥ 2)
  --deep  actually exports the hf card (runs the adapter, tens of seconds) and compares reference outputs with onnxruntime (cosine / detection match)
  --device HOST  whether the card's engine file exists on the device (ssh)

  python model_test.py hf:openai/clip-vit-base-patch16 [--deep] [--device user@<device address>]
  python model_test.py --all
"""
from __future__ import annotations
import argparse
import json
import sys
import time
from pathlib import Path

import model_registry as R
from tasks import i18n  # standard-library-only module

# The check messages are kept in the card (compat) and the registration API also runs these checks inside the request, so they are the
# source text whatever language the caller uses. fmt() is for people (console · job lines) and follows i18n.t.

HERE = Path(__file__).resolve().parent
KNOWN_PREPROCESS = {"clip", "clip_u8", "rtdetr_hf", "rtdetr_hf_u8", "rtdetr_tao", "owlvit"}
ADAPTER_ARCH = {"clip": ("CLIPModel",), "rtdetr": ("RTDetrForObjectDetection", "RtDetrV2ForObjectDetection"),
                "owlvit": ("OwlViTForObjectDetection", "Owlv2ForObjectDetection")}


def _c(name: str, status: str, msg: str = "") -> dict:
    return {"name": name, "status": status, "msg": msg}


def check_common(card: dict) -> list[dict]:
    out = []
    lic, tier = card.get("license"), card.get("license_tier")
    out.append(_c("license", "fail" if not lic else ("warn" if tier == "test_only" else "ok"),
                  f"{lic} → {tier}" + (i18n.source_text(i18n.Msg("model_test.check_common.test_only")) if tier == "test_only" else "")
                  if lic else i18n.source_text(i18n.Msg("model_test.check_common.no_license"))))
    fam = card.get("family")
    out.append(_c("family", "ok" if fam in R.TASK_BY_FAMILY else "fail",
                  f"{fam}" + ("" if fam in R.TASK_BY_FAMILY else i18n.source_text(i18n.Msg("model_test.check_common.unknown_family")))))
    if fam and card.get("task") and R.TASK_BY_FAMILY.get(fam) and card["task"] not in (R.TASK_BY_FAMILY[fam], "zero-shot-image-classification", "object-detection", "image-embedding", "open-vocab-detection", "zero-shot-object-detection"):
        out.append(_c("task", "warn", f"{card['task']} ≠ {R.TASK_BY_FAMILY[fam]}"))
    else:
        out.append(_c("task", "ok", str(card.get("task"))))
    out.append(_c("known_issue", "fail" if card.get("known_issue") else "ok", card.get("known_issue") or ""))
    pre = (card.get("io_contract") or {}).get("preprocess")
    out.append(_c("preprocess", "ok" if pre in KNOWN_PREPROCESS else "warn",
                  f"{pre}" + ("" if pre in KNOWN_PREPROCESS else i18n.source_text(i18n.Msg("model_test.check_common.unknown_preprocess", known=str(sorted(KNOWN_PREPROCESS)))))))
    task = card.get("task") or ""
    open_vocab = fam == "owlvit" or "zero-shot" in task or "open-vocab" in task
    if task.endswith("detection") and not open_vocab:          # an open-vocabulary detector (OWL) normally has no fixed classes
        n = len(card.get("classes") or [])
        out.append(_c("classes", "ok" if n else "fail", i18n.source_text(i18n.Msg("model_test.check_common.n_classes", n=str(n))) if n
                      else i18n.source_text(i18n.Msg("model_test.check_common.no_classes"))))
    elif open_vocab:
        out.append(_c("classes", "ok", i18n.source_text(i18n.Msg("model_test.check_common.open_vocab"))))
    if card.get("source") == "hf" and fam not in R.EXPORT_ADAPTERS:
        out.append(_c("export_adapter", "fail", i18n.source_text(i18n.Msg("model_test.check_common.no_export_adapter", family=str(fam),
                                                                              current=str(sorted(R.EXPORT_ADAPTERS))))))
    return out


def check_hf(card: dict) -> list[dict]:
    out = []
    hf_id = card.get("hf_id") or card.get("name")
    try:
        from transformers import AutoConfig
        cfg = AutoConfig.from_pretrained(hf_id)
    except Exception as e:
        return [_c("hf_config", "fail", i18n.source_text(i18n.Msg("model_test.check_hf.config_failed", etype=str(type(e).__name__), error=str(str(e)[:120]))))]
    archs = list(getattr(cfg, "architectures", None) or [])
    fam = card.get("family")
    want = ADAPTER_ARCH.get(fam, ())
    out.append(_c("architecture", "ok" if any(a in want for a in archs) else "warn",
                  f"{archs}" + ("" if any(a in want for a in archs) else i18n.source_text(i18n.Msg("model_test.check_hf.unexpected_arch", family=str(fam), want=str(want))))))
    bad = [a for a in archs if a in R.KNOWN_ISSUES]
    if bad:
        out.append(_c("known_arch", "fail", f"{bad[0]}: {R.KNOWN_ISSUES[bad[0]]}"))
    io = card.get("io_contract") or {}
    if fam == "clip":
        vc = getattr(cfg, "vision_config", None)
        size = getattr(vc, "image_size", None) if vc is not None else None
        out.append(_c("image_size", "ok" if size and (not io.get("image_size") or io["image_size"] == size) else "warn", f"config {size} / card {io.get('image_size')}"))
        out.append(_c("projection", "ok" if getattr(cfg, "projection_dim", None) else "warn", f"projection_dim {getattr(cfg, 'projection_dim', None)}"))
    elif fam == "rtdetr":
        id2label = getattr(cfg, "id2label", None) or {}
        n_cls = len(card.get("classes") or [])
        out.append(_c("id2label", "ok" if id2label and len(id2label) == n_cls else "fail", f"config {len(id2label)} / card classes {n_cls}"))
    archs = (card.get("provenance") or {}).get("architectures") or []
    if any("RTDetrV2" in a or "RtDetrV2" in a for a in archs):
        out.append({"name": "determinism", "status": "warn",
                       "msg": i18n.source_text(i18n.Msg("model_test.check_hf.rtdetr_v2"))})

    return out


def check_onnx(card: dict) -> list[dict]:
    art = (card.get("artifacts") or {}).get("onnx")
    if not art:
        return [_c("artifacts", "fail", i18n.source_text(i18n.Msg("model_test.check_onnx.no_artifact")))]
    p = Path(art) if Path(art).is_absolute() else HERE.parents[1] / art
    if not p.exists():
        return [_c("artifacts", "fail", i18n.source_text(i18n.Msg("model_test.check_onnx.no_file", path=str(p))))]
    out = [_c("artifacts", "ok", f"{p.name} {p.stat().st_size / 1e6:.0f}MB")]
    try:
        import onnx
        m = onnx.load(str(p), load_external_data=False)
        ins = [(i.name, onnx.TensorProto.DataType.Name(i.type.tensor_type.elem_type), [d.dim_value or d.dim_param for d in i.type.tensor_type.shape.dim]) for i in m.graph.input]
        outs = [o.name for o in m.graph.output]
    except Exception as e:
        return out + [_c("onnx_graph", "fail", i18n.source_text(i18n.Msg("model_test.check_onnx.parse_failed", etype=str(type(e).__name__), error=str(str(e)[:120]))))]
    out.append(_c("onnx_inputs", "ok" if len(ins) == 1 and len(ins[0][2]) == 4 else "fail", f"{ins}"))
    if ins:
        name, dt, shape = ins[0]
        out.append(_c("onnx_dtype", "ok" if dt in ("FLOAT", "UINT8") else "fail", dt))
        hw = (card.get("io_contract") or {}).get("input_hw")
        if hw and len(shape) == 4:
            got = (shape[1], shape[2]) if dt == "UINT8" and shape[-1] == 3 else (shape[2], shape[3])
            out.append(_c("input_hw", "ok" if list(got) == list(hw) else "fail", f"ONNX {list(got)} / io_contract {hw}"))
    if (card.get("task") or "").endswith("detection"):
        out.append(_c("onnx_outputs", "ok" if len(outs) >= 2 else "fail",
                      f"{outs}" + ("" if len(outs) >= 2 else i18n.source_text(i18n.Msg("model_test.check_onnx.few_outputs")))))
    else:
        out.append(_c("onnx_outputs", "ok" if len(outs) >= 1 else "fail", f"{outs}"))
    return out


def check_deep(card: dict) -> list[dict]:
    """hf cards: actual export (adapter) → reference comparison with onnxruntime. Tens of seconds to minutes."""
    if card.get("source") != "hf":
        return [_c("deep", "warn", i18n.source_text(i18n.Msg("model_test.check_deep.hf_only")))]
    try:
        from fetch_deploy import export_model
        import numpy as np
        import onnxruntime as ort
        t0 = time.time()
        onnx_p, ref_p, meta = export_model(card["hf_id"], card["family"])
        d = np.load(ref_p)
        s = ort.InferenceSession(str(onnx_p), providers=["CPUExecutionProvider"])
        outs = s.run(None, {s.get_inputs()[0].name: d["x"]})
        if card["family"] == "clip":
            a, b = outs[0].ravel(), d["ref"].ravel()
            cos = float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b)))
            return [_c("deep_export", "ok" if cos > 0.99 else "fail", f"cosine {cos:.5f}, {time.time() - t0:.0f}s, {onnx_p.name}")]
        lg, bx = outs[0], outs[1]
        def dets(lg, bx, th=0.5):
            sc = 1 / (1 + np.exp(-lg[0])); cid = sc.argmax(1); conf = sc[np.arange(len(sc)), cid]; m = conf >= th
            return {(int(c), tuple(np.round(b, 2))) for c, b in zip(cid[m], bx[0][m])}
        A, B = dets(d["logits"], d["boxes"]), dets(lg, bx)
        agree = len(A & B) / max(len(A), 1)
        return [_c("deep_export", "ok" if agree >= 0.9 else "fail", i18n.source_text(i18n.Msg("model_test.check_deep.agreement", agree=f"{agree:.0%}", matched=len(A & B),
                                                                                               total=len(A), secs=f"{time.time() - t0:.0f}")))]
    except Exception as e:
        return [_c("deep_export", "fail", f"{type(e).__name__}: {str(e)[:160]}")]


def check_device(card: dict, host: str) -> list[dict]:
    from orchestrator import JETSON_DIR, ssh
    eng = card.get("engines") or {}
    if not eng:
        return [_c("device_engine", "warn", i18n.source_text(i18n.Msg("model_test.check_device.no_engines")))]
    out = []
    for key, name in eng.items():
        have = ssh(host, f"test -f {JETSON_DIR}/{name} && echo yes || echo no", timeout=20).strip()
        out.append(_c("device_engine", "ok" if have == "yes" else "fail",
                      f"{key}: {name} {i18n.source_text(i18n.Msg('model_test.check_device.present')) if have == 'yes' else i18n.source_text(i18n.Msg('model_test.check_device.missing'))}"))
    return out


def check_gguf(card: dict) -> list[dict]:
    """Edge sLLM (GGUF) cards — what is checked is **the file·runtime**, not export·preprocessing·HF config (edge_llm layer, 2026-09-22)."""
    out = []
    lic, tier = card.get("license"), card.get("license_tier")
    out.append(_c("license", "fail" if not lic else ("warn" if tier == "test_only" else "ok"),
                  f"{lic} → {tier}" + (i18n.source_text(i18n.Msg("model_test.check_gguf.test_only")) if tier == "test_only" else "")
                  if lic else i18n.source_text(i18n.Msg("model_test.check_gguf.no_license"))))
    out.append(_c("family", "ok", i18n.source_text(i18n.Msg("model_test.check_gguf.family"))))
    out.append(_c("task", "ok" if card.get("task") == "text-generation" else "warn", str(card.get("task"))))
    out.append(_c("known_issue", "fail" if card.get("known_issue") else "ok", card.get("known_issue") or ""))
    io = card.get("io_contract") or {}
    files = {f.get("name"): f for f in (io.get("files") or [])}
    f = io.get("file")
    if not f or (files and f not in files):
        out.append(_c("gguf_file", "fail", i18n.source_text(i18n.Msg("model_test.check_gguf.no_file", candidates=str(list(files)[:5])))))
    else:
        sz = (files.get(f) or {}).get("size_mb")
        out.append(_c("gguf_file", "ok", f"{f}" + (f" ({sz}MB)" if sz else "")))
        if sz and sz > 6000:
            out.append(_c("size", "warn", i18n.source_text(i18n.Msg("model_test.check_gguf.too_big", size=str(sz)))))
    out.append(_c("runtime", "ok" if io.get("runtime") == "llama-server" else "warn", str(io.get("runtime"))))
    return out


def check_card(card: dict, deep: bool = False, device: str | None = None) -> dict:
    if card.get("family") == "gguf":
        checks = check_gguf(card)
        ok = not any(c["status"] == "fail" for c in checks)
        return {"ok": ok, "checks": checks, "date": R.now_iso(), "deep": False, "warnings": sum(1 for c in checks if c["status"] == "warn")}
    checks = check_common(card)
    checks += check_hf(card) if card.get("source") == "hf" else check_onnx(card)
    if deep:
        checks += check_deep(card)
    if device:
        checks += check_device(card, device)
    ok = not any(c["status"] == "fail" for c in checks)
    return {"ok": ok, "checks": checks, "date": R.now_iso(), "deep": bool(deep), "warnings": sum(1 for c in checks if c["status"] == "warn")}


def fmt(card_id: str, res: dict) -> str:
    mark = {"ok": "✓", "warn": "△", "fail": "✗"}
    lines = [i18n.t("model_test.fmt.header", verdict=i18n.Msg("model_test.fmt.compatible") if res['ok'] else i18n.Msg("model_test.fmt.incompatible"),
                    card_id=str(card_id), warnings=str(res['warnings']))]
    lines += [f"   {mark[c['status']]} {c['name']:<14} {c['msg']}" for c in res["checks"]]
    return "\n".join(lines)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("card_id", nargs="?", default=None)
    ap.add_argument("--all", action="store_true", help="all registry cards")
    ap.add_argument("--deep", action="store_true")
    ap.add_argument("--device", default=None, metavar="HOST")
    ap.add_argument("--save", action="store_true", help="save the result in the card's compat field")
    a = ap.parse_args()
    cards = R.list_cards() if a.all else [R.load(a.card_id) or (R.hf_card(a.card_id.split(":", 1)[1]) if a.card_id and a.card_id.startswith("hf:") else None)]
    if not cards or cards == [None]:
        sys.exit(i18n.t("server.api_promote.no_card", card_id=str(a.card_id)))
    bad = 0
    for c in cards:
        res = check_card(c, deep=a.deep, device=a.device)
        print(fmt(c["card_id"], res))
        if a.save:
            c["compat"] = res; R.save(c)
        bad += not res["ok"]
    sys.exit(1 if bad else 0)
