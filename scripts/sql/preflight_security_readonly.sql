-- RH S1 — production security preflight. READ-ONLY: one SELECT, no writes,
-- no function calls with side effects. Paste into Supabase → SQL Editor → Run.
-- Result: one row per finding. verdict = OK | RISK | CRITICAL | INFO.
-- Send back the rows with verdict RISK / CRITICAL (or the whole table).
--
-- What it proves (item 1 + 2 of the S1 decision):
--   A. which tables the PUBLIC (anon) and signed-in (authenticated) API roles
--      could write: table privilege AND no RLS, or an RLS policy that allows
--      insert/update/delete;
--   B. TRUNCATE privilege (RLS does not apply to TRUNCATE);
--   C. every function in "public": SECURITY DEFINER?, fixed search_path?,
--      EXECUTE for anon / authenticated (directly or via PUBLIC);
--   D. views (a view runs with its OWNER's rights unless security_invoker);
--   E. default privileges that new tables / functions will inherit;
--   F. the API roles cannot bypass RLS.
with api_roles(r) as (values ('anon'), ('authenticated')),
tbl as (
  select c.oid, c.relname, c.relrowsecurity as rls, c.relforcerowsecurity as forced
  from pg_class c join pg_namespace n on n.oid = c.relnamespace
  where n.nspname = 'public' and c.relkind in ('r', 'p')
),
pol as (
  select tablename, cmd, roles, policyname from pg_policies where schemaname = 'public'
),
a as (   -- A. writable through the API
  select 'A table write' as chk, t.relname as object,
         r || ' has ' || p || case when t.rls then ' (RLS on: ' || coalesce((
           select string_agg(policyname || ':' || cmd, ', ') from pol
           where pol.tablename = t.relname and pol.cmd in ('INSERT', 'UPDATE', 'DELETE', 'ALL')
             and (pol.roles && array[r, 'public']::name[])), 'no write policy') || ')' else ' and RLS is OFF' end as detail,
         case
           when not t.rls then 'CRITICAL'
           when exists (select 1 from pol where pol.tablename = t.relname
                          and pol.cmd in ('INSERT', 'UPDATE', 'DELETE', 'ALL')
                          and (pol.roles && array[r, 'public']::name[])) then 'CRITICAL'
           else 'OK'
         end as verdict
  from tbl t cross join api_roles cross join (values ('INSERT'), ('UPDATE'), ('DELETE')) v(p)
  where has_table_privilege(r, t.oid, p)
),
b as (   -- B. TRUNCATE ignores RLS (not reachable through PostgREST, but a privilege nobody needs)
  select 'B truncate', t.relname, r || ' has TRUNCATE (RLS does not apply)', 'RISK'
  from tbl t cross join api_roles where has_table_privilege(r, t.oid, 'TRUNCATE')
),
c as (   -- C. functions
  select 'C function' as chk,
         p.proname || '(' || pg_get_function_identity_arguments(p.oid) || ')' as object,
         case when p.prosecdef then 'SECURITY DEFINER' else 'invoker' end
           || '; ' || coalesce((select string_agg(x, ',') from unnest(p.proconfig) x where x like 'search_path=%'), 'search_path NOT SET')
           || '; execute: ' || coalesce(nullif(concat_ws(',',
                case when has_function_privilege('anon', p.oid, 'execute') then 'anon' end,
                case when has_function_privilege('authenticated', p.oid, 'execute') then 'authenticated' end,
                case when has_function_privilege('service_role', p.oid, 'execute') then 'service_role' end), ''), 'nobody but owner') as detail,
         case
           when p.prosecdef and (has_function_privilege('anon', p.oid, 'execute')
                                 or has_function_privilege('authenticated', p.oid, 'execute')) then 'CRITICAL'
           when p.prosecdef and not exists (select 1 from unnest(p.proconfig) x where x like 'search_path=%') then 'RISK'
           when not p.prosecdef and (has_function_privilege('anon', p.oid, 'execute')) then 'INFO'
           else 'OK'
         end as verdict
  from pg_proc p join pg_namespace n on n.oid = p.pronamespace
  where n.nspname = 'public' and p.prokind = 'f'
    and not exists (select 1 from pg_depend d where d.objid = p.oid and d.deptype = 'e')   -- skip extension functions
),
d as (   -- D. views
  select 'D view', c.relname,
         'owner ' || pg_get_userbyid(c.relowner) || '; security_invoker=' ||
         coalesce((select option_value from pg_options_to_table(c.reloptions) where option_name = 'security_invoker'), 'false')
         || case when has_table_privilege('anon', c.oid, 'SELECT') then '; anon can SELECT' else '' end,
         case when coalesce((select option_value from pg_options_to_table(c.reloptions) where option_name = 'security_invoker'), 'false') <> 'true'
                   and has_table_privilege('anon', c.oid, 'SELECT') then 'RISK' else 'OK' end
  from pg_class c join pg_namespace n on n.oid = c.relnamespace
  where n.nspname = 'public' and c.relkind in ('v', 'm')
),
e as (   -- E. default privileges for future objects in public
  select 'E default ACL', case da.defaclobjtype when 'r' then 'tables' when 'f' then 'functions' when 'S' then 'sequences' else da.defaclobjtype::text end
         || ' created by ' || pg_get_userbyid(da.defaclrole),
         array_to_string(da.defaclacl, ' '),
         case when array_to_string(da.defaclacl, ' ') ~ '(^| )(anon|authenticated)=[a-zA-Z]*[aDwdX]' then 'INFO' else 'OK' end
  from pg_default_acl da left join pg_namespace n on n.oid = da.defaclnamespace
  where n.nspname = 'public' or da.defaclnamespace = 0
),
f as (   -- F. role attributes
  select 'F role', rolname, 'bypassrls=' || rolbypassrls || ', superuser=' || rolsuper,
         case when rolname in ('anon', 'authenticated') and (rolbypassrls or rolsuper) then 'CRITICAL' else 'OK' end
  from pg_roles where rolname in ('anon', 'authenticated', 'service_role')
),
g as (   -- G. tables without RLS at all (even if not writable now)
  select 'G rls off', relname, 'row level security disabled', 'RISK' from tbl where not rls
),
s1 as (  -- S1 objects present? (before migration 1: none)
  select 'H S1 state', 'migration 1',
         coalesce((select string_agg(relname, ',') from tbl where relname in ('ac_fleet_applications', 'ac_fleet_settings')), 'not applied'),
         'INFO'
)
select * from (
  select * from a union all select * from b union all select * from c union all select * from d
  union all select * from e union all select * from f union all select * from g union all select * from s1
) all_checks
order by case verdict when 'CRITICAL' then 0 when 'RISK' then 1 when 'INFO' then 2 else 3 end, chk, object;
