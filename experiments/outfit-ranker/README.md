# Outfit-ranker experiment (isolated; not part of the app)

Question: can a frozen fashion encoder + a tiny trainable ranker learn outfit preferences well enough to beat the app's tag-based rules (`src/logic/`) on garments it has never seen?
Nothing here is imported by the app, the server or CI-deployed code. Private photos, judgments, embeddings and weights live in `$WMW_DATA_DIR` (default `~/WearMyWeekData/outfit-ranker`), never in the repo.

| Part | Where |
|---|---|
| Research on encoders, licenses, datasets | [docs/RESEARCH.md](docs/RESEARCH.md) |
| Data format (schema v1) | [docs/DATA_FORMAT.md](docs/DATA_FORMAT.md) |
| Annotation guide + first batch | [docs/ANNOTATION_GUIDE.md](docs/ANNOTATION_GUIDE.md) |
| Feasibility, evaluation plan, integration contract | [docs/FEASIBILITY.md](docs/FEASIBILITY.md) |
| Costs | [docs/COSTS.md](docs/COSTS.md) |
| Annotation web app | [annotator/](annotator/README.md) |
| Pipeline (embed, split, train, eval) | [ranker/](ranker/README.md) |

## Setup (one time)
```
cd experiments/outfit-ranker
python3 -m venv .venv && .venv/bin/pip install -r ranker/requirements.txt   # torch etc., ~0.9 GB venv
.venv/bin/python -m ranker.cli smoke      # SYNTHETIC end-to-end check, no weights needed
```
The first real `embed` downloads ONLY `open_clip_config.json` + `open_clip_model.safetensors` of Marqo-FashionSigLIP at the pinned revision (~0.8 GB, see `ranker/model.lock.json`).

## Annotate
```
python3 experiments/outfit-ranker/annotator/server.py      # from the repo root; open http://127.0.0.1:8765
```
## Train and evaluate on your judgments
```
cd experiments/outfit-ranker && export WMW_DATA_DIR=~/WearMyWeekData/outfit-ranker
.venv/bin/python -m ranker.cli embed --encoder openclip
.venv/bin/python -m ranker.cli split --source editorial
.venv/bin/python -m ranker.cli train --split $WMW_DATA_DIR/splits/split_seed0.json
.venv/bin/python -m ranker.cli eval  --run $WMW_DATA_DIR/runs/<timestamp>
```
Tests: `.venv/bin/python -m unittest discover -s ranker/tests -t .` and `python3 -m unittest annotator/test_server.py`.
