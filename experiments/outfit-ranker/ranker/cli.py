"""Command line: python -m ranker.cli {embed,split,train,eval,smoke} ...  (run from experiments/outfit-ranker)."""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from dataclasses import fields
from pathlib import Path
from typing import Any, Dict, Optional

from . import config
from .data import ensure_dhashes, load_state
from .splits import SourceError, build_split, select_judgments


def make_encoder(name: str, batch_size: int = 16, allow_unpinned: bool = False, revision: Optional[str] = None):
    from .encoders import HashEncoder, OpenClipEncoder

    if name in ("hash", "SYNTHETIC-hash"):
        return HashEncoder()
    model_id = None if name == "openclip" else name
    return OpenClipEncoder(model_id=model_id, revision=revision, batch_size=batch_size, allow_unpinned=allow_unpinned)


def _garments(state: Dict[str, Any], dd: Path) -> Dict[str, Dict[str, Any]]:
    return {g["id"]: g for g in ensure_dhashes(state["garments"], dd)}


def _print_report(split: Dict[str, Any]) -> None:
    r = split["report"]
    print(f"split label={split.get('label') or '-'} seed={split['seed']} clusters={r['clusters']} (largest {r['largest_cluster']})")
    for s, c in r["counts"].items():
        print(f"  {s:5s} garments={c['garments']:4d} comparisons={c['comparisons']:4d} decisive={c['decisive']:4d} tie={c['tie']:3d} neither={c['neither']:3d}")
    print(f"  dropped (garments straddle splits): {r['dropped_straddling']}; merged repeats: {r['merged_repeats']}; "
          f"CONFLICTING repeats excluded: {r['conflicting_repeats_excluded']}; mixed repeats excluded: {r['mixed_repeats_excluded']}; "
          f"identical-outfit pairs dropped: {r['identical_outfit_pairs_dropped']}")
    print(f"  leakage audit: {'OK' if split['audit']['ok'] else 'FAILED ' + str(split['audit']['violations'][:5])}")
    m = r["meaningfulness"]
    if not m["meaningful"]:
        print("  *** NOT MEANINGFUL: " + "; ".join(m["reasons"]))


def cmd_embed(a: argparse.Namespace) -> int:
    from .embeddings import extract

    dd = config.data_dir(a.data_dir)
    st = load_state(dd)
    enc = make_encoder(a.encoder, a.batch_size, a.allow_unpinned)
    _, stats = extract(st["garments"], dd, enc, batch_size=a.batch_size)
    print(json.dumps(stats, indent=2))
    return 0


def cmd_split(a: argparse.Namespace) -> int:
    dd = config.data_dir(a.data_dir)
    st = load_state(dd)
    try:
        js, label = select_judgments(st, a.source, a.annotator, a.allow_synthetic_only)
    except SourceError as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    st = dict(st, garments=ensure_dhashes(st["garments"], dd))
    sp = build_split(st, js, a.seed, label=label)
    out = Path(a.out) if a.out else dd / "splits" / f"split_seed{a.seed}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(sp), encoding="utf-8")
    _print_report(sp)
    print(f"written {out}")
    return 0 if sp["audit"]["ok"] else 3


def _train_cfg(a: argparse.Namespace):
    from .train import TrainConfig

    kw = {f.name: getattr(a, f.name) for f in fields(TrainConfig) if getattr(a, f.name, None) is not None}
    return TrainConfig(**kw)


def cmd_train(a: argparse.Namespace) -> int:
    from .embeddings import extract
    from .train import new_run_dir, save_run, train

    dd = config.data_dir(a.data_dir)
    st = load_state(dd)
    split = json.loads(Path(a.split).read_text(encoding="utf-8"))
    if not split["audit"]["ok"]:
        print("refused: split fails the leakage audit", file=sys.stderr)
        return 3
    garments = _garments(st, dd)
    enc = make_encoder(a.encoder, a.batch_size, a.allow_unpinned)
    emb, stats = extract(st["garments"], dd, enc, batch_size=a.batch_size)
    cfg = _train_cfg(a)
    dim = int(next(iter(emb.values())).shape[-1])  # enc.dim is only known after the model is loaded; cached embeddings skip loading
    model, metrics = train(split, garments, emb, dim, cfg)
    metrics["embedding_stats"] = stats
    run = save_run(Path(a.out) if a.out else new_run_dir(dd), model, metrics, cfg, split, dd, enc.name, enc.revision, dim)
    m = metrics
    print(f"run {run}\n  params={m['n_params']} best_epoch={m['best_epoch']} train_acc={m['train_pair_acc']:.3f} val_acc={m['val_pair_acc']:.3f} (monitor: {m['early_stopping_monitor']})")
    return 0


def cmd_eval(a: argparse.Namespace) -> int:
    from .embeddings import extract
    from .evaluate import ModelScorer, run_evaluation, to_markdown
    from .train import load_run

    dd = config.data_dir(a.data_dir)
    st = load_state(dd)
    run = Path(a.run)
    model, meta = load_run(run)
    split = json.loads((run / "split.json").read_text(encoding="utf-8"))
    garments = _garments(st, dd)
    e = meta["encoder"]
    enc = make_encoder("hash" if e["name"].startswith("SYNTHETIC") else e["name"], allow_unpinned=a.allow_unpinned, revision=e["revision"])
    emb, _ = extract(st["garments"], dd, enc)
    ev = run_evaluation(split, garments, ModelScorer(model, emb, garments, e["dim"]), seed=a.seed, which=a.which)
    (run / f"eval_{a.which}.json").write_text(json.dumps(ev, indent=2), encoding="utf-8")
    md = to_markdown(ev)
    (run / f"eval_{a.which}.md").write_text(md, encoding="utf-8")
    print(md)
    return 0


def cmd_smoke(a: argparse.Namespace) -> int:
    """End-to-end on SYNTHETIC fixtures with HashEncoder in a temp dir. Verifies the pipeline, NOT taste."""
    import numpy as np

    repo = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repo))
    from fixtures.make_synthetic import make

    from .embeddings import extract
    from .evaluate import ModelScorer, run_evaluation, to_markdown
    from .train import TrainConfig, save_run, train

    with tempfile.TemporaryDirectory(prefix="wmw-smoke-") as tmp:
        dd = Path(tmp) / "data"
        make(dd, seed=a.seed)
        st = load_state(dd)
        js, label = select_judgments(st, "synthetic", None, allow_synthetic_only=True)
        st = dict(st, garments=ensure_dhashes(st["garments"], dd))
        garments = {g["id"]: g for g in st["garments"]}
        split = build_split(st, js, a.seed, label=label)
        _print_report(split)
        if not split["audit"]["ok"]:
            print("SMOKE FAILED: leakage audit", file=sys.stderr)
            return 3
        enc = make_encoder("hash")
        emb, stats = extract(st["garments"], dd, enc)
        print("embeddings:", json.dumps(stats))
        cfg = TrainConfig(seed=a.seed, epochs=a.epochs)
        model, metrics = train(split, garments, emb, enc.dim, cfg, log=print)
        save_run(dd / "runs" / "smoke", model, metrics, cfg, split, dd, enc.name, enc.revision, enc.dim)
        ev = run_evaluation(split, garments, ModelScorer(model, emb, garments, enc.dim), seed=a.seed)
        print(to_markdown(ev))
        m = ev["results"]["model"]["decisive"]
        rnd = ev["results"]["random"]["decisive"]
        ok = m["mean"] is not None and m["mean"] >= 0.65 and m["mean"] > (rnd["mean"] or 0.5) + 0.1
        print(f"\nSMOKE {'PASSED' if ok else 'FAILED'}: model acc {m['mean']} vs random {rnd['mean']} on held-out garments (SYNTHETIC planted rule; pipeline check only)")
        return 0 if ok else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ranker")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--data-dir", default=None, help="default: $WMW_DATA_DIR")

    e = sub.add_parser("embed"); common(e)
    e.add_argument("--encoder", default="openclip", help="hash | openclip | <hf model id>")
    e.add_argument("--batch-size", type=int, default=16)
    e.add_argument("--allow-unpinned", action="store_true")
    e.set_defaults(fn=cmd_embed)

    s = sub.add_parser("split"); common(s)
    s.add_argument("--seed", type=int, default=config.DEFAULT_SEED)
    s.add_argument("--source", choices=config.SOURCES, default=None)
    s.add_argument("--annotator", default=None)
    s.add_argument("--allow-synthetic-only", action="store_true")
    s.add_argument("--out", default=None)
    s.set_defaults(fn=cmd_split)

    t = sub.add_parser("train"); common(t)
    t.add_argument("--split", required=True)
    t.add_argument("--encoder", default="openclip")
    t.add_argument("--batch-size", type=int, default=128)
    t.add_argument("--allow-unpinned", action="store_true")
    t.add_argument("--out", default=None)
    t.add_argument("--seed", type=int, default=None)
    for n, ty in (("epochs", int), ("lr", float), ("weight_decay", float), ("patience", int), ("tie_weight", float),
                  ("accept_weight", float), ("proj", int), ("hidden", int), ("dropout", float)):
        t.add_argument(f"--{n.replace('_', '-')}", dest=n, type=ty, default=None)
    t.set_defaults(fn=cmd_train)

    v = sub.add_parser("eval"); common(v)
    v.add_argument("--run", required=True)
    v.add_argument("--which", choices=["test", "val"], default="test")
    v.add_argument("--seed", type=int, default=0)
    v.add_argument("--allow-unpinned", action="store_true")
    v.set_defaults(fn=cmd_eval)

    m = sub.add_parser("smoke")
    m.add_argument("--seed", type=int, default=0)
    m.add_argument("--epochs", type=int, default=150)
    m.set_defaults(fn=cmd_smoke)
    return p


def main(argv: Optional[list] = None) -> int:
    a = build_parser().parse_args(argv)
    return int(a.fn(a))


if __name__ == "__main__":
    sys.exit(main())
