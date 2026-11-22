-- RH S1 — legacy-apply preflight. READ-ONLY (one SELECT). Run before AND after
-- migration 1. It shows what the legacy boundary (S1-H00…H05) will protect:
--   legacy_rows      fleet rows whose value was last set by the pre-S1
--                    approve_apply ("[event] auto-applied …", no log, earlier
--                    applies overwritten) — each country/type pair is
--                    QUARANTINED (H05) until an analyst correction;
--   legacy_pairs     the distinct country/type pairs affected;
--   noted_events     event ids still visible in those notes (H03);
--   approved_events  all approved events — every one created / approved before
--                    the boundary is refused for apply (H01/H02);
--   last_legacy_note newest as_of among the legacy rows (should not move after
--                    the code deployment: if it does, the old path is still live);
--   boundary         ac_fleet_settings.legacy_apply_end (after migration 1).
select
  (select count(*) from ac_fleets where source_note like '[event]%')                                   as legacy_rows,
  (select count(distinct country_id || '/' || type_id) from ac_fleets where source_note like '[event]%') as legacy_pairs,
  (select string_agg(distinct substring(source_note from '#([0-9]+)'), ',')
     from ac_fleets where source_note like '[event]%')                                                  as noted_events,
  (select count(*) from ac_events where review_status = 'approved')                                    as approved_events,
  (select max(as_of)::text from ac_fleets where source_note like '[event]%')                            as last_legacy_note,
  (select max(reviewed_at)::text from ac_events where review_status = 'approved')                      as last_approval,
  -- the table may not exist yet: read it through a query string, which is
  -- only parsed when the table is there (a direct reference fails to parse)
  (select case when to_regclass('public.ac_fleet_settings') is null then 'migration 1 not applied'
               else (xpath('/row/value/text()', query_to_xml(
                      'select value from ac_fleet_settings where key = ''legacy_apply_end''', false, true, '')))[1]::text
          end)                                                                                         as boundary;
