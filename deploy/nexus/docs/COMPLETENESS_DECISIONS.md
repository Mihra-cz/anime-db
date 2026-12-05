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

Ve schváleném servisním okně opět zastavte web, worker a timer. Ještě z D2
image, se stejnými mounty a nastavením, použijte nový název exportu:

```sh
python -m app.tools.completeness_schema --database /data/anime.db --state-dir /state --rollback decisions-before-rollback.jsonl
```

Export vznikne v `/state` s omezenými právy. Obsahuje i historická rozhodnutí
s neaktuální autoritou. Tabulka se odstraní až po zápisu a synchronizaci
exportu. Pokud export selže, tabulka zůstane. Ověřte dokončený export a
výsledek nástroje před startem staršího image, který vyžaduje původní přesnou
množinu tabulek. Aplikační automatický stav v exportu není uložený a znovu
se odvozuje z lokálního katalogu.
