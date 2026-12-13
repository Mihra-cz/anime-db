# V6.5-D2 – offline rozšíření SQLite

D2 ukládá pouze ruční pracovní stavy. Tabulka `completeness_decisions` je
volitelné rozšíření schema v9. Běžný start zachová stávající podobu databáze.
`first_run` přijímá přesnou množinu tabulek v9 včetně `file_hashes` a s touto
známou doplňkovou tabulkou nebo bez ní. Automatické vyhodnocení úplnosti je
dostupné i před instalací rozšíření.

## Instalace

Budoucí nasazení vyžaduje samostatně schválené servisní okno. Zastavte web,
F2 worker a jeho timer a pořiďte konzistentní SQLite zálohu. V připraveném D2
image použijte stávající schválené mounty app, jeho UID/GID a nastavení
`ANIME_PATH`. Spusťte jednorázově tento příkaz bez startu běžného webového
entrypointu:

```sh
python -m app.tools.completeness_schema --database /data/anime.db --state-dir /state --migrate
```

Nástroj drží stejný `runtime.lock` a `hash-catalog.lock` jako běžící služby.
Ověří guard, schema v9, tabulky, integritu a cizí klíče. Přidá jedinou tabulku
ve stávajícím DB souboru v jedné transakci. Opakování ověří již instalovaný
stav. Po migraci spusťte schválený D2 image a ověřte dostupnost přehledu i
formulářů. F2 worker používá dál vlastní tabulku `file_hashes`.

## Návrat k F2 nebo D1

Ve schváleném servisním okně opět zastavte web, worker a timer. Pokud je
nainstalované H2, proveďte nejdřív samostatný rollback H2 popsaný níže.
Z image s podporou D2, se stejnými mounty a nastavením, použijte nový název exportu:

```sh
python -m app.tools.completeness_schema --database /data/anime.db --state-dir /state --rollback decisions-before-rollback.jsonl
```

Export vznikne v `/state` s omezenými právy. Obsahuje i historická rozhodnutí
s neaktuální autoritou. Tabulka se odstraní až po zápisu a synchronizaci
exportu. Pokud export selže, tabulka zůstane. Ověřte dokončený export a
výsledek nástroje před startem staršího image, který vyžaduje původní přesnou
množinu tabulek. Aplikační automatický stav v exportu není uložený a znovu
se odvozuje z lokálního katalogu.

## V6.5-H2 – ruční autorita úplnosti

H2 přidává volitelnou tabulku `completeness_authorities` v rámci schématu v9.
**Na Nexusu je nainstalovaná od 13. 12. 2026** s releasem `bddd37d`; následný
release `5e9f308` (H2-PERF) ji převzal bez migrace.
[Produkční checkpoint](../../../docs/PROJECT_STATUS.md#nexus-po-v65-h2-perf--13-12-2026)
Instalace použila stejný offline nástroj a stejné locky jako D2, se
samostatným přepínačem:

```sh
python -m app.tools.completeness_schema --database /data/anime.db --state-dir /state --migrate-authorities
```

Doplňkové pokrytí váže jednu místní logickou položku na potvrzený rozsah
Season/Part. Ruční kompletnost ukládá důvod a mění výsledný stav.
Completeness dál zobrazuje stav automatiky i doložené mezery. Při změně
identity zůstává řádek uložený a vyžaduje nové potvrzení. Ruční zrušení uchovává
historický řádek jako neaktivní. Instalace zachovává tabulku a pracovní stavy D2.

### Návrat mezi `5e9f308` a `bddd37d`

Oba releasy tabulku H2 podporují. Běžný návrat podle
[runbooku aktualizace](RELEASE_UPDATE.md#e-návrat-k-předchozí-verzi)
proto tabulku `completeness_authorities` neodstraňuje ani nevyžaduje
`--rollback-authorities`. Rozhodnutí H2 zůstanou aktivní.
Nepoužívejte `--rollback-authorities` ani `--rollback` jako součást takového
návratu. Postup níže platí pouze pro skutečně starší image bez podpory H2.

### Ruční návrat na image `anime-db:v6-da4b282`

Image `da4b282` odmítá SQLite s tabulkou `completeness_authorities` při
kontrole schématu. Ve schváleném servisním okně zastavte web, worker SHA
katalogu i timer a pořiďte konzistentní zálohu aktuální SQLite. Ještě z image
s podporou H2 a se stejnými mounty, UID/GID a nastavením `ANIME_PATH`
spusťte offline nástroj s novým názvem souboru v `/state`.

```sh
python -m app.tools.completeness_schema --database /data/anime.db --state-dir /state --rollback-authorities authorities-before-rollback.jsonl
```

Nástroj pod oběma locky ověří guard, identitu databáze, schema v9 a integritu.
Export UTF-8 JSONL obsahuje každý řádek H2 včetně neaktivních a zastaralých
rozhodnutí, důvodů a původních otisků autority. Až po synchronizaci souboru
i adresáře nástroj transakčně odstraní tabulku H2 a její indexy. Ověří
výslednou integritu a nepřítomnost odstraněných objektů. Pokud H2 už chybí,
nástroj skončí bez exportu a bez zásahu do dat.

Před spuštěním staršího image ověřte úspěšný výsledek příkazu, čitelnost
exportu a výsledné SQLite v9 bez tabulky a indexů H2. Zachovejte export jako
historickou evidenci rozhodnutí vyňatých z aktivní databáze. Samotná
existence souboru po `STOP` nepotvrzuje dokončený export. Pro nový pokus
použijte nový název souboru.

`--rollback-authorities` zachová tabulku a pracovní stavy D2 i SHA katalog.
Přepínač `--rollback` patří samostatnému návratu D2. Po úspěšném rollbacku
H2 lze použít aktuální SQLite se zachovanými ostatními daty.
