# AnimeDB V6 — produkční uzavření 22. 11. 2026

**V6 PRODUCTION CLOSED.** Jednorázová reorganizace knihovny byla dokončena
v produkci v režimu `manual_one_shot`. AnimeDB se vrátila k běžnému RO
přístupu a webový hotfix je aktivní. Časy v dokumentu jsou CET.

## Reorganizace a ověřený výsledek

Produkční běh proběhl na Nexusu (Raspberry Pi 5, Debian 13 ARM64) se
Synology DS925+ (DSM 7.4.1-90080 Update 2, podle správce). Knihovna před
reorganizací evidovala 3 095 videí a 2 626 externích titulků. Běh použil
release `3077abc6cd3069a7f790cd59d2614da377789c61`.

| Evidence | Výsledek |
| --- | --- |
| Schválený manifest | `326a0480838c4ea5174b8a7a85a17d747889947338e44a548ff00c39e493d47f` |
| Schválený SHA-256 | `703feb303da57d8155e7de158673c535fd11a30cba25afdfb649bdeb0e50dff1` |
| Akce | 5 842 MOVE, 74 QUARANTINE, 1 KEEP (`seznam-souboru.txt`) |
| E7 | 5 917/5 917 COMPLETE. Souhlasí řetězec journalu, záznamy identity a finální report. |
| E7H | 279/279 odstraněných prázdných adresářů. Přesnou množinu potvrzuje rozhodnutí, journal i report. |
| SQLite v9 | `integrity_check = ok`, `foreign_key_check` bez chyb. Všech 9 211 změněných polí cest odpovídá schválenému manifestu. |
| Guard a návrat aplikace | NORMAL v 11:31:54, hostitel potvrdil dostupnost aplikace v 11:33:10. |

Na Nexusu jsou finální `*.result.json` a `*.start-status.json` v
`/srv/nexus/appdata/anime-db/approval/inbox/`. Guard, E7 journal a E7H journal
zůstávají u produkční DB v `/srv/nexus/appdata/anime-db/db/`.
Closure vychází z této uložené evidence a cílených read-only kontrol.
Pro kontrolu integrity se použila kopie SQLite v paměti.

### Rozsah technického ověření

- **Uložené vazby titulků.** Dokončený E7 a guard NORMAL dokládají průchod
  závěrečnou kontrolou. Ta porovnává všechna aplikační data v SQLite včetně
  `external_subtitle_compatibilities` s původním stavem po aplikaci pouze
  schválených změn cest. Ověření 9 211 hodnot cest doložila samostatně
  závěrečná read-only kontrola manifestu.
  [Kontrola před NORMAL](../app/scanner/execution_completion.py#L22),
  [porovnání řádků a schématu](../app/target_execution_database.py#L674).
- **Chráněné adresáře.** Množina 279 odstranění souhlasila mezi schváleným
  `*.cleanup-decision.json` v `approval/ledger/`, journalem
  `anime.cleanup.jsonl` a finálním `*.result.json`. E7 vylučuje `IMPORT`
  jako zdroj a cíl. E7H vylučuje z odstranění `IMPORT`, `Duplicates`,
  `#recycle` a `@eaDir`. U adresářů označených `system_excluded` kontroluje
  jejich identitu a nepřechází do jejich obsahu. `Duplicates` slouží jako
  schválený cíl akcí QUARANTINE.
  [Ochrana adresářů v E7H](../app/target_execution_cleanup.py#L32),
  [kontrola po cleanupu](../app/target_execution_cleanup.py#L337),
  [provozní kontrakt](V6_PRODUCTION_REORGANIZATION.md#chráněné-namespaces).

**Otevřená poznámka k rozsahu důkazu.** Dostupné podklady nedokládají
samostatný obsahový audit titulků, nové posouzení jejich párování ani audit
obsahu chráněných podstromů. Výsledek V6 vychází z ověření schválených operací,
identit a cest, databázové projekce a schválených odstranění. V tomto rozsahu
nebyla zjištěna nevyřešená chyba.

## Návrat do běžného provozu

- Privátní claims měly koncové doklady a žádný E7/E7H worker neběžel.
  Po samostatném schválení byl koordinátor odstaven a dočasný
  `/mnt/nas-anime-v6-rw` bezpečně odpojen. Kontrola 11 mount namespaces
  potvrdila, že RW mount nezůstal připojený.
- Původní CIFS `/mnt/nas-anime`, ID `136`, zůstal `ro`. App používá
  stejný RO bind na `/media/anime`. Po odpojení katalog vrátil HTTP 200
  za 5,81 s a NexusSTAT potvrdil `ANIMEDB OK` ve 14:17:25.
- Správce potvrdil obnovení Windows SMB a kontrolu struktury knihovny
  bez zjištěných problémů. Předreorganizační DSM snapshot vytvořený
  v 08:42:54 zůstává uzamčený podle potvrzení správce.

## Webový incident a hotfix

Po návratu aplikace opakoval pětisekundový polling servisní stránky navigaci
na stejný výsledek. Každý požadavek znovu validoval velký manifest. Vzorky
backendu ukázaly 25–28 souběžných vláken v obsluze stránky výsledku. Katalog
přes Nginx neposlal hlavičky ani za 120 s. Po zavření servisních a výsledkových
karet zátěž odpadla a katalog vrátil HTTP 200 za 6,06 s.

[Hotfix e8b0a9b](https://github.com/Mihra-cz/anime-db/commit/e8b0a9bcfc0fd9fd76b8d13e4b624e8db2a55e2e)
před jednorázovou navigací ruší interval pollingu. Po nezávislém review opravy
se aktivoval přes stávající approved V2. Přepnutí začalo v 16:24:01 a
health check prošel v 16:25:19, po 78 s. Poté byly app a edge `running`
s `RestartCount=0`.

| Nasazená součást | Ověřená hodnota |
| --- | --- |
| Aktivní checkout | `e8b0a9bcfc0fd9fd76b8d13e4b624e8db2a55e2e` |
| Aplikační image | `anime-db:v6-e8b0a9b` je alias původního `anime-db:v6-3077abc`, ID `sha256:65def5c310b9e208fdf20a6cf20d9105fb0f5f5289815a81b51022fcb366525a`. Všech 159 aplikačních souborů i 30 verzí Python balíčků souhlasí. |
| Nginx | 1.30.6, připnutý digest `sha256:583b7f2fce1cdb8da5ad5c39ebd3c33b98b87d493190e548bdee1fa8c619c311`, LAN port 8000 |
| Approved V2 | `generation-a558f3fc1fccac77ff35937c`, SHA-256 `7a374eba39bc5ae5083af92e1eece80e404c131db09d129ee6c273fbb259123c`. Autostart ověřen přes `load_boot` a skutečně použit při přepnutí. |
| Servírovaný `service.js` | `clearInterval(pollTimer)`, SHA-256 `f457a1c86f35bb09e52d13464519a022240c0b7bd20d93e1518a0f5ae7fa3a01`, shodný se souborem v commitu |
| HTTP po přepnutí | `/health` 200 za 2,50 ms, `/_service/app-health` 200 za 1,82 ms, `/` 200 za 5,64 s, `/reorganization` 200 za 30,93 ms |
| NexusSTAT | `ANIMEDB OK`, první plánované měření po nasazení v 16:32:31 |
| SQLite a historická evidence | SQLite v9 má po nasazení stejný SHA-256, integrita je OK, FK bez chyb, guard je NORMAL a oba journály mají stejné otisky. |

Původní checkout je v `/srv/nexus/projects/anime-db/releases/v6-3077abc`.
Původní Docker tag byl zachován. První build z otevřených verzí změnil šest
závislostí. Během hotfixu se zachovala původní sada závislostí a aktualizace
patří do V6.5. Po nasazení je koordinátor `inactive`, RO mount má dál ID
`136` a RW mount je odpojený. Autostart byl ověřen bez rebootu Nexusu.

## Odloženo do V6.5

[V6.5 backlog v roadmapě](ROADMAP.md#v65--údržba-ux-výkon-a-práce-s-katalogem)
obsahuje aktualizaci Python závislostí a Nginxu, jednodušší webové UX,
profilování a výkon, Completeness UI, CSV export, postupný SHA-256 katalog,
konsolidaci testů a původní odložené položky. Samostatný
[předávací dokument](V6_5_HANDOFF.md) uvádí závislosti, pracovní pravidla
a úvodní text pro další chat.

Provozní postupy jsou v [RELEASE_UPDATE](../deploy/nexus/docs/RELEASE_UPDATE.md)
a [runbooku koordinátoru](../deploy/nexus/docs/V6_COORDINATOR.md).
