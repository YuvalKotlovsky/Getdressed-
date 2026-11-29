"""Training: pairwise logistic (Bradley-Terry) + tie term + acceptability head. Requires torch."""
from __future__ import annotations

import copy
import json
import shutil
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import torch
from torch.nn import functional as F

from . import config
from .data import sha256_file, state_hash
from .model import OutfitScorer, count_params, encode_outfits, score_batch
from .splits import winner_loser


@dataclass
class TrainConfig:
    seed: int = config.DEFAULT_SEED
    epochs: int = 300
    batch_size: int = 128
    lr: float = 2e-3
    weight_decay: float = 1e-2
    patience: int = 30
    tie_weight: float = 0.5        # weight of the "tie scores should be close" term
    accept_weight: float = 0.5     # weight of the acceptability BCE term
    proj: int = 64
    hidden: int = 64
    dropout: float = 0.1


def _outfit(ids: Sequence[str], rec: Dict[str, Any]) -> Dict[str, Any]:
    return {"ids": list(ids), "occasion": rec["occasion"], "band": rec["band"], "rain": rec["rain"]}


def collect(records: Sequence[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    """Turn canonical comparisons into training/eval material.

    decisive -> (winner, loser); tie -> (a, b) pair + both accept=1; neither -> both accept=0.
    """
    win, lose, tie_a, tie_b, acc, acc_y = [], [], [], [], [], []
    for r in records:
        o = r["outcome"]
        if o in ("a", "b"):
            w, l = winner_loser(r)
            win.append(_outfit(w, r)); lose.append(_outfit(l, r))
        elif o == "tie":
            tie_a.append(_outfit(r["a"], r)); tie_b.append(_outfit(r["b"], r))
            acc += [_outfit(r["a"], r), _outfit(r["b"], r)]; acc_y += [1.0, 1.0]
        elif o == "neither":
            acc += [_outfit(r["a"], r), _outfit(r["b"], r)]; acc_y += [0.0, 0.0]
    return {"win": win, "lose": lose, "tie_a": tie_a, "tie_b": tie_b, "acc": acc, "acc_y": acc_y}  # type: ignore[dict-item]


def loss_terms(
    s_win: torch.Tensor, s_lose: torch.Tensor, s_tie_a: torch.Tensor, s_tie_b: torch.Tensor,
    acc_logit: torch.Tensor, acc_y: torch.Tensor, tie_weight: float, accept_weight: float,
) -> Dict[str, torch.Tensor]:
    """Empty groups contribute exactly zero (so e.g. a batch with no ties has no tie term)."""
    zero = s_win.new_zeros(())
    bt = F.softplus(-(s_win - s_lose)).mean() if s_win.numel() else zero
    tie = ((s_tie_a - s_tie_b) ** 2).mean() if s_tie_a.numel() else zero
    acc = F.binary_cross_entropy_with_logits(acc_logit, acc_y) if acc_logit.numel() else zero
    return {"bt": bt, "tie": tie, "accept": acc, "total": bt + tie_weight * tie + accept_weight * acc}


def pair_accuracy(s_win: np.ndarray, s_lose: np.ndarray) -> float:
    """Fraction of decisive pairs with winner scored higher; exact score ties count 0.5."""
    if len(s_win) == 0:
        return float("nan")
    return float(np.mean((s_win > s_lose) + 0.5 * (s_win == s_lose)))


class _Data:
    def __init__(self, records: Sequence[Dict[str, Any]], emb: Dict[str, np.ndarray], garments: Dict[str, Dict[str, Any]], dim: int) -> None:
        c = collect(records)
        enc = lambda xs: encode_outfits(xs, emb, garments, dim)  # noqa: E731
        self.win, self.lose = enc(c["win"]), enc(c["lose"])
        self.tie_a, self.tie_b = enc(c["tie_a"]), enc(c["tie_b"])
        self.acc = enc(c["acc"])
        self.acc_y = torch.tensor(c["acc_y"], dtype=torch.float32)
        self.n_dec, self.n_tie, self.n_acc = len(c["win"]), len(c["tie_a"]), len(c["acc"])


def _fwd(model: OutfitScorer, t: Dict[str, torch.Tensor], idx: Optional[torch.Tensor] = None) -> Tuple[torch.Tensor, torch.Tensor]:
    if idx is not None:
        t = {k: v[idx] for k, v in t.items()}
    if t["E"].shape[0] == 0:
        z = torch.zeros(0)
        return z, z
    return model(t["E"], t["C"], t["M"], t["X"])


def _step_loss(model: OutfitScorer, d: _Data, cfg: TrainConfig, gen: torch.Generator, idx: torch.Tensor) -> Dict[str, torch.Tensor]:
    bs = len(idx)
    s_w, _ = _fwd(model, d.win, idx)
    s_l, _ = _fwd(model, d.lose, idx)
    if d.n_tie:
        ti = torch.randint(0, d.n_tie, (min(bs, d.n_tie),), generator=gen)
        ta, _ = _fwd(model, d.tie_a, ti); tb, _ = _fwd(model, d.tie_b, ti)
    else:
        ta = tb = torch.zeros(0)
    if d.n_acc:
        ai = torch.randint(0, d.n_acc, (min(2 * bs, d.n_acc),), generator=gen)
        _, al = _fwd(model, d.acc, ai); ay = d.acc_y[ai]
    else:
        al = ay = torch.zeros(0)
    return loss_terms(s_w, s_l, ta, tb, al, ay, cfg.tie_weight, cfg.accept_weight)


@torch.no_grad()
def val_accuracy(model: OutfitScorer, d: _Data) -> float:
    if d.n_dec == 0:
        return float("nan")
    sw, _ = score_batch(model, d.win)
    sl, _ = score_batch(model, d.lose)
    return pair_accuracy(sw, sl)


def train(
    split: Dict[str, Any], garments: Dict[str, Dict[str, Any]], emb: Dict[str, np.ndarray], dim: int,
    cfg: TrainConfig, log=print,
) -> Tuple[OutfitScorer, Dict[str, Any]]:
    torch.manual_seed(cfg.seed)
    np.random.seed(cfg.seed)
    gen = torch.Generator().manual_seed(cfg.seed)
    tr = _Data(split["records"]["train"], emb, garments, dim)
    va = _Data(split["records"]["val"], emb, garments, dim)
    if tr.n_dec == 0:
        raise ValueError("no decisive training pairs")
    model = OutfitScorer(dim, cfg.proj, cfg.hidden, cfg.dropout)
    n_params = count_params(model)
    if n_params >= config.MAX_PARAMS:
        raise ValueError(f"model has {n_params} params (limit {config.MAX_PARAMS})")
    opt = torch.optim.AdamW(model.parameters(), lr=cfg.lr, weight_decay=cfg.weight_decay)
    best, best_state, best_epoch, bad = -1.0, copy.deepcopy(model.state_dict()), 0, 0
    hist: List[Dict[str, float]] = []
    used_val = va.n_dec > 0
    for epoch in range(1, cfg.epochs + 1):
        model.train()
        perm = torch.randperm(tr.n_dec, generator=gen)
        tot = {"bt": 0.0, "tie": 0.0, "accept": 0.0, "total": 0.0}
        nb = 0
        for i in range(0, tr.n_dec, cfg.batch_size):
            idx = perm[i:i + cfg.batch_size]
            lt = _step_loss(model, tr, cfg, gen, idx)
            opt.zero_grad(); lt["total"].backward(); opt.step()
            for k in tot:
                tot[k] += float(lt[k].detach())
            nb += 1
        acc_v = val_accuracy(model, va) if used_val else -tot["total"] / nb  # no val pairs: monitor (negative) train loss
        hist.append({"epoch": epoch, **{k: v / nb for k, v in tot.items()}, "val_pair_acc": acc_v if used_val else float("nan")})
        if acc_v > best + 1e-9:
            best, best_state, best_epoch, bad = acc_v, copy.deepcopy(model.state_dict()), epoch, 0
        else:
            bad += 1
            if bad >= cfg.patience:
                break
    model.load_state_dict(best_state)
    model.eval()
    metrics = {
        "n_params": n_params, "best_epoch": best_epoch, "epochs_run": len(hist),
        "early_stopping_monitor": "val_pair_acc" if used_val else "train_loss (NO validation decisive pairs)",
        "best_monitor_value": best, "train_pair_acc": val_accuracy(model, tr), "val_pair_acc": val_accuracy(model, va),
        "counts": {"train_decisive": tr.n_dec, "train_tie": tr.n_tie, "train_acc_samples": tr.n_acc, "val_decisive": va.n_dec},
        "history": hist,
    }
    return model, metrics


def save_run(
    out_dir: Path, model: OutfitScorer, metrics: Dict[str, Any], cfg: TrainConfig, split: Dict[str, Any],
    data_dir: Path, encoder_name: str, encoder_revision: str, dim: int, split_path: Optional[Path] = None,
) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    torch.save(model.state_dict(), out_dir / "weights.pt")
    (out_dir / "split.json").write_text(json.dumps(split), encoding="utf-8")
    meta = {
        "train_config": asdict(cfg), "model_config": model.config(),
        "encoder": {"name": encoder_name, "revision": encoder_revision, "dim": dim},
        "state_sha256": state_hash(data_dir),
        "split_label": split.get("label", ""), "split_seed": split["seed"],
        "label_warning": "SYNTHETIC data: pipeline check only, no claim about taste" if split.get("label") == "SYNTHETIC" else "",
        "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    (out_dir / "config.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    return out_dir


def load_run(run_dir: Path) -> Tuple[OutfitScorer, Dict[str, Any]]:
    meta = json.loads((Path(run_dir) / "config.json").read_text(encoding="utf-8"))
    mc = meta["model_config"]
    model = OutfitScorer(mc["emb_dim"], mc["proj"], mc["hidden"])
    model.load_state_dict(torch.load(Path(run_dir) / "weights.pt", map_location="cpu", weights_only=True))
    model.eval()
    return model, meta


def new_run_dir(data_dir: Path) -> Path:
    base = config.runs_dir(Path(data_dir))
    stamp = time.strftime("%Y%m%d-%H%M%S")
    p = base / stamp
    n = 0
    while p.exists():
        n += 1
        p = base / f"{stamp}-{n}"
    return p
