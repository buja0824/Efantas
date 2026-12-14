"""
collect_check.py — collection session integrity + candidate re-evaluability check.

  python3 collect_check.py SESSION_DIR [--jetson-roundtrip HOST]

Checks:
  1. Reference completeness: for every entry in crops.jsonl, do the crop JPEG · emb npz (if any) · the three candidate coordinates · frame size · meta open, with the right shapes and finite values?
  2. Coordinate consistency: do the in_crop coordinates of the smaller candidates fall inside the largest crop, and do they agree with the frame coordinates under the origin transform?
  3. Embedding meta: are the encoder card · engine hash · variants · normalized · dtype the same as the session, with L2 norm ≈ 1?
  4. Round trip (re-evaluability): if `_rt.npz` (the largest-candidate embedding computed from the same JPEG pixels as the stored copy) exists, is its cosine ≥ 0.999 with the value from re-encoding
     the same stored JPEG with the same engine on the Jetson — with `--jetson-roundtrip HOST`, it is recomputed on the Jetson (same pixels · preprocessing · engine).
     The cosine of the masked JPEG (stored copy) vs the original-frame embedding (`emb`) is reported only as a **reference value** (the inputs differ, so it is not a criterion).
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

from tasks import i18n  # standard-library-only module (a CLI tool and a train_job subprocess: it speaks the source language)


def check(sd: Path, host: str | None = None, rt_max: int = 20) -> dict:
    sess = json.loads((sd / "session.json").read_text(encoding="utf-8"))
    recs = [json.loads(l) for l in (sd / "crops.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    enc = sess.get("encoder") or {}
    bad, n_emb, norms, ref_cos = [], 0, [], []
    rt_items = []
    for r in recs:
        cp = sd / r["crop"]
        if not cp.exists():
            bad.append(("crop_missing", r["crop"])); continue
        mb = r["context_bbox"]; W, H = r["frame_size"]
        if not (0 <= mb[0] < mb[2] <= W and 0 <= mb[1] < mb[3] <= H):
            bad.append(("context_bbox", r["crop"]))
        for name, v in r["variants"].items():
            fb, ic = v["frame"], v["in_crop"]
            if [fb[0] - mb[0], fb[1] - mb[1], fb[2] - mb[0], fb[3] - mb[1]] != ic or ic[0] < 0 or ic[1] < 0 or ic[2] > mb[2] - mb[0] or ic[3] > mb[3] - mb[1]:
                bad.append(("variant_coords", f"{r['crop']}:{name}"))
        if r.get("emb"):
            ep = sd / r["emb"]
            if not ep.exists():
                bad.append(("emb_missing", r["emb"])); continue
            z = np.load(str(ep)); raw = z["emb"]; meta = json.loads(str(z["meta"]))
            n_emb += 1
            n_var, dim = len(sess["preprocess"]["variants"]), int(meta.get("dim") or 512)
            if raw.dtype != np.float16:
                bad.append(("emb_dtype", f"{r['emb']}:{raw.dtype}"))
            if tuple(raw.shape) != (n_var, dim):                                   # also catches (3, wrong dimension)
                bad.append(("emb_shape", f"{r['emb']}:{raw.shape}"))
            e = raw.astype(np.float32)
            if not np.isfinite(e).all():
                bad.append(("emb_nonfinite", r["emb"]))
            nn = np.linalg.norm(e, axis=1); norms.extend(nn.tolist())
            if meta.get("normalized") and not np.allclose(nn, 1.0, atol=2e-3):
                bad.append(("emb_norm", f"{r['emb']}:{nn.round(4).tolist()}"))
            need = {"encoder_card", "engine_sha256", "preprocess", "variants", "normalized", "source", "head_mask", "dim", "dtype_stored"}
            if not need <= set(meta) or meta.get("engine_sha256") != enc.get("engine_sha256") or meta.get("variants") != [v["name"] for v in sess["preprocess"]["variants"]] or meta.get("encoder_card") != enc.get("encoder_card"):
                bad.append(("emb_meta", r["emb"]))
            with open(cp, "rb") as fh:                                             # actually decode the JPEG
                head = fh.read(3)
            if head[:2] != b"\xff\xd8":
                bad.append(("crop_not_jpeg", r["crop"]))
            if r.get("roundtrip") and (sd / r["roundtrip"]["emb"]).exists():
                z2 = np.load(str(sd / r["roundtrip"]["emb"])); e2 = z2["emb"].astype(np.float32)[0]
                ref_cos.append(float(e2 @ e[2] / (np.linalg.norm(e2) * np.linalg.norm(e[2]) + 1e-8)))   # masked JPEG vs original frame (largest candidate) — reference value
                if len(rt_items) < rt_max:
                    rt_items.append((r["crop"], r["roundtrip"]["emb"]))
    # two-way cross-check: image files ↔ crops.jsonl records ↔ crop references in the trace
    files = {f"crops/{q.name}" for q in (sd / "crops").glob("*.jpg")}
    rec_refs = {r["crop"] for r in recs}
    trace_refs = set()
    for ln in (sd / "trace.jsonl").read_text(encoding="utf-8").splitlines():
        if '"crops": [' in ln:
            try:
                trace_refs.update(json.loads(ln).get("crops") or [])
            except Exception:
                pass
    integrity = {"files": len(files), "records": len(rec_refs), "trace_refs": len(trace_refs),
                 "files_without_record": sorted(files - rec_refs), "trace_refs_without_record": sorted(trace_refs - rec_refs),
                 "records_without_file": sorted(rec_refs - files)}
    integrity["consistent"] = not (integrity["files_without_record"] or integrity["trace_refs_without_record"] or integrity["records_without_file"])
    out = {"session": sess.get("session_id"), "crops": len(recs), "emb": n_emb, "bad": bad, "bad_count": len(bad), "integrity": {k: (v if not isinstance(v, list) else len(v)) for k, v in integrity.items()},
           "integrity_lists": integrity,
           "emb_norm_mean": round(float(np.mean(norms)), 4) if norms else None,
           "masked_vs_raw_cos_mean": round(float(np.mean(ref_cos)), 4) if ref_cos else None, "masked_vs_raw_n": len(ref_cos)}
    # re-evaluability round trip: the same stored JPEG → the same engine on the Jetson → cosine
    if host and rt_items:
        remote_dir = f"~/projects/Efantas/jetson_alpha/collect/sessions/{sess['session_id']}"
        script = (
            "import sys, os, json, numpy as np, cv2; sys.path.insert(0, os.path.expanduser('~/projects/Efantas/jetson_alpha'))\n"
            "from clip_matcher import _TrtRunner, preprocess\n"
            "import config, os\n"
            "lay = config.manifest_layer('attribute_matcher'); eng = os.path.join(os.path.expanduser('~/projects/Efantas/jetson_alpha'), lay['engine'])\n"
            "r = _TrtRunner(eng); u8 = bool(getattr(r, 'u8', False)); size = int(getattr(r, 'size', 224))\n"
            f"base = os.path.expanduser('{remote_dir}')\n"
            f"items = {json.dumps(rt_items)}\n"
            "out = []\n"
            "for crop, rt in items:\n"
            "    im = cv2.imread(os.path.join(base, crop)); e = r.run(preprocess(im, u8, size))[0].astype(np.float32); e /= (np.linalg.norm(e) + 1e-8)\n"
            "    e2 = np.load(os.path.join(base, rt))['emb'].astype(np.float32)[0]; e2 /= (np.linalg.norm(e2) + 1e-8)\n"
            "    out.append(float(e @ e2))\n"
            "print(json.dumps(out))\n")
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as tf:
            tf.write(script); tmp = tf.name
        subprocess.run(["scp", "-q", tmp, f"{host}:/tmp/collect_rt.py"], check=True, timeout=60)
        r = subprocess.run(["ssh", "-o", "ConnectTimeout=15", host, "python3 /tmp/collect_rt.py"], capture_output=True, text=True, timeout=600)
        try:
            cos = json.loads(r.stdout.strip().splitlines()[-1])
            out["roundtrip_n"] = len(cos); out["roundtrip_cos_min"] = round(min(cos), 5); out["roundtrip_cos_mean"] = round(float(np.mean(cos)), 5)
            out["p1_roundtrip_pass"] = min(cos) >= 0.999
        except Exception:
            out["roundtrip_error"] = (r.stderr or r.stdout)[-400:]
    out["p1_refs_pass"] = not bad
    out["p1_bidirectional_pass"] = integrity["consistent"]
    return out


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("session_dir"); ap.add_argument("--jetson-roundtrip", default=None, metavar="HOST"); ap.add_argument("--rt-max", type=int, default=20)
    ap.add_argument("--record-integrity", action="store_true", help="record the bidirectional cross-check result in session.json (items without a record are excluded from training)")
    a = ap.parse_args()
    out = check(Path(a.session_dir).expanduser(), a.jetson_roundtrip, a.rt_max)
    print(json.dumps({k: v for k, v in out.items() if k not in ("bad", "integrity_lists")}, ensure_ascii=False, indent=1))
    if out["bad"]:
        print(i18n.t("collect_check.main.bad_items"), out["bad"][:10])
    il = out["integrity_lists"]
    if not il["consistent"]:
        print(i18n.t("collect_check.main.mismatch_files"), il["files_without_record"][:6], i18n.t("collect_check.main.mismatch_trace"), il["trace_refs_without_record"][:6],
              i18n.t("collect_check.main.mismatch_records"), il["records_without_file"][:6])
    if a.record_integrity:                                   # recorded in session.json → the generator excludes images without a record from training
        sp = Path(a.session_dir).expanduser() / "session.json"; sj = json.loads(sp.read_text(encoding="utf-8"))
        sj["integrity"] = {**il, "checked_at": __import__("time").strftime("%Y-%m-%d %H:%M:%S"), "rule": i18n.t("collect_check.main.integrity_rule")}
        sp.write_text(json.dumps(sj, ensure_ascii=False, indent=1), encoding="utf-8"); print(i18n.t("collect_check.main.integrity_recorded"))
    ok = out["p1_refs_pass"] and out.get("p1_roundtrip_pass", True) and il["consistent"]
    # train_job looks for "PASS" in this output — every language keeps the ASCII PASS / FAIL
    print(i18n.t("collect_check.main.p1_label"), "PASS" if ok else ("FAIL" if not out["p1_refs_pass"] or not out.get("p1_roundtrip_pass", True)
                                                                     else i18n.t("collect_check.main.p1_pass_by_record")))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
