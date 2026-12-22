# Aircraft Tracker — modellhívások leltára és költség-elszámolás (RH-06)

Minden Anthropic API-hívás egy könyvelési sort kap a futásnaplóban (`pipeline_runs.details.usage`, `schema: usage_v2`). A leltárt a `scripts/test_usage_tracker.py` G szakasza a kódból ellenőrzi: új hívási hely, mérés nélküli kliens vagy mérést megkerülő API-út elbuktatja a tesztet.

## Hívási utak

| Script / függvény | API | Modell | Cél (`purpose`) | Termék | Retry | Futásnapló (`script_name`) | Workflow |
|---|---|---|---|---|---|---|---|
| `process_articles.py` · `cheap_relevance_gate()` | `messages.create` | `claude-haiku-4-5-20251001` | `gate` | napi feldolgozás | nincs (hiba → a cikk átmegy) | `ac_process_articles` | `aircraft_sync.yml`, `weekly_digest.yml` |
| `process_articles.py` · `call_claude()` | `messages.create` | `claude-sonnet-4-6` | `extract` | napi feldolgozás | 3 kísérlet, átmeneti hibára | `ac_process_articles` | ugyanott |
| `employment_extract.py` · `call()` (a `process_articles.py` hívja) | `messages.create` | `claude-sonnet-4-6` | `employment` | napi feldolgozás: dokumentált alkalmazás, napi háborús számok; futásonként legfeljebb 25 hívás (`AC_EMPLOYMENT_LIMIT`) | nincs (hiba → számolva, a flottafeldolgozás megy tovább) | `ac_process_articles` | ugyanott |
| `ac_intel.py` · `build_developments()` → `_call()` | `messages.stream` | `claude-sonnet-4-6` (`AC_ASSESSMENT_MODEL`) | `weekly_developments` | heti jelentés | 3 kísérlet, `max_tokens` esetén duplázott kerettel | `ac_weekly_report` | `weekly_digest.yml` |
| `ac_intel.py` · ítéletek → `_call()` | `messages.stream` | ua. | `weekly_key_judgements` | heti jelentés | ua. | `ac_weekly_report` | `weekly_digest.yml` |
| `ac_intel.py` · QA-átírás → `_call()` | `messages.stream` | ua. | `weekly_rewrite` | heti jelentés | ua. | `ac_weekly_report` | `weekly_digest.yml` |
| `ac_intel.py` · bottom line → `_call()` | `messages.stream` | ua. | `weekly_bottom_line` | heti jelentés | ua. | `ac_weekly_report` | `weekly_digest.yml` |
| `ac_command_brief.py` · `synthesize()` → `ac_intel._call()` | `messages.stream` | ua. | `command_brief_synthesis` | Command Brief | ua. | `ac_weekly_report` (heti futás), `ac_backfill_command_brief` (kézi, `--synthesis --write`) | `weekly_digest.yml` / kézi |
| `validate_relevance_gate.py` (a `gate` függvényt hívja) | `messages.create` | `claude-haiku-4-5-20251001` | `gate` | validáció | nincs | `ac_validate_relevance_gate` | `source_policy.yml` |

A heti futásban a heti jelentés és a Command Brief ugyanabban a futásban hív modellt; a költségük a cél szerint válik szét (`usd_by_product.weekly_report` és `usd_by_product.command_brief`).

## Modellt nem hívó részek (ellenőrizve)

| Rész | Megjegyzés |
|---|---|
| `generate_digest.py` (Telegram) | sablonból épít, modell nélkül; az AI-költség sora a futásnaplóból jön |
| `collect_rss.py`, `triage_events.py`, `ac_articles.py`, `ops_status.py`, `cost_report.py` | modell nélkül |
| `backup_export.py`, `restore_check.py` | modell nélkül |
| `web/` (Next.js) | nincs Anthropic-hívás |
| Batch API (`messages.batches`) | nem használt; használata a teszten elbukik |

## Mit rögzít egy könyvelési sor

`at` (UTC idő), `run` (workflow, run id, kísérlet, job, commit, script), `model`, `method` (`create` / `stream`), `purpose`, `group` és `attempt` (melyik logikai hívás hányadik kísérlete), `status`, `stop_reason`, `input`, `output`, `cache_write`, `cache_read`, `usd` (számított), `duration_ms`, `http_attempts` és `http_statuses` (az SDK saját újrapróbálkozásai), `error` (hibaosztály).

| `status` | Jelentés | Tokenek |
|---|---|---|
| `ok` | válasz érkezett | a válasz `usage` mezője |
| `error` | kivétel, válasz nélkül | 0 (nem számlázott) |
| `error_partial` | a stream megszakadt | a pillanatkép addigi tokenjei |
| `incomplete` | a hívó lezárás nélkül lépett ki a streamből | a pillanatkép tokenjei |
| `ok_no_usage` | válasz jött, de a token-adat nem olvasható | nem ismert — `unrecorded_calls` számolja, és figyelmeztet |

## Retry és kettős könyvelés

Minden ténylegesen elküldött és megválaszolt API-hívás pontosan egy sor. Egy újrapróbált logikai hívás kísérletei ugyanazt a `group` azonosítót kapják növekvő `attempt` értékkel; ami pénzbe került (például egy `max_tokens` miatt eldobott válasz), az mind számolódik. A válasz nélküli hiba 0 tokennel szerepel. Az SDK saját újrapróbálkozásai (429, 5xx, kapcsolati hiba) hibaválaszok, ezek nem számlázottak; a sorban a `http_attempts` / `http_statuses` mutatja őket.

## Költség

Ár: `config/model_prices.json` (USD / millió token; a cache-írás az 5 perces ár). Ismeretlen modellre nincs kitalált ár: a sor `usd = null`, és a riport jelzi.

```
python scripts/cost_report.py --days 30
python scripts/cost_report.py --since 2026-11-18 --until 2026-11-18 --console-usd <a Console összege>
```

A riport napra, hétre, hónapra, termékre, célra és modellre bont. Az RH-06 előtti futások közül a napi feldolgozásé futásonkénti összegként szerepel (`usage_v1`); a heti jelentés RH-06 előtti futásai **mérés nélküliek**, ezeket a riport külön listázza (költségük ismeretlen, nem nulla).

**Egyeztetés az Anthropic Console-lal.** Ugyanarra az UTC-időszakra add meg a Console összegét (`--console-usd`). 2%-on belül: összeegyeztethető. 2% felett nem hiba, hanem vizsgálat: a `data/cost_reconciliation_<időszak>.md` jelentés felsorolja és számszerűsíti a lehetséges okokat (mérés nélküli futások, napi határok és időzóna, cache-írás ára, kerekítés, ugyanazon kulcs más projektben vagy kézi futásban, ártábla dátuma).

## Ismert korlát

A HTTP-szintű kísérletszám csak a `usage.client()` által épített kliensnél látszik (minden jelenlegi hívási hely ilyen). Egy hálózati időtúllépés után, ha a szerver a kérést már feldolgozta, az SDK újraküldheti; az ilyen eset a Console-ban számlázva lehet, nálunk pedig csak egy `http_attempts > 1` sor jelzi. Ez az egyeztetési riport egyik vizsgálandó oka.
