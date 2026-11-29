# Outfit ranker experiment: encoder, license and dataset research

Checked on 2026-11-29 (UTC). Read-only research; nothing downloaded except small JSON/text metadata. Not legal advice.
Legend: **[V]** = verified in a primary source I read; **[I]** = inferred by me (not stated in the source).

## Summary table

| Candidate | Revision SHA (main, API `sha`) | Weights / size | License: code / weights / data | Loader | Capabilities |
|---|---|---|---|---|---|
| **Marqo-FashionSigLIP** `Marqo/marqo-fashionSigLIP` | `c56244cc94f92419e8369fa71efdaf403b124ce8` (last modified 2026-02-18) | `open_clip_model.safetensors` 812,658,408 B (~0.81 GB); `model.safetensors` 812,660,320 B; 203,155,968 params F32. Repo also holds `.bin` and ONNX variants (whole repo ~4 GB, do not clone it all) | code Apache-2.0 (HF tag + GitHub `marqo-FashionCLIP` Apache-2.0); weights Apache-2.0 tag; training data **unresolved** (card does not name it) | open_clip (`hf-hub:`) or transformers with `trust_remote_code=True` | image/text embeddings (768-d, 224px), zero-shot classification, retrieval. No outfit compatibility, no personalization |
| **FashionCLIP 2.0** `patrickjohncyh/fashion-clip` | `7e3ba62ce16b379a1ab479346b66f192e76f51b7` (last modified 2024-09-17) | `model.safetensors` 605,157,890 B (~0.61 GB); 151,277,439 params | code MIT (GitHub); weights MIT tag; training data: Farfetch dataset, **not released, terms unresolved** | transformers `CLIPModel` (no remote code; standard `clip` architecture) | image/text embeddings (512-d, 224px), zero-shot classification, retrieval. Same non-capabilities |
| VICTOR (reference, not an encoder) | GitHub repo, last push 2023-04-05 | No weights in repo [V: file listing] | code Apache-2.0; data: Polyvore (restricted, see below) | PyTorch scripts | Outfit incompatibility detection, trained on Polyvore |
| Polyvore Outfits (dataset) | HF `mvasil/polyvore-outfits` sha `22cc0c748c293a598e1df561a76abe96273cb76a` | ~4.1 GB parquet nondisjoint, ~1.5 GB disjoint (sum of listed blobs) | data: **gated, academic/non-profit only** (card text, quoted below) though the HF license tag says cc-by-4.0 | HF `datasets` after access approval | compatibility + fill-in-the-blank benchmarks |

## 1. The two encoders

### Marqo-FashionSigLIP
- Sources: https://huggingface.co/Marqo/marqo-fashionSigLIP , API https://huggingface.co/api/models/Marqo/marqo-fashionSigLIP?blobs=true , code/eval repo https://github.com/marqo-ai/marqo-FashionCLIP . [V]
- Architecture: fine-tuned from `ViT-B-16-SigLIP (webli)` [V, card]. `open_clip_config.json`: embed_dim 768, image_size 224, timm vision tower `vit_base_patch16_siglip_224` (attention pooling), text context length 64, 12 layers/12 heads, tokenizer `timm/ViT-B-16-SigLIP`, mean/std 0.5, "squash" resize [V].
- Training method per card: Generalised Contrastive Learning (GCL) using text, categories, style, colors, materials, keywords [V]. The card does not list the training dataset [V: absent]. The GCL dataset Marqo-GS-10M (HF `marqo/Marqo-GS-10M`, Apache-2.0 tag, sha `eb01309...`, Google Shopping data, arXiv 2404.08535) exists, but I did not find a statement that FashionSigLIP was trained on it -> unresolved.
- Notice on the card: "Marqo Fashion Siglip 2 is available" via contacting Marqo (commercial) [V]. Only the first version is public.
- Loading: card shows open_clip: `open_clip.create_model_and_transforms('hf-hub:Marqo/marqo-fashionSigLIP')`, and transformers `AutoModel.from_pretrained(..., trust_remote_code=True)` [V]. The remote-code file `marqo_fashionSigLIP.py` imports `open_clip`, `ftfy`, transformers SigLIP classes [V], so both paths need open_clip; the transformers path additionally executes repo code, so pin the revision SHA or use open_clip directly (recommended). open_clip itself needs timm for this tower [I, from config]. The card pins no library versions [V: absent].
- Hardware: no memory/latency figures documented [V: absent]. [I] ~0.8 GB of fp32 weights, 224px ViT-B/16: fits comfortably on 8 GB; CPU or MPS inference of a few images/sec is plausible but must be measured (the card's example uses `torch.cuda.amp.autocast`, CUDA-oriented).
- Benchmarks (card, averaged over 6 public fashion datasets incl. Polyvore): text-to-image Recall@1 0.121 / MRR 0.239 vs FashionCLIP2.0 0.077 / 0.165; Category-to-Product P@1 0.758 vs 0.681; Sub-category-to-product P@1 0.767 vs 0.676 [V]. These measure text/category-to-product retrieval, produced by Marqo themselves. They say nothing about outfit compatibility.

### FashionCLIP 2.0
- Sources: https://huggingface.co/patrickjohncyh/fashion-clip , API https://huggingface.co/api/models/patrickjohncyh/fashion-clip?blobs=true , https://github.com/patrickjohncyh/fashion-clip , paper https://www.nature.com/articles/s41598-022-23052-9 (Chia et al., Sci Rep 2022). [V]
- Architecture: CLIP ViT-B/32 (config: projection_dim 512, image 224, patch 32, text 77 tokens) [V config.json]. 2.0 fine-tunes `laion/CLIP-ViT-B-32-laion2B-s34B-b79K` instead of OpenAI CLIP [V card]. Training data: Farfetch dataset, >800K products (card), product images on white background; card admits bias toward standard product images [V].
- Loading: plain transformers `CLIPModel/CLIPProcessor`, no remote code [I from config; standard architecture]. Also ONNX files exist.
- Hardware: undocumented [V]. [I] ~0.6 GB, lighter and faster than the ViT-B/16 above (32px patches, 49 tokens vs 196).
- Numbers on card: weighted macro F1 zero-shot classification FMNIST/KAGL/DEEP: FashionCLIP 2.0 0.83/0.73/0.62 vs OpenAI CLIP 0.66/0.63/0.45 [V]. This is category classification, not outfit quality.
- Card says: "FashionCLIP was not developed for model deployment ... researchers will first need to carefully study their capabilities in relation to the specific context" [V].

## 2. Licenses (separately; no guessing)

| Component | Code | Weights | Data |
|---|---|---|---|
| Marqo-FashionSigLIP | Apache-2.0 [V GitHub API + HF tag] | Apache-2.0 [V HF tag/card front matter] | Training data not stated -> **unresolved**. Eval datasets (Polyvore, DeepFashion, KAGL, Fashion200k, Atlas) belong to others; the Marqo `polyvore` mirror says "We do not own this dataset" while tagging apache-2.0 [V] |
| Marqo base: ViT-B-16-SigLIP (Google WebLI) | timm/open_clip | `timm/ViT-B-16-SigLIP` tagged apache-2.0; `google/siglip-base-patch16-224` tagged apache-2.0 [V tags] | WebLI is not public; terms **unresolved** for derivatives (I found no statement) |
| FashionCLIP 2.0 | MIT [V GitHub API] | MIT [V HF tag/card] | Farfetch dataset: card footnote "Awaiting official release" [V]; license, redistribution, and whether commercial use of derived weights is cleared: **unresolved** |
| FashionCLIP base | `laion/CLIP-ViT-B-32-laion2B-s34B-b79K` tagged MIT; `openai/clip-vit-base-patch32` tagged MIT [V tags] | same | LAION-2B is web-scraped; image copyright and takedown exposure: **unresolved** (not settled by the sources I read) |
| open_clip library | GitHub API reports NOASSERTION; LICENSE header is MIT-style copyright to Ilharco et al. [V first lines only] | n/a | n/a |
| VICTOR | Apache-2.0 [V GitHub API] | none published | Polyvore Outfits, see section 5 |

Unresolved commercial-use questions are collected at the end.

## 3. What each supports

- Garment classification (zero-shot): yes, via text prompts ("a hat", "a t-shirt") [V card example]. Fashion fine-tuning improves category retrieval/classification metrics above [V].
- Image/text embeddings: yes (768-d FashionSigLIP; 512-d FashionCLIP). Usable as a frozen feature for our own ranker [I].
- Outfit compatibility: **neither model learns it** (contrastive image-text/product retrieval objective [V]). Compatibility must come from our trainable ranker on top of frozen embeddings [I].
- Personalization: not built in. It would have to come from the user's own choices; Polyvore has none [I].
- Caveat: FashionCLIP is biased to white-background product shots [V card]; user closet photos (worn/cluttered/phone photos) are out of distribution for it [I]. Same risk for FashionSigLIP is plausible but undocumented.

## 4. VICTOR

- Verified paper: "VICTOR: Visual Incompatibility Detection with Transformers and Fashion-specific contrastive pre-training", Papadopoulos, Koutlis, Papadopoulos, Kompatsiaris. arXiv https://arxiv.org/abs/2207.13458 (2022-07-27). Venue per official repo README: Journal of Visual Communication and Image Representation, 2023, doi 10.1016/j.jvcir.2022.103741. [V]
- Code: https://github.com/stevejpapad/Visual-InCompatibility-Transformer , Apache-2.0, last push 2023-04-05. No weight files in the repo listing [V]; you retrain (README: `main.py` trains four image models then runs experiments).
- Architecture [V from abstract + code `models.py`/`main.py`]: items are first encoded by a vision model fine-tuned with FLIP (fashion-specific CLIP-style image-text contrastive pretraining; resnet18/efficientnetv2_b3/vit_base_patch32/mixer_b16 candidates); the outfit is a sequence of precomputed item (and optionally text) embeddings fed to a small Transformer encoder (defaults in `main.py`: 8 layers, 16 heads, dim 64, CLS token). Two heads: overall compatibility (regression, "OCr") and per-item mismatch detection ("MID").
- Training signal: Polyvore-MISFITs, built by swapping items into real Polyvore outfits to create partially mismatching outfits (m per outfit; README example m=4) [V]. So supervision is synthetic negatives from random swaps, with real outfits as positives.
- Paper claims it competes with/surpasses SOTA on Polyvore and cuts instance-wise FLOPs by 88% [V abstract]. I did not extract the table values from the PDF; no numbers cited here.
- Reusable for us [I]: (1) frozen-embedding-sequence + small Transformer is the same "frozen encoder + small trainable ranker" pattern; (2) per-item mismatch head fits "which piece breaks this outfit"; (3) negative generation by swapping. Not reusable as is: it is incompatibility/regression, not pairwise user preference; we would replace the label with preference pairs (chosen vs rejected outfit for the same context) and a pairwise (Bradley-Terry / margin) loss. Its precomputed-embedding design means the encoder can be swapped for FashionSigLIP/FashionCLIP features.

## 5. Polyvore Outfits as initial dataset

- Polyvore Outfits (Vasileva et al.): "Learning Type-Aware Embeddings for Fashion Compatibility", ECCV 2018, arXiv https://arxiv.org/abs/1803.09196 . Code https://github.com/mvasil/fashion-compatibility (BSD-3-Clause). [V]
- Size (paper table I extracted from the PDF text) [V]: Polyvore Outfits 68,306 outfits / 365,054 items, max 19 items/outfit, with titles and descriptions; Polyvore Outfits-D (disjoint) 32,140 outfits / 175,485 items, max 16; Maryland Polyvore 21,889 outfits / 164,379 items, max 8, titles only. Nondisjoint ("easier") split: 53,306 train / 5,000 val / 10,000 test outfits; items may recur across splits. Disjoint split: graph segmentation so no garment appears in more than one split (needs dropping "friendly" garments) [V].
- Tasks: outfit compatibility prediction (AUC) and fill-in-the-blank (accuracy); the repo ships `compatibility_*.txt` and `fill_in_blank_*.json` files [V]. Reported: paper best 0.86 AUC / 55.3 FITB; repo pretrained model 0.88 / 57.6 on the nondisjoint split [V repo README].
- Access: HF https://huggingface.co/datasets/mvasil/polyvore-outfits (sha above): **gated**; card: "Access to this dataset is restricted and intended solely for academic and non-profit research purposes" and requires approval [V]. The HF tag says cc-by-4.0, which conflicts with that restriction -> treat restricted use as binding [I]. Parquet sizes from API: nondisjoint train 1.92 GB + val 0.23 GB + test 0.45 GB; disjoint 0.68 + 0.14 + 0.66 GB; plus JSON metadata [V].
- Maryland Polyvore (Han et al. 2017, "Learning Fashion Compatibility with Bidirectional LSTMs", arXiv 1707.05691): https://github.com/xthan/polyvore-dataset , repo license Apache-2.0 [V]; README says polyvore.com was acquired by SSENSE, original image URLs are dead, and images are on an unofficial Kaggle page [V]; 21,889 outfits (17,316 / 1,497 / 3,076) [V]. Image copyright and the Kaggle redistribution right are **unresolved**.
- Marqo also hosts a 94,096-item Polyvore mirror (https://huggingface.co/datasets/Marqo/polyvore, 2.5 GB, apache-2.0 tag but "We do not own this dataset") [V]. Its provenance of rights is unresolved; do not treat the tag as clearing it.
- Limitations for us [I unless noted]: no occasion, weather, or time context; no individual user preference (outfits are crowd-created "looks"; compatibility is a popularity/aesthetics proxy); web-scraped, curated-by-fashion-bloggers bias (young, Western, female-skewed, trendy); product-catalog images, not closet photos; dead original URLs [V]; research-only terms [V]; random-item negatives are easy and may over-state AUC.

## 6. Recommendation (first local experiment)

1. Start with **FashionCLIP 2.0** (`patrickjohncyh/fashion-clip` @ `7e3ba62...`): ~0.61 GB (`model.safetensors` only), plain transformers, MIT code and weights, no remote code, ViT-B/32 is the cheapest on an 8 GB M2 (CPU/MPS feasible, [I] embed once, cache to disk).
2. In the same experiment extract **Marqo-FashionSigLIP** (`@c56244c...`, only `open_clip_model.safetensors` + config/tokenizer files, ~0.8 GB) via open_clip, not trust_remote_code, and compare the two on the same frozen-feature ranker. Its card-reported retrieval edge is Marqo's own and is not outfit-specific.
3. Precompute embeddings once; train only a small head (VICTOR-style small Transformer or MLP) with pairwise loss; no encoder fine-tuning on 8 GB.
4. Download estimate: FashionCLIP ~0.6 GB + FashionSigLIP ~0.8 GB + tokenizer files (a few MB). Polyvore disjoint ~1.5 GB (nondisjoint ~2.6 GB train/val/test parquet): the full nondisjoint set exceeds 2 GB total; start with disjoint or a subset. Do NOT clone full model repos (FashionSigLIP repo is ~4 GB with ONNX/bin duplicates). Nothing else is over ~2 GB; free disk 29 GB is enough.
5. Python 3.12 (not system 3.14) is advisable for torch/open_clip wheel availability [I, not checked].
6. Treat the experiment as research-only until the license items below are resolved.

## Unresolved questions

1. Marqo-FashionSigLIP: what data was it trained on (Marqo-GS-10M or other), and does that data's upstream terms (Google Shopping images) permit commercial use of the weights? Card says only Apache-2.0.
2. FashionCLIP 2.0: Farfetch dataset licence/release status ("Awaiting official release"); is a commercially-deployed product using weights fine-tuned on it permitted? The MIT tag does not settle upstream data rights.
3. LAION-2B (FashionCLIP base) and WebLI (SigLIP base): upstream image copyright/web-scrape terms for derived weights.
4. Polyvore Outfits: gated, academic/non-profit only; underlying item images are third-party. Using it to train anything that ships in a commercial app is not cleared. HF tag (cc-by-4.0) vs gated text conflict.
5. Maryland Polyvore images on Kaggle: right to redistribute unresolved.
6. Marqo's "Fashion SigLIP 2" is not public; no commitment about future license changes.
7. Real memory/latency of both encoders on M2/MPS: not documented, must be measured.
8. VICTOR paper's reported numbers were not read from the table; reproduction on our setup is untested.
9. Is the "unknown" open_clip LICENSE text (NOASSERTION) acceptable? Only the first lines were read.
