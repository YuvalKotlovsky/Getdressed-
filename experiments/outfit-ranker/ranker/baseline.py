"""Baselines: the app's TypeScript rules (via a tsx bridge), a category prior and a random scorer.

WHAT THE BASELINES CAN SEE: garment tags only (category, a free-text colour mapped to the app's colour keys, and
the app's per-category default dressiness/occasions). They never see pixels. Photos matter only to the learned model.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

# Defaults copied from src/tagging/tagger.ts (`base`), used when a garment has no explicit tags (the data format has none).
CATEGORY_DEFAULTS: Dict[str, Dict[str, Any]] = {
    "top": {"dressiness": 2, "occasions": ["casual", "work"]},
    "bottom": {"dressiness": 2, "occasions": ["casual", "work"]},
    "dress": {"dressiness": 2, "occasions": ["casual", "evening"]},
    "shoes": {"dressiness": 2, "occasions": ["casual", "work"]},
    "activewear": {"dressiness": 1, "occasions": ["workout"]},
    "outerwear": {"dressiness": 2, "occasions": ["casual", "work"]},
}

# App colour keys (src/theme.ts COLORS) and a few English/Hebrew synonyms for free-text colours.
COLOR_SYNONYMS: Dict[str, List[str]] = {
    "white": ["white", "cream", "ivory", "לבן"], "black": ["black", "שחור"], "gray": ["gray", "grey", "אפור", "charcoal"],
    "beige": ["beige", "tan", "camel", "khaki", "בז"], "navy": ["navy", "כחול כהה"], "denim": ["denim", "jeans", "ג׳ינס", "ג'ינס"],
    "brown": ["brown", "חום"], "blue": ["blue", "כחול"], "red": ["red", "אדום", "burgundy"], "green": ["green", "ירוק", "olive"],
    "pink": ["pink", "ורוד"], "yellow": ["yellow", "צהוב"], "purple": ["purple", "סגול", "violet"],
}
NEUTRAL_KEYS = {"white", "black", "gray", "beige", "navy", "denim", "brown"}


class BaselineUnavailable(RuntimeError):
    pass


def map_color(text: Optional[str]) -> str:
    """Free text -> app colour key, '' when unknown (the TS scorer treats unknown colours as neutral/0)."""
    if not text:
        return ""
    t = text.strip().lower()
    for key in sorted(COLOR_SYNONYMS, key=lambda k: -max(len(w) for w in COLOR_SYNONYMS[k])):
        if any(w in t for w in COLOR_SYNONYMS[key]):
            return key
    return ""


def garment_meta(g: Dict[str, Any]) -> Dict[str, Any]:
    d = CATEGORY_DEFAULTS[g["category"]]
    return {
        "id": g["id"], "category": g["category"], "color": map_color(g.get("color")),
        "dressiness": g.get("dressiness", d["dressiness"]), "occasions": list(g.get("occasions", d["occasions"])),
    }


def find_repo_root(start: Path | None = None) -> Path:
    p = (start or Path(__file__)).resolve()
    for parent in [p, *p.parents]:
        if (parent / "node_modules" / ".bin" / "tsx").exists() and (parent / "src" / "logic" / "recommend.ts").exists():
            return parent
    raise BaselineUnavailable("repo root with node_modules/.bin/tsx and src/logic/recommend.ts not found (run npm ci)")


class TsBaseline:
    """Scores outfits with the app's recommender. Deterministic; results are memoised per request."""

    name = "ts_rules"

    def __init__(self, garments: Dict[str, Dict[str, Any]], repo_root: Path | None = None) -> None:
        self.garments = garments
        self.root = repo_root or find_repo_root()
        self.script = Path(__file__).with_name("baseline_ts.ts")
        self.modes: Dict[str, int] = {}
        self._memo: Dict[str, float] = {}

    def _req(self, ids: Sequence[str], occasion: str, band: str) -> Dict[str, Any]:
        return {"occasion": occasion, "band": band, "outfit": [garment_meta(self.garments[i]) for i in ids]}

    def score_many(self, requests: Sequence[Dict[str, Any]]) -> np.ndarray:
        """requests: [{'ids': [...], 'occasion', 'band', ...}] -> scores."""
        reqs = [self._req(r["ids"], r["occasion"], r["band"]) for r in requests]
        keys = [json.dumps(r, sort_keys=True) for r in reqs]
        todo = [k for k in dict.fromkeys(keys) if k not in self._memo]
        if todo:
            payload = json.dumps({"requests": [json.loads(k) for k in todo]})
            try:
                proc = subprocess.run([str(self.root / "node_modules" / ".bin" / "tsx"), str(self.script)],
                                      input=payload, capture_output=True, text=True, cwd=str(self.root), timeout=300)
            except (OSError, subprocess.TimeoutExpired) as e:
                raise BaselineUnavailable(f"tsx bridge failed to run: {e}") from e
            if proc.returncode != 0:
                raise BaselineUnavailable(f"tsx bridge exit {proc.returncode}: {proc.stderr[-500:]}")
            out = json.loads(proc.stdout)["scores"]
            for k, o in zip(todo, out):
                self._memo[k] = float(o["score"])
                self.modes[o["mode"]] = self.modes.get(o["mode"], 0) + 1
        return np.array([self._memo[k] for k in keys], dtype=np.float64)


class CategoryPriorBaseline:
    """Hand-written prior from categories only: completeness, duplicated slots, activewear vs occasion."""

    name = "category_prior"

    def __init__(self, garments: Dict[str, Dict[str, Any]]) -> None:
        self.garments = garments

    def score_one(self, ids: Sequence[str], occasion: str) -> float:
        cats = [self.garments[i]["category"] for i in ids]
        c = {k: cats.count(k) for k in set(cats)}
        s = 0.0
        if (c.get("top", 0) >= 1 and c.get("bottom", 0) >= 1 and c.get("shoes", 0) >= 1) or (c.get("dress", 0) >= 1 and c.get("shoes", 0) >= 1):
            s += 2.0
        if c.get("dress", 0) and (c.get("top", 0) or c.get("bottom", 0)):
            s -= 1.0
        for k in ("top", "bottom", "dress", "shoes"):
            s -= 1.0 * max(0, c.get(k, 0) - 1)
        act = c.get("activewear", 0)
        s += (0.5 * act) if occasion == "workout" else -1.0 * act
        return s

    def score_many(self, requests: Sequence[Dict[str, Any]]) -> np.ndarray:
        return np.array([self.score_one(r["ids"], r["occasion"]) for r in requests], dtype=np.float64)


class RandomBaseline:
    """Deterministic pseudo-random score per (seed, outfit, context): the same outfit always gets the same score."""

    name = "random"

    def __init__(self, seed: int = 0) -> None:
        self.seed = seed

    def score_many(self, requests: Sequence[Dict[str, Any]]) -> np.ndarray:
        out = []
        for r in requests:
            key = f"{self.seed}|{','.join(sorted(r['ids']))}|{r['occasion']}|{r['band']}|{int(bool(r.get('rain')))}"
            out.append(int.from_bytes(hashlib.sha256(key.encode()).digest()[:8], "big") / 2 ** 64)
        return np.array(out, dtype=np.float64)
