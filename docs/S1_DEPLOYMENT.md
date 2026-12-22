# RH S1 — Élesítési sorrend (lépésenként, ellenőrzéssel és visszaállítással)

**Semmi nem fut le automatikusan.** A W48 előtt nincs élesítés; a W48 a kézi ellenőrzőlistával megy. Minden ⛔ jelű lépés külön jóváhagyást igényel. Az éles adatbázison **nincs próbajellegű függvényhívás** — az ellenőrzések csak katalógus- és SELECT-lekérdezések; a függvények viselkedését az izolált tesztadatbázis igazolja.

## 0. Előfeltételek

- [ ] Zöld kézi mentés (Actions → *aircraft-tracker-backup* → Run workflow, visszaállítási próbával).
- [ ] Időzítés: ne kedd 22:00 és szerda 15:00 UTC között.
- [ ] C0 marad: csak „Approve”.

## 1. Csak olvasó preflight (jóváhagyás nem kell — semmit nem ír)

Supabase → SQL Editor → futtatás, az eredmény visszaküldése:

1. `scripts/sql/preflight_security_readonly.sql` — CRITICAL sor esetén **megállunk**; a javítás külön migráció, külön jóváhagyással.
2. `scripts/sql/preflight_s1_legacy_readonly.sql` — rögzíti a régi apply-sorok számát (várt: 147 / 103 pár) és a `last_legacy_note` értékét.

## 2. Vercel env változók (kézi, csak olvasás)

Vercel → Project → Settings → Environment Variables: a **Preview** és **Development** scope-ban ne legyen `SUPABASE_SERVICE_ROLE_KEY`, `AT_REVIEWERS`, `AT_SESSION_SECRET`. Settings → *Automatically expose System Environment Variables* legyen bekapcsolva (ettől látja a kód a `VERCEL_ENV`-et). Csak a neveket és scope-okat kell nézni, értéket nem.

## 3. Fejlesztői ág és Preview-próba

```powershell
cd C:\Users\bdatA\Claude\Projects\Aircraft_Tracker
git checkout -b s1-release-gate
git am _update_bundles\S1\*.patch
git push -u origin s1-release-gate
```

A Vercel Preview-t készít. Ellenőrzés (token nélkül, semmit nem ír):

```powershell
cd C:\Users\bdatA\Claude\Projects\Aircraft_Tracker
python scripts\check_live_s1.py --preview https://<a preview URL-je>
```

Várt: PASS (minden írás 503 „non-production”). Az ágon **ne** indíts kézi workflow-t; ha mégis, a pipeline nem ír (ágvédelem).
**Visszaállítás:** `git checkout master; git push origin --delete s1-release-gate`.

## 4. ⛔ Production merge (kód; az Apply KI marad)

```powershell
cd C:\Users\bdatA\Claude\Projects\Aircraft_Tracker
git checkout master
git merge --ff-only s1-release-gate
git push
```

Hatás: a régi `approve_apply` megszűnik (400) — **ettől a pillanattól nincs napló nélküli flottaírás**; kiadási kapu (G1–G6, G5R) aktív; ORBAT bizalmi címkék. Az `apply_check` a migrációig `P-H00`-t ad (zárt).
Ellenőrzés: `python scripts\check_live_auth.py` és a `check_live_s1.py` (A, B, D PASS; C elutasít; E: „migration not applied”).
**Visszaállítás:** Vercel → előző telepítés → Promote to Production; gitben `git revert`.

## 5. ⛔ Migráció 1 — napló, függvények, határidőpont (additív)

Csak a 4. lépés UTÁN (a határidőpont a migráció pillanata; a régi út ekkor már nem él).
SQL Editor → `supabase/add_rh_s1_fleet_applications.sql` → Run.

Ellenőrzés (csak olvas):

```sql
select md5(string_agg(fleet_id||':'||quantity||':'||coalesce(source_note,''), ',' order by fleet_id)) from ac_fleets;  -- előtte és utána AZONOS
select count(*) from ac_fleet_applications;                -- 0
select value from ac_fleet_settings where key = 'legacy_apply_end';   -- a migráció időpontja
```

Utána mindkét preflight újra: nincs CRITICAL; a három S1 függvény `execute: service_role`; a legacy preflight `last_legacy_note` értéke nem nőtt a 4. lépés óta.
**Visszaállítás** (csak üres naplónál; a flottaadatot nem érinti):

```sql
drop function if exists ac_fleet_apply_event(bigint, text, jsonb);
drop function if exists ac_fleet_revert(uuid, text, text);
drop function if exists ac_fleet_correct(text, text, text, integer, integer, text, text, jsonb);
drop table if exists ac_fleet_applications;
drop table if exists ac_fleet_settings;
drop function if exists ac_fleet_applications_guard();
delete from ac_schema_migrations where name = 'add_rh_s1_fleet_applications.sql';
```

## 6. W48 (2026-11-25)

Kézi ellenőrzőlista: `docs/W48_MANUAL_RELEASE_CHECKLIST.md`. Bármely kritikus pont „nem” → nincs kiadás.

## 7. ⛔ Később, külön döntésekkel

1. **Írászár** (`add_rh_s1_fleet_write_lock.sql`) — ha az 4–5. lépés egy hétig hibátlan. Ellenőrzés: `has_table_privilege('service_role','ac_fleets','UPDATE')` = false (próbaírás nélkül).
2. **C2 adatjavítások** — csak `ac_fleet_correct()`-tel, tételenként jóváhagyott listából, forrással; ez oldja fel a karantént (H05).
3. **Apply bekapcsolása** — Vercel Production → `AT_FLEET_APPLY_ENABLED=1` → Redeploy. Visszaállítás: változó törlése + Redeploy.
4. **GitHub Environments** — a secretek egy `production` környezetbe, `master` ágszabállyal (a kódvédelem tartós párja).
5. **TRUNCATE visszavonása** az API-szerepektől minden táblán (a preflight B-sorai alapján).
