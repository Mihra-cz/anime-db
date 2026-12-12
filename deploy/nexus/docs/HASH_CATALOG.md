# Postupný katalog SHA-256 na Nexusu

F1 dodává kód a jednotky. Nasazení, migrace a první spuštění patří do
samostatně schválené F2. Na Nexusu byly obě etapy nasazeny a provozně ověřeny.
Profil `hash-catalog` se zapíná výslovně. Stav produkce po F3 uvádí
[datovaný přehled](../../../docs/PROJECT_STATUS.md#nexus-po-v65-c2d-a-f3--stav-ověřený-12-12-2026).

## Příprava schválené release

V existujícím override `compose.v6.yaml` nastavte u `hash-catalog` přesně
stejný verzovaný `image` jako u služby `app`. Nové Compose vstupy schvalte
stávajícím postupem Approved V2. Do stejného rootem spravovaného
`/usr/local/libexec/anime-db` jako `reorganization_autostart.py` patří
`hash_catalog_service.py`. Jednotky nainstalujte bez jejich spuštění a bez
povolení timeru. Worker používá existující DB a vlastní zámek v `/state`.

## Aditivní migrace

Při zastaveném webu a workeru a po konzistentní záloze použijte z nové
schválené generace:

```sh
sudo /usr/bin/python3 /usr/local/libexec/anime-db/hash_catalog_service.py --migrate-schema
```

Příkaz kontroluje zámek stávající instance a přidá tabulku a index ve stejné
SQLite DB. `user_version` zůstává 9. Spusťte web až po úspěšné migraci
a ověřte `/health`. Startup kontroluje přesnou množinu tabulek.

Po samostatném schválení spusťte `animedb-hash-catalog.service` jednou a
zkontrolujte souhrn v journald, odezvu webu a propustnost NAS. Stabilitu
metadat CIFS ověřte opětovným otevřením malého vzorku bez čtení obsahu.
Až poté povolte a spusťte `animedb-hash-catalog.timer`. Výchozí dávka má
měkký rozpočet 30 minut, strop 8 MiB/s, 64 kandidátů v každé ze dvou skupin
(titulky a videa) a osm úspěšně hashovaných videí. Limity CLI lze přepsat
schváleným příkazem služby v Compose.

## Dokončení jednorázového katalogu

Timer doplňuje pouze chybějící SHA-256 pro jedinečné způsobilé cesty v unii
videí, externích titulků a nepřiřazených externích titulků. Používá bezpečné
relativní cesty a vynechává kořenový namespace `IMPORT`. Po úplném pokrytí
a ověření integrity SQLite a žurnálu nechte případnou běžící dávku přirozeně
skončit. Znovu ověřte pokrytí a vypněte pouze timer.

```sh
sudo systemctl disable --now animedb-hash-catalog.timer
systemctl is-enabled animedb-hash-catalog.timer
systemctl is-active animedb-hash-catalog.timer
```

Očekávané hodnoty jsou `disabled` a `inactive`. Service jednotku, schválený
Compose profil, image, `file_hashes`, cursor, lock a žurnál zachovejte.
Na Nexusu byl tento postup proveden 12. 12. 2026 po 100% pokrytí. Stav
`disabled/inactive` dokládá řízené ukončení jednorázové operace.

Uložené hashe i jejich metadata zůstávají evidencí katalogizace dané cesty.
Změna souboru na stejné cestě uložený výsledek automaticky nezmění.
V7 využije hash a velikost k výběru kandidátů a cíleně ověří aktuální obsah
pro rozhodnutí o exact duplicate. Celoknihovní přehashování při startu,
nový periodický full scan a plošná invalidace hashů jsou vyloučeny.

Pokud vzniknou dosud nehashované způsobilé cesty, lze po kontrolovaném
provozním ověření a schválení dočasně použít
`sudo systemctl enable --now animedb-hash-catalog.timer`. Po doplnění pokrytí
platí stejný postup vypnutí.

Automatické spuštění po budoucí reorganizaci a samočinné vypnutí timeru jsou
plánované jako V6.5-F4 a zatím neexistují. Do té doby platí ruční postup výše.

## Návrat ke starému image

Ve schváleném servisním okně zastavte timer, worker a web. Ještě z aktivní
schválené generace s F1 spusťte:

```sh
sudo /usr/bin/python3 /usr/local/libexec/anime-db/hash_catalog_service.py --rollback-schema hashes-before-rollback.jsonl
```

Použijte čerstvý název výstupu. Export se ukládá do lokálního `/state` a
synchronizuje se na disk před odstraněním hashové tabulky. Při chybě exportu
tabulka zůstane. Identita SQLite souboru, uživatelská data a evidence
původního guardu se zachovají. Po úspěchu přepněte na schválený starší image
a jeho Compose konfiguraci.
