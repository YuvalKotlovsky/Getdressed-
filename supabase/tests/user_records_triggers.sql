-- Behavioural check of the user_records triggers/constraints (migration 20261201000000). Run in the SQL editor of a
-- DEV/STAGING project as the default (superuser) role. It uses any existing auth user as the FK target, writes only
-- under a throwaway kind/key, and ALWAYS rolls back through a final intentional error.
-- Success signal: an ERROR starting with "USER_RECORDS TRIGGER CHECKS PASSED". Any other message is a failure.
do $$
declare
  uid uuid;
  r public.user_records;
  caught boolean;
begin
  select id into uid from auth.users limit 1;
  if uid is null then raise exception 'SKIPPED: no auth user to attach test rows to'; end if;

  -- insert: server timestamps, version 1
  insert into public.user_records (user_id, kind, key, data, edited_at)
    values (uid, 'choice', 'zz-test|1', '{"variant":1}', clock_timestamp());
  select * into r from public.user_records where user_id = uid and key = 'zz-test|1';
  if r.version <> 1 then raise exception 'FAIL insert version'; end if;
  -- a far-future edited_at is clamped (so it cannot pin a record forever)
  insert into public.user_records (user_id, kind, key, edited_at)
    values (uid, 'choice', 'zz-test|c', now() + interval '1 day');
  select * into r from public.user_records where user_id = uid and key = 'zz-test|c';
  if r.edited_at > clock_timestamp() + interval '6 minutes' then raise exception 'FAIL edited_at not clamped'; end if;

  -- newer edit accepted (version 2); stale edit silently ignored
  update public.user_records set data = '{"variant":2}', edited_at = clock_timestamp() + interval '1 minute'
    where user_id = uid and kind = 'choice' and key = 'zz-test|1';
  update public.user_records set data = '{"variant":9}', edited_at = now() - interval '1 day'
    where user_id = uid and kind = 'choice' and key = 'zz-test|1';
  select * into r from public.user_records where user_id = uid and key = 'zz-test|1';
  if r.version <> 2 or r.data->>'variant' <> '2' then raise exception 'FAIL stale write was applied (version %, data %)', r.version, r.data; end if;

  -- upsert path: stale ignored, newer applied, tombstone then resurrect with a newer edit
  insert into public.user_records (user_id, kind, key, data, edited_at)
    values (uid, 'choice', 'zz-test|1', '{"variant":7}', now() - interval '1 day')
    on conflict (user_id, kind, key) do update set data = excluded.data, edited_at = excluded.edited_at, deleted_at = excluded.deleted_at;
  select * into r from public.user_records where user_id = uid and key = 'zz-test|1';
  if r.data->>'variant' <> '2' then raise exception 'FAIL stale upsert applied'; end if;
  update public.user_records set deleted_at = now(), data = '{}', edited_at = clock_timestamp() + interval '2 minutes'
    where user_id = uid and kind = 'choice' and key = 'zz-test|1';
  update public.user_records set deleted_at = null, data = '{"variant":3}', edited_at = clock_timestamp() + interval '3 minutes'
    where user_id = uid and kind = 'choice' and key = 'zz-test|1';
  select * into r from public.user_records where user_id = uid and key = 'zz-test|1';
  if r.deleted_at is not null or r.version <> 4 then raise exception 'FAIL resurrect (version %)', r.version; end if;

  -- identity immutable
  caught := false;
  begin update public.user_records set key = 'zz-test|2' where user_id = uid and key = 'zz-test|1';
  exception when sqlstate '42501' then caught := true; end;
  if not caught then raise exception 'FAIL key changed'; end if;

  -- constraints: unknown kind, oversize data, bad setting key
  caught := false;
  begin insert into public.user_records (user_id, kind, key) values (uid, 'nope', 'k');
  exception when check_violation then caught := true; end;
  if not caught then raise exception 'FAIL kind check'; end if;
  caught := false;
  begin insert into public.user_records (user_id, kind, key, data) values (uid, 'choice', 'big', jsonb_build_object('x', repeat('a', 9000)));
  exception when check_violation then caught := true; end;
  if not caught then raise exception 'FAIL size check'; end if;
  caught := false;
  begin insert into public.user_records (user_id, kind, key) values (uid, 'setting', 'other');
  exception when check_violation then caught := true; end;
  if not caught then raise exception 'FAIL setting key check'; end if;

  raise exception 'USER_RECORDS TRIGGER CHECKS PASSED (rolled back on purpose)';
end
$$;
