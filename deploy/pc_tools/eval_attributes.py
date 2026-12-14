"""
Quantitative evaluation of the attribute matcher — measures the accuracy of our VOCAB (groups · templates · region crops) on labeled pedestrian attribute datasets.

Reproduces the edge's verdict rule on the PC: target bbox (= the whole image) → region crop (REGION_FRAC: full/upper/head)
→ CLIP image embedding (same HF model, fp32) → softmax against each group's label prompts (logit_scale 100) → argmax.
A dataset adapter only has to yield (image path, {group: true label}), so PA-100K / PETA / our own labeled CSV all use the same code.

  python eval_attributes.py --dataset pa100k --root ~/datasets/PA-100K --n 2000 --model flavour/CLIP-ViT-B-16-DataComp.XL-s13B-b90K
  python eval_attributes.py --dataset csv --csv labels.csv --root images/ --n 500
      csv columns: path,<group>,<group>,...  (values are VOCAB label strings; blank means excluded from evaluation)

Output: a per-group accuracy · confusion summary JSON + a Markdown table (for pasting into docs). Results are saved per model · dataset in registry/eval/.
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import time
from pathlib import Path

import numpy as np
try:
    import cv2                      # for reproducing the edge preprocessing (imported before torch)
except Exception:               # noqa: BLE001
    cv2 = None

from compile_query import VOCAB_PERSON, VOCAB_VEHICLE
from tasks import i18n  # standard-library-only module (a CLI tool: it speaks the source language)

# same as the edge's clip_matcher.REGION_FRAC (fraction from the top of the person bbox)
REGION_FRAC = {"full": 1.0, "upper": 0.55, "head": 0.35}
LOGIT_SCALE = 100.0
EVAL_DIR = Path(__file__).resolve().parent / "registry" / "eval"


# ── dataset adapters: list of (image path, {group: true label}) ───────────────────────
def adapter_csv(csv_path: Path, root: Path) -> list[tuple[Path, dict]]:
    rows = []
    with open(csv_path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            labels = {g: r[g].strip() for g in VOCAB_PERSON if r.get(g, "").strip()}
            if labels:
                rows.append((root / r["path"], labels))
    return rows


def adapter_pa100k(root: Path) -> list[tuple[Path, dict]]:
    """PA-100K (26 binary attributes). Only those overlapping our VOCAB: gender (Female), headwear (Hat), eyewear (Glasses),
    bag (HandBag/ShoulderBag → 'carrying a handbag', Backpack → 'carrying a backpack', all three 0 → 'carrying nothing').
    root must contain annotation.mat or a converted labels.csv (path,Female,Hat,Glasses,HandBag,ShoulderBag,Backpack)."""
    csv_path = root / "labels.csv"
    if not csv_path.exists():
        raise SystemExit(i18n.t("eval_attributes.adapter_pa100k.no_csv", path=str(csv_path)))
    rows = []
    with open(csv_path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            b = lambda k: r.get(k, "0").strip() in ("1", "1.0", "True", "true")
            labels = {"gender": "woman" if b("Female") else "man",
                      "headwear": "a hat or cap" if b("Hat") else "no hat, bare head",
                      "eyewear": "wearing glasses" if b("Glasses") else "not wearing glasses",
                      "bag": ("carrying a backpack" if b("Backpack") else
                              "carrying a handbag" if (b("HandBag") or b("ShoulderBag")) else "carrying nothing")}
            rows.append((root / r["path"], labels))
    return rows


import io
import re


def _hf_parquet(repo: str, filename: str):
    import pandas as pd
    from huggingface_hub import hf_hub_download
    return pd.read_parquet(hf_hub_download(repo, filename, repo_type="dataset"))


def adapter_pa100k_hf(n: int, seed: int) -> list:
    """The test split of the HF mirror tuandunghcmut/PA-100K (parquet, images embedded). A research dataset — used for evaluation only and not redistributed."""
    df = _hf_parquet("tuandunghcmut/PA-100K", "data/test-00000-of-00001.parquet")
    if n:
        df = df.sample(n=min(n, len(df)), random_state=seed)
    rows = []
    for _, r in df.iterrows():
        b = lambda k: int(r[k]) == 1
        labels = {"gender": "woman" if b("Female") else "man",
                  "headwear": "a hat or cap" if b("Hat") else "no hat, bare head",
                  "eyewear": "wearing glasses" if b("Glasses") else "not wearing glasses",
                  "bag": ("carrying a backpack" if b("Backpack") else
                          "carrying a handbag" if (b("HandBag") or b("ShoulderBag")) else "carrying nothing")}
        rows.append((r["image"]["bytes"], labels))
    return rows


TOP_WORDS = r"(?:shirt|t-shirt|tshirt|top|jacket|coat|hoodie|sweater|blouse|sweatshirt|tank top|polo|vest|cardigan|jersey)"
COLOR_MAP = {"red": "red", "green": "green", "blue": "blue", "yellow": "yellow", "black": "black", "white": "white",
             "orange": "orange", "gray": "gray", "grey": "gray", "pink": "pink", "purple": "purple", "brown": "brown"}
HAIR_MAP = {"black": "black", "brown": "brown", "blond": "blond", "blonde": "blond", "gray": "gray", "grey": "gray",
            "red": "red", "white": "white"}


def adapter_cuhk_hf(n: int, seed: int) -> list:
    """Extracts upper-garment color · hair color from CUHK-PEDES captions by rules and uses them as labels (only captions mentioning a single color). A research dataset."""
    import random as _r
    from huggingface_hub import HfApi
    files = sorted(f for f in HfApi().list_repo_files("MaulikMadhavi/CUHK-PEDES-processed", repo_type="dataset") if f.endswith(".parquet"))
    rng = _r.Random(seed); rng.shuffle(files)
    rows = []
    top_re = re.compile(r"\b(" + "|".join(COLOR_MAP) + r")\b[\w\s,-]{0,25}?\b" + TOP_WORDS + r"\b", re.I)
    hair_re = re.compile(r"\b(" + "|".join(HAIR_MAP) + r")\b[\w\s-]{0,12}?\bhair\b", re.I)
    for f in files:
        df = _hf_parquet("MaulikMadhavi/CUHK-PEDES-processed", f)
        for _, r in df.iterrows():
            texts = list(r["text"]) if hasattr(r["text"], "__iter__") and not isinstance(r["text"], str) else [r["text"]]
            cap = " ".join(map(str, texts))
            labels = {}
            tops = {COLOR_MAP[m.group(1).lower()] for m in top_re.finditer(cap)}
            if len(tops) == 1:
                labels["top_color"] = tops.pop()
            hairs = {HAIR_MAP[m.group(1).lower()] for m in hair_re.finditer(cap)}
            if len(hairs) == 1:
                labels["hair"] = hairs.pop()
            if labels:
                rows.append((r["image"]["bytes"], labels))
        if n and len(rows) >= n * 2:
            break
    rng.shuffle(rows)
    return rows[:n] if n else rows



def adapter_pa100k_hat_hf(n: int, seed: int) -> list:
    """Measures the 'no hat' verdict of the hat type group (headwear_style) with Hat from PA-100K test (2026-10-09).
    For people wearing a hat the type is unknown, so the truth is set to '!no hat, bare head' (not 'no hat') — those rows count only toward the 'no hat' label statistics."""
    df = _hf_parquet("tuandunghcmut/PA-100K", "data/test-00000-of-00001.parquet")
    if n:
        df = df.sample(n=min(n, len(df)), random_state=seed)
    return [(r["image"]["bytes"], {"headwear_style": "!no hat, bare head" if int(r["Hat"]) == 1 else "no hat, bare head"}) for _, r in df.iterrows()]


HAT_TYPES = [("a knit beanie", r"\b(?:beanie|knit(?:ted)? (?:hat|cap)|winter hat|wool(?:en|ly)? (?:hat|cap)|stocking cap|toboggan)s?\b"),
             ("a baseball cap", r"\b(?:baseball (?:cap|hat)|ball ?cap|cap)s?\b(?! sleeve)"),
             ("a brimmed hat", r"\b(?:sun ?hat|straw hat|fedora|bucket hat|cowboy hat|brimmed hat|wide[- ]brim\w*(?: hat)?)s?\b"),
             ("a helmet", r"\bhelmets?\b")]
NO_HAT = r"\b(?:no hat|not wearing (?:a|any) (?:hat|cap)|bare ?head(?:ed)?|without (?:a|any) hat)\b"
ANY_HAT = r"\b(?:hat|cap|beanie|helmet|hood)s?\b(?! sleeve)"
MATERIALS = [("leather", r"\bleather (?:jacket|coat|vest|blazer)s?\b"),
             ("denim", r"\b(?:denim|jean) (?:jacket|coat|vest)s?\b"),
             ("puffer", r"\b(?:puffer|puffy|down|padded|quilted) (?:jacket|coat|vest)s?\b"),
             ("fleece", r"\bfleece(?: jacket| coat| vest| pullover)?s?\b")]


def adapter_cuhk_wear_hf(n: int, seed: int) -> list:
    """Extracts hat type (headwear_style) · outerwear material (outerwear_material) from CUHK-PEDES captions by rules (2026-10-09, a research dataset).
    Only captions mentioning a single type · material are used as truth. If only 'hat' is mentioned without a type, it is set to '!no hat, bare head' (wears a hat).
    Absence from the caption is not taken as 'none' (it may just not be mentioned) — 'no hat' only when the caption states it."""
    import random as _r
    from huggingface_hub import HfApi
    files = sorted(f for f in HfApi().list_repo_files("MaulikMadhavi/CUHK-PEDES-processed", repo_type="dataset") if f.endswith(".parquet"))
    rows = []
    for f in files:
        df = _hf_parquet("MaulikMadhavi/CUHK-PEDES-processed", f)
        for _, r in df.iterrows():
            texts = list(r["text"]) if hasattr(r["text"], "__iter__") and not isinstance(r["text"], str) else [r["text"]]
            cap = " ".join(map(str, texts)).lower()
            labels = {}
            hats = {lb for lb, rx in HAT_TYPES if re.search(rx, cap)}
            if len(hats) == 1:
                labels["headwear_style"] = hats.pop()
            elif not hats and re.search(NO_HAT, cap):
                labels["headwear_style"] = "no hat, bare head"
            elif not hats and re.search(ANY_HAT, cap) and "hood" not in cap:
                labels["headwear_style"] = "!no hat, bare head"
            mats = {lb for lb, rx in MATERIALS if re.search(rx, cap)}
            if len(mats) == 1:
                labels["outerwear_material"] = mats.pop()
            if labels:
                rows.append((r["image"]["bytes"], labels))
    rng = _r.Random(seed)
    # keeps rare labels (beanie · leather etc.): all rows with a hat type · material truth, and up to n rows known only as 'wears a hat'
    rare = [x for x in rows if x[1].get("headwear_style", "!").startswith("!") is False or "outerwear_material" in x[1]]
    rest = [x for x in rows if x not in rare]
    rng.shuffle(rest)
    out = rare + rest[:max(0, (n or 0) - len(rare))]
    rng.shuffle(out)
    return out

def adapter_stanford_cars_hf(n: int, seed: int) -> list:
    """Stanford Cars (HF mirror Multimodal-Fatima/StanfordCars_test, for research) — extracts the body type from the class name (make model body year)
    and uses it as the body_type label: SUV / Sedan / Hatchback / Van·Minivan / Cab (=pickup truck). Coupe · Convertible · Wagon are not in our vocabulary and are excluded.
    These are product photos (whole vehicle · clean background), so this is an easier upper-bound evaluation than real-world crops."""
    import json as _json
    df = _hf_parquet("Multimodal-Fatima/StanfordCars_test", "data/test-00000-of-00003-18db3ba1d2223f87.parquet")
    meta = _json.loads((Path(__file__).resolve().parent / "assets" / "stanford_cars_classes.json").read_text(encoding="utf-8"))
    names = meta["names"]; body = meta["body_type"]
    rows = []
    for _, r in df.iterrows():
        name = names[int(r["label"])] if int(r["label"]) < len(names) else None
        bt = body.get(name) if name else None
        if bt:
            rows.append((r["image"]["bytes"], {"body_type": bt}))
    random.Random(seed).shuffle(rows)
    return rows[:n] if n else rows


ADAPTERS = {"csv": None, "pa100k": adapter_pa100k, "pa100k_hf": adapter_pa100k_hf, "cuhk_hf": adapter_cuhk_hf,
            "stanford_cars_hf": adapter_stanford_cars_hf}
VEHICLE_DATASETS = {"stanford_cars_hf"}


# ── evaluation ──────────────────────────────────────────────────────────────────
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", choices=list(ADAPTERS), default="pa100k")
    ap.add_argument("--vocab", choices=["auto", "person", "vehicle"], default="auto", help="vocabulary: automatic by dataset (stanford_cars_hf = vehicle)")
    ap.add_argument("--root", default=".")
    ap.add_argument("--csv", default=None)
    ap.add_argument("--n", type=int, default=1000, help="number of random samples (0=all)")
    ap.add_argument("--model", default="flavour/CLIP-ViT-B-16-DataComp.XL-s13B-b90K")
    ap.add_argument("--groups", default=None, help="groups to evaluate (comma-separated), default: every group the dataset labels")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--min-prob", type=float, default=0.45, help="confidence floor, the same as the edge rule (below it counts as 'uncertain')")
    ap.add_argument("--vocab-override", default=None, help="prompt experiment: JSON file {group: {template, labels, alias{old label: new label}}}")
    ap.add_argument("--tag", default="", help="suffix for the result file name (to tell experiments apart)")
    ap.add_argument("--preprocess", default="hf", choices=["hf", "edge-cubic", "edge-linear", "edge-area"],
                    help="hf = CLIPImageProcessor (default) / edge-* = the same cv2 resize · center crop · normalization as the edge runner (to compare interpolation)")
    ap.add_argument("--backend", default="clip", choices=["clip", "owlvit"],
                    help="owlvit: query the same label prompts with an open-vocabulary detector (OWL-ViT/NanoOWL style) and classify by the top box score — for comparison")
    a = ap.parse_args()
    use_vehicle = a.vocab == "vehicle" or (a.vocab == "auto" and a.dataset in VEHICLE_DATASETS)
    VOCAB = {g: dict(v) for g, v in (VOCAB_VEHICLE if use_vehicle else VOCAB_PERSON).items()}
    aliases = {}
    if a.vocab_override:
        ov = json.loads(Path(a.vocab_override).read_text(encoding="utf-8"))
        for g, o in ov.items():
            VOCAB[g] = {**VOCAB[g], **{k: v for k, v in o.items() if k in ("template", "labels", "region")}}
            aliases[g] = o.get("alias", {})

    import torch
    from PIL import Image
    from transformers import AutoModel, AutoProcessor
    root = Path(a.root).expanduser()
    if a.dataset == "csv":
        rows = adapter_csv(Path(a.csv), root)
    elif a.dataset.endswith("_hf"):
        rows = ADAPTERS[a.dataset](a.n, a.seed)
    else:
        rows = ADAPTERS[a.dataset](root)
    random.Random(a.seed).shuffle(rows)
    if a.n:
        rows = rows[:a.n]
    if aliases:                                   # dataset label → experiment label
        rows = [(im, {g: aliases.get(g, {}).get(lb, lb) for g, lb in labels.items()}) for im, labels in rows]
    groups = [g for g in (a.groups.split(",") if a.groups else VOCAB) if any(g in lb for _, lb in rows)]
    print(f"[eval] {a.dataset}: {len(rows)} images, groups {groups}, model {a.model}")

    dev = "cuda" if torch.cuda.is_available() else "cpu"
    if a.backend == "owlvit":
        from transformers import OwlViTForObjectDetection, Owlv2ForObjectDetection
        cls = Owlv2ForObjectDetection if "owlv2" in a.model else OwlViTForObjectDetection
        model = cls.from_pretrained(a.model, dtype=torch.float32).eval().to(dev)
        proc = AutoProcessor.from_pretrained(a.model)
        print(f"[eval] device {dev} | backend owlvit (open-vocabulary detection: classified by the top box score per group label prompt)")
    else:
        model = AutoModel.from_pretrained(a.model, dtype=torch.float32).eval().to(dev)
        proc = AutoProcessor.from_pretrained(a.model)
        print(f"[eval] device {dev}")
    # text embeddings (same as make_query) — the owlvit backend uses the prompts directly as detection queries
    text_emb = {}
    for g in (groups if a.backend == "clip" else []):
        v = VOCAB[g]
        t = proc(text=[v["template"].format(lb) for lb in v["labels"]], return_tensors="pt", padding=True, truncation=True).to(dev)
        with torch.no_grad():
            e = model.get_text_features(**t)
            e = e.pooler_output if hasattr(e, "pooler_output") else e
        text_emb[g] = torch.nn.functional.normalize(e, dim=-1).cpu().numpy()
    needed_regions = {VOCAB[g]["region"] for g in groups}

    CLIP_MEAN = np.array([0.48145466, 0.4578275, 0.40821073], dtype=np.float32)
    CLIP_STD = np.array([0.26862954, 0.26130258, 0.27577711], dtype=np.float32)
    interp = {"edge-cubic": "INTER_CUBIC", "edge-linear": "INTER_LINEAR", "edge-area": "INTER_AREA"}.get(a.preprocess)
    if interp and cv2 is None:
        raise SystemExit(i18n.t("eval_attributes.main.cv2_required"))
    size = int(getattr(getattr(model.config, "vision_config", None), "image_size", 224)) if a.backend == "clip" else 224

    def edge_pixels(im_pil):
        """Same as jetson_active/clip_matcher.resize_crop: resize the short side to size (interpolation selectable) → center crop → CLIP normalization → CHW"""
        bgr = np.ascontiguousarray(np.asarray(im_pil)[:, :, ::-1])
        h, w = bgr.shape[:2]
        sc = size / min(h, w)
        nh, nw = max(size, round(h * sc)), max(size, round(w * sc))
        img = cv2.resize(bgr, (nw, nh), interpolation=getattr(cv2, interp))
        y0, x0 = (nh - size) // 2, (nw - size) // 2
        rgb = img[y0:y0 + size, x0:x0 + size][:, :, ::-1].astype(np.float32) / 255.0
        return ((rgb - CLIP_MEAN) / CLIP_STD).transpose(2, 0, 1)

    preds = []                                    # per sample (group, truth, prediction, confidence) — for threshold sweeps · interpolation agreement rates
    stats = {g: {"n": 0, "correct": 0, "uncertain": 0, "confusion": {}} for g in groups}
    t0 = time.time()
    for i, (path, labels) in enumerate(rows):
        try:
            im = Image.open(io.BytesIO(path) if isinstance(path, (bytes, bytearray)) else path).convert("RGB")
        except Exception:
            continue
        w, h = im.size
        if a.backend == "owlvit":
            # query all of a group's label prompts at once → each prompt's top box score (sigmoid) → argmax within the group
            texts, spans = [], {}
            for g in groups:
                if g in labels:
                    v = VOCAB[g]; spans[g] = (len(texts), len(texts) + len(v["labels"]))
                    texts += [v["template"].format(lb) for lb in v["labels"]]
            inp = proc(text=[texts], images=im, return_tensors="pt").to(dev)
            with torch.no_grad():
                out = model(**inp)
            scores = torch.sigmoid(out.logits[0]).max(dim=0).values.cpu().numpy()     # [num_queries]
            owl_scores = {g: scores[s0:s1] for g, (s0, s1) in spans.items()}
        else:
            crops = {r: im.crop((0, 0, w, max(int(h * f), 8))) for r, f in REGION_FRAC.items() if r in needed_regions}
            if interp:
                px = torch.from_numpy(np.stack([edge_pixels(c) for c in crops.values()])).to(dev)
            else:
                px = proc(images=list(crops.values()), return_tensors="pt")["pixel_values"].to(dev)
            with torch.no_grad():
                e = model.get_image_features(pixel_values=px)
                e = e.pooler_output if hasattr(e, "pooler_output") else e
            img_emb = dict(zip(crops.keys(), torch.nn.functional.normalize(e, dim=-1).cpu().numpy()))
        for g in groups:
            if g not in labels:
                continue
            v = VOCAB[g]
            if a.backend == "owlvit":
                sc = owl_scores[g]; p = sc / max(sc.sum(), 1e-9)      # score ratio (for the uncertain verdict)
                k = int(sc.argmax()); pred = v["labels"][k]
            else:
                logits = (text_emb[g] @ img_emb[v["region"]]) * LOGIT_SCALE
                p = np.exp(logits - logits.max()); p /= p.sum()
                k = int(p.argmax()); pred = v["labels"][k]
            st = stats[g]; st["n"] += 1
            ti = v["labels"].index(labels[g]) if labels[g] in v["labels"] else None
            preds.append({"i": i, "g": g, "true": labels[g], "pred": pred, "p": round(float(p[k]), 4),
                          "p_true": round(float(p[ti]), 4) if ti is not None else None})
            if p[k] < a.min_prob:
                st["uncertain"] += 1
            if pred == labels[g]:
                st["correct"] += 1
            key = f"{labels[g]} → {pred}"
            if pred != labels[g]:
                st["confusion"][key] = st["confusion"].get(key, 0) + 1
        if (i + 1) % 200 == 0:
            print(f"  {i + 1}/{len(rows)} ({time.time() - t0:.0f}s)")

    out = {"dataset": a.dataset, "root": str(root), "n": len(rows), "backend": a.backend, "note": i18n.t("eval_attributes.main.dataset_note"), "model": a.model, "min_prob": a.min_prob,
           "date": time.strftime("%Y-%m-%d"), "groups": {}}
    lines = [i18n.t("eval_attributes.main.table_header"), "|---|---|---|---|---|"]
    for g, st in stats.items():
        if not st["n"]:
            continue
        acc = st["correct"] / st["n"]
        top = sorted(st["confusion"].items(), key=lambda kv: -kv[1])[:2]
        out["groups"][g] = {"n": st["n"], "accuracy": round(acc, 4), "uncertain_rate": round(st["uncertain"] / st["n"], 4),
                            "top_confusions": top, "labels": VOCAB[g]["labels"]}
        lines.append(f"| {g} | {st['n']} | **{acc:.1%}** | {st['uncertain'] / st['n']:.1%} | " + "; ".join(f"{k} ({c})" for k, c in top) + " |")
    EVAL_DIR.mkdir(parents=True, exist_ok=True)
    slug = a.model.replace("/", "__") + (f"__{a.backend}" if a.backend != "clip" else "") + (f"__{a.preprocess}" if a.preprocess != "hf" else "") + (f"__{a.tag}" if a.tag else "")
    out["preprocess"] = a.preprocess
    (EVAL_DIR / f"{a.dataset}__{slug}__preds.json").write_text(json.dumps(preds, ensure_ascii=False), encoding="utf-8")
    (EVAL_DIR / f"{a.dataset}__{slug}.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n".join(lines))
    print(f"\nsaved: {EVAL_DIR / f'{a.dataset}__{slug}.json'}  ({time.time() - t0:.0f}s)")
    if a.vocab_override:
        out["vocab_override"] = json.loads(Path(a.vocab_override).read_text(encoding="utf-8"))
        (EVAL_DIR / f"{a.dataset}__{slug}.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
