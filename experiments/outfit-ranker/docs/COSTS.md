# Cost estimate: outfit ranker (frozen encoder + tiny ranker)

Checked 2026-11-29. Labels: **[page]** = read from an official page; **[calc]** = my arithmetic; **[assumed]** = my assumption; **[brief]** = measured figure given in the task.
Nothing here is a quote or a commitment. Deploying or renting anything needs the owner's separate decision.

## Sources (official, fetched 2026-11-29)
- Supabase: https://supabase.com/pricing
- Modal: https://modal.com/pricing
- Hugging Face Inference Endpoints: https://huggingface.co/docs/inference-endpoints/pricing
- AWS EC2 / Lambda / Google Cloud pages were NOT read; no prices from them are used.
- Gemini figures ($0.30/M input, $2.50/M output, ~258 tokens/image) come from the task brief. `server/README.md` does not exist on this branch, so I could not re-check them in the repo.

## Prices used [page]
| Item | Price |
|---|---|
| Modal T4 / L4 | $0.000164 / $0.000222 per second ($0.59 / $0.80 per hour [calc]) |
| Modal CPU | $0.0000131 per physical core-second (1 core = 2 vCPU); memory $0.00000222 per GiB-second |
| Modal free credit | Starter $30/month (Functions and Sandboxes) |
| HF Endpoints AWS CPU x2 (2 vCPU, 4 GB) | $0.067/h; GCP CPU x1 (1 vCPU, 2 GB) $0.050/h |
| HF Endpoints AWS T4 / L4 | $0.50/h / $0.80/h (GCP L4 $0.70/h); billed per minute while initializing or running; a scaled-to-zero endpoint still counts against quota |
| Supabase Free | $0; DB 500 MB; storage 1 GB; egress 5 GB; shared CPU, 500 MB RAM |
| Supabase Pro | from $25/month; DB 8 GB; storage 100 GB; egress 250 GB; DB overage $0.125/GB; storage overage $0.0213/GB |

## Workload assumptions
| Symbol | Value | Label |
|---|---|---|
| U | 100 / 1,000 / 10,000 MAU | given |
| Garments per user | 50 at start, +10/month | given |
| Embedding | 768 float32 = 3 KB | brief |
| Encoder speed | 0.04 s/image (MPS), 12 s load, 1.6 GB RSS | brief |
| Server CPU speed | 0.5 s/image (conservative, UNMEASURED) | assumed |
| GPU speed | 0.04 s/image (same as MPS, UNMEASURED on T4) | assumed |
| Photo size stored | 300 KB each (resized) | assumed |
| Ranker | 0.2 ms/outfit; 200 candidate outfits/user/day | brief / assumed |
| Month 730 h = 2,628,000 s | | calc |

## (A) Training cost
- Ranker retrain on cached embeddings: seconds on CPU. Locally: $0.
- Rented, 1 core + 2 GiB for 60 s on Modal: 60 x (0.0000131 + 2 x 0.00000222) = $0.00105 per run [calc]. Nightly for 30 days is about $0.03/month [calc].
- GPU hour-equivalent [calc from page]: Modal T4 $0.59, L4 $0.80; HF T4 $0.50, L4 $0.80. A GPU is not needed for the ranker.
- Only if the encoder were ever fine-tuned (not planned): 1 T4-hour nightly = 30 x $0.59 = $17.7/month on Modal [calc].
- Recommendation: train locally or on a free CI/CPU job. Renting is not justified.

## (B) Inference workload
Embeddings are computed once per garment photo. Formulas: month-1 embeddings = 50U; steady = 10U/month; year-1 garments = 50U + 12 x 10U = 170U [calc].

| | 100 MAU | 1,000 MAU | 10,000 MAU |
|---|---|---|---|
| Embeddings, month 1 | 5,000 | 50,000 | 500,000 |
| Embeddings, steady/month | 1,000 | 10,000 | 100,000 |
| CPU hours, month 1 (x0.5 s) | 0.7 | 6.9 | 69 |
| CPU hours, steady | 0.14 | 1.4 | 13.9 |
| Scoring/day (U x 200 x 0.2 ms) | 4 s | 40 s | 400 s |
| Embedding storage after year 1 (170U x 3 KB) | 51 MB | 510 MB | 5.1 GB |
| Photo storage after year 1 (170U x 0.3 MB) | 5.1 GB | 51 GB | 510 GB |

All rows are [calc] from assumptions. Scoring is negligible: it can run on-device or in the existing backend with no extra service.
Embedding row overhead in Postgres (tuple header, row id/user id columns, TOAST for jsonb) is unmeasured; I assume up to 2x, so up to 10 GB at 10,000 MAU.

### (i) Always-on small CPU container
- Modal-style CPU, 1 core + 2 GiB (needs >= 1.6 GB RSS, so 2 GiB is tight): 2,628,000 x (0.0000131 + 2 x 0.00000222) = **$46/month** [calc].
- HF CPU x2 (2 vCPU, 4 GB): $0.067 x 730 = **$48.9/month** [calc from page]; the page's own example says $46.72 with the deprecated rate.
- Capacity check at 0.5 s/image: one container does about 5.2M images/month (2.6M s / 0.5). It covers every scenario, even month 1 at 10,000 MAU (500k). It does not cover bursts, because the embeddings arrive in the first days after sign-up.
- The fixed cost is the same for 100 and 10,000 users.

### (ii) Scale-to-zero (Modal-style, pay per second)
Formula: cost = N x t_img x rate + cold_starts x 12 s x rate.
- CPU (1 core + 2 GiB = $0.0000175/s): per image 0.5 s = $0.0000088. Month 1: 100 -> $0.04, 1,000 -> $0.44, 10,000 -> $4.4. Steady: $0.01 / $0.09 / $0.88 [calc].
- GPU T4 ($0.000164/s): per image 0.04 s = $0.0000066. Month 1: $0.03 / $0.33 / $3.28. Steady: $0.01 / $0.07 / $0.66 [calc].
- Cold starts: each costs 12 s x rate = $0.0021 (T4) or $0.00021 (CPU) [calc]. Assume 2,000 cold starts/month: +$3.9 (T4) or +$0.4 (CPU) [assumed + calc].
- All three scenarios stay under the Modal Starter $30/month free credit [page] on this arithmetic, if the free credit applies to this use.
- UX cost: the first photo after idle waits about 12 s + inference. Batching one user's photos in one call amortizes it.

### (iii) Hosted dedicated endpoint (HF)
- CPU x2: about $49/month (as in (i)). T4: $0.50 x 730 = **$365/month**; L4: $584 (AWS) / $511 (GCP) [calc]. These are not justified at these volumes, since a CPU is enough.
- Scale-to-zero on HF endpoints exists but still counts against quota; its cold-start time for this model is unknown.

## (C) Supabase relevance
- **Free**: 500 MB DB holds embeddings for 100 MAU (51 MB) and about 1,000 MAU year 1 (510 MB raw, over the limit once overhead is included). Free storage is 1 GB, so photos (5.1 GB at 100 MAU) exceed it. The app's existing sync already needs Pro for any real user count [calc].
- **Pro $25/month**: 8 GB DB covers 10,000 MAU embeddings raw (5.1 GB); with 2x overhead 10 GB means about 2 GB x $0.125 = $0.25/month extra [calc]. Photos at 10,000 MAU: 510 GB vs 100 GB included, so 410 GB x $0.0213 = $8.7/month [calc, depends on the 300 KB assumption].
- Embeddings are read per ranking request only. A plain table (user id, item id, `real[]` or `vector(768)`) is enough. No ANN index is needed since search is per user over about 50-200 rows; skip HNSW. Egress: a user's whole set is 150-600 KB; a 5 GB Free egress cap is not a problem for embeddings (photos dominate).
- Pro includes a $10 compute credit for a Micro instance. The ranker could run in the existing backend instead of a new service.

## (D) Versus Gemini Flash-Lite per photo [brief figures]
- Input: 258 tokens x $0.30/M = $0.0000774. Output, assumed 150 tokens x $2.50/M = $0.000375. Total about **$0.00045/photo** [calc].
- Month-1 bulk onboarding with Gemini: 5,000 -> $2.3; 50,000 -> $22.6; 500,000 -> $226 [calc].
- Self-hosted compute per photo: $0.0000088 (CPU, scale-to-zero) [calc], about 50x cheaper per call.
- Always-on break-even: $46 / $0.00045 = **about 102,000 photos/month** [calc]. Below that, an API is cheaper than a 24/7 container; scale-to-zero self-hosting has no fixed cost and wins on pure compute at any volume.
- They are not interchangeable: Gemini returns structured tags (category, colour, dressiness) and an embedding returns a similarity vector for the ranker. The system probably needs both. The real saving is that the embedding is computed once and then reused for every outfit.
- Self-hosting also costs engineering and ops time, which this table does not price.

## NOT known
- Real server CPU latency (0.5 s/image is a guess; ONNX/quantised could be several times faster); T4/L4 latency of this model.
- Cold-start behaviour (12 s load is from a laptop; container image pull and 0.8 GB weight download on first start are extra).
- Egress and network cost for moving photos to the encoder; egress from other clouds.
- Postgres row/TOAST overhead of the embedding table; actual photo size after the app's resize.
- Whether Modal's free credit would apply; AWS/GCP/Lambda prices (pages not read); taxes, regional prices, plan changes after 2026-11-29.
- Quota/abuse control for an embedding endpoint (it would need the same auth + quota gate as `/v1/analyze-photo` in CLAUDE.md before being public).
- Rights/licence of Marqo-FashionSigLIP for commercial use: not checked here.
