"""Pure numpy metrics (no torch)."""
from __future__ import annotations

from typing import Dict, Optional, Sequence

import numpy as np

from . import config


def pair_correct(s_win: Sequence[float], s_lose: Sequence[float]) -> np.ndarray:
    """1 if the winner scores higher, 0.5 on an exact tie, else 0."""
    w, l = np.asarray(s_win, dtype=np.float64), np.asarray(s_lose, dtype=np.float64)
    return (w > l).astype(np.float64) + 0.5 * (w == l)


def bootstrap_ci(values: Sequence[float], n_resamples: int = config.BOOTSTRAP_RESAMPLES, seed: int = 0, level: float = 0.95) -> Dict[str, Optional[float]]:
    """Percentile bootstrap CI of the mean. With 0 values everything is None; with 1 value the CI is degenerate."""
    v = np.asarray(values, dtype=np.float64)
    if v.size == 0:
        return {"n": 0, "mean": None, "lo": None, "hi": None}
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, v.size, size=(n_resamples, v.size))
    means = v[idx].mean(axis=1)
    a = (1 - level) / 2
    return {"n": int(v.size), "mean": float(v.mean()), "lo": float(np.quantile(means, a)), "hi": float(np.quantile(means, 1 - a))}


def auc(pos: Sequence[float], neg: Sequence[float]) -> Optional[float]:
    """P(pos > neg) + 0.5 P(tie); None unless both classes exist."""
    p, n = np.asarray(pos, dtype=np.float64), np.asarray(neg, dtype=np.float64)
    if p.size == 0 or n.size == 0:
        return None
    diff = p[:, None] - n[None, :]
    return float(((diff > 0).sum() + 0.5 * (diff == 0).sum()) / diff.size)
