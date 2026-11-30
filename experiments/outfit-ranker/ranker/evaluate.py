"""Held-out evaluation of the model and the baselines on a split's test records (model part needs torch)."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from . import config
from .baseline import BaselineUnavailable, CategoryPriorBaseline, RandomBaseline, TsBaseline
from .embeddings import peak_rss_mb
from .metrics import auc, bootstrap_ci, pair_correct
from .splits import winner_loser


def _req(ids: Sequence[str], rec: Dict[str, Any]) -> Dict[str, Any]:
    return {"ids": list(ids), "occasion": rec["occasion"], "band": rec["band"], "rain": rec["rain"]}


def evaluate_scorer(scorer: Any, records: Sequence[Dict[str, Any]], seed: int = 0) -> Dict[str, Any]:
    dec = [r for r in records if r["outcome"] in ("a", "b")]
    ties = [r for r in records if r["outcome"] == "tie"]
    neith = [r for r in records if r["outcome"] == "neither"]
    out: Dict[str, Any] = {}

    # --- decisive pairs
    wl = [winner_loser(r) for r in dec]
    t0 = time.perf_counter()
    sw = scorer.score_many([_req(w, r) for (w, _), r in zip(wl, dec)]) if dec else np.zeros(0)
    sl = scorer.score_many([_req(l, r) for (_, l), r in zip(wl, dec)]) if dec else np.zeros(0)
    out["batch_scoring_seconds"] = round(time.perf_counter() - t0, 5)
    ok = pair_correct(sw, sl)
    out["decisive"] = bootstrap_ci(ok, seed=seed)
    for field, label in (("occasion", "by_occasion"), ("band", "by_weather"), ("rain", "by_rain")):
        groups: Dict[str, List[int]] = {}
        for i, r in enumerate(dec):
            groups.setdefault(str(r[field]), []).append(i)
        out[label] = {k: bootstrap_ci(ok[v], seed=seed) for k, v in sorted(groups.items())}
    mean_dec_gap = float(np.mean(np.abs(sw - sl))) if dec else None

    # --- ties
    if ties:
        ta = scorer.score_many([_req(r["a"], r) for r in ties])
        tb = scorer.score_many([_req(r["b"], r) for r in ties])
        gap = np.abs(ta - tb)
        out["ties"] = {"n": len(ties), "mean_abs_gap": float(gap.mean()), "mean_abs_gap_on_decisive_pairs": mean_dec_gap}
    else:
        ta = tb = np.zeros(0)
        out["ties"] = {"n": 0, "mean_abs_gap": None, "mean_abs_gap_on_decisive_pairs": mean_dec_gap}

    # --- neither vs accepted
    nsc = np.concatenate([scorer.score_many([_req(r["a"], r) for r in neith]), scorer.score_many([_req(r["b"], r) for r in neith])]) if neith else np.zeros(0)
    tie_scores = np.concatenate([ta, tb])
    accepted_incl = np.concatenate([tie_scores, sw])

    def above(neg: np.ndarray, pos: np.ndarray) -> Optional[float]:
        a = auc(neg, pos)  # P(neither > accepted)
        return a

    out["neither"] = {
        "n_outfits": int(nsc.size),
        "frac_above_tie_outfits": above(nsc, tie_scores),
        "frac_above_tie_or_winner_outfits": above(nsc, accepted_incl),
        "note": "fraction of (neither outfit, accepted outfit) pairs where the neither outfit scores higher (ties 0.5); lower is better; scores compared across contexts",
        "score_auc_tie_vs_neither": auc(tie_scores, nsc),
        "score_auc_tie_or_winner_vs_neither": auc(accepted_incl, nsc),
    }
    if hasattr(scorer, "accept_many"):
        at = np.concatenate([scorer.accept_many([_req(r["a"], r) for r in ties]), scorer.accept_many([_req(r["b"], r) for r in ties])]) if ties else np.zeros(0)
        an = np.concatenate([scorer.accept_many([_req(r["a"], r) for r in neith]), scorer.accept_many([_req(r["b"], r) for r in neith])]) if neith else np.zeros(0)
        aw = scorer.accept_many([_req(w, r) for (w, _), r in zip(wl, dec)]) if dec else np.zeros(0)
        out["acceptability_auc"] = {
            "tie_vs_neither": auc(at, an), "tie_or_winner_vs_neither": auc(np.concatenate([at, aw]), an),
            "note": "None = a class is missing in the test split. The head is trained with ties as positives only.",
        }
    return out


class ModelScorer:
    """Wraps a trained OutfitScorer behind the same `score_many` interface as the baselines."""
    name = "model"

    def __init__(self, model: Any, emb: Dict[str, np.ndarray], garments: Dict[str, Dict[str, Any]], dim: int) -> None:
        self.model, self.emb, self.garments, self.dim = model, emb, garments, dim

    def _run(self, reqs: Sequence[Dict[str, Any]]):
        from .model import encode_outfits, score_batch

        return score_batch(self.model, encode_outfits(reqs, self.emb, self.garments, self.dim))

    def score_many(self, reqs: Sequence[Dict[str, Any]]) -> np.ndarray:
        return self._run(reqs)[0] if reqs else np.zeros(0)

    def accept_many(self, reqs: Sequence[Dict[str, Any]]) -> np.ndarray:
        return self._run(reqs)[1] if reqs else np.zeros(0)


def latency(scorer: ModelScorer, records: Sequence[Dict[str, Any]], max_single: int = 200) -> Dict[str, Any]:
    reqs = [_req(r["a"], r) for r in records][:max_single]
    if not reqs:
        return {"n": 0}
    scorer.score_many(reqs[:1])  # warm-up
    t = []
    for q in reqs:
        t0 = time.perf_counter(); scorer.score_many([q]); t.append(time.perf_counter() - t0)
    t0 = time.perf_counter(); scorer.score_many(reqs); tb = time.perf_counter() - t0
    return {"n": len(reqs), "single_outfit_ms_median": round(1000 * float(np.median(t)), 4),
            "single_outfit_ms_p95": round(1000 * float(np.quantile(t, 0.95)), 4),
            "batch_ms_per_outfit": round(1000 * tb / len(reqs), 4), "peak_rss_mb": round(peak_rss_mb(), 1),
            "note": "embedding extraction (encoder) time is NOT included; see `embed` stats"}


def run_evaluation(
    split: Dict[str, Any], garments: Dict[str, Dict[str, Any]], model_scorer: Optional[ModelScorer], seed: int = 0,
    which: str = "test", repo_root: Optional[Path] = None,
) -> Dict[str, Any]:
    recs = split["records"][which]
    rep = split["report"]
    scorers: Dict[str, Any] = {}
    if model_scorer is not None:
        scorers["model"] = model_scorer
    baseline_notes: Dict[str, Any] = {}
    try:
        ts = TsBaseline(garments, repo_root)
        scorers["ts_rules"] = ts
    except BaselineUnavailable as e:
        baseline_notes["ts_rules"] = f"SKIPPED: {e}"
    scorers["category_prior"] = CategoryPriorBaseline(garments)
    scorers["random"] = RandomBaseline(seed)
    res: Dict[str, Any] = {}
    for name, sc in scorers.items():
        try:
            res[name] = evaluate_scorer(sc, recs, seed)
        except BaselineUnavailable as e:
            baseline_notes[name] = f"SKIPPED: {e}"
    if "ts_rules" in scorers:
        res.setdefault("ts_rules", {})["bridge_modes"] = dict(scorers["ts_rules"].modes)
    out: Dict[str, Any] = {
        "split_evaluated": which, "label": split.get("label", ""), "counts": rep["counts"],
        "dropped_straddling": rep["dropped_straddling"], "conflicting_repeats_excluded": rep["conflicting_repeats_excluded"],
        "meaningfulness": rep["meaningfulness"], "leakage_audit_ok": split["audit"]["ok"],
        "results": res, "baseline_notes": baseline_notes,
    }
    if model_scorer is not None:
        out["model_latency"] = latency(model_scorer, recs)
    out["warnings"] = warnings_for(out)
    return out


def warnings_for(ev: Dict[str, Any]) -> List[str]:
    w: List[str] = []
    if not ev["meaningfulness"]["meaningful"]:
        w.append("NOT MEANINGFUL: " + "; ".join(ev["meaningfulness"]["reasons"]) + ". Treat every number below as a pipeline check, not a result.")
    if ev.get("label") == "SYNTHETIC":
        w.append("SYNTHETIC data (planted rule): verifies the pipeline only, says nothing about real taste.")
    if not ev["leakage_audit_ok"]:
        w.append("LEAKAGE AUDIT FAILED: results are invalid.")
    return w


def _fmt(ci: Dict[str, Any]) -> str:
    if not ci or ci.get("mean") is None:
        return "n/a"
    return f"{ci['mean']:.3f} [{ci['lo']:.3f}, {ci['hi']:.3f}] n={ci['n']}"


def to_markdown(ev: Dict[str, Any]) -> str:
    lines: List[str] = []
    for w in ev["warnings"]:
        lines.append(f"> **WARNING** {w}")
    if lines:
        lines.append("")
    c = ev["counts"]
    lines.append(f"Counts: train {c['train']['decisive']} decisive / val {c['val']['decisive']} / test {c['test']['decisive']}; "
                 f"dropped straddling: {ev['dropped_straddling']}; conflicting repeats excluded: {ev['conflicting_repeats_excluded']}")
    lines.append("")
    lines.append("| scorer | decisive pairwise acc (95% bootstrap CI) | tie mean abs gap | neither above accepted | tie-vs-neither score AUC |")
    lines.append("|---|---|---|---|---|")

    def f(x: Any) -> str:
        return "n/a" if x is None else f"{x:.3f}"

    for name, r in ev["results"].items():
        if "decisive" not in r:
            continue
        lines.append(f"| {name} | {_fmt(r['decisive'])} | {f(r['ties']['mean_abs_gap'])} | {f(r['neither']['frac_above_tie_or_winner_outfits'])} | {f(r['neither']['score_auc_tie_vs_neither'])} |")
    for k, v in ev["baseline_notes"].items():
        lines.append(f"\n{k}: {v}")
    m = ev["results"].get("model")
    if m:
        lines.append("\nModel by occasion: " + "; ".join(f"{k}: {_fmt(v)}" for k, v in m["by_occasion"].items()))
        lines.append("Model by weather: " + "; ".join(f"{k}: {_fmt(v)}" for k, v in m["by_weather"].items()))
        if "acceptability_auc" in m:
            lines.append(f"Acceptability head AUC (tie vs neither): {f(m['acceptability_auc']['tie_vs_neither'])}")
    if "model_latency" in ev:
        lines.append(f"Latency/memory: {json.dumps(ev['model_latency'])}")
    return "\n".join(lines)
