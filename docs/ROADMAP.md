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
| A1 | Reliable wardrobe management | Add/edit/delete/availability, offline save + retry, cross-session sync, expired signed URLs refresh, account switch is clean, Hebrew error/recovery text | none | Scripted browser run on dev against synthetic accounts passes: photo import, manual item, edit, availability toggle, delete (tombstone), offline save then sync once, reload, expired URL recovery, switch account; regression tests for each defect found | **next** | none |
| A2 | Daily/weekly planning | Event -> outfit from available items with event-time weather (labelled fallback), optional layer, alternatives, replace a single item, missing-garment explanation; saved outfits/events persist cross-device | A1; data migration design | Planner tests + UI run; migration keeps every existing local blob readable (`wmw:v2` stays valid) and adds cloud tables with owner-only RLS; user's choices beat regenerated outfits | **next** (design first) | none |
| A2b | Stable ranking interface | `score(candidates, context, version) -> number[]`; the current rules implement it; availability and occasion/weather constraints stay outside the scorer | A2 | Baseline behind the interface with unchanged outputs (existing tests green); Track B can plug in a model | **next** | none |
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
