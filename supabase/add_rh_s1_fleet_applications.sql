-- add_rh_s1_fleet_applications.sql — Reliability Hardening S1 (2026-11).
--
-- LOGICAL UNIT: ORBAT write integrity — the fleet-change log and the ONLY
-- functions allowed to change ac_fleets from now on.
--
-- Why (S0b audit, 2026-11-22): 147 fleet rows had been changed by
-- "approve & apply". 45 were provably wrong (expected deliveries booked as
-- delivered, first flights as deliveries, restated contracts as new orders,
-- planned retirements as completed, the same real-world event applied several
-- times). ac_fleets kept no history, so the original values had to be
-- reconstructed.
--
-- What this file adds (additive; no existing row is changed):
--   * ac_fleet_applications — append-only log. One row per fleet-row change:
--     before / after value, event, evidence, decision, actor, time, and the
--     group that changed together. Only the revert bookkeeping columns can be
--     filled in later, once, by ac_fleet_revert().
--   * ac_fleet_apply_event()  — applies ONE approved event, in ONE transaction,
--     after re-checking every invariant in the database itself (the web
--     policy is a first filter, never the only one).
--   * ac_fleet_revert()       — undoes one change group exactly (refuses if
--     the row changed afterwards).
--   * ac_fleet_correct()      — analyst correction with mandatory reason and
--     source; optimistic check on the current value.
-- The write LOCK (revoking direct INSERT/UPDATE/DELETE on ac_fleets) is a
-- separate file, add_rh_s1_fleet_write_lock.sql, applied only after these
-- functions are verified on the live database.
--
-- Rollback: the functions and the table are new and nothing else depends on
-- them in the database; rollback = drop the three functions, the trigger
-- function and the (then empty or exported) table — see
-- docs/S1_DEPLOYMENT.md. Existing data is never touched by this file.

create table if not exists ac_fleet_applications (
  application_id      bigserial primary key,
  apply_group         uuid        not null,
  kind                text        not null check (kind in ('event_apply', 'correction', 'revert')),
  fleet_id            bigint      not null,
  country_id          text        not null,
  type_id             text        not null,
  fleet_status        text        not null,
  variant_family      text,
  quantity_before     integer     not null,
  quantity_after      integer     not null check (quantity_after >= 0),
  source_note_before  text,
  as_of_before        date,
  event_id            bigint,
  event_type          text,
  event_date          date,
  event_quantity      integer,
  article_id          text,
  origin_key          text,
  decision            jsonb       not null default '{}'::jsonb,
  reason              text        not null,
  actor               text        not null,
  at                  timestamptz not null default now(),
  reverts_group       uuid,
  reverted_at         timestamptz,
  reverted_by         text,
  reverted_in_group   uuid
);

create index if not exists ac_fleet_applications_fleet on ac_fleet_applications (fleet_id, at);
create index if not exists ac_fleet_applications_fact on ac_fleet_applications (country_id, type_id, event_type, event_quantity);
create index if not exists ac_fleet_applications_group on ac_fleet_applications (apply_group);
-- An event can be live-applied to a fleet status at most once.
create unique index if not exists ac_fleet_applications_one_live_apply
  on ac_fleet_applications (event_id, fleet_status)
  where kind = 'event_apply' and reverted_at is null;

-- S1 legacy boundary. Before S1, "approve & apply" changed ac_fleets without
-- any log: the new log cannot know which events were already applied. The
-- boundary closes that gap (see ac_fleet_apply_event, S1-H codes):
--   legacy_apply_end — after this moment no unlogged apply happened.
--                      Default: the moment this migration runs (conservative).
--                      It may be moved back to the start of C0 (2026-11-22)
--                      only after the read-only preflight proves no legacy
--                      apply after that time (docs/S1_DEPLOYMENT.md).
create table if not exists ac_fleet_settings (
  key     text primary key,
  value   text not null,
  set_at  timestamptz not null default now(),
  note    text
);
insert into ac_fleet_settings (key, value, note)
values ('legacy_apply_end', to_char(now() at time zone 'utc', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'),
        'end of the unlogged approve & apply era; events dated or approved before it are never applied')
on conflict (key) do nothing;
alter table ac_fleet_settings enable row level security;
do $$
begin
  if not exists (select 1 from pg_policies
                 where schemaname = current_schema()
                   and tablename = 'ac_fleet_settings'
                   and policyname = 'anon read') then
    create policy "anon read" on ac_fleet_settings for select using (true);
  end if;
end $$;

comment on table ac_fleet_applications is
  'Append-only log of every ac_fleets change (RH S1). Written only by ac_fleet_apply_event / ac_fleet_correct / ac_fleet_revert.';

alter table ac_fleet_applications enable row level security;

do $$
begin
  if not exists (select 1 from pg_policies
                 where schemaname = current_schema()
                   and tablename = 'ac_fleet_applications'
                   and policyname = 'anon read') then
    create policy "anon read" on ac_fleet_applications for select using (true);
  end if;
end $$;

-- Immutability: rows are never deleted; the only permitted change is the
-- one-time revert bookkeeping (reverted_at / reverted_by / reverted_in_group).
create or replace function ac_fleet_applications_guard() returns trigger
language plpgsql as $fn$
begin
  if tg_op = 'DELETE' then
    raise exception 'S1-L01: ac_fleet_applications is append-only (delete refused)';
  end if;
  if old.reverted_at is not null
     or (to_jsonb(new) - array['reverted_at', 'reverted_by', 'reverted_in_group'])
        is distinct from (to_jsonb(old) - array['reverted_at', 'reverted_by', 'reverted_in_group']) then
    raise exception 'S1-L02: ac_fleet_applications rows are immutable (only a one-time revert mark is allowed)';
  end if;
  return new;
end
$fn$;

create or replace trigger ac_fleet_applications_immutable
  before update or delete on ac_fleet_applications
  for each row execute function ac_fleet_applications_guard();

-- ---------------------------------------------------------------------------
-- Apply ONE approved event.
--   p_decision: the web policy's verdict (variant_family, origin_key, flags,
--   policy_version, reason). The database re-checks everything it can know.
-- Every refusal raises 'S1-xxx: ...' and nothing is written (one transaction).
-- ---------------------------------------------------------------------------
create or replace function ac_fleet_apply_event(p_event_id bigint, p_actor text, p_decision jsonb)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $fn$
declare
  ev        ac_events%rowtype;
  v_variant text := nullif(btrim(coalesce(p_decision->>'variant_family', '')), '');
  v_origin  text := nullif(btrim(coalesce(p_decision->>'origin_key', '')), '');
  v_group   uuid := gen_random_uuid();
  v_lc      text;
  act_row   ac_fleets%rowtype;
  ord_row   ac_fleets%rowtype;
  v_out     jsonb := '[]'::jsonb;
  v_dup     bigint;
  v_actor   text := btrim(coalesce(p_actor, ''));
  v_cutoff  timestamptz;
begin
  if v_actor = '' then
    raise exception 'S1-A01: actor is required';
  end if;
  select * into ev from ac_events where event_id = p_event_id for share;
  if not found then
    raise exception 'S1-E01: event % not found', p_event_id;
  end if;
  if ev.review_status is distinct from 'approved' then
    raise exception 'S1-E02: event % is %, only an approved event can be applied', p_event_id, ev.review_status;
  end if;
  if ev.country_id is null or ev.type_id is null then
    raise exception 'S1-E08: event % has no resolved country / type', p_event_id;
  end if;
  if ev.quantity is null or ev.quantity <= 0 then
    raise exception 'S1-E03: event % has no positive quantity', p_event_id;
  end if;
  if ev.event_type not in ('order', 'delivery', 'retirement', 'incident') then
    raise exception 'S1-E04: event type % has no fleet effect', ev.event_type;
  end if;
  if ev.event_date is null then
    raise exception 'S1-E05: event % has no event date — an undated claim cannot change the inventory', p_event_id;
  end if;
  if ev.event_date > current_date then
    raise exception 'S1-E06: event % is dated % (future) — an expected change cannot change the inventory', p_event_id, ev.event_date;
  end if;
  v_lc := coalesce(ev.lifecycle_stage, '');
  if (ev.event_type = 'delivery'   and v_lc not in ('delivery', 'ioc', 'foc'))
  or (ev.event_type = 'order'      and v_lc <> 'contract_signed')
  or (ev.event_type = 'retirement' and v_lc <> 'retirement')
  or (ev.event_type = 'incident'   and v_lc <> 'loss') then
    raise exception 'S1-E07: event % is a % with lifecycle stage "%" — not an executed fleet change', p_event_id, ev.event_type, v_lc;
  end if;

  -- Legacy boundary: nothing from the unlogged "approve & apply" era can be
  -- applied again as if it were new (S0b: 45 wrong rows, applies not logged).
  select value::timestamptz into v_cutoff from ac_fleet_settings where key = 'legacy_apply_end';
  if v_cutoff is null then
    raise exception 'S1-H00: legacy boundary (ac_fleet_settings.legacy_apply_end) missing — refusing (fail closed)';
  end if;
  if ev.event_date < (v_cutoff at time zone 'utc')::date then
    raise exception 'S1-H01: event % is dated % — before the logged era (%); pre-S1 inventory is reconciled by analyst correction, never by event apply', p_event_id, ev.event_date, v_cutoff;
  end if;
  -- created_at as well as reviewed_at: a pre-S1 event that was applied, then
  -- rejected and approved again, carries a NEW reviewed_at — its creation
  -- time still places it in the unlogged era.
  if ev.created_at is null or ev.created_at < v_cutoff or ev.reviewed_at is null or ev.reviewed_at < v_cutoff then
    raise exception 'S1-H02: event % was created or approved before the logged era (or has no audited approval) — an unlogged apply may already have used it', p_event_id;
  end if;
  if exists (select 1 from ac_fleets
             where source_note like '[event]%'
               and source_note ~ ('#' || ev.event_id::text || '([^0-9]|$)')) then
    raise exception 'S1-H03: event % already changed the inventory before S1 (legacy apply recorded in a fleet row)', p_event_id;
  end if;
  if exists (select 1 from ac_fleets
             where country_id = ev.country_id and type_id = ev.type_id
               and source_note like '[event]%') then
    raise exception 'S1-H05: % % is still a legacy, unverified fleet value (pre-S1 apply) — reconcile it by analyst correction (with source) before any event is applied', ev.country_id, ev.type_id;
  end if;

  -- Duplicates: the same event, the same evidence, or the same real-world fact.
  if exists (select 1 from ac_fleet_applications
             where kind = 'event_apply' and reverted_at is null and event_id = p_event_id) then
    raise exception 'S1-D01: event % is already applied', p_event_id;
  end if;
  select event_id into v_dup from ac_fleet_applications
   where kind = 'event_apply' and reverted_at is null
     and country_id = ev.country_id and type_id = ev.type_id
     and event_type = ev.event_type and event_quantity = ev.quantity
     and coalesce(variant_family, '') = coalesce(v_variant, '')
     and abs(event_date - ev.event_date) <= 45
   limit 1;
  if found then
    raise exception 'S1-D02: the same change (% % × %, within 45 days) was already applied from event %', ev.event_type, ev.type_id, ev.quantity, v_dup;
  end if;
  if v_origin is not null then
    select event_id into v_dup from ac_fleet_applications
     where kind = 'event_apply' and reverted_at is null
       and country_id = ev.country_id and type_id = ev.type_id and event_type = ev.event_type
       and origin_key = v_origin
     limit 1;
    if found then
      raise exception 'S1-D03: the same source statement (%) was already applied from event %', v_origin, v_dup;
    end if;
  end if;
  if ev.article_id is not null then
    select event_id into v_dup from ac_fleet_applications
     where kind = 'event_apply' and reverted_at is null
       and country_id = ev.country_id and type_id = ev.type_id and event_type = ev.event_type
       and article_id = ev.article_id
     limit 1;
    if found then
      raise exception 'S1-D04: the same article already changed this fleet through event % — a second change from one article needs an analyst correction', v_dup;
    end if;
  end if;

  -- Variants: family-level rows must not mix generations (e.g. Gripen C/D vs E/F).
  if exists (select 1 from ac_fleet_applications
             where kind = 'event_apply' and reverted_at is null
               and country_id = ev.country_id and type_id = ev.type_id
               and coalesce(variant_family, '') <> coalesce(v_variant, '')) then
    raise exception 'S1-V01: % % already carries changes of another variant family — a family-level row cannot mix variants (variant-level rows come with S4)', ev.country_id, ev.type_id;
  end if;

  -- Lock the rows, check the quantities, write, log — all or nothing.
  select * into act_row from ac_fleets
   where country_id = ev.country_id and type_id = ev.type_id and fleet_status = 'active' for update;
  select * into ord_row from ac_fleets
   where country_id = ev.country_id and type_id = ev.type_id and fleet_status = 'on_order' for update;

  if ev.event_type = 'order' then
    if ord_row.fleet_id is null then
      insert into ac_fleets (country_id, type_id, fleet_status, quantity, source_note, as_of)
      values (ev.country_id, ev.type_id, 'on_order', 0, null, current_date)
      returning * into ord_row;
    end if;
    insert into ac_fleet_applications (apply_group, kind, fleet_id, country_id, type_id, fleet_status,
        variant_family, quantity_before, quantity_after, source_note_before, as_of_before,
        event_id, event_type, event_date, event_quantity, article_id, origin_key, decision, reason, actor)
    values (v_group, 'event_apply', ord_row.fleet_id, ev.country_id, ev.type_id, 'on_order',
        v_variant, ord_row.quantity, ord_row.quantity + ev.quantity, ord_row.source_note, ord_row.as_of,
        ev.event_id, ev.event_type, ev.event_date, ev.quantity, ev.article_id, v_origin, coalesce(p_decision, '{}'::jsonb),
        coalesce(p_decision->>'reason', 'event apply'), v_actor);
    update ac_fleets set quantity = quantity + ev.quantity, as_of = current_date,
           source_note = format('[S1 apply %s] event #%s (order) by %s', left(v_group::text, 8), ev.event_id, v_actor)
     where fleet_id = ord_row.fleet_id;
    v_out := v_out || jsonb_build_object('fleet_id', ord_row.fleet_id, 'status', 'on_order',
               'before', ord_row.quantity, 'after', ord_row.quantity + ev.quantity);

  elsif ev.event_type = 'delivery' then
    if ord_row.fleet_id is null or ord_row.quantity < ev.quantity then
      raise exception 'S1-Q01: delivery of % exceeds the outstanding order (%) — a delivery must come from a recorded order', ev.quantity, coalesce(ord_row.quantity, 0);
    end if;
    if act_row.fleet_id is null then
      insert into ac_fleets (country_id, type_id, fleet_status, quantity, source_note, as_of)
      values (ev.country_id, ev.type_id, 'active', 0, null, current_date)
      returning * into act_row;
    end if;
    insert into ac_fleet_applications (apply_group, kind, fleet_id, country_id, type_id, fleet_status,
        variant_family, quantity_before, quantity_after, source_note_before, as_of_before,
        event_id, event_type, event_date, event_quantity, article_id, origin_key, decision, reason, actor)
    values
       (v_group, 'event_apply', act_row.fleet_id, ev.country_id, ev.type_id, 'active',
        v_variant, act_row.quantity, act_row.quantity + ev.quantity, act_row.source_note, act_row.as_of,
        ev.event_id, ev.event_type, ev.event_date, ev.quantity, ev.article_id, v_origin, coalesce(p_decision, '{}'::jsonb),
        coalesce(p_decision->>'reason', 'event apply'), v_actor),
       (v_group, 'event_apply', ord_row.fleet_id, ev.country_id, ev.type_id, 'on_order',
        v_variant, ord_row.quantity, ord_row.quantity - ev.quantity, ord_row.source_note, ord_row.as_of,
        ev.event_id, ev.event_type, ev.event_date, ev.quantity, ev.article_id, v_origin, coalesce(p_decision, '{}'::jsonb),
        coalesce(p_decision->>'reason', 'event apply'), v_actor);
    update ac_fleets set quantity = quantity + ev.quantity, as_of = current_date,
           source_note = format('[S1 apply %s] event #%s (delivery) by %s', left(v_group::text, 8), ev.event_id, v_actor)
     where fleet_id = act_row.fleet_id;
    update ac_fleets set quantity = quantity - ev.quantity, as_of = current_date,
           source_note = format('[S1 apply %s] event #%s (delivery) by %s', left(v_group::text, 8), ev.event_id, v_actor)
     where fleet_id = ord_row.fleet_id;
    v_out := v_out || jsonb_build_object('fleet_id', act_row.fleet_id, 'status', 'active',
               'before', act_row.quantity, 'after', act_row.quantity + ev.quantity)
                   || jsonb_build_object('fleet_id', ord_row.fleet_id, 'status', 'on_order',
               'before', ord_row.quantity, 'after', ord_row.quantity - ev.quantity);

  else  -- retirement / incident
    if act_row.fleet_id is null or act_row.quantity < ev.quantity then
      raise exception 'S1-Q02: % of % exceeds the active inventory (%) — no silent floor at zero', ev.event_type, ev.quantity, coalesce(act_row.quantity, 0);
    end if;
    insert into ac_fleet_applications (apply_group, kind, fleet_id, country_id, type_id, fleet_status,
        variant_family, quantity_before, quantity_after, source_note_before, as_of_before,
        event_id, event_type, event_date, event_quantity, article_id, origin_key, decision, reason, actor)
    values (v_group, 'event_apply', act_row.fleet_id, ev.country_id, ev.type_id, 'active',
        v_variant, act_row.quantity, act_row.quantity - ev.quantity, act_row.source_note, act_row.as_of,
        ev.event_id, ev.event_type, ev.event_date, ev.quantity, ev.article_id, v_origin, coalesce(p_decision, '{}'::jsonb),
        coalesce(p_decision->>'reason', 'event apply'), v_actor);
    update ac_fleets set quantity = quantity - ev.quantity, as_of = current_date,
           source_note = format('[S1 apply %s] event #%s (%s) by %s', left(v_group::text, 8), ev.event_id, ev.event_type, v_actor)
     where fleet_id = act_row.fleet_id;
    v_out := v_out || jsonb_build_object('fleet_id', act_row.fleet_id, 'status', 'active',
               'before', act_row.quantity, 'after', act_row.quantity - ev.quantity);
  end if;

  return jsonb_build_object('ok', true, 'apply_group', v_group, 'event_id', ev.event_id, 'changes', v_out);
end
$fn$;

-- ---------------------------------------------------------------------------
-- Revert one change group exactly. Refuses if any row changed afterwards.
-- ---------------------------------------------------------------------------
create or replace function ac_fleet_revert(p_group uuid, p_actor text, p_reason text)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $fn$
declare
  r       record;
  cur     ac_fleets%rowtype;
  v_new   uuid := gen_random_uuid();
  v_out   jsonb := '[]'::jsonb;
  v_n     int := 0;
  v_actor text := btrim(coalesce(p_actor, ''));
begin
  if v_actor = '' then raise exception 'S1-A01: actor is required'; end if;
  if length(btrim(coalesce(p_reason, ''))) < 10 then
    raise exception 'S1-R03: a revert needs a reason (at least 10 characters)';
  end if;
  for r in select * from ac_fleet_applications
            where apply_group = p_group and kind in ('event_apply', 'correction') and reverted_at is null
            order by application_id for update loop
    v_n := v_n + 1;
    select * into cur from ac_fleets where fleet_id = r.fleet_id for update;
    if not found or cur.quantity <> r.quantity_after then
      raise exception 'S1-R02: fleet row % changed after this change (now %, expected %) — revert the later change first',
        r.fleet_id, coalesce(cur.quantity, -1), r.quantity_after;
    end if;
    insert into ac_fleet_applications (apply_group, kind, fleet_id, country_id, type_id, fleet_status,
        variant_family, quantity_before, quantity_after, source_note_before, as_of_before,
        event_id, event_type, event_date, event_quantity, article_id, origin_key, decision, reason, actor, reverts_group)
    values (v_new, 'revert', r.fleet_id, r.country_id, r.type_id, r.fleet_status,
        r.variant_family, cur.quantity, r.quantity_before, cur.source_note, cur.as_of,
        r.event_id, r.event_type, r.event_date, r.event_quantity, r.article_id, r.origin_key,
        jsonb_build_object('reverted_application', r.application_id), btrim(p_reason), v_actor, p_group);
    update ac_fleets set quantity = r.quantity_before, source_note = r.source_note_before, as_of = r.as_of_before
     where fleet_id = r.fleet_id;
    update ac_fleet_applications set reverted_at = now(), reverted_by = v_actor, reverted_in_group = v_new
     where application_id = r.application_id;
    v_out := v_out || jsonb_build_object('fleet_id', r.fleet_id, 'status', r.fleet_status,
               'before', cur.quantity, 'after', r.quantity_before);
  end loop;
  if v_n = 0 then
    raise exception 'S1-R01: no live change group %', p_group;
  end if;
  return jsonb_build_object('ok', true, 'revert_group', v_new, 'reverted_group', p_group, 'changes', v_out);
end
$fn$;

-- ---------------------------------------------------------------------------
-- Analyst correction (C2/C3). Mandatory reason and at least one source URL;
-- optimistic check: p_expected must equal the current value (NULL = the row
-- must not exist yet, it is then created).
-- ---------------------------------------------------------------------------
create or replace function ac_fleet_correct(p_country text, p_type text, p_status text,
                                            p_expected integer, p_new integer,
                                            p_actor text, p_reason text, p_evidence jsonb)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $fn$
declare
  cur     ac_fleets%rowtype;
  v_group uuid := gen_random_uuid();
  v_actor text := btrim(coalesce(p_actor, ''));
  v_src   int;
begin
  if v_actor = '' then raise exception 'S1-A01: actor is required'; end if;
  if length(btrim(coalesce(p_reason, ''))) < 20 then
    raise exception 'S1-C01: a correction needs a reason (at least 20 characters)';
  end if;
  select count(*) into v_src
    from jsonb_array_elements(coalesce(p_evidence->'sources', '[]'::jsonb)) s
   where (s->>'url') ~* '^https?://';
  if v_src = 0 then
    raise exception 'S1-C01: a correction needs at least one source with a URL (evidence.sources[].url)';
  end if;
  if p_new is null or p_new < 0 then
    raise exception 'S1-C02: the new value must be a non-negative integer';
  end if;
  if p_status not in ('active', 'on_order', 'retiring', 'retired', 'negotiation', 'selected') then
    raise exception 'S1-C04: unknown fleet status %', p_status;
  end if;
  select * into cur from ac_fleets
   where country_id = p_country and type_id = p_type and fleet_status = p_status for update;
  if found then
    if p_expected is null or cur.quantity <> p_expected then
      raise exception 'S1-C03: current value is %, expected % — reload and review', cur.quantity, p_expected;
    end if;
  else
    if p_expected is not null then
      raise exception 'S1-C03: the row does not exist, expected value % cannot match', p_expected;
    end if;
    insert into ac_fleets (country_id, type_id, fleet_status, quantity, source_note, as_of)
    values (p_country, p_type, p_status, 0, null, current_date)
    returning * into cur;
    cur.quantity := 0;
  end if;
  insert into ac_fleet_applications (apply_group, kind, fleet_id, country_id, type_id, fleet_status,
      quantity_before, quantity_after, source_note_before, as_of_before, decision, reason, actor)
  values (v_group, 'correction', cur.fleet_id, p_country, p_type, p_status,
      cur.quantity, p_new, cur.source_note, cur.as_of, coalesce(p_evidence, '{}'::jsonb), btrim(p_reason), v_actor);
  update ac_fleets set quantity = p_new, as_of = current_date,
         source_note = format('[S1 correction %s] by %s', left(v_group::text, 8), v_actor)
   where fleet_id = cur.fleet_id;
  return jsonb_build_object('ok', true, 'apply_group', v_group, 'fleet_id', cur.fleet_id,
                            'before', cur.quantity, 'after', p_new);
end
$fn$;

-- Privileges. On Supabase every new function and table in "public" is
-- granted to anon, authenticated and service_role BY DEFAULT PRIVILEGES (not
-- via PUBLIC). Revoking from PUBLIC alone would leave these SECURITY DEFINER
-- write functions callable with the public anon key. So, explicitly:
--   * the three write functions: EXECUTE for service_role only;
--   * the log table: SELECT only for everyone (reads are public, as for every
--     ac_ table); no INSERT / UPDATE / DELETE / TRUNCATE for anyone — not even
--     service_role: rows are written only inside the functions (definer).
-- Verified by scripts/test_s1_fleet_functions.py under emulated Supabase
-- default privileges.
do $$
declare
  r  text;
  fn text;
begin
  foreach fn in array array['ac_fleet_apply_event(bigint, text, jsonb)',
                            'ac_fleet_revert(uuid, text, text)',
                            'ac_fleet_correct(text, text, text, integer, integer, text, text, jsonb)'] loop
    execute format('revoke all on function %s from public', fn);
    foreach r in array array['anon', 'authenticated', 'service_role'] loop
      if exists (select 1 from pg_roles where rolname = r) then
        execute format('revoke all on function %s from %I', fn, r);
      end if;
    end loop;
    if exists (select 1 from pg_roles where rolname = 'service_role') then
      execute format('grant execute on function %s to service_role', fn);
    end if;
  end loop;
  execute 'revoke all on function ac_fleet_applications_guard() from public';
  foreach r in array array['anon', 'authenticated', 'service_role'] loop
    if exists (select 1 from pg_roles where rolname = r) then
      execute format('revoke all on function ac_fleet_applications_guard() from %I', r);
      execute format('revoke insert, update, delete, truncate, references, trigger on ac_fleet_applications from %I', r);
      execute format('revoke all on sequence ac_fleet_applications_application_id_seq from %I', r);
      execute format('grant select on ac_fleet_applications to %I', r);
      execute format('revoke insert, update, delete, truncate, references, trigger on ac_fleet_settings from %I', r);
      execute format('grant select on ac_fleet_settings to %I', r);
    end if;
  end loop;
end $$;

insert into ac_schema_migrations (name, note)
values ('add_rh_s1_fleet_applications.sql',
        'RH S1: ac_fleet_applications log + legacy boundary + transactional apply / revert / correct functions')
on conflict (name) do nothing;
