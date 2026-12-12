# Postupný katalog SHA-256 na Nexusu

F1 a F2 zavedly kód, jednotky a první schválené nasazení. F3 potvrdila
úplné pokrytí prvotního katalogu. Od 12. 12. 2026 je na Nexusu nasazená
také F4 pro automatické doplnění po dokončené E7 reorganizaci. Syntetické
testy F4 prošly. Automatická aktivace po nové skutečné produkční E7
reorganizaci zatím nebyla end-to-end ověřena.
[Produkční checkpoint](../../../docs/PROJECT_STATUS.md#nexus-po-v65-f4-a-servisní-stránce--12-12-2026)

## Příprava schválené release

V existujícím override `compose.v6.yaml` nastavte u `hash-catalog` přesně
stejný verzovaný `image` jako u služby `app`. Nové Compose vstupy schvalte
stávajícím postupem Approved V2. Do stejného rootem spravovaného
`/usr/local/libexec/anime-db` jako `reorganization_autostart.py` patří
`hash_catalog_service.py`. Jednotky nainstalujte bez jejich spuštění a bez
povolení timeru. Worker používá existující DB a vlastní zámek v `/state`.

## Aditivní migrace F2

Produkční SQLite v9 na Nexusu už tabulku SHA katalogu obsahuje. Tento postup
slouží k zavedení katalogu při schválené migraci. Při zastaveném webu
a workeru a po konzistentní záloze použijte z nové schválené generace:

```sh
sudo /usr/bin/python3 /usr/local/libexec/anime-db/hash_catalog_service.py --migrate-schema
```

Příkaz kontroluje zámek stávající instance a přidá tabulku a index ve stejné
SQLite DB. `user_version` zůstává 9. Spusťte web až po úspěšné migraci
a ověřte `/health`. Startup kontroluje přesnou množinu tabulek.

## Rozsah a limity dávek

Worker doplňuje pouze chybějící SHA-256 pro jedinečné způsobilé cesty v unii
videí, externích titulků a nepřiřazených externích titulků. Používá bezpečné
relativní cesty a vynechává kořenový namespace `IMPORT`. Výchozí dávka má
měkký rozpočet 30 minut, strop 8 MiB/s, 64 kandidátů v každé ze dvou skupin
(titulky a videa) a osm úspěšně hashovaných videí. Limity CLI lze přepsat
schváleným příkazem služby v Compose.

## Automatický provoz F4

1. Koordinátor uloží záměr pro přesný, ručně schválený E7 běh. Záměr je svázán
   s identitou požadavku, schválení, manifestu a Approved V2. Aktivace vyžaduje
   doložené dokončení stejného běhu a privátní potvrzení koordinátoru NORMAL.
2. Po obnovení aplikace hostitel ověří shodu schválené generace s běžící
   aplikací a jejími bindy, dostupnost aplikace a CIFS RO. Read-only kontrola
   v aplikaci vyžaduje guard NORMAL odpovídající manifestu, schema v9,
   integritu SQLite a pokrytí katalogu.
3. Je-li katalog úplný, záměr se uzavře bez spuštění dávky. Pokud některé
   způsobilé cesty nemají SHA a timer je volný, hostitel ho zapne pro omezené
   dávky vázané na týž manifest. Po čistém dokončení dávky s úplným pokrytím
   hostitelská služba `animedb-hash-catalog-finalize.service` podmínky znovu
   ověří. Vypne pouze timer spravovaný
   daným životním cyklem a potvrdí stav `disabled/inactive`.
4. Po restartu lze bezpečně zopakovat potvrzený rozpracovaný přechod. Dávky
   využívají zachované kurzory a uložené výsledky. Historický report nebo
   veřejný progress samy nezakládají nový běh. Při STOP nebo nepotvrzených
   podmínkách automatika přechod neprovede.

## Ruční spuštění a dokončení

Ruční doplnění zůstává dostupné při běžícím webu, guardu NORMAL, NAS RO
a platné Approved V2. Po samostatném schválení lze jednou spustit
`animedb-hash-catalog.service`. Zkontrolujte souhrn v journald, odezvu webu
a propustnost NAS. Stabilitu metadat CIFS lze ověřit opětovným otevřením
malého vzorku bez čtení obsahu. Pro další omezené dávky na dosud nehashovaných
cestách lze poté dočasně povolit a spustit timer příkazem
`sudo systemctl enable --now animedb-hash-catalog.timer`. Použijte ho jen
mimo probíhající automatický cyklus F4.

U ručně spuštěného timeru odpovídá za vypnutí správce. Po úplném pokrytí
a ověření integrity SQLite a žurnálu nechte případnou běžící dávku přirozeně
skončit. Znovu ověřte pokrytí a vypněte pouze timer.

```sh
sudo systemctl disable --now animedb-hash-catalog.timer
systemctl is-enabled animedb-hash-catalog.timer
systemctl is-active animedb-hash-catalog.timer
```

Očekávané hodnoty jsou `disabled` a `inactive`. Service jednotku, schválený
Compose profil, image, `file_hashes`, cursor, lock a žurnál zachovejte.
Na Nexusu byl ruční postup proveden při uzavření F3 dne 12. 12. 2026 po
potvrzení úplného pokrytí.

## Význam uloženého SHA-256

Uložené hashe a jejich metadata dokládají dřívější katalogizaci dané cesty.
Při výměně souboru na stejné cestě zůstává uložená hodnota beze změny.
V7 využije hash a velikost k výběru kandidátů a cíleně ověří aktuální obsah
pro rozhodnutí o exact duplicate. Celoknihovní přehashování při startu,
nový periodický full scan a plošná invalidace hashů jsou vyloučeny.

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
