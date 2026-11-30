# ranker: outfit preference pipeline (experiment)

Run everything from `experiments/outfit-ranker` (so `python -m ranker.cli` resolves), with `WMW_DATA_DIR` set
(default `~/WearMyWeekData/outfit-ranker`). All private data, embeddings, runs and splits live there, never in the repo.
Data contract: `../docs/DATA_FORMAT.md` (schema_version 1). Optional extension: a garment may carry `pool` (string).

```
python -m ranker.cli smoke                         # end-to-end on SYNTHETIC fixtures, temp dir, HashEncoder (no weights)
python -m ranker.cli embed --encoder openclip      # needs ranker/model.lock.json filled in (model_id + pinned revision)
python -m ranker.cli split --source editorial --seed 0
python -m ranker.cli train --split $WMW_DATA_DIR/splits/split_seed0.json
python -m ranker.cli eval  --run $WMW_DATA_DIR/runs/<timestamp>
python -m unittest discover -s ranker/tests -t .   # tests (torch/Pillow ones skip when the packages are missing)
```
Synthetic data needs `--allow-synthetic-only` (and is labelled SYNTHETIC everywhere); it is never mixed with human sources.

## Splits (garment-disjoint)
Goal: measure generalisation to garments the model has not seen. Garments are clustered (identical sha256; dhash
Hamming <= 6, computed with Pillow when missing; shared `pool`); whole clusters go to train/val/test (70/15/15 by garment
count, seeded). A judgment is kept only if ALL garments of both outfits are in the same split; others are dropped and counted.
Practical consequence for annotation: with independent per-garment assignment almost every pair straddles (P(all 6
garments in one split) ~ 12%, in test ~ 0). Draw both outfits of a judgment from a small pool (~8-15 garments) and write
that pool id in `garment.pool`; the fixtures do this. Repeated/reversed comparisons are canonicalised
(key = unordered outfit sets + occasion + weather band + rain): consistent repeats merge, opposite decisive repeats
(and other inconsistent mixes) are excluded and reported. Only non-deleted judgments of ONE `annotation_source` are used
(several personal annotators need `--annotator`). The split JSON contains a leakage audit (independent recheck of cluster,
sha256 and near-duplicate overlap) and a meaningfulness verdict: fewer than 100 decisive train pairs or 50 decisive test
pairs => **NOT MEANINGFUL**. Bootstrap 95% CIs are always reported.

## Model and loss
Per garment: `gelu(Linear(embedding)) + category_embedding`; outfit = concat(mean-pool, max-pool, context projection
(occasion one-hot, weather band one-hot, rain), item count/6) -> MLP -> two heads: `score` (scalar) and `accept` (logit).
Permutation-invariant (tested), ~30k parameters with a 1152-d encoder (< 1M enforced), AdamW with weight decay, dropout 0.1,
seeded, early stopping on validation pairwise accuracy (if validation has no decisive pairs it falls back to train loss and says so).
Choices:
* `a`/`b` -> Bradley-Terry: `softplus(-(s_winner - s_loser))`.
* `tie` -> auxiliary `tie_weight * (s_a - s_b)^2` (default 0.5), and both outfits are positives of the acceptability head.
* `neither` -> never a decisive pair; both outfits are negatives of the acceptability head.
* acceptability: `accept_weight` (default 0.5) * BCE. Decisive winners/losers are NOT used as accept labels.
Empty groups contribute exactly 0. Outputs go to `$WMW_DATA_DIR/runs/<timestamp>/`: `weights.pt`, `config.json`
(train config, model config, encoder name/revision/dim, sha256 of state.json, split label/seed), `metrics.json`, `split.json`, `eval_*.json|md`.

## Evaluation
On the held-out split: decisive pairwise accuracy (exact score ties count 0.5) with bootstrap CI, by occasion / weather / rain;
for ties the mean |score gap| (compare with the gap on decisive pairs); for `neither` the fraction of (neither, accepted)
outfit pairs where the neither outfit scores higher, plus score AUC and (model only) acceptability-head AUC when both classes
exist; latency (single outfit and batch) and peak RSS (encoder time is separate, see `embed` stats). The same numbers are
printed for the baselines. Warnings (NOT MEANINGFUL, SYNTHETIC, leakage) are printed first.

## Baselines (what they can see)
All baselines see TAGS ONLY (category, colour text, per-category default dressiness/occasions); no pixels.
* `ts_rules`: the app's recommender, via `baseline_ts.ts` (run with the repo's `node_modules/.bin/tsx`; nothing in `src/` is modified).
  Reused verbatim: `rankOutfits` (the real per-outfit score: colour compatibility, dressiness distance, weather fit, dress bonus
  for evening/formal) when the outfit is exactly one valid combination of eligible pieces ("exact"); the exported helpers
  `eligible`, `colorScore`, `weatherOf`, `layerNeed`, `defaultDressiness`. NOT reusable: the scoring closure inside `rankOutfits` is
  not exported, so for other outfits (incomplete, ineligible, several tops, ...) the bridge re-implements the same formula with the
  same constants ("approx") and subtracts 4 per ineligible item and 4 for an incomplete outfit (the app filters those out, it never
  scores them). Layers (outerwear) are chosen separately in the app; the bridge adds a small extension (+1 / -1.5 when a required
  layer is present / missing, +0.25 optional) that is NOT app logic. Favourites, recency/history and "used today" are absent
  (data has none); rain is ignored (the app has no rain concept). Garments have no explicit dressiness/occasion tags in the data
  format, so category defaults from `src/tagging/tagger.ts` are used; with them e.g. nothing is eligible for `formal`, so those
  outfits are all "penalised" and only separated by colour/weather terms. Activewear has no part in the data: first = top, second = bottom.
  Free-text colours are mapped to the app's 13 colour keys (unknown -> neutral 0). Treat `ts_rules` as "the app today, fed default tags".
* `category_prior`: hand-written: +2 complete (top+bottom+shoes or dress+shoes), -1 dress with top/bottom, -1 per duplicated slot,
  activewear +0.5 in workout else -1. (It happens to match part of the synthetic planted rule, so it is strong there.)
* `random`: deterministic hash of (seed, outfit, context).

## Encoders
`HashEncoder` is SYNTHETIC (mean RGB/saturation/brightness of the image plus byte-hash noise): pipeline tests only.
`OpenClipEncoder` loads `hf-hub:<model_id>` (fp32, mps if available else cpu, L2-normalised) and refuses the placeholder revision
`REVISION_TO_PIN` in `model.lock.json`. It was NEVER run here (no weights were downloaded); revision pinning goes through
`huggingface_hub.snapshot_download(revision=...)` + `local-dir:` and is UNVERIFIED against the installed open_clip: if it
cannot be applied the encoder records `pin_warning` and falls back to `hf-hub` main. Check this when pinning.
Embeddings are cached under `$WMW_DATA_DIR/cache/embeddings/<encoder>__<revision>/<sha256>.npy` (incremental).

## Smoke test result (SYNTHETIC)
The smoke command plants a rule (category-complete + at most one bright colour), trains on pools of garments and tests on
unseen pools: ~0.97 pairwise accuracy vs ~0.49 random (n=146). This verifies the pipeline, the splits and the leakage audit.
It is NOT evidence about real taste or about real image embeddings.
