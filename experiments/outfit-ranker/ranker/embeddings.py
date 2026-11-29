"""Embedding extraction with an on-disk cache keyed by (encoder name, encoder revision, garment sha256)."""
from __future__ import annotations

import json
import re
import resource
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

import numpy as np

from . import config
from .encoders import Encoder


def peak_rss_mb() -> float:
    r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return r / (1024 * 1024) if sys.platform == "darwin" else r / 1024


def _safe(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", s)


def cache_path(cache_root: Path, enc_name: str, revision: str, sha: str) -> Path:
    return Path(cache_root) / "embeddings" / f"{_safe(enc_name)}__{_safe(revision)}" / f"{sha}.npy"


def extract(
    garments: Sequence[Dict[str, Any]], data_dir: Path, encoder: Encoder, cache_root: Path | None = None,
    batch_size: int = 16,
) -> Tuple[Dict[str, np.ndarray], Dict[str, Any]]:
    """Returns ({garment_id: vector}, stats). Only garments missing from the cache are encoded (incremental)."""
    cache_root = Path(cache_root) if cache_root else config.cache_dir(Path(data_dir))
    t0 = time.perf_counter()
    todo: List[Dict[str, Any]] = []
    vecs: Dict[str, np.ndarray] = {}
    by_sha: Dict[str, np.ndarray] = {}
    for g in garments:
        p = cache_path(cache_root, encoder.name, encoder.revision, g["sha256"])
        if g["sha256"] in by_sha:
            vecs[g["id"]] = by_sha[g["sha256"]]
        elif p.exists():
            by_sha[g["sha256"]] = vecs[g["id"]] = np.load(p)
        else:
            todo.append(g)
    seen = set()
    uniq = [g for g in todo if not (g["sha256"] in seen or seen.add(g["sha256"]))]
    t_enc = time.perf_counter()
    for i in range(0, len(uniq), batch_size):
        chunk = uniq[i:i + batch_size]
        arr = encoder.encode_images([Path(data_dir) / g["file"] for g in chunk])
        for g, v in zip(chunk, arr):
            p = cache_path(cache_root, encoder.name, encoder.revision, g["sha256"])
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp.npy")
            np.save(tmp, v.astype(np.float32))
            tmp.replace(p)
            by_sha[g["sha256"]] = v.astype(np.float32)
    for g in todo:
        vecs[g["id"]] = by_sha[g["sha256"]]
    enc_seconds = time.perf_counter() - t_enc
    if uniq or todo:
        meta = {"encoder": encoder.name, "revision": encoder.revision, "dim": int(encoder.dim)}
        d = cache_path(cache_root, encoder.name, encoder.revision, "x").parent
        (d / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    stats = {
        "garments": len(garments), "encoded": len(uniq), "from_cache": len(garments) - len(todo),
        "seconds_total": round(time.perf_counter() - t0, 4), "seconds_encoding": round(enc_seconds, 4),
        "seconds_per_encoded_image": round(enc_seconds / len(uniq), 5) if uniq else None,
        "peak_rss_mb": round(peak_rss_mb(), 1),
        "encoder": encoder.name, "revision": encoder.revision,
    }
    return vecs, stats
