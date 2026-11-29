"""Generate a tiny SYNTHETIC data dir (coloured-rectangle JPEGs + state.json) into a directory OUTSIDE the repo.

The judgments follow a hidden, planted rule (never real taste):
    score(outfit) = 2 * [outfit is category-complete: top+bottom+shoes or dress+shoes] + 1 * [at most one bright colour]
    higher score wins; equal scores are a 'tie' when score >= 2, else 'neither'.
Garments live in small pools; both outfits of a judgment are drawn from one pool (needed for garment-disjoint splits).
Never commit the generated files.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent  # experiments/outfit-ranker
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ranker.data import dhash_file, sha256_file  # noqa: E402

NEUTRALS = {"white": (238, 236, 230), "black": (38, 38, 40), "gray": (150, 150, 152), "beige": (214, 194, 164)}
BRIGHTS = {"red": (200, 40, 40), "green": (50, 170, 70), "yellow": (235, 200, 40), "purple": (140, 60, 190), "pink": (240, 110, 160), "blue": (40, 110, 220)}
POOL_CATS = ["top", "top", "bottom", "bottom", "dress", "shoes", "shoes", "outerwear"]


def rule_score(cats_colors: List[Tuple[str, str]]) -> int:
    cats = [c for c, _ in cats_colors]
    complete = (all(k in cats for k in ("top", "bottom", "shoes"))) or (("dress" in cats) and ("shoes" in cats))
    bright = sum(1 for _, col in cats_colors if col in BRIGHTS)
    return 2 * int(complete) + int(bright <= 1)


def _draw(path: Path, rgb: Tuple[int, int, int], rng: random.Random, size: int = 96) -> None:
    from PIL import Image, ImageDraw

    im = Image.new("RGB", (size, size), rgb)
    d = ImageDraw.Draw(im)
    for _ in range(14):  # per-garment texture: makes dhash differ between garments, mean colour barely changes
        x, y = rng.randrange(size - 12), rng.randrange(size - 12)
        w, h = rng.randrange(6, 30), rng.randrange(6, 30)
        k = rng.choice((-1, 1)) * rng.randrange(12, 26)
        d.rectangle([x, y, x + w, y + h], fill=tuple(max(0, min(255, c + k)) for c in rgb))
    im.save(path, "JPEG", quality=92)


def make(out: Path, seed: int = 0, pools: int = 10, judgments_per_pool: int = 120, near_duplicates: int = 2) -> Path:
    out = Path(out).resolve()
    if ROOT in out.parents or out == ROOT:
        raise SystemExit("refusing to write synthetic images inside the repository; use a temp dir")
    (out / "photos").mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    palette = {**NEUTRALS, **BRIGHTS}
    garments: List[Dict[str, Any]] = []
    pool_members: Dict[int, List[Dict[str, Any]]] = {}
    for p in range(pools):
        pool_members[p] = []
        for k, cat in enumerate(POOL_CATS):
            gid = f"g_{p:02d}{k:02d}{rng.randrange(16**6):06x}"
            color = rng.choice(list(palette))
            jitter = tuple(max(0, min(255, c + rng.randrange(-8, 9))) for c in palette[color])
            rel = f"photos/{gid}.jpg"
            _draw(out / rel, jitter, rng)
            g = {"id": gid, "file": rel, "sha256": sha256_file(out / rel), "dhash": dhash_file(out / rel), "category": cat,
                 "category_confirmed": True, "color": color, "source": "synthetic", "added_at": "2026-01-01T00:00:00Z", "pool": f"pool{p}"}
            garments.append(g); pool_members[p].append(g)
    # near-duplicates: a re-saved copy of a garment of pool p placed in pool p+1 (different sha256, nearly equal dhash)
    for n in range(near_duplicates):
        src = pool_members[n][n]
        gid = f"g_dup{n:02d}{rng.randrange(16**6):06x}"
        rel = f"photos/{gid}.jpg"
        from PIL import Image

        with Image.open(out / src["file"]) as im:
            im.save(out / rel, "JPEG", quality=70)
        g = dict(src, id=gid, file=rel, sha256=sha256_file(out / rel), dhash=dhash_file(out / rel), pool=f"pool{n + 1}")
        garments.append(g); pool_members[n + 1].append(g)
    by_id = {g["id"]: g for g in garments}

    def outfit(pool: List[Dict[str, Any]]) -> List[str]:
        by_cat: Dict[str, List[str]] = {}
        for g in pool:
            by_cat.setdefault(g["category"], []).append(g["id"])
        kind = rng.choice(["three", "three", "dress", "partial", "partial2", "layered"])
        pick = lambda c: rng.choice(by_cat[c])  # noqa: E731
        if kind == "three":
            return [pick("top"), pick("bottom"), pick("shoes")]
        if kind == "dress":
            return [pick("dress"), pick("shoes")]
        if kind == "partial":
            return [pick("top"), pick("bottom")]
        if kind == "partial2":
            return [pick("dress")]
        return [pick("top"), pick("bottom"), pick("shoes"), pick("outerwear")]

    judgments: List[Dict[str, Any]] = []

    def add(a: List[str], b: List[str], occ: str, band: str, choice: str) -> None:
        jid = f"j_{len(judgments):012x}"
        judgments.append({"id": jid, "schema_version": 1, "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z",
                          "revision": 1, "annotator_id": "synthetic", "annotation_source": "synthetic", "outfit_a": a, "outfit_b": b,
                          "occasion": occ, "weather": {"band": band, "rain": rng.random() < 0.2}, "choice": choice, "reasons": [], "note": "", "deleted": False})

    for p in range(pools):
        pool = pool_members[p]
        for _ in range(judgments_per_pool):
            a, b = outfit(pool), outfit(pool)
            if set(a) == set(b):
                continue
            sa = rule_score([(by_id[i]["category"], by_id[i]["color"]) for i in a])
            sb = rule_score([(by_id[i]["category"], by_id[i]["color"]) for i in b])
            choice = "a" if sa > sb else "b" if sb > sa else ("tie" if sa >= 2 else "neither")
            add(a, b, rng.choice(["work", "evening", "casual", "formal"]), rng.choice(["hot", "mild", "cold"]), choice)
    # repeats: swapped consistent duplicate (merged) and one deliberate conflict (excluded)
    flip = {"a": "b", "b": "a", "tie": "tie", "neither": "neither"}
    decisive = [j for j in judgments if j["choice"] in ("a", "b")]
    for j in decisive[:5]:
        add(j["outfit_b"], j["outfit_a"], j["occasion"], j["weather"]["band"], flip[j["choice"]])
        judgments[-1]["weather"]["rain"] = j["weather"]["rain"]
    if decisive:
        j = decisive[5]
        add(j["outfit_a"], j["outfit_b"], j["occasion"], j["weather"]["band"], flip[j["choice"]])
        judgments[-1]["weather"]["rain"] = j["weather"]["rain"]
    state = {"schema_version": 1, "garments": garments, "judgments": judgments}
    (out / "state.json").write_text(json.dumps(state, indent=1), encoding="utf-8")
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    print(make(Path(a.out), a.seed))
