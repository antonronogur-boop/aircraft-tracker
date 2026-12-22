# Aircraft Tracker — írási utak leltára (RH-01, 2026-11-15)

Minden út, amelyen adat módosulhat. A webes rész **nem kézi lista**: a `web/e2e/write-guard.unit.cjs` a route-fájlokból gyűjti ki, és minden futáskor ellenőrzi (`node web/e2e/write-guard.unit.cjs --inventory`).

## 1. Webes végpontok (Vercel)

| Végpont | Metódus | Mit ír | Védelem RH-01 után |
|---|---|---|---|
| `/api/admin/review` | POST | `approve` / `reject`: csak `ac_events.review_status`, `reviewed_by`, `reviewed_at` — **a flottát soha** (S1). `apply` / `revert_apply`: kizárólag a naplózott `ac_fleet_apply_event()` / `ac_fleet_revert()` adatbázis-függvényen át, és csak ha `AT_FLEET_APPLY_ENABLED=1`. `apply_check`: csak olvas. `approve_apply`: megszűnt (400). | middleware + `authenticate()` a kezelő első utasítása; 401 / 503; S1 policy (`lib/fleetApply.ts`) + adatbázis-oldali újraellenőrzés |
| `/api/command-brief/[week]/draft` | POST | `ac_reports.payload.command_brief_draft` (szerkesztés, státusz, kiadás, kapu-felülbírálás) | middleware + `authenticate()`; 401 / 503; APPROVED és kiadás csak nyitott blokkoló kapu-találat nélkül (S1, `lib/releaseGate.ts`) |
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
| `/admin/orbat` (S1: ORBAT apply, változásnapló, visszavonás) | munkamenet kell, különben `/login` |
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

**S1 — flotta (`ac_fleets`) írása.** A `add_rh_s1_fleet_write_lock.sql` után a service-role kulccsal SEM írható közvetlenül az `ac_fleets` és az `ac_fleet_applications`; csak a naplózott függvények (`ac_fleet_apply_event`, `ac_fleet_revert`, `ac_fleet_correct`) változtathatnak. Ez lezárja a kézi karbantartó szkripteket is, amelyek eddig közvetlenül írták a flottát: `seed_fleets.py` (dry-run nélkül töröl és újratölt!), `reset_data.py --apply`, `import_wikipedia_fleets.py --apply`, `import_fleet_verification.py --apply`, `split_mixed_fleet_rows.py --apply`, `fix_fleet_baseline.py`. Automatikus (workflow) flottaírás nincs; adatbázis-trigger nincs. A Supabase SQL-szerkesztő (adatbázis-tulajdonos) vészhelyzeti út marad.

## 5. Titkok helye

| Titok | Hol |
|---|---|
| `SUPABASE_SERVICE_ROLE_KEY` | Vercel (Production), GitHub Actions secrets, helyi `web/.env.local` |
| `AT_REVIEWERS`, `AT_SESSION_SECRET` | Vercel (Production) |
| `ANTHROPIC_API_KEY`, `TELEGRAM_*` | GitHub Actions secrets |
| `BACKUP_PASSPHRASE` | GitHub Actions secret (csak a `backup.yml` kapja meg) és a jelszókezelő |

## 6. Környezeti izoláció (RH S1, 2026-11-22)

| Környezet | Írhat? | Védelem |
|---|---|---|
| Vercel Production (`VERCEL_ENV=production`) | igen, hitelesítve | `authenticate()` |
| Vercel Preview / Development | **nem** — minden nem-GET kérés 503, adatbázishívás nélkül, titkoktól függetlenül | `nonProductionDeployment()` az `auth.ts`-ben; nincs kikapcsoló |
| GitHub Actions, `master` ág | igen | — |
| GitHub Actions, bármely más ág vagy tag (kézi `workflow_dispatch`) | **nem** — a `supabase_client` minden írást a kérés előtt megtagad (`AT_WRITE_BRANCHES`, alapértelmezés `master`) | `write_refusal()`; tartós párja: GitHub Environments ágszabállyal (javasolt, külön döntés) |
| Helyi futtatás | igen (a felhasználó gépén, a saját kulcsával) | — |

Megjegyzés: a Vercel Preview scope változóit innen nem lehet ellenőrizni; elvárt állapot: a Preview-ban nincs `SUPABASE_SERVICE_ROLE_KEY`, `AT_REVIEWERS`, `AT_SESSION_SECRET`.
