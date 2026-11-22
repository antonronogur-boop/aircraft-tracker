# W48 — kézi kiadási ellenőrzőlista (ha az S1 még nincs élesítve)

A Command Brief **csak akkor** hagyható jóvá és adható ki, ha minden pont teljesül. Bármelyik „nem” → nincs kiadás; javítás vagy újragenerálás.

Segítség: a generálás után futtasd a csak olvasó exportot (`python _update_bundles\diag\diag_readonly.py`), és a S1 kapu ugyanazt az ellenőrzést lefuttatja a W48-ra (G1–G6), mint élesben tenné.

| # | Ellenőrzés | Hogyan | Rendben? |
|---|---|---|---|
| 1 | A brief és a riport minden felhasznált eseménye **jóváhagyott** | Review-sor üres a szerdai generálás előtt; a brief KJ / D hivatkozásainak eseményei `approved` | ☐ |
| 2 | Nincs **elutasítás vagy döntés a generálás után** | Egyik felhasznált esemény sem lett a generálás után elutasítva, jóváhagyva vagy módosítva; ha igen → újragenerálás | ☐ |
| 3 | A kulcsítéletek **QA-státusza** | A riport „Automated analytical QA” listájában nincs „withheld judgement reappears”, és nincs „unresolved after rewrite” olyan tételen, amely a brief-ben szerepel | ☐ |
| 4 | **Confidence és lineage** következetes | Ugyanaz a tétel (KJ és a hozzá tartozó D) mindenhol ugyanazzal a confidence-szel szerepel; a „N lineages” címke egyezik a „across N independent source chain(s)” szöveggel | ☐ |
| 5 | **Lifecycle-szóhasználat** | „contracts / contract for / signed” csak `Contract signed` stádiumú tételnél (cím, brief, bottom line) | ☐ |
| 6 | **Kritikus ORBAT-adatok** | Az S0b P1 sorai (pl. ukrán Gripen „Active 32”, USA T-7A „Active 26”, lengyel AH-64 „Active 96”) nem szerepelnek tényként; ha az ORBAT-delta mutatja őket: „ellenőrizetlen” megjegyzés | ☐ |
| 7 | **Riport ↔ Command Brief összhang** | Számok, stádium, horizont, HU-szint és forrás-ID-k azonosak a két termékben | ☐ |
| 8 | **Végleges PDF olvashatóság** | Minden oldal teljes; a p.3 change table minden sora olvasható; a 7–30 napos outlookban nincs 30 napon túli tétel | ☐ |

Kitöltötte: ______________________ Dátum: __________ Kiadás: R-____
