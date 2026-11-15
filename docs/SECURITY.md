# Aircraft Tracker — írási utak védelme (RH-01)

**Elv: fail closed.** Névtelen vagy hibásan hitelesített kérés semmit nem írhat. Ha a hitelesítés nincs beállítva, a rendszer tilt (503), nem enged.

Olvasni továbbra is bárki tud: a nyilvános oldalak és a csak olvasó API-k nem változtak.

## Hogyan működik

| Réteg | Mit tesz | Fájl |
|---|---|---|
| Middleware | Minden nem GET `/api` kérést, minden `/api/admin` kérést, a review-sort és a brief-szerkesztő oldalakat hitelesítéshez köti. Egy később hozzáadott írási végpont is védett, ha senki nem gondol rá. | `web/src/middleware.ts` |
| Őr a kezelőben | Minden írási kezelő első utasítása az `authenticate()`. Ebből jön a reviewer neve is. | `web/src/lib/auth.ts` |
| Munkamenet | Bejelentkezés reviewer-tokennel; a szerver HttpOnly, Secure, SameSite=Strict sütit ad, 12 órára. A token nem marad a böngészőben. | `web/src/app/api/auth/*`, `web/src/app/login` |
| Azonosság | A draft audit naplója és az `ac_events.reviewed_by` a **hitelesített** nevet kapja; a kérésben küldött név nem számít. | a két írási route |

Automatizált hívás (füstteszt) a tokent `Authorization: Bearer <token>` fejlécben küldi.

## Beállítás (Vercel → projekt → Environment Variables, Type: Secret, Environment: Production)

| Változó | Érték |
|---|---|
| `AT_SESSION_SECRET` | 64 hexadecimális karakter (32 véletlen bájt). A munkamenet-aláírás kulcsa. |
| `AT_REVIEWERS` | JSON: `{"<reviewer neve>":"<a token SHA-256 lenyomata>"}`. Több reviewer vesszővel. A szerver csak a lenyomatot ismeri. |

Változtatás után **Redeploy** kell: a Vercel a változókat csak új telepítésre alkalmazza.

**Migráció:** az események jóváhagyásához előbb futtasd le a `supabase/add_rh_review_audit.sql` fájlt (Supabase → SQL Editor). A döntés és a naplója egyetlen írás: amíg a `reviewed_by` / `reviewed_at` oszlop hiányzik, a review-végpont nem tárol döntést (503), és ezt ki is írja. A brief-szerkesztő és minden olvasó oldal a migráció nélkül is működik.

### Értékek előállítása (PowerShell — a tokent ne másold chatbe, jelszókezelőbe tedd)

```powershell
function New-Hex32 { $b = New-Object byte[] 32; [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b); -join ($b | ForEach-Object { $_.ToString('x2') }) }
function Get-Sha256Hex($text) { $h = [System.Security.Cryptography.SHA256]::Create().ComputeHash([Text.Encoding]::UTF8.GetBytes($text)); -join ($h | ForEach-Object { $_.ToString('x2') }) }

$sessionSecret = New-Hex32          # -> AT_SESSION_SECRET
$token         = New-Hex32          # -> a TE reviewer-tokened (jelszókezelő)
$reviewers     = '{"Anton":"' + (Get-Sha256Hex $token) + '"}'   # -> AT_REVIEWERS

$sessionSecret | Set-Clipboard      # illeszd be a Vercelbe, majd:
$reviewers     | Set-Clipboard      # illeszd be a Vercelbe, majd:
$token         | Set-Clipboard      # illeszd be a jelszókezelőbe
```

Második reviewer (pl. külön jóváhagyó): új token, és az `AT_REVIEWERS` JSON bővítése: `{"Anton":"…","Duty Officer":"…"}`.

## Napi használat

1. `/login` → reviewer-token → **Sign in**. (A `/admin/review` és a szerkesztő oldal ide irányít, ha nincs munkamenet.)
2. A szerkesztő fejléce mutatja: *Signed in as …*. Ez a név kerül minden audit-bejegyzésbe.
3. A munkamenet 12 óra után lejár; a `/login` oldalon van **Sign out**.

## Visszavonás és csere

| Mit | Hogyan |
|---|---|
| Egy reviewer kizárása | Töröld a nevét az `AT_REVIEWERS`-ből, Redeploy. A még élő munkamenete azonnal érvénytelen. |
| Token cseréje | Új token, új lenyomat az `AT_REVIEWERS`-ben, Redeploy. |
| Minden munkamenet érvénytelenítése | Új `AT_SESSION_SECRET`, Redeploy. |
| Minden írás azonnali leállítása | Töröld az `AT_REVIEWERS`-t (vagy a `SUPABASE_SERVICE_ROLE_KEY`-t) a Production környezetből, Redeploy. Az olvasás működik tovább. |

## Ellenőrzés

| Teszt | Parancs | Mit bizonyít |
|---|---|---|
| Őr egységteszt | `node web/e2e/auth.unit.cjs` | fail closed, token, munkamenet, lejárat, visszavonás, eredetellenőrzés, middleware |
| Végpontleltár | `node web/e2e/write-guard.unit.cjs` | minden írási kezelő elutasít hitelesítés nélkül, és közben az adatbázist nem éri el; új, védtelen végpont elbuktatja |
| Teljes helyi futás | `bash web/e2e/run_all.sh` (`next build` után) | böngészős folyamat bejelentkezéssel, névtelen írás 401, PDF/Word |
| Éles füstteszt | `python scripts/check_live_auth.py` | élesben: nyilvános olvasás működik, minden írás 401, oldalak a `/login`-ra irányítanak; **semmit nem ír** |
| Éles füstteszt tokennel | `$env:AT_TOKEN = Get-Clipboard; python scripts/check_live_auth.py; Remove-Item Env:AT_TOKEN` | a valódi token hitelesít (üres kérés → 400) |
| Migráció | `python scripts/test_rh_migrations.py` | additív, idempotens, a meglévő sorok változatlanok, az `ac_` táblákon nincs írási szabály |

## Amit ez a lépés nem old meg

- Az adatok az anon kulccsal a Supabase-ből továbbra is **olvashatók** (ez szándékos: a nyilvános felület ezt használja). Az olvasás zárása külön döntés.
- A `SUPABASE_SERVICE_ROLE_KEY` a GitHub Actions titkai között is él: a napi és heti futások ezzel írnak. Ezek nem érhetők el kívülről.
- A régi `BRIEF_EDITOR_TOKEN` változó megszűnt; az RH-01 élesítése után törölhető a Vercelből.
