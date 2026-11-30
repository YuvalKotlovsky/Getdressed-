-- user_records: one generic owner-only table for the per-account data that was local-only until now
-- (saved/worn choices, history, manual events, occasion overrides, city, weather overrides, receipt fingerprints).
-- Additive only: no existing object is changed. Old app versions never touch this table.
-- Design: docs/PLAN_SYNC_DESIGN.md.
--
-- Conflict model (differs from wardrobe_items on purpose): a record can be deleted (tombstone) AND written again
-- (a user may un-save and save the same day again). Ordering is by `edited_at` (device time of the edit, clamped to
-- the server clock): a write whose edited_at is OLDER than the stored one is silently ignored (the row is kept),
-- so a stale offline device cannot undo a newer decision. `updated_at` is server-set and only drives the pull cursor.
-- Not exposed: DELETE (tombstones only; account deletion cascades from auth.users).

create table if not exists public.user_records (
  user_id     uuid not null default auth.uid()
              references auth.users (id) on delete cascade,
  kind        text not null,
  key         text not null,
  data        jsonb not null default '{}'::jsonb,
  version     integer not null default 1,                      -- server-incremented on every accepted write
  edited_at   timestamptz not null default clock_timestamp(),  -- client edit time, clamped by trigger
  created_at  timestamptz not null default clock_timestamp(),
  updated_at  timestamptz not null default clock_timestamp(),  -- server-set on every write
  deleted_at  timestamptz null,                                -- tombstone (data may be '{}')

  primary key (user_id, kind, key),

  constraint user_records_kind_allowed
    check (kind in ('choice', 'history', 'manual_event', 'occasion_override',
                    'setting', 'weather_override', 'receipt_fingerprint')),
  constraint user_records_key_length
    check (char_length(key) between 1 and 200),
  constraint user_records_setting_key
    check (kind <> 'setting' or key = 'cityId'),
  constraint user_records_data_is_object
    check (jsonb_typeof(data) = 'object'),
  constraint user_records_data_size
    check (octet_length(data::text) < 8192)
);

-- pull cursor: all changes of one user since a timestamp
create index if not exists user_records_user_id_updated_at_idx
  on public.user_records (user_id, updated_at);

-- ---------------------------------------------------------------------------
-- Triggers (names sort alphabetically = firing order: identity check first)
-- ---------------------------------------------------------------------------
create or replace function public.user_records_identity_immutable()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if new.user_id is distinct from old.user_id
     or new.kind is distinct from old.kind
     or new.key is distinct from old.key then
    raise exception 'user_records identity (user_id, kind, key) cannot be changed'
      using errcode = '42501';
  end if;
  return new;
end;
$$;

-- INSERT: server timestamps, version 1, edited_at clamped, per-user row cap.
create or replace function public.user_records_before_insert()
returns trigger
language plpgsql
set search_path = ''
as $$
declare
  now_ts timestamptz := clock_timestamp();
  n bigint;
begin
  -- INSERT .. ON CONFLICT fires this trigger before the conflict is found: an existing key is an update, not growth
  if not exists (select 1 from public.user_records
                 where user_id = new.user_id and kind = new.kind and key = new.key) then
    -- serialise per user so parallel inserts cannot overshoot the cap
    perform pg_advisory_xact_lock(hashtextextended(new.user_id::text, 0));
    select count(*) into n from public.user_records where user_id = new.user_id;
  else
    n := 0;
  end if;
  if n >= 10000 then
    raise exception 'record_limit'
      using errcode = 'P0001', hint = 'Too many synced records for this account.';
  end if;
  new.version    := 1;
  new.created_at := now_ts;
  new.updated_at := now_ts;
  new.edited_at  := least(coalesce(new.edited_at, now_ts), now_ts + interval '60 seconds');
  return new;
end;
$$;

-- UPDATE (also INSERT .. ON CONFLICT DO UPDATE): last edit wins, stale writes are ignored.
create or replace function public.user_records_before_update()
returns trigger
language plpgsql
set search_path = ''
as $$
declare
  now_ts timestamptz := clock_timestamp();
begin
  new.edited_at := least(coalesce(new.edited_at, now_ts), now_ts + interval '60 seconds');
  if new.edited_at < old.edited_at then
    return null; -- stale write: keep the stored row untouched (no error; the client learns from the next pull)
  end if;
  -- a worn choice is never lost to a later edit that does not know about it (unless the record is deleted)
  if old.kind = 'choice' and old.deleted_at is null and new.deleted_at is null
     and old.data ->> 'worn' = 'true' and coalesce(new.data ->> 'worn', 'false') <> 'true' then
    new.data := new.data || '{"worn": true}'::jsonb;
  end if;
  new.created_at := old.created_at;
  new.version    := old.version + 1;
  new.updated_at := now_ts;
  return new;
end;
$$;

revoke all on function public.user_records_identity_immutable() from public, anon, authenticated;
revoke all on function public.user_records_before_insert() from public, anon, authenticated;
revoke all on function public.user_records_before_update() from public, anon, authenticated;

drop trigger if exists user_records_a_before_insert on public.user_records;
create trigger user_records_a_before_insert
  before insert on public.user_records
  for each row execute function public.user_records_before_insert();

drop trigger if exists user_records_a_identity_immutable on public.user_records;
create trigger user_records_a_identity_immutable
  before update on public.user_records
  for each row execute function public.user_records_identity_immutable();

drop trigger if exists user_records_b_before_update on public.user_records;
create trigger user_records_b_before_update
  before update on public.user_records
  for each row execute function public.user_records_before_update();

-- ---------------------------------------------------------------------------
-- Privileges (no DELETE for the app: tombstones only)
-- ---------------------------------------------------------------------------
revoke all on table public.user_records from public;
revoke all on table public.user_records from anon;
revoke all on table public.user_records from authenticated;
grant select, insert, update on table public.user_records to authenticated;

-- ---------------------------------------------------------------------------
-- Row level security
-- ---------------------------------------------------------------------------
alter table public.user_records enable row level security;
alter table public.user_records force row level security;

drop policy if exists user_records_select_own on public.user_records;
create policy user_records_select_own
  on public.user_records
  for select
  to authenticated
  using (
    user_id = (select auth.uid())
    and (select public.current_user_verified())
  );

drop policy if exists user_records_insert_own on public.user_records;
create policy user_records_insert_own
  on public.user_records
  for insert
  to authenticated
  with check (
    user_id = (select auth.uid())
    and (select public.current_user_verified())
  );

drop policy if exists user_records_update_own on public.user_records;
create policy user_records_update_own
  on public.user_records
  for update
  to authenticated
  using (
    user_id = (select auth.uid())
    and (select public.current_user_verified())
  )
  with check (
    user_id = (select auth.uid())
    and (select public.current_user_verified())
  );
