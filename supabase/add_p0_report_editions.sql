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
