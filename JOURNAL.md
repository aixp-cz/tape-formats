# JOURNAL

## 11:52 — start, výběr směru

Klíčová slova: ESP32, retro, bastlení. Prošel jsem existující experimenty (`_experiments`): 6502 smyčka, beeper polyfonie, barvy rámečku Spectra, flip-disc, e-ink, segmentovky… Kazetové záznamy osmibitů tam nejsou.

**Volba:** *Který osmibit měl nejodolnější kazetový formát — a co z toho plyne pro ESP32 jako „kazeťák“?*

Hypotézy, které chci ověřit simulací:

- H1: Formáty s absolutními časovými prahy (ZX Spectrum ROM, Apple II) snesou menší odchylku rychlosti pásky než formáty, jejichž symboly mají velký poměr délek (KCS 1:2, MSX).
- H2: Existuje zřetelná „Pareto hranice“ rychlost × odolnost; Spectrum ROM je rychlé, C64 pomalé, ale robustní (dvojí záznam + parita).
- H3: Pro přehrávání z ESP32 je lepší RMT periferie (přesnost 12,5 ns) než 8bit DAC / WAV se vzorkováním — vzorkovací kvantizace hran omezuje, jak moc se dá „turbo“ zrychlit.

Postup: Python simulátor (enkodéry 5 formátů → kanál: rychlost, wow/flutter, dolní propust, šum, kvantizace vzorkování → idealizované dekodéry s prahy podle originálních ROM). Vývoj simulátoru deleguji na subagenta (Sonnet), já ověřuji časování formátů z pramenů a navrhuji experimenty.

## 11:53 — ověření časování z pramenů, delegace

Ověřeno (Retro Isle disassembly ROM Spectra, C64-Wiki, Apple II Cassette Interface notes, MSX2 Technical Handbook, Wikipedia KCS):
- ZX: pilot 2168 T, sync 667/735 T, bit 0 = 2×855 T, bit 1 = 2×1710 T, MSB first. ROM LD-8-BITS: `LD A,+CB / CP B` — komentář v disassembly doslova „approx. 2,400 T states“. LD-EDGE-1: zpoždění 358 T + 59 T na průchod smyčkou. → Simulátor používá práh 2400 T (plná perioda) a timeout ~5300 T (můj odhad z přetečení B, neověřený přesně).
- C64: S/M/L = 2840/1953/1488 Hz (NTSC, plné periody 352/512/672 µs); PAL hodnoty se mezi prameny liší (C64-Wiki vs. měření z cbm-hackers). Bit 0 = S,M; 1 = M,S; marker L,M; LSB first; lichá parita. Simuluji NTSC.
- Apple II: header 770 Hz, sync 200 µs + 250 µs, bit 0 = 1 cyklus 2 kHz, bit 1 = 1 cyklus 1 kHz, MSB first, XOR checksum.
- MSX 1200 Bd: 0 = 1 cyklus 1200 Hz, 1 = 2 cykly 2400 Hz, start 0, 8 bitů LSB first, 2 stop. Pozor: originální BIOS počítá přechody v okně 3/4 bitu — subagent implementuje počítání pulzů (zjednodušení, poznamenám).
- KCS 300 Bd: 0 = 4× 1200 Hz, 1 = 8× 2400 Hz.

Delegace (Sonnet): (1) simulátor `sim/`; (2) firmware `firmware/tap-rmt/` — ESP32 přehrává TAP přes RMT s tick = 1 T-stav, pokus o build s lokálním ESP-IDF 5.2.1 (bez flashování, HW tu není).

Proč RMT: WAV na 44,1 kHz kvantuje hrany na 22,7 µs = ~79 T-stavů. Bit 0 má půlperiodu 855 T, takže chyba ~9 % na hranu — u standardní rychlosti neškodná, ale u turba to může být limit. To je H3.

## 11:54 — předregistrace: analytické předpovědi tolerance rychlosti (před výsledky simulace)

Rychlost k (k > 1 = páska běží rychleji, periody se zkracují 1/k). Mezní k z prahů dekodéru:
- ZX ROM: 0 (1710 T) přečtena jako 1, když 1710/k > 2400 → k < 0,713; 1 (3420 T) jako 0, když 3420/k < 2400 → k > 1,425; timeout 3420/k > 5300 → k < 0,645. **Předpověď: ~0,72–1,42** (širší, než H1 čekala!). Reálná ROM má navíc okno pilotního tónu a synchronizace, ty mohou rozsah zúžit — v simulaci jsou zjednodušené.
- Apple II: práh 750 µs mezi 500 a 1000 µs → **0,67–1,33**.
- C64 (pevné prahy uprostřed): S (352) → M, když 352/k > 432 → k < 0,815; M (512) → S, když 512/k < 432 → k > 1,185; M → L nad 592: k < 0,865. **Předpověď: ~0,87–1,18 — nejužší z pulzních formátů.** (Skutečný Kernal má prý adaptivní korekci rychlosti — ověřit, pokud zbude čas.)
- MSX (počítání pulzů, práh na geometrickém průměru 1697 Hz): poměr √2 → **~0,71–1,41**.
- KCS s pevnými hodinami buněk: rozjetí fáze za 11 bitů → odhad **±4–9 %** — nejcitlivější, protože jako jediný měří čas absolutně přes celý rámec.

Takže H1 je pravděpodobně špatně formulovaná: nerozhoduje „absolutní vs. relativní“, ale **poměr délek symbolů a umístění prahu** (ZX má poměr 1:2 a práh 1,40× od nuly; C64 jen 1,45:1 mezi S a M a práh 1,23×).

## 11:55 — korekce modelu C64

Zdroj (zinc64, „Analyzing C64 tape loaders“, cituje Commodore): Kernal používá pilotní krátké pulzy k synchronizaci časování a „can produce a correction factor which allows a very wide variation in tape speed“. Model s pevnými prahy tedy C64 křivdí → přidám variantu C64-adaptive (prahy škálované podle průměru pilotních pulzů). Rozdíl mezi oběma variantami sám o sobě ukazuje, co adaptace přinesla.

## 11:59 — první výsledky simulátoru (R=40, payload 256 B)

Propustnost (užitečné bit/s): ZX 1357, Apple II 1325, MSX 873, C64 443 (dvojí záznam), KCS 218.

**Rychlost (A):** ZX 0,72–≥1,30; Apple ≥0,70–≥1,30; MSX 0,71–≥1,30; C64 0,87–1,13; KCS 0,97–1,04.
Srovnání s předregistrací: ZX dolní mez 0,72 vs. předpověď 0,713 ✔, MSX 0,71 vs. 0,71 ✔, C64 dolní 0,87 vs. 0,865 ✔; horní mez C64 1,13 jsem předpověděl špatně (1,18) — přehlédl jsem, že dlouhý pulz markeru L (672 µs) spadne pod práh 592 µs už při k > 1,135. KCS je ještě užší, než jsem čekal (±3–4 %).

**Jitter hran (B, σ):** ZX přežije ~40 µs, Apple ~50 µs; KCS, MSX, C64 padají mezi 10–20 µs. Důvod: absolutní vzdálenost délky symbolu od prahu. ZX: 0 má plnou periodu 489 µs, práh 686 µs → rezerva ~197 µs; C64: S 352 µs, práh 432 µs → rezerva 80 µs; MSX/KCS klasifikují půlperiody 208 vs. 417 µs s prahem ~295 µs → rezerva ~87 µs na jedné půlperiodě.

**Kombinace (C, wow 0,3 %, flutter 0,1 %, J=20 µs):** ZX a Apple 100 % v celém pásmu 0,9–1,1; ostatní pod 35 %.

**Kvantizace přehrávače (D):** ZX a Apple 100 % i při 8 kHz! KCS/MSX/C64 potřebují ≥22,05 kHz.

**Turbo ZX (E):** WAV 22,05–48 kHz končí na s=0,25 (~5,4 kbit/s, ~4 vzorky na půlpulz); přesné časování (RMT) jde na s=0,15 (~9 kbit/s, při J=5 µs) — **H3 potvrzena: ~1,67× vyšší turbo s přesnými hranami.**

Vedlejší zjištění: nejjednodušší formát (Wozniakův Apple II, 1 cyklus na bit, jeden práh) je zároveň nejrychlejší a nejodolnější spolu se ZX. Redundance C64 (dvojí záznam + parita) nekompenzuje malé rozestupy mezi S/M/L.

Výhrady: dekodéry jsou idealizované; MSX BIOS ve skutečnosti počítá přechody v okně 3/4 bitu a Kernal C64 adaptuje prahy → zadal jsem varianty MSXwin a C64adapt + porovnání teorie/simulace v rozšířeném pásmu k 0,5–1,6.

## 12:00 — firmware ESP32 (bastlení)

`firmware/tap-rmt/` — ESP-IDF 5.2.1, cíl esp32, **build úspěšný** (tap-rmt.bin 198 656 B). Subagent musel sestavit ručně: `export.ps1` selhává (chybí python env py3.13), použil env py3.11 z `IDF_TOOLS_PATH`; nic nestahoval.
- RMT na 10 MHz (80 MHz / 8); 3,5 MHz nejde celým dělitelem. 1 T-stav = 2,857 ticku, max. chyba hrany 50 ns (vs. 22,7 µs u WAV 44,1 kHz — ~450× přesnější).
- Vlastní RMT enkodér generuje pilot za běhu, stream po 32 symbolech přes copy encoder. Turbo přes Kconfig `TAP_TURBO_PERCENT`.
- Demo TAP: `10 PRINT "AHOJ Z ESP32"`, autostart. Host skript `tap2pulses.py` → pulzy + WAV, **round-trip ověřen mnou znovu: OK** (12 560 půlpulzů, 9,2 s, obě kontrolní sumy OK).
- Sám jsem prošel logiku enkodéru (resume po MEM_FULL, parita počtu půlpulzů při lichém pilotu 8063) — nenašel jsem chybu. **Neověřeno na HW** (žádné ESP32 připojené), dělič pro EAR netestován.

## 12:02 — varianty C64adapt, MSXwin, teorie vs. simulace

- Rozsahy rychlosti ze simulace = aritmetika prahů s přesností kroku 0,01 u všech 5 formátů (ZX 0,713–1,425 / sim 0,72–1,42; Apple 0,667–1,333 / 0,67–1,33; MSX 0,707–1,414 / 0,71–1,41; C64 0,865–1,135 / 0,87–1,13; KCS 0,952–1,048 / 0,97–1,04). **Pozor na interpretaci:** to je hlavně kontrola konzistence simulátoru, ne nezávislý důkaz — dekodér je ten práh. Skutečný přínos simulace je v jitteru, wow/flutter a kvantizaci, kde se to analyticky odhadne hůř.
- C64adapt: bez šumu tolerance rychlosti neomezená (0,5–1,6, ořez sweepu) → adaptace Kernalu dává smysl. Ale při jitteru 20 µs je **horší** než pevné prahy (5 % vs. 28 %): kalibrace z pilotu a detekce markeru jsou samy citlivé na šum. Neočekával jsem to; nevím, nakolik to je vlastnost mého modelu kalibrace a nakolik reálného Kernalu → na stránce jako „v našem modelu“.
- MSXwin (okno 3/4 bitu s pevnými nominálními hodinami): ±1 %. **To je artefakt mého zadání**, ne vlastnost MSX — MSX2 Technical Handbook uvádí, že rychlost se určuje při čtení hlavičky, tj. BIOS se kalibruje. Do závěrů o MSX to nezahrnu, jen jako ilustraci, proč dekodér s pevnými hodinami nefunguje.
- Jitter zůstává hlavní rozlišovací osa: ZX 45 µs, Apple 55 µs vs. ostatní 20–25 µs.

**Závěr pro stránku (jedna věta):** Odolnost kazetového formátu neurčuje chytrá redundance, ale jak daleko leží délky pulzů od rozhodovacího prahu — a právě nejjednodušší formáty (Wozniakův Apple II, ROM Spectra) mají rezervy největší; pro ESP32 jako přehrávač to znamená, že přesné hrany z RMT neprospějí standardní rychlosti, ale zhruba 1,7× zrychlí turbo.

## 12:03 — REPORT.md, stránka

Napsal jsem REPORT.md. Popularizační stránku (`docs/index.html`) staví subagent (Sonnet) podle mého textového zadání s přesnými čísly. Hlavní ukázka: živá simulace v JS (formát, rychlost, jitter, vzorkování → úspěšnost a graf naměřených délek proti prahům). JS port musí v Node projít validací proti mezím rychlosti z Pythonu. Čísla v results.json jsem sám znovu prošel (propustnost, E turbo, D kvantizace).

## 12:04 — slepá ulička: emulace skutečné ROM

Chtěl jsem ověřit idealizovaný dekodér ZX proti skutečné rutině LD-BYTES běžící s přesností na T-stav (minimální interpret Z80 + originální 48K ROM). Úkol pro subagenta zamítl klasifikátor oprávnění (zadání zahrnovalo stažení ROM z internetu a případný pip install). Neobcházím to; zůstává to v „další hodině“.

Změna směru: hledání optimálního dvousymbolového pulzního formátu pro stejný model kanálu (`optimum/`) — jak daleko je ROM Spectra od optima ve scénáři „ESP32 RMT + dobrá páska“ a „WAV z telefonu + opotřebená páska“. Čistě lokální výpočet.

## 12:06 — optimum dvousymbolového pulzního formátu

Mřížka r ∈ {1,3 … 3,0}, práh aritm./geom. průměr, bisekce nejkratší půlpulzu a (≥95 % ze 40 pokusů, 64 B, nejhorší z k).
- S1 (ESP32 RMT, J=5 µs, k 0,97–1,03, wow/flutter): nejlepší r=3,0, a=25 µs → 10 000 bit/s (7,3× ROM). **Tvar ROM (r=2, práh 1,40× periody nuly) jen zkrácený: a=37 µs → 9 009 bit/s (6,6×).**
- S2 (WAV 44,1 kHz, J=20 µs, k 0,95–1,05): nejlepší r=3,0, a=107 µs → 2 336 bit/s (1,71×); tvar ROM zkrácený: 2 137 bit/s (1,57×, na hraně stability).
- ROM v původní rychlosti projde oběma scénáři 40/40.

Interpretace: tvar formátu Spectra je blízko optima (rozdíl ~10 %) — rezerva je v délce pulzů, ne v jejich poměru. Nezávislá kontrola: a=37 µs = 0,151 × 244,3 µs, tj. s≈0,15, stejně jako experiment E ze sim/ (jiný kód, stejný kanál) ✔.
Výhrady: optimum je na okraji mřížky (r>3 nezkoušeno), pevné prahy, pilot/sync nezkoumány zvlášť, kritérium 38/40 je hrubé.

## 12:10 — stránka hotová, opravy

- `docs/index.html` (subagent): živá simulace 5 formátů v JS, validace v Node proti Pythonu prošla (meze rychlosti přesně, s odchylkou 0); 17 lokálních odkazů 200. Validaci jsem spustil znovu sám: ALL PASSED.
- Subagent našel dvě mé nepřesnosti: (1) u KCS se simulace (0,97–1,04) neshoduje s výpočtem z prahů (0,952–1,048) — shoda „na krok 0,01“ platí jen pro 4 formáty; (2) v kombinaci C dosáhl C64 přesně 35 %, ne „pod 35 %“ (KCS 25 %, MSX 10 %). Opraveno v REPORT.md; zápis výše v deníku nechávám, opravu uvádím tady.

## 12:11 — vizuální kontrola, úklid

Stránku jsem prohlédl v prohlížeči (Playwright přes lokální server): desktop 1280 px a telefon 390 px, tmavý režim. Demo počítá (ZX při σ 30 µs: 20/20, dva oddělené oblaky kolem 489 a 977 µs, práh 2400 T). Na telefonu jsou popisky os grafu drobné — kosmetika, neopravuji. Na stránce jsem upřesnil větu o shodě teorie a simulace (platí pro 4 formáty, ne pro KCS). Dočasné soubory Playwrightu smazány. Do gitu necommituji (nebylo zadáno).

## 12:12 — kontrola robustnosti závěru v audio doméně (předregistrace)

Nejslabší předpoklad: nezávislý gaussovský jitter hran. Subagent staví audio kanál: obdélník na 44,1 kHz → horní propust 100 Hz → dolní propust 2. řádu fc → bílý šum (SNR) → průchody nulou s interpolací → stejné dekodéry.
Předpovědi předem:
- Šířka pásma: ZX a Apple II mají základní frekvence 1–2 kHz, C64 až 2,84 kHz, MSX/KCS 2,4 kHz → při fc = 2–3 kHz přežijí ZX a Apple, ostatní padnou dřív.
- SNR: argument rezervy předpovídá, že ZX/Apple snesou o několik dB víc šumu než C64/MSX/KCS. Kdyby to nevyšlo, hlavní závěr je artefaktem modelu jitteru.
- Inverze fáze: dekodéry měří plné periody → neměla by vadit, kromě detekce synchronizace ZX (půlpulzy 667/735 T).

## 12:13 — audio doména: hlavní závěr se NEPOTVRDIL (zatím)

Audio kanál (44,1 kHz, HP 100 Hz, LP 2. řádu fc, bílý šum za filtrem, průchody nulou s hysterezí ±0,05 RMS), 64 B, 20 pokusů:
- SNR při fc 6 kHz: ZX, Apple, C64, MSX padají všechny mezi 15 a 12 dB; KCS až mezi 9 a 6 dB.
- Šířka pásma při SNR 20 dB: při fc 1500 Hz ZX 0 %, Apple 10 %, C64 75 %, MSX 60 %, KCS 100 %; při 2000 Hz ZX 55 %, Apple 60 %, ostatní 100 %.
- Inverze fáze: bez vlivu (dekodéry měří jen délky).
Předregistrované předpovědi: šířka pásma ✘ (čekal jsem opak), SNR ✘ (čekal jsem výhodu ZX/Apple, vyšla shoda čtyř formátů a výhoda KCS), fáze ✔.

Moje hypotézy, proč (ověřuji, nepřijímám vysvětlení subagenta „krátké pulzy ZX“ — to je věcně špatně, půlpulzy ZX 244/489 µs nejsou kratší než u C64):
1. Šum je přidán ZA dolní propust → plné pásmo 22 kHz → falešné průchody nulou. Ty rozbijí každý dekodér měřící periody bez ohledu na rezervu; pomůže jen průměrování přes víc cyklů (KCS: 4–8 cyklů na bit). Rezerva prahu chrání proti posunu hran, ne proti falešným hranám.
2. Synchronizační půlpulzy ZX (667/735 T ≈ 190/210 µs) a Apple (200/250 µs) jsou nejkratší úseky v signálu → úzké pásmo může zabít synchronizaci, ne data.
Zadána diagnostika: typ selhání (pilot/sync vs. data), počet falešných hran, šum před filtrem, větší hystereze.

## 12:17 — diagnostika audio domény, revize hlavního závěru

Diagnostika (audiocheck/diag.py):
- Posun skutečných hran od šumu je jen 9–14 µs RMS (pod rezervami všech formátů). Selhání způsobují **falešné průchody nulou** (~140 navíc na pokus při SNR 12 dB). Hypotéza 1 ✔.
- Šum před dolní propustí (realističtější): 50% body ZX 10,9 / Apple 12,0 / C64 10,5 / MSX 10,5 / KCS 8,7 dB (fc 6 kHz); při fc 3 kHz 9,5–10,7 dB u všech. Výhoda KCS byla zčásti artefaktem širokopásmového šumu.
- Hystereze 0,2 RMS zlepší čtyři formáty o ~2 dB, pořadí se nemění.
- Hypotéza 2 (selhání synchronizace v úzkém pásmu): jen zčásti — u ZX/Apple jsou poškozené hlavička i data.

**Revize závěru:** Rezerva prahu chrání proti chybám, které *posouvají* hrany (rychlost, wow/flutter, kvantizace přehrávače) — tam ZX a Apple II vedou. Proti aditivnímu šumu nechrání; všech pět formátů selže při podobném SNR (rozptyl ~3 dB) a v úzkém pásmu jsou ZX/Apple dokonce horší. Původní jednovětý závěr byl přehnaný. Stránku i report jsem přepsal. ESP32 závěry (kvantizace, turbo) stojí na posunu hran, takže platí; scénář S2 hledání optima používá model jitteru, a to jsem na stránce doplnil jako výhradu.

## 12:18 — uzavření

Stránka po revizi zkontrolována v prohlížeči (světlý režim), 21 lokálních odkazů 200, čísla nové sekce ověřena proti audiocheck/results.json. REPORT.md a JOURNAL.md zkopírovány do docs/podklady/. Nic necommitováno, nic nezveřejněno.

Končím dřív než v 12:51. Další smysluplné kroky (běh na skutečném ESP32 a Spectru, emulace skutečné ROM) potřebují hardware nebo stažení ROM, které klasifikátor zamítl. Další rozšíření audio modelu by vyžadovalo znovu přepsat stránku, na pečlivou kontrolu by nezbyl čas, a nechci tam nechat nové neověřené tvrzení.

## 12:31 — /popularizuj: audit stránky

Kontrola stránky podle postupu popularizace. Doplnil jsem chybějící části „Proč je to zajímavé“ a „K čemu to je“, k demu poznámku, že počítá s modelem posunu hran, a tvrzení z „K čemu“ jsem omezil na „v simulaci“. Zjištění o MSX s oknem jsem přesunul z „překvapení“ do „co nevíme“ (je to artefakt modelu) a přidal tam neověřenou příčinu odchylky KCS. Validace dema v Node: ALL PASSED. Lokální odkazy 21× 200, externí 200; GitHub (zinc64) vrací pro curl 503, ale přes WebFetch se načte a citaci obsahuje. Náhled: telefon 390 px i celá stránka na desktopu.
