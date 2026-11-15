# Aircraft Tracker — mentés és helyreállítás (RH-06)

**Elv:** a GitHubra kizárólag titkosított mentés kerül. A mentés az éles adatbázist csak olvassa; a visszaállítási próba soha nem ír az éles adatbázisba.

## Mi készül, mikor

| | |
|---|---|
| Workflow | `.github/workflows/backup.yml` — kedd 22:17 UTC (a szerdai heti jelentés előtt) és kézi indítással |
| Tartalom | minden `ac_` tábla és a `pipeline_runs` saját (`ac_`) sorai; az oszlopokat és kulcsokat a PostgREST sémaleírásból olvassa (ehhez a service-role kulcs kell) |
| Formátum | `.atbk`: `ATBK1` fejléc + AES-256-GCM titkosított, gzip-pel tömörített kanonikus JSON; a kulcs scrypt-tel származik a jelszóból; a fejléc is hitelesített |
| Tárolás | GitHub Actions artifact, 90 nap, tömörítés nélkül (a fájl maga titkosított) |
| Ellenőrzés | minden mentés után visszaállítási próba egy eldobható PostgreSQL-ben, ugyanabban a futásban |

## Biztonsági szabályok és hogyan teljesülnek

| Szabály | Megvalósítás |
|---|---|
| Plaintext soha nem kerül artifactba | Az export a memóriában titkosít, csak a titkosított fájl íródik lemezre. Feltöltés előtt egy őr-lépés (`backup_export.py check`) ellenőrzi, hogy a fájl titkosított, hitelesíthető, és nincs benne olvasható adatjel. Ha bármelyik lépés hibázik, a feltöltés nem fut le. |
| Plaintext nem kerül CI-logba | A szkriptek csak táblanevet, sorszámot és lenyomat-előtagot írnak ki. A visszaállítás az adatot stdin-en adja a psql-nek, és a hibaüzenetekből eltávolítja az értékeket (`scripts/test_backup.py` F szakasza ellenőrzi megjelölt értékekkel). |
| A jelszó soha nincs kiírva | Csak a `BACKUP_PASSPHRASE` környezeti változóból jön, soha nem parancssori argumentum; a hibaüzenetek nem tartalmazzák. A GitHub a titkot a logban is maszkolja. |
| Erős, hitelesített titkosítás | AES-256-GCM (`cryptography` könyvtár); egy bájt módosítása, a fejléc módosítása vagy rossz jelszó elutasítást ad. |
| Gyenge jelszó elutasítva | Legalább 64 hexadecimális karakter (32 véletlen bájt); a nem véletlenszerű minták is elutasítva. Gyenge jelszóval az export semmit nem olvas és semmit nem ír. |
| Nincs ideiglenes plaintext fájl | Az exporthoz nem kell ideiglenes fájl; a futás végén a titkosított helyi másolat is törlődik. A visszaállított adat csak az eldobható PostgreSQL konténerben létezik, amely a futás végén megszűnik. |
| Minimális jogosultság | `permissions: {}`, a jobnak csak `contents: read`; a checkout nem tart meg hitelesítő adatot. |
| PR és fork nem fér hozzá | Nincs `pull_request` trigger (csak ütemezett és kézi), és a job csak az eredeti repóban fut. |
| A próba soha nem ír élesbe | A cél csak `127.0.0.1` / `localhost` / `::1` / Unix-socket lehet, és üres adatbázisnak kell lennie; minden más esetben a próba indulás előtt leáll. |

## Beállítás (egyszer)

1. **Jelszó generálása** (PowerShell; a jelszót ne másold chatbe):
   ```powershell
   $b = New-Object byte[] 32; [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
   $backupPass = -join ($b | ForEach-Object { $_.ToString('x2') })
   $backupPass | Set-Clipboard
   ```
2. **Jelszókezelőbe mentés** (például „Aircraft Tracker backup passphrase”). Nélküle a mentések visszafejthetetlenek; elvesztése esetén a régi mentések elvesznek, újat kell generálni.
3. **GitHub-titok:** a repó oldalán Settings → Secrets and variables → Actions → **New repository secret** → Name: `BACKUP_PASSPHRASE`, Secret: Ctrl+V → **Add secret**.
4. Vágólap törlése: `Set-Clipboard -Value " "`.
5. **Első futtatás:** Actions → *aircraft-tracker-backup* → **Run workflow**.

## Mit bizonyít a visszaállítási próba (`scripts/restore_check.py`)

1. A mentés hiteles, és megegyezik önmagával (manifest-lenyomat, táblánkénti kulcs- és tartalomlenyomat).
2. A repó migrációi lefutnak egy üres, eldobható PostgreSQL-en.
3. **Sémaeltérés:** ha az éles adatbázisban van olyan oszlop, amelyet a migrációk nem hoznak létre, és adat van benne, az **HIBA**, mert visszaállításkor adat veszne el. Adat nélkül vagy fordított irányban figyelmeztetés.
4. Visszatöltés minden táblába, egy tranzakcióban.
5. Táblák, oszlopok, elsődleges kulcsok megléte.
6. Sorok száma = manifest.
7. Kulcs- és tartalomlenyomat soronként = manifest.
8. Kritikus rekordok: minden heti jelentés, a legnagyobb eseményazonosító, a migrációs napló.
9. **A W46 jelentés egyetlen sorának helyreállítása:** a sort az eldobható adatbázisban szándékosan elrontja, majd ugyanazzal az SQL-lel állítja vissza, amelyet élesben is használnánk, és ellenőrzi, hogy ismét bájtra egyezik.

## Helyreállítás élesben (kézi, ellenőrzött)

Helyi gépen egyszer: `pip install cryptography`. A jelszó a jelszókezelőből:

```powershell
cd C:\Users\bdatA\Claude\Projects\Aircraft_Tracker
$env:BACKUP_PASSPHRASE = Read-Host "backup passphrase"
```

| Feladat | Parancs |
|---|---|
| Letöltött mentés ellenőrzése | `python scripts\backup_export.py check --in C:\Users\bdatA\Downloads\aircraft-tracker-backup-<run>.atbk` |
| Egyetlen sor (pl. a W46 jelentés) visszaállítása | `python scripts\backup_export.py emit-row-sql --in <fájl.atbk> --table ac_reports --key 2026-W46 --out C:\Users\bdatA\restore_W46.sql` → a fájlt nézd át, majd a Supabase SQL Editorban futtasd |
| Teljes tartalom kibontása (csak végső esetben) | `python scripts\backup_export.py decrypt --in <fájl.atbk> --out-dir C:\Users\bdatA\AircraftTracker_restore` — **plaintext**, a munka után töröld |

Utána: `Remove-Item Env:BACKUP_PASSPHRASE`.

A szkriptek a repó mappájába nem írnak plaintextet (a repó nyilvános); ezt kódszinten tiltják.

## Kézi mentés kockázatos lépések előtt

Production adatot módosító lépés (RH-04, RH-07) előtt indíts egy mentést az Actions oldalon (**Run workflow**), és várd meg a zöld eredményt.

## Ismert korlátok

- A mentés nem tranzakciós pillanatkép: táblánként olvas. Ha közben fut a pipeline, a manifest jelzi (`count_before` ≠ `count_after`). Az ütemezés ezért a napi futásoktól távoli időpontra esik.
- A `pipeline_runs` közös tábla; a mentés csak az `ac_` sorait tartalmazza, és a visszaállítási próba a szerkezetét a mentés oszloplistájából építi fel.
- A GitHub artifact 90 nap után törlődik. Hosszabb megőrzéshez a fájlt töltsd le és tárold külön.
