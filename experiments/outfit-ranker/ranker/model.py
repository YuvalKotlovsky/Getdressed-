"""Outfit scorer: permutation-invariant pooling over projected garment embeddings (+ category embedding), context vector,
MLP, two heads (preference score, acceptability logit). Requires torch."""
from __future__ import annotations

from typing import Any, Dict, List, Sequence, Tuple

import numpy as np
import torch
from torch import nn

from . import config

MAX_ITEMS = 6
CAT_INDEX = {c: i for i, c in enumerate(config.CATEGORIES)}
CTX_DIM = len(config.OCCASIONS) + len(config.BANDS) + 1


def context_vector(occasion: str, band: str, rain: bool) -> np.ndarray:
    v = np.zeros(CTX_DIM, dtype=np.float32)
    v[config.OCCASIONS.index(occasion)] = 1.0
    v[len(config.OCCASIONS) + config.BANDS.index(band)] = 1.0
    v[-1] = 1.0 if rain else 0.0
    return v


def encode_outfits(
    outfits: Sequence[Dict[str, Any]], emb: Dict[str, np.ndarray], garments: Dict[str, Dict[str, Any]], dim: int,
) -> Dict[str, torch.Tensor]:
    """outfits: [{'ids': [...], 'occasion', 'band', 'rain'}] -> padded tensors."""
    n = len(outfits)
    E = np.zeros((n, MAX_ITEMS, dim), dtype=np.float32)
    C = np.zeros((n, MAX_ITEMS), dtype=np.int64)
    M = np.zeros((n, MAX_ITEMS), dtype=bool)
    X = np.zeros((n, CTX_DIM), dtype=np.float32)
    for i, o in enumerate(outfits):
        for k, gid in enumerate(o["ids"][:MAX_ITEMS]):
            E[i, k] = emb[gid]
            C[i, k] = CAT_INDEX[garments[gid]["category"]]
            M[i, k] = True
        X[i] = context_vector(o["occasion"], o["band"], bool(o.get("rain", False)))
    return {"E": torch.from_numpy(E), "C": torch.from_numpy(C), "M": torch.from_numpy(M), "X": torch.from_numpy(X)}


class OutfitScorer(nn.Module):
    def __init__(self, emb_dim: int, proj: int = 64, hidden: int = 64, dropout: float = 0.1) -> None:
        super().__init__()
        self.emb_dim, self.proj_dim, self.hidden = emb_dim, proj, hidden
        self.proj = nn.Linear(emb_dim, proj)
        self.cat = nn.Embedding(len(config.CATEGORIES), proj)
        self.ctx = nn.Linear(CTX_DIM, proj)
        self.mlp = nn.Sequential(nn.Linear(3 * proj + 1, hidden), nn.GELU(), nn.Dropout(dropout), nn.Linear(hidden, hidden), nn.GELU())
        self.score_head = nn.Linear(hidden, 1)
        self.accept_head = nn.Linear(hidden, 1)

    def forward(self, E: torch.Tensor, C: torch.Tensor, M: torch.Tensor, X: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor]:
        h = torch.nn.functional.gelu(self.proj(E)) + self.cat(C)        # [N, K, P]
        m = M.unsqueeze(-1).to(h.dtype)
        count = m.sum(dim=1).clamp_min(1.0)                              # [N, 1]
        mean = (h * m).sum(dim=1) / count
        mx = h.masked_fill(~M.unsqueeze(-1), -1e9).max(dim=1).values
        mx = torch.where(M.any(dim=1, keepdim=True), mx, torch.zeros_like(mx))
        z = torch.cat([mean, mx, torch.nn.functional.gelu(self.ctx(X)), count / MAX_ITEMS], dim=-1)
        f = self.mlp(z)
        return self.score_head(f).squeeze(-1), self.accept_head(f).squeeze(-1)

    def config(self) -> Dict[str, Any]:
        return {"emb_dim": self.emb_dim, "proj": self.proj_dim, "hidden": self.hidden}


def count_params(model: nn.Module) -> int:
    return sum(p.numel() for p in model.parameters())


@torch.no_grad()
def score_batch(model: OutfitScorer, tensors: Dict[str, torch.Tensor], chunk: int = 1024) -> Tuple[np.ndarray, np.ndarray]:
    model.eval()
    s, a = [], []
    n = tensors["E"].shape[0]
    for i in range(0, n, chunk):
        sc, ac = model(*(tensors[k][i:i + chunk] for k in ("E", "C", "M", "X")))
        s.append(sc.numpy())
        a.append(ac.numpy())
    return (np.concatenate(s) if s else np.zeros(0)), (np.concatenate(a) if a else np.zeros(0))
