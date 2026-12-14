# AnimeDB – Roadmap

## Jak roadmapu číst

Tento dokument je autoritou pro verzovaný vývojový plán a progress AnimeDB.
[PROJECT_STATUS](PROJECT_STATUS.md) popisuje současný cíl, technologie a business
semantics; [HISTORY](HISTORY.md) zachycuje významné technické milníky minulosti.
[README](../README.md) je vstupní rozcestník a provozní návod.

Verze zde znamenají vývojové etapy, nikoli číslo Python balíčku. Hotovo označuje
dokončený rozsah etapy, ne bezchybnou produkční knihovnu. Plánováno neznamená
implementováno ani povolení k zahájení práce. Orientační směry vyžadují před
zahájením revizi scope; nejsou novým závazným feature backlogem aktuální verze.

Po významné změně scope nebo stavu verze se aktualizuje tato roadmapa.
Běžný implementační commit automaticky nevytváří nový roadmap bod.
Průběžné test counts, session logy a jednotlivé commity sem nepatří.

## Přehled verzí

| Verze | Stav | Hlavní cíl |
| --- | --- | --- |
| V1 | Hotovo | Databáze a bezpečný sken |
| V2 | Hotovo | Strukturovaný katalog |
| V3 | Hotovo | Překlady a ruční validace |
| V4 | Hotovo | Použitelné webové rozhraní |
| V5 | Hotovo | Stabilní hierarchie, metadata a číslování včetně navazující stabilizace |
| V6 | Produkčně uzavřeno 22. 11. 2026 | Jednorázová reorganizace existující knihovny, včetně backendu, frontendu a technického ověření výsledku |
| V6.5 | A, C, D, E, F a H dokončeny a nasazeny (E uzavřena 14. 12. 2026). Následuje krátké předimportní posouzení a B; samostatné G zrušeno. | Údržba závislostí, jednodušší webové UX, výkon, Completeness UI, CSV a postupný SHA-256 katalog |
| V7 | Plánováno | Ručně spuštěný scan Anime/IMPORT, rozpracované dávky, Review a explicitní dokončení importu |
| V7.5 | Plánováno | Release Tracking a pokročilé sledování pokračování |
| V8 | Neschváleno | Historický námět automatického sledování NASu |
| V9 | Orientační / k revizi | Jellyfin / Shoko integrace |
| V10 | Orientační / k revizi | Vizuální anime knihovna |

## V1 – Databáze a bezpečný sken

Stav: Hotovo.

- Cíl: vytvořit opakovatelný index knihovny s technickou analýzou médií.
- Přínos: SQLite evidence videí a streamů, párování externích titulků,
  aktualizace změněných souborů a ochrany proti ztrátě katalogu při výpadku NAS.

## V2 – Strukturovaný katalog

Stav: Hotovo.

- Cíl: seskupit soubory podle anime a jeho částí místo pouhého výpisu cest.
- Přínos: strukturované přehledy a detail, rozpoznání sezón/technických složek,
  klasifikace obsahu a základní episode numbering. Současnou podobu těchto
  autorit dále zpřesnila V5; její semantics popisuje PROJECT_STATUS.

## V3 – Překlady a ruční validace

Stav: Hotovo.

- Cíl: spolehlivě evidovat CZ/SK překlad a ruční ověření hardsubu.
- Přínos: sdílená normalizace jazyků, přehled interních/externích titulků,
  nezávislé CZ/SK stavy a ruční hardsub rozhodnutí zachovaná při skenu.

## V4 – Použitelné webové rozhraní

Stav: Hotovo.

- Cíl: zpřístupnit katalog, překlady a technické údaje v praktickém webovém UI.
- Přínos: filtry, globální hledání, přirozené řazení, title detail a zachování
  navigačního kontextu v URL. Pozdější UI polish nenahrazuje dokončený základ V4.

## V5 – Stabilní hierarchie, metadata a číslování

**Stav: Hotovo**

### Cíl V5

Vybudovat stabilní logickou identitu collection/title/video a ručně potvrzovanou
metadata integraci, oddělenou od fyzické struktury NAS. Rozsah zahrnuje číslování
a navazující stabilizaci hierarchy, duplicit, variant, media workflow a UI nad
reálnými případy. Nezahrnuje fyzické přejmenování, přesun nebo import médií.

### Hotovo

- Ruční hierarchy/review, persistentní split a grouping authority, bezpečný
  rebuild/reconciliation a explicitní Season/Part kontext.
- Logical numbering, potvrzené duplicity, ruční varianty, Media Parts,
  fractional Recap a supplementary ordinal včetně derived review.
- AniList search/fetch, persistentní kandidáti, ruční metadata vazby,
  count/range evidence, metadata requirement a completion.
- Media Check, audio/subtitle fakta a ruční rozhodnutí, M:N kompatibilita
  externích titulků se skutečnými fyzickými video reprezentacemi.
- Katalogová a season presentation, responzivní UI, index Všechna anime
  v Hierarchy Review, lidské AniList chyby, artwork thumbnails a české language labely.
- Shared read modely, bounded loading a regresní ochrany manual authority,
  GET bez semantic writes a lifecycle parity.

Současné funkční kontrakty a auditovaný baseline popisuje PROJECT_STATUS.
Historický metadata closure checkpoint není totéž co dnešní finální V5
closure audit.

### Uzavření V5

Finální nezávislý V5 closure audit skončil s verdiktem **PASS** (checkpoint
`659fb89`). Stabilizace manual-first authority a lifecycle napříč hierarchy,
duplicitami, variantami a groupingem byla dokončena a žádný známý V5 closure
blocker nezůstává otevřený.

Closure V5 sama neznamenala ruční úklid produkční DB ani zahájení V6;
obojí proběhlo až samostatně přes vstupní gate níže.

### Vstupní gate V6 (Pre-V6) — uzavřeno, PASS

Formální closure V5 nespouštěla V6 automaticky. Pre-V6 gate tvořily kroky:

1. UX/UI polish existujících V5 workflow — beze změny domain semantics a
   bez nových authority heuristik; platí `člověk > automatika; nejistota →
   Review`. Není to nová verze, neotvírá V6 a nesmí měnit authority/domain
   kontrakty V5 — slouží pouze ke zjednodušení a sjednocení obsluhy
   existujících workflow před ručním cleanupem DB.
2. Ruční cleanup produkční DB pomocí existujících V5 workflow.
3. Dořešení skutečných review položek bez mass automatic fixes.
4. Fresh read-only hierarchy audit.
5. Fresh read-only metadata audit.
6. Fresh read-only Media Check audit.
7. Fresh read-only supplementary audit.
8. Zahájení V6.

Toto byl vstupní gate, nikoli další samostatná verze. Všechny kroky jsou
dokončené: finální Pre-V6 closure audit (2026-09-27, baseline `05984ff`)
skončil s BLOCKER 0, REVIEW 0 a CLEANUP 0 a V6 byla formálně zahájena.
Closure checkpoint a vědomě otevřené položky popisuje
[PROJECT_STATUS](PROJECT_STATUS.md#pre-v6-closure-checkpoint).

Kontrola úplnosti knihovny (completeness) **není** vstupní podmínkou V6.
Rozhodnutí z 2026-09-27 ji původně zařadilo na konec V6. Nové schválené
rozdělení odděluje technické ověření reorganizace (V6) od uživatelské
Completeness stránky (V6.5) a pokročilého Release Trackingu (V7.5).

## Schválený směr – Completeness V6.5 / Release Tracking V7.5

Completeness vyhodnocuje evidované lokální Season/Part z `CatalogTitle` a
`CatalogCollection` podle uložených, ručně potvrzených externích metadat.
Dokončení vydávání vychází z uloženého stavu metadat. Kandidát metadat
neposkytuje autoritu pro očekávaný rozsah.

- Očekávaný rozsah se porovnává se standardními canonical/logical identitami.
  Potvrzené sekundární duplicity a varianty počet nenavyšují. Úplná sada Media
  Parts může tvořit jednu epizodu. Doplňkový obsah standardní mezery nevyplňuje.
- Automatický stav **Kompletní** označuje úplnou doloženou řadu dokončeného
  vydání. **Nekompletní** označuje alespoň jednu doloženou mezeru. **K ověření**
  pokrývá nedokončené vydávání, chybějící potvrzení a konflikty rozsahu,
  identity či reprezentace. Výsledek se odvozuje při otevření přehledu.
- Pro jednotlivou doloženou mezeru lze uložit **Mám / čeká na import**,
  **Sháním** nebo **Nebudu shánět**. Volba **Bez rozhodnutí** pracovní stav
  ruší. Mám / čeká na import je jediný stav pro soubor mimo aktivní knihovnu.
  Pracovní rozhodnutí nemění očekávané ani dostupné počty ani automatický stav.
- Ruční autorita úplnosti (H2) má dvě nezávislé, odvolatelné podoby:
  potvrzení, že konkrétní doplňková položka se započítává do počtu epizod
  provideru, a ruční označení části za kompletní s uloženým důvodem. Člověk
  má přednost před automatikou. Ručně kompletní část se nepočítá mezi
  nekompletní části ani do souhrnu chybějících epizod; její automatické
  mezery zůstávají viditelné v detailu.
- Kosmetická aktualizace metadat (název, synopsis, artwork a jiná popisná
  pole) ani opětovné potvrzení stejné nepřerušené vazby AniList ruční
  rozhodnutí nezneplatní. Po skutečné změně vazby nebo věcného rozsahu
  (ID, počet epizod, formát, stav vydávání) se rozhodnutí H2 deaktivují
  a návrat původní hodnoty je automaticky neobnoví; platí až nové potvrzení.
- Pro celou kolekci lze samostatně uložit nebo zrušit **Nebavilo / nebudu
  shánět**. Toto rozhodnutí využije V7.5 při vyřazování kolekce a jejích
  pokračování z aktivního seznamu k získání. Přidání samostatné OVA, Special
  nebo Bonusu jej neskryje; nová Season, Part nebo Cour vyžaduje nové potvrzení.
- **Schválený rozsah sledování (13. 12. 2026).** Prioritou jsou standardní
  epizody existujících Season, Part a Cour podle skutečné logické struktury.
  Samostatná OVA, Special, Bonus, shorts a technické materiály nevytvářejí
  automatickou povinnost doplnění ani nekompletní sezónu a nedostávají nové
  povinné stavy **Sháním**. Existující ručně potvrzené pokrytí konkrétního
  doplňku v rozsahu provideru (H2) zůstává.
- Aktuální online ověření pokračování a dosud neevidovaných Season, Part,
  Film či OVA patří do V7.5. V7.5 bude vycházet z bezpečných provider relations.
  Podobnost názvu ani filename příbuznost neprokazují.

Technické ověření V6 nepotřebuje hotovou stránku Completeness. Platí
`člověk > automatika; nejistota → Review`.

## V6 – Řízená reorganizace knihovny na NAS

Stav **V6 PRODUCTION CLOSED** (22. 11. 2026). Produkční E7 má 5 917
dokončených akcí, E7H 279 ověřených odstranění prázdných adresářů a
produkční guard je NORMAL. Uzavření zahrnuje ověření SQLite, návrat do RO
provozu a nasazení webového hotfixu. Podrobnosti a důkazy uvádí
[produkční closure](V6_PRODUCTION_CLOSURE_2026-11-22.md).

V6 řeší jednorázovou reorganizaci existující knihovny a technické ověření
jejího výsledku. Není průběžným importem nových souborů. Bezpečné komponenty
V6 lze později znovu použít ve V7; samo o sobě to nepovoluje nový provozní běh.

Historické implementační milníky této etapy. Naming (61 choices, actionable 0) a Physical Layout Review
(32 choices, actionable 0, basis mismatch 0) jsou uzavřené. P1A/P1B jsou committed
a produkční rollout v8→v9 je dokončený; shared Season persistence je podporovaná.
P2B pure canonical parser core je implementovaný. Read-only Target Planner
foundation s D01–D06, post-state projection a řízený container locator contract
jsou implementované. Immutable execution manifest, deterministic serialization,
read-only dry-run/preflight a execution foundations E1–E7A jsou implementované
v povoleném izolovaném rozsahu. E3B vynucuje durable identity evidence pro jednu
scratch action. E4A read-only restart inspekce existujícího scratch kontextu
po zániku původního procesu vrací diagnostiku a STOP bez recovery authority;
je HOTOVO po nezávislém review s výsledkem PASS. Nejde o potvrzené reboot/mount
recovery.
E5A integruje jednu syntetickou scratch Video MOVE action s testovací SQLite
a validovanými DB_RECONCILED/COMPLETE; je HOTOVO po nezávislém review s výsledkem
PASS.
E5B read-only diagnostika přerušené scratch Video MOVE operace je HOTOVO
po nezávislém review s výsledkem PASS. Spojuje E4A s inspekcí původní E5A
SQLite, odmítá SQLite připojení při sidecarech a vždy vrací STOP k ručnímu
rozhodnutí.
E6A provádí přesně dvě navazující syntetické Video MOVE akce v jednom novém
scratch kontextu, journalu a SQLite, s oddělenou identity evidence a ověřenými
mezistavy R1/R2; je HOTOVO po nezávislém review s výsledkem PASS.
E6B přidává explicitně opt-in scratch writer/maintenance výluku pro společný
SQLite/root binding na jednom hostiteli; je HOTOVO po nezávislém review s výsledkem
PASS. Výchozí produkční writery nezapojuje a produkční readiness gates nesplňuje.
Úzký ručně schvalovaný rollback jedné přerušené scratch Video MOVE je HOTOVO
po nezávislém review s výsledkem PASS; obecný/produkční ani automatický rollback
neexistuje.
E7A sekvenčně provádí celý sealed scratch manifest (PRIMARY Video MOVE a KEEP)
pod výhradní E6B maintenance s prefixovými R0→Rn SQLite transakcemi; nejasný
stav znamená STOP bez automatického retry, resume či rollbacku. Je HOTOVO
po nezávislém review s výsledkem PASS.
E7E verzovaný Windows root binding je HOTOVO po nezávislém review s výsledkem PASS.
Nové v2 manifesty pečetí explicitní Windows root do identity; generation,
fresh parity a final verification používají stejný sealed kontext. V1 zůstává
historicky čitelný bez nové execution authority; v1 ani nesvázaný v2 kontext
nemohou získat produkční readiness. Nexus je připravené cílové prostředí,
nikoli automaticky autorizovaný executor.
Explicitní produkční vstup nyní používá stejné E7 nad existující SQLite/knihovnou,
fresh preflight, runtime/E6B výluku a schválený E7H cleanup před NORMAL.
Chrání IMPORT/Duplicates a podporuje oddělený RW worker a RO běžnou aplikaci;
podrobnosti jsou v [provozním kontraktu](V6_PRODUCTION_REORGANIZATION.md).
Konkrétní RW mount a produkční execution byly ověřeny pro běh 22. 11. 2026.
Automatické resume, obecný produkční rollback a crash recovery zůstávají
mimo implementovaný rozsah. P2C authoritative context resolution a
inkrementální scanner routing mají první omezený řez, zbytek je odložený.
Schválená naming pravidla uvádí [V6_NAMING_CONTRACT](V6_NAMING_CONTRACT.md).

### Vývoj a fyzické provedení k 2026-11-10

Datovaný provozní stav, nikoli trvalé nastavení. Skutečnou konfiguraci popisuje
[architektura instalace](../deploy/nexus/docs/ARCHITECTURE.md).

| Oblast | Stav |
| --- | --- |
| Backend reorganizace a webová příprava (preview, manifest, schválení) | Implementováno |
| Aplikace na Nexusu | Podle zadání běží release `3d145ee`; během tohoto vývoje bez produkční inspekce |
| Hostitelský koordinátor a webový E7H | Implementace pro izolované ověření, na Nexusu **nenasazeno** |
| Nginx edge | Nasazený, v reálném E7 neověřený |
| Fyzická reorganizace NAS | **Neprovedena** |
| Technické ověření výsledku a closure V6 | Čeká na fyzické provedení |

Selektivní hash několika relevantních ZIP archivů ve V6 není SHA-256 katalog videí;
ten patří do V6.5.

### V6.3 – Oddělení logical owner identity od fyzické cesty

Tato část zachycuje vývojové checkpointy a jejich tehdejší gates před
produkčním během. Výsledek živého běhu je v [produkční closure](V6_PRODUCTION_CLOSURE_2026-11-22.md).

- P1A je committed: runtime/rebuild/grouping/scanner internals
  rozlišují title owner ID, planned owner handle a locator; ambiguity zůstává review.
- P1B je committed a produkční rollout v8→v9 je COMPLETE (`user_version = 9`).
  Compatibility v9 povoluje NOT NULL nonunique title locator s indexem,
  persistuje current grouping authority přes owner FKs a selected-title rows
  a vrací 409 při nejednoznačném legacy single-path title lookupu. Jednorázový
  grouping backfill převádí pouze jednoznačné existující owners, missing history
  zachová bez authority a nejednoznačnost odmítne. Produkční migrace převedla
  13 decisions / 24 legacy refs na 18 current title owner FKs, 6 history-only
  NULL-owner refs a 12 target collection FKs. Stávající source locators
  a Naming/Layout choices zůstaly beze změny.
- P2B pure canonical parser core je implementovaný: strict formatter grammar,
  immutable lexical alternatives včetně supplementary ambiguity a explicitní
  canonical coordinate provenance. P2C authoritative context resolution
  a routing nových souborů jsou odložené; parser není zapojený do scanneru
  a produkční chování se nezměnilo. D01 formatter podporuje Film/Bonus/CM/Menu, D03 explicitní variant suffix;
  parser pro nové formy a grammar Other zůstávají pending.
  P1B ambiguity guard proto zůstává aktivní: nový soubor ve shared Season
  containeru bez další authority zůstává Review. Target Planner stávající
  owner IDs zná a P2C není jeho prerequisite.
- Target Planner foundation je implementovaný: čistá derived
  projekce, read-only coverage, full namespace/path preflight, duplicate safety
  diagnostic a deterministic double simulation. D04 je quarantine, ne delete;
  future purge má hard fresh physical-primary regular-file existence gate.
  Pure post-state projekce zachovává known identities/evidence, technické lanes
  Subs/Duplicates/#recycle a kontroluje settled target/container fixed point.
  CM/Promo fan-out jednoho title může mít explicitní Extras anchor bez nového ownera.
  Filename boundary je schválená: `Video.filename` zůstává source/parser evidence,
  V6 execution mění physical locator `relative_path`, nikoli historical filename.
  Stejný contract platí pro `UnresolvedExternalSubtitle.filename`. Post-state API
  přijímá explicitní carried execution evidence; accounting je COMPLETE,
  INCOMPLETE nebo UNKNOWN, po reloadu bez evidence default UNKNOWN. Closure gate
  vyžaduje i skutečnou scratch DB kopii, locator-only patches a normální read-only
  loader se simulated post-execution snapshotem, včetně negative reloadu bez evidence.
  Tento historický foundation checkpoint ponechával execution, potvrzení NAS plánu,
  P2C a Completeness UI pending. Navazující E fáze jsou popsané níže;
  Completeness UI je podle nového rozdělení samostatná V6.5.
  P2C není prerequisite reorganizace ani read-only post-state verification,
  je však required před ordinary write-capable scanner rescanem canonical tree.
  První omezený řez P2C podporuje read-only rescan kompletního nezměněného post-state
  v rozsahu commitnuté schválené planner/execution projekce, ordinary guard
  a zachování source filename; bez zápisů, owner inference nebo rematchingu.
  Přesná IDs/locator patches, fresh inventory,
  warning approvals a původní expected post hash s carried evidence jsou povinné;
  odchylka v kontrolované projekci/evidenci znamená STOP. Gate neporovnává celý
  DB snapshot: source filename, metadata nebo overrides mimo tuto projekci nemusejí
  být pokryté. Session s otevřenou transakcí včetně SELECT autobegin i bind Connection
  transakce se odmítá před DB operací, bez ukončení práce volajícího; flush/Core UPDATE
  nejsou commit evidence. Known filename/locator divergence blokuje ordinary scan
  bez evidence. Nezávislé closure review potvrdilo uzavření všech původních nálezů.
  Celé P2C zůstává otevřené.
  Scratch-only R2 přidává volitelný completion rescan uvnitř původního živého
  E7G owneru před close, s úplným acknowledged E1 journalem, finálním committed
  Rn, identity pins a E6B výlukou před/po nezávislém R1 čtení. Bez nového journalu,
  restart authority nebo kombinace s E7H cleanupem; receipt je pouze diagnostika.
  R2 neposkytuje restart authority a neřeší ordinary scanner crash window.
  Post-completion selhání vyžaduje reconciliation se zachováním původní silnější
  klasifikace; jiná pozdní chyba má fázi P2C_COMPLETION. Pre-execution odmítnutí
  zůstává oddělené; žádný retry, rollback ani resume nevzniká.
  Tento scratch řez nepokrýval obecný durable completion ingress, crash recovery,
  post-cleanup admission, úplný canonical ingress ani produkční executor.
  Nedával oprávnění k NAS execution ani k ordinary write-capable rescan
  canonical stromu.
  Scratch-only R3 přidává persistentní scanner STOP před první E7 filesystem
  operací, nezávislý na PID/flocku; ordinary přímý i webový scan a startup
  kontrolují známou execution evidenci. Marker zůstává i po R2 úspěchu, bez
  automatického release/recovery. Chybějící marker se zbylou E1/E7 evidencí je
  STOP. [Kontrakt a omezení](V6_EXECUTION_MANIFEST.md#p2c-r3-persistentní-stop-pro-ordinary-scanner)
  nerozšiřují scope na NAS/produkční executor. F1 opravuje synchronní library-root
  lookup na lexikální admission, sjednocuje DB-derived scratch binding a doplňuje
  dvouprocesové race/discovery regrese i produkční SQLite kompatibilitu.
  První scratch-only řez P2C-R3 prošel nezávislým review a F1 closure review.
  Durable execution guard chrání ordinary scanner a startup při známé nedokončené
  execution. Obecné reconciliation, produkční integrace a ostatní otevřené hranice
  P2C zůstávají nedokončené. Tento scratch checkpoint nedával oprávnění
  k produkční NAS execution.
  Funkční scratch přechod používá původní `resume_scanning=True` a explicitní
  `complete_reorganization(engine, root)`: pod E6B ověří COMPLETE historii,
  committed locators a původní DB/FS projekci a připojí NORMAL ke stejnému guardu.
  SCANNING nyní dovoluje pouze R1 read-only ověření; před prvním běžným
  zápisovým scanem je nutný NORMAL. Stejný izolovaný E7 owner podporuje trvalý
  lokální parent mimo `/tmp` a soubory nad 8 MiB s blokovým hashováním, bez
  převzetí existující knihovny nebo rozšíření produkčního mount allowlistu.
  Volitelný `database_parent` odděluje SQLite a veškerou E7 evidenci od media
  parentu přes původní maintenance binding/guard. MOVE zůstává na jednom media
  mountu; CIFS capability ani skutečný běh na dvou filesystemech nejsou prokázané.
  Po uzavření execution funguje nový webový startup a původní scanner zvládá
  přidání, technickou aktualizaci, výměnu na známé cestě a standardně potvrzené
  odstranění. Známou hierarchy identitu chrání aktuální DB, historický manifest
  není trvalý seznam neměnných souborů. Toto neuzavírá celé P2C ani production gate.
  V tomto checkpointu bránily produkční připravenosti neřešené crash window
  a napojení skutečných writerů na durable admission/storage.
- [Immutable execution manifest a read-only preflight](V6_EXECUTION_MANIFEST.md)
  zachycují jeden fresh plán, exact warning acknowledgements, locator-only
  patches a carried duplicate evidence. Versioned canonical payload má stabilní
  hash; dry-run jej nepřepočítává na nový plán a stale input zastaví.
  Manifest-level PRIMARY/LOW criticality nemění Naming/Layout/Metadata;
  Mini Dra se standalone authority je PRIMARY, Bonus/DramaCD nejsou automaticky LOW.
  Současných 11 Overlord/Tenki criticality decisions je explicitně uzavřených jako
  LOW podle úzkého human allowlistu v execution contractu; externí gates trvají.
  Readiness vyžaduje skutečný Windows root, snapshot/DB backup evidence,
  maintenance a ověřenou write/rename capability. Current read-only audit je
  záměrně NOT_READY. Implementované execution foundations rozlišuje přehled
  níže; produkční execution tím není povolená.

### V6 execution foundations

| Fáze | Rozsah | Stav |
| --- | --- | --- |
| E1 | [Durable execution journal](V6_EXECUTION_MANIFEST.md#e1-durable-execution-journal) | HOTOVO |
| E2A | [Scratch-only safe rename](V6_EXECUTION_MANIFEST.md#e2a-izolovaná-filesystem-rename-primitive) | HOTOVO |
| E2B | [Scratch-only journal/filesystem coordination](V6_EXECUTION_MANIFEST.md#e2b-scratch-only-koordinace-jedné-action) | HOTOVO |
| E3A | [Scratch-only durable identity evidence](V6_EXECUTION_MANIFEST.md#e3a-scratch-only-durable-file-identity-evidence) | HOTOVO |
| E3B | [Povinná integrace evidence do scratch execution](V6_EXECUTION_MANIFEST.md#e3b-povinná-durable-identity-evidence-ve-scratch-coordination) | HOTOVO |
| E4A | [Read-only restart inspekce](V6_EXECUTION_MANIFEST.md#e4a-read-only-restart-inspekce) | HOTOVO |
| E5A | [Jeden scratch Video MOVE a testovací SQLite](V6_EXECUTION_MANIFEST.md#e5a-jeden-scratch-video-move-a-testovací-sqlite) | HOTOVO |
| E5B | [Read-only FS/DB diagnostika po přerušení](V6_EXECUTION_MANIFEST.md#e5b-read-only-fsdb-diagnostika-po-přerušení) | HOTOVO |
| E6A | [Dvě navazující scratch Video MOVE akce](V6_EXECUTION_MANIFEST.md#e6a-dvě-navazující-scratch-video-move-akce) | HOTOVO |
| E6B | [Lokální spolupracující maintenance boundary](V6_EXECUTION_MANIFEST.md#e6b-lokální-spolupracující-maintenance-boundary) | HOTOVO |
| Ruční scratch rollback | [Jedna přerušená Video MOVE](V6_EXECUTION_MANIFEST.md#ručně-schválený-rollback-jedné-scratch-video-move) | HOTOVO |
| E7A | [Sekvenční jádro pro celý sealed manifest](V6_EXECUTION_MANIFEST.md#e7a-sekvenční-execution-jádro) | HOTOVO |
| E7C | [Read-only vyúčtování souborů a adresářů Target Planneru](../app/target_planner_coverage.py) | HOTOVO, nezávislé review PASS |
| E7D | [Úplná locator-only DB projekce R0→Rn](V6_EXECUTION_MANIFEST.md#e7d-úplná-locator-only-db-projekce) | HOTOVO, nezávislé review PASS |
| E7E | [Verzovaný Windows root binding](V6_EXECUTION_MANIFEST.md#e7e-verzovaný-windows-root-binding) | HOTOVO, nezávislé review PASS |
| E7F | [Bezpečná příprava cílových adresářů](V6_EXECUTION_MANIFEST.md#e7f-bezpečná-příprava-cílových-adresářů) | HOTOVO, nezávislé review PASS |
| E7G | [Úplné scratch fyzické file actions](V6_EXECUTION_MANIFEST.md#e7g-úplné-scratch-fyzické-file-actions) | HOTOVO, nezávislé review PASS |
| E7H | [Schválený úklid prázdných původních adresářů](V6_EXECUTION_MANIFEST.md#e7h-schválený-úklid-prázdných-původních-adresářů) | HOTOVO, nezávislé review PASS |

HOTOVO u E1–E7A označuje pouze dokončený povolený izolovaný rozsah.
E1 poskytuje append-only durable journal, writer lock, strict loading a validovaný
lifecycle; načtená historie vyžaduje reconciliation, bez automatického resume.
E2A používá `RENAME_NOREPLACE` bez overwrite/fallbacku a explicitní
durability/uncertainty výsledky. E2B koordinuje jednu scratch action
s novým journalem a živým inode pinem. E3A ukládá durable filesystem metadata
včetně dev/inode a plný content SHA-256. E3B sdílí jeden nový scratch context,
vyžaduje ověřenou durable evidence před PENDING a rename, durable FS_APPLIED
po potvrzeném rename a nezávislou verification i nové E3A MATCH před FS_VERIFIED.
Identity evidence sama neopravňuje k execution; FS_VERIFIED není DB_RECONCILED
ani COMPLETE. Nejednoznačný výsledek znamená STOP/reconciliation bez automatického
retry či resume. Persistentní dev/inode a hash nenahrazují živý inode pin ztracený
po restartu ani neprokazují fyzickou provenance. E4A načte existující scratch
důkazy a popíše filesystem stav, ale kontinuitu identity nechává UNKNOWN
a vždy vyžaduje STOP/ruční vyhodnocení. Nevytváří execution kontext, nic
nezapisuje a nepokračuje v operaci.
E5A ponechá původní writer a živé pins otevřené pro jednu syntetickou Video MOVE
action. Po FS_VERIFIED atomicky uloží přesné Video locator patches do testovací
SQLite. DB_RECONCILED/COMPLETE vyžadují potvrzený commit a nezávislé ověření DB,
fyzického stavu, journalu a schváleného post-state hashe. Původní `execute()`
dál končí na FS_VERIFIED. Restart/resume ani produkční DB lane nevznikají.
E6A má samostatného privátního ownera omezeného na dvě PRIMARY MOVE akce
A → B. B vyžaduje durable COMPLETE A, nezávislé ověření R1 a původní fyzické
identity. R1/R2 jsou úplné projekce z ověřeného R0 a sealed locator patches;
finální expected_post_hash se vyžaduje až u R2. Selhání B nevrací dokončenou A.
Veřejná jednoakční API ani E4A/E5B recovery rozsah se nerozšiřují.

**V6 je produkčně uzavřená.** Běh 22. 11. 2026 ověřil ARM64 na Raspberry Pi 5
(Nexus), schopnost CIFS rename na použitém sdílení a provedení E7/E7H na skutečné
knihovně Synology. Produkční vstup používá původní E7 a E6B. Výsledek schváleného
běhu, výluku a návrat do RO dokládá
[produkční closure](V6_PRODUCTION_CLOSURE_2026-11-22.md).

Výše uvedené scratch testy pokrývaly izolované základy. Tehdejší scratch limit
8 MiB neměl platnost pro produkci a opakované plné hashování velkých videí
vyžaduje samostatné výkonnostní posouzení. Automatické resume, obecný produkční
rollback a crash recovery nejsou implementované. Odolnost vůči skutečnému
výpadku napájení nebyla v produkci testována.

INFO-1 (možný fd leak při selhání `os.fdopen` po `os.dup` v E1) a INFO-2
(možné zavření recyklovaného čísla fd v jednom regresním testu) zůstávají
otevřené; dokončení foundations neznamená jejich vyřešení.

### Postup V6

Orientační pořadí; podrobné členění fází se stanoví až při jejich schválení.

1. Canonical naming a struktura (naming kontrakt, Naming Review a Layout Review).
2. Planner a preview konkrétních operací včetně webového ovládání.
3. Bezpečný execution základ (transakce cest, manifest, rollback/recovery).
4. Fyzický a logický úklid NAS, včetně disposition potvrzených duplicit.
5. Technické ověření výsledného filesystem/SQLite stavu, coverage, identity,
   subtitle vazeb a návratu do běžného provozu.
6. Dokončení webového workflow a closure V6; uživatelská Completeness není gate.

V7 import začíná až po closure V6.

### Cíl a hranice

- Sjednotit fyzickou strukturu NAS podle potvrzené hierarchy; každé anime
  má vlastní root a explicitní části/sezóny.
- Navrhovat přejmenování video souborů i externích titulků podle confirmed
  metadat a potvrzených lokálních identit. Candidate metadata nejsou autorita.
- Nejprve vytvořit plán a preview konkrétních operací. Žádná fyzická změna
  nesmí proběhnout bez explicitního potvrzení uživatele.
- Cílové cesty nesmějí kolidovat. Návrh musí rozlišit supplementary ordinal,
  Media Part, variantu a potvrzenou duplicitu a zachovat subtitle compatibility.
  Chybějící či nejednoznačnou autoritu musí vrátit k review, ne vymyslet.
- V6 nesmí opravovat neuklizená V5 data ani znovu nezávisle hádat jejich hierarchii.

### Cílové názvy

Schválená pravidla rootu, Season složek, prefixů, tokenů `SxxEyy` /
`SxxPyyEzz`, Media Part `MPxx`, Recap pozic a supplementary obsahu jsou
v [V6_NAMING_CONTRACT](V6_NAMING_CONTRACT.md); tamtéž je seznam dosud
otevřených design otázek. Kontrakt není hotový filename formatter: konkrétní
názvy všech reprezentací musí projít preview a kontrolou kolizí.

### Webové workflow a technické ověření V6

V6 zahrnuje celý reorganizační backend i frontend. První webový řez
`/reorganization` poskytuje read-only stav DB a explicitně vyžádaný aktuální
náhled existujícího planneru: SOURCE → TARGET, operace, stavy, kolize,
coverage a adresáře. GET neinventarizuje knihovnu. Náhled má omezenou dobu
požadavku, nepersistuje plán a neposkytuje execution ani approval backend.
Neúplné coverage, BLOCKED a REVIEW nezakládají execution readiness; ani
úplné plánovací pokrytí není fyzicky ověřený výsledek.

Druhý webový řez přidává [schválení přesného canonical manifestu](V6_WEB_APPROVAL.md),
konkrétní warning acknowledgements, CSRF a jednorázové hostitelské převzetí
po kontrole originálu, aktuálního stavu, runtime.lock a RW CIFS policy.
Současná LAN aplikace je administrace bez nových účtů či přihlašování.
Webové dokončení doplňuje asynchronní žádost o přípravu skutečného RW
manifestu a samostatný start request schváleného SHA. Hostitelský koordinátor
používá pevný verzovaný worker a původní approval ledger/E7, odstavuje aplikaci
a writery a po ověřeném NORMAL obnovuje aplikaci. Nginx zůstává nezávislý,
zobrazuje původní progress.json a přes úzký Unix socket nabízí skutečný živý
E7H návrh s předvýběrem všech způsobilých prázdných stromů a možností
zachovat jednotlivé adresáře včetně jejich rodičů. Rozhodnutí používá původní
CleanupProposal/CleanupApproval, evidence a verifikaci. Nevzniká druhý engine,
move journal ani webový RW mount. CLI zůstává diagnostickou alternativou.

Vedle izolovaných testů prošel skutečný `manual_one_shot` v existujícím M8 V2
LABu s `approved_root`, Docker workery a CIFS: [M11 PASS](V6_M11_MANUAL_LAB_REVALIDATION.md).
Snapshot a Windows výluka v M11 byly simulované. Produkční výsledek skutečného
ručně řízeného běhu a obnovy RO je doložen v [closure](V6_PRODUCTION_CLOSURE_2026-11-22.md).
Případný další samostatně schválený běh vyžaduje aktuální RO/RW evidence
a ochranné kroky z [runbooku koordinátoru](../deploy/nexus/docs/V6_COORDINATOR.md).

Závěrečná produkční kontrola doložila všech 5 917 operací a jejich identity
v rozsahu manifestu, 9 211 změněných polí cest v SQLite, přesnou množinu 279
odstraněných adresářů a návrat do RO provozu. E7 ověřil uložené vazby titulků
jako součást porovnání aplikačních tabulek s projekcí schválených změn cest.
E7H ověřil schválená odstranění a pravidla ochrany `IMPORT`, `Duplicates`
a systémových adresářů. Samostatný obsahový audit titulků a obsahu chráněných
podstromů zůstává nedoložený v dostupných closure podkladech. Konkrétní
doklady a hranice uvádí
[rozsah technického ověření](V6_PRODUCTION_CLOSURE_2026-11-22.md#rozsah-technického-ověření).

## V6.5 – Údržba, UX, výkon a práce s katalogem

Aktuální produkční stav, kontext uzavření V6 a pravidla spolupráce shrnuje
[předávací dokument V6.5](V6_5_HANDOFF.md).

### V6.5-A – Údržba a aktualizace

**V6.5-A1 — dokončena 28. 11. 2026, PASS WITH NOTES.** Produkční release
[e17e7f3bc6fffbd3f7805018c06ca2cf6522255b](https://github.com/Mihra-cz/anime-db/commit/e17e7f3bc6fffbd3f7805018c06ca2cf6522255b)
nasadil Nginx Stable 1.30.8 na ARM64 a zachoval původní aplikační image i
Python závislosti. Nexus přešel na Docker Engine 29.10.1, Compose 5.8.1 a
Debian 13.8. Oprava stávajícího workflow Restic doplnila evidenci V6, approved
V2 a hostitelské helpery. Běžný snapshot a zkušební obnova vybraných položek
prošly. Podrobnosti uvádí [ověřený stav Nexusu po A1](PROJECT_STATUS.md#nexus-po-v65-a1).

**V6.5-A2 a A3 — dokončeny v kódu, v Git a v produkci.** A2 uzamkla
Python wheely, základní image a Debian snapshot. A3 aktualizovala FastAPI
a Pydantic. Nativní ARM64 build nasazený v D5 používá tyto locky a prošel
kontrolou závislostí a importů. [Postup sestavení](DOCKER_BUILD.md)

### V6.5-B – Zjednodušení webového ovládání reorganizace

**Plánováno, závazný směr schválen 13. 12. 2026.** B skutečně upraví
existující webové ovládání V6; nejde pouze o návrh budoucí V7. Současně
připraví znovupoužitelné části pro V7.

- Zjednodušit opakovaná potvrzení, opisování SHA a technických ID,
  opakované zadávání jména správce, zbytečné mezikroky a nepřehledný
  schvalovací proces.
- Vytvoření a uzamčení snapshotu v Synology DSM potvrdí správce checkboxem
  „Potvrzuji, že jsem vytvořil a uzamkl snapshot v Synology DSM.“ Po jeho
  zaškrtnutí se zpřístupní tlačítko **Pokračovat**, pokud jsou splněny
  ostatní relevantní podmínky. Checkbox je lidské potvrzení, nikoli
  automatický technický důkaz existence snapshotu. Žádné opisování kódů
  ze Synology.
- Technické kontroly, které aplikace dokáže provést sama, běží automaticky.
- Konkrétní plán fyzických změn má jedno přehledné schválení.
- Relevantní ochrany souborů, SQLite, záloha a bezpečný STOP zůstávají.
  Historickou kontrolní režii V6 nepřenášet na běžné operace V7; znovu
  použít jen mechanismy odpovídající skutečnému účelu.

Celkový grafický redesign webu je samostatná pozdější etapa až po funkčním
importu V7.

### V6.5-C – Výkon a vícejádrový provoz

**C1 dokončena.** Diagnostika navázala na měření D5 z 6. 12. 2026
(18,75 s při prvním načtení hlavní stránky a 15,31 s při opakovaném načtení).
**C2A a C2B** optimalizovaly výpočet naming badges a detekci epizod na hlavní
stránce. Obě změny jsou implementované a nasazené od 6. 12. 2026.
**C2D** prošlo produkčním ověřením téhož dne (PASS). Edge TTFB klesl
z 6,005 na 3,727 s při teplé cache a ze 7,865 na 5,161 s po pauze.
**C2C je odloženo**, oba cíle byly splněny.
[Datované měření C2D](PROJECT_STATUS.md#nexus-po-v65-c2d-a-f3--stav-ověřený-12-12-2026)

### V6.5-D – Completeness UI

Použít [schválený směr Completeness a Release Trackingu](#schválený-směr--completeness-v65--release-tracking-v75).
**D1–D5 jsou dokončeny.** D1, D2 a D4 jsou implementovány a commitnuty. D3 nasadila D1/D2, D5 nasadila D4 dne 6. 12. 2026. D4 řadí doložené mezery do první sekce, přidává globální souhrn, stavový panel a patičku verzí.

D1 zobrazuje očekávané a ověřené počty, doložené mezery a samostatná CZ/SK
fakta. D2 odvozuje stavy **Kompletní**, **Nekompletní** a **K ověření** z téže
projekce uložených metadat a lokálních videí. Pracovní stavy epizod včetně
sloučeného **Mám / čeká na import** a kolekčního **Nebavilo / nebudu shánět**
se ukládají samostatně a lze je změnit nebo zrušit. Stavy epizod vyžadují
doloženou mezeru a platnou autoritu dané části. Zastaralá rozhodnutí zůstávají
evidovaná pro export. Online ověření nových pokračování zůstává ve V7.5.

### V6.5-E – CSV export katalogu

**V6.5-E = COMPLETED — implementováno a produkčně nasazeno 14. 12. 2026.**
První implementace rozepisovala jednotlivé logické části. Před produkčním
nasazením byl požadavek upřesněn na souhrn po anime. Souhrnný export
(`bc13f13`) prošel nezávislou validací. Cílená oprava odlišila neurčitelný
počet (prázdná buňka) od skutečné nuly a po nezávislé revalidaci vznikl
finální commit
[6a9cfd2](https://github.com/Mihra-cz/anime-db/commit/6a9cfd23d31a10e2bfb4be458c493d39667b49b5).
Produkční nasazení 14. 12. 2026 prošlo (PASS):
export vrátil 164 řádků pro 164 kolekcí a GET nezměnil SQLite.
[Produkční checkpoint](PROJECT_STATUS.md#nexus-po-v65-e--14-12-2026)

Jeden read-only export **Exportovat katalog do CSV** z uložené SQLite.
Jeden řádek na kolekci, samostatný evidovaný titul má vlastní řádek.
Název používá webovou volbu Romaji/English. Export počítá evidované sezóny
a Part/Cour a dostupné logické epizody, filmy a doplňky. Tři procentní sloupce ukazují
pokrytí CZ/SK titulky, hardsubem a jejich sjednocení. Technické materiály jsou
mimo základ procent. Prázdná buňka v počtu značí neurčitelný počet,
nula skutečnou absenci. CSV pro Excel a LibreOffice používá UTF‑8 s BOM,
středník a desetinnou čárku.

**Známá neblokující omezení.** Bez explicitní vazby duplicity mohou dva
oddělené katalogové záznamy představovat tentýž film. Samostatný titul se
stejným názvem jako kolekce může vytvořit dva stejně pojmenované řádky.
Import ověřil LibreOffice Calc; Excel nebyl přímo testován.

### V6.5-F – Postupný SHA-256 katalog

**F1–F3 = COMPLETED — 12. 12. 2026.** Prvotní katalog je dokončený.
F1/F2 jsou nasazeny a provozně ověřeny.
F3 v produkční SQLite potvrdila uložené SHA-256 pro všechny způsobilé cesty
videí a externích titulků, integritu SQLite a bezchybný konec workeru.
Po přirozeném doběhnutí workeru byl deaktivován timer jednorázového
doplňování. V7 použije uložené výsledky k výběru kandidátů a cílenému
ověření exact duplicate. [Provozní kontrakt SHA-256](../deploy/nexus/docs/HASH_CATALOG.md)

**F4 – implementována a nasazena 12. 12. 2026.** Automatický životní cyklus
se váže na konkrétní dokončenou E7 reorganizaci. Před spuštěním ověřuje manifest
v guardu NORMAL, schválenou generaci, NAS RO, dostupnost aplikace a pokrytí katalogu.
Chybějící SHA doplňuje v omezených dávkách, umí pokračovat po restartu a po
ověření úplnosti deaktivuje vlastní timer. Ruční spuštění zůstává dostupné.
Běžný provoz nemá periodické přehashování knihovny.

Syntetické testy F4 prošly. Produkční ověření doložilo úplné pokrytí katalogu
a deaktivovaný timer. Automatická aktivace po nové skutečné produkční E7
reorganizaci zatím nemá end-to-end ověření.
[Produkční checkpoint F4](PROJECT_STATUS.md#nexus-po-v65-f4-a-servisní-stránce--12-12-2026)

### V6.5-G – Konsolidace testů

**Samostatná etapa zrušena 13. 12. 2026.** Dosud provedené testovací úpravy
zůstávají v historii. Cílené testování a odstraňování skutečných duplicit
v testech pokračuje běžně při vývoji navazujících etap. Nadále platí:
zachovat cílené regrese uložené hierarchie, subtitle facts, Completeness,
SQLite a provozní hranice E7/E7H.

Původní záměr (částečně provedeno): sloučit nadbytečné scénáře podle
pokrytého chování a rozsah určit podle existujících testů.

### V6.5-H – Ostatní odložené položky

**V6.5-H je dokončena v rozsahu schválených úkolů – 13. 12. 2026.**
Servisní stránka, H1, H2, H2-PERF a H3-FIX jsou implementovány, nezávisle
validovány a nasazeny. Uzavíracím releasem H byl
[716a308](https://github.com/Mihra-cz/anime-db/commit/716a308c50c90f449ed498251e5145ac5a699008).
Vědomě odložené položky níže zůstávají evidované.
[Produkční checkpoint H](PROJECT_STATUS.md#nexus-po-v65-h3-fix--13-12-2026)

**Servisní stránka – nasazena 12. 12. 2026.** Nový stav údržby umožňuje
rozlišit plánovanou údržbu, potvrzenou nedostupnost aplikace a stav s neznámou
příčinou. Produkčně byl ověřen nový endpoint `maintenance.json`, HTTP 503
během odstávky a HTTP 200 po obnovení aplikace. Zobrazení plánované údržby
novou stránkou při skutečné odstávce zatím nebylo produkčně ověřeno.
[Provozní dokumentace servisní stránky](../deploy/nexus/service-edge/README.md)

**V6.5-H2 – ruční autorita úplnosti – dokončena a nasazena 13. 12. 2026.**
Commit [bddd37d](https://github.com/Mihra-cz/anime-db/commit/bddd37d3deae97bf2aa312cf79b6d77d3214c1fc)
přidal potvrzení započítání doplňkové položky do počtu provideru a ruční
označení části za kompletní s důvodem. Obě rozhodnutí lze zrušit; historie
zůstává jako neaktivní řádek. Data jsou v samostatné tabulce
`completeness_authorities` ve schématu v9. H2 nemění soubory na NAS, cesty
videí, hierarchii ani metadata provideru. Produkčně ověřený případ je
High School DxD HERO se Special Episode 0: 12/12 standardních epizod,
1/1 potvrzený doplněk a stav Kompletní.
[Offline instalace a návrat](../deploy/nexus/docs/COMPLETENESS_DECISIONS.md#v65-h2--ruční-autorita-úplnosti)

**V6.5-H2-PERF – dokončena a nasazena 13. 12. 2026.** Commit
[5e9f308](https://github.com/Mihra-cz/anime-db/commit/5e9f308e92e319a82c1397de90250459fb33725a)
oddělil běžné SQLite zápisy H2/D2 od V6 guardu. Zápis používá prostou
transakci a sdílenou `writer_admission`. V produkci zápisy koordinuje
`runtime.lock`, který drží běžící aplikace, a životní cyklus koordinátoru.
Úplná kontrola V6 guardu zůstává při startu aplikace a v reorganizaci.
Guard ani journal se nezměnily. Syntetické x86 měření při 300 akcích
ukázalo POST 0,823 s před změnou a 0,054 s po ní. Produkční ARM64 POST
měřen nebyl. [Produkční checkpoint](PROJECT_STATUS.md#nexus-po-v65-h2-perf--13-12-2026)

**Architektonické pravidlo.** Sdílet existující mechanismy tam, kde odpovídají
účelu. Nevytvářet kopie funkcí lišící se jen parametry ani jednu univerzální
funkci se zbytečnými kontrolami pro nesouvisející operace. V6 guard patří
reorganizaci a jeho relevantní části může využít V7 import. Běžná uživatelská
SQLite rozhodnutí nepotřebují ověřovat historii V6. Skutečné DB invarianty,
transakce a koordinace údržby zůstávají; nový framework nevzniká.

**V6.5-H1 – souhrny Completeness – dokončena a nasazena 13. 12. 2026.**
Commit [2ba4fd4](https://github.com/Mihra-cz/anime-db/commit/2ba4fd4acba56f0461c05533d4887287113194c0)
uzavřel datový nález „24 vs 6“. Read-only diagnóza ukázala, že produkce
má 6 nekompletních částí a 24 chybějících standardních epizod; stránka
dřív zobrazovala počet částí pod popiskem chybějících epizod. Sekce se
nyní jmenuje „Nekompletní sezóny a části (N) · Chybí M epizod“ a
homepage i `/completeness` počítají souhrny se stejnou sémantikou.
Ručně kompletní část do obou souhrnů nevstupuje.

**V6.5-H3-FIX – stabilita ručních rozhodnutí – dokončena a nasazena 13. 12. 2026.**
Commit [716a308](https://github.com/Mihra-cz/anime-db/commit/716a308c50c90f449ed498251e5145ac5a699008)
opravil čtyři reprodukované problémy životního cyklu rozhodnutí: pracovní
stavy D2 přežijí kosmetickou aktualizaci metadat, opětovné potvrzení stejné
nepřerušené vazby AniList platná rozhodnutí nezneplatní, rozhodnutí H2 se po
skutečné změně věcného rozsahu deaktivují bez automatického obnovení a
samostatné doplňky neskryjí kolekční **Nebavilo / nebudu shánět**. Schéma
SQLite se nezměnilo a nebyla potřeba offline migrace. Sémantika je ověřena
syntetickými testy; produkce prošla smoke testem bez POST a bez změn metadat.

**Historické datové nálezy – vyhodnoceny v H.** Diagnóza potvrdila, že
16 českých externích titulků `confirmed_no_match` bez video targetu je
konzistentní evidence, nikoli 16 chyb: 12 odpovídá chybějícím standardním
epizodám, 3 chybějícím OVA a 1 (One Punch Man) vyžaduje případné ruční
ověření konkrétního vydání. Z 11 providerových rozdílů je 6 skutečně
nekompletních sezón (24 chybějících standardních epizod), High School DxD
HERO vyřešilo H2 a u zbylých 4 případů (1 Bonus, 3 OVA) diagnóza vysvětlila
rozdíl celkem 9 chybějícími doplňky. Uživatel rozhodl, že tyto doplňky nyní nejsou součástí
povinného sledování úplnosti. Vydání One Punch Man zůstává k případnému
ručnímu posouzení a není blockerem uzavření H.

**Vědomě odložené.** Automatické vyhledávání nových sezón a pokračování
patří do V7.5. P2C, canonical scanner routing, parser pro další tvary a
gramatika Other zůstávají vedené v [V6.3](#v63--oddělení-logical-owner-identity-od-fyzické-cesty)
a před V7 je projde krátké předimportní posouzení.
Fyzický purge je nadále samostatně neschválený. Datované nálezy o externích
titulcích, providerových počtech a dalších kvalitativních případech zůstávají
v [checkpointu Pre-V6](PROJECT_STATUS.md#pre-v6-closure-checkpoint).
Jde o historické podklady a před převzetím do práce se ověří aktuálnost.
Procenta úplnosti a CZ/SK jsou směrem k revizi. Stávající metadata completion
workflow a budoucí úplnost knihovny mají oddělený význam.

### Pořadí navazující práce

V6.5-H je uzavřená a samostatná etapa G zrušena (13. 12. 2026).
V6.5-E je uzavřená a nasazená (14. 12. 2026). Pořadí:

1. **Krátké předimportní technické posouzení** existujících komponent,
   zejména P2C, canonical routingu, scanneru, plánování a fyzických operací.
2. **V6.5-B** – skutečné zjednodušení existujícího webového ovládání V6;
   znovupoužitelné části pro V7 jsou vedlejším přínosem, nikoli náhradou.
3. **Dokumentační uzavření V6.5.**
4. **Zahájení V7** – ručně schvalovaný import.

Předimportní posouzení nepřeroste v nový velký vývojový projekt. V7.5 řeší
nová pokračování a Release Tracking. Celkový grafický redesign webu zůstává
až po funkčním importu V7.

## V7 – Bezpečný import a deduplikace

Stav: Plánováno. Začíná až po closure V6; Completeness UI patří do V6.5.
Navazuje na ověřenou hierarchii a řízenou cílovou strukturu, nikoli na nové
hádání identity při kopírování. Import není implementován.

Schválený funkční záměr popisuje [Koncept ručně řízeného importu](V7_IMPORT_WORKFLOW.md).
Technický návrh a konkrétní datový model teprve vzniknou.

- Cíl: bezpečně zpracovat neuspořádané zdroje z PC, archivy, zálohy, obnovy HDD,
  opakované downloady, různé encody/repacky/remuxy, poškozená videa a samostatné titulky.
- Uživatel ukládá incoming soubory přímo na Synology do trvale chráněného
  `Anime/IMPORT`. AnimeDB/Nexus nezprostředkovávají upload ani kopírování.
  Import analyzuje pouze tento scope přes RO účet, používá společné komponenty
  a Review; po potvrzení dokončeného kopírování, konkrétního fyzického plánu
  a explicitním kroku **Dokončit import** worker provede MOVE v jednom RW
  mountu stejného share. Aktualizuje dotčené záznamy bez automatického full scanu;
  kořen IMPORT se nikdy neodstraňuje.
- Scan spouští výhradně uživatel a jeho discovery scope je pouze `Anime/IMPORT`.
  Jde o budoucí explicitní režim existujícího scanneru a parseru, nikoli druhý
  scanner či reorganizační engine. Současný běžný scanner knihovny IMPORT
  nadále vynechává. V7 znovu použije existující editory, Review a bezpečné
  části V6 pro plánování, preview a schvalování fyzických operací.
- Rozpracované importní dávky mají perzistentní kontext navázaný na dosavadní
  model Video/ExternalSubtitle. Napříč přehledy je dostupný filtr **Nový import** /
  konkrétní dávka. Soubory během Review zůstávají v IMPORT; jejich cesta není
  finálním locatorem knihovny.
  Ruční rozhodnutí a průběh přežijí opuštění stránky i restart aplikace.
  Uživatel postupně řeší autority a nejasnosti existujícími editory a Review;
  samotný scan dávku nedokončuje. Přesný datový model a lifecycle určí návrh V7,
  bez paralelní katalogové databáze či nových authority heuristik.
  Perzistence dávky sama nezakládá automatické resume přerušených fyzických operací.
- Žádný automatický watcher ani pravidelné skenování IMPORTu nejsou součástí
  V7. Scan ani pozdější dokončení importu se nespouštějí automaticky.
- Před zařazením provést preflight **celého importního batche**:
  inventura → hash/technická analýza → porovnání s katalogem → návrh identit,
  duplicit/náhrad a subtitle vazeb → kompletní plán a preview → rozhodnutí uživatele.
- **Dokončit import** se nabízí až po vyřešení blokujících nejasností dávky.
  Před fyzickým provedením ukáže přesný plán SOURCE → TARGET a vyžaduje lidské
  potvrzení. Přesouvají se jen schválené soubory dávky z IMPORT do cílového stromu,
  bez přepisu existujícího cíle a bez celoknihovní V6 migrace. Kolize nebo
  neschválená duplicita znamenají Review/STOP. V7 nepřebírá automaticky všechny
  provozní kroky jednorázové V6 migrace; bezpečnou orchestraci určí technický návrh.
- Po ověření výsledku lze uklidit pouze skutečně prázdné zdrojové podsložky
  patřící schválené dávce. Kořen IMPORT, neznámé soubory a neprázdné složky se
  nemažou. Dokončení importu automaticky neodstraňuje obsah Duplicates;
  řízené odstranění potvrzených duplicit níže je samostatné explicitní workflow.
- Nové soubory dávky se porovnávají s platnými uloženými hash výsledky V6.5;
  každý import nemá znovu hashovat celou knihovnu. Chybějící hash není shoda.
- Shoda spolehlivého hashe celého souboru je důkaz exact duplicate s bezpečným
  výchozím „nekopírovat“. Filename je hint; stejná epizoda v jiné kvalitě,
  variantě nebo s jinými streamy nesmí být odmítnuta jen podle čísla.
- Samostatné subtitle assets, jazyk, kompatibilita, aktuální cesta a navržená
  cílová cesta zůstávají oddělené informace. Potvrzená vazba předchází rename návrhu.
- Plán počítá s karanténou/stagingem, kontrolovaným importem, auditem a možností
  návratu. Replacement nejprve ověří incoming soubor i novou kopii; teprve poté
  lze samostatně nabídnout odstranění původní verze. Funkční kopie se nemaže předem.
- Přesuny, přejmenování a mazání vždy vyžadují explicitní potvrzení.
- **Řízené odstranění schválených duplicit z `Anime/Duplicates`** musí pokrýt
  kopie vzniklé původní V6 reorganizací, pozdějšími V7 importy i dalšími
  potvrzenými deduplikačními operacemi. Uživatel vybere konkrétní fyzické kopie;
  workflow ověří zachovávaný PRIMARY, identity a související titulky, získá
  explicitní schválení a provede bezpečné odstranění s aktualizací SQLite
  a trvalou evidencí. Duplicate relation sama není delete authority. Různé
  encody a legitimní varianty lze ponechat; kořen Duplicates zůstává chráněný
  i po vyprázdnění. Ve V6 se fyzické mazání duplicit neimplementuje.

Výsledky V6.5 jsou uložené podle cesty v `file_hashes`. V7 použije hash
a velikost k výběru kandidátů a cíleně ověří jejich aktuální obsah. Samotná
duplicate relation nedokládá bitovou shodu.

## V7.5 – Release Tracking a pokročilé sledování pokračování

Stav: Plánováno. Navazuje na Completeness a bezpečný import.

Pokročilé sledování nových Season, Part, Filmů, OVA a dalších pokračování
vychází z potvrzených metadata vazeb a bezpečných provider relations.
Zachovává výše schválené pracovní stavy a rozhodnutí „Nebavilo / nebudu shánět“
i oddělení faktické existence pokračování od aktivního backlogu. Candidate
nebo podobnost názvu nevytváří autoritu; nejednoznačnosti vyžadují Review.
Provider relations a tento workflow dosud nejsou implementované.

## V8 – Automatické sledování NASu

Stav: **Neschváleno, neimplementováno.** Historický námět automatického
sledování NASu není schváleným plánem ani závaznou navazující etapou V7.
V7 používá pouze ručně spuštěný scan IMPORTu a explicitní dokončení importu.
Případný budoucí návrh watcheru nebo pravidelného skenu vyžaduje nové výslovné
rozhodnutí o potřebě a rozsahu; nesmí obejít lidskou autoritu ani bezpečnostní
kontrakty. Tato roadmapa jeho implementaci neschvaluje.

## V9 – Jellyfin / Shoko integrace

Stav: Orientační / k revizi. Dosud neimplementovaný dlouhodobý směr.

Zachovaný záměr: odkazy na přehrání, předávání externích ID, případné `.nfo`,
historie sledování a Shoko jako anime identifikační backend; Jellyfin má řešit
přehrávání/transkódování. AnimeDB zůstává katalogem a správcem knihovny.
Konkrétní integrační kontrakty a rozsah vyžadují revizi před implementací.

## V10 – Vizuální anime knihovna

Stav: Orientační / k revizi. Celá etapa není implementována.

Zachovaný záměr: vizuální knihovna s obaly/dlaždicemi, přehledy nově přidaných,
nepřeložených, kompletních či neúplných titulů a filmů/OVA/Specials, bohatším
detailem a případně watch-state z Jellyfinu. Responzivita a malé artwork miniatury
už existují ve V5; nejsou tímto znovu plánovány ani důkazem dokončení V10.
Před zahájením se musí přehodnotit, co po dřívějších UI změnách ještě dává smysl.

## Podklady a hranice rekonstrukce

Vývojová struktura V1–V10 pochází z historického PROJECT_STATUS, dostupného přes
`git show 4769df4:docs/PROJECT_STATUS.md`; samostatné V11 ani další verze doloženy nejsou.
V1–V4 zachovávají dokončené cíle. V5 používá rozšířený hierarchy/metadata/numbering
scope a aktuální rozhodnutí o uzavírání, nikoli starou značku dokončení.

Původní V6 nadpis „Úplnost knihovny“ nepřebíráme jako poslední scope: pozdější
Season/Part/Media Part a supplementary podklady počítají s fyzickými návrhy
a aktuální rozhodnutí při docs review určuje V6 jako řízenou reorganizaci NAS.
Rozhodnutí z 2026-09-27 zařadilo audit úplnosti na závěr V6. Nové schválené
rozdělení toto členění zpřesňuje: V6 dokončuje jednorázovou reorganizaci existující
knihovny a technické ověření. V6.5 převzala Completeness UI a perzistentní SHA-256 katalog,
které jsou nasazené. Jednorázové doplnění katalogu skončilo 12. 12. 2026.
V6.5 zahrnuje také optimalizace,
konsolidaci testů a další odložené úkoly. V7 přidává ručně spuštěný IMPORT scan,
rozpracované dávky, Review a explicitní dokončení s opětovným použitím scanneru,
parseru, editorů a bezpečných částí V6; V7.5 pokročilý Release Tracking.
Historické doménové kontrakty deduplikace, titulků a lidské autority tím nezanikají.
V8 je neschválený historický námět; V9–V10 zůstávají stručnými orientačními směry
bez nového detailního odsouhlasení.

Technická chronologie zůstává v HISTORY. Tato rekonstrukce žádnou budoucí
funkci neimplementuje ani automaticky nezahajuje další etapu.
