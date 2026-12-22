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
