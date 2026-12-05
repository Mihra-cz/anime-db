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

## V6.5-A3 – ověření Python závislostí

Kandidát z 5. 12. 2026 vychází z Git SHA
`453c549af3939a330f62e4cf137f022b69904d4e`. FastAPI 0.163.2 je první
opravená verze pro [GHSA-f56c-v883-vx8r](https://github.com/fastapi/fastapi/security/advisories/GHSA-f56c-v883-vx8r).
Zranitelná 0.163.1 se týká i formulářových rout AnimeDB. Pydantic 2.14.4
obsahuje opravy validace, garbage collectoru a spotřeby paměti v Jiteru
a vyžaduje přesně pydantic-core 2.50.5. Metadata FastAPI a pydantic-core
zachovávají stejné požadavky na ostatní balíčky. Instalovaný graf má stejných
29 distribucí z locku a aplikační wheel `anime-db==0.1.0`.
Rozsahy v `pyproject.toml` pokrývají zvolenou sestavu.
[FastAPI 0.163.2](https://github.com/fastapi/fastapi/releases/tag/0.163.2) ·
[Pydantic 2.14.4](https://github.com/pydantic/pydantic/releases/tag/v2.14.4)

Aktualizační inventura vychází z [PyPI](https://pypi.org/). Poslední stabilní
verze se posuzuje pro každý balíček podle jeho deklarovaného rozsahu, pokud
jej projekt uvádí, a dostupnosti Linux wheelu pro CPython 3.12 na obou
architekturách. Společný graf ověřil resolver pro sloupec **Kandidát**.
Univerzální wheel používají obě architektury. U platformního wheelu byl pro
každou ověřen odpovídající manylinux artefakt.

| Balíček | Výchozí | Poslední stabilní | Kandidát | ARM64 a AMD64 | Změna |
| --- | --- | --- | --- | --- | --- |
| annotated-doc | 0.0.6 | 0.0.7 | 0.0.6 | univerzální | beze změny |
| annotated-types | 0.8.0 | 0.8.0 | 0.8.0 | univerzální | beze změny |
| anyio | 4.16.0 | 4.16.0 | 4.16.0 | univerzální | beze změny |
| certifi | 2026.10.23 | 2026.11.20 | 2026.10.23 | univerzální | beze změny |
| click | 8.5.1 | 8.5.1 | 8.5.1 | univerzální | beze změny |
| fastapi | 0.163.1 | 0.165.1 | 0.163.2 | univerzální | bezpečnostní patch |
| h11 | 0.16.0 | 0.16.0 | 0.16.0 | univerzální | beze změny |
| httpcore | 1.0.9 | 1.0.9 | 1.0.9 | univerzální | beze změny |
| httptools | 0.9.0 | 0.9.0 | 0.9.0 | platformní | beze změny |
| httpx | 0.28.1 | 0.29.0 | 0.28.1 | univerzální | beze změny |
| idna | 3.20 | 3.21 | 3.20 | univerzální | beze změny |
| jinja2 | 3.1.6 | 3.1.6 | 3.1.6 | univerzální | beze změny |
| markupsafe | 3.0.4 | 3.0.4 | 3.0.4 | platformní | beze změny |
| opentelemetry-api | 1.45.2 | 1.46.1 | 1.45.2 | univerzální | beze změny |
| pillow | 13.0.0 | 13.0.0 | 13.0.0 | platformní | beze změny |
| pip | 25.0.1 | 26.3 | 25.0.1 | univerzální | výchozí installer A2 |
| pydantic | 2.14.3 | 2.14.4 | 2.14.4 | univerzální | patch validace a paměti |
| pydantic-core | 2.50.4 | 2.50.5 | 2.50.5 | platformní | přesná vazba Pydantic |
| python-dotenv | 1.2.4 | 1.2.4 | 1.2.4 | univerzální | beze změny |
| python-multipart | 0.0.34 | 0.0.34 | 0.0.34 | univerzální | beze změny |
| pyyaml | 6.0.3 | 6.0.4 | 6.0.3 | platformní | beze změny |
| sqlalchemy | 2.1.9 | 2.1.10 | 2.1.9 | platformní | beze změny |
| starlette | 1.10.0 | 1.10.0 | 1.10.0 | univerzální | beze změny |
| typing-extensions | 4.16.0 | 4.16.0 | 4.16.0 | univerzální | beze změny |
| typing-inspection | 0.4.5 | 0.4.5 | 0.4.5 | univerzální | beze změny |
| uvicorn | 0.54.0 | 0.55.0 | 0.54.0 | univerzální | beze změny |
| uvloop | 0.23.0 | 0.23.0 | 0.23.0 | platformní | beze změny |
| watchfiles | 1.3.0 | 1.3.0 | 1.3.0 | platformní | beze změny |
| websockets | 17.4 | 17.4 | 17.4 | platformní | beze změny |

PyPI, OSV, GitHub Advisory Database a upstream advisories byly podkladem
pro bezpečnostní kontrolu. U starších nálezů pro
[Starlette](https://github.com/Kludex/starlette/security/advisories),
[python-multipart](https://github.com/Kludex/python-multipart/security/advisories)
a [Pillow](https://github.com/python-pillow/Pillow/security/advisories)
už lock obsahuje verze s opravami. Pillow 13.0.0 například opravuje
[GHSA-78g4-xqwv-q3g8](https://github.com/python-pillow/Pillow/security/advisories/GHSA-78g4-xqwv-q3g8)
v přibaleném OpenJPEG. Pro ověřované verze Pydantic a ostatních aplikačních
balíčků se v použitých zdrojích další dotčená verze nepotvrdila. Samotné
databázové dotazy OSV a GitHub vynechaly i potvrzené upstream upozornění FastAPI.

pip 25.0.1 spadá do rozsahů šesti nalezených advisories. Týkají se zpracování
nedůvěryhodných archivů, instalovaných metadat a indexových odkazů. Pro A3
zůstává instalační cesta omezená na oficiální PyPI wheely se schváleným
SHA-256 a offline wheel z vlastního exportu. Aplikace nepřijímá balíčky k
instalaci přes své HTTP API. Případná aktualizace pipu patří do samostatné
revize instalačního základu.
[GHSA-4xh5-x5gv-qwph](https://github.com/advisories/GHSA-4xh5-x5gv-qwph) ·
[GHSA-6vgw-5pg2-w6jp](https://github.com/advisories/GHSA-6vgw-5pg2-w6jp) ·
[GHSA-58qw-9mgm-455v](https://github.com/advisories/GHSA-58qw-9mgm-455v) ·
[GHSA-jp4c-xjxw-mgf9](https://github.com/advisories/GHSA-jp4c-xjxw-mgf9) ·
[GHSA-wf93-45jw-7689](https://github.com/advisories/GHSA-wf93-45jw-7689) ·
[GHSA-qwm4-qh6w-59xr](https://github.com/advisories/GHSA-qwm4-qh6w-59xr)

Pip s `--require-hashes` a `--only-binary=:all:` vyřešil 29 wheelů pro
každou architekturu. SHA-256 byl spočten z bajtů souborů z
`files.pythonhosted.org` a porovnán s metadaty vydání PyPI.
[Lock](../requirements-runtime.lock) obsahuje oba hashe tam, kde se
platformní artefakty liší.

AMD64 image `animedb-a3-local:amd64-453c549` vznikl z čistého exportu SHA
s upraveným lockem. Image ID má hodnotu
`sha256:f93ef75967ebeef276993f1338fe267a49f1b73ef9c7f492088887cb072ae204`.
Prošel `pip check` i porovnání instalovaných distribucí s lockem. Metadata
aplikačního wheelu potvrdila setuptools 84.2.1, image běžel s CPython
3.12.16, Debianem Trixie a FFmpeg/ffprobe 7.1.5 ze snapshotu A2. Image
zachovává uživatele `animedb`, pracovní adresář `/app`, deklarované ENV a
výchozí Uvicorn CMD.

Výchozí CMD prošel startem s read-only rootfs, oddělenými tmpfs, vypnutou
sítí a bez hostitelských bindů. `/health`, `/`, `/reorganization`,
`/catalog/all`, `/media-check` a `/metadata-review` vrátily 200.
Cílená regrese poslala běžná URL-encoded a multipart formulářová data na
`/preferences/title-name`. Platný vstup nastavil cookie a vrátil 303,
chybějící povinné pole vrátilo 422, neplatná hodnota 400. Neplatný bool
v query parametru vrátil 422. SQLite v9 měla `integrity_check = ok`, žádné
porušení cizích klíčů a po HTTP kontrole stejný SHA-256. Aplikační
`probe_video` načetla kodek, čas, rozměry a jazyk audia ze syntetického
klipu vytvořeného FFmpeg.

Cílený pytest výběr v AMD64 image skončil výsledkem **612 prošlo**.
Pokrýval konfiguraci, AniList/HTTPX, artwork a Pillow, katalog, Media
Check, metadata, reorganizační routy, runtime evidenci G1.1 a validační
testy deploymentu. V prvním běhu dostal test detekce nepřipojeného adresáře
adresář uvnitř `/tmp` připojeného jako
tmpfs. Zopakování stejného výběru v dočasné zapisovatelné vrstvě bez mountu
`/tmp` prošlo. Dva související testy prošly i s původními piny v
izolovaném kontejneru.

Render testovacího Compose modelu ověřil trojici vstupů approved V2,
stejné příkazy a UID/GID aplikace, read-only rootfs i read-only mediální
bind bez vytváření zdrojové cesty. Ověření použilo konfiguraci a syntetická
data. Před nasazením zbývá nezávislá validace, nativní ARM64 build a runtime
smoke test. Místní builder podporoval jen AMD64. Úplná pytest sada zůstává
mimo rozsah tohoto ověření. Kontrola před případným nasazením zahrnuje dostupnost předchozího release,
image a schválené generace pro návrat podle provozního návodu níže.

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
