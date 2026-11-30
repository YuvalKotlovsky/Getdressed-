# Plan sync design (A2): cloud sync of choices, history, manual events, settings

Status: DESIGN + migration written, NOT applied anywhere, no client code yet. Migration: `supabase/migrations/20261201000000_user_records.sql`. Tests: `supabase/tests/rls_policies.sql` (section 8), `supabase/tests/user_records_triggers.sql`.

## 1. What syncs, what does not
| Local field (`src/types.ts`) | Synced as `kind` | `key` | `data` |
|---|---|---|---|
| `ModeData.choices[k]` (`Choice`) | `choice` | `k` = `${dateKey}\|${entryKey}` | `{variant, savedItemIds?, worn?}` |
| `ModeData.history[]` (`HistoryEntry`) | `history` | `${dateKey}\|${first 16 hex of sha of sorted itemIds}` | `{dateKey, itemIds}` |
| `ModeData.manualEvents[]` (`CalEvent`) | `manual_event` | event id | the `CalEvent` |
| `ModeData.occasionOverrides[eventId]` | `occasion_override` | event id | `{occasion}` |
| `Settings.cityId` | `setting` | `cityId` (only allowed setting key) | `{value}` |
| `Settings.weatherOverride[dateKey]` | `weather_override` | dateKey | `{band}` |
| `Settings.receiptFingerprints[]` | `receipt_fingerprint` | the hash | `{}` |

NOT synced (decision, owner approval needed to change): `Settings.calendarConnected` and `calendarIds` are device-local (permission and calendar ids are per device; a second device must ask for its own permission). Events read from the phone calendar are never stored server-side (CLAUDE.md boundary); only events the user typed in (`manual_event`) are. `eventMoves` is demo-only, dropped. Photos/items stay in `wardrobe_items`. Generated plans are not stored (regenerated; a later backend cache is separate).

Caveat: `Choice.savedItemIds` references item ids; those rows sync separately, so a pulled choice can arrive before its items. The planner already marks saved outfits with missing/unavailable items `stale`, so this is tolerated; do not validate references at sync time.

## 2. Table shape (one generic table)
`public.user_records(user_id, kind, key, data jsonb, version int, edited_at, created_at, updated_at, deleted_at)`, primary key `(user_id, kind, key)` (this is the unique constraint; the key is deterministic from the data, so two devices writing the same logical record hit the same row, no duplicates, upsert is idempotent).
- `kind` CHECK list of the 7 kinds above; adding a kind = a new migration (additive). `key` 1..200 chars; `setting` key must be `cityId`.
- `data` must be a JSON object, < 8 KB. Row cap: 10000 per user (trigger, error `record_limit`, SQLSTATE P0001; an upsert of an existing key is never blocked). A year of use is roughly 365 choices + 365 history + a few hundred events/overrides, far below the cap.
- Why not one table per kind: five tiny near-identical shapes, five policy/trigger sets to keep in sync and five tests; the app reads them all in one cursor pull. Trade-off: no per-kind column types or foreign keys (references to items are soft by design, see the caveat above).
- RLS enabled + forced; select/insert/update only for `authenticated`, each `user_id = auth.uid()` AND `current_user_verified()`. `anon` has no privilege. No DELETE privilege or policy for the app: deletion is a tombstone. Account deletion cascades from `auth.users`.
- Triggers: server-set `updated_at` (`clock_timestamp()`), `version` incremented on every accepted write, `created_at` immutable, `(user_id, kind, key)` immutable (same lesson as the wardrobe id migration).

## 3. Conflict rules
Whole-record last-write-wins, never field merge, ordered by `edited_at` (the device clock time of the user's edit). Server rule (trigger): `edited_at` is clamped to server time + 5 min; a write whose `edited_at` is OLDER than the stored one is silently ignored (the row stays; no error; `INSERT .. ON CONFLICT` returns no row, so the client must not depend on `returning`). Equal `edited_at` is accepted (retry of the same op). `updated_at` (server time) is only the pull cursor. Reason for `edited_at` instead of pure arrival order: an offline device that reconnects hours later must not overwrite a newer decision made on another device.

Unlike `wardrobe_items`, a tombstone is NOT terminal: a user may un-save and save the same day again, which reuses the key. A tombstone is just a newer edit with `deleted_at` set; a newer edit can clear it, an older one cannot. The remaining hole is the same as for items: a hard delete (service role / purge job) lets a very stale device recreate the row, so a purge job must keep tombstones for the maximum offline period (propose 90 days) and tombstones are not purged yet.

Per kind (user decisions beat regenerated recommendations everywhere: a synced `choice`/`manual_event`/`occasion_override`/`weather_override` is applied BEFORE the ranker runs; the ranker only fills what the user has not decided):
- `choice`: LWW. Exception on the client: if the local pending edit and the pulled row differ and one has `worn: true`, keep `worn` (wearing is a fact; never lose it), take the rest from the newer edit. Un-saving writes a tombstone.
- `history`: append-only facts; key includes the item-set hash, so two devices logging the same outfit on the same day converge on one row; different outfits the same day are different rows (kept both). Undo = tombstone.
- `manual_event`: LWW by id, delete = tombstone (dropped from the plan on all devices). Past events are not auto-pruned by the server.
- `occasion_override` / `weather_override`: LWW; clearing the override = tombstone.
- `setting.cityId`: LWW.
- `receipt_fingerprint`: set semantics (key = hash, idempotent); only added. The local list keeps its 50-entry trim; the server copy is capped by the row cap.

## 4. Client migration algorithm (first sign-in after upgrade)
Applies to every existing `wmw:v2:<user id>` blob, including accounts that never synced anything. The blob format does NOT change: `AppData` stays `version: 2`, new fields are optional, so an old app version reading a blob written by a new version keeps working (it ignores `sync.records`). Old versions never touch `user_records`.
1. On load, if `sync.records?.migrated` is absent, run the migration once per account per device (guard with an in-memory lock + the persisted flag; re-running is harmless).
2. Build records from the local blob with the deterministic keys of section 1 (history grouped by dateKey and item-set hash; empty settings skipped). A migrated record is NEVER stamped with `now` against an existing server row: see step 3.
3. Pull first (cursor empty = everything) and merge. THEN enqueue a local record only if its (kind,key) is ABSENT from the pulled set or is a tombstone there (reviewer blocker: stamping migrated records `now` would beat a newer decision from another device); where a server row exists, the server row wins. A record that is enqueued gets `edited_at` = blob mtime if known, else the migration time. Required test: a stale second device migrates after the first device has edited, and the first device's decision survives. A history entry deleted in an old blob can reappear (no tombstone to represent it): accepted.
4. Push the queue as idempotent upserts, batched (<= 100 rows per request, same offline/backoff/retry as items). A rejected batch is retried row by row (a PostgREST batch is atomic, so one bad row fails all). Rows rejected for `record_limit` or constraint errors are NOT retried forever: they are kept in the queue marked `blocked` with the error text and shown once.
5. Only after a push round in which EVERY enqueued record is confirmed (by a later pull seeing the row, or a 2xx upsert), set `sync.records.migrated = <iso time>`. The local copies in `ModeData`/`Settings` are never deleted or rewritten by the migration; they remain the working copy and the fallback. (The cache blob is a cache; the cloud is the source of truth only after step 5.)
6. After migration, normal operation: every local mutation (`setChoice`, history append, event add/remove, override, city, weather) writes locally FIRST (as today), then enqueues `sync.records.pending[`${kind}|${key}`] = {kind, key, data|null, editedAt, attempts, lastError}` (tombstone when null). A newer local edit of the same key replaces the pending op (as in `engine.ts`).
7. Failure: offline or partial failure leaves `migrated` unset; the next foreground/online retry resumes (keys are stable, upserts idempotent, so a crash between steps cannot duplicate). A signed-in user who never gets online simply keeps today's local-only behaviour.

## 5. Pull cursor and queue reuse
- Extend `SyncState` with an optional `records?: { cursor?: string; pending: Record<string, RecordOp>; migrated?: string }`. Existing `cursor/pending/discard` fields keep their meaning (items); old clients ignore the extra property.
- Pull: `select * from user_records where updated_at > cursor - 5s order by updated_at, kind, key limit 500`, loop until a short page; cursor = max `updated_at` seen (same overlap rule as items, merge is idempotent by `(kind,key)`). Include tombstones (`deleted_at` not null) so deletions propagate.
- Merge: a key with a pending local op is skipped (local unsent edits win until pushed); otherwise the remote row replaces local if its `edited_at` >= local's, tombstone removes the local entry. Reuse the `engine.ts` push/backoff/foreground-retry code by generalising it over an op type; do not fork it.
- Failure UI reuses "לא נשמר בענן" for records (one indicator, count of pending items + records).
- Sign-out wipe already removes the account cache; nothing extra on the server.

## 6. Risks and open points
- Device clocks: `edited_at` trusts the device clock up to +60 s ahead. A device with a clock far in the past loses to everyone (acceptable); a clock +5 min ahead can mask other devices' edits for 5 min. Alternative (server-only ordering) was rejected because offline edits would then override newer decisions.
- Ignored stale writes are invisible to the pushing client; correctness relies on the pull following each push (always do push then pull).
- `choice.savedItemIds` may reference an item deleted elsewhere: handled by the planner's `stale` flag, not by sync.
- History grows without a purge; fine under the cap, but a "keep last N months" prune (tombstone) should be decided with A3 (feedback records will likely reuse `history` data and may need their own kind, e.g. `feedback`, in a later migration, plus the consent rules).
- Tombstone purge job, orphan handling, per-IP/user rate limits: not built; the owner can still hard-delete via the service role only (the app role cannot).
- `current_user_verified()` makes an unverified user's pushes fail; the client already handles that state for items.
- Migration cannot be tested against a database here: syntax was reviewed by hand only. It must be applied to dev first and verified (see the report) before staging.


## Review changes (2026-11-30)
Independent review: clamp margin lowered 5 min -> 60 s; `worn` stays sticky in the BEFORE UPDATE trigger; per-user advisory lock around the row-cap count; explicit `revoke ... from authenticated` before the grant. Client must not use `return=representation` to confirm writes (a stale upsert returns 0 rows with 2xx).
