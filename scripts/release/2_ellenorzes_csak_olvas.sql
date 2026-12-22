-- READ-ONLY check of the database step.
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
