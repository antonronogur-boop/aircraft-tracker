-- Aircraft Tracker release: two NEW tables, no existing table, column or row is changed.
-- Runs in one transaction: everything or nothing. Can be run twice.
begin;

-- add_p0_report_editions.sql — P0 (2026-12): immutable published editions.
--
-- LOGICAL UNIT: append-only archive of released weekly editions.
--
-- One released edition = report + Command Brief + briefing, exactly as
-- released: the complete ac_reports row, under a unique edition id, with its
-- original release date. A later restatement or correction adds a NEW edition;
-- it can never change or remove an old one (not even with the service role).
--
-- Additive: one new table, one trigger, one function. ac_reports keeps its
-- structure; no existing row is changed by this file.
--
-- Rollback (code first, then optionally the database):
--   drop function if exists ac_release_edition(text, text, int, jsonb, text, text, text);
--   The table can stay: nothing else reads or writes it. Dropping it would
--   destroy published editions and needs a separate decision.

create table if not exists ac_report_editions (
  edition_id     text primary key,              -- 2026-W51-e1-3f9a1c2b
  week_label     text not null,
  edition_no     int  not null,
  content_sha256 text not null,                 -- web/src/lib/publication.ts editionSha256
  stored_sha256  text not null,                 -- database's own hash of the stored row
  report_row     jsonb not null,                -- the released ac_reports row
  released_by    text not null,
  released_at    timestamptz not null default now(),
  note           text,
  unique (week_label, edition_no)
);
create index if not exists ac_report_editions_week on ac_report_editions (week_label, edition_no desc);

alter table ac_report_editions enable row level security;
do $$
begin
  if not exists (select 1 from pg_policies where schemaname = current_schema()
                 and tablename = 'ac_report_editions' and policyname = 'anon read') then
    create policy "anon read" on ac_report_editions for select using (true);
  end if;
end $$;

create or replace function ac_report_editions_guard() returns trigger
language plpgsql as $fn$
begin
  raise exception 'P0-E01: ac_report_editions is append-only (% refused)', lower(tg_op);
end
$fn$;
create or replace trigger ac_report_editions_immutable
  before update or delete on ac_report_editions
  for each row execute function ac_report_editions_guard();
create or replace trigger ac_report_editions_no_truncate
  before truncate on ac_report_editions
  for each statement execute function ac_report_editions_guard();

-- Release = save the approved draft layer AND archive the edition, in one
-- transaction: either both happen or neither (AT-28: no half-finished
-- edition). Refuses if the report or its draft changed since it was loaded.
create or replace function ac_release_edition(
  p_week text, p_generated_at text, p_expected_revision int,
  p_payload jsonb, p_content_sha256 text, p_by text, p_note text default null)
returns ac_report_editions
language plpgsql security definer set search_path = public as $fn$
declare
  r ac_reports%rowtype;
  n int;
  e ac_report_editions%rowtype;
begin
  if coalesce(trim(p_by), '') = '' then
    raise exception 'P0-E02: a release needs a named reviewer';
  end if;
  if p_content_sha256 !~ '^[0-9a-f]{64}$' then
    raise exception 'P0-E03: content hash missing';
  end if;
  select * into r from ac_reports where week_label = p_week for update;
  if not found then
    raise exception 'P0-E04: no report for %', p_week;
  end if;
  if r.generated_at is distinct from p_generated_at::timestamptz
     or coalesce((r.payload->'command_brief_draft'->>'revision')::int, 0) <> p_expected_revision then
    raise exception 'P0-E05: the report or its draft changed since it was loaded';
  end if;
  -- only the draft layer may differ from what is stored
  if (p_payload - 'command_brief_draft') is distinct from (r.payload - 'command_brief_draft') then
    raise exception 'P0-E06: the released content differs from the stored report';
  end if;
  update ac_reports set payload = p_payload where week_label = p_week returning * into r;
  select coalesce(max(edition_no), 0) + 1 into n from ac_report_editions where week_label = p_week;
  insert into ac_report_editions
    (edition_id, week_label, edition_no, content_sha256, stored_sha256, report_row, released_by, note)
  values
    (p_week || '-e' || n || '-' || left(p_content_sha256, 8), p_week, n, p_content_sha256,
     encode(sha256(convert_to(to_jsonb(r)::text, 'UTF8')), 'hex'), to_jsonb(r), trim(p_by), p_note)
  returning * into e;
  return e;
end
$fn$;

do $$
declare x text;
begin
  revoke all on function ac_release_edition(text, text, int, jsonb, text, text, text) from public;
  foreach x in array array['anon', 'authenticated', 'service_role'] loop
    if exists (select 1 from pg_roles where rolname = x) then
      execute format('revoke insert, update, delete, truncate on ac_report_editions from %I', x);
      execute format('revoke all on function ac_release_edition(text, text, int, jsonb, text, text, text) from %I', x);
    end if;
  end loop;
  if exists (select 1 from pg_roles where rolname = 'service_role') then
    grant execute on function ac_release_edition(text, text, int, jsonb, text, text, text) to service_role;
  end if;
end $$;

insert into ac_schema_migrations (name, note)
values ('add_p0_report_editions.sql', 'P0: append-only archive of released editions; release and archive in one transaction')
on conflict (name) do nothing;


-- add_p1_employment.sql — P1.1 / P1.2 (2026-12): documented use of air power.
--
-- LOGICAL UNIT: one new table, ac_employment. Two record kinds:
--   employment   one documented use (demonstration, exercise, air policing,
--                operational use, combat use, loss, return to service)
--   daily_tally  one issuer's own count for one reporting period
-- A record needs no procurement programme and no catalogue type. Every record
-- waits for a human decision (review_status = pending); the reviewer and the
-- time are stored with it, as for ac_events.
--
-- Additive: no existing table, column or row is changed.
--
-- Rollback: put the previous code back. The table can stay; nothing else reads
-- it. Dropping it would delete reviewed records and needs a separate decision.

create table if not exists ac_employment (
  employment_id       bigint generated always as identity primary key,
  article_id          text references ac_articles(article_id),
  record_kind         text not null default 'employment' check (record_kind in ('employment', 'daily_tally')),
  incident_key        text,                    -- one use, however many reports
  side                text not null default 'third' check (side in ('ukr', 'rus', 'third')),
  war_related         boolean not null default false,
  issuer              text,                    -- who states it
  issuer_period       text,                    -- the period in the issuer's words
  window_kind         text check (window_kind in ('overnight', 'daytime', 'day24', 'weekly', 'other')),
  report_day          date,
  event_start         date,
  event_end           date,
  country_id          text references ac_countries(country_id),   -- operator
  location_country_id text references ac_countries(country_id),
  location            text,
  context             text check (context in ('demonstration', 'exercise', 'air_policing', 'operational_use',
                                               'combat_use', 'loss_or_damage', 'return_to_service')),
  role                text,
  equipment           text,
  equipment_level     text check (equipment_level in ('type', 'family', 'category', 'unknown')),
  equipment_category  text,
  type_id             text references ac_aircraft_types(type_id),
  use_status          text check (use_status in ('claimed', 'confirmed_by_operator', 'independently_confirmed', 'disputed')),
  result_status       text check (result_status in ('none_stated', 'claimed', 'confirmed', 'disputed')),
  result              text,
  prior_state         text,
  change_vs_earlier   text,
  tally               jsonb,
  related_event_ids   bigint[],
  summary             text not null default '',
  confidence          numeric,
  extraction_notes    jsonb,                   -- what was left out, and why
  record_hash         text not null unique,    -- the same article never yields the same record twice
  published_at        timestamptz,
  review_status       text not null default 'pending' check (review_status in ('pending', 'approved', 'rejected')),
  reviewed_by         text,
  reviewed_at         timestamptz,
  created_at          timestamptz not null default now(),
  constraint ac_employment_decision_named check (review_status = 'pending' or (reviewed_by is not null and reviewed_at is not null)),
  constraint ac_employment_kind_fields check (
    (record_kind = 'daily_tally' and tally is not null and report_day is not null) or
    (record_kind = 'employment' and context is not null))
);
create index if not exists ac_employment_day on ac_employment (report_day);
create index if not exists ac_employment_review on ac_employment (review_status);

insert into ac_schema_migrations (name, note)
values ('add_p1_employment.sql', 'P1: documented use of air power and the daily war log; every record waits for a human decision')
on conflict (name) do nothing;

alter table ac_employment enable row level security;
do $$
begin
  if not exists (select 1 from pg_policies where schemaname = current_schema()
                 and tablename = 'ac_employment' and policyname = 'anon read') then
    create policy "anon read" on ac_employment for select using (true);
  end if;
end $$;


commit;

-- result: one line, copy it back
with t(n) as (values ('ac_report_editions'), ('ac_employment')),
bad as (
  select 'table missing: ' || n as p from t where to_regclass('public.' || n) is null
  union all select 'row level security off: ' || relname from pg_class where relname in (select n from t) and relnamespace = 'public'::regnamespace and not relrowsecurity
  union all select 'release function missing' where to_regprocedure('public.ac_release_edition(text,text,integer,jsonb,text,text,text)') is null
  union all select 'public key may execute the release function' where to_regprocedure('public.ac_release_edition(text,text,integer,jsonb,text,text,text)') is not null
    and has_function_privilege('anon', 'public.ac_release_edition(text,text,integer,jsonb,text,text,text)', 'execute')
  union all select 'archive is not protected' where (select count(*) from pg_trigger where not tgisinternal and tgname like 'ac_report_editions%') < 2
)
select case when (select count(*) from bad) = 0 then 'REL-DB-PASS' else 'REL-DB-FAIL: ' || (select string_agg(p, ' ; ') from bad) end
       || ' | events=' || (select count(*) from ac_events) || ' | reports=' || (select count(*) from ac_reports)
       || ' | articles=' || (select count(*) from ac_articles) as verdict;
