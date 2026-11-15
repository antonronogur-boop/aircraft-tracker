# Aircraft Tracker — írási utak leltára (RH-01, 2026-11-15)

Minden út, amelyen adat módosulhat. A webes rész **nem kézi lista**: a `web/e2e/write-guard.unit.cjs` a route-fájlokból gyűjti ki, és minden futáskor ellenőrzi (`node web/e2e/write-guard.unit.cjs --inventory`).

## 1. Webes végpontok (Vercel)

| Végpont | Metódus | Mit ír | Védelem RH-01 után |
|---|---|---|---|
| `/api/admin/review` | POST | `ac_events.review_status`, `reviewed_by`, `reviewed_at`; `approve_apply` esetén `ac_fleets` | middleware + `authenticate()` a kezelő első utasítása; 401 / 503 |
| `/api/command-brief/[week]/draft` | POST | `ac_reports.payload.command_brief_draft` (szerkesztés, státusz, kiadás) | middleware + `authenticate()`; 401 / 503 |
| `/api/auth/login` | POST | semmit (munkamenet-sütit ad) | saját maga ellenőrzi a tokent; adatbázist nem ér el |
| `/api/auth/logout` | POST | semmit (törli a sütit) | adatbázist nem ér el |
| `/api/command-brief/[week]/draft` | GET | – | nyilvános olvasás |
| `/api/command-brief/[week]/docx`, `/api/command-brief/template`, `/api/auth/me` | GET | – | nyilvános olvasás, illetve saját állapot |
| bármely más `/api/*` | POST, PUT, PATCH, DELETE | – (nem létezik) | a middleware alapértelmezésben tiltja |

A service-role kulcsot a webes kódban két modul olvassa: `app/api/admin/review/route.ts` és `lib/draftStore.ts` (a teszt ezt is rögzíti). Kliensoldali komponens nem hivatkozik rá.

## 2. Oldalak, amelyek írást indítanak

| Oldal | Védelem |
|---|---|
| `/admin/review` | munkamenet kell, különben `/login` |
| `/weekly/[week]/command/edit`, `/weekly/command-brief/edit` | munkamenet kell, különben `/login` |

## 3. Supabase REST az anon kulccsal

A migrációk az `ac_` táblákon kizárólag `"anon read"` (SELECT) szabályt hoznak létre; INSERT / UPDATE / DELETE szabály nincs (`scripts/test_rh_migrations.py` ellenőrzi a migrációkból felépített adatbázison). **Az éles adatbázis szabályait innen nem lehet lekérdezni** — a Control Gate-ben ezt egy lekérdezéssel kell megerősíteni:

```sql
select tablename, policyname, cmd from pg_policies
where schemaname = 'public' and (tablename like 'ac\_%' or tablename = 'pipeline_runs')
order by 1, 2;
```

Elvárt: csak `SELECT` sorok.

## 4. Python-szkriptek (service-role kulcs GitHub-titokból vagy helyi `.env`-ből)

| Szkript | Mit ír | Honnan fut |
|---|---|---|
| `collect_rss.py` | `ac_articles`, `ac_sources.rss_url` (feed-javítások), `pipeline_runs` | `aircraft_sync.yml`, `weekly_digest.yml` |
| `process_articles.py` | `ac_articles.status`, `ac_events`, `ac_programmes`, `pipeline_runs` | ugyanott |
| `triage_events.py` | `ac_events.triage` | `aircraft_sync.yml` |
| `generate_weekly_report.py` | `ac_reports`, `ac_report_metrics`, `pipeline_runs` | `weekly_digest.yml` |
| `apply_source_policy.py` | `ac_sources.enabled` | `source_policy.yml` |
| `validate_relevance_gate.py` | `pipeline_runs` (`ac_validate_relevance_gate`, csak költségnapló) | `source_policy.yml` |
| `backup_export.py` | semmit — csak olvas (GET); titkosított fájlt ír a runnerre | `backup.yml` |
| `restore_check.py` | csak egy helyi, eldobható PostgreSQL-be ír; élesre nem csatlakozhat | `backup.yml` |
| `backfill_command_brief.py`, `dedupe_events.py`, `add_sources.py`, `reconcile_programmes.py`, `fix_fleet_baseline.py`, `import_*` | jelentés, események, források, programok, flotta | csak kézi futtatás |

Ezek kívülről nem hívhatók; a védelem a titok birtoklása.

## 5. Titkok helye

| Titok | Hol |
|---|---|
| `SUPABASE_SERVICE_ROLE_KEY` | Vercel (Production), GitHub Actions secrets, helyi `web/.env.local` |
| `AT_REVIEWERS`, `AT_SESSION_SECRET` | Vercel (Production) |
| `ANTHROPIC_API_KEY`, `TELEGRAM_*` | GitHub Actions secrets |
| `BACKUP_PASSPHRASE` | GitHub Actions secret (csak a `backup.yml` kapja meg) és a jelszókezelő |
