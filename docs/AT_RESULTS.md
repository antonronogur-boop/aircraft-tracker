# Acceptance tests AT-01 to AT-30

PASS: 30. All test files finished without error.

| ID | Case | State | Checks | Test file | What this does not prove |
|---|---|---|---|---|---|
| AT-01 | Withheld claim on no route | PASS | 21 | test_release_basis.py, test_release_claims.py, test_state.py |  |
| AT-02 | One QA count | PASS | 6 | test_release_basis.py, test_state.py |  |
| AT-03 | One origin count per claim | PASS | 6 | test_acceptance_extra.py, test_release_basis.py | source counts come from the stored event records; articles are not re-read |
| AT-04 | One decision on Hungary relevance | PASS | 4 | test_release_basis.py |  |
| AT-05 | Planned signature is a plan | PASS | 12 | test_state.py |  |
| AT-06 | Viper Shield counted once | PASS | 3 | test_state.py |  |
| AT-07 | One date per milestone | PASS | 2 | test_state.py |  |
| AT-08 | Late source, old event | PASS | 3 | test_state.py |  |
| AT-09 | Background is not evidence | PASS | 5 | test_state.py |  |
| AT-10 | Repeated F-35I adds nothing | PASS | 2 | test_state.py |  |
| AT-11 | Changed event counts explained | PASS | 6 | test_acceptance_extra.py |  |
| AT-12 | Every record classified | PASS | 2 | test_state.py |  |
| AT-13 | Wrong version cannot be released | PASS | 5 | test_editions.py |  |
| AT-14 | Repeat, correction, two contracts | PASS | 3 | test_state.py |  |
| AT-15 | Time window edges | PASS | 4 | test_state.py |  |
| AT-16 | One release, four languages | PASS | 4 | test_acceptance_extra.py, test_state.py |  |
| AT-17 | Fate of the 25 watch items | PASS | 4 | test_state.py | W46 predecessor (W45) is not in the export |
| AT-18 | Returning programmes need news | PASS | 4 | test_state.py |  |
| AT-19 | Procurement cover is not air activity cover | PASS | 4 | test_release_basis.py |  |
| AT-20 | Hungarian domestic news | PASS | 3 | test_acceptance_extra.py |  |
| AT-21 | Trial, exercise, use, result | PASS | 6 | test_employment.py, test_state.py |  |
| AT-22 | One night, four reports | PASS | 7 | test_employment.py, test_state.py |  |
| AT-23 | Six of seven days | PASS | 4 | test_employment.py |  |
| AT-24 | Quiet week, lost source | PASS | 2 | test_employment.py |  |
| AT-25 | All countries accounted for | PASS | 4 | test_acceptance_extra.py, test_employment.py | page reader and empty-page rule tested; see docs/SOURCE_PLAN_P1.csv for the countries still open |
| AT-26 | Four landscape slides | PASS | 26 | deck.e2e.cjs, test_release_basis.py |  |
| AT-27 | Readable, nothing cut off | PASS | 29 | deck.e2e.cjs, test_state.py |  |
| AT-28 | Source, export, collector failure | PASS | 3 | test_acceptance_extra.py, test_editions.py | tested on a throw-away database and stub feeds, not in production |
| AT-29 | Same input, same output | PASS | 5 | test_acceptance_extra.py |  |
| AT-30 | Rollback during collection | PASS | 2 | test_editions.py | tested on a throw-away database, not in production |
