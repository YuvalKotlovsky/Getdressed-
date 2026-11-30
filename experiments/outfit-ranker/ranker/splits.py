"""Garment-disjoint splits, judgment canonicalisation and the leakage audit.

Why garment-disjoint: the goal is to generalise to garments the model has never seen. If the same (or a
near-identical) garment photo appears in train and test, the score would mostly measure memorisation.
"""
from __future__ import annotations

import random
from collections import defaultdict
from typing import Any, Dict, FrozenSet, Iterable, List, Optional, Sequence, Set, Tuple

from . import config
from .data import hamming_hex

SPLITS = ("train", "val", "test")


class SourceError(ValueError):
    pass


# --------------------------------------------------------------------------- source selection
def select_judgments(
    state: Dict[str, Any],
    source: Optional[str] = None,
    annotator_id: Optional[str] = None,
    allow_synthetic_only: bool = False,
) -> Tuple[List[Dict[str, Any]], str]:
    """Non-deleted judgments of ONE annotation_source. Never mixes sources.

    Returns (judgments, label). The label is "SYNTHETIC" for synthetic data, else the source name.
    """
    live = [j for j in state.get("judgments", []) if not j.get("deleted")]
    present = sorted({j["annotation_source"] for j in live})
    if source is None:
        if len(present) > 1:
            raise SourceError(f"state mixes annotation sources {present}; pass an explicit source (never mixed)")
        if not present:
            raise SourceError("no live judgments")
        source = present[0]
    if source not in config.SOURCES:
        raise SourceError(f"unknown source {source!r}")
    if source == "synthetic" and not allow_synthetic_only:
        raise SourceError("synthetic judgments need --allow-synthetic-only (pipeline checks only; says nothing about taste)")
    sel = [j for j in live if j["annotation_source"] == source]
    if source == "user_personal":
        annotators = sorted({j["annotator_id"] for j in sel})
        if annotator_id is None and len(annotators) > 1:
            raise SourceError(f"several personal annotators {annotators}; pass annotator_id")
        if annotator_id is not None:
            sel = [j for j in sel if j["annotator_id"] == annotator_id]
    elif annotator_id is not None:
        sel = [j for j in sel if j["annotator_id"] == annotator_id]
    return sel, ("SYNTHETIC" if source == "synthetic" else source)


# --------------------------------------------------------------------------- canonicalisation
def canonicalise(judgments: Sequence[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Merge repeated / A-B swapped judgments of the same comparison.

    Key = (unordered pair of outfit sets, occasion, weather band, rain). The two outfits are put in a
    canonical order (sorted id tuples); the outcome is expressed relative to it ('a' = first in canonical order).
    Repeats that agree are merged (n_repeats counted). Repeats with opposite decisive choices are CONFLICTS and are
    excluded; so are other inconsistent mixes (decisive vs tie/neither, tie vs neither): reported as 'mixed'.
    Comparisons of an outfit with itself are dropped.
    """
    groups: Dict[Tuple, List[Tuple[str, str]]] = defaultdict(list)
    meta: Dict[Tuple, Dict[str, Any]] = {}
    identical = 0
    for j in judgments:
        A = tuple(sorted(j["outfit_a"]))
        B = tuple(sorted(j["outfit_b"]))
        if frozenset(A) == frozenset(B):
            identical += 1
            continue
        flipped = B < A
        first, second = (B, A) if flipped else (A, B)
        choice = j["choice"]
        if flipped and choice in ("a", "b"):
            choice = "b" if choice == "a" else "a"
        rain = bool(j["weather"].get("rain", False))
        key = (first, second, j["occasion"], j["weather"]["band"], rain)
        groups[key].append((choice, j["id"]))
        meta.setdefault(key, {"occasion": j["occasion"], "band": j["weather"]["band"], "rain": rain})
    out: List[Dict[str, Any]] = []
    conflicts: List[Dict[str, Any]] = []
    mixed: List[Dict[str, Any]] = []
    merged_repeats = 0
    for key, items in groups.items():
        choices = {c for c, _ in items}
        ids = [i for _, i in items]
        first, second = key[0], key[1]
        if len(items) > 1:
            merged_repeats += len(items) - 1
        if {"a", "b"} <= choices:
            conflicts.append({"first": list(first), "second": list(second), "judgment_ids": ids})
            continue
        if len(choices) > 1:
            mixed.append({"first": list(first), "second": list(second), "choices": sorted(choices), "judgment_ids": ids})
            continue
        out.append({
            "a": list(first), "b": list(second), **meta[key],
            "outcome": next(iter(choices)), "n_repeats": len(items), "judgment_ids": ids,
        })
    out.sort(key=lambda r: (r["a"], r["b"], r["occasion"], r["band"], r["rain"]))
    report = {
        "input_judgments": len(judgments),
        "identical_outfit_pairs_dropped": identical,
        "merged_repeats": merged_repeats,
        "conflicting_repeats_excluded": len(conflicts),
        "mixed_repeats_excluded": len(mixed),
        "conflicts": conflicts,
        "mixed": mixed,
        "comparisons": len(out),
    }
    return out, report


def winner_loser(rec: Dict[str, Any]) -> Tuple[List[str], List[str]]:
    if rec["outcome"] == "a":
        return rec["a"], rec["b"]
    if rec["outcome"] == "b":
        return rec["b"], rec["a"]
    raise ValueError("not decisive")


# --------------------------------------------------------------------------- clustering
def cluster_garments(garments: Sequence[Dict[str, Any]], max_hamming: int = config.DHASH_MAX_HAMMING) -> List[List[str]]:
    """Connected components over: identical sha256, near-identical dhash (Hamming <= max_hamming; O(n^2), fine for
    hundreds) and, when garments carry the OPTIONAL field `pool` (an extension of the data format), a shared pool.

    Pools matter in practice: an outfit pair has up to 12 garments and they must ALL land in the same split, so with
    independent per-garment assignment almost no judgment would survive. Annotating pairs drawn from small pools
    (~8-15 garments) lets whole pools be assigned to train/val/test.
    """
    ids = [g["id"] for g in garments]
    parent = {i: i for i in ids}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    by_sha: Dict[str, str] = {}
    for g in garments:
        s = g.get("sha256")
        if s:
            if s in by_sha:
                union(g["id"], by_sha[s])
            else:
                by_sha[s] = g["id"]
    by_pool: Dict[str, str] = {}
    for g in garments:
        pool = g.get("pool")
        if pool:
            if pool in by_pool:
                union(g["id"], by_pool[pool])
            else:
                by_pool[pool] = g["id"]
    gs = [g for g in garments if g.get("dhash")]
    for i in range(len(gs)):
        for k in range(i + 1, len(gs)):
            if hamming_hex(gs[i]["dhash"], gs[k]["dhash"]) <= max_hamming:
                union(gs[i]["id"], gs[k]["id"])
    comp: Dict[str, List[str]] = defaultdict(list)
    for i in ids:
        comp[find(i)].append(i)
    return sorted((sorted(v) for v in comp.values()), key=lambda c: c[0])


def assign_clusters(clusters: Sequence[Sequence[str]], seed: int, ratios: Tuple[float, float, float] = config.SPLIT_RATIOS) -> Dict[str, str]:
    """Whole clusters -> train/val/test, seeded, greedy by remaining deficit (by garment count)."""
    rng = random.Random(seed)
    order = list(range(len(clusters)))
    rng.shuffle(order)
    order.sort(key=lambda i: -len(clusters[i]))  # big clusters first; equal sizes keep their shuffled order (stable sort)
    total = sum(len(c) for c in clusters)
    target = {s: r * total for s, r in zip(SPLITS, ratios)}
    have = {s: 0 for s in SPLITS}
    out: Dict[str, str] = {}
    for idx in order:
        c = clusters[idx]
        best = max(SPLITS, key=lambda s: (target[s] - have[s]) / max(target[s], 1e-9))
        for gid in c:
            out[gid] = best
        have[best] += len(c)
    return out


# --------------------------------------------------------------------------- split building
def build_split(
    state: Dict[str, Any],
    judgments: Sequence[Dict[str, Any]],
    seed: int = config.DEFAULT_SEED,
    ratios: Tuple[float, float, float] = config.SPLIT_RATIOS,
    label: str = "",
    max_hamming: int = config.DHASH_MAX_HAMMING,
) -> Dict[str, Any]:
    """`state['garments']` must carry dhash (use data.ensure_dhashes first)."""
    garments = state["garments"]
    clusters = cluster_garments(garments, max_hamming)
    gsplit = assign_clusters(clusters, seed, ratios)
    comps, canon_report = canonicalise(judgments)
    per: Dict[str, List[Dict[str, Any]]] = {s: [] for s in SPLITS}
    straddling = 0
    unknown = 0
    for rec in comps:
        if any(g not in gsplit for g in rec["a"] + rec["b"]):
            unknown += 1  # hand-edited state: judgment references a garment that does not exist; excluded, reported
            continue
        sp = {gsplit[g] for g in rec["a"] + rec["b"]}
        if len(sp) == 1:
            per[next(iter(sp))].append(rec)
        else:
            straddling += 1
    counts = {
        s: {
            "comparisons": len(per[s]),
            "decisive": sum(r["outcome"] in ("a", "b") for r in per[s]),
            "tie": sum(r["outcome"] == "tie" for r in per[s]),
            "neither": sum(r["outcome"] == "neither" for r in per[s]),
            "garments": sum(1 for v in gsplit.values() if v == s),
        }
        for s in SPLITS
    }
    split = {
        "seed": seed, "ratios": list(ratios), "label": label, "max_hamming": max_hamming,
        "garment_split": gsplit, "clusters": [list(c) for c in clusters],
        "records": per,
        "report": {
            **{k: v for k, v in canon_report.items()},
            "dropped_straddling": straddling,
            "dropped_unknown_garment": unknown,
            "garments_without_dhash": sum(1 for g in garments if not g.get("dhash")),  # near-duplicates of these cannot be detected
            "counts": counts,
            "clusters": len(clusters),
            "largest_cluster": max((len(c) for c in clusters), default=0),
        },
    }
    split["report"]["meaningfulness"] = meaningfulness(counts)
    split["audit"] = audit_leakage(garments, split, max_hamming)
    return split


def meaningfulness(counts: Dict[str, Dict[str, int]]) -> Dict[str, Any]:
    reasons = []
    if counts["train"]["decisive"] < config.MIN_TRAIN_DECISIVE:
        reasons.append(f"train has {counts['train']['decisive']} decisive pairs (< {config.MIN_TRAIN_DECISIVE})")
    if counts["test"]["decisive"] < config.MIN_TEST_DECISIVE:
        reasons.append(f"test has {counts['test']['decisive']} decisive pairs (< {config.MIN_TEST_DECISIVE})")
    return {"meaningful": not reasons, "reasons": reasons,
            "min_train_decisive": config.MIN_TRAIN_DECISIVE, "min_test_decisive": config.MIN_TEST_DECISIVE}


# --------------------------------------------------------------------------- leakage audit
def audit_leakage(garments: Sequence[Dict[str, Any]], split: Dict[str, Any], max_hamming: int = config.DHASH_MAX_HAMMING) -> Dict[str, Any]:
    """Independent re-check (does not trust the clustering): returns {'ok', 'violations'}.

    Checks: every garment of every judgment in split S is assigned to S; no cluster, sha256 or near-duplicate
    (dhash Hamming <= max_hamming) spans two splits.
    """
    gsplit: Dict[str, str] = split["garment_split"]
    v: List[str] = []
    for s, recs in split["records"].items():
        for r in recs:
            for g in r["a"] + r["b"]:
                if gsplit.get(g) != s:
                    v.append(f"garment {g} used by a {s} judgment but assigned to {gsplit.get(g)}")
    for c in split.get("clusters", []):
        spl = {gsplit.get(g) for g in c}
        if len(spl) > 1:
            v.append(f"cluster {c} spans splits {sorted(map(str, spl))}")
    by_sha: Dict[str, Set[str]] = defaultdict(set)
    for g in garments:
        if g.get("sha256") and g["id"] in gsplit:
            by_sha[g["sha256"]].add(gsplit[g["id"]])
    for sha, sps in by_sha.items():
        if len(sps) > 1:
            v.append(f"sha256 {sha[:12]} appears in splits {sorted(sps)}")
    gs = [g for g in garments if g.get("dhash") and g["id"] in gsplit]
    for i in range(len(gs)):
        for k in range(i + 1, len(gs)):
            if gsplit[gs[i]["id"]] != gsplit[gs[k]["id"]] and hamming_hex(gs[i]["dhash"], gs[k]["dhash"]) <= max_hamming:
                v.append(f"near-duplicate {gs[i]['id']}~{gs[k]['id']} across {gsplit[gs[i]['id']]}/{gsplit[gs[k]['id']]}")
    return {"ok": not v, "violations": v}
