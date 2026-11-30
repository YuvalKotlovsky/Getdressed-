# Roadmap to a usable mobile beta

One roadmap, linked from `CLAUDE.md`. Status values: **done**, **in review**, **active**, **next**, **blocked (owner)**, **blocked (external)**. Update this file in the PR that changes a milestone. State recorded 2026-11-29 from the repository, open PRs and staging; the verification history stays in `CLAUDE.md`.

## Where things stand
- `main` (`4a3f3a4`): Supabase auth + sync of items/photos, planner (events -> outfit, saved/worn choices, "another look", layers, weather fallback), manual tagging, product-link/receipt parsing (backend routes disabled), native calendar code, staging web preview live (signup confirmation owner-verified).
- PR #8 (draft): authenticated photo analysis with mocked Gemini; live Gemini pilot **paused**.
- PR #4 (draft): native testing prep, kept separate until Track A milestone 5 reuses it.
- PR #10 (draft): self-trained recommendation experiment (Track B), isolated in `experiments/outfit-ranker/`.
- Saved outfits, choices, history, manual events and settings are still **local per account** (not synced).

## Track A: application

| # | Milestone | Outcome | Depends on | Acceptance | Status | Needed from owner |
|---|---|---|---|---|---|---|
| A1 | Reliable wardrobe management (PR #12 merged: photo URL renewal/retry, unreadable cache no longer wipes pending edits; UI/device/live checks still open) | Add/edit/delete/availability, offline save + retry, cross-session sync, expired signed URLs refresh, account switch is clean, Hebrew error/recovery text | none | Scripted browser run on dev against synthetic accounts passes: photo import, manual item, edit, availability toggle, delete (tombstone), offline save then sync once, reload, expired URL recovery, switch account; regression tests for each defect found | **partly done** (code fixes merged; open items below) | none |
| A2 | Daily/weekly planning | Event -> outfit from available items with event-time weather (labelled fallback), optional layer, alternatives, replace a single item, missing-garment explanation; saved outfits/events persist cross-device | A1; data migration design | Planner tests + UI run; migration keeps every existing local blob readable (`wmw:v2` stays valid) and adds cloud tables with owner-only RLS; user's choices beat regenerated outfits | **next** (design first) | none |
| A2b | Stable ranking interface | `score(candidates, context, version) -> number[]`; the current rules implement it; availability and occasion/weather constraints stay outside the scorer | A2 | Baseline behind the interface with unchanged outputs (existing tests green); Track B can plug in a model | **done** (PR #13, `39b2e1b`; not yet wired through `week.ts`/`AppProvider`) | none |
| A3 | Preferences and feedback | Explicit vs inferred preferences; feedback records `worn / saved / rejected / replaced` versioned, with the recommendation version that produced the outfit; data format shared with Track B; model-training use only after an explicit, revocable consent | A2, A2b | Versioned schema + migration + tests; consent screen text in Hebrew; nothing flows to training without consent | next | confirm consent wording (batched) |
| A4 | Imports and calendars | Product link + receipt behind backend auth, ownership, size limits, quotas, with review before saving; device calendar verified; Google Calendar prepared as a separate permission with disconnect | PR #8 merged; A1 | Server tests with fake tokens + fixtures; unfinished flows show "not available"; live-service dependencies listed | next | Google Cloud OAuth project (owner); a real Zara receipt/page for verification |
| A5 | Native test builds | Bundle identifiers, deep link scheme, permission copy, secure session storage, EAS profiles, simulator checks | PR #4 reviewed | `expo prebuild`/typecheck/simulator launch locally; list of account actions | next | decisions: final bundle id, EAS account/org, Apple Developer + Play accounts |
| A6 | Beta readiness | Password reset, in-app account deletion incl. private photo cleanup, privacy policy + store data inventory, accessibility pass, release checklist | A1-A5 | Deletion verified live on dev with a synthetic account (rows, objects, auth user gone); store declarations drafted from the real inventory | later | personal confirmation of every legal/store declaration; privacy policy URL |

Order: A1 and A2b in parallel (separate worktrees), then A2, A3, A4, A5, A6. Migrations are serialised by the lead; staging deploys only the reviewed `main` commit through the restricted workflow.

## Track B: trained recommendation model (parallel, research)
| # | Milestone | Status | Acceptance | Needed from owner |
|---|---|---|---|---|
| B1 | Prototype: annotator, pipeline, research, feasibility (PR #10) | in review (draft) | independent review resolved; smoke tests green; docs state synthetic vs real | none |
| B2 | First real annotation batch | **blocked (owner)** | 36-48 photos in 3-4 pools, ~200 decisive judgments | the photos and judgments (steps in `experiments/outfit-ranker/docs/FEASIBILITY.md`) |
| B3 | First real evaluation vs the TS baseline | blocked on B2 | lower 95% CI bound beats the best baseline on the garment-disjoint test with >= 50 decisive test pairs | none |
| B4 | Integration behind A2b, authenticated backend endpoints, consent, versioning | blocked on B3 + A3 | latency/memory/quality documented against baseline before any integration | decision on hosting cost (COSTS.md) |

## Standing boundaries
Separate approval for: paid services or compute, production resources and store publishing, deleting user data outside an account-deletion flow, uploading private images to external services, legal/store declarations. Keep PR #8 and the model PRs in draft until their acceptance criteria are met.

## Checkpoint 2026-11-29 (resume here)
Merged: #11 roadmap, #13 ranking seam, #12 wardrobe reliability (`main` = `a0126ef`). Open drafts: #8 (photo analysis, mocked), #4 (native prep), #10 (model experiment). Staging still runs `f8c0ab2` (does NOT include #12/#13). No migrations pending.

Next tasks, in order:
1. **A2 design first:** read the current local-only blob (`wmw:v2`, `src/storage/persist.ts`, `src/types.ts` PlanEntry/Choice/History) and design a compatible cloud migration for saved outfits, choices, history and manual events (owner-only RLS, new timestamped migration, delete/user decisions beat regenerated plans). Then wire the ranker through `week.ts`/`AppProvider`.
2. **A1 open items:** foreground retry should reset the backoff; orphan local photo files after delete; delete racing an in-flight upload; a permanently failing op needs a discard action in the UI; pagination/cursor edge cases; scripted live check on dev (two sessions, offline photo, 1h URL expiry via a temporary short TTL).
3. **A3** feedback/preferences schema (coordinate with `experiments/outfit-ranker/docs/DATA_FORMAT.md`), consent screen text.
4. **A5** review PR #4 and reuse; **A4** imports behind auth after PR #8 is accepted.
5. Deploy `main` to staging through the restricted workflow once A2 lands (record PR, SHA, checks, run id).
6. **Track B:** waiting for the owner's photos + judgments (see `experiments/outfit-ranker/docs/FEASIBILITY.md`, "First annotation session"); PR #10 stays draft.

Owner actions (none block the next code task): annotation session; confirm consent wording; final bundle id, EAS and store accounts; Google OAuth project; Gemini dev key + 5 photos only if the paused pilot should resume.

## Checkpoint 2026-11-30 (resume here)
Merged since the last checkpoint: #15 native build prep (A5 part 1), #16 removal of an accidentally merged `node_modules` symlink, #17 feedback/preference model (A3, pure logic, consent-gated export; reviewer blocker on consent timestamps fixed), #18 A1b (foreground retry, stuck-op discard, local photo cleanup, delete-vs-upload race; two review rounds, the second found that discard must never delete storage objects: fixed). `main` = `08da611`.

**BLOCKED (owner): both Supabase projects are paused (`INACTIVE`).** `wearmyweek-dev` (`lenqqdflencoxgpcdlrg`) and `wearmyweek-staging` (`osjbyvfzrmnjoshkkwxz`) no longer resolve in DNS (free-plan inactivity pause). The CLI has no restore command. Action: restore both in the Supabase dashboard (Project > Restore), then tell me. Until then NOTHING can be applied or verified live: no migration to dev/staging, no `verify:rls`, no staging deploy that can be checked.

Open PRs: #19 `user_records` migration + sync design (independently reviewed, fixes applied; migration NOT applied anywhere; keep open until applied to dev and the two SQL tests pass), #10 model experiment (draft), #8 photo analysis (draft), #4 native prep (stale draft, mostly superseded by #15).

Next tasks, in order:
1. After the projects are restored: confirm the target ref, apply `20261201000000_user_records.sql` to dev, run `supabase/tests/rls_policies.sql` and `user_records_triggers.sql` (success = the ERROR text `USER_RECORDS TRIGGER CHECKS PASSED`), extend `verify:rls` for user_records (B cannot read/write A, anon denied, unverified denied), merge #19; later staging, then a staging web deploy of `main` (record PR, SHA, checks, run id).
2. **A2 client implementation** (simulated tests need no live project): extend `SyncState` with `records`, write the migration algorithm of `docs/PLAN_SYNC_DESIGN.md` section 4 (server row wins; required test: stale second device migrates after the first has edited), wire the ranker (`rules-1`) through `week.ts`/`AppProvider`, store `Outfit.rankerVersion` on saved choices.
3. A3 wiring: feedback log in `AppData` + sync kind `feedback` (needs a small migration), consent screen (owner must confirm the Hebrew wording and the revocation semantics).
4. A5 part 2 (needs owner approval for the packages): `expo-secure-store` session storage, `expo-linking` + native deep-link handling for `wearmyweek://auth/callback`, add that redirect URL to every Supabase project, final bundle id.
5. A4 imports behind auth (after PR #8 is accepted), A6 account deletion and recovery.
6. Track B waits for the owner's photos and judgments.
