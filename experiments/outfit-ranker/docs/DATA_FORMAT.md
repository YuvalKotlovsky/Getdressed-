# Annotation data format (schema_version = 1)

All private data lives OUTSIDE the repository, in `WMW_DATA_DIR` (default `~/WearMyWeekData/outfit-ranker`):

```
$WMW_DATA_DIR/
  state.json            # the single source of truth (atomic write: tmp + rename; previous copy kept as state.json.bak)
  photos/<garment_id>.jpg   # normalised copy (longer edge <= 1400px) of each imported photo
  cache/                # embeddings (written by the pipeline, never by the annotator)
  runs/                 # trained weights + metrics
```

## state.json
```jsonc
{
  "schema_version": 1,
  "garments": [{
    "id": "g_<12 hex>",            // random, stable
    "file": "photos/g_xxx.jpg",
    "sha256": "<of the normalised JPEG>",
    "dhash": "<16 hex, 64-bit difference hash>",   // near-duplicate detection
    "category": "top|bottom|dress|shoes|outerwear|activewear",   // same vocabulary as src/types.ts
    "category_confirmed": true,     // false until the annotator confirms/edits it
    "color": null,                  // optional free text
    "pool": null,                   // OPTIONAL mini-wardrobe label (<=40 chars). Compare outfits only WITHIN one pool: whole pools are
                                    // assigned to train/val/test, which is what makes the garment-generalisation test possible
    "source": "user_photo|polyvore|synthetic",
    "added_at": "ISO-8601"
  }],
  "judgments": [{
    "id": "j_<12 hex>",
    "schema_version": 1,
    "created_at": "ISO-8601", "updated_at": "ISO-8601", "revision": 1,
    "annotator_id": "editorial" | "user:<local name>",
    "annotation_source": "editorial|user_personal|synthetic",
    //   editorial     = shared house-style taste (what WE consider a good outfit)
    //   user_personal = one person's own preference, kept per annotator_id, never mixed into editorial training
    //   synthetic     = generated fixtures; MUST NOT be mixed with human judgments
    "outfit_a": ["g_...", "g_..."], "outfit_b": ["g_...", "g_..."],   // garment ids, 1..6, no duplicates inside an outfit
    "occasion": "work|evening|casual|workout|formal",
    "weather": {"band": "hot|mild|cold", "rain": false},
    "choice": "a|b|tie|neither",    // prefer A / prefer B / equally good / neither suitable
    "reasons": ["colors_clash", "..."],   // optional, vocabulary below
    "note": "",                      // optional free text
    "deleted": false                 // soft delete; corrections bump revision and updated_at
  }]
}
```

Reasons vocabulary: `colors_match, colors_clash, formality_match, formality_mismatch, weather_suitable, weather_unsuitable, style_match, style_mismatch, proportions, comfort, too_plain, too_busy, other`.

## How each choice is used in training (see `ranker/README.md`)
* `a` / `b`: decisive pair -> pairwise ranking loss (winner scores higher).
* `tie`: both outfits are acceptable and comparable: NOT used as a decisive pair; used (a) as a margin-free "scores should be close" auxiliary term and (b) as two positives for the acceptability head. Reported separately in evaluation.
* `neither`: both outfits are unsuitable for that occasion/weather: never a decisive pair. Used as two negatives for the acceptability head; evaluation reports how often the model scores them above accepted outfits.

## Pools and the garment-disjoint test
A judgment compares two outfits, so it can only go into the test split if EVERY garment of both outfits is a test garment.
If every outfit is built from your whole closet, nearly all judgments touch garments of several splits and are dropped
(about 12% survive in train and ~0% in test in our synthetic check). Therefore: split the garments into 3-6 "pools" of
roughly 10-15 pieces (each a small usable wardrobe: tops, bottoms, shoes, maybe a dress and a jacket), and build both
outfits of a comparison from the same pool. The pipeline keeps a pool together, assigns whole pools to a split and
reports how many judgments were dropped. The annotator warns when a saved comparison mixes pools.
Near-duplicate garments (same sha256 or dHash Hamming distance <= 6) are always clustered into the same split.
