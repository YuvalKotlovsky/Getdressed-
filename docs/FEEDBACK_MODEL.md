# Feedback and preferences model (workstream A3)

Pure TypeScript, no storage/sync/UI yet. Code: `src/logic/feedback.ts`, `src/logic/preferences.ts`. Tests: `tests/feedback.test.ts`, `tests/preferences.test.ts`.

## FeedbackRecord (`schemaVersion: 1`)
| field | notes |
|---|---|
| `id` | client uuid, the merge key |
| `kind` | `worn`, `saved`, `rejected`, `replaced_item`, `unsaved` |
| `createdAt`, `dateKey`, `entryKey` | ISO time; plan day; plan entry (event id or `free`) |
| `itemIds` | outfit shown (1..8 unique ids; for `replaced_item` the outfit before the swap) |
| `rankerVersion`, `recommendationVersion` | provenance (`Outfit.rankerVersion`, e.g. `rules-1`) |
| `oldItemId`, `newItemId`, `reason?` | only on `replaced_item`; reason in `color, style, comfort, weather, other` |
| `context?` | `{occasion, weather:{band, rain}}`; needed only for training export |

`parseFeedback` validates untrusted data strictly (also used inside merge, so bad records from storage/other devices are dropped).

## Merge semantics: append-only set union by `id`
`mergeFeedback(...logs)` is commutative, associative and idempotent (tested), sorted by `(createdAt, id)`. Two devices converge after exchanging logs in any order, any number of times.
Why not last-write-wins per `(dateKey, entryKey, kind)`: it would lose repeated rejects/replacements (each is separate evidence) and depends on clocks to choose a winner. Here clocks only affect the derived view: `entryState` (latest of `saved`/`unsaved` wins; `worn` is sticky) and `effectiveFeedback` (a `saved` cancelled by a later `unsaved` stops counting as evidence). Cost: the log grows; a later compaction (drop superseded records) is not done.
An id collision with different content (should not happen with uuids) resolves to the larger canonical JSON, deterministically.

## Explicit vs inferred preferences
- **Explicit** (user-stated): `dislikedColors`, `likedColors`, `dislikedCategories`, `formalityRange`. Favourites stay in `Item.favorite` (already used by the rule ranker; not counted again here).
- **Inferred**: `inferPreferences(log, items, now, resetAt?)` derives per-color and per-item `{weight, evidence, inferred: true}` from feedback with exponential decay (half-life 60 days). Signals: worn +1, saved +0.5, rejected -0.25 per item, replaced old -1 / new +0.5 (color-level only when reason is color/style). It is recomputed from the log, never stored, so devices cannot diverge. Reset = pass `resetAt` (older feedback is ignored); explicit values are untouched. The UI can show value, evidence count and the flag.
- Inferred values need evidence >= 3 and never override explicit: for a color the user explicitly liked/disliked, inferred evidence is ignored (tested).

## `preferenceAdjustments(prefs, candidate, ctx)`
Returns a delta in [-1, 1] (explicit per-item penalties/bonuses averaged over items; inferred part capped at +-0.3). **It is a ranking signal only. It must never decide eligibility and can never make an ineligible outfit eligible**: it only sees already-valid candidates and the ranker adds it to a score (see `docs/RANKING_INTERFACE.md`). It cannot remove outfits, so a dislike lowers rank but never empties the closet. Pure, no mutation. Scale relative to `rules-1` scores is unmeasured: tune when wired.

## Training export and consent
`exportPersonalJudgments(log, consent, annotator)` maps to `experiments/outfit-ranker` judgments (`annotation_source: 'user_personal'`, `annotator_id: user:<name>`): within one `(dateKey, entryKey)`, the worn or still-saved outfit beats each distinct rejected outfit (`choice` a/b, deterministic placement and ids). `replaced_item` and unpaired records produce nothing (no `tie`/`neither` inferred).
Gate: `TrainingConsent {granted, version, at}`. Missing, `granted !== true`, empty version or bad `at` returns `[]` (tested). Only records with `context` and created at or after `consent.at` are exported.

## NOT done
- Storage, `AppData` fields, sync, cap/compaction of the log; wiring a ranker or screens; UI to show/reset inferred values.
- Consent screen copy and the consent text/version: needs owner confirmation (privacy policy, store labels).
- Revocation handling for already-exported data (this function only stops future exports); mapping item ids to exported photos/garment ids; pool assignment for the experiment.
- Calibrating `ADJ` weights against real data.
