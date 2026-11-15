-- add_rh_review_audit.sql — Reliability Hardening RH-01 / RH-02 (2026-11).
--
-- LOGICAL UNIT: security / review metadata. One of three small RH migrations
-- (review audit · claim/evidence · event integrity), each applied on its own
-- right before the stage that needs it.
--
-- Additive and idempotent. No existing row is changed, nothing is dropped,
-- no default is back-filled.
--
--   1. ac_events.reviewed_by / reviewed_at — WHO approved or rejected an
--      event and WHEN. Written by /api/admin/review from the AUTHENTICATED
--      reviewer (web/src/lib/auth.ts), never from a free-text field.
--      Existing rows stay NULL: their reviewer is unknown and is not invented.
--   2. ac_schema_migrations — a ledger of applied migration files, so "what
--      is in production" is a query, not a recollection. Every RH migration
--      records itself here.
--
-- ORDER: apply this BEFORE reviewing events on the RH-01 deployment. A review
-- decision and its audit trail are one write; while these columns are
-- missing, /api/admin/review refuses to store a decision (503, fail closed)
-- and says so. Nothing else depends on this migration (pipelines, reports,
-- the Command Brief editor and all read pages work without it).
--
-- Rollback: none needed. The inverse would remove columns — destructive,
-- therefore NOT part of the forward path.

alter table ac_events add column if not exists reviewed_by text;
alter table ac_events add column if not exists reviewed_at timestamptz;

comment on column ac_events.reviewed_by is
  'Authenticated reviewer who approved / rejected the event (RH-01). NULL = decided before 2026-11 or by an unauthenticated path.';
comment on column ac_events.reviewed_at is
  'When the review decision was taken (UTC). NULL = unknown.';

create table if not exists ac_schema_migrations (
  name        text primary key,
  applied_at  timestamptz not null default now(),
  note        text
);

comment on table ac_schema_migrations is
  'Ledger of applied supabase/*.sql migration files (Reliability Hardening). One row per file, inserted by the file itself.';

alter table ac_schema_migrations enable row level security;

do $$
begin
  if not exists (select 1 from pg_policies
                 where schemaname = current_schema()
                   and tablename = 'ac_schema_migrations'
                   and policyname = 'anon read') then
    create policy "anon read" on ac_schema_migrations for select using (true);
  end if;
end $$;

insert into ac_schema_migrations (name, note)
values ('add_rh_review_audit.sql',
        'RH-01/RH-02: ac_events.reviewed_by, reviewed_at; migration ledger')
on conflict (name) do nothing;
