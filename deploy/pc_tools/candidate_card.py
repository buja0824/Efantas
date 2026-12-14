"""candidate_card.py — **registers a training artifact (cosine head) as a model card**.

Only when the flywheel's artifacts enter the library by **the same path** as other models do the list · detail · license gates
apply to them unchanged. A head attached to a query npz without a card does not
show up in the library.

  python3 candidate_card.py --candidate …/derived/g6/candidate_head.json [--group riding] [--register]
  python3 candidate_card.py --self-test

What becomes a card and what does not
- `kind=head`  → registered. It is **trained weights**, so the source · input hashes · selection grounds are kept on the card
- `kind=clip`  → not registered. It is prompt sentences, not a training artifact, and the encoder card already exists
- `kind=geometry` → not registered. It is a code rule

License: with the encoder card as `parent_card`, it **inherits the grade** (trained with a test_only encoder → test_only).
Since it was trained on our own data, the license itself is `efantas-proprietary`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "jetson_active"))
import model_registry as R  # noqa: E402
from tasks import i18n  # noqa: E402  (standard-library-only module — the card's texts are the source text: a card is a stored record)

REGISTERABLE = {"head": "cosine_head"}          # candidate kind → model family


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def card_from_candidate(cand: dict, group: str = "riding") -> dict:
    """Build the card regardless of approval — a card is an **inventory record**; the deployment gate is separate.
    The approval fact (`approved_by`) is kept on the card as-is."""
    kind = cand.get("kind")
    if kind not in REGISTERABLE:
        raise SystemExit(i18n.t("candidate_card.card_from_candidate.not_registered", kind=repr(kind), kinds=', '.join(REGISTERABLE)))
    enc = cand.get("encoder") or {}
    parent = enc.get("encoder_card")
    derived = Path(cand.get("inputs", {}).get("derived") or "").expanduser()
    hp = derived / (cand.get("head_file") or "")
    if not hp.exists():
        raise SystemExit(i18n.t("candidate_card.card_from_candidate.head_missing", path=str(hp)))
    got = _sha(hp)
    want = cand.get("head_sha")
    if want and got[:len(want)] != want[:len(want)]:
        raise SystemExit(i18n.t("candidate_card.card_from_candidate.hash_mismatch", want=str(want), got=str(got[:len(want)])))
    labels = list((cand.get("prompts") or {}).keys()) or [group, f"not_{group}"]
    name = f"{group}_{cand['candidate_id']}"
    card = R.new_card(
        source="local_training", name=name, license="efantas-proprietary",
        family=REGISTERABLE[kind], task="aux-state-classification",
        classes=labels, parent_card=parent,
        io_contract={
            "input": i18n.source_text(i18n.Msg("candidate_card.card_from_candidate.io_input", dim=str(enc.get('embed_dim', 512)))),
            "output": f"softmax(scale · W_norm @ e_norm) → {labels}",
            "crop_variant": cand.get("variant"), "scale": cand.get("scale", 100.0),
            "tau": cand.get("tau"), "delta": cand.get("delta"),
            "preprocess": enc.get("preprocess"), "image_size": enc.get("image_size"),
            "encoder_card": parent, "encoder_engine_sha256": enc.get("engine_sha256"),
            "note": i18n.source_text(i18n.Msg("candidate_card.card_from_candidate.io_note")),
        },
        provenance={
            "trainer": i18n.source_text(i18n.Msg("candidate_card.card_from_candidate.trainer")),
            "derived": str(derived), "inputs": cand.get("inputs"),
            "scorer_version": cand.get("scorer_version"),
            "selected_on": cand.get("selected_on"), "test_sources": (cand.get("inputs") or {}).get("test_sources"),
            "candidate_id": cand["candidate_id"], "aux_group": group,
            "head_file": cand.get("head_file"), "head_sha256": got,
        },
        metrics=cand.get("selection_metrics") or {},
        known_limits=[
            i18n.source_text(i18n.Msg("candidate_card.card_from_candidate.encoder_bound", parent=str(parent))),
            i18n.source_text(i18n.Msg("candidate_card.card_from_candidate.variant_only", variant=str(cand.get('variant')))),
        ] + ([] if cand.get("approved_by") else [i18n.source_text(i18n.Msg("candidate_card.card_from_candidate.unapproved"))]),
        adapter=REGISTERABLE[kind],
        note=i18n.source_text(i18n.Msg("candidate_card.card_from_candidate.card_note", group=str(group))),
    )
    card["approved_by"] = cand.get("approved_by")
    card["artifacts"] = {"head": str(hp), "sha256": got, "shape": [len(labels), enc.get("embed_dim", 512)]}
    return card


def self_test():
    import json as _fx_json
    from pathlib import Path as _FxPath
    KO = _fx_json.loads((_FxPath(__file__).resolve().parent / "fixtures" / "ko" / (_FxPath(__file__).stem + ".json")).read_text(encoding="utf-8"))   # Korean test inputs
    import tempfile
    import numpy as np
    ok = True
    def chk(name, got, want):
        nonlocal ok
        if got != want: ok = False; print(f"  FAIL {name}: {got} != {want}")
        else: print(f"  ok   {name}: {got}")
    td = Path(tempfile.mkdtemp(prefix="candcard_"))
    np.savez(td / "riding_head.npz", riding_emb=np.zeros((2, 512), np.float32))
    sha = _sha(td / "riding_head.npz")
    cand = {"kind": "head", "candidate_id": "head_c0.3_0.5_t0.5_d0.0", "variant": "c0.3_0.5",
            "tau": 0.5, "delta": 0.0, "scale": 100.0, "head_file": "riding_head.npz", "head_sha": sha[:16],
            "prompts": {"riding": ["a"], "not_riding": ["b"]},
            "encoder": {"encoder_card": "hf:openai/clip-vit-base-patch32", "preprocess": "clip_u8",
                        "image_size": 224, "engine_sha256": "abc"},
            "inputs": {"derived": str(td), "test_sources": ["taipei1"]},
            "scorer_version": "v1", "selected_on": "validation", "selection_metrics": {"acc": 0.9}}
    c = card_from_candidate(cand)
    chk("card id", c["card_id"], "local_training:riding_head_c0.3_0.5_t0.5_d0.0")
    chk("family · adapter", (c["family"], c["adapter"]), ("cosine_head", "cosine_head"))
    chk("classes are the candidate's labels", c["classes"], ["riding", "not_riding"])
    chk("the encoder is the parent card", c["parent_card"], "hf:openai/clip-vit-base-patch32")
    chk("weight hash recorded", c["artifacts"]["sha256"], sha)
    chk("input hash · test original kept", c["provenance"]["test_sources"], ["taipei1"])
    chk("unapproved remains a limit", any(KO["self_test.8"] in x for x in c["known_limits"]), True)
    chk("encoder dependence as a limit", any(KO["self_test.10"] in x for x in c["known_limits"]), True)
    # tampered weights are rejected
    np.savez(td / "riding_head.npz", riding_emb=np.ones((2, 512), np.float32))
    try:
        card_from_candidate(cand); chk("tampered head refused", KO["self_test.12"], KO["self_test.13"])
    except SystemExit as e:
        chk("tampered head refused", KO["self_test.15"] in str(e), True)
    for k in ("clip", "geometry"):
        try:
            card_from_candidate({**cand, "kind": k}); chk(f"{k} candidate refused", KO["self_test.17"], KO["self_test.18"])
        except SystemExit as e:
            chk(f"{k} candidate refused", KO["self_test.20"] in str(e), True)
    print("self-test", "ok" if ok else "FAILED")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--self-test", action="store_true")
    if "--self-test" in sys.argv:
        return self_test()
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--group", default="riding")
    ap.add_argument("--register", action="store_true", help="save to the registry (without it, only print the card)")
    a = ap.parse_args()
    card = card_from_candidate(json.loads(Path(a.candidate).expanduser().read_text(encoding="utf-8")), a.group)
    if a.register:
        f = R.save(card)
        print(f"✓ card registered: {card['card_id']} → {f}")
        print(f"  tier {card['license_tier']} (inherited from parent {card['parent_card']}) · adapter {card['adapter']} · approved by {card['approved_by']}")
        for w in card["known_limits"]:
            print(f"  limit: {w}")
    else:
        print(json.dumps(card, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
