# RH S1 — Kiadási kapu (G1–G6 + G5R), ORBAT-írásvédelem, környezeti izoláció

Állapot (2026-11-22): **kód kész, izolált környezetben tesztelve, a `s1-release-gate` fejlesztői ágon. NINCS élesítve.** Éles SQL-migráció, production merge, telepítés és az Apply bekapcsolása csak külön jóváhagyással (`docs/S1_DEPLOYMENT.md`).
Előzmény: S0 / S0b audit — `ops/W47_quality_audit_2026-11-21.md` a projektben. A W48 a kézi ellenőrzőlistával megy (`docs/W48_MANUAL_RELEASE_CHECKLIST.md`).

## 1. Mit old meg

| S0b / W47 hiba | S1 védelem |
|---|---|
| Várt szállítás aktív állományként (ukrán Gripen 32) | `P-E06`, `P-T02`; adatbázis: `S1-E06` |
| Első repülés / mérföldkő szállításként (kanadai F-35 88, Hürjet, H-47ER) | `P-E07`, `P-T03`; adatbázis: `S1-E07` |
| Tervezett beszerzés szállításként (USA T-7A 23) | `P-E07`; adatbázis: `S1-E07` |
| Régi szerződés újraközlése új rendelésként | `P-T04` (120 nap) |
| Terv / LOI / roadmap rendelésként | `P-T05` |
| Tervezett kivonás végrehajtottként | `P-T06`; adatbázis: `S1-Q02` |
| Halmozott veszteség többszöri levonása | `P-T07` |
| Ugyanaz az esemény többször | `S1-D01` esemény, `S1-D02` azonos tény 45 napon belül, `S1-D03` azonos forrásnyilatkozat, `S1-D04` azonos cikk |
| **Az S1 előtt (napló nélkül) már alkalmazott esemény újbóli alkalmazása** | **`S1-H00…H05` (3. pont)** |
| Változatok összeolvadása (Gripen C/D vs E/F) | `P-V02`; adatbázis: `S1-V01` |
| Jóváhagyás egyben az ORBAT módosítása | Approve és Apply külön; `approve_apply` → 400 |
| Előzmény nélküli felülírás | `ac_fleet_applications` (előtte/utána, esemény, bizonyíték, döntés, felhasználó, idő); tranzakciós; visszavonható |
| Elutasított / függő eseményre épülő kiadott brief (W47 KJ-02, #1178) | `G1`, `G6` — nem felülbírálható |
| Ellentmondó confidence / lifecycle / lineage | `G3` — nem felülbírálható |
| Visszatartott ítélet a bottom line-ban (KJ-04) | `G2` — nem felülbírálható |
| **Levágott táblázat a PDF-ben (W47 p.3)** | **`G5R` — renderelt oldalillesztés, nem felülbírálható (4. pont)** |
| Ellenőrizetlen ORBAT-szám tényként | `ac_orbat_trust.py`: `unverified` / `est.` címke |
| Preview / fejlesztői ág írhatna az éles adatbázisba | `VERCEL_ENV` ≠ production → minden írás 503; GitHub Actions ágvédelem (5. pont) |

## 2. Adatbázis-jogosultságok (helyben, Supabase-emulációval igazolva)

A Supabase minden új táblát és függvényt **kifejezetten** (nem PUBLIC-on át) megad az `anon`, `authenticated`, `service_role` szerepnek. A teszt ezt emulálja; az első verzióban ezért az `anon` **futtathatta** volna a SECURITY DEFINER írófüggvényeket. Javítva, és teszt védi:

| Objektum | anon | authenticated | service_role |
|---|---|---|---|
| `ac_fleet_apply_event`, `ac_fleet_revert`, `ac_fleet_correct` (SECURITY DEFINER, `search_path=public, pg_temp`) | nincs EXECUTE | nincs EXECUTE | EXECUTE |
| `ac_fleet_applications` (napló) | SELECT | SELECT | SELECT (írás csak a függvényeken át) |
| `ac_fleet_settings` (határidőpont) | SELECT | SELECT | SELECT (csak a tulajdonos módosítja) |
| `ac_fleets` az írászár (migráció 2) után | SELECT | SELECT | SELECT |

Az éles adatbázis tényleges állapotát a `scripts/sql/preflight_security_readonly.sql` (egyetlen SELECT) mutatja meg: táblaírás RLS nélkül vagy író policyval, TRUNCATE, minden `public` függvény (DEFINER, search_path, ki futtathatja), nézetek, default ACL, szerepattribútumok. A lekérdezést teszt igazolja: a beültetett hibákat (RLS nélküli írható tábla, anon által futtatható DEFINER függvény, anon INSERT policy) CRITICAL-ként jelzi, és maga semmit nem ír.

## 3. Korábbi (S1 előtti) alkalmazások — kettős alkalmazás elleni védelem

A régi `approve_apply` napló nélkül írta az `ac_fleets`-et, és egy későbbi apply **felülírta** a korábbi forrásmegjegyzését. Az új napló tehát üres: abból, hogy egy esemény nincs benne, **nem** következik, hogy nem alkalmazták. Ezért a függvény a duplikátum-ellenőrzés előtt:

| Kód | Szabály |
|---|---|
| `S1-H00` | nincs határidőpont (`ac_fleet_settings.legacy_apply_end`) → elutasít (zárt hiba) |
| `S1-H01` | az esemény dátuma a határ előtti → elutasít |
| `S1-H02` | az esemény a határ előtt **jött létre**, vagy a határ előtt / audit nélkül hagyták jóvá → elutasít (a létrehozási idő miatt egy régi esemény elutasítás + újbóli jóváhagyás után sem csúszik át) |
| `S1-H03` | az esemény azonosítója szerepel egy `[event] …` (régi apply) flottamegjegyzésben → elutasít |
| `S1-H05` | az ország/típus párnak van még régi, ellenőrizetlen (`[event] …`) sora → minden apply elutasítva, amíg egy elemzői korrekció (`ac_fleet_correct`, forrással, indokkal) nem rendezi |

A határ a migráció időpontja; ezért a sorrend kötött: **előbb a kód (a régi út megszűnik), utána a migráció.** A webes `apply_check` ugyanezt mutatja előre (`P-H00…H05`); ha a beállítás vagy a flottasorok nem olvashatók → `P-H00`.

Hatás az éles adatokon (2026-11-22-i export, VERIFIED): **147** régi apply-sor, **103** ország/típus pár karanténban, a megjegyzésekben **114** eseményazonosító látható. Az export 71 S0b eseménye mind `P-H02` elutasítást kap.

## 4. Kiadási kapu — tényleges lefedettség

| Kód | Mit vizsgál | Felülbírálható? | Állapot |
|---|---|---|---|
| G1 | minden használt esemény MOST `approved`; nem olvasható → zárva | soha | megvalósítva, W47-en és API-n tesztelve |
| G2 | visszatartott ítélet; megoldatlan bizonyíték-QA publikált tételen; nyelvi QA; „analyst review required” | csak a nyelvi / tanácsadó QA | megvalósítva; annyira jó, amennyire a generátor QA-mezői |
| G3 | confidence / horizont / lifecycle-szó / lineage eltérés a kimenetek között | soha | megvalósítva; **a HU-szint azonossága csak az S2 közös rekorddal lesz teljes** |
| G4 | ítélet forrás / esemény nélkül; esemény cikk nélkül; hivatkozás nélküli szám a bottom line-ban | soha | megvalósítva (a szám-szabály heurisztika) |
| G5 (tartalom) | generátorhiba, üres kötelező rész, csonkított (ellipszises) szöveg | indokkal | megvalósítva |
| **G5R (renderelés)** | a rögzített A4 oldalak (1–4) tartalma kilóg-e (függőleges ÉS vízszintes) | túlcsordulás: **soha**; hiányzó mérés: csak dokumentált kézi PDF-ellenőrzéssel | **új**; böngészőben tesztelve a valódi W47-en |
| G6 | támogató esemény döntése / tartalma a generálás UTÁN változott → újragenerálás | soha | megvalósítva |

**G5R működése.** A szerkesztő előnézete ugyanaz a DOM, amit a PDF nyomtat. A szerkesztő minden rögzített oldalt megmér, és a jóváhagyással / kiadással elküldi a mérést (`render`: revízió, mért oldalak száma, túlcsorduló oldalak). A szerver ellenőrzi: van-e mérés, ehhez a revízióhoz tartozik-e, van-e túlcsordulás. A gomb is tiltva van túlcsordulásnál, de a döntést a szerver hozza.
Valódi W47 (elemzői vázlat nélkül): **p.3 22 px-szel kilóg**, a PDF oldalszáma mégis változatlan (5) — a többlet **le van vágva**, nem kerül új oldalra; ezért egy oldalszám- vagy szövegellenőrzés nem látja. A szerkesztő pontosan a p.3-at jelzi, a jóváhagyás 409, nem felülbírálható G5R-rel. (INFERRED: a W47 R-1 levágott táblázata ugyanez a mechanizmus.)
**Korlát:** a mérést a hitelesített felülvizsgáló böngészője végzi; hamisítás ellen nem véd. A független, szerveroldali renderteszt az S6. A Word-export tördelését a G5R nem méri.

Felülbírálás: legalább 20 karakteres indok, hitelesített felülbíráló, időpont; az audit naplóba és a kiadási rekordba kerül (a kiadási rekord a mérést is tartalmazza).

## 5. Preview / Production izoláció

| Út | Védelem | Igazolás |
|---|---|---|
| Vercel Preview / Development | `authenticate()`: ha `VERCEL_ENV` létezik és ≠ `production`, minden nem-GET kérés 503 — érvényes tokennel és service kulccsal is, adatbázishívás nélkül; nincs kikapcsoló | unit teszt (middleware + mindkét route, 0 adatbázishívás); élesben: `check_live_s1.py --preview <url>` token nélkül |
| GitHub Actions kézi futtatás más ágon (a repository secretek minden ágon elérhetők) | `supabase_client`: Actionsből csak `master` ágról (tag nem) írhat; más ágról minden írás a kérés ELŐTT megtagadva | `test_branch_guard.py` |
| Preview env változók | **nem ellenőrizhető innen** (Vercel-bejelentkezés kell) | kézi lépés: a Preview scope-ban ne legyen `SUPABASE_SERVICE_ROLE_KEY`, `AT_REVIEWERS`, `AT_SESSION_SECRET`; a „System Environment Variables” legyen bekapcsolva |

A kódvédelem egy módosított ágban kikerülhető; a tartós megoldás a GitHub Environments (secretek egy `production` környezetben, `master` ágszabállyal) — beállításváltozás, külön jóváhagyással.

## 6. Tesztek (2026-11-22, izolált környezet; élő adatbázison semmi nem futott)

| Teszt | Eredmény |
|---|---|
| `test_s1_fleet_functions.py` — PostgreSQL 16, Supabase-szerepek + default privilégiumok: P (jogosultságok), H (régi apply), E, Q, D, V, T (atomitás), R, C, L, W | PASS (0 hiba) |
| `test_preflight_sql.py` — az éles preflight lekérdezés: tiszta séma + beültetett hibák, csak olvas | PASS |
| `test_branch_guard.py` | PASS |
| `test_rh_migrations.py`, `test_migrations.py` | PASS |
| `test_s1_orbat_trust.py`, `test_ac_match`, `test_ac_programmes`, `test_backup`, `test_command_brief`, `test_programme_write`, `test_report_integration`, `test_usage_tracker` | PASS |
| web `run_all.sh`: auth (izolációval), write-guard, fleet-apply (H-szakasz, 71 valódi S0b esemény), release-gate (G5R egység + API), draft, böngésző E2E (jóváhagyás + kiadás méréssel), render-fit, PDF/Word paritás, Word-sablon | PASS |
| `run_render_w47.sh` — valódi W47, böngésző | PASS (p.3 túlcsordulás észlelve, jóváhagyás elutasítva) |

## 7. Ismert korlátok

- Változat-szintű flottasor nincs: S1 ilyenkor elutasít, nem összevon (S4).
- A 103 karanténos pár C2-korrekcióig nem kaphat apply-t (szándékos).
- G5R mérése kliensoldali (lásd 4.); Word-export nem mérve.
- G3 HU-szint: S2.
- Az éles jogosultságok és a Vercel Preview változók ténylegesen csak a preflight / kézi ellenőrzés után ismertek.

## 8. Élesítési terv — `docs/S1_DEPLOYMENT.md`


## Kapu s1-3 (HF-03, 2026-12-30) — a W53 kiadás tanulságai

A W53-at a kapu 13 megállapítással tiltotta; ezek nagy részét a szerkesztőben nem lehetett megszüntetni. Változás:

| Szabály | Eddig | Mostantól |
|---|---|---|
| G6, jóváhagyás a generálás után | tiltott („regenerate”), így a függő esemény zsákutca volt (függő → G1, jóváhagyott → G6) | nem változásnak számít; a szöveg ugyanaz |
| G6, elutasítás vagy tartalmi módosítás | tilt, nem felülbírálható | változatlan |
| Hatásidő-ellentmondás | a régi megállapítás akkor is tiltott, ha a rekord már egyezett | a jelenlegi rekordot nézi |
| Forrásban nem szereplő típusjel | nem volt felülbírálható | ha már sehol nincs a szövegben: megszűnik; ha benne van: elemzői indoklással zárható |
| „analyst review required” szövegezési megállapítás | nem volt felülbírálható | elemzői indoklással zárható (ez maga a review) |
| Tagsági / szövetségi tényhiba, visszatartott ítélet, adatellentmondás, hiányzó forrás, túlcsordulás | nem felülbírálható | változatlan |
| Indoklás | bármilyen 20 karakter | mondat; hozzáférési kulcsnak látszó szöveget nem tárol |

Minden megállapítás mellett ott áll a következő lépés (`fixFor`). Újragenerálás: GitHub → Actions → weekly digest → Run workflow, indoklással. A még ki nem adott draft régi szövegre írt módosításai ilyenkor a naplóba kerülnek, nem maradnak „stale” állapotban.
