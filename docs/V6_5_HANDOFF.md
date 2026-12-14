# AnimeDB V6.5 — předávací dokument

Tento dokument předává aktuální práci ve V6.5 a zachovává kontext uzavření V6. Před prvním návrhem zkontrolujte
[ROADMAP](ROADMAP.md), [PROJECT_STATUS](PROJECT_STATUS.md) a živý stav
[GitHub main](https://github.com/Mihra-cz/anime-db/tree/main).

## Aktuální předání — 14. 12. 2026

**V6.5-E je uzavřená.** Nexus běží na
`6a9cfd23d31a10e2bfb4be458c493d39667b49b5` s image `anime-db:v6-6a9cfd2`
(linux/arm64) a Approved V2 `generation-2cc4f7f61f08600268404f0e`. Nasazení
14. 12. 2026 prošlo (PASS) s odstávkou 112 s a bez rollbacku. Schema v9,
integrita OK, 0 porušení FK, bez migrace; živá SQLite měla před změnou, po ní
i po CSV GET stejný SHA-256. Guard NORMAL, NAS CIFS RO, RW mount odpojený,
koordinátor neaktivní. SHA katalog 5 737 / 5 737, hash worker i timer
neaktivní, timer `disabled`. `/health`, `/`, `/completeness`
a `/catalog/export.csv` vrací HTTP 200 a NexusSTAT hlásí `ANIMEDB OK`.
[Produkční checkpoint](PROJECT_STATUS.md#nexus-po-v65-e--14-12-2026)

**CSV export katalogu je v produkci.** Tlačítko **Exportovat katalog do CSV**
stáhne jeden řádek na anime kolekci s devíti schválenými sloupci. Produkční
soubor má 164 řádků pro 164 kolekcí. Prázdná buňka v počtu značí neurčitelný
počet, nula skutečnou absenci; v produkci žádná prázdná buňka není. Řádek
CSV sčítá celou kolekci, Completeness eviduje jednotlivé části (211), takže
HERO zůstává v Completeness 13/13 Kompletní.

**Předchozí release pro návrat** je `716a308` s image `anime-db:v6-716a308`.
Obě verze používají schema v9 a podporují tabulku H2.
[Aktualizace release](../deploy/nexus/docs/RELEASE_UPDATE.md)

Další práce: krátké předimportní technické posouzení → skutečné zjednodušení
ovládání B → dokumentační uzavření V6.5 → zahájení V7.
[Oficiální pořadí](ROADMAP.md#pořadí-navazující-práce)

## Předání po H3-FIX — historický stav k 13. 12. 2026

**V6.5-H je uzavřená.** Nexus běžel na
`716a308c50c90f449ed498251e5145ac5a699008` s image `anime-db:v6-716a308`
a Approved V2 `generation-63daf7224f8d475c0b8a4e0a`. Schema v9, integrita OK,
0 porušení FK, SQLite beze změny a bez migrace. Guard NORMAL, NAS CIFS RO,
RW mount odpojený, koordinátor neaktivní. SHA katalog 5 737 / 5 737, hash
worker i timer neaktivní, timer `disabled`. `/`, `/health` a `/completeness`
vracely HTTP 200 a NexusSTAT hlásil `ANIMEDB OK`.
[Produkční checkpoint](PROJECT_STATUS.md#nexus-po-v65-h3-fix--13-12-2026)

**H1, H2, H2-PERF a H3-FIX jsou dokončené a nasazené.**

- **H1** sjednotila souhrny Completeness. Produkce má 211 částí: 205
  kompletních, 6 nekompletních, 0 k ověření a 24 chybějících standardních
  epizod. Stránka ukazuje „Nekompletní sezóny a části (6) · Chybí 24 epizod“
  a homepage používá stejnou sémantiku. Ručně kompletní část se do souhrnů
  nepočítá, automatické mezery zůstávají v detailu.
- **H2** ukládá ruční autoritu úplnosti. HERO má 12 standardních epizod
  a 1 ručně potvrzený Special, tedy 13/13 a stav Kompletní.
- **H2-PERF** oddělila běžné zápisy H2/D2 od úplného historického V6 guardu.
  Guard zůstává pro relevantní operace reorganizace.
- **H3-FIX** stabilizovala ruční rozhodnutí při kosmetické aktualizaci
  metadat, opětovném potvrzení stejné vazby AniList a přidání samostatných
  doplňků. Po skutečné změně věcného rozsahu se rozhodnutí H2 deaktivují
  a návrat hodnoty je neobnoví. Sémantika je ověřena synteticky; produkce
  prošla smoke testem bez POST a bez změn metadat.

**Historické nálezy jsou vyhodnocené.** 16 CZ `confirmed_no_match` je
konzistentní evidence (12 chybějících standardních epizod, 3 OVA, 1 One Punch
Man k případnému ručnímu posouzení). Z 11 providerových rozdílů je 6 skutečně
nekompletních sezón, HERO vyřešilo H2 a 1 Bonus se 3 OVA jsou mimo povinné
sledování. Samostatné OVA, Special, Bonus a shorts nevytvářejí povinnost
doplnění; nová pokračování patří do V7.5.

**Předchozí release pro návrat** je `2ba4fd4` s image `anime-db:v6-2ba4fd4`.
Oba releasy používají schema v9 a podporují tabulku H2, návrat nevyžaduje
rollback H2. [Postup návratu](../deploy/nexus/docs/COMPLETENESS_DECISIONS.md#návrat-mezi-releasy-s-podporou-h2)
Runbook aktualizace mění obě image reference override (`app` a `hash-catalog`)
i image koordinátoru. [Aktualizace release](../deploy/nexus/docs/RELEASE_UPDATE.md)

Samostatná etapa G je zrušena; cílené testování a odstraňování skutečných
duplicit v testech pokračuje běžně při vývoji. Další práce: CSV export E →
krátké předimportní technické posouzení → zjednodušení ovládání B →
dokumentační uzavření V6.5 → zahájení V7.
[Oficiální pořadí](ROADMAP.md#pořadí-navazující-práce)

## Předání po H2-PERF — historický stav k 13. 12. 2026

Nexus běžel na `5e9f308e92e319a82c1397de90250459fb33725a` s image
`anime-db:v6-5e9f308` a Approved V2 `generation-0bec2f08f34aaa9124ab7f1f`.
Schema v9, integrita OK, 0 porušení FK, bez migrace. Guard NORMAL, NAS CIFS
RO, RW mount odpojený, koordinátor neaktivní. SHA katalog 5 737 / 5 737,
hash worker i timer neaktivní, timer `disabled`. `/`, `/health`
a `/completeness` vracely HTTP 200 a NexusSTAT hlásil `ANIMEDB OK`.
[Produkční checkpoint](PROJECT_STATUS.md#nexus-po-v65-h2-perf--13-12-2026)

**H2 je dokončené a nasazené.** Ruční autorita úplnosti má dvě nezávislé,
odvolatelné podoby: potvrzení započítání konkrétní doplňkové položky do počtu
provideru a ruční označení části za kompletní s důvodem. Po změně identity
rozhodnutí zastará a vyžaduje nové potvrzení. Data jsou v samostatné tabulce
`completeness_authorities`; NAS, cesty, hierarchie ani metadata provideru se
nemění. Produkčně ověřený případ HERO se Special Episode 0 je Kompletní.

**H2-PERF je dokončené a nasazené.** Zápisy H2/D2 používají prostou SQLite
transakci a sdílenou `writer_admission`; v produkci je koordinuje
`runtime.lock` běžící aplikace a koordinátor. Úplná kontrola V6 guardu
zůstává při startu a v reorganizaci. Zrychlení bylo změřeno jen synteticky
na x86; produkční ARM64 POST měřen nebyl.

**Předchozí release pro návrat** je `bddd37d` s image `anime-db:v6-bddd37d`.
Tento návrat nevyžaduje rollback tabulky H2. Návrat na `da4b282` naopak
vyžaduje nejdřív `--rollback-authorities`.
[Postup návratu](../deploy/nexus/docs/COMPLETENESS_DECISIONS.md#ruční-návrat-na-image-anime-dbv6-da4b282)
Runbook aktualizace mění obě image reference override (`app` a `hash-catalog`)
i image koordinátoru. [Aktualizace release](../deploy/nexus/docs/RELEASE_UPDATE.md)

Předání plánovalo read-only diagnózu V6.5-H. Ta vedla k H1 a H3-FIX
a k uzavření H; nesoulad „24 vs 6“ je vysvětlený.

## Předání po F4 — historický stav k 12. 12. 2026

Nexus běžel na `da4b2822a15395f5b536beaa6c9e1b96175115c7` s image
`anime-db:v6-da4b282` a Approved V2 `generation-49338dd5d6978823f6904465`.
Nginx 1.30.8, guard NORMAL, NAS CIFS RO, RW mount odpojený, aplikace byla zpět
v běžném provozu. Produkční SQLite byla zachována, schema v9 a integrita OK.

A1–A3 i D1–D5 jsou dokončené. C1 uzavřela diagnostiku, C2A a C2B jsou nasazené
a C2D splnila oba výkonnostní cíle. C2C je odloženo. F1–F3 jsou dokončené.
SHA katalog pokrývá všech 5 737 způsobilých cest a timer je `disabled/inactive`.

**F4 je nasazená a syntetické testy prošly.** Automatické doplnění SHA se váže
na konkrétní dokončený E7 běh a má bezpečné pokračování po restartu i automatické
ukončení. Ruční spuštění zůstává dostupné. Aktivace po nové skutečné
produkční E7 reorganizaci zatím nebyla end-to-end ověřena.
[Provoz SHA katalogu](../deploy/nexus/docs/HASH_CATALOG.md)

**Servisní stránka H je nasazená.** Nový stav rozlišuje plánovanou údržbu,
nedostupnost aplikace a neznámou příčinu. Produkčně byl ověřen nový endpoint
`maintenance.json`, HTTP 503 během odstávky a HTTP 200 po obnovení aplikace.
Zobrazení údržby novou stránkou při skutečné odstávce zatím ověřeno nebylo.
[Produkční checkpoint](PROJECT_STATUS.md#nexus-po-v65-f4-a-servisní-stránce--12-12-2026)

Předání plánovalo další práci ve V6.5-H, nejprve ověření historických
datových nálezů.

## Předání po D5 — historický stav k 6. 12. 2026

D4 běžela na Nexusu po nasazení D5. Aktivní release byl
`1b0ec7c2d6c0ab3cf8eb4e2ca955d3b1fda7fae7`, image `anime-db:v6-1b0ec7c`
a Approved V2 `generation-2518c517a0be774da5900fa1`. A1–A3 i D1–D5 byly
dokončené. Completeness řadila doložené mezery jako první a F1/F2 tehdy
doplňovaly SHA-256. Předání plánovalo C1 diagnostiku a C2 optimalizaci, poté
ověření datových případů H, CSV export E, zbývající H, B/G a přípravu V7.
[Provozní stav D5](PROJECT_STATUS.md#nexus-po-v65-d5--stav-ověřený-6-12-2026)

## 1. Finální stav V6

**V6 PRODUCTION CLOSED — 22. 11. 2026.**
Tato sekce je datovaný stav k uzavření V6; současný release uvádí
[aktuální předání](#aktuální-předání--14-12-2026).
[Produkční closure](V6_PRODUCTION_CLOSURE_2026-11-22.md) obsahuje naměřené
výsledky a odkazy na finální evidenci. Reorganizace začala s produkčním
`3077abc6cd3069a7f790cd59d2614da377789c61` a skončila s guardem NORMAL
v 11:31:54 CET. Hostitel potvrdil dostupnost aplikace v 11:33:10 CET.

| Oblast | Ověřený stav |
| --- | --- |
| E7/E7H | 5 917/5 917 COMPLETE. 5 842 MOVE, 74 QUARANTINE a 1 KEEP (`seznam-souboru.txt`). E7H ověřil odstranění všech 279 schválených prázdných adresářů. |
| SQLite | Schema v9, `integrity_check = ok`, žádné porušení FK, 9 211 ověřených změněných polí cest. Produkční DB, NORMAL guard a journály mají po hotfixu stejné otisky. |
| Aktivní release a kódový základ dokumentačního commitu | [`e8b0a9bcfc0fd9fd76b8d13e4b624e8db2a55e2e`](https://github.com/Mihra-cz/anime-db/commit/e8b0a9bcfc0fd9fd76b8d13e4b624e8db2a55e2e). Aktuální SHA ověřujte na živém [GitHub main](https://github.com/Mihra-cz/anime-db/commits/main/), včetně následného dokumentačního commitu. |
| Aplikační image | `anime-db:v6-e8b0a9b` označuje stejné image ID jako `anime-db:v6-3077abc`, `sha256:65def5c310b9e208fdf20a6cf20d9105fb0f5f5289815a81b51022fcb366525a`. Shoda zahrnuje 159 souborů aplikace a 30 verzí Python balíčků. |
| Edge | Nginx 1.30.6, původní pinned Alpine digest. Approved V2 používá `generation-a558f3fc1fccac77ff35937c`. Oba kontejnery byly po hotfixu `running` s `RestartCount=0`. |
| Web a monitoring | `/health`, `/_service/app-health`, `/` a `/reorganization` vrátily HTTP 200. Katalog odpověděl po nasazení za 5,64 s. NexusSTAT hlásí `ANIMEDB OK`. |
| Sdílení | `/mnt/nas-anime` zůstal RO, ID 136. `/mnt/nas-anime-v6-rw` je odpojený, koordinátor zastavený. Správce obnovil Windows SMB a potvrdil strukturu knihovny bez problémů. |
| Předreorganizační snapshot | DSM snapshot byl vytvořen a uzamčen ručně. Správce jeho uzamčení potvrdil a snapshot zůstává zachovaný. |

Po dokončení E7 a E7H byl potvrzen NORMAL a poté se aplikace vrátila
do provozu. Servisní stránka opakovaně přesměrovávala na výsledek a každá
navigace spustila náročnou validaci manifestu. Backend se přetížil
a NexusSTAT hlásil `ANIMEDB DOWN`. Po zavření karet se provoz obnovil
a NexusSTAT přešel přes `RECOVER` do `ANIMEDB OK`. Následně byl nasazen
a ověřen hotfix `e8b0a9b`, který ruší polling před přesměrováním.
Bajty souboru podávaného Nginxem odpovídají commitu. Změny závislostí
z nepoužitého buildu vstupují do V6.5-A.

## 2. Architektura a provozní cesty

- **Nexus** je Raspberry Pi 5 s 8 GB RAM, Debianem 13 ARM64 a 1 TB NVMe.
  AnimeDB má jeden Docker Compose projekt `anime-db`. FastAPI/Uvicorn
  obsluhuje jeden app kontejner, Nginx edge přístup z LAN na portu 8000.
  **NexusSTAT je samostatný projekt** s vlastním monitoringem.
- **Synology DS925+** provozuje sdílení Anime. Běžná app má CIFS RO
  na hostiteli i v `/media/anime`. Administrativní worker používá oddělený
  vyžádaný RW mount pro schválenou operaci. SQLite, artwork i runtime
  evidence jsou na lokálním NVMe.
- **Schválená V2 generace** fixuje základní Compose, edge Compose,
  produkční override a prostředí v tomto pořadí. Generace obsahuje
  připnuté bind kotvy a `current.json` vybírá schválené vstupy.
  Běžný autostart ověřuje release a vstupy, spouští edge a app.
  Koordinátor se automaticky nespouští.

| Hostitelská cesta | Účel |
| --- | --- |
| `/srv/nexus/projects/anime-db/src` | Aktivní Git checkout a zdroj edge assetů |
| `/srv/nexus/projects/anime-db/releases` | Archiv checkoutů, včetně `v6-3077abc` pro návrat |
| `/srv/nexus/stacks/anime-db` | Základní Compose, lokální override a `.env` |
| `/srv/nexus/appdata/anime-db/db/anime.db` | Produkční SQLite v9, vedle ní guard a E7/E7H evidence |
| `/srv/nexus/appdata/anime-db/{state,artwork,approval,service}` | Runtime lock a stav, artwork, schvalovací schránky a ledger, servisní progress |
| `/etc/anime-db/` | Root konfigurace koordinátoru a provozní integrace |
| `/usr/local/libexec/anime-db/` | Schválené hostitelské pomocné programy a autostart |
| `/var/lib/anime-db/approved-v6/` | Root-owned V2 generace a výběr `current.json` |
| `/var/lib/anime-db/coordinator/` | Privátní claims, konečné doklady a provozní evidence |
| `/mnt/nas-anime`, `/mnt/nas-anime-v6-rw` | Běžný RO CIFS a oddělený dočasný RW CIFS |

Běžná aktualizace podle [RELEASE_UPDATE](../deploy/nexus/docs/RELEASE_UPDATE.md)
ověří schválený SHA, připraví čistý checkout a odpovídající image, archivuje
původní `src` a použije V2 stage, review, approve a autostart. Ověřit
skutečné bindy, HTTP a nasazené assety. Git checkout, image ID, aktivní tag,
schválená V2 generace a živé kontejnery evidujte samostatně. Při návratu
použijte archiv, původní image a runbook. NAS, SQLite a approval data zůstávají
persistovaná. NexusSTAT řešte v jeho vlastním projektu.

## 3. Principy AnimeDB

- AnimeDB je osobní katalog. Návrh má zjednodušit práci správce a chránit
  existující média, SQLite a schválená lidská rozhodnutí.
- Ruční rozhodnutí má přednost. Automatika jedná na základě jednoznačné
  evidence a v rozsahu schváleného rozhodnutí.
  Neznámé údaje ponechte neznámé a nejednoznačné případy dejte do Review.
  Kandidáti metadat nemají autoritu confirmed vazby.
- Chraňte logické identity Collection, Title, Season, Part, Media Part,
  Film, OVA, Specials, Bonus a další schválené typy. Fyzické umístění,
  parsing, metadata a číslování mají vlastní význam. Varianty a potvrzené
  sekundární duplicity nenavyšují počet logických epizod.
- Výchozí preference uživatele je Romaji. Aplikace podporuje také
  anglické názvy. Zdrojová a potvrzená metadata se zachovávají.
- Interní titulková stopa je fyzický fakt. Chybný nebo neznámý jazyk
  může správce ručně opravit. **Mám / Sháním / Neexistují jsou stavy
  externích titulků.** Zachovejte compatibility a převahu ručních rozhodnutí.
- Již potvrzená hierarchy, metadata, numbering a subtitle rozhodnutí mají
  přednost před slabším důkazem. U nového opatření nejprve ověřte jeho
  konkrétní přínos. Zachovejte funkční invarianty E7/E7H.

## 4. Jak společně pracujeme

**CODEX IMPLEMENTUJE. CLAUDE NEZÁVISLE VALIDUJE. UŽIVATEL A CHATGPT ROZHODUJÍ.**

- **Uživatel a ChatGPT** vybírají funkce, priority a architekturu, řeší
  významné změny, vyhodnocují výsledek a rozhodují o nasazení. ChatGPT
  pomáhá nalézt jednodušší řešení a sestavuje zadání.
- **Codex** analyzuje kód, implementuje schválený rozsah, testuje, píše
  technický report a provádí schválené provozní operace.
- **Claude** nezávisle srovnává zadání s diffem a původním kódem, ověřuje
  logiku a regrese, vrací konkrétní nálezy a závěrečný PASS/FAIL. V běžném
  cyklu provádí schválený commit a fast-forward push podle zadání.

### Prompty a pracovní cyklus

Každé zadání pro agenta je celé v kódovém bloku s označením
`PŘEDAT: CODEX` nebo `PŘEDAT: CLAUDE`. Musí obsahovat úplný kontext,
rozsah, hranice a očekávaný výstup. Při změně se přepíše celý prompt jako
nová samostatně použitelná verze připravená ke zkopírování.

Uživatel a ChatGPT rozhodnou, ChatGPT připraví prompt, Codex implementuje
a testuje, Claude nezávisle validuje. Skutečné nálezy se opraví a znovu předloží.
Po odsouhlasení následuje schválený commit a push. Produkční nasazení má
vlastní schválený rozsah. Pro drobné změny lze výslovně dohodnout jednodušší průchod.

### Testování a technické reporty

Preferujte cílené unit testy, relevantní integrace a konkrétní regresi.
Rozsáhlejší testy patří k významné změně nebo releasu, když to odpovídá
riziku. Nová testovací infrastruktura má mít přiměřený přínos. Používejte
existující testy a realistická malá ověření.

V reportu uveďte změněné soubory, skutečná ověření a jejich výsledky,
vynechané kontroly, stav SQLite/NAS, commit/push, deployment a otevřené
problémy. Používejte PASS, PASS WITH NOTES nebo STOP / FAIL. Oddělte
schválené plány, implementaci, syntetické testy a nasazenou produkci.

### Git, Nexus a kontext

Před změnou ověřte `main`, upstream a aktivní diff. Stage obsahuje jen
schválené soubory. Zachovejte nesledovaná data a vynechte tajné údaje i
produkční DB. Po schválení použijte standardní fast-forward push a ověřte
`main == origin/main` a ahead/behind 0/0. Force push vyžaduje vlastní výslovné
rozhodnutí.

Vývoj primárně probíhá na notebooku. Nexus je produkce. Pro release používejte
existující runbook, původní Compose topologii a approved V2. Chraňte
SQLite, NAS soubory, artwork, runtime a approval evidence. Starý checkout
a image zachovejte pro návrat. Provozní kroky, přístup k RW a větší
aktualizace provádějte v odsouhlaseném rozsahu.

Nový chat začněte tímto handoffem, roadmapou, skutečným backlogem a čerstvým
stavem GitHubu. Staré chaty použijte jako historický kontext, pokud je třeba
vyjasnit konkrétní rozhodnutí. Při blížícím se limitu kontextu připravte
stručné úplné předání.

## 5. Navazující práce V6.5

Stavy etap a pořadí práce udržuje [ROADMAP](ROADMAP.md#v65--údržba-ux-výkon-a-práce-s-katalogem).
V6.5-H je uzavřená (H1, H2, H2-PERF, H3-FIX), samostatná etapa G zrušena
a V6.5-E (CSV export) je uzavřená a nasazená 14. 12. 2026.
Pořadí: krátké předimportní technické posouzení existujících komponent
(P2C, canonical routing, scanner, plánování a fyzické operace) → skutečné
zjednodušení ovládání B → dokumentační uzavření V6.5 → zahájení V7. Další
velký projekt přípravy importu nevzniká.
[Vyhodnocené historické nálezy](PROJECT_STATUS.md#nexus-po-v65-h3-fix--13-12-2026)

## 6. UX filozofie a návaznost na V7

Technická evidence má zůstat u workflow. Jméno správce se zadá jednou
a používá se od snapshotu a Warning Review až po E7, E7H a report. Správce
ručně vytvoří a uzamkne DSM snapshot a zaškrtne „Potvrzuji, že jsem vytvořil
a uzamkl snapshot v Synology DSM.“ Teprve potom se zpřístupní **Pokračovat**,
pokud jsou splněny ostatní relevantní podmínky. Checkbox je lidské potvrzení,
nikoli technický důkaz existence snapshotu, a eviduje se jako ruční. Výluka, SHA a technické identifikátory se
vyhodnocují bez opisování. Reorganizace a odstranění všech způsobilých
prázdných adresářů mají po jednom zřetelném potvrzení. Manifest binding,
SQLite backup, skutečný snapshot a journal zůstávají součástí provozu.

**Nepřidávat zbytečné ochranné vrstvy ani opakovaná schvalování již
potvrzených skutečností.** AnimeDB spravuje osobní knihovnu. Skutečné datové
invarianty zachováváme a další krok přidáváme jen s prokázaným přínosem.
Správce znovu nezadává jméno, SHA, ID snapshotu ani potvrzenou provozní
výluku. Pravidlo platí ve V6.5 a jako návrhový princip i ve V7.

**Závazný směr V6.5-B.** B skutečně upraví existující webové ovládání V6,
nejen návrh pro V7: odstraní opakovaná potvrzení, opisování SHA, kódů ze
Synology a technických ID, opakované zadávání jména správce a zbytečné
mezikroky. Technické kontroly, které aplikace dokáže provést sama, běží
automaticky; konkrétní plán fyzických změn má jedno přehledné schválení.
Ochrany souborů, SQLite, záloha a bezpečný STOP zůstávají. Historická
kontrolní režie V6 se nepřenáší na běžné operace V7. Celkový grafický
redesign webu je samostatná etapa až po funkčním importu V7.
[ROADMAP B](ROADMAP.md#v65-b--zjednodušení-webového-ovládání-reorganizace)

[V7](V7_IMPORT_WORKFLOW.md) bude samostatný ručně řízený import z
`Anime/IMPORT`. Využije postupný SHA katalog, efektivnější scanner a
metadata úlohy, subtitle facts a compatibility a společnou evidenci logické
hierarchie a epizod. Znovu použije jednoduchá lidská rozhodnutí a vyžádaný
RW přístup. Celý importní workflow a pokročilé Release Tracking zůstávají
v samostatných etapách V7 a V7.5.

## 7. Podklady

- [Produkční closure V6](V6_PRODUCTION_CLOSURE_2026-11-22.md), [roadmapa a backlog](ROADMAP.md)
  a [současný stav projektu](PROJECT_STATUS.md).
- [Schválený release hotfixu](https://github.com/Mihra-cz/anime-db/commit/e8b0a9bcfc0fd9fd76b8d13e4b624e8db2a55e2e),
  [živý GitHub main](https://github.com/Mihra-cz/anime-db/tree/main) a
  [deployment runbook](../deploy/nexus/docs/RELEASE_UPDATE.md).
- [V6 naming kontrakt](V6_NAMING_CONTRACT.md), [execution manifest](V6_EXECUTION_MANIFEST.md),
  [produkční reorganizace](V6_PRODUCTION_REORGANIZATION.md),
  [webové schválení](V6_WEB_APPROVAL.md), [koordinátor](../deploy/nexus/docs/V6_COORDINATOR.md)
  a [funkční kontrakt V7](V7_IMPORT_WORKFLOW.md).

## START NOVÉHO CHATU V6.5

```text
PŘEDAT: CHATGPT

Navazujeme na AnimeDB V6. V6 je oficiálně produkčně uzavřená k 22. 11. 2026.
Předávací dokument je v docs/V6_5_HANDOFF.md
(https://github.com/Mihra-cz/anime-db/blob/main/docs/V6_5_HANDOFF.md).
Před návrhem ověř aktuální SHA živého GitHub main
(https://github.com/Mihra-cz/anime-db/commits/main/) a přečti ROADMAP,
její skutečný backlog V6.5, PROJECT_STATUS a datovaný closure report.

Výchozí produkční stav k 14. 12. 2026 je commit
6a9cfd23d31a10e2bfb4be458c493d39667b49b5, image anime-db:v6-6a9cfd2
a Approved V2 generation-2cc4f7f61f08600268404f0e.
V6.5-A, C, D, E, F a H jsou dokončené a nasazené; samostatné G je zrušené.
CSV export katalogu (V6.5-E) má jeden řádek na anime kolekci; prázdná buňka
v počtu značí neurčitelný počet, nula skutečnou absenci.
SHA katalog je úplný a hash timer je disabled/inactive. Completeness má
6 nekompletních částí a 24 chybějících standardních epizod; homepage
i /completeness používají stejné souhrny. H2 ukládá ruční autoritu úplnosti
v tabulce completeness_authorities, H3-FIX ji stabilizovala při kosmetických
změnách metadat. H2-PERF oddělilo běžné SQLite zápisy od V6 guardu; guard
zůstává při startu a v reorganizaci. Samostatné OVA, Special a Bonus nejsou
povinně sledovaným obsahem.
Automatická aktivace F4 po nové skutečné produkční E7 nebyla end-to-end ověřena
a zobrazení údržby novou servisní stránkou při odstávce také ne.
Podrobnosti jsou v datovaném checkpointu PROJECT_STATUS.
Zachovej ruční autoritu, logickou hierarchii a subtitle facts. Completeness
a Release Tracking mají samostatný význam. V7 IMPORT zůstává ručně spouštěný.

CODEX IMPLEMENTUJE. CLAUDE NEZÁVISLE VALIDUJE. UŽIVATEL A CHATGPT ROZHODUJÍ.
Codex také provádí schválené provozní kroky.
Každý prompt pro agenta napiš celý do kódového bloku, s označením
PŘEDAT: CODEX nebo PŘEDAT: CLAUDE. Každá úprava znamená celý nový prompt.

Další práce je krátké předimportní technické posouzení existujících
komponent podle ROADMAP, které nepřeroste v nový velký projekt. Potom
skutečné zjednodušení ovládání B podle závazného směru v ROADMAP,
dokumentační uzavření V6.5 a zahájení V7. Chraň produkční
SQLite, média, schválenou evidenci a NexusSTAT. Produkční reorganizace V6
je uzavřená.
```
