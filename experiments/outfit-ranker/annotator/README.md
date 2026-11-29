# Outfit annotator (local)

Standard-library Python server plus one static HTML page. No pip packages, no network access, no CDN.

## Start

```
python3 experiments/outfit-ranker/annotator/server.py            # port 8765
python3 experiments/outfit-ranker/annotator/server.py --port 9000
```

Open http://127.0.0.1:8765

* Data directory: `WMW_DATA_DIR` (default `~/WearMyWeekData/outfit-ranker`, created with mode 0700). The server refuses a directory inside this repository.
* Layout and fields follow `../docs/DATA_FORMAT.md` (schema_version 1): `state.json` (+ `state.json.bak`), `photos/<garment_id>.jpg`.
* Image normalisation (JPEG, longer edge <= 1400): Pillow if importable, else macOS `sips`, else JPEG-only as-is (no resize, `dhash` null; the pipeline computes it later).

## Tabs

* Garments: multi-import by drag and drop; category (new items start as `top` with `category_confirmed=false`, a placeholder until you confirm); optional colour; exact duplicates (same sha256) are refused, similar dhash (distance <= 6 of 64) is warned about.
* Compare: occasion, weather, annotation source; build outfit A and B by clicking garments (click the A or B panel to choose which one receives clicks); keys 1-4 = Prefer A / Prefer B / Equally good / Neither suitable; "Random pair" is only a helper.
* History: filter, edit (bumps `revision` and `updated_at`), soft delete / undelete, totals, and a hint below ~200 decisive judgments.

## Tests

```
python3 -m unittest experiments/outfit-ranker/annotator/test_server.py -v
```

Generated images only; uses a temp data dir and an ephemeral port.

## Behaviour and limitations

* Loopback only. Every request must carry `Host: 127.0.0.1:<port>` or `localhost:<port>`; an `Origin` header, if present, must match. JSON bodies need `Content-Type: application/json`; uploads are the raw body (`application/octet-stream` or `image/*`), max 15 MB. The `X-Filename` header is accepted but ignored (file names are never stored).
* A garment cannot be deleted while a non-deleted judgment uses it. Deleting a garment used only by soft-deleted judgments leaves dangling ids in those (deleted) judgments, and they can no longer be restored. Consumers must ignore deleted judgments.
* `annotation_source: synthetic` cannot be created through the API. For `user_personal` the annotator name is stored as `user:<name>`.
* Saves are atomic (tmp + fsync + rename, previous file kept as `state.json.bak`). If `state.json` is invalid the server restores `.bak`, keeps the bad file as `state.json.corrupt-<time>` and shows a notice; if both are unusable it refuses to start and overwrites nothing.
* No authentication beyond loopback and Host/Origin checks; single user on one machine. With the `sips` fallback the dhash is computed from a resampled 9x8 image and may differ slightly from Pillow's.
* The UI was syntax-checked and the API tested, but the page itself was not driven in a real browser by the tests.
