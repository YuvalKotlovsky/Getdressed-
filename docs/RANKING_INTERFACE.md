# Ranking interface (`src/logic/ranking.ts`)

A seam so a trained model can replace the scoring step without touching eligibility.

## Contract
```ts
interface OutfitRanker {
  readonly version: string;
  score(candidates: CandidateOutfit[], ctx: RankingContext): number[]; // higher = better
}
```
- **Input:** `candidates` are complete, already-valid outfits (`{ items: Item[] }`). `ctx` carries `occasion`, `dressiness`, `weather`, optional `event`/`now`, plus optional `history`, `today`, `usedToday` (used by the rule ranker; a model may ignore them).
- **Output:** exactly one finite number per candidate, same order.
- **Default:** `ruleRanker` (version `rules-1`) is the former formula in `recommend.ts`, moved verbatim. `rankOutfits(inp, ranker = ruleRanker)`, `buildOutfit(inp, variant, event, ranker)` and `PlanContext.ranker` take an optional ranker.

## Invariants
1. Eligibility runs first and stays in `recommend.ts`: availability, occasion/dressiness window, activewear rules, category completeness (top+bottom+shoes / dress+shoes), and cold-evening layer selection (`layerNeed`, `pickLayer`). A ranker only sees valid candidates and only reorders them; it cannot add or remove items, and cannot affect `missing`/`missingLayer`.
2. `scoreWithFallback` rejects a throw, a non-array, a length mismatch, or any NaN/Infinity and uses `ruleRanker` instead. `rankOutfits` returns `rankerVersion` (the version that really produced the order) and `fallback: { requested, reason }` when that happened.
3. Ties break by item ids, so ordering is deterministic.
4. `Outfit.rankerVersion?` records the version on every generated outfit (absent on saved outfits and older persisted data).
5. Partial outfits (nothing complete) are always chosen with the rule formula.

## Plugging in `experiments/outfit-ranker`
Implement `OutfitRanker` around the trained model (load weights once; `version` = model id, e.g. `lr-2026-12-01`), then pass it via `PlanContext.ranker` (or `buildWeek` plumbing) behind a flag. Compare against `rules-1` on the same candidate sets; no change to eligibility or UI is needed. Hebrew strings and the reason text are unchanged. Not yet wired: `buildWeek`/`week.ts` and `AppProvider` do not pass a ranker, so the app always uses `rules-1`.

## Purity requirement
A ranker MUST be pure: it receives the live `Item` objects and context arrays (`history`, `usedToday`) and must not mutate them. Eligibility has already run, so a mutation (e.g. flipping `available`) would corrupt user data without being re-checked. Rankers must also return a finite number per candidate in the same order; anything else triggers the fallback to `rules-1`. Fallback reasons are returned in `RankResult.fallback` and are currently not surfaced in the UI (open item). Reviewer note: the baseline snapshot covers top picks, layers and option counts only; a full-order snapshot is a follow-up.
