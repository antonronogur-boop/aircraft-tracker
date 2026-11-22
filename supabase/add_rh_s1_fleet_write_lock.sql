-- add_rh_s1_fleet_write_lock.sql — Reliability Hardening S1 (2026-11).
--
-- LOGICAL UNIT: ORBAT write lock.
--
-- After this file, NOTHING that connects through the Supabase API (anon,
-- authenticated, service_role — i.e. the website and every script holding the
-- service-role key) can INSERT / UPDATE / DELETE / TRUNCATE ac_fleets or the
-- change log directly. The only way to change a fleet row is one of the
-- logged, transactional functions from add_rh_s1_fleet_applications.sql.
-- This also closes the manual maintenance scripts that wrote ac_fleets
-- directly (seed_fleets, reset_data, import_wikipedia_fleets,
-- import_fleet_verification --apply, split_mixed_fleet_rows --apply,
-- fix_fleet_baseline): they now fail with "permission denied" instead of
-- silently rewriting the inventory.
-- Reads are unchanged (RLS select policies and grants stay as they are).
--
-- Order: apply ONLY after add_rh_s1_fleet_applications.sql is applied and its
-- functions are verified on the live database.
--
-- Rollback (restores the previous behaviour exactly):
--   grant insert, update, delete on ac_fleets to service_role;
--   (anon / authenticated never had write policies; nothing else to restore)
-- The Supabase SQL editor (database owner) is not affected and remains the
-- emergency path.

do $$
declare r text;
begin
  foreach r in array array['anon', 'authenticated', 'service_role'] loop
    if exists (select 1 from pg_roles where rolname = r) then
      execute format('revoke insert, update, delete, truncate on ac_fleets from %I', r);
      execute format('revoke insert, update, delete, truncate on ac_fleet_applications from %I', r);
    end if;
  end loop;
end $$;

insert into ac_schema_migrations (name, note)
values ('add_rh_s1_fleet_write_lock.sql',
        'RH S1: direct writes to ac_fleets / ac_fleet_applications revoked; only the logged functions write')
on conflict (name) do nothing;
