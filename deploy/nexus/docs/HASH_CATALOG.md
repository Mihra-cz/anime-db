# Postupný katalog SHA-256 na Nexusu

F1 dodává kód a jednotky. Nasazení, migrace a spuštění patří do samostatně
schválené F2. Běžný Compose start profil `hash-catalog` nezapíná.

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

Timer postupně doplňuje hashe evidovaných cest, kterým výsledek chybí.
Jakmile cesta má uložený SHA-256, další dávky ji vyřadí už v SQLite. Při
změně souboru na téže cestě zůstane uložený původní hash i jeho metadata.
Budoucí V7 při importu cíleně ověří jen kandidáty nalezené podle hashe a
velikosti.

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
