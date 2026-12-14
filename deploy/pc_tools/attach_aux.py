"""attach_aux.py — attaches an approved candidate to the query npz as the aux group 'riding'.
  python3 attach_aux.py --npz queries/query_pedestrian_near_vehicle.npz --candidate …/derived/g6/candidate_clip.json [--group riding] [--out …_aux.npz] [--push HOST]

**Both kinds of candidates are attached by the same path** — to the runner both are the same W[2,512] (row-normalized cosine × 100 softmax).
- `kind=clip`  : prompt sentence embeddings (`text_emb`). No training.
- `kind=head`  : **a cosine head trained on collected · reviewed data** (`riding_emb` in `head_file`). It is the output of the data flywheel,
                 and this path is what closes "collect → review → train → approve → deploy" without external training tools (TAO·cvtrain).
- In the npz meta, `aux_groups.<name>` = {candidate_id, source(prompt|trained_head), variant, tau, delta, combine_policy, valid_s, labels, …, approved_by, enabled}
- The array `aux_<name>_emb` [2,512] = the vector of the candidate as is (no recomputation → the same vector as offline scoring). A head is read after checking its stored hash.
- **The aux group name is an argument** (`--group`, default `riding`). Other domains can attach their own aux verdicts by the same path.
  Since the default is `riding`, the array name stays the existing `aux_riding_emb`, so **existing query files keep working as is.**
- Candidates without approval (approved_by) are rejected. --push copies to the Jetson with scp.
Runner: search_inference.py --query <aux npz> [--riding-aux auto|on|off]. Rollback = --riding-aux off or the original npz.
"""
import argparse, json, sys, time
from pathlib import Path
import numpy as np
from tasks import i18n  # standard-library-only module (the server · train_job run this file from deploy/pc_tools)


def _head_weights(cand: dict) -> np.ndarray:
    """Read the trained head weights after checking them against the hash recorded in the candidate — confirms these are the weights used for scoring."""
    import hashlib
    d = Path(cand.get("inputs", {}).get("derived") or "").expanduser()
    hp = d / cand["head_file"]
    if not hp.exists():
        raise ValueError(i18n.t("attach_aux._head_weights.missing", path=str(hp)))
    got = hashlib.sha256(hp.read_bytes()).hexdigest()
    want = cand.get("head_sha")
    if want and got[:len(want)] != want[:len(want)]:
        raise ValueError(i18n.t("attach_aux._head_weights.hash_mismatch", want=str(want), got=str(got[:len(want)])))
    W = np.load(str(hp))["riding_emb"].astype(np.float32)
    if W.shape != (2, 512):
        raise ValueError(i18n.t("attach_aux._head_weights.bad_shape", shape=str(W.shape)))
    return W


def candidate_weights(cand: dict) -> np.ndarray:
    """Return the W[2,512] the runner uses, regardless of the candidate kind."""
    if cand["kind"] == "clip":
        return np.asarray(cand["text_emb"], np.float32)
    if cand["kind"] == "head":
        return _head_weights(cand)
    raise ValueError(i18n.t("attach_aux.candidate_weights.bad_kind", kind=str(cand['kind'])))


def emb_key(group: str) -> str:
    """npz array name of the aux group. The default group (riding) gets the existing name."""
    return f"aux_{group}_emb"


def aux_block(cand: dict, group: str = "riding", subject: str = "person") -> dict:
    """Approved candidate → the aux_groups.<group> block of the npz meta"""
    return {"enabled": True, "group": group, "candidate_id": cand["candidate_id"],
            # the current runner judges only person tracks (_aux_judge) — a present fact, not a guess.
            # once the domain definition states the subject, that value comes here.
            "subject": subject,
            "source": "trained_head" if cand["kind"] == "head" else "prompt",
            "head_file": cand.get("head_file"), "head_sha": cand.get("head_sha"),
            "variant": cand["variant"], "tau": cand["tau"], "delta": cand["delta"],
            "combine_policy": cand.get("combine_policy", "geo_priority"), "valid_s": cand.get("valid_s", 5.0),
            "labels": list((cand.get("prompts") or {}).keys()) or [group, f"not_{group}"],
            "prompts": cand.get("prompts"), "prompt_set": cand.get("prompt_set"), "text_model": cand.get("text_model"), "encoder": cand.get("encoder"),
            "approved_by": cand.get("approved_by"), "derived": cand.get("inputs", {}).get("derived"), "attached_at": time.strftime("%Y-%m-%d %H:%M:%S")}


def load_candidate(path, allow_unapproved: bool = False) -> dict:
    cand = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    if cand.get("kind") == "clip" and not cand.get("text_emb"):
        raise ValueError(i18n.t("attach_aux.load_candidate.no_text_emb"))
    if cand.get("kind") == "head" and not cand.get("head_file"):
        raise ValueError(i18n.t("attach_aux.load_candidate.no_head_file"))
    if cand.get("kind") not in ("clip", "head"):
        raise ValueError(i18n.t("attach_aux.load_candidate.bad_kind", kind=repr(cand.get('kind'))))
    if not cand.get("approved_by") and not allow_unapproved:     # source text on purpose: the server answers with error_code, and the app matches this Korean prefix only for older servers without it (english-couplings JS01)
        raise ValueError(i18n.source_text(i18n.Msg("attach_aux.load_candidate.unapproved")))
    return cand


def attach_arrays(arrays: dict, cand: dict, group: str = "riding", subject: str = "person") -> dict:
    """Put the aux group into an already opened npz array dict (meta update + aux_<group>_emb). Returns: the updated meta"""
    meta = json.loads(str(arrays["meta"]))
    meta.setdefault("aux_groups", {})[group] = aux_block(cand, group, subject)
    arrays[emb_key(group)] = candidate_weights(cand)
    arrays["meta"] = np.array(json.dumps(meta, ensure_ascii=False))
    return meta


def attach_file(npz_path, candidate, out=None, allow_unapproved: bool = False, group: str = "riding", subject: str = "person") -> tuple[Path, dict]:
    """Attach the aux group to the query npz file and save (in place without out). Returns (path, aux block)"""
    cand = candidate if isinstance(candidate, dict) else load_candidate(candidate, allow_unapproved)
    src = Path(npz_path).expanduser(); arrays = dict(np.load(src))
    meta = attach_arrays(arrays, cand, group, subject)
    dst = Path(out).expanduser() if out else src
    spec = meta
    if isinstance(meta.get("edge"), dict):                     # the meta holds the device's default scene sentence (compile_query.device_edge); the
        from compile_query import server_edge                  # query JSON — what the server restores the search from — holds the server's own
        spec = {**meta, "edge": server_edge(meta["edge"])}     # (made before the npz is written, so a failed import changes neither)
    np.savez(dst, **arrays)
    Path(str(dst)[:-4] + ".json").write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    return dst, meta["aux_groups"][group]


def self_test():
    """Whether prompt candidates and trained heads attach by the same path — zero device · model calls."""
    import json as _fx_json
    from pathlib import Path as _FxPath
    KO = _fx_json.loads((_FxPath(__file__).resolve().parent / "fixtures" / "ko" / (_FxPath(__file__).stem + ".json")).read_text(encoding="utf-8"))   # Korean test inputs
    import tempfile
    ok = True
    def chk(name, got, want):
        nonlocal ok
        if got != want: ok = False; print(f"  FAIL {name}: {got} != {want}")
        else: print(f"  ok   {name}: {got}")
    td = Path(tempfile.mkdtemp(prefix="attach_aux_"))
    Wh = np.eye(2, 512, dtype=np.float32) * 3.0
    np.savez(td / "riding_head.npz", riding_emb=Wh)
    import hashlib
    sha = hashlib.sha256((td / "riding_head.npz").read_bytes()).hexdigest()[:16]
    npz = td / "q.npz"; np.savez(npz, meta=np.array(json.dumps({"query_id": "q", "target_type": "compound"})), person_emb=np.zeros((1, 512), np.float32))
    clip = {"kind": "clip", "candidate_id": "clip_x", "variant": "c0.5_0.8", "tau": 0.5, "delta": 0.0,
            "text_emb": [[1.0] * 512, [2.0] * 512], "approved_by": KO["self_test.1"]}
    head = {"kind": "head", "candidate_id": "head_x", "variant": "c0.3_0.5", "tau": 0.5, "delta": 0.0,
            "head_file": "riding_head.npz", "head_sha": sha, "inputs": {"derived": str(td)}, "approved_by": KO["self_test.2"]}
    _, b1 = attach_file(npz, clip, out=td / "q_clip.npz")
    chk("prompt candidate source", b1["source"], "prompt")
    _, b2 = attach_file(npz, head, out=td / "q_head.npz")
    chk("trained head source", b2["source"], "trained_head")
    z = np.load(td / "q_head.npz")
    chk("head weights unchanged in the npz", (z["aux_riding_emb"].shape, float(z["aux_riding_emb"][0, 0])), ((2, 512), 3.0))
    chk("variant name kept (the runner reads the crop scale here)", b2["variant"], "c0.3_0.5")
    # aux groups with other names attach by the same path — the array name follows the group
    _, b3 = attach_file(td / "q_clip.npz", {**clip, "candidate_id": "clip_load"}, out=td / "q_two.npz", group="carrying_load")
    z2 = np.load(td / "q_two.npz"); m2 = json.loads(str(z2["meta"]))
    chk("second group array", ("aux_carrying_load_emb" in z2.files, "aux_riding_emb" in z2.files), (True, True))
    chk("two groups side by side in meta", sorted(m2["aux_groups"]), ["carrying_load", "riding"])
    chk("group name in the block", b3["group"], "carrying_load")
    chk("subject in the block (a person for now)", (b1["subject"], b3["subject"]), ("person", "person"))
    chk("the base group keeps the existing array name", emb_key("riding"), "aux_riding_emb")
    # changed weights are not attached — only the weights used for scoring
    np.savez(td / "riding_head.npz", riding_emb=Wh * 2)
    try:
        attach_file(npz, head, out=td / "q_bad.npz"); chk("tampered head refused", KO["self_test.13"], KO["self_test.14"])
    except ValueError as e:
        chk("tampered head refused", KO["self_test.16"] in str(e), True)
    try:
        load_candidate_dict = {"kind": "geometry", "candidate_id": "g", "approved_by": KO["self_test.17"]}
        candidate_weights(load_candidate_dict); chk("geometric candidate refused", KO["self_test.19"], KO["self_test.20"])
    except ValueError:
        chk("geometric candidate refused", True, True)
    print("self-test", "ok" if ok else "FAILED")
    return 0 if ok else 1


def main():
    if "--self-test" in sys.argv:
        return self_test()
    ap = argparse.ArgumentParser()
    ap.add_argument("--npz", required=True); ap.add_argument("--candidate", required=True); ap.add_argument("--out", default=None); ap.add_argument("--push", default=None, metavar="HOST")
    ap.add_argument("--group", default="riding", help="auxiliary group name (default riding) — the array is saved as aux_<name>_emb")
    ap.add_argument("--allow-unapproved", action="store_true")
    ap.add_argument("--self-test", action="store_true", help="test attachment of prompts and trained heads (no input needed)")
    a = ap.parse_args()
    try:
        cand = load_candidate(a.candidate, a.allow_unapproved)
    except ValueError as e:
        sys.exit(str(e))
    src = Path(a.npz).expanduser()
    out = Path(a.out).expanduser() if a.out else src.with_name(src.stem + "_aux.npz")
    dst, ag = attach_file(src, cand, out, group=a.group)
    print(i18n.t("attach_aux.main.attached", path=str(dst), key=str(emb_key(a.group)), shape=str(tuple(candidate_weights(cand).shape)),
                 candidate=str(ag['candidate_id']), approved_by=str(ag['approved_by'])))   # train_job keeps this first line in the job history (it runs in the source language)
    if a.push:
        import subprocess
        subprocess.run(["scp", "-q", "-o", "ConnectTimeout=10", str(dst), f"{a.push}:~/projects/Efantas/jetson_alpha/"], check=True); print("pushed →", a.push)


if __name__ == "__main__":
    main()
