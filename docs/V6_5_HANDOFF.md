# AnimeDB V6.5 — předávací dokument

V6.5 je schválená jako plánovaná etapa. Tento dokument poskytuje výchozí
kontext pro nový ChatGPT chat. Před prvním návrhem zkontrolujte
[ROADMAP](ROADMAP.md), [PROJECT_STATUS](PROJECT_STATUS.md) a živý stav
[GitHub main](https://github.com/Mihra-cz/anime-db/tree/main).

## 1. Finální stav V6

**V6 PRODUCTION CLOSED — 22. 11. 2026.**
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
- Ruční rozhodnutí má přednost. Automatika vyžaduje jednoznačnou evidenci.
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

## 5. Backlog V6.5 a doporučený začátek

Autoritou pro scope je [sekce V6.5 v roadmapě](ROADMAP.md#v65--údržba-ux-výkon-a-práce-s-katalogem),
včetně původních odložených úkolů V6.3 a datovaných nalezených případů.
Níže uvedené úkoly jsou plánované. Priority A–C jsou dohodnuté jako vysoké,
ostatní pořadí je návrh k rozhodnutí.

| ID | Priorita a pořadí | Výsledek, návaznost a ověření |
| --- | --- | --- |
| **V6.5-A** Údržba | Vysoká, začít cílenou inventurou | Reprodukovatelné Python verze a aktualizace relevantních závislostí včetně FastAPI/Pydantic. Prověřit šest změn z buildu, Docker/build komponenty a Nginx Stable ARM64 Alpine s připnutým digestem a HTTP/1.1. Ověřit cílené regrese a approved V2 autostart před schváleným nasazením. Přínosem je předvídatelná údržba. |
| **V6.5-B** UX | Vysoká, první malý průchod po inventuře | Zadat jméno jednou, odbavit ruční DSM snapshot tlačítkem „Vytvořil jsem“, sloučit výluku a Warning Review, mít jediné finální spuštění a jedno potvrzení E7H. Zachovat interní evidence V6. Ověřit reálný průchod správce a STOP na zvolených scénářích. |
| **V6.5-C** Výkon | Vysoká, měření spustit brzy | Profilovat katalog a SQLite a změřit CPU/I/O na Pi. Teprve podle výsledků řešit opakované výpočty a škálování scanneru, metadata úloh a SHA při 1/2/4 workerech. Ověřit reálnou odezvu, rezervu systému a zachování NexusSTAT. |
| **V6.5-D** Completeness | Po schválení konkrétního řezu | Z confirmed metadat a logických epizod ukázat konkrétní mezery, Season/Part, očekávané počty, konflikty a CZ/SK. Ověřit ruční autoritu, varianty, duplicate secondary a oddělení bonusů. Přínosem je seznam toho, co skutečně chybí. |
| **V6.5-E** CSV | Po sjednocení agregací s D | Read-only UTF-8 CSV po logických částech. Sdílet pravidla counts a subtitle facts s katalogem a Completeness, ověřit Excel/LibreOffice a absenci interních cest nebo DB ID. Přínosem je přenosný seznam obsahu. |
| **V6.5-F** SHA-256 | Po měření C, před V7 | Navrhnout perzistenci, postupný výpočet, platnost po změně a omezení souběhu pro NAS/Pi. Ověřit platnost, obnovu průběhu a provozní zátěž. V7 využije uložené otisky pro exact deduplikaci bez celoknihovního hashování při startu. |
| **V6.5-G** Konsolidace testů | Průběžně v dotčených řezech | Sloučit nadbytečné scénáře se stejným chováním. Zachovat specifické regrese hierarchie, titulků, SQLite, Completeness a E7/E7H. Přínosem je menší náklad na opakované kontroly. |
| **V6.5-H** Ostatní backlog | Třídit po zkušenostech z produkce | Převzít vybrané UI optimalizace a odložený P2C, scanner routing a parser grammar podle roadmapy. Datované případy nejprve ověřit. Historické backlogové záznamy zachovat a duplicitní položky prolinkovat. |

Úpravy A jsou omezené na komponenty AnimeDB a mají zachovat rollback
předchozího image. Přesné verze vybrat po ověření ARM64 a regresí.
Debian, DSM i NexusSTAT mají samostatný rozsah.

## 6. UX filozofie a návaznost na V7

Technická evidence má zůstat u workflow. Jméno správce se zadá jednou
a používá se od snapshotu a Warning Review až po E7, E7H a report. Správce
ručně vytvoří a uzamkne DSM snapshot a zvolí „Vytvořil jsem“. Ruční
potvrzení se eviduje jako ruční. Výluka, SHA a technické identifikátory se
vyhodnocují bez opisování. Reorganizace a odstranění všech způsobilých
prázdných adresářů mají po jednom zřetelném potvrzení. Manifest binding,
SQLite backup, skutečný snapshot a journal zůstávají součástí provozu.

**Nepřidávat zbytečné ochranné vrstvy ani opakovaná schvalování již
potvrzených skutečností.** AnimeDB spravuje osobní knihovnu. Skutečné datové
invarianty zachováváme a další krok přidáváme jen s prokázaným přínosem.
Správce znovu nezadává jméno, SHA, ID snapshotu ani potvrzenou provozní
výluku. Pravidlo platí ve V6.5 a jako návrhový princip i ve V7.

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

Aktivní kódový release na Nexusu je e8b0a9bcfc0fd9fd76b8d13e4b624e8db2a55e2e.
Hotfix je nasazený v approved V2, aplikační image zachovává přesné prostředí
3077abc pod novým tagem. Nginx 1.30.6 zůstal připnutý. E7 má 5917/5917 COMPLETE,
E7H 279 odstraněných prázdných adresářů, SQLite v9 a NORMAL jsou ověřené.
NexusSTAT hlásí ANIMEDB OK, AnimeDB používá RO NAS, RW mount je odpojený,
Windows SMB je obnovené a předreorganizační DSM snapshot zůstává uzamčený.

V6.5 je plánovaná. Rozsah zahrnuje údržbu závislostí a Nginxu, jednodušší
reorganizační UX, výkon a více jader, Completeness UI, CSV export, postupný
SHA-256 katalog, konsolidaci testů a původní odložené položky. Zachovej ruční
autoritu, logickou hierarchii, subtitle facts a návaznost na samostatný V7.

CODEX IMPLEMENTUJE. CLAUDE NEZÁVISLE VALIDUJE. UŽIVATEL A CHATGPT ROZHODUJÍ.
Codex také provádí schválené provozní kroky.
Každý prompt pro agenta napiš celý do kódového bloku, s označením
PŘEDAT: CODEX nebo PŘEDAT: CLAUDE. Každá úprava znamená celý nový prompt.

Nejprve shrň stav a pomoz vybrat první malý ověřitelný úkol. Implementaci
zahaj až po společném rozhodnutí. Neopakuj V6 reorganizaci a chraň
produkční SQLite, média, schválené evidence a samostatný NexusSTAT.
```
