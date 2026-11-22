# RH S1 — Kiadási kapu (G1–G6) és ORBAT-írásvédelem

Állapot: **kód kész, helyben tesztelve; NINCS élesítve.** Élesítés csak külön jóváhagyással, az alábbi 7. pont szerint.
Előzmény: S0 / S0b audit (2026-11-21/22) — `ops/W47_quality_audit_2026-11-21.md` a projektben.

## 1. Mit old meg

| S0b / W47 hiba | S1 védelem |
|---|---|
| Várt szállítás aktív állományként (ukrán Gripen 32) | `P-E06` jövőbeli dátum; `P-T02` nincs teljesült átadásra utaló kijelentés; adatbázis: `S1-E06` |
| Első repülés / gyártási mérföldkő szállításként (kanadai F-35 88, Hürjet, H-47ER) | `P-E07` lifecycle, `P-T03` mérföldkő-nyelv; adatbázis: `S1-E07` |
| Tervezett beszerzés szállításként (USA T-7A 23) | `P-E07`; adatbázis: `S1-E07` |
| Régi szerződés újraközlése új rendelésként (indiai Rafale, német CH-47, olasz F-35) | `P-T04` (120 napnál régebbi szerződés) |
| Terv / LOI / roadmap rendelésként (ukrán Rafale, Gripen–Meteor LOI) | `P-T05` |
| Tervezett kivonás végrehajtottként (USA F-22, RAF Chinook) | `P-T06`; adatbázis: `S1-Q02` (nincs csendes 0-s alsó korlát) |
| Halmozott veszteség többszöri levonása (USA MQ-9) | `P-T07` |
| Ugyanaz az esemény többször (kanadai F-35 átvétel 3×, román H225M 3×) | adatbázis: `S1-D01` esemény, `S1-D02` azonos tény 45 napon belül, `S1-D03` azonos forrásnyilatkozat, `S1-D04` azonos cikk |
| Változatok összeolvadása (Gripen C/D vs E/F) | `P-V02` kétértelmű; adatbázis: `S1-V01` |
| Szállítás rendelés nélkül / állomány 0 alá | `S1-Q01`, `S1-Q02` |
| Kumulatív állapot („nyolc gép augusztusra”) és késve jelentett régi szállítás | `P-T09`, `P-T08` (90 nap) |
| Jóváhagyás egyben az ORBAT módosítása | **Approve és Apply külön.** Az `approve` soha nem ír flottát; az `approve_apply` megszűnt (400) |
| Előzmény nélküli felülírás | `ac_fleet_applications`: előtte / utána érték, esemény, bizonyíték, döntés, felhasználó, idő; tranzakciós; visszavonható |
| Elutasított / függő eseményre épülő kiadott brief (W47 KJ-02, #1178) | `G1`, `G6` — nem felülbírálható |
| Ellentmondó confidence / lifecycle / lineage (ARRW, A330 MRTT, Gripen) | `G3` — nem felülbírálható |
| Visszatartott ítélet a bottom line-ban (KJ-04) | `G2` — nem felülbírálható |
| Ellenőrizetlen ORBAT-szám tényként | `ac_orbat_trust.py`: minden szám címkét kap (`unverified` / `est.`), ha nem ellenőrzött vagy naplózott |

## 2. Komponensek

| Réteg | Fájl | Szerep |
|---|---|---|
| Adatbázis | `supabase/add_rh_s1_fleet_applications.sql` | `ac_fleet_applications` (csak hozzáfűzhető napló), `ac_fleet_apply_event()`, `ac_fleet_revert()`, `ac_fleet_correct()` — mind egy tranzakció; csak `service_role` hívhatja |
| Adatbázis | `supabase/add_rh_s1_fleet_write_lock.sql` | közvetlen INSERT/UPDATE/DELETE visszavonása `ac_fleets`-en (anon, authenticated, service_role) — **külön, később** élesítendő |
| Web | `web/src/lib/fleetApply.ts` | determinisztikus apply-policy (`P-xxx` kódok) |
| Web | `web/src/app/api/admin/review/route.ts` | `approve`, `reject`, `apply_check`, `apply`, `revert_apply`; `AT_FLEET_APPLY_ENABLED` kapcsoló |
| Web | `web/src/app/admin/orbat/page.tsx` | ORBAT apply felület: ellenőrzés, apply, változásnapló, visszavonás |
| Web | `web/src/lib/releaseGate.ts`, `web/src/lib/gateServer.ts` | G1–G6 kapu; az események AKTUÁLIS állapota (anon kulccsal olvasva) |
| Web | `web/src/lib/briefDraft.ts`, draft API, `BriefEditor.tsx` | APPROVED / RELEASE csak nyitott blokkoló találat nélkül; dokumentált felülbírálás; a kiadási rekord tartalmazza a kapu eredményét |
| Pipeline | `scripts/ac_orbat_trust.py`, `scripts/generate_weekly_report.py` | ORBAT-számok bizalmi szintje a riportban |
| Web | `web/src/components/WeeklyReportView.tsx` | `unverified` / `est.` jelölés az ORBAT-táblában |

## 3. Kiadási kapu

| Kód | Mit vizsgál | Felülbírálható? |
|---|---|---|
| G1 | minden, a brief által használt esemény MOST `approved`; az állapot nem olvasható → zárva | soha |
| G2 | visszatartott ítélet a brief-ben; megoldatlan bizonyíték-QA egy publikált tételen; nyelvi QA; a generátor „analyst review required” jelzése | csak a nyelvi / tanácsadó QA, indokkal |
| G3 | ugyanaz a rekord eltérő confidence / horizont / lifecycle („contract” szó kontraktus alatti stádiumnál) / lineage-szám a kimenetekben | soha |
| G4 | primer ítélet forrás vagy esemény nélkül; esemény cikk nélkül; számot állító, hivatkozás nélküli bottom-line mondat | soha |
| G5 | generátorhiba, üres kötelező rész, csonkított (ellipszises) publikált szöveg | indokkal |
| G6 | egy támogató esemény döntése / tartalma a generálás UTÁN változott → újragenerálás | soha |

Felülbírálás: legalább 20 karakteres indok, hitelesített felülbíráló, időpont; az audit naplóba és a kiadási rekordba kerül. Ha egy nem felülbírálható találat egy elhagyható tételhez tartozik, a tétel elrejtése (szerkesztő) a jogszerű út — az elrejtett tétel kikerül a vizsgált, publikált nézetből.

## 4. ORBAT bizalmi szintek

`verified` (augusztusi forrás-ellenőrzés, azóta változatlan) és `logged` (S1 naplón át) → tényként mutatható. `estimate` (júliusi becslés) és `unverified` (S1 előtti apply, ismeretlen eredet, ellenőrzés óta változott) → címkével.

## 5. Tesztek (2026-11-22, helyben)

| Teszt | Eredmény |
|---|---|
| `scripts/test_s1_fleet_functions.py` — valódi PostgreSQL 16: invariánsok, duplikátumok, változatok, mennyiségek, atomitás (hiba a második soron → semmi sem marad), visszavonás, korrekció, napló-megváltoztathatatlanság, írászár | PASS |
| `scripts/test_rh_migrations.py`, `test_migrations.py` — additív, idempotens, frissen és meglévő adaton | PASS |
| `scripts/test_s1_orbat_trust.py` | PASS |
| `web/e2e/fleet-apply.unit.cjs` — 47 valódi S0b esemény + szintetikus esetek + API | PASS |
| `web/e2e/release-gate.unit.cjs` — a valódi W47 hét + override-szabályok + draft API | PASS |
| Teljes korábbi készlet: `test_ac_match`, `test_ac_programmes`, `test_backup`, `test_command_brief`, `test_programme_write`, `test_report_integration`, `test_usage_tracker`, web `run_all.sh` (auth, write-guard, draft, böngésző E2E, PDF/Word paritás, Word-sablon) | PASS |

## 6. Ismert korlátok

- Változat-szintű flottasor nincs (az `ac_fleets` egyedi kulcsa ország + típus + státusz): S1 ilyenkor **elutasít**, nem összevon. Változat-szintű sorok: S4.
- A W46 R-1 és W47 R-1 a kapuval nem lett volna kiadható; archiválva maradnak.
- G6 szigorú: ha a heti generálás után döntenek el támogató eseményt, a brief csak újragenerálás után adható ki. A sor kiürítése a szerdai generálás előtt elkerüli ezt.
- A pixel-szintű tördelési hiba (W47 p.3 táblázat) szerveroldalon nem mérhető; ez az S6 Playwright illeszkedési teszt.
- A HU-relevancia azonossága a kimenetek között (G3) az S2 közös rekorddal lesz teljes.

## 7. Élesítési terv — lásd `docs/S1_DEPLOYMENT.md`
