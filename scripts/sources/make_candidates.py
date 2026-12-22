# -*- coding: utf-8 -*-
"""Candidate sources for P1.3. Addresses are LEADS until source_probe.py has
opened them: nothing here is a statement that a feed exists.
kind: mod = ministry, af = air force / armed forces, press = trade press,
org = NATO / EU body."""
import json
from pathlib import Path
C = """
alb|mod|https://www.mod.gov.al/
and|mod|https://www.govern.ad/
aut|mod|https://www.bundesheer.at/
bel|mod|https://www.mil.be/
bel|mod|https://news.belgium.be/en
bih|mod|https://www.mod.gov.ba/
blr|mod|https://www.mil.by/en/
bgr|mod|https://www.mod.bg/en/
bgr|af|https://airforce.mod.bg/
hrv|mod|https://www.morh.hr/
hrv|af|https://www.osrh.hr/
cze|mod|https://mocr.army.cz/
cze|af|https://acr.mo.gov.cz/
dnk|mod|https://www.fmn.dk/en/
dnk|af|https://www.forsvaret.dk/en/
est|mod|https://www.kaitseministeerium.ee/en
est|af|https://mil.ee/en/
est|press|https://news.err.ee/
fin|mod|https://www.defmin.fi/en
fin|af|https://ilmavoimat.fi/en/
fra|mod|https://www.defense.gouv.fr/
fra|af|https://www.defense.gouv.fr/air
fra|press|https://www.opex360.com/
fra|press|https://air-cosmos.com/
deu|mod|https://www.bmvg.de/de
deu|af|https://www.bundeswehr.de/de/organisation/luftwaffe
deu|press|https://www.hartpunkt.de/
deu|press|https://www.flugrevue.de/
grc|mod|https://www.mod.mil.gr/en/
grc|af|https://www.haf.gr/en/
hun|mod|https://honvedelem.hu/
isl|mod|https://www.government.is/
irl|mod|https://www.gov.ie/en/department-of-defence/
irl|af|https://www.military.ie/en/
ita|mod|https://www.difesa.it/
ita|af|https://www.aeronautica.difesa.it/
ita|press|https://www.rid.it/
ita|press|https://www.aviation-report.com/
lva|mod|https://www.mod.gov.lv/en
lva|af|https://www.mil.lv/en
lie|mod|https://www.regierung.li/
ltu|mod|https://kam.lt/en/
ltu|af|https://kariuomene.lt/en/
lux|mod|https://defense.gouvernement.lu/en.html
mlt|af|https://afm.gov.mt/
mda|mod|https://www.army.md/
mco|mod|https://www.gouv.mc/
mne|mod|https://www.gov.me/en/mod
nld|mod|https://www.ministryofdefence.nl/service/rss
nld|mod|https://www.defensie.nl/service/rss
mkd|mod|https://mod.gov.mk/
nor|mod|https://www.regjeringen.no/en/dep/fd/id380/
nor|af|https://www.forsvaret.no/en
pol|mod|https://www.gov.pl/web/national-defence
pol|af|https://www.wojsko-polskie.pl/
pol|af|https://www.do.wp.mil.pl/
pol|press|https://defence24.pl/
prt|mod|https://www.defesa.gov.pt/
prt|af|https://www.emfa.pt/
rou|mod|https://english.mapn.ro/
rou|mod|https://www.mapn.ro/
rou|af|https://www.roaf.ro/
rou|press|https://www.defenseromania.ro/
rus|mod|https://eng.mil.ru/
smr|mod|https://www.esteri.sm/
srb|mod|https://www.mod.gov.rs/eng
srb|press|https://tangosix.rs/
svk|mod|https://www.mosr.sk/
svk|af|https://www.mil.sk/
svn|mod|https://www.gov.si/en/state-authorities/ministries/ministry-of-defence/
svn|af|https://www.slovenskavojska.si/en/
esp|mod|https://www.defensa.gob.es/
esp|af|https://ejercitodelaire.defensa.gob.es/
esp|af|https://emad.defensa.gob.es/en/
esp|press|https://www.infodefensa.com/
swe|mod|https://www.government.se/government-of-sweden/ministry-of-defence/
swe|af|https://www.forsvarsmakten.se/en/
swe|mod|https://www.fmv.se/english/
che|mod|https://www.vbs.admin.ch/en
che|af|https://www.vtg.admin.ch/en
ukr|mod|https://mod.gov.ua/en
ukr|af|https://armyinform.com.ua/|https://armyinform.com.ua/feed/
ukr|af|https://www.zsu.gov.ua/en
ukr|press|https://militarnyi.com/uk/|https://militarnyi.com/uk/feed/
ukr|press|https://en.defence-ua.com/
gbr|mod|https://www.gov.uk/government/organisations/ministry-of-defence|https://www.gov.uk/government/organisations/ministry-of-defence.atom
gbr|af|https://www.raf.mod.uk/news/
gbr|press|https://ukdefencejournal.org.uk/|https://ukdefencejournal.org.uk/feed/
gbr|mod|https://des.mod.uk/|https://des.mod.uk/feed/
cyp|mod|https://mod.gov.cy/en/
tur|mod|https://www.msb.gov.tr/
tur|press|https://www.turdef.com/
tur|press|https://www.savunmasanayist.com/
geo|mod|https://mod.gov.ge/en
arm|mod|https://www.mil.am/en
aze|mod|https://mod.gov.az/en
kaz|mod|https://www.gov.kz/memleket/entities/mod?lang=en
xkx|mod|https://mod.rks-gov.net/
*|org|https://www.nato.int/
*|org|https://ac.nato.int/
*|org|https://shape.nato.int/
*|org|https://eda.europa.eu/
*|org|https://www.occar.int/
*|press|https://euro-sd.com/|https://euro-sd.com/feed/
*|press|https://www.edrmagazine.eu/|https://www.edrmagazine.eu/feed
*|press|https://milmag.pl/en/
*|press|https://thedefensepost.com/category/europe/
*|press|https://www.twz.com/
usa|org|https://www.dsca.mil/
*|press|https://www.janes.com/osint-insights/defence-news|https://www.janes.com/feeds/news
*|press|https://www.scramble.nl/
*|press|https://www.flightglobal.com/
*|press|https://aviationweek.com/
"""
rows = []
for line in C.strip().splitlines():
    p = line.split("|")
    rows.append({"country": p[0], "kind": p[1], "site": p[2], "feeds": p[3:]})
Path(__file__).with_name("candidates.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
print(len(rows), "candidates,", len({r["country"] for r in rows} - {"*", "usa"}), "countries")
