# Feasibility report (2026-11-29, first local experiment)

## Verdict
The experiment is **ready for real human annotations**; it has produced **no evidence about recommendation quality** yet. Everything measured so far is plumbing or synthetic.

## What actually ran
| Item | Result | Kind |
|---|---|---|
| Annotator unit tests | 19 pass | simulated/automated |
| Annotator driven in Chromium (Playwright, scratch script): import 8 generated photos, pool, confirm categories, random pair, Prefer A/B via button and key, history, reload persistence | worked; a stray "null" text bug found and fixed | live UI, generated images |
| Pipeline unit tests | 40 pass (torch, Pillow, tsx baseline bridge included) | automated |
| `ranker.cli smoke` (HashEncoder, synthetic planted rule, unseen pools) | model 0.966 vs random 0.486 pairwise accuracy; leakage audit OK | SYNTHETIC, proves the pipeline only |
| Real encoder (Marqo-FashionSigLIP @ c56244cc) end-to-end on the same synthetic images: embed, split, train, eval | model 0.986 [0.966,1.0] vs category_prior 0.829, TS rules 0.685, random 0.486 | SYNTHETIC labels, real encoder: confirms loading, pinning (no `pin_warning`), caching |
| Encoder speed on this Mac (M2, 8 GB, MPS) | 12 s one-time load; ~40 ms/image after; ~1.2-1.6 GB peak RSS; ranker scoring ~0.2 ms/outfit, ~66k parameters | measured |
| Real human judgments, real garment photos | none | **not done** |

Disclosure: my first `embed` run fetched the whole encoder repository (~4.4 GB: duplicate `.bin`/safetensors copies and ONNX files) instead of the two needed files (~0.8 GB). That was a bug in `ranker/encoders.py` (`snapshot_download` without `allow_patterns`), now fixed; I deleted the unneeded files from the local Hugging Face cache (cache is ~0.96 GB). No paid service was involved.

## Encoder choice
Marqo-FashionSigLIP (open_clip, Apache-2.0 tag, 203M params, 768-d, 0.8 GB) for the first experiment: it loads through one dependency (open_clip), needs no remote code and runs on this Mac. FashionCLIP 2.0 (0.6 GB, MIT, transformers) is the comparison arm if the first results justify it; its training data (Farfetch) is unreleased. Neither model learns outfit compatibility; both only embed single garments. Published benchmarks (text/category-to-product retrieval, zero-shot classification) measure garment retrieval/classification, not outfit quality. License questions (training data of both, WebLI/LAION upstream, Polyvore) are unresolved: treat as research-only. See RESEARCH.md.
VICTOR (Papadopoulos et al.) is the design reference: precomputed item embeddings into a small Transformer, trained on synthetic mismatches in Polyvore. We reuse the idea of an embedding-sequence scorer but train on pairwise human preferences. Polyvore Outfits is gated (academic/non-profit), catalogue-style, with no occasion/weather/personal preference: usable only as optional pre-training after an access request, not as the first dataset.

## Treatment of judgments
Decisive (A/B): Bradley-Terry pairwise loss. Tie: pulls the two scores together and counts both as acceptable. Neither: both count as unacceptable (acceptability head only). Repeats/reversals are canonicalised; contradicting repeats are excluded and reported. Splits are garment-disjoint, by near-duplicate-aware clusters and by pool; judgments touching several splits are dropped and counted. Below 100 decisive train or 50 decisive test pairs the report says NOT MEANINGFUL; 95% bootstrap intervals are always shown.

## Evaluation plan
1. Garment recognition (separate): zero-shot/linear-probe category accuracy of the encoder on your confirmed categories vs the current Gemini tags; reported per category.
2. Outfit ranking: held-out pairwise accuracy and CI vs TS rules, category prior, random; per occasion/weather; tie/neither behaviour. Decision rule: adopt only if the lower CI bound beats the best baseline on the garment-disjoint test AND there are at least 50 decisive test pairs.
3. Occasion/weather suitability: acceptability AUC (tie vs neither) and the share of "neither" outfits ranked above accepted ones.
4. Latency/memory: measured per release (embedding on-device/server vs scoring).
5. Personalisation (later): per-user judgments, fine-tune a small per-user head; needs far more data per user (assume >=100 pairs) and is out of scope for the first batch.

## Integration contract (future; nothing wired)
* The app keeps `src/logic/` as the constraint layer (availability, occasion/dressiness window, weather/layers). A trained model only RE-RANKS already-eligible candidate outfits through a pure interface `score(candidates, context, modelVersion) -> number[]` (see ROADMAP "ranking interface"); the baseline implements the same interface.
* Backend (`server/`, authenticated, quota-limited): `POST /v1/embed-garment` (one photo, owner-checked) -> 768-d vector stored per garment in a Postgres table keyed by (garment id, encoder name+revision); `POST /v1/rank-outfits` scores candidate outfits from stored embeddings. Both under the existing session verification, ownership checks and quotas.
* Versioning: every stored embedding and every ranking carries encoder revision + ranker version; outfits record the recommendation version that produced them; a new encoder revision means a lazy re-embed. Weights are stored in a private bucket/registry outside Git.
* Consent: training on users' photos or feedback requires a separate, revocable opt-in (not part of sign-up or of the AI-analysis consent), stored per user with a version; only opted-in data enters shared training; withdrawal removes the user's data from future runs. Editorial and personal judgments stay in separate sources.

## Costs and hosting
See COSTS.md (official prices where readable; AWS/GCP not read). Short version: retraining the tiny ranker is free locally; an always-on CPU container is about $46-49/month at any user count, scale-to-zero is cents but a first request waits ~12 s; Supabase Pro ($25) holds embeddings up to the 10,000-user scenario. Server latency and cold starts are assumptions, not measurements. Nothing was rented, deployed or uploaded.

## Known limitations
* One closet makes a garment-disjoint test hard: create 3-4 pools of 10-12 garments and compare within pools.
* The baseline sees tags only (category, colour, category default dressiness); the TS score closure is not exported, so some outfits are scored by an approximate re-implementation (documented in ranker/README.md).
* Pinning through `snapshot_download` + `local-dir:` loading was verified on this machine only.
* The annotator was driven by a scripted browser on generated images, not yet by a person with real photos.

## First annotation session (exact steps)
1. Photograph 36-48 garments against a plain background (one item per photo, whole item visible), in 3-4 groups of 10-12 that could be a small wardrobe each (3-4 tops, 3 bottoms, 2-3 shoes, a dress or jacket). Put them in a folder anywhere (not in the repo), e.g. `~/Desktop/wmw-batch1`.
2. From the repo root run `python3 experiments/outfit-ranker/annotator/server.py` and open http://127.0.0.1:8765. Progress is saved after every action to `~/WearMyWeekData/outfit-ranker/state.json` and survives restarts.
3. Garments tab: type the pool name ("set1") in "New imports go to pool", drag that group's photos in; change the pool name and import the next group. Fix each category in the dropdown and press Confirm.
4. Compare tab: choose the occasion and weather, choose the Pool, press "Random pair" (or click garments), then 1 = Prefer A, 2 = Prefer B, 3 = Equally good, 4 = Neither suitable; add reasons when obvious. Aim for ~60 judgments per pool and ~200-240 in total; vary occasions and weather.
5. Fix mistakes in History. Stop whenever you like: closing the browser or the server loses nothing; restart with the same command.
6. When done run the "Train and evaluate" commands in the README and read the verdict line (NOT MEANINGFUL means more judgments are needed).
