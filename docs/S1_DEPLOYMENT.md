# RH S1 — Élesítési terv (lépésenként, visszaállítással)

**Semmi nem fut le automatikusan.** Minden lépés előtt külön jóváhagyás; a lépések sorrendje kötött. Minden lépésnek van ellenőrzése és visszaállítása.

## 0. Előfeltételek

- [ ] Jóváhagyás az S1 élesítésére (HC4 push, HC2 migráció).
- [ ] Zöld kézi mentés: Actions → *aircraft-tracker-backup* → **Run workflow** → zöld (visszaállítási próbával).
- [ ] Időzítés: ne kedd 22:00 és szerda 15:00 UTC között (mentés, heti generálás).
- [ ] C0 marad: csak „Approve”.

## 1. Kód egy ágon (nem master)

```powershell
cd C:\Users\bdatA\Claude\Projects\Aircraft_Tracker
git checkout -b s1-release-gate
git am _update_bundles\S1\*.patch
git status
git push -u origin s1-release-gate
```

A Vercel ebből **előnézeti** telepítést készít. Ellenőrzés: Vercel → Settings → Environment Variables → a *Preview* környezetben nincs `AT_REVIEWERS` / `AT_SESSION_SECRET` → minden írás 503 (zárt). Ha van, az előnézet írni tud az éles adatbázisba — ekkor a Preview-ból törölni kell őket, vagy kihagyjuk az előnézetet.

**Visszaállítás:** `git checkout master; git branch -D s1-release-gate; git push origin --delete s1-release-gate`.

## 2. Migráció 1 — napló és függvények (additív)

Supabase → SQL Editor → `supabase/add_rh_s1_fleet_applications.sql` teljes tartalma → Run.

Ellenőrzés (csak olvas):

```sql
select count(*) from ac_fleet_applications;                         -- 0
select proname from pg_proc where proname like 'ac_fleet_%';         -- apply_event, revert, correct, applications_guard
select name from ac_schema_migrations order by applied_at;           -- + add_rh_s1_fleet_applications.sql
select md5(string_agg(fleet_id||':'||quantity, ',' order by fleet_id)) from ac_fleets;  -- előtte és utána AZONOS
-- függvény-próba ismert hibás eseményen: elutasítás, semmi nem változik
select ac_fleet_apply_event(1086, 'deployment check', '{}'::jsonb);  -- várt hiba: S1-E06 (future)
```

**Visszaállítás** (csak ha a napló üres):

```sql
drop function if exists ac_fleet_apply_event(bigint, text, jsonb);
drop function if exists ac_fleet_revert(uuid, text, text);
drop function if exists ac_fleet_correct(text, text, text, integer, integer, text, text, jsonb);
drop table if exists ac_fleet_applications;
drop function if exists ac_fleet_applications_guard();
delete from ac_schema_migrations where name = 'add_rh_s1_fleet_applications.sql';
```

## 3. Web és pipeline élesítése (merge)

```powershell
cd C:\Users\bdatA\Claude\Projects\Aircraft_Tracker
git checkout master
git merge --ff-only s1-release-gate
git push
```

Hatás: a review felületen nincs többé „✓+fleet”; az `approve_apply` 400; az `apply` **ki van kapcsolva** (`AT_FLEET_APPLY_ENABLED` nincs beállítva → 409); a brief-szerkesztőben megjelenik a kiadási kapu; a heti riport ORBAT-számai bizalmi címkét kapnak.

Ellenőrzés:

```powershell
cd C:\Users\bdatA\Claude\Projects\Aircraft_Tracker
python scripts\check_live_auth.py
$env:AT_TOKEN = Read-Host "reviewer token"
python scripts\check_live_s1.py
Remove-Item Env:AT_TOKEN
```

Mindkettő PASS. A `check_live_s1.py` semmit nem ír (W47 kapu: BLOKKOLT; `approve_apply` 400; #1086 policy: elutasítva; `apply` 409).

**Visszaállítás:** Vercel → Deployments → az előző éles telepítés → **Promote to Production** (azonnali). A gitben: `git revert -m 1 <merge>` vagy a fast-forward előtti commitra `git revert` + push. A migráció 1 maradhat (semmi nem használja, ha a kód visszaállt).

## 4. W48 (szerda, 2026-11-25)

- Ha az 1–3. lépés kész: a brief csak zöld kapuval hagyható jóvá. Ha támogató eseményről a generálás UTÁN döntenek, G6 → újragenerálás szükséges (Actions → weekly workflow kézi futtatása `RESTATE_REASON`-nel).
- Ha nincs kész: kézi ellenőrzőlista (`docs/W48_MANUAL_RELEASE_CHECKLIST.md`).

## 5. Migráció 2 — írászár (később, külön jóváhagyással)

Feltétel: az 1–3. lépés legalább egy hétig hibátlan, és nincs szükség kézi karbantartó szkriptre.
SQL Editor → `supabase/add_rh_s1_fleet_write_lock.sql` → Run.

Ellenőrzés (tranzakcióban, visszagörgetve — semmit nem ír):

```sql
begin;
set local role service_role;
update ac_fleets set quantity = quantity where fleet_id = (select min(fleet_id) from ac_fleets);  -- várt: permission denied
rollback;
```

**Visszaállítás:** `grant insert, update, delete on ac_fleets to service_role; grant insert, update, delete on ac_fleet_applications to service_role;` és a naplósor törlése az `ac_schema_migrations`-ből.

## 6. Az apply bekapcsolása (külön döntés, a C2 után)

Vercel → Production → `AT_FLEET_APPLY_ENABLED = 1` → Redeploy. Addig a C0 technikailag is érvényes.
**Visszaállítás:** a változó törlése + Redeploy (azonnal kikapcsol).

## 7. C2 adatjavítások (külön döntés)

Csak az `ac_fleet_correct()` függvényen át, tételenként jóváhagyott listából, forrás-URL-lel és indokkal, előtte mentéssel. Minden javítás egyenként visszavonható: `ac_fleet_revert(<apply_group>, ...)`.
