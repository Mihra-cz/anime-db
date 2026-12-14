# AnimeDB – současný stav projektu

Tento dokument popisuje účel AnimeDB, současnou implementaci a hranice jejího použití.
Verzovaný plán a progress patří do [ROADMAP.md](ROADMAP.md), technické milníky
do [HISTORY.md](HISTORY.md), vstupní a provozní rozcestník do [README.md](../README.md),
pravidla práce do [AGENTS.md](../AGENTS.md) a schválená V6 naming pravidla do
[V6_NAMING_CONTRACT.md](V6_NAMING_CONTRACT.md). Při rozporu mají přednost aktuální
kód, model a testy; datované audity nejsou živou inventurou produkce.
Tento dokument není roadmapa, changelog ani pracovní deník.

## Hlavní cíl projektu

AnimeDB je specializovaný katalog a správce anime knihovny na NAS. Jeho účelem
je udržovat srozumitelnou a důvěryhodnou evidenci anime, sezón, částí, epizod,
filmů, OVA a doplňků, jejich metadat, fyzických reprezentací a stavu médií.

Důraz je na CZ/SK titulky a hardsuby, audio/subtitle kontrolu, rozlišení variant
a duplicit a bezpečná ručně potvrzovaná rozhodnutí nad produkční knihovnou.
Logická identita, parserová evidence a skutečné soubory zůstávají oddělené.

Řízená reorganizace fyzické knihovny proběhla jednorázově v produkční V6.
Přehled úplnosti knihovny běží v produkci. Ručně řízený import zůstává v plánu.
Jejich rozsah a pořadí stanoví [ROADMAP](ROADMAP.md).

AnimeDB nemá znovu implementovat celý Jellyfin. Zachovává roli katalogu
a správce knihovny; dlouhodobý integrační směr počítá s Jellyfinem pro přehrávání
a se Shoko pro anime identifikaci. Tyto integrace zatím nejsou implementované.

## Prostředí a technologie

- Python 3.12+; web tvoří FastAPI, Jinja2 a vlastní HTML/CSS s malými JS interakcemi.
- SQLAlchemy 2.x a SQLite; databáze je lokální aplikační soubor mimo Git,
  běžně `data/anime.db`. Konfiguraci načítá `python-dotenv` a proměnné prostředí.
- Scanner používá `ffprobe` z FFmpeg pro videa a streamy; externí titulky
  vyhodnocuje lokální Python vrstva. MediaInfo má pouze volitelný wrapper,
  není součástí běžné scanner pipeline ani povinnou runtime závislostí.
- AniList přes HTTP/GraphQL (`httpx`) poskytuje title metadata.
  Lokální artwork cache s Pillow uchovává originály a thumbnails odděleně od NAS.
- Media root určuje `ANIME_PATH`. Provozní konfigurace počítá s NAS připojeným
  na hostiteli přes SMB/CIFS; Compose mapuje `/mnt/nas-anime` read-only do
  `/media/anime`, zatímco aplikační data mají vlastní zapisovatelný volume.
- Spuštění: lokální virtualenv + Uvicorn, nebo Docker/Compose s Python 3.12
  image; web standardně na portu 8000. Instalace a konfigurace jsou v README.
- Git/GitHub: repozitář `Mihra-cz/anime-db`; automatické regresní testy používají pytest.

Kontrakt stacku určují [pyproject.toml](../pyproject.toml),
[Dockerfile](../Dockerfile), [Compose](../compose.yaml) a [konfigurace](../app/config.py).
Konkrétní model notebooku, verze desktopového OS ani přístupové údaje NAS
nejsou součástí aplikačního kontraktu a nejsou zde vydávány za ověřené prostředí.

## Aktuální rozsah a baseline

Historický auditovaný baseline Pre-V6 je `05984ff` (Respect confirmed
supplementary placement). V1–V5 a Pre-V6 gate jsou uzavřené.

**V6 PRODUCTION CLOSED — 22. 11. 2026.** Jednorázová produkční
reorganizace E7/E7H skončila ve stavu NORMAL. Po ukončení výluky se aplikace
vrátila k RO přístupu na NAS. Výsledky reorganizace a tehdejší release
`e8b0a9b` s webovým hotfixem dokládá
[produkční uzavření V6](V6_PRODUCTION_CLOSURE_2026-11-22.md).

### Nexus po V6.5-E — 14. 12. 2026

Stav podle produkčního reportu k nasazení CSV exportu (PASS). Tímto releasem
je V6.5-E uzavřená.

| Oblast | Ověřený stav |
| --- | --- |
| Release | Commit [6a9cfd23d31a10e2bfb4be458c493d39667b49b5](https://github.com/Mihra-cz/anime-db/commit/6a9cfd23d31a10e2bfb4be458c493d39667b49b5), image `anime-db:v6-6a9cfd2` (`sha256:877b191fc862b5e992a6147a7a876c270c31511e86d1e1da9cc2143e90281afa`), linux/arm64, UID/GID 1000:1000. Approved V2 `generation-2cc4f7f61f08600268404f0e` s manifestem `8c35dbfb075437d18b5c38c9852e62f9cac16798a878f5b98321f8c4ab019fff`. Odstávka do dostupného `/health` 112 s. Rollback nebyl potřeba. |
| Předchozí release | Commit [716a308c50c90f449ed498251e5145ac5a699008](https://github.com/Mihra-cz/anime-db/commit/716a308c50c90f449ed498251e5145ac5a699008), image `anime-db:v6-716a308`. Obě verze používají schema v9. |
| SQLite | Schema v9, `integrity_check` ok, `foreign_key_check` 0 záznamů. D2 0 záznamů, H2 1 aktivní rozhodnutí. Žádná migrace ani zápis uživatelských dat: živá SQLite měla před změnou, po ní i po CSV GET stejný SHA-256 `156598c189e1c0ae3deea85fc0cf61232961d10d6631fac260f6d7811710542e`. Záloha před změnou `/srv/nexus/appdata/anime-db/backups/pre-change/anime-pre-v65-e-6a9cfd2-20261214T204725Z.db` (14. 12. 2026 21:47:25 CET, 9 441 280 B, SHA-256 `ade3f90849be2cf51752b4278ec8b26060f85aeaeda8b4f9d08b5061a8bbd8a5`). |
| Provoz | Guard NORMAL, NAS CIFS read-only, RW mount knihovny odpojený, koordinátor neaktivní. App i edge běží, restart count 0. Nová image reference je v `app`, `hash-catalog` i v root konfiguraci koordinátoru. |
| SHA-256 | Katalog 5 737 / 5 737. Hash worker neaktivní, timer `disabled/inactive`. |
| Web a monitoring | `/health`, `/`, `/completeness` a `/catalog/export.csv` vrátily HTTP 200. NexusSTAT hlásí `ANIMEDB OK` (21:52:54 CET). |
| Completeness | 211 částí: 205 kompletních, 6 nekompletních, 0 k ověření, 24 chybějících standardních epizod. HERO zůstává 13/13 Kompletní (12 standardních epizod a 1 ručně potvrzený Special). |

**Produkční CSV export.** Tlačítko **Exportovat katalog do CSV** volá
`GET /catalog/export.csv` a stáhne přílohu `AnimeDB-2026-12-14.csv` v UTF-8
s BOM, se středníkem, správným quotingem a přesně devíti schválenými
hlavičkami. Soubor má 164 datových řádků, což odpovídá 164 CatalogCollection
v SQLite (0 samostatných CatalogTitle). Žádný řádek nemá prázdné Sezóny,
Filmy, Doplňky ani procenta. Počty jsou nezáporná celá čísla, procenta
0,0–100,0 s jedním desetinným místem a desetinnou čárkou. CZ/SK celkem je
u každého řádku alespoň tak velké jako titulky i hardsub. Export neobsahuje
technické DB identifikátory ani NAS cesty, vzniká v paměti a nevytváří soubor
na NAS ani v adresáři databáze.

**Jednotky souhrnu.** CSV má jeden řádek na anime kolekci (164), Completeness
eviduje jednotlivé části (211). U kolekce High School DxD export sčítá celou
kolekci (48 standardních epizod), zatímco H2 údaj 13/13 platí jen pro část
HERO. Jedno číslo nenahrazuje druhé.

**Známá neblokující omezení.** Bez explicitní vazby duplicity mohou dva
oddělené katalogové záznamy představovat tentýž film. Samostatný titul se
stejným názvem jako kolekce může vytvořit dva stejně pojmenované řádky.
Import ověřil LibreOffice Calc; Excel nebyl přímo testován.

### Nexus po V6.5-H3-FIX — 13. 12. 2026

Historický stav podle produkčního reportu k nasazení H3-FIX (PASS). Tímto
releasem byla V6.5-H uzavřená. Téhož dne předcházelo nasazení H1 (`2ba4fd4`).
Aktuální release uvádí [checkpoint V6.5-E](#nexus-po-v65-e--14-12-2026).

| Oblast | Ověřený stav |
| --- | --- |
| Release | Commit [716a308c50c90f449ed498251e5145ac5a699008](https://github.com/Mihra-cz/anime-db/commit/716a308c50c90f449ed498251e5145ac5a699008), image `anime-db:v6-716a308` (`sha256:9a3a901bd54362f1175381049e25327e9b2d57bb44707a04d2d15445a187e064`), Approved V2 `generation-63daf7224f8d475c0b8a4e0a` s manifestem `fa913361216fe99765dfeac3a8f99e4e553f35ef9897c31f30fce99a59cb2187`. Odstávka 78 s. Rollback nebyl potřeba. |
| Předchozí release | Commit [2ba4fd4acba56f0461c05533d4887287113194c0](https://github.com/Mihra-cz/anime-db/commit/2ba4fd4acba56f0461c05533d4887287113194c0), image `anime-db:v6-2ba4fd4`. Obě verze používají schema v9 a podporují existující tabulku H2. |
| SQLite | Schema v9, integrita OK, 0 porušení FK, beze změny a bez migrace. Záloha před změnou `/srv/nexus/appdata/anime-db/backups/pre-change/anime-pre-h3-fix-716a308-20261213T210922Z.db` (SHA-256 `ade3f90849be2cf51752b4278ec8b26060f85aeaeda8b4f9d08b5061a8bbd8a5`). |
| Provoz | Guard NORMAL, NAS CIFS read-only, RW mount knihovny odpojený, koordinátor neaktivní. App i edge běží, restart count 0. |
| SHA-256 | Katalog 5 737 / 5 737. Hash worker neaktivní, timer `disabled/inactive`. |
| Web a monitoring | `/`, `/health` a `/completeness` vrátily HTTP 200. NexusSTAT hlásí `ANIMEDB OK` (22:22:07 CET). |
| Completeness | 211 částí: 205 kompletních, 6 nekompletních, 0 k ověření, 24 chybějících standardních epizod. Stránka zobrazuje „Nekompletní sezóny a části (6) · Chybí 24 epizod“. HERO zůstává 13/13 Kompletní. |

**Souhrny Completeness (H1).** Homepage i `/completeness` používají stejnou
sémantiku: počet nekompletních částí a součet chybějících standardních
epizod těchto částí. Ručně kompletní část se do obou souhrnů nezapočítává,
ale její automatické mezery zůstávají viditelné v detailu. Po návratu na
automatiku se znovu započítá. Na stránce se souhrn počítá po vyhledávacím
filtru a před stránkováním.

**Stabilita ručních rozhodnutí (H3-FIX).** Kosmetická aktualizace metadat
(název, synopsis, artwork a jiná popisná pole) zachová platné pracovní stavy
D2 i rozhodnutí H2; přenos D2 na nový otisk probíhá v téže SQLite transakci
a týká se jen rozhodnutí platných těsně před aktualizací. Opětovné potvrzení
stejné nepřerušené vazby AniList zachová `verified_at` i platná rozhodnutí.
Přepnutí AniList ID, odpojení a nové potvrzení nebo změna počtu epizod,
formátu či stavu vydávání deaktivuje rozhodnutí H2 (`active = 0`). Návrat
původní hodnoty je neobnoví a platí až nové ruční potvrzení; historické
řádky D2 i H2 zůstávají uložené. Kolekční **Nebavilo / nebudu shánět** je
vázané jen na hlavní části (Season, Part, Cour); přidání OVA, Special nebo
Bonusu je neskryje, nová hlavní část vyžaduje nové potvrzení. Starší uložené
otisky kolekcí s doplňky zůstávají platné.

**Rozsah ověření H3-FIX.** Uvedená sémantika je ověřena syntetickými testy
na dočasných databázích, včetně nové SQLite session a nové instance aplikace.
Produkční ověření je smoke test nasazení; na produkci neproběhl žádný POST
ani změna metadat.

**Schválený rozsah Completeness.** Sleduje se úplnost standardních epizod
existujících Season, Part a Cour. Samostatná OVA, Special, Bonus, shorts
a technické materiály nevytvářejí povinnost doplnění. Existující ruční
potvrzení H2 pro konkrétní doplněk zůstává. Nová pokračování řeší V7.5.
[Doménová pravidla](ROADMAP.md#schválený-směr--completeness-v65--release-tracking-v75)

**Vyhodnocení historických nálezů (k 13. 12. 2026).** 16 českých externích
titulků `confirmed_no_match` bez video targetu je konzistentní evidence:
12 odpovídá chybějícím standardním epizodám, 3 chybějícím OVA a 1 (One Punch
Man) čeká na případné ruční posouzení konkrétního vydání. Z 11 providerových
rozdílů je 6 skutečně nekompletních sezón s 24 chybějícími standardními
epizodami, HERO vyřešilo H2 a u zbylých 4 případů (1 Bonus, 3 OVA) diagnóza
vysvětlila rozdíl celkem 9 chybějícími doplňky mimo povinné sledování.

### Nexus po V6.5-H2-PERF — 13. 12. 2026

Historický stav podle produkčního reportu k nasazení H2-PERF. H2 bylo nasazeno
téhož dne jako release `bddd37d` a H2-PERF jej nahradilo bez migrace databáze.
Aktuální release uvádí [checkpoint V6.5-E](#nexus-po-v65-e--14-12-2026).

| Oblast | Ověřený stav |
| --- | --- |
| Release | Commit [5e9f308e92e319a82c1397de90250459fb33725a](https://github.com/Mihra-cz/anime-db/commit/5e9f308e92e319a82c1397de90250459fb33725a), image `anime-db:v6-5e9f308` (`sha256:1da1f4536c538d029a8d6587a83ea3944f0f75e0d73f6ad9e582d90e12a485ec`), Approved V2 `generation-0bec2f08f34aaa9124ab7f1f` s manifestem `edf34b2fe3aa35bd45ffd3aa327003c0561d384c7c2e68fa233ff42f55ad7657`. |
| Předchozí release | Commit [bddd37d3deae97bf2aa312cf79b6d77d3214c1fc](https://github.com/Mihra-cz/anime-db/commit/bddd37d3deae97bf2aa312cf79b6d77d3214c1fc), image `anime-db:v6-bddd37d`. Návrat mezi `5e9f308` a `bddd37d` nevyžaduje rollback tabulky H2. |
| SQLite | Schema v9, integrita OK, 0 porušení FK. Bez migrace; živá DB zůstala bajtově shodná. |
| Provoz | Guard NORMAL, NAS CIFS read-only, RW mount knihovny odpojený, koordinátor neaktivní. |
| SHA-256 | Katalog 5 737 / 5 737. Hash worker i timer neaktivní, timer `disabled`. |
| Web a monitoring | `/`, `/health` a `/completeness` vrátily HTTP 200. NexusSTAT po restartu hlásí `ANIMEDB OK`. |
| Completeness | Rozhodnutí H2 u HERO zůstalo zachované: 1 aktivní řádek `completeness_authorities`, 0 řádků `completeness_decisions`. |

**Ruční autorita úplnosti H2.** Uživatel může potvrdit, že konkrétní
doplňková položka se započítává do počtu epizod provideru. Nezávisle může
ručně označit část za kompletní s uloženým důvodem. Obě rozhodnutí lze
zrušit a zrušené zůstává jako neaktivní historický řádek. Člověk má
přednost před automatikou; Completeness dál ukazuje i automatický stav
a doložené mezery. Rozhodnutí je vázané na identitu nadřazené části a
předmětu. Po změně identity zůstává uložené, ale je zastaralé a vyžaduje
nové potvrzení. Tabulka `completeness_authorities` je volitelné rozšíření
schématu v9. H2 nemění soubory na NAS, cesty videí, hierarchii ani metadata
provideru. [Offline instalace a návrat](../deploy/nexus/docs/COMPLETENESS_DECISIONS.md#v65-h2--ruční-autorita-úplnosti)

**Produkčně ověřený případ.** High School DxD HERO (CatalogTitle 60) se
Special Episode 0 (CatalogTitle 299, Video 834) má 12/12 standardních
epizod, 1/1 potvrzený doplněk, pokrytí metadat 13/13 a stav Kompletní.

**H2-PERF.** Zápisy H2 a D2 už nevolají `ordinary_scan_admission()`.
`write_session` používá prostou SQLite transakci a sdílenou
`writer_admission(engine)`. V produkci zápisy chrání `runtime.lock`,
který drží běžící aplikace, a životní cyklus koordinátoru, jenž před
údržbou zastaví aplikaci. Se skutečně nakonfigurovanou maintenance bránou
se přidává sdílený writer lease. Úplná kontrola V6 guardu zůstává při
startu aplikace a v reorganizaci; guard ani journal se nezměnily.
Syntetické x86 měření při 300 akcích: POST 0,823 s před změnou a 0,054 s po ní.
Produkční ARM64 POST měřen nebyl.

### Nexus po V6.5-F4 a servisní stránce — 12. 12. 2026

Historický stav podle závěrečného produkčního reportu k nasazení F4
a servisní stránky. Aktuální release uvádí
[checkpoint V6.5-E](#nexus-po-v65-e--14-12-2026).

| Oblast | Ověřený stav |
| --- | --- |
| Release | Commit [da4b2822a15395f5b536beaa6c9e1b96175115c7](https://github.com/Mihra-cz/anime-db/commit/da4b2822a15395f5b536beaa6c9e1b96175115c7), image `anime-db:v6-da4b282`, Approved V2 `generation-49338dd5d6978823f6904465`. |
| Provoz | Nginx 1.30.8, guard NORMAL, NAS CIFS read-only, RW mount odpojený. Běžný provoz aplikace obnoven. |
| SQLite | Schema v9, integrita OK. Produkční SQLite byla během nasazení zachována. |
| SHA-256 | Pokrytí 3 095 / 3 095 způsobilých video cest a 2 642 / 2 642 cest externích titulků, celkem 5 737 / 5 737 katalogizovaných cest. Bez chybějících způsobilých cest. Katalog obsahuje 5 673 různých hodnot SHA-256. Rozdíl 64 odpovídá opakovaným výskytům stejných hodnot. |
| Hash timer | `animedb-hash-catalog.timer` je `disabled/inactive`. |
| Servisní stránka | Nový maintenance status rozlišuje plánovanou údržbu, nedostupnost aplikace a stav s neznámou příčinou. Během odstávky s platným markerem vracel ještě původní edge HTTP 503. Po řízeném přestavění edge vrátil nový `/_service/maintenance.json` s markerem HTTP 200 s `Cache-Control: no-store` a po jeho odstranění HTTP 404. Aplikace po obnovení vrací HTTP 200. Zobrazení plánované údržby novou stránkou při skutečné odstávce dosud nebylo produkčně ověřeno; rozlišení stavů pokrývají testy. [Provoz servisní stránky](../deploy/nexus/service-edge/README.md) |

**Implementace F4.** Hostitelský koordinátor váže automatické doplnění SHA na
konkrétní dokončenou E7 reorganizaci. Životní cyklus kontroluje odpovídající
guard NORMAL a Approved V2, NAS RO, běžící aplikaci a pokrytí katalogu.
Umí bezpečně pokračovat po restartu a po ověření úplnosti deaktivovat
timer, který převzal pro daný běh. Ruční spuštění zůstává k dispozici.
[Provoz SHA katalogu](../deploy/nexus/docs/HASH_CATALOG.md)

**Rozsah ověření F4.** Syntetické testy životního cyklu prošly. Produkční
report potvrzuje nasazení, úplné pokrytí a stav timeru. Automatická aktivace
po nové skutečné produkční E7 reorganizaci zatím nebyla end-to-end ověřena.

### Nexus po V6.5-C2D a F3 — stav ověřený 12. 12. 2026

Historický checkpoint před nasazením F4 a nové servisní stránky.

| Oblast | Ověřený stav |
| --- | --- |
| Release | Aktivní `src` na `643034e40958e50c6efb3784bb25d68ec07a6a1e`. App a schválený hash worker používají `anime-db:v6-643034e` s image ID `sha256:4c361538a33852e1278056882e1793c2a539c97092cebdc7afc183bd518dc7fa`. Approved V2 `generation-28a1c2818e03215c66238b69`. |
| Provoz | Nginx 1.30.8. `/`, `/health` a `/_service/app-health` vrátily HTTP 200. Guard NORMAL, NAS CIFS a bind do app pouze pro čtení, RW mount nepřipojený a koordinátor neaktivní. Restic snapshot `00c473ac` byl uložen v 03:35 CET. |
| SQLite | `user_version=9`, `journal_mode=delete`, `integrity_check=ok` a žádná porušení cizích klíčů. Otisk, velikost, časy a inode DB se během uzavření F3 shodovaly. |
| SHA-256 | 3 095 / 3 095 způsobilých video cest a 2 642 / 2 642 cest externích titulků. Celkem 5 737 jedinečných cest s platným uloženým hashem, bez chybějících cest a osiřelých záznamů. Všech 3 146 řádků ze zálohy před C2D je zachováno včetně metadat. |
| Systemd | `animedb-hash-catalog.timer` je od 17:15 CET `disabled/inactive`. Service je `static/inactive` s posledním úspěšným výsledkem. Jde o plánované ukončení jednorázového doplňování. [Provoz SHA katalogu](../deploy/nexus/docs/HASH_CATALOG.md) |

**C2D dne 6. 12. 2026 — PASS.** Nasazené C2A a C2B snížily TTFB
hlavní stránky přes Nginx při teplé cache z 6,005 na 3,727 s (−37,9 %)
a po pauze ze 7,865 na 5,161 s (−34,4 %). Oba cíle byly splněny.
Stavové kontroly F3 výše jsou z 12. 12. 2026.

### Nexus po V6.5-D5 — stav ověřený 6. 12. 2026

| Oblast | Ověřený stav |
| --- | --- |
| Release | Aktivní checkout `1b0ec7c2d6c0ab3cf8eb4e2ca955d3b1fda7fae7`, image `anime-db:v6-1b0ec7c`, Approved V2 `generation-2518c517a0be774da5900fa1`. |
| Host a edge | Nativní ARM64, Nginx 1.30.8, Docker 29.10.1 a Compose 5.8.1. App a edge prošly HTTP kontrolami bez restartů. NexusSTAT vrátil HTTP 200. |
| Data a provoz | SQLite `user_version=9` a `journal_mode=delete`, integrita a FK v pořádku. Guard NORMAL, NAS pouze pro čtení, koordinátor neaktivní. Konzistentní záloha před přepnutím byla ověřena. |
| Patička | SHA z aplikačního image odpovídá OCI labelu a souboru `/app/.build-sha`. Verzi Nginxu poskytuje běžící edge. |

Completeness používá potvrzená metadata a logické standardní epizody.
První sekce obsahuje doložené mezery a druhá kompletní části i části k ověření.
Hlavní stránka ukazuje stejný celoknihovní souhrn. Ruční pracovní stavy jsou
samostatná evidence. [Doménová pravidla](ROADMAP.md#schválený-směr--completeness-v65--release-tracking-v75)

Při D5 používaly app a hash worker stejný image. Timer v té době
doplňoval SHA-256 pro jedinečné způsobilé cesty bez výsledku, s vyloučením
`IMPORT`. Worker běžel bez sítě a veřejných portů. Uložené výsledky
další dávky vynechávaly.
[Provozní kontrakt SHA-256](../deploy/nexus/docs/HASH_CATALOG.md)

**Měření D5 dne 6. 12. 2026.** Po první plánované dávce bylo evidováno
416 / 3 095 videí a 2 642 / 2 642 externích titulků s hashem, celkem 3 058
hashů. Completeness vykázala 204 kompletních částí, 7 nekompletních, 0 částí
k ověření a 25 chybějících epizod v doložených mezerách. Hlavní stránka trvala 18,75 s při studeném
načtení a 15,31 s při opakovaném. Stav a odezva se mohou měnit s katalogem
a provozem.

### Nexus po V6.5-A1

Datovaný historický checkpoint před D5.

Závěrečné provozní ověření 28. 11. 2026 skončilo výsledkem
**PASS WITH NOTES**.

| Oblast | Ověřený stav |
| --- | --- |
| Release | Aktivní checkout `e17e7f3bc6fffbd3f7805018c06ca2cf6522255b`, approved V2 `generation-b0572ad93192cc80d7c9bc5e`. |
| Aplikační image | Tag `anime-db:v6-e17e7f3` odkazuje na původní image ID `sha256:65def5c310b9e208fdf20a6cf20d9105fb0f5f5289815a81b51022fcb366525a`. Retag zachoval původní build i Python závislosti. |
| HTTP edge | Nginx 1.30.8, Alpine 3.24.4 na `linux/arm64/v8`, OCI index `sha256:8eb04fe3b385090e9aa02961f77398ad09b6bf33ab07f6669a5bb7acce22c0d3`. |
| Hostitel | Debian 13.8 ARM64 na NVMe, kernel `6.18.60+rpt-rpi-2712`. APT provedl 67 aktualizací a instalaci jedné nové závislosti bez odstranění balíčků. Kernel a EEPROM zůstaly ve výchozím stavu. Systém reboot nevyžadoval. |
| Docker | Engine a CLI 29.10.1, Compose 5.8.1, Buildx 0.39.1, containerd 2.4.2 a runc 1.5.3. |
| Provoz | App i edge běžely s `RestartCount=0`. `/health`, `/_service/app-health`, `/`, `/reorganization` a servisní JS vrátily HTTP 200. NexusSTAT hlásil `ANIMEDB OK`. SSH, UFW a Docker fungovaly a `systemctl --failed` byl bez nálezů. |
| Data | SQLite v9 měla `integrity_check = ok` a žádné porušení cizích klíčů. Guard byl NORMAL, E7 5917/5917 COMPLETE a E7H 279/279 COMPLETE. NAS byl připojen RO, RW mount odpojený a koordinátor neaktivní. |
| InfluxDB | Verze 1.13.2-1 zůstala nainstalovaná a služba `inactive/disabled`. Zdroj APT InfluxData byl po chybě integrity indexu deaktivován. Historická data zůstala zachována. |

Stávající `/usr/local/sbin/nexus-restic-backup` zálohuje konzistentní denní
SQLite snapshot a vynechává živou SQLite a její sidecary. Do zálohy zahrnuje
execution guard, E7/E7H journály, identity a cleanup evidenci, approved V2
generace a `current.json`, privátní evidenci koordinátoru a hostitelské
helpery. Repozitář, timery i retence zůstaly stejné.

Běžná úloha 28. 11. 2026 v 17:56:46 CET uložila snapshot
`b61b4e89731a9ab1068a343e5c8b82ae3e2f71bc2b713cb3d1a4094d6342ad35`
s 5 959 z 5 959 požadovaných souborů. Zkušební obnova 24 kritických souborů
potvrdila SHA-256, vlastnictví, oprávnění, integritu SQLite a vazbu
`current.json` na obnovený V2 manifest a jeho vstupy. Úplná obnova hostitele
na jiný NVMe včetně bootu a opětovného ověření vazeb V2 na inody zůstává
neotestovaná.

Další práce ve V6.5 eviduje [ROADMAP](ROADMAP.md#v65--údržba-ux-výkon-a-práce-s-katalogem).
Původní podklady zachycují [předávací dokument V6.5 k 22. 11.](V6_5_HANDOFF.md)
a [datovaný stav architektury k 9. 11. 2026](../deploy/nexus/docs/ARCHITECTURE.md).

### Pre-V6 closure checkpoint

Finální fresh read-only closure audit nad produkční DB (2026-09-27, kód
`05984ff`) skončil s **BLOCKER 0, REVIEW 0, CLEANUP 0**. PASS: hierarchy,
numbering, metadata, Media Check, duplicity, varianty, Media Parts,
supplementary, integrita DB a shoda uložených a odvozených hodnot. Jediný
mechanický rozdíl (zastaralý provenance label číslování u 13 videí po rozšíření
parseru) byl srovnán sdílenou finalizací. Produkční DB po closure: size
7077888 B, SHA-256 `5010425a3b02dfb13022ee0b7b064bec26a1eb7ebfe0c5635d9c70530da5936d`,
`user_version` 6. Checkpoint je snapshot, nikoli živá inventura.

Closure neznamená nulový backlog. Vědomě otevřené zůstává:

- **V6:** fyzická disposition 52 potvrzených (VALID) duplicate secondary kopií;
  Naming Review (dlouhé Romaji, root Bananya/Monogatari, volba Season/Part
  prefixů, názvy season-level supplementary obsahu); canonical parser/formatter;
  numbering migrace pro canonical filename grammar;
  transakce cest ve filesystemu a DB; move manifest, preview a rollback;
  fyzická strategie externích titulků.
- **Historický konec V6 – nyní Completeness V6.5 / Release Tracking V7.5:** 16 CZ externích titulků `confirmed_no_match`
  bez video targetu; 11 titulů, kde provider uvádí více epizod než lokální
  knihovna; chybějící standardní epizody a další completeness / Release
  Tracking evidence. Vyhodnocení k 13. 12. 2026 uvádí
  [checkpoint H3-FIX](#nexus-po-v65-h3-fix--13-12-2026).
- **INFO / quality backlog:** doporučení k ověření hardsubu, kandidáti metadat
  s nízkým skóre, čínský dabing, Re:Zero Director's Cut s kandidáty pod ručním
  `unavailable`, `soft_long_flat_series` a latentní nálezy O2–O5.

Nic z toho není neuzavřeným Pre-V6 gate.

### Authority contract

Human authority > automatic inference. Automatika rozhoduje pouze při
jednoznačném důkazu. Nejednoznačnost se předává do Review, nikoli řeší
odhadem. Derived projection pouze dopočítává důsledky známé authority.

Aplikace do knihovny médií nezapisuje. Scanner a explicitní uživatelská workflow
mění aplikační databázi; metadata workflow může také ukládat lokální artwork
cache. „Read-only katalog“ tedy neznamená read-only aplikační databázi.
Přejmenování, přesuny, import či fyzický cleanup médií nejsou současné funkce.

## Současná architektura

- Web: FastAPI, serverově renderované Jinja2 šablony, společné CSS a malé
  klientské interakce. Routes oddělují čtení/presentation od potvrzovaných akcí.
- Persistence: SQLAlchemy nad SQLite, foreign keys zapnuté pro každé spojení.
  Idempotentní compatibility migrace mají verzovaný startup přes `user_version`;
  stabilní restart neprovádí novou rekonstrukci celé knihovny. Aktuální
  compatibility i produkční schema verze je 9 (schema verze, nikoli roadmap V6);
  řízený produkční rollout 8→9 je dokončený. Upgrady 1→2 až
  5→6 jsou aditivní, bez rekonstrukce. Upgrade 5→6 přidává lifecycle
  `ExternalTitleLink` s pouze mechanickým backfillem. Upgrade 6→7 vytváří prázdnou
  `physical_naming_choices` bez rekonstrukce a bez backfillu starých názvů,
  upgrade 7→8 stejně prázdnou `physical_layout_choices`. Upgrade 8→9 atomicky
  odstraní pouze title-locator UNIQUE a mechanicky převede jednoznačné legacy
  grouping references na existující owner FKs; knihovnu nerekonstruuje.
- Scanner: rekurzivní evidence MKV/MP4/M4V/AVI, technická data přes `ffprobe`,
  párování a jazyková evidence externích titulků. Velikost a `mtime` určují,
  zda je nutné opakovat probe. Manuální autority se zachovávají.
- Hierarchy: inference z lokální evidence, persistentní ruční rozhodnutí,
  reconciliation/rebuild a společné závěrečné vyhodnocení mají oddělené role.
- Katalog/presentation: společné resolvery názvů, řazení, klasifikace,
  číslování, language profilů a request-local indexy. `CollectionPresentation`
  skládá hlavní části a doplňky bez změny uložené hierarchie.
- Metadata: AniList HTTP/GraphQL provider, service pro potvrzené vazby,
  persistentní kandidáti, count/range evidence a samostatný completion resolver.
  Cover cache má vlastní bezpečnou lokální storage vrstvu.
- Media Check: nad společnými jazykovými fakty vyhodnocuje požadavky a ruční
  workflow; M:N kompatibilita externích titulků je samostatná sdílená autorita.

Implementační hranice dokládají zejména [modely](../app/models.py),
[hierarchy authority](../app/hierarchy_authority.py),
[numbering](../app/numbering.py), [supplementary resolver](../app/supplementary.py),
[metadata completion](../app/metadata/completion.py) a [Media Check](../app/media_check.py).

## Datový model a pravidla autority

### V6 physical naming foundation

`PhysicalNamingChoice` ukládá pouze explicitní lidské rozhodnutí pro právě jednu
collection nebo title (XOR FK, unique owner, delete cascade). Nesanitizovaný
`physical_text`, `choice_kind`, UTC `confirmed_at` a deterministic version-1
`basis_snapshot_json` jsou oddělené od display, hierarchy, numbering a metadata
authority. Absence row je nezkontrolovaný derived stav; i potvrzení default
Romaji vytváří row. Confirm/reconfirm/reset service vlastní jen naming změny,
transakci dokončuje caller; reset row odstraní.

Batch loader a čistý [resolver](../app/physical_naming.py) odvozují default z
confirmed metadata a supplementary inheritance bez nové row. Root source je
jednoznačný S1/P1 main title, případně jediný film bez main Season title;
ambiguita nevytváří metadata anchor. `parent_prefix` kopíruje textový snapshot,
source title ID zůstává historickou provenance. Refresh stejné identity text
nemění; relink/unlink zachová choice a vrací basis mismatch. Rebuild načítá a
klonuje choices, zahrnuje je do stale-plan fingerprintu a chrání ownery před
automatickým odstraněním, aniž vzniká manual hierarchy authority.

Čistý [component sanitizer](../app/physical_naming_components.py) používá
verzovanou policy `v1`: NFC pouze v projekci, portable character mappings,
whitespace/dot/device pravidla a hard limit 255 UTF-8 bytes. Vrací raw text,
preview, délky, transformace a diagnostics; naming snapshot nepřepisuje.
Collision guards porovnávají components ve stejném parent namespace; soft
budget 240 UTF-16 units vyžaduje explicitní absolutní Windows klientskou
cestu od budoucího planneru. 70 code points je samostatný readability review
údaj, nikoli hard limit.

[Foundation formatter](../app/physical_naming_formatters.py) přijímá již
resolved identity, neparsuje ji z prefixu ani filename. Skládá root/Season,
Episode s volitelným Part/MP a schválené supplementary labels včetně exact
Recap Decimal pozice. Lowercase extension je odděleně validovaná; finální
filename byte limit zahrnuje suffix i extension. D01 podporuje také Film/Bonus/CM/Menu bez implicitního ordinalu. D03
přidává suffix ze sanitized explicitního variant manual labelu. Schválené supplementary grouping je samostatná Physical
Layout doména; formatter pouze skládá filename components; cílové cesty plánuje read model níže.

Physical Naming / Pojmenování má samostatnou centrální sekci `/naming-review`
a shared [derived review model](../app/naming_review.py) pro frontu a
homepage/collection/title badges. Výchozí K vyřízení obsahuje A/B/C review,
basis mismatch a technicky neplatný effective název; bezpečné defaults,
platná potvrzení a inherited děti nevytvářejí práci. Kandidáty mají raw text,
portable preview, provenance, délky a diagnostics; current není automatická
autorita a nejednoznačný current prefix se nehádá z filename.

Save/reconfirm/reset používají naming service, serverové kandidáty a stale-form
fingerprint; GET a custom preview jsou read-only. Synonym keys nezávisí na
pořadí seznamu. Season-only supplementary nabídne snapshot textu relevantních
Partů bez změny Part authority. Limit 255 UTF-8 bytes zahrnuje i známé filename
suffixy a inherited prefix dependencies; nepodporovaná grammar se neodhaduje.
Běžné UI display resolvery physical choices nepoužívají. Target Planner
kontroluje full namespace kolize a známý Windows client budget; filesystem
execution neexistuje a žádnou Windows base path neodhaduje. Naming
persistence přidala schema v7 a layout schema v8, bez automatického backfillu.
Produkční DB používá v9; Naming Review je uzavřená s 61 choices a actionable 0.

### V6 physical layout foundation

**Naming ≠ Layout ≠ Hierarchy.** Naming určuje fyzický text, Layout grouping
authoritative title a Hierarchy root/Season/Part attachment. Title-only
`PhysicalLayoutChoice` má unique FK s delete cascade, `layout_kind`, UTC
`confirmed_at` a versioned deterministic `basis_snapshot_json`; nemá folder
text ani novou metadata, content, hierarchy nebo numbering authority.

Row vzniká pouze explicitním lidským confirm, i pro potvrzení defaultu.
[Service](../app/physical_layout_service.py) poskytuje confirm/reconfirm/reset
s caller-owned transakcí, bez autoflush nesouvisejících pending změn. Reset
row smaže; absence znamená bez uloženého lidského rozhodnutí. Batch loader
připraví neměnné scalar evidence pro čistý [resolver](../app/physical_layout.py),
který nevytváří rows a nepersistuje review flags.

Kinds jsou `own_folder`, `shared_ova`, `shared_specials`, `direct_season`,
`extras_openings_endings`, `extras_promo`, `extras_bonus`, `extras_menus`.
Schválená taxonomy je `OVA/`, `Specials/`, direct Season pro příběhový
Preview/Prologue/Recap a `Extras/Openings & Endings/`, `Extras/Promo/`,
`Extras/Bonus/`, `Extras/CM/`, `Extras/Menu/`; podrobnosti jsou v
[layout kontraktu](V6_NAMING_CONTRACT.md#physical-layout).

Own confirmed metadata znamenají candidate na own folder, nikoli automatický
own folder. Bez choice jsou strong/optional candidates unresolved human
Layout Review. Mini Dra je reference strong candidate; singleton Oresuki může
člověk potvrdit do shared OVA. Authoritative Season Preview zůstává direct
Season i s own metadata. Interview grouping ve Special je pro resolver
nejednoznačný (shared Specials nebo Extras Bonus), bez změny content
klasifikace. Pro #279 je schválené lidské rozhodnutí `extras_bonus` při
zachování typu Special; foundation jej nebackfilluje, takže bez uložené
choice zůstává unresolved.

Basis sleduje title/collection identity, authoritative root/Season attachment,
effective grouping profile, vlastní confirmed provider identity nebo absenci
a safe logical count bucket. Count používá společnou supplementary inventory,
takže validní duplicate secondary, varianty a complete MP nezvyšují logical
items; duplicate evidence, která se nesloží, ponechá count unknown.
Metadata/naming text, release text (IV marker, název složky), refresh
timestamp, provider episode count ani physical row count nejsou identity;
release text pouze blokuje shared default. Relevantní move/relink/unlink
zachová choice a otevře derived basis mismatch; nový title po splitu choice
nedostává.
Neodlišené nečíslované položky stejného typu mají count unknown, nikoli odhad
z physical rows. Jednoznačný shared grouping lze resolve-nout i při nejistém
countu; řešení numbering/identity problémů zůstává jiné doméně.

Rebuild chrání layout ownera, klonuje choice do detached projekce, zahrnuje ji
do stale-plan fingerprintu a ověřuje preservation parity. Choice nikdy
nevytváří membership selector. Scanner ji nevytváří ani nereconfirmuje.
Compatibility 7→8 vytvoří pouze prázdnou tabulku a constraints/index, bez
backfillu nebo rekonstrukce; stabilní startup na aktuální v9 je no-op.
Cílové cesty nyní odvozuje read-only Target Planner foundation; filesystem
execution není implementovaný.

### V6 Target Planner read-only foundation

Foundation je implementovaný jako backend/read model bez UI,
nové persistence nebo schema změn. [Immutable types](../app/target_planner_types.py)
a [čistá projekce](../app/target_planner.py) používají současnou Naming, effective
Hierarchy, canonical numbering, Physical Layout, explicitní varianty a duplicate
validity. Videa se routují podle owner IDs z DB; parser není owner authority.
P1/P2 jedné Season sdílejí fyzický Season container, supplementary Part=None se
nemění. [D01–D06](V6_NAMING_CONTRACT.md#schválený-target-planner-contract-d01d06)
řeší Film/Bonus/CM/Menu, variant suffix, preservation quarantine a subtitles.

[Loader](../app/target_planner_service.py) požaduje clean session, načte celou
library v jedenácti SELECT queries nezávisle na počtu Video/Subtitle rows,
hydratuje vztahy bez business změn a předá immutable scalar evidence shared
resolverům. SQLite entrypoint používá `mode=ro` a konzistentní read transaction,
bez aplikačního startupu/migrací/scanneru. Session new/dirty/deleted zůstává 0/0/0.

[Filesystem/preflight](../app/target_planner_filesystem.py) provede jeden traversal
na snapshot, nefollowuje symlinks, do `#recycle` nevstupuje a nic fyzicky nemění.
Regular files mají explicitní kategorii, chybějící/nonregular/error evidence
zůstává viditelná. Pouze archives čte pro SHA-256 copy evidence; média neprobuje.
Records obsahují kind/ID, source/optional target, planned action, READY/WARNING/
BLOCKED/REVIEW, diagnostics a provenance; duplicate safety a subtitle compatibility
jsou explicitní. Actions KEEP/MOVE/QUARANTINE/REVIEW jsou pouze návrhy; DELETE není.

Preflight kontroluje full namespace exact/casefold/uppercase/file-directory
kolize, auxiliary vs managed namespaces, component limit a runtime NAME_MAX/
PATH_MAX. Windows 240 UTF-16 soft budget vyžaduje skutečný client root; jinak je
NOT_CHECKED / PRE_EXECUTION_REQUIRED. Výsledek i snapshot mají deterministic hash.
Duplicate diagnostic nikdy neopravňuje purge: budoucí delete vyžaduje čerstvou
physical-primary regular-file existence a další D04 gates bezprostředně před akcí.
READY quarantine move a purge readiness jsou oddělené (`purge_state` je vždy
PRE_EXECUTION_REQUIRED). Side assets se přiřazují jen vlastnímu secondary;
secondary v library rootu ani adresář s nepřiřaditelným souborem nejsou accounted.

[CLI](../app/tools/target_plan.py) vypíše JSON bez uloženého manifestu a umí dva
fresh běhy s porovnáním records/counts/statuses/collisions/hash a DB fingerprintu.
Exit status 0 vyžaduje úplné coverage souborů i adresářů a žádné BLOCKED/REVIEW
records; neúplné coverage (včetně nevyřešených adresářů) nebo BLOCKED/REVIEW
vrací 2. Selhání determinismu plánu/coverage nebo DB fingerprint evidence vrací 1.
S `--post-state` navíc nekonvergující projekce vrací 2 a její nedeterminismus 1;
konvergence samotná neznamená úplné coverage ani fyzicky ověřenou execution.
Source archives se zachovávají flat v Subs jako READY s info diagnostikou
neklasifikovaného obsahu; auxiliary v root Extras se skutečným subtree; root TXT
zůstává KEEP. confirmed_no_match je subtitle present/video missing,
nikoli quarantine. D06 safe continuation používá jen přesně doloženou ručně
confirmed series; nejistota zachová original subtitle přímo v rootu.
Tento foundation checkpoint ponechával P2C, execution i schválení NAS cleanupu
otevřené. Navazující implementaci popisují další sekce a skutečný E7H běh
[produkční closure](V6_PRODUCTION_CLOSURE_2026-11-22.md). Fyzický purge zůstává otevřený.

### Webový náhled a schvalování reorganizace

`/reorganization` zobrazuje databázové počty přes vlastní SQLite `mode=ro`
session. Běžný GET se knihovny nedotýká. Explicitní POST náhledu spustí
existující Target Planner nad fresh filesystem inventory v samostatném procesu
s vlastním `REORGANIZATION_PREVIEW_TIMEOUT_SECONDS` (default 600 s, konečná
kladná hodnota nejvýše 3600 s); souběh je omezen
na jeden náhled na aplikační instanci. Proces neimportuje aplikační startup,
neprovádí migrace ani scan, neukládá plán a nečte obsah videí.
Před inventurou proběhne existující `check_library_access` s `REQUIRE_MOUNT`
a nezměněným health-check timeoutem. V jediné inventuře se selektivně hashují pouze
odpovídající archivy stejného názvu a velikosti v adresářích potvrzených
secondary videí a jejich primary videí. Výběr vychází z DB duplicate vazeb;
rozhoduje stávající archive equality pravidlo planneru. Prokázaná kopie je READY
bez ručního rozhodnutí, chybějící důkaz ponechá REVIEW s formulářem.
Videa ani nesouvisející archivy se nehashují a hashe se nepersistují.
Worker po timeoutu dostane skupinový
SIGKILL a cleanup čeká pouze omezenou dobu; přežívající kernelové I/O blokuje
nový náhled do skutečného ukončení původního procesu.

Stránka seskupuje BLOCKED/REVIEW/WARNING před výchozím sbaleným READY,
filtruje a stránkuje detaily po 50. Všechna data zachovává v odpovědi a umožňuje
stažení celého read-only JSON. Počty operací přebírá z coverage, nikoli z
blokovaných návrhů MOVE; odlišuje neúplnou inventuru od nutného cleanup/warning
rozhodnutí. Ukazuje SOURCE → TARGET, planner statusy, kolize, důvody
neúplného coverage a existující/navrhované adresáře; odkazuje na Naming,
Layout a Hierarchy Review. READY položka ani complete planning coverage
nepotvrzuje execution readiness nebo fyzicky ověřený výsledek. Výsledek je
jednorázový snapshot bez uložené authority; timeout/chyba neposkytuje částečný
plán. Preview není execution manifest: archive evidence a Windows root mohou
vést k jinému hashi. Schválení/execution vyžaduje aktuální plný manifest,
runtime evidence a preflight.

[Řešení archivů v REVIEW](V6_ARCHIVE_REVIEW.md) doplňuje pro
`duplicate_side_asset_association_unresolved` explicitní přiřazení konkrétní
potvrzené duplicitní kopii, samostatné zachování v plochém `Subs` bez kolize
a ponechání nerozhodnutého stavu. Rozhodnutí lze změnit či zrušit i z READY.
JSON sidecary `<SQLite soubor>.archive-reviews/` jsou lokální appdata mimo DB;
společný read-only preload je používá pro preview, manifest i preflight bez
změny schema v9. Změna source stat nebo duplicitní DB vazby rozhodnutí
zneplatní do REVIEW; automatická oprava neprobíhá. Platná vazba se převádí na
existující `SideAssetEvidence`, WARNING workflow se nemění.

[Webové dokončení V6](V6_WEB_APPROVAL.md) používá dosavadní canonical manifest,
warning acknowledgements a jednorázové schválení přesného SHA. Úplný preview
nabízí asynchronní přípravu finálního manifestu; podepsaný POST publikuje
konkrétní request do původního outboxu. Oddělený hostitelský koordinátor nad
skutečným RW pohledem vytvoří manifest a lokální kopii DB, získá skutečný
snapshot přes instalovanou integraci a po preflightu publikuje původní proposal
do RO inboxu. Běžná aplikace zůstává na dosavadním RO NAS účtu/mountu.

Web používá fresh DB/FS preflight proti datované hostitelské runtime evidence,
nikoli proti domnělému RW bindingu svého RO mountu. WARNING mají jednotlivá
potvrzení a canonical review získá vlastní SHA. Schválení samo nespouští E7;
vyžaduje samostatný explicitní start request přesného schváleného manifestu.
Koordinátor má pouze pevné nakonfigurované Docker/Compose operace, odstaví app
s dalšími writery a předá práci původnímu E7. Approval ledger, runtime.lock,
E6B, locator-only SQLite, původní E1 a guard zůstávají autoritami. Historická
disabled acceptance ani přerušený claim se neaktivují a neopakují.

Nezávislý [Nginx edge](../deploy/nexus/service-edge/README.md) zobrazuje původní
odvozený progress.json a přes úzký Unix socket nabízí skutečný živý E7H proposal.
Polling přenáší jen malý stav; kandidáti se načtou samostatně podle přesného SHA.
Bootový socket adresář zajišťuje tmpfiles.d nezávisle na koordinátoru.
Výchozí stav předvybírá všechny způsobilé prázdné stromy; zachování potomka
zachová i rodiče. Výběr platí přes stránky a filtry a není schválením. Jednorázové webové rozhodnutí váže
source, approved a proposal SHA; neprázdný výběr prochází původním
CleanupApproval, kontrolami kandidátů, E7H evidence a finální verifikací.
Worker čeká bez HTTP timeoutu a bez terminálu. CLI diagnostický režim zůstává.

Po původním NORMAL a jeho souhrnném výsledku koordinátor obnoví přesný image
aplikace; Nginx vyžaduje hostitelské app_ready i skutečnou dostupnost /health.
Výsledek se zobrazí na původním manifestu. E7 STOP zachová evidence i odstávku,
bez retry nebo automatické opravy. Chyba přípravy může vrátit guarded aplikaci
k opravám autorit. Persistované jméno správce, CSRF, PRG a HTML STOP zůstávají;
900sekundová platnost admission začíná publikací po preflightu a není timeoutem
již zahájeného běhu. UI zobrazuje zbývající čas; stáří se znovu kontroluje i po
dlouhém preflightu, bez automatického prodlužování. Browserová session cookie
neinvaliduje formuláře mezi preview a dalšími záložkami.

Explicitní `manual_one_shot` zachovává tento průchod, ale po plánu/DB backupu
čeká na omezené webové potvrzení skutečně ručně vytvořeného a uzamčeného DSM
snapshotu a odpojeného Windows SMB sdílení. `operator_attested` se neoznačuje
za strojové ověření DSM ani externí fence; runtime a approval/start vážou
neměnnou ruční evidenci ke konkrétnímu manifestu. Ruční výluka pokračuje přes
review i celé E7/E7H, návrat aplikace ji neuvolňuje. Automatický režim a jeho
hooky zůstávají výchozí. Samostatná lhůta čekání neposouvá timestampy ani
900sekundovou platnost proposal po publikaci. Detaily určuje webový runbook.

Koordinátor je nainstalovaný a byl použit při produkční V6 v režimu
`manual_one_shot`. Pro běžný provoz je zastavený. Oddělení oprávnění,
snapshot a writer integrace popisuje
[runbook koordinátoru](../deploy/nexus/docs/V6_COORDINATOR.md). Statické capability příznaky jsou pouze povolení; host čte aktuální
RuntimeEvidence s vazbou na mount session a podle režimu skutečné writer hooky
nebo výslovnou ruční provozní evidenci. Privilegovaný
Compose používá schválené root-owned kopie týchž tří vstupů, zatímco src/releases
zůstávají uživatelské. Tento kontrakt sám nedokládá produkční E7 ani konkrétní
ACL či CIFS capability. Produkční stav dokládá konkrétní
[ověřený běh V6](V6_PRODUCTION_CLOSURE_2026-11-22.md). Verze a scope určuje [ROADMAP](ROADMAP.md).

[Container locator projection](../app/target_planner.py) zachovává single-leaf
locator a pro řízený CM/Promo fan-out `extras_promo` jednoho ownera vrací explicitní
root/Season `Extras` anchor. File-level targets mají své CM/Promo leaf folders;
owner IDs ani grouping selectors se nemění. Neznámý fan-out je Review, žádné
obecné LCA guessing. Shared Season P1/P2 locators zůstávají podporované.

`Subs`/`Duplicates`/`#recycle` jsou reserved technical roots. Flat Subs archive
je owner-less KEEP bez content inspection; nečekaný asset zůstává Review.
Quarantine používá DB duplicate/compatibility nebo explicitní side provenance,
nikoli cestu jako authority. Settled assets mají KEEP se zachovanými duplicate
diagnostics. Side accounting má explicitní stavy COMPLETE, INCOMPLETE a UNKNOWN;
jen COMPLETE může splnit tuto podmínku future purge, stále s fresh primary gate.
Quarantine je povolená ve všech třech stavech. Po reloadu quarantine bez carried
execution evidence je accounting UNKNOWN, nikdy implicitně COMPLETE.
`#recycle` je mimo aktivní knihovnu: excluded snapshot/count context bez traversal,
inventarizace, oprávnění, obnovy či execution; Completeness jeho obsah ignoruje.
Stale DB-known Video, subtitle nebo carried side asset s locatorem uvnitř se neztratí:
má stávající missing-file stav `source_missing_or_not_regular` bez targetu, tedy
bez recovery authority a bez požadavku na přístup do koše.
Technické roots členů neposkytují collection/title locator authority;
`Video.root_folder='Duplicates'` zůstává pouze physical locator.

[Pure post-state simulation](../app/target_planner_post_state.py) aplikuje approved
file paths a container locators na detached scalar evidence/snapshot, přenese
ověřenou side-asset evidence a znovu použije Target Planner. Ověřuje settled
KEEP, classification/coverage parity, target a locator fixed point i namespace
collisions včetně existujících prázdných directories. Nevytváří manifest a
nevolá SQL, filesystem writers nebo scanner. CLI `--post-state` vypíše také
post-state plan, locators, provenance, convergence diagnostics a deterministic
hash. `verify_post_state` přijímá explicitní immutable `DuplicateExecutionEvidence`
pro každý secondary: jeho ID, primary ID, identities/paths jen jím vlastněných
side assets (sousedé v adresáři se nepřiřazují), tri-state accounting, classification provenance a případné archive identity/hash
evidence. Jsou to execution facts, nikoli AnimeDB domain authority; žádné schema
se nepřidává. Immutable execution manifest tuto přenositelnou evidence nese
přes JSON round-trip. Uzaki secondary archive může být ověřen touto
evidence bez nového hashování primary ZIP v Subs. Bez provenance je REVIEW.
Regression gate aplikuje přesné locator-only patches na scratch DB kopii,
reloaduje přes normální loader a porovná celý plán i domain rows s pure projekcí;
negative reload bez evidence nesmí poskytovat purge-safe accounting.
`Video.filename` je persisted source/parser evidence, immutable během V6
reorganization; `Video.relative_path` je current physical locator. Detached
planner evidence ji nese jako `source_evidence_filename` a post-state ji zachová.
[Current physical filename](../app/video_paths.py) je basename locatoru; používají
jej technical UI labels, filename sorting/similarity a physical extension budget.
Parser/numbering, variant hints a manual split source patterns dál používají
`Video.filename`. Manifest DB locator patches toto pole nemění; source evidence
a target locator jsou oddělené. Skutečný patch executor zatím neexistuje.

P2C není required pro fyzickou reorganizaci ani read-only post-state verification,
ale je required před ordinary write-capable rescanem reorganizovaného canonical
tree. Verifier používá persisted paths a DB-known identity, bez owner inference.
Budoucí execution vyžaduje zastavený scanner/inventory writer nebo explicitní
maintenance boundary; její mechanismus zde není implementovaný.
Scanner při create používá physical basename jako počáteční source evidence.
Update existujícího Video ani unresolved subtitle již filename nepřepisuje.
Ordinary scanner odmítne známou row s odlišným basename locatoru a source filename,
i při `confirm_deletions=True`: samotný rozdíl není routing authority.

První vertikální řez P2C přidává explicitní
`scan_library(session, root, execution_manifest=manifest)`. Jde o uzavřený rescan
již commitnuté schválené planner/execution projekce. Neověřuje celý nezměněný
DB post-state ani dokončení execution journalu. Vyžaduje Session bez otevřené
transakce (včetně SELECT autobegin); otevřenou transakci na bind Connection rovněž
odmítá ještě před DB operací. Volající musí vlastní transakci explicitně dokončit;
STOP ji necommitne ani nerollbackne. Clean ORM flags samy o sobě neprokazují commit:
flush a Core UPDATE mohou nechat tyto flags prázdné. Vyžaduje dále validní v2
immutable manifest, přesné warning acknowledgements, shodný library root,
jednoznačnou úplnou množinu DB-known Video/subtitle IDs a target locators,
aplikované locator patches a přesnou vazbu MOVE/QUARANTINE na file patch.
Fresh nofollow inventory ověří target regular-file/stat parity a absenci původních
MOVE sources. Stávající `post_state_hash_from_manifest` s carried duplicate
evidence musí odpovídat sealed expected post hash. Size/mtime nejsou matching
heuristika ani důkaz identity obsahu. Přijatá větev pouze čte a svou nově zahájenou read transakci ukončí
rollbackem; nevolá probe, subtitle rematching, hierarchy inference ani numbering
reconciliation. Vrací existující videa jako unchanged, bez create/update/delete.
Absence zápisů zachovává existující owners, source filenames, manual/verified
rozhodnutí, metadata, confirmed duplicate i M:N compatibility a jejich timestampy.
Jde o preservation při rescanu, nikoli porovnání všech těchto polí s původním DB
snapshotem. Gate pokrývá jen schválenou planner/execution projekci a explicitně
kontrolovanou evidence. Změna source filename, metadat či overrides mimo tuto
projekci nemusí sama o sobě způsobit STOP; některé změny ovlivňující projekci ano.
Nesouhlas znamená `LibrarySafetyError`/STOP, bez fallbacku do ordinary scanneru.

Úplné P2C zůstává otevřené. Toto API zatím není zapojené do webového scan jobu
ani produkčního execution lifecycle. Nové/změněné/chybějící soubory nebo změněné
kontrolované container/planner projekce vyžadují další routing kontrakt; API je
konzervativně odmítá. E7H cleanup mění directory namespace za původním expected post hash,
proto původní manifest po cleanupu nestačí. Obecný durable completion/post-cleanup
ingress navázaný na původní manifest a fresh DB/FS stav chybí; samotný manifest není
journal COMPLETE ani NAS execution oprávnění. Bez execution evidence nelze
rozpoznat všechny nepatchované přesuny od běžných změn legacy knihovny.
Neexistuje automatická detekce podle canonical filename.

Crash window MOVE → dosud necommitnuté locator patches vyžaduje persistentní
výluku ordinary scanneru; basename divergence samotná nestačí. Scratch E7 je
chráněný [P2C-R3 guardem](V6_EXECUTION_MANIFEST.md#p2c-r3-persistentní-stop-pro-ordinary-scanner).
Samotný R3 marker neposkytuje produkční execution authority. Explicitní E7
produkční vstup je popsaný níže; produkční writery musí zůstat zastavené až
do samostatně ověřeného uzavření.

Scratch-only P2C-R2 nabízí volitelné
`ScratchManifestExecution.execute(..., completion_rescan=True)`. Po dokončení
všech původních E7G actions, ještě v původním PID/thread owneru pod výhradní E6B
lease a před close, interní bridge ověří přesný sealed envelope, živého E1 writera
s úplnou acknowledged historií všech PENDING → FS_APPLIED → FS_VERIFIED →
DB_RECONCILED → COMPLETE, finální committed Rn včetně rows/schema a původního
expected post hash, původní identity artefakty, metadata a carried evidence.
Obsah se ověřuje pouze u výslovně zvolených FULL souborů; běžný E7 používá
níže popsaný METADATA_RENAME.
Nezávislá SQLite `mode=ro` Session provede původní P2C-R1 rescan. Stejné živé
kontroly se opakují po čtení, před přijetím výsledku. Není přidán nový journal
ani execution lifecycle. Výsledek `completion_rescan_result` je jen diagnostika
volání, nikoli přenositelná completion capability.

Selhání completion kontroly po E7 efektech vyžaduje reconciliation, nikoli
bezpečné pre-execution odmítnutí. Původní E7 reconciliation výjimka a její fáze
se zachovávají; jiné pozdní selhání se povýší stávajícím filesystem reconciliation
mechanismem s fází `P2C_COMPLETION` a původní příčinou. Spotřebovaný owner uchová
tuto klasifikaci i při odmítnutí dalšího pokusu. Nic se neopakuje ani nevrací.

Bridge odmítá rozpracovanou či nepotvrzenou execution a nelze jej kombinovat
s E7H `cleanup_decision`. Po close, přerušení procesu či restartu je STOP;
načtený poslední COMPLETE frame, receipt ani shoda JSON/hashů nejsou oprávnění.
R1 zůstává samostatný nízkoúrovňový verifier projekce; samotné jeho úspěšné
volání nedokládá dokončení execution. R2 nepřidává obecný/webový ingress,
post-cleanup admission, resume ani recovery a nechrání nezávisle spuštěný
ordinary scanner po pádu. R3 tuto mezeru uzavírá pouze v původním scratch E7
kontraktu: immutable DB-adjacent marker se durable zapíše před přípravou adresářů
a MOVE. Ordinary `scan_library` (včetně webového POST a potvrzených deletionů)
a `create_app`/lifespan odmítají známou nebo poškozenou execution evidenci i bez
předané maintenance konfigurace. První scan přesné E7 scratch dvojice vytvoří
E6B namespace a drží shared lease přes celý scan. Chybějící marker se zbylou
původní E1/E7 evidencí je STOP. Samotný R2 úspěch marker neuvolňuje; načtený COMPLETE ani volný flock
nejsou restart authority. Explicitní přechod pro scanner je popsán níže. F1 admission používá
caller library root jen lexikálně; NAS přístup ordinary scanneru dál patří do
odděleného healthcheck procesu s timeoutem. E7 root i maintenance se odvozují
jednotně z kanonické DB identity izolované knihovny; wrong-root je STOP. Existující
lokální E6B binding se načítá z lock namespace, ne z caller rootu. Marker se
kontroluje také po získání lease. Běžné DB bez execution evidence nepřebírají
scratch file-type/nlink policy a produkční `.maintenance.lock` mimo `/tmp`
scratch režim neaktivuje; nedostupný rezervovaný guard namespace zůstává STOP.
R1 read-only větev
a nezávislé DB operace se tím nepovolují ani nezakazují. Obecný ruční reconciliation/release kontrakt, production startup/admission
a noncooperating writery zůstávají otevřené.
Produkční executor ani NAS execution nejsou autorizované. R2 poskytuje pouze
diagnostickou completion admission v původním živém scratch owneru; celé P2C
zůstává otevřené.

První funkční integrace běžného scanneru používá explicitní scratch-only
`ScratchManifestExecution.execute(..., resume_scanning=True)`. Před přechodem
provede původní živé E7/R2 kontroly včetně acknowledged COMPLETE journalu,
committed DB projekce a fyzických inode/metadatových vazeb. Do stávajícího guardu
připojí stav SCANNING s immutable manifestem a přesnými target inode vazbami;
původní STOP záznam ani journal nemaže. Volba se nekombinuje s cleanupem.
Neúplný/poškozený přechod, chybějící či nahrazený známý target, obnovený SOURCE
nebo neaplikovaný DB locator znamenají STOP i při potvrzeném mazání.

Ve stavu SCANNING `scan_library(session, root)` provede pouze původní R1
read-only ověření přesné DB/FS projekce. Běžný zápisový scan je povolen až v
NORMAL; změněná projekce před dokončením znamená STOP. Tím scanner nemůže
změnit data potřebná pro `complete_reorganization`. SCANNING nepovoluje
startup migrations/reconstruction.

Explicitní scratch-only `complete_reorganization(engine, root)` ve stávajícím
[execution guardu](../app/target_execution_guard.py) uzavírá SCANNING do NORMAL.
Pod výhradní E6B maintenance znovu ověří původní DB/root binding, úplný COMPLETE
journal, target inode vazby, absenci SOURCE/TARGET konfliktu, retained identity
evidenci a původní R1 rescan commitnuté DB/FS projekce. Přechod proto patří hned
za dokončenou execution, před další změny knihovny. Do stejného guardu pouze
připojí checksumovaný záznam vázaný na původní prefix a identity historii;
žádná domain row ani historická evidence se nemaže. Torn write, nepotvrzený fsync
či finalizace zůstávají STOP. Opakované potvrzení platného NORMAL je no-op.

NORMAL dovoluje nový `create_app`/lifespan, GET stránky, `/health` a `POST /scan`
i po uzavření původních execution objektů. Historický journal/guard/identity
zůstávají ověřovanou completion historií; jejich původní Video/subtitle IDs,
target inody a file list už neomezují změny živé knihovny. Stávající scanner
identifikuje známá videa podle aktuálních DB `relative_path`, zachová jejich IDs,
membership, source filename a ruční autority i při výměně souboru na stejné cestě.
Existující title strukturu neodvozuje z canonical cest, ani když přibude epizoda;
nové jednoznačné titles dál inicializuje standardním workflow. Chybějící videa
odstraňuje se stávajícími mount/empty/20% confirmation kontrolami a externí
titulky aktualizuje původním M:N workflow. Před commitem znovu ověří admission.
Startup na aktuální v9 neopakuje reconstruction; neversionovanou NORMAL DB
odmítne před legacy path reconstruction. Versioned compatibility upgrady
zůstávají pod původní maintenance výlukou. Produkční ingress, post-cleanup
přechod a obecné recovery zůstávají mimo tento řez.

`UnresolvedExternalSubtitle.filename` má stejný source/parser contract; V6
patchuje pouze `relative_path`. Audit reads/writes rozlišuje:

| Použití | Význam a současné chování |
| --- | --- |
| `subtitle_review.subtitle_candidates` | A: parserový subtype/číselný hint z původního `filename`; beze změny. |
| `subtitle_review._rank_candidate` | B: podobnost current basenames z `relative_path`, stejně jako u Video. |
| `templates/media_check.html` | B: fyzický label z current locatoru; source evidence se nepřepisuje. |
| `target_planner_service` | A: detached `source_evidence_filename`; fyzické umístění z `relative_path`. |
| `scanner.service._sync_external_subtitles` | Create bere basename; oba update branches (včetně confirmed_no_match) zachovávají historical filename. Manifestový rescan rematching nespouští. |
| `subtitle_review.reopen_manual_subtitle_link` | C: vytváří novou unresolved row s basename při reopen; ExternalSubtitle původní source filename nenese. Zachování evidence přes převody rows je lifecycle debt, bez nového schema nyní. |

Manual assign převede unresolved row na owner-less ExternalSubtitle; rozhodnutí,
rejection a reopen workflows žádný existující unresolved filename nepřepisují.
Model declaration není dodatečná authority a schema se tímto contractem nemění.

### Immutable execution manifest a read-only preflight

[Manifest foundation](../app/target_execution_manifest.py) zachytí jeden fresh
Target Planner result do immutable versioned payloadu se stabilním canonical
SHA-256. Envelope creation/acknowledgement timestamps nemění semantic hash.
KEEP/MOVE/QUARANTINE actions, exact locator-only patches, target directories,
warnings a carried duplicate accounting/archive evidence přežijí strict JSON
round-trip. Dry-run používá fresh planner pouze pro stale/parity check;
schválené targets nenahrazuje. Žádná DELETE action ani filesystem executor není.

Criticality PRIMARY/LOW řídí pouze future failure severity. Mini Dra a další
standalone Bonus s explicitní own-content authority jsou PRIMARY; generic Bonus
ani DramaCD nemají automaticky LOW. Současných 11 Overlord/Tenki Bonus položek
má explicitní human LOW decision přes existující manifest authority; přesný
[allowlist a scope](V6_EXECUTION_MANIFEST.md#criticality-a-preservation) nepoužívá filenames.
M:N subtitles dědí nejvyšší valid compatible severity;
D06 confirmed_no_match má mandatory PRIMARY preservation bez Video ownera.
Warning acknowledgements jsou konkrétní IDs/class/objects s actor/time evidence,
nikoli class wildcard nebo globální bypass.

Preflight vyžaduje externí maintenance výluku scanner/inventory writeru až do
verification, skutečný Windows client root s 240 UTF-16 budgetem, baseline-bound
snapshot a DB backup, safe write capability a mount rename no-replace support.
Current read-only production audit je záměrně NOT_READY při chybějící evidence.
Official dry-run CLI skládá přes `--runtime-evidence` přesně 14 external fields;
čtyři live/current fields dodává explicitní Windows argument a fresh runtime.
[Composition contract](V6_EXECUTION_MANIFEST.md#runtime-evidence-cli-composition)
odmítá overrides i unsafe inputs a ponechává binding/freshness checks v preflight.
Runtime evidence nemění manifest semantic hash ani jeho schválený obsah.
Žádný snapshot, backup ani write/rename probe se nevytváří.

[E1 durable journal](V6_EXECUTION_MANIFEST.md#e1-durable-execution-journal) používá
exclusive lokální append-only soubor, hash chain, file/directory fsync a writer
lock. Kontroluje explicitní lifecycle/manifest identity; načtená historie vyžaduje
reconciliation a nemá automatické resume. Journal zaznamenává caller evidence;
sám filesystem/DB state transitions nevykonává.

E2A má [izolovanou scratch filesystem primitive](V6_EXECUTION_MANIFEST.md#e2a-izolovaná-filesystem-rename-primitive)
pro jednotlivé sealed MOVE/QUARANTINE: Linux no-overwrite rename, descriptor/mount
checks, file/directory fsync a STOP/reconciliation při nejistotě. Izolované
API E2A neotevíralo existující knihovnu. Při vývoji E2A chybělo ověření
produkčního mountu i ARM64 na Raspberry Pi 5. Schopnost CIFS rename
a běh na ARM64 ověřila až produkční reorganizace 22. 11. 2026.
[Produkční closure](V6_PRODUCTION_CLOSURE_2026-11-22.md) popisuje pozdější ověření.

[E2B](V6_EXECUTION_MANIFEST.md#e2b-scratch-only-koordinace-jedné-action) koordinuje
pouze jednu action v novém scratch rootu a novém journalu: durable PENDING,
rename, durable FS_APPLIED, nezávislá inode/path verification a durable FS_VERIFIED.
Při execution drží živý source inode pin jako důkaz identity přes rename.
Původní `execute()` je jednorázové, bez FAILED assertions,
DB_RECONCILED/COMPLETE a resume; explicitní E5A lane je popsaná níže.

[E3A](V6_EXECUTION_MANIFEST.md#e3a-scratch-only-durable-file-identity-evidence)
ukládá samostatný durable artefakt se skutečnými filesystem metadata včetně
`st_dev`/`st_ino`, velikosti a `mtime_ns` a plným content SHA-256. Strict záznam
je vázaný na immutable manifest/action a scratch root/mount; capture vyžaduje
file i parent directory fsync a opakované ověření stability zdroje. Samostatná
E3A poskytuje pouze capture/load/read-only comparison, nikoli execution.

[E3B](V6_EXECUTION_MANIFEST.md#e3b-povinná-durable-identity-evidence-ve-scratch-coordination)
vynucuje tuto evidence pro jedinou MOVE/QUARANTINE action na indexu 0.
E3A/E2B sdílejí jeden nově vytvořený scratch context; identity session vlastní
filesystem a koordinátor jej pouze vypůjčuje. Durable evidence a její ověření
předcházejí durable PENDING i rename. Po nové pre-rename identity kontrole
následuje E2A rename; pouze potvrzené DURABLE dovolí durable FS_APPLIED.
Nezávislá filesystem verification a nové E3A MATCH původního živého inode,
metadat a plného obsahu jsou podmínkou durable FS_VERIFIED. Kontroluje se
source ABSENT / target PRESENT i nezměněná původně potvrzená evidence.

Po restartu se živý inode pin ztrácí. Persistentní dev/inode ani shodný SHA-256
samy neprokazují fyzickou provenance původního inode; hash dokazuje shodu obsahu.
[E4A read-only restart inspekce](V6_EXECUTION_MANIFEST.md#e4a-read-only-restart-inspekce)
načte existující scratch root, journal a identity evidence bez execution session.
Report odděluje validní journal prefix a poslední zaznamenanou fázi, validitu
evidence, source/target observations, shodu obsahu a numerických metadat.
Kontinuita fyzické identity, úplnost historie a původní fsync acknowledgement
zůstávají UNKNOWN; výsledek je vždy STOP k ručnímu vyhodnocení. Nezávislé
review E4A dopadlo PASS: jde pouze o read-only scratch diagnostiku po zániku
původního procesu, nikoli o potvrzené reboot/mount recovery. Identity evidence
sama ani MATCH neopravňují k execution a FS_VERIFIED není DB_RECONCILED ani
COMPLETE.
Každý nejednoznačný výsledek znamená STOP/reconciliation; automatický retry ani
resume neexistují.

[E5A](V6_EXECUTION_MANIFEST.md#e5a-jeden-scratch-video-move-a-testovací-sqlite)
přidává `ScratchActionSession.execute_video_move()` pro jednu syntetickou MOVE
action a sousední testovací SQLite. Původní E1 writer i živé identity pins
zůstávají u stejného koordinátoru až do konce. Manifest fingerprint, původní
Video locators a přesný rozsah patches se ověří před rename; další patches
jiných objektů jsou STOP. Po FS_VERIFIED se jedním podmíněným SQL UPDATE změní
pouze `Video.relative_path` a `Video.root_folder`, bez ORM/scanner lifecycle.
Úspěšný commit, nové nezávislé DB čtení, nezměněné ostatní rows, běžný planner
loader a shodný post-state hash jsou podmínky DB_RECONCILED. Nová kontrola
živého journalu, fyzické identity a uloženého DB stavu předchází COMPLETE.
Nejasný commit/acknowledgement znamená STOP bez retry nebo fyzického rollbacku.
Nezávislé review E5A dopadlo PASS; E4A dál pouze diagnostikuje.

[E5B](V6_EXECUTION_MANIFEST.md#e5b-read-only-fsdb-diagnostika-po-přerušení) je
HOTOVO; nezávislé review dopadlo PASS. Nové read-only API spojuje E4A
filesystem/journal/evidence report s původní SQLite odvozenou pouze z existujícího
scratch rootu. Sidecar `-journal`, `-wal`, `-shm` či nejistý stav brání SQLite
připojení; původní soubory zůstávají zachované. Čistou stabilní DB čte v `mode=ro`
s běžným zamykáním. Rozlišuje schválené původní/cílové locators, rozpory,
neinspectovatelnou DB a UNKNOWN. Shoda locatorů neprokazuje plný DB post-state,
původní commit acknowledgement ani inode continuity. Výsledek je vždy STOP
a ruční vyhodnocení, bez execution authority či recovery v originálu nebo kopii.

[E6A](V6_EXECUTION_MANIFEST.md#e6a-dvě-navazující-scratch-video-move-akce) je
HOTOVO; nezávislé review dopadlo PASS. Privátní dvouakční owner vlastní jeden nový
scratch root, jeden nepřerušený E1 writer, jednu sousední testovací SQLite a dvě
samostatné jednorázové identity evidence s živými pins. Přijímá pouze dvě různé
PRIMARY Video MOVE akce v canonical manifest pořadí; B explicitně závisí na A.
B dostane interní autorizaci až po ověření acknowledged durable COMPLETE A,
E1 dependency gate, uloženého R1 a fyzické identity A. Původní veřejná E2A/E3A
API nadále neautorizují dependencies a `execute()`/`execute_video_move()` si
zachovávají jednoakční kontrakty.

R0 odpovídá sealed fingerprintu. R1/R2 jsou deterministické úplné row/schema
projekce původního R0 a přesných locator patches A/B; každý MOVE má vlastní
atomickou transakci a mění pouze `Video.relative_path`/`Video.root_folder`.
Nezávislé read-only čtení ověřuje každý commit; finální expected_post_hash se
kontroluje až v R2. Držené DB/file/mount bindings, writer reservation a kontrola
fingerprintu/data_version odmítají pozorované cizí změny. Nejasný commit, append
či filesystem výsledek znamená STOP bez retry nebo fyzického rollbacku. Při
selhání B zůstává dokončená A i skutečné artefakty a částečný stav B; necommitnutá
SQLite transakce se při close zruší. Nevzniká N-action executor, adoption,
restart/resume API ani dvouakční recovery podpora E4A/E5B.

[E6B](V6_EXECUTION_MANIFEST.md#e6b-lokální-spolupracující-maintenance-boundary)
je HOTOVO; nezávislé review dopadlo PASS. Explicitní opt-in scratch SQLite/root
binding používá shared writer leases a exclusive maintenance flock na jednom
hostiteli. Zapojuje SQLAlchemy transakce, mutující web requesty, scanner,
startup/veřejné migrace a artwork writer; chrání skutečný commit/rollback.
Read-only session lze při výluce používat s vynuceným SQLite `query_only`.
Lokální výluka platí pro deklarované spolupracující writery. Pro produkční
běh `manual_one_shot` ji doplnilo odstavení aplikace a ruční výluka
Windows a dalších writerů potvrzená správcem. Samotný lokální flock
nepokrývá Raw DBAPI, nezapojené CLI, externí NAS klienty ani privilegované zásahy.
Uvolnění locku po pádu nedokládá bezpečný stav ani nepovoluje recovery/resume.
Nevzniká produkční execution authority.

Dokončené E1–E6B foundations platí pouze pro povolený izolovaný rozsah.
Scratch testy dokládají izolované chování. Ověření ARM64/RPi5 a skutečného
CIFS při konkrétním provozním běhu je v [produkční closure](V6_PRODUCTION_CLOSURE_2026-11-22.md).
Odolnost produkčního úložiště vůči výpadku napájení tím ověřena nebyla. Izolovaný E7 owner lze nově alokovat také mimo `/tmp`
v existujícím soukromém lokálním adresáři mimo repozitář. Používá stejné nové
`v6-e2a-*` roots; API nepřebírá existující knihovnu.
`ScratchManifestExecution.create(media_parent, database_parent=state_parent)`
umístí SQLite a stávající E1 journal, guard, maintenance lock i identity,
directory a případnou cleanup evidenci do `state_parent`. Caller tam ukládá také
immutable manifest. Library root vzniká nezávisle v `media_parent`. Vynechaný
`database_parent` zachovává původní uspořádání. Explicitní DB/root dvojici drží
původní maintenance binding a guard; plain engine ji znovu načte při admission
a NORMAL completion. Chybějící nebo konfliktní binding není resume authority.
DB a artefakty se kontrolují vůči vlastnímu připnutému lokálnímu parent/mountu,
nikoli vůči media device. Zdroj a cíl každého MOVE nadále vyžadují stejný media
mount. Formáty evidence se nemění. Trvalost volí caller umístěním adresářů.
Limit velikosti souboru 8 MiB je odstraněn; plný SHA-256 nadále čte bloky po
64 KiB se stability kontrolami. Přesun používá stejný no-replace rename na jednom
filesystemu, bez copy fallbacku. Původní mount allowlist a ostatní preflight
podmínky zůstávají. Běžný E7 nyní používá
[METADATA_RENAME](V6_EXECUTION_MANIFEST.md#e7-metadata_rename-a-životnost-deskriptorů):
nečte payload videí a E3 v2/E7H v2 výslovně uvádí neprovedené obsahové ověření.
Původní FULL evidence je čitelná a cílené FULL ověření je volitelné. FD se
uvolňují po COMPLETE; průběžné kontroly se týkají aktivních cest, úplné metadata
brány zůstávají na hranicích workflow. SQLite drží jednu průběžnou projekci
s přesnými locator delty místo všech plných prefixů. Obsahová shoda videí se
v běžném režimu neprokazuje; writer exclusion, backup a snapshot jsou povinné.
Lokální funkční test je [test_v6_local_library.py](../tests/test_v6_local_library.py);
spouští se s `ANIMEDB_LOCAL_TEST_PARENT=/absolutni/trvaly/adresar` a ponechá
unikátní knihovnu i evidenci pro inspekci. Bez této explicitní volby se vynechá.
Oddělený layout ověřuje [test_v6_split_storage.py](../tests/test_v6_split_storage.py),
volitelně s `ANIMEDB_SPLIT_TEST_PARENT` pro zachování lokálních dat. Test dvou
nezávislých adresářů není důkazem skutečně odlišných zařízení. Historické E5A/E5B
single-action diagnostiky a ruční rollback zůstávají ve svém původním sousedním
scope; nejde o recovery API pro oddělenou E7 knihovnu.
Explicitní [produkční vstup do stejného E7](V6_PRODUCTION_REORGANIZATION.md)
otevírá existující knihovnu a lokální SQLite v9, vyžaduje approval přesných
canonical manifest bytes a fresh preflight a používá stávající runtime lock
a E6B výluku. Běžná aplikace má RO přístup role `NAS_SCAN_USER`; administrativní
worker používá izolovaný RW mount role `NAS_IMPORT_USER`, bez copy fallbacku. State/media
kontroly jsou oddělené a scratch CIFS allowlist se nemění.

Rootový IMPORT je rezervovaný, scanner/inventory jej neprocházejí a reorganizace
jej nepřijímá jako SOURCE/TARGET ani cleanup kandidáta. Již evidované IMPORT
locators vyžadují explicitní review místo SQL missing cleanupu. D04 QUARANTINE
zachovává potvrzené duplicate secondary i ID v Duplicates; directory cleanup
chrání IMPORT, Duplicates a systémové namespaces i při prázdném obsahu.
Subs chrání pouze skutečná potřeba canonical cílové struktury; nepotřebné
prázdné potomky i celé prázdné stromy navrhuje živý E7H snapshot.

E7H se provede po ověření původního post-state a před SCANNING → NORMAL.
Completion ověří původní E7F/E1 a cleanup chain, přesný directory-only delta,
finální DB i skutečný filesystem. Odstraněné directory entries doplní jen
v paměti pro původní post hash; manifest se nepřesealuje. Guard uchovává hash
cleanup evidence. NORMAL ověřuje historické pins vůči execution bindingu
a současný RO mount vůči stejnému server/share/podstromu, nikoli shodu živého
dev/inode dvou nezávislých pohledů.

Produkční běh E7/E7H na Nexusu byl schválen a dokončen 22. 11. 2026.
[Produkční closure](V6_PRODUCTION_CLOSURE_2026-11-22.md) uvádí výsledek,
ruční výluku, snapshot a návrat do RO. Každý další produkční běh
vyžaduje samostatné schválení, aktuální read-only inventuru, doložená
oprávnění a výluku writerů, ověřený RW mount a aktuální backup/snapshot.
Automatické resume, obecný produkční rollback a crash recovery nejsou
implementované.

Otevřené INFO-1 (možný fd leak při selhání `os.fdopen` po `os.dup` v E1)
a INFO-2 (možné zavření recyklovaného čísla fd v jednom regresním testu)
zůstávají nedořešené.
Podrobný [execution contract](V6_EXECUTION_MANIFEST.md) popisuje preconditions,
criticality, stale checks a hranici budoucího executor/recovery tasku.

### V6 physical layout review

Layout Review UI je záložka **Rozložení** na `/naming-review/layout`, vedle
**Názvy** na `/naming-review`. Hlavní navigace zůstává Pojmenování. Obě
záložky ukazují oddělené derived počty; společný status v knihovně a detailech
zahrnuje i layout práci a při ní odkazuje přímo do scope Rozložení. Naming Review semantics se nemění.

[Sdílený read model](../app/layout_review.py) vytváří frontu, applicable
kandidáty, doporučení a náhledy nad batch evidence. K vyřízení obsahuje jen
skutečná lidská rozhodnutí a stale choices; bezpečné shared/direct Season
defaults jsou ve Vše označené Odvozené. Vlastní metadata nikdy sama
nepotvrzují vlastní složku. Mini Dra nabídne celý sanitized PhysicalNaming,
Oresuki doporučené OVA a interview Special také Extras/Bonus bez změny typu.
MP, varianty a validní duplicate copies nezvyšují zobrazený logical count;
nejistá identita se ukáže jako neznámá, nikoli jako počet souborů.

Save/reconfirm/reset používají foundation service v caller-owned transakci.
POST znovu ověří current context, fingerprint a serverové kandidáty; root
owner nemůže potvrdit direct Season. GET je read-only. Fingerprint sleduje
basis, uloženou layout choice a applicability kandidátů, nikoli naming text,
metadata Romaji, provider count, filename nebo timestamps. Platné naming
přejmenování mění preview, nikoli layout potvrzení; naming problém má vlastní
odkaz do Názvy a fail-safe own-folder náhled. Žádný folder text se neukládá.
Reconfirm se nabízí jen pro stále použitelnou uloženou volbu; položka bez
použitelného rozložení odkazuje do Hierarchie místo prázdné volby.

Produkční DB používá schema v9 a obsahuje 32 potvrzených lidských
`PhysicalLayoutChoice`, actionable 0 a basis mismatch 0. Naming i Layout mají
uzavřenou actionable frontu. UI není target planner
a neprovádí žádné filesystem operace.

### Fyzická evidence a logická struktura

`CatalogCollection → CatalogTitle → Video` odděluje anime, jeho logickou část
a fyzický soubor. Title může představovat Season, Part, Film, OVA, Special
nebo doplněk; není ekvivalentem fyzické složky ani jedné epizody.
`Video.relative_path` identifikuje soubor. Logické přesuny nemění filename ani NAS.

V6.3-P1A je committed a používá `CatalogTitle.id` jako persisted logical
owner identity.
Rebuild intents, specs, projekce, apply i verification rozlišují existující
owner ID a deterministic plan-local handle nového title. Locator index vrací
0..N kandidátů; nejednoznačný lookup nevytváří membership a vyžaduje review.
V6.3-P1B je committed a produkční rollout v8→v9 je dokončený
(`user_version = 9`). `CatalogTitle.relative_root_path` je NOT NULL,
NON-UNIQUE s neunikátním lookup indexem; shared Season persistence je podporovaná
schema i runtime. Více persisted owners smí sdílet locator bez změny logické
identity. Rollout zachoval všechna title IDs a původní locator hodnoty,
včetně `.catalog-part-*`; žádné canonical cesty nebackfilloval.

Current grouping authority je `CollectionGroupingDecision.target_collection_id`
(FK) a `grouping_decision_titles.catalog_title_id` (relační selected-owner rows).
Legacy `target_collection_path`, `selected_title_paths_json` a jednotlivé
`title_path_snapshot` jsou pouze historie, nikdy runtime resolver key.
Produkční migrace zachovala 13 decisions a převedla 24 legacy refs na 18 current
title owner FKs a 6 history-only refs s NULL owner FK; target collection FK má
12 decisions. Převod použil pouze jednoznačně existující ownery. Šest historical
missing paths zůstalo zachovaných bez guessed successorů a bez current authority.
Nejednoznačný backfill migrace atomicky odmítne. Smazání title nebo target
collection nastaví příslušný FK na NULL a zachová evidence; nové objekty na
stejné cestě vztah neobnoví.
Smazání decision odstraní jeho reference rows. Explicitní nová/aktualizovaná
lidská rozhodnutí zapisují IDs, takže přejmenování locatoru autoritu nezmění.

Locator je evidence, nikoli canonical target container. Ten bude derived z
Naming + Hierarchy + Layout; žádný canonical path field ani backfill neexistuje.
Legacy series URL při více title kandidátech vrací 409; interní navigace používá
title ID. Virtuální title handles se při vytváření explicitně rezervují přes
existence lookup, bez globální uniqueness běžných fyzických locatorů.
V6.3-P2B [canonical parser core](../app/canonical_filename.py) je implementovaný.
Pure `parse_canonical_stem` a filename
adapter s explicitní lowercase extension vracejí immutable discriminated
Episode/Supplementary/Recap identity, oddělený Media Part a grammar version `v1`.
Episode číslo má explicitní `canonical` coordinate provenance; Recap používá
exact Decimal. Přijímá pouze podporovaný formatter language a sanitizovaný
prefix zachovává jako textovou evidence. Supplementary formatter je
non-injective: výsledek `unique/ambiguous/not_canonical` uchovává všechny platné
lexical alternatives v deterministic pořadí bez precedence. Schválený inverse
proto vyžaduje následné authoritative context resolution. Parser žádného
ownera neřeší ani nevytváří.
Běžný scanner má omezený scratch-only přechod po explicitně dokončené execution;
uzavřený read-only manifestový rescan zůstává samostatný. Oba kontrakty
popisuje sekce source filename výše. Obecný canonical context routing zůstává otevřený. Tolerantní legacy parser
zůstává beze změny. Existing membership/explicit selectors zachovávají owners;
nový soubor `... - S02P02E03.mkv` při ambiguous locatoru zůstává unresolved/review.
Naming/Layout choices zůstávají owner-ID based a čistá změna locatoru nemění
jejich basis. Read-only Target Planner D01–D06 foundation je implementovaný;
navazující execution foundations popisují sekce výše. Schválený produkční
běh je uzavřený a doložený v [closure](V6_PRODUCTION_CLOSURE_2026-11-22.md).
Fyzický purge zůstává otevřený.

Produkční DB po rollout: size `7213056`, mtime_ns `1791062165382571032`,
SHA-256 `907ca68f2fbac1b1fb61413c0c8128a719afbe9a3cfc6f898d0d3295aa6107de`.

Season a Part jsou různé strukturální údaje. `Part 2` není `Season 2`.
Více Season titles se stejným season číslem v collection vyžaduje unikátní
explicitní Part čísla; rozsahy epizod je samy nedoplňují. Legacy Cour je čitelný,
ale nenabízí se jako nová uživatelská jednotka. Generické `title` je technický
fallback inference, nikoli nová autoritativní ruční klasifikace.

### Ruční rozhodnutí, parser a presentation

- Úplný aktivní manual hierarchy snapshot má přednost před automatic poli,
  včetně explicitního `NULL` season/Part kontextu. Neaktivní hodnoty nejsou
  autoritou. Historicky neúplný snapshot je chráněn před destruktivním přepisem,
  ale není effective hierarchy ani verified; vyžaduje kontrolu. Numbering má
  pro aktivní neúplné legacy snapshoty omezenou kompatibilní projekci.
- Autorita výběru videí pro manual split je nezávislá na výsledném assignmentu:
  explicitní rozsah, filename pattern nebo `ManualSplitRuleVideo`. Samotné
  `Video.catalog_title_id` se na selector automaticky nepovyšuje. Rozsah a
  filename pattern jsou autoritou nad celou collection, proto obsah, který
  nepokrývají, vyžaduje review. Explicitní `ManualSplitRuleVideo` je autoritou
  pouze nad konkrétně vyjmenovanými videi: chrání jejich ruční assignment, ale
  collection do manual-split režimu sám nepřepíná a po budoucích souborech
  shodu s pravidlem nevyžaduje. Při odebrání posledního explicitního selectoru
  se uvolněný assignment ještě před commitem finalizuje, a to výhradně použitím
  jediného už existujícího title na vlastní kanonické cestě videa. Pokud by
  assignment vyžadoval domněnku nebo založení nové `CatalogCollection` či
  `CatalogTitle`, zůstane video unassigned a jde do review; odebrání lidské
  autority nikdy nezakládá novou strukturu. Jiný selector, collection-scope
  range/pattern i chráněný manual hierarchy snapshot nad vlastním dosavadním
  zařazením videa mají dál přednost. Uvolněná videa se finalizují nad neměnným
  snapshotem právě zasažených ID, ne nad živou ORM relationship, kterou write
  současně mění.
- Strukturální autorita a membership autorita jsou oddělené osy. Manual
  hierarchy snapshot chrání strukturu a umístění svého vlastního title, a proto
  potvrzený merge nebo přesun přežije automatickou rekonstrukci. Sám o sobě
  ale není důvodem přiřadit do toho title jiné video nalezené pod jeho cestou:
  membership vzniká jen z explicitní autority, z chráněného dosavadního
  zařazení videa, nebo z jednoznačné path inference. Nejednoznačnost je review,
  ne automatický odhad.
- `Video.file_type` je uložená parserová klasifikace. Obecný effective typ má
  prioritu video manual → konkrétní filename/raw typ → supplementary kontext
  title. Bonus/Extras container proto nezakrývá konkrétní Special/OVA/OP evidence.
  Detail videa nabízí „Typ obsahu“ nad existujícím `content_type_manual`,
  včetně Episode a Film; „automaticky“ odstraní pouze tuto ruční autoritu.
- Raw filename/parser evidence se nepřepisuje jen kvůli presentation nebo
  ručnímu rozhodnutí. Effective resolvery čtou autority; scanner/migrace mohou
  v určeném write workflow aktualizovat automatickou evidenci a projekce.
- Manual display title má přednost. Společné title/collection resolvery
  respektují Romaji/English/Native preference a vlastní konzervativní fallbacky;
  název supplementary child části nepřejmenuje běžnou hlavní collection.
- `sort_order_manual` znamená explicitní uživatelský override, nikoli kopii
  automatického pořadí. Existující legacy hodnoty se bez doloženého původu nemažou.

### Nezaměnitelné osy

| Osa | Současný význam |
| --- | --- |
| Typed local ordinal | Lokální identita v namespace `(CatalogCollection, authoritative structural context, effective video type)`; Preview/PV namespace sdílejí. Není automaticky providerové číslo. |
| Media Part | Ručně určený fyzický segment jedné logické položky, `Video.media_part_number`. |
| Video variant | Ručně potvrzená release/content skupina jednoho title; její reprezentace konkrétní epizody sdílí stejnou logickou identitu. |

Supplementary ordinal, Media Part a variant jsou tři různé osy.
Ani jedna sama nenahrazuje zbývající dvě ani neprokazuje duplicitu.
Stejně tak candidate metadata není confirmed metadata a `not_required`
není chybějící ani ručně potvrzená metadata.

## Hierarchy workflow

Scanner a compatibility rekonstrukce dokončují hierarchii společným evaluatorem;
hierarchy write akce používají shared finalization po změně členství, struktury
a číslování. Stabilní startup bez potřebného upgradu tuto práci neopakuje.
Rebuild má oddělený snapshot/plan/apply a kontrolu zastaralého plánu; není to
fyzický přesun médií. Konfliktní manual selectors se neřeší „prvním matchem“.

Evaluator odvozuje collection status a poznámku: blocking issue znamená
review/conflict; bez něj je collection verified jen s úplnou manual authority
všech jejích titles, jinak automatic. Derived supplementary review je navíc
read-only vrstva, proto samotný uložený status nevystihuje celou review frontu.

Manual collection merge/přesun uchovává persistentní grouping authority.
Změna parent collection obnovuje automatic strukturu závislou na kontextu,
nepřepisuje complete ani chráněnou incomplete manual authority. Explicitní
akce přepočtu automatic hierarchy řeší změněný kontext, ne čtení stránky.

Bezpečná direct-root řada od E1 může založit automatic S1; existence jediného
title sama nestačí. Pro automatickou souvislou direct-root řadu bez chráněné
manual authority je 15–24 standardních epizod soft warning a více než 24
safety review. Délka nikdy sama nevytváří hranici sezóny; supplementary obsah
se do tohoto profilu nepočítá.

Hierarchy Review ukazuje pracovní frontu strukturálních/numbering problémů,
návrhy grouping a globálně nezařazená videa. Chybějící či nekonzistentní řetězec
Video → Title → Collection je problém i mimo fyzický root. `/unassigned-videos`
řeší logické přiřazení; `/root-videos` je nezávislý inventář fyzického rootu.

Derived supplementary review doplňuje uložený hierarchy stav o chybějící
ordinaly v opakovaných typech, kolize a porušené duplicate identity. Čtení
nepřepisuje `hierarchy_status`, manual snapshot ani verified timestamp.

Neblokující návrh **Pravděpodobně doplňkový obsah** je nápověda pro automatické
nebo nepotvrzené zařazení explicitně označeného supplementary videa. Potlačí jej
ruční typ obsahu videa, title s kompletním manual snapshotem shodného typu, nebo
lidské umístění: title s kompletním manual snapshotem spolu s explicitním
selectorem (`ManualSplitRuleVideo`) právě tohoto videa do něj. Při rozdílném typu
samotné verified title či collection nestačí, protože video mohlo do ověřené
struktury přibýt automaticky. Subtype videa a typ title/kontejneru jsou oddělené
osy a nemusí se shodovat (např. OVA ve Specials, PV v Bonus).

Dolní sbalený index **Všechna anime** obsahuje reálné collections s evidovanými
videi, nikoli prázdné placeholdery či technický root `.`. Je navigací nezávislou
na horní frontě: vyřešené anime zůstává dostupné přímým odkazem do review detailu.
Řadí se podle display názvu, filtruje klientsky case-insensitive/NFKC a ukazuje
počet zobrazených položek. Sdílená badge precedence je:

1. aktuální hierarchy/numbering nebo derived supplementary problém → **Vyžaduje kontrolu**;
2. existující neblokující upozornění na délku → **Zvláštně dlouhá sada epizod**;
3. uložená verified hierarchy bez těchto problémů → **Ověřeno**;
4. jinak → **Automaticky OK**.

## Číslování a doplňkový obsah

### Epizody, duplicity a varianty

Standardní `LogicalEpisodeIdentity` je `(CatalogTitle, season_episode_number)`.
Není to samostatná persistentní Episode tabulka. Lokální, season, absolute
a external čísla nejsou zaměnitelná; canonical pole jsou řízené projekce
z numbering autority a lokální evidence. Ruční číslo/numbering režim mají
své explicitní workflow včetně náhledu hromadné opravy. Sekvenční numbering
seskupuje úplné Media Parts podle jejich ordinálů uvnitř již známé logical
identity, nikdy podle pořadí filename. Více variantních lanes spojí pouze tehdy,
když mají všechny přesně stejnou množinu již známých logical identities; bez
takového důkazu preview i apply operaci odmítnou místo pozičního odhadu.
Standardní Episode musí mít logical episode number vždy, i jako singleton;
chybějící číslo vyžaduje review. Toto pravidlo nemění strukturální čísla
Season/Part/Cour.

Explicitní Part (`SxxPyyEzz`) používá po ručním potvrzení
`numbering_mode=part_local` vlastní standardní namespace E01..EN uvnitř svého
`CatalogTitle`. V tomto režimu `episode_start_offset` znamená offset zdrojového
(filename) číslování, nikoli absolutní osu; ruční číslo videa je přímo
Part-lokální. Samotné přiřazení či potvrzení Part struktury čísla nemění;
Part-lokální číslování je samostatný náhled a potvrzení nad jednoznačnou souvislou
řadou současných logical identities. Mezera, kolize, nekompatibilní ruční číslo
nebo Recap vyžadující převod jsou Review. Absolutní číslo zůstává odvozenou
informační projekcí z bezpečně známých počtů předchozích canonical titulů, jinak
prázdné; není canonical identitou ani podkladem názvu souboru.

`duplicate_of_video_id` je zachovaná ruční evidence potvrzené duplicity, nikoli
sama důkaz její současné effective platnosti. Shared resolver rozlišuje `VALID`
(obě současné identity jsou známé a shodné), `INVALID` (současná data prokazují
rozpor nebo chybí primary) a `UNKNOWN` (identitu nelze bezpečně ověřit). Pouze
`VALID` secondary se kolabuje a nezvyšuje logical/variant/completion count.
`INVALID` i `UNKNOWN` zůstávají aktivní a ruční evidence se nemaže; první je
konflikt, druhý review bez automatického odhadu. Nevzniká automatická náhrada
primary ani mazání souborů.

Pro nečíslovaná supplementary videa je samostatné explicitní potvrzení
fyzických kopií téhož obsahu. Secondary ukládá
`duplicate_confirmation_kind=unnumbered_supplementary_same_content` vedle
`duplicate_of_video_id`; samotné `suspected` zůstává jen poznámkou. Resolver
vazbu uzná pouze při současné shodě title, collection, typu a strukturálního
kontextu, bez konfliktního ordinalu, varianty nebo Media Parts. Při pozdější
změně evidence vazba zůstane uložená, ale přestane kolabovat logical count a
vrátí se do Review. Běžné duplicity nad známou identitou se nemění.

`VideoVariantGroup` je ruční skupina v rámci title, s volitelným release source
a content variant. `NULL` assignment je neurčeno, ne implicitní výchozí varianta.
Různé potvrzené skupiny mohou reprezentovat jednu epizodu; neoznačené či
nevysvětlené opakování uvnitř identity vyžaduje review. Parserové TV/UC/A/B hinty
jsou návrhy, ne autorita. Assignment je vratný; přesun videa do jiného title
nepřenáší cizí variant group.

Media Part rozděluje fyzickou reprezentaci, nikoli title/Season. Úplná ruční
sada 1..N může tvořit jednu logickou supplementary položku; mezery a opakování
segmentů mají diagnostiku. `OVA P1/P2` s Media Part autoritou samo neprokazuje
dva OVA ordinaly. U známých supplementary identit se segmenty posuzují uvnitř
konkrétního ordinalu a potvrzené varianty.

Effective content type Recap smí existovat pouze v authoritative Season
structural contextu. Je to nestandardní doplněk, ne běžná epizoda, a jako jediný
effective content type smí používat fractional chronologickou pozici. Ruční
desetinná pozice je přesně uložena v desetinách, nezvyšuje standardní logical
count ani se nezaokrouhluje do integer epizodní osy. Ruční pozice má přednost
před přesnou parserovou fractional hodnotou (např. 5.5, 24.9 či 24.25);
parserová přesnost se nezkracuje. Jde o chronologickou identitu, nikdy o
typed ordinal, a počet Recapů ji nepřečísluje. Episode používá integer logical
episode number; ostatní non-Episode typy používají integer typed ordinal,
případně podle současných multiplicity pravidel žádný.

Pokud uživatel raw/parser Recap explicitně ručně překlasifikuje na Bonus nebo
jiný non-Recap typ, raw evidence zůstává zachována, ale fractional Recap
numbering už není effective. Structural assignment nebo move samo o sobě není
content classification: nemění `Video.content_type_manual` ani automaticky
nemaže fractional manual authority.

### Supplementary ordinal

Společný resolver v `app/supplementary.py` pokrývá všechny canonical non-episode
video typy z `VIDEO_CONTENT_TYPES`, včetně Film, Bonus, Menu a explicitního Other.
Chronologicky očíslovaný Recap je vyňat; Recap bez takové pozice používá obecné
pravidlo multiplicity. Existující Recap editor zapisuje chronologickou pozici.
Raw Other je také parserový fallback: bezpečně rozpoznaná běžná epizoda v hlavní
části zachovává episode semantics a nezařazené zero/fractional/A-B zachovávají
svou nonstandard diagnostiku. Nerozpoznaný obsah v hlavním kontejneru zůstává
review problémem; explicitní Other (video nebo kontejner) používá typed namespace.

Ruční video klasifikace a explicitní použitelné číslo mají přednost. Jinak je
potřeba bezpečná filename evidence odpovídajícího typu; broad Bonus/Special
kontejner přesný marker nezakrývá. Pouhé `Episode 14` přesunuté pod OVA není
automaticky OVA14. Čísla se nevymýšlejí z pořadí, abecedy, počtu souborů ani
z metadat. Rozpoznané TV/A/B suffixy nevytvářejí variantní autoritu.
Parserový Special05 se po ruční změně typu na Bonus nestává Bonus05.
Teprve kompatibilní evidence nebo explicitní manual ordinal 5 vytvoří Bonus05;
raw typ a filename evidence přitom zůstávají dostupné v detailu.

Ordinal je povinný až při 2+ distinct logical identities stejného effective
typu a authoritative structural contextu uvnitř collection, i napříč supplementary
titles téhož kontextu. Singleton může zůstat
bez čísla; existující bezpečný parser/manual ordinal se nemaže. Preview/PV
sdílejí namespace, OP a ED mají oddělené.

Structural context přebírá attachment z `CollectionPresentation` nad effective
hierarchy: hlavní Season/Part/Cour/title je vlastním kontextem, připojený doplněk
přebírá identitu této hlavní části. Pouhá shoda ordinalu nebo názvu souboru
není attachment. Současná projekce připojuje supplementary title jen při právě
jedné hlavní části odpovídající effective season contextu; chybějící či nejednoznačný
attachment zůstává v anime-level/root namespace dané collection. Nový season/part
odhad nevzniká. Complete manual snapshot má přes effective properties přednost;
neúplná historická pole nejsou effective ruční autoritou.

Multiplicity i collision review používají společný inventory: potvrzené
duplicate secondary nezvyšují count, různé potvrzené varianty známé identity a
úplné Media Parts téže identity tvoří jednu položku. Úplná nečíslovaná sada
Media Parts uvnitř jednoho title může být singleton. Samotné variant groups
bez společné identity ani neúplné segmenty nejsou důkazem totožnosti.
Stejný ordinal ve dvou různých structural contextech není kolize. Ve stejném
kontextu se posoudí společná identita i napříč supplementary titles; úplnost
segmentů ověřuje shared `media_part_total` před multiplicitou a collision review.
Variant groups z jiného title nejsou vysvětlením společného ordinalu. Missing ordinal při
multiplicitě, nevysvětlená kolize a neplatná duplicate vazba vyžadují derived
review bez zápisu hierarchy statusu. Detail videa a Hierarchy Review používají
stejnou structural namespace projekci v rámci collection. Metadata count nadále vyhodnocuje scope
konkrétního title; přísný inventory při nejasnosti vrací neznámý logical count.
Absence review u singletonu není sama důkaz připravenosti pro budoucí rename.

## Metadata

### Vyhledání, kandidáti a potvrzení

AniList je implementovaný provider pro search/fetch. Výsledky se uchovávají
jako kandidáti s evidence breakdownem, možností odmítnutí a ručního potvrzení.
Score je pomocná confidence s pevným maximem, nikoli pravděpodobnost ani
automatická autorita. Neznámá evidence se odlišuje od shody a konfliktu.
Batch search kandidáty hledá, nepotvrzuje je.

Potvrzení metadata completion vyžaduje `linked_manual` a aktivní primární
ruční `ExternalTitleLink` s `verified_at`; samotný status, candidate nebo uložený
metadata payload nestačí.

`ExternalTitleLink.lifecycle_state` popisuje současný vztah potvrzené vazby
k title: `active` (jediná metadata authority, vždy `is_primary`), `superseded`
(nahrazena explicitním potvrzením jiné vazby), `unlinked` (explicitně odpojena
bez náhrady) a `legacy_historical` (non-primary vazba z doby před lifecycle;
její historická příčina se neodhaduje). `is_manual` a `verified_at` zůstávají
faktickou evidencí dřívějšího potvrzení. Historické vazby se nemažou a nedodávají
completion, refresh, provider count, konflikt ani primary presentation; opětovná
volba téže identity reaktivuje stejný row. Metadata split přesouvá aktivní row
beze změny lifecycle. Odmítnutí kandidáta zůstává samostatnou osou
`MetadataCandidate.rejected_at`. Authority určuje sdílený resolver
v `app/metadata/link_lifecycle.py`.

Service spravuje link, normalizovaný `TitleMetadata`,
obnovení, odpojení a lock. Lock brání běžnému refreshi/přepsání bez příslušného
explicitního potvrzení. Metadata se nepoužívají k tichému přepsání ruční hierarchy.
Změna existence potvrzeného metadata payloadu nebo jeho `episode_count` je
současně změnou numbering evidence: metadata service proto ve stejné transakci
spustí shared finalization právě owning collection. Změna synopsis, artworku
nebo provider identity při stejné existenci payloadu a stejném countu tuto
projekci nespouští.

### Requirement a completion

`metadata_requirement_manual`: `NULL` = automaticky, `required` = vyžadována,
`not_required` = nejsou vyžadována. Manual rozhodnutí má přednost.
Automatická výjimka platí pouze pro neprázdný title, jehož všechna videa mají
přesný typ OP/ED/NCOP/NCED/Menu/CM; video manual přebíjí raw typ, broad title
kontejner tuto úzkou policy nemění. Film/OVA/Special/Bonus/Preview ani směs
standardních epizod s technickým obsahem tuto výjimku samy nezískávají.

Presentation rozlišuje potvrzeno / not_required / chybí. Potvrzená vazba má
přednost i při `not_required` a nemaže se. Collection má **Metadata OK**, pokud
jsou resolved všechny titles s videi; prázdné titles nevstupují do aggregate.
Výchozí fronta Metadata Check obsahuje required části bez potvrzení,
„Všechny části“ zachovává inspekci a batch hledání resolved části přeskakuje.

### Count/range není totéž co completion

Candidate i potvrzený detail používají společnou lokální count evidenci:
standardní logical identities, bezpečné supplementary identity nebo jednu
položku z úplné sady Media Parts. Duplicity, varianty a Recap standardní počet
nezvyšují. Supplementary count má také konzervativní legacy/singleton fallbacky;
nejde o V6 ordinal authority. Ambiguita se nemá vydávat za jistou shodu.

Detail vysvětluje fyzický versus logický počet a odlišuje neutrálně vysvětlený
rozdíl od warning. Provider count může zahrnovat Episode 0 či Special, který
je lokálně samostatný; není autoritou pro přepis číslování.
Metadata split má samostatný přísnější gate: potvrzená vazba, jednoznačná
souvislá lokální řada a bezpečný přesný subset. Vyžaduje preview a další
potvrzení; rozděluje DB title a vazby, nikdy fyzické soubory.

### Artwork a chyby provideru

Cover URL přichází z title metadat. Existující download/cache workflow vytváří
lokální originál a thumbnail s kontrolou typu/velikosti a atomickým publikováním.
Thumbnail presentation používá primary cover a bezpečný `/artwork/` mount; nepoužitelný,
chybějící či mimo cache mířící thumbnail vede na placeholder, ne nový download.
Collection vybírá první použitelný primary cover v hlavními částmi prioritizovaném
strukturálním pořadí, poté může použít jinou část. Detail části používá její
vlastní primary cover, nikoli automatický collection fallback.

AniList klient rozlišuje HTTP 429 (rate limit, kladný celočíselný Retry-After
v sekundách, je-li dostupný), známý temporary-disabled GraphQL payload při
HTTP 403 (dočasná nedostupnost AniListu) a obecné HTTP/network chyby.
Jiný 403 není automaticky globální outage. GraphQL `errors` i při HTTP 200
jsou chybou; UI dostává bezpečnou zprávu, ne raw exception či stack trace.

## Media Check

`VideoLanguageProfile` odděluje audio a subtitle fakta. Audio rozlišuje
Japonštinu, pouze angličtinu, jiný známý jazyk, neznámý jazyk a skutečnou absenci
audio stopy. Chybějící JP samo není chyba. CZ/SK dostupnost může doložit interní
stream, kompatibilní externí asset nebo ručně ověřený CZ/SK hardsub.
Pouze interní EN slouží jako fallback; externí EN je technická evidence.

Media Check nad fakty vede požadavek a nullable ruční workflow externích CZ/SK
titulků `seeking` (Sháním) a `unavailable` (Neexistují). Bezpečný scanner
`automatic_match` je faktická dostupnost bez další lidské práce; neposouzený
kandidát je jen možnost k posouzení. Pozitivní CZ/SK evidence má před markerem
faktickou přednost a `unavailable` s pouhým kandidátem zůstává uzavřené.
Scanner, kandidát, nekompatibilita, návrat na neurčeno ani jiný jazyk marker
nemažou; oba ukončí jen ruční potvrzení CZ/SK titulku jako kompatibilního pro
dané video, ve stejné transakci. Rozpor markeru s nalezenou evidencí je
odvozené upozornění bez uloženého stavu: u `seeking` výrazné s přímým
„Potvrdit kompatibilitu“, u `unavailable` pouze INFO. Výchozí pracovní fronta
„Titulky k vyřízení“ spojuje faktickou mezeru se Sháním reconciliation
a stejné pravidlo řídí souhrnné Media badge; faktický filtr „Doplnit CZ/SK“
se nemění. Pouze secondary s aktuálně `VALID` duplicate relation nevytváří
další povinnou completion jednotku; `INVALID` a `UNKNOWN` evidence zůstává
samostatnou completion položkou a jiné fyzické reprezentace se rovněž
posuzují samostatně.

Úzká OP/ED/NCOP/NCED policy nevyžaduje titulky a unknown audio je zde neutrální;
skutečná absence audia (`no_audio`) zůstává problémem. Video manual klasifikace je první autorita,
jinak přesný raw OP/ED/NC subtype předchází broad title kontejneru. Toto není
plošné „supplementary nepotřebuje titulky“ ani změna obecné content klasifikace.

`ExternalSubtitle` je fyzický asset podle `relative_path`, bez legacy vlastníka
`video_id`. M:N compatibility k jednotlivým Videos má stavy `automatic_match`,
`confirmed_compatible`, `confirmed_incompatible`; chybějící row je neurčeno.
Pouze první dva poskytují dostupnost. Ruční rozhodnutí přebíjí automatický
match; jeho zrušení obnoví platnou automatic evidenci, jinak unknown.
Kompatibilita se automaticky nepřenáší mezi BD/TV, A/B ani known/NULL variantami.
Unresolved workflow umožňuje preview a ruční přiřazení, ne přesun subtitle souboru.
Smazání Video odstraní jeho compatibility rows, nikoli sdílený fyzický asset.
Asset bez relationship zůstává evidencí, ne pokynem k automatickému mazání.

Sdílená normalizace v `catalog.py` podporuje běžné ISO aliasy a zachovává
dosavadní interní kódy, např. `cs`, `ja`, `deu`, `kor`, `zho`. Display resolver
přidává české názvy: např. **CZ – Čeština**, **JA – Japonština**, **KO – Korejština**,
**ZH – Čínština**, **? – Neznámý jazyk**. Používají jej jazykové selecty,
audio/internal/external detail a compatibility UI; kompaktní badge mohou
zůstat krátké. Hodnoty formulářů a URL se kvůli labelům nemění. Audio i již
existující interní subtitle stopa mají nullable ruční language override;
external subtitle má stejnou autoritu na úrovni sdíleného assetu. Override
přebíjí efektivní prezentaci, nikdy scannerem zjištěný raw/normalized záznam,
a jeho vymazání vrací detected hodnotu.

## UI a navigace

- Hlavní katalog seskupuje aktivní collections, nabízí search, sort a současné
  filtry. Hierarchy, Metadata a media/translation informace mají různé významy.
- Katalogový pracovní přehled dává název, lokální thumbnail a odvozené badge
  Hierarchie, Média a Metadata do čtyř čitelných sloupců; počty a technická
  cesta jsou rozbalitelné. Hierarchy badge používá stejný read-only resolver
  jako Hierarchy Review, metadata existující completion aggregate a media
  existující Media Check evaluátor. Ověřeno, Auto OK, Review, Konflikt a
  neblokující informace zůstávají vizuálně odlišné.
- Collection detail skládá hlavní části a supplementary skupiny. Doplněk se
  vnoří jen při jednom přesném matchi effective season čísla; chybějící nebo
  nejednoznačný match zůstává anime-level. Jednoznačná jediná část může otevřít
  přímo title detail, aniž zmizí anime-level sourozenec.
- Hierarchy Review je strukturální pracovní fronta i přímý navigační index.
  Metadata Check a Media Check jsou samostatná workflow, nikoli další hierarchy statusy.
- `/titles/{id}` je read-only přehled effective stavu. Tři sdílené statusové
  badge vedou do title-scoped editorů Hierarchie, Metadata a Média; běžná
  authority se na katalogovém detailu neupravuje.
- Title-scoped Hierarchy Edit vlastní typ části, číslování, content type,
  Media Part, varianty, duplicity a membership/confirmation workflow.
  Globální Hierarchy Review zůstává strukturální pracovní frontou. Nabízí
  lokální uložení a atomické „Uložit všechny změny“
  pouze pro úpravy existujících variant groups a ruční pozice Recapu. Dávka
  používá stejné domain helpers jako lokální uložení a jediný commit; příkazy,
  náhledy, potvrzení a destruktivní akce do ní nepatří.
- Title-scoped Metadata Edit vlastní requirement, provider vazbu, kandidáty,
  artwork, lock/update/unlink a metadata split. Po potvrzení metadata vazby
  standardně ukazuje potvrzená
  metadata a výběr ostatních kandidátů zavře. „Změnit metadata“ pouze otevře
  uložené kandidáty; provider search spouští až samostatná akce a první POST
  přesměruje přímo na viditelné výsledky.
- Title-scoped Media Edit zobrazuje všechna videa části. Jedno atomické
  preview/confirm/save mění přesně určené audio a internal-subtitle stopy,
  hardsub a ruční CZ/SK workflow marker. External subtitle language zůstává
  samostatný asset-level zápis. `None`, `seeking` a `unavailable` se prezentují
  jako Neurčeno, Sháním a Neexistují; „Mám“ je pouze factual derived stav.
- Hromadný editor je jeden sticky toolbar nad Media Edit seznamem. Prázdná hodnota znamená
  „Neměnit“. Bulk language změna pokračuje pouze tehdy, když každé vybrané
  video má přesně jednu stopu daného druhu; nula nebo více stop odmítne celou
  dávku před potvrzením. Každé odmítnutí popíše důvod, problematické položky a
  bezpečný další krok; partial update se neprovádí.
- Katalog má malé 44px portrait thumbnails. V collection detailu je artwork
  u všech `CollectionPresentation.primary_parts` a navíc anime-level Film/OVA/Special.
  Podřízené Film/OVA/Special ani běžné extras nemají cover, placeholder či prázdné
  odsazení. Jde o presentation roli, ne rozšíření main-content taxonomie.
- Sdílené thumbnail makro používá rezervovaný box, `object-fit: cover`,
  dekorativní `alt=""`, neutrální placeholder a lazy loading. Layout a dlouhé názvy
  se přizpůsobují menším viewportům. Nativní rozbalování je ovladatelné klávesnicí.

## Výkon a bezpečnostní invarianty

- GET routes a presentation resolvery neprovádějí semantic writes; odvozený
  badge, count či filtr nepersistuje nové business rozhodnutí.
- Načítání používá batch/eager loading a request-local indexy. Počet dotazů
  nesmí růst po jednom dotazu na video/title/collection; select-in dávky nejsou N+1.
  Count/presentation resolvery pracují s předem načtenými daty.
- Artwork používá dávkově načtené vazby a kontroly konkrétních lokálních cest,
  nikoli filesystem glob či HTTP lookup pro každý řádek. Language labels jsou
  čisté in-memory lookupy. Žádný presentation GET artwork nestahuje.
- Regresní suite pokrývá semantic snapshoty/SQL DML na GET, bounded query růst,
  parser/index práci, parity scan/migrace/rebuild, manual authority a responsive UI.
  Přesné průběžné počty testů nejsou součástí tohoto stavového dokumentu.
- Scanner je write workflow s kontrolou dostupnosti knihovny před/průběžně/po
  průchodu. Výpadek vede k rollbacku, prázdný výsledek neospravedlňuje vymazání
  katalogu a velký úbytek vyžaduje explicitní potvrzení DB cleanupu.
- Produkční DB je při agentní práci bez povolení read-only. Startup aplikace
  může provést migraci, proto není vhodný pro čistě read-only audit DB.
  Testy a experimenty patří do dočasných databází. NAS se automaticky nemění.
- Potvrzená logická změna ani duplicita nepovoluje fyzický zásah do médií.
  Současný kód rename planner neobsahuje; požadavky na budoucí fyzické operace
  jsou v [ROADMAP](ROADMAP.md), schválená naming pravidla
  v [V6_NAMING_CONTRACT](V6_NAMING_CONTRACT.md).

Kontrolní opory: [performance invariants](../tests/test_performance_invariants.py),
[hierarchy pipeline parity](../tests/test_hierarchy_pipeline_parity.py),
[supplementary identity](../tests/test_supplementary_ordinals.py) a
[metadata completion](../tests/test_metadata_completion.py).

## Současná omezení a nevyřešené oblasti

- Completeness: konkrétní vydání One Punch Man u jednoho CZ externího
  titulku `confirmed_no_match` zůstává k případnému ručnímu posouzení.
  Samostatné OVA, Special a Bonus nejsou součástí povinného sledování
  úplnosti; automatické hledání nových sezón a pokračování patří do V7.5.
  [ROADMAP](ROADMAP.md#v65-h--ostatní-odložené-položky)
- AniList search/fetch a cover cache fungují, ale provider `fetch_relations`
  a samostatné `fetch_artwork` jsou neimplementovaná rozhraní. Neexistuje
  automatické propojení celé franchise podle provider relations.
- Provider episode count nemusí odpovídat lokálnímu standardnímu scope.
  Referenční systémový případ je HERO s Episode 0 zahrnutou v provider count,
  zatímco lokálně je oddělená; obdobné Special/shorts případy nelze opravit
  pouhým porovnáním fyzického počtu. HERO řeší ruční potvrzení pokrytí H2;
  zbylé doplňky mimo povinné sledování se nepotvrzují automaticky.
- `covered-by-parent` není implementováno. `not_required` řeší metadata workflow,
  nepřičítá child k parent count a nepotvrzuje úplnost knihovny.
- Supplementary singleton bez čísla, neurčené varianty a nejednoznačný season
  parent mohou být legitimně zachované neznámé údaje; aplikace je nedoplňuje
  heuristikou kvůli zelenému badge nebo přípravě filename.
- Existuje read-only Target Planner pro V6 reorganizaci; importní discovery
  planner není implementovaný. Technické ověření výsledku zůstává ve V6,
  uživatelská Completeness stránka je V6.5 a pokročilý Release Tracking V7.5.
  Read-only identity inventory není povolení k přesunu.

Produkční backlog zde není odhadován z historických počtů. Datované podklady:
[classification audit](CONTENT_CLASSIFICATION_AUDIT_2026-09-02.md),
[metadata completion audit](METADATA_COMPLETION_AUDIT_2026-09-05.md),
[původní ordinal audit](SUPPLEMENTARY_ORDINAL_AUDIT_2026-09-05.md) a
[navazující candidate re-audit](SUPPLEMENTARY_CANDIDATE_REAUDIT_2026-09-05.md).
Popisují své tehdejší snapshoty; nejsou seznamem dnes otevřených chyb.
