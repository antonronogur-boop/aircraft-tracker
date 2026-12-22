# W48 — kézi kiadási ellenőrzőlista (az S1 nincs élesítve)

A Command Brief **csak akkor** RELEASED, ha minden pont ellenőrzötten teljesül. **Bármely kritikus pont „nem” vagy „nem ellenőrizhető” → a kiadás visszatartva**; javítás vagy újragenerálás. Minden pont kritikus.

Segítség (csak olvas): a generálás után `python _update_bundles\diag\diag_readonly.py`; az exportra az S1 kaput (G1–G6) helyben, élő adatbázis nélkül lefuttatom, és tételes listát adok. Ez segédlet — a döntés ezen a listán alapul.

| # | Ellenőrzés | Hogyan | Rendben? |
|---|---|---|---|
| 1 | **Események:** a brief és a riport minden felhasznált eseménye **jóváhagyott** | Review-sor üres a szerdai generálás előtt; a KJ / D hivatkozások eseményei `approved` | ☐ |
| 2 | **Nincs döntés a generálás után** | Egyik felhasznált esemény sem lett a generálás után elutasítva, jóváhagyva vagy módosítva; ha igen → újragenerálás | ☐ |
| 3 | **QA-eredmények** | Az „Automated analytical QA” listában nincs „withheld judgement reappears”, és nincs „unresolved after rewrite” a brief-ben szereplő tételen | ☐ |
| 4 | **Confidence** következetes | Ugyanaz a tétel (KJ és a hozzá tartozó D) mindenhol ugyanazzal a confidence-szel; a „N lineages” címke egyezik az „across N independent source chain(s)” szöveggel | ☐ |
| 5 | **Lifecycle** következetes | „contracts / contract for / signed” csak `Contract signed` stádiumú tételnél (cím, brief, bottom line); a stádium a riportban és a brief-ben azonos | ☐ |
| 6 | **ORBAT-számok** | Az S0b-lista 147 régi apply-sora ellenőrizetlen; különösen ukrán Gripen „Active 32”, USA T-7A „Active 26”, lengyel AH-64 „Active 96” nem szerepelhet tényként. Ha a riport ORBAT-deltája ilyet mutat: „ellenőrizetlen” jelölés vagy elhagyás | ☐ |
| 7 | **Riport ↔ Command Brief összhang** | Számok, stádium, horizont, HU-szint, forrás-ID-k azonosak | ☐ |
| 8 | **Végleges Command Brief (PDF)** | A szerkesztőben egyik oldalon sincs „does not fit the fixed A4 page” figyelmeztetés; a PDF minden oldala teljes; a p.3 táblázat **utolsó sora** és jobb széle látható (a W47-en a többlet csendben levágódott, az oldalszám nem változott); a 7–30 napos outlookban nincs 30 napon túli tétel | ☐ |

Kitöltötte: ______________________ Dátum: __________ Kiadás: R-____ (vagy: VISSZATARTVA, ok: ____________)
