-- add_rh_observability.sql — Reliability Hardening RH-06 (2026-11).
--
-- LOGICAL UNIT: observability / cost accounting.
--
-- Two run names are new in RH-06, so that every model call is booked in
-- pipeline_runs.details.usage:
--   ac_validate_relevance_gate  — validate_relevance_gate.py (source_policy.yml)
--   ac_backfill_command_brief   — backfill_command_brief.py --synthesis --write
-- pipeline_runs (shared with the drone and Balkan monitors) may carry the
-- whitelist CHECK built by add_programme_layer.sql section 7. This file
-- rebuilds that CHECK exactly the same way — every name ALREADY PRESENT in the
-- table + the known names + the two new ones — so the allowed set only grows.
-- No row is changed. The constraint has to be dropped and re-created because
-- a CHECK cannot be altered in place; both statements run in one transaction
-- (DO block), so there is no moment without the constraint.
--
-- If pipeline_runs does not exist (e.g. a disposable restore database), the
-- block does nothing.
--
-- Runtime does NOT depend on this migration: without it the two scripts still
-- run, print their usage, and save it to data/usage_<script>_<UTC>.json with a
-- warning that it could not be booked in pipeline_runs.
--
-- Rollback: none needed (the allowed set is a superset of the previous one).

do $$
declare
  known    text[] := array[
    -- dron/UAV monitor
    'collect_rss','process_articles','generate_weekly_report',
    'backfill_links','export_to_json','validate_daily',
    'detect_corroboration','cap_confidence_backfill',
    -- balkan monitor
    'bm_collect_rss','bm_process_articles','bm_weekly_report',
    'bm_weekly_digest',
    -- aircraft tracker
    'ac_collect_rss','ac_process_articles','ac_weekly_digest',
    'ac_weekly_report','ac_backfill_programmes','ac_reconcile_fleets',
    'ac_import_fleets','ac_dedupe_events','ac_resolve_events',
    'ac_audit_event_dates','ac_check_health','ac_seed_database',
    -- aircraft tracker, RH-06
    'ac_validate_relevance_gate','ac_backfill_command_brief'];
  present  text[];
  existing text;
  allowed  text[];
  clause   text;
begin
  if to_regclass('public.pipeline_runs') is null then
    raise notice 'pipeline_runs does not exist — skipping';
    return;
  end if;

  select pg_get_constraintdef(oid) into existing
  from pg_constraint
  where conrelid = 'public.pipeline_runs'::regclass
    and conname = 'pipeline_runs_script_name_check';

  if existing is null then
    raise notice 'pipeline_runs has no script-name CHECK — nothing to extend';
    return;
  end if;

  select coalesce(array_agg(distinct script_name), '{}')
    into present
  from public.pipeline_runs
  where script_name is not null;

  -- The names the CURRENT constraint allows are kept as well (another
  -- project may have extended it since).
  allowed := array(
    select distinct v from (
      select unnest(known || present) as v
      union
      select (regexp_matches(existing, '''([^'']+)''', 'g'))[1]
    ) s order by 1);

  select string_agg(quote_literal(v), ',') into clause from unnest(allowed) as v;

  execute 'alter table public.pipeline_runs '
          'drop constraint if exists pipeline_runs_script_name_check';
  execute format(
    'alter table public.pipeline_runs add constraint '
    'pipeline_runs_script_name_check check (script_name in (%s))', clause);

  raise notice 'pipeline_runs check rebuilt: % allowed name(s)', array_length(allowed, 1);
end $$;

insert into ac_schema_migrations (name, note)
values ('add_rh_observability.sql',
        'RH-06: pipeline_runs script-name CHECK extended with ac_validate_relevance_gate, ac_backfill_command_brief')
on conflict (name) do nothing;
