# Reprodukovatelné sestavení AnimeDB

Dockerfile používá oficiální Python 3.12.16 na Debianu Trixie. Připnutý
víceplatformový index `sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b`
obsahuje ARM64 manifest `sha256:c61cffc3bacb94ed026ff8b45d5114b7693dd0420baca0a1ace0e3d0ce9035fd`.
Jeho čtyři rozbalené vrstvy se shodují s prvními čtyřmi vrstvami
produkčního image `anime-db:v6-e17e7f3`. Původní digest indexu v produkčních
metadatech chybí. Připnutý index obsahuje i AMD64
manifest `sha256:05a994d2344eb364cc186910f4fc8786a38215f39f00d0acc25bff33a08f4177`
pro běžný vývoj a LAB.

- `pyproject.toml` deklaruje podporované verze. `requirements-runtime.lock`
  určuje přesné přímé i tranzitivní závislosti pro image. Obsahuje také pip
  25.0.1 z původního Python image. Pip ověří SHA-256 každého instalovaného
  wheelu a selže, pokud pro danou platformu nenajde kompatibilní wheel
  se schváleným hashem.
- `requirements-build.lock` připíná setuptools 84.2.1. Tuto verzi uvádí
  pole `Generator` původního aplikačního wheelu. Setuptools bez extras
  nemá další závislosti. Aplikační wheel vzniká v oddělené fázi bez sítě a
  instaluje se bez řešení závislostí. Sestavení končí přes `pip check`.
- `deploy/docker/debian.sources` směruje APT na archiv Debianu a jeho
  bezpečnostní archiv k 8. 11. 2026 19:57:06 UTC. Dockerfile vyžaduje
  `ffmpeg=7:7.1.5-0+deb13u1`, včetně `ffprobe` ze stejného balíčku.
  Kontrola podpisů a hashů zůstává aktivní. Výjimka `Check-Valid-Until: no`
  platí jen pro historické snapshoty, jejichž metadata mají prošlou
  platnost.

## Sestavení a ověření

Použij čistý checkout konkrétního plného SHA a Docker s BuildKitem. Pro
lokální vývojový build použij nativní platformu. ARM64 parametr je pro
samostatné ověření produkční architektury na nativním nebo emulovaném
builderu mimo produkci.

```sh
docker buildx build --platform linux/arm64 --no-cache --load \
  -t animedb-a2-local:arm64-check .
docker image inspect animedb-a2-local:arm64-check \
  --format '{{.Id}} {{.Os}}/{{.Architecture}}'
```

Na hostiteli s ARM64 runtime zkontroluj `python -VV`, `python -m pip list`,
`python -m pip check`, `dpkg-query -W`, `ffmpeg -version` a
`ffprobe -version` uvnitř image. Pro smoke test použij dočasnou SQLite a
prázdný adresář knihovny. Ověř `GET /health` po startu Uvicornu. Pro dva
nezávislé buildy použij totožný checkout, argumenty a platformu, vždy
`--no-cache` a dva rozdílné tagy. Porovnej inventáře a aplikační soubory.
Porovnání ID image a `.RootFS.Layers` navíc ukáže případné rozdíly
v metadatech a časových razítkách.

Při schválené změně závislostí ověř verze proti kontraktu
`pyproject.toml`, vyber kompatibilní Linux wheely pro obě platformy
a ověř jejich SHA-256 proti údajům PyPI. Aktualizuj úplný lock včetně
tranzitivních závislostí a zkontroluj diff i skutečný inventář v image.
Změna Python image nebo APT snapshotu vyžaduje samostatnou kontrolu
architektur, podpisů, FFmpeg a celého inventáře systémových balíčků.

## Budoucí nasazení na Nexus

**Návrh nativního ARM64 ověření.** V samostatně schváleném běhu sestav
konkrétní SHA pod testovacím tagem mimo aktivní checkout. Spusť pouze
kandidátní kontejner s dočasnou SQLite a prázdnou knihovnou, s vypnutou
sítí a bez produkčních bindů. Zopakuj kontrolu inventářů, start, `/health`
a ověření FFmpeg/ffprobe na syntetickém souboru.

Po nezávislé revizi a nativním testu vyber přesný schválený Git SHA,
sestav image pod novým release tagem se skutečným UID/GID a zaznamenej jeho
ID. Pro základní Compose, edge Compose a release override proveď
stage, review a approve nové generace approved V2. Ověř, že autostart
přijme stejné tři vstupy a že je k dispozici předchozí checkout, image a
schválený postup návratu. Před aktivací použij odpovídající části
[provozního návodu](../deploy/nexus/docs/RELEASE_UPDATE.md).
