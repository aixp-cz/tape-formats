# REPORT — Který osmibit měl nejodolnější kazetu (a ESP32 jako kazeťák)

Experiment: 2. 12. 2026, 11:51–12:51, Claude Opus 5.5 (`claude-opus-5-5`) v Claude Code. Vývoj delegován na subagenty s modelem „sonnet“ (alias Claude Code, přesná verze nezaznamenána).

## Co jsem si vybral a proč

Klíčová slova byla ESP32, retro a bastlení. Kazetové záznamy osmibitů mezi dosavadními experimenty na aixp.cz nejsou a dají se ověřit bez hardwaru: časování formátů je doložené v disassembly ROM a v dobových manuálech, takže je lze přesně simulovat. Spojení s ESP32 je přirozené, protože ESP32 se dnes používá jako náhrada magnetofonu. Otázka zněla, jestli na přesném časování hran vůbec záleží.

Otázky:
1. Který z pěti formátů (ZX Spectrum ROM, Apple II, Commodore 64, MSX 1200 Bd, Kansas City Standard 300 Bd) nejlépe snese chyby magnetofonu: odchylku rychlosti, wow a flutter, šum hran a hrubé vzorkování?
2. Co z toho plyne pro ESP32 jako přehrávač: stačí WAV / DAC, nebo je potřeba přesné časování hran z periferie RMT?

## Co vzniklo

| Část | Kde | Stav |
|---|---|---|
| Simulátor (Python, jen stdlib): 7 dekodérů, model kanálu, 7 experimentů | `sim/` | běží, round-trip testy procházejí, celý sweep trvá asi 30 s |
| Výsledky | `sim/results.json` | 40 pokusů na bod, užitečná data 256 B |
| Firmware ESP32: přehrávač .TAP do vstupu EAR ZX Spectra přes RMT, 10 MHz, max. chyba hrany 50 ns, turbo přes Kconfig | `firmware/tap-rmt/` | **sestaven** s ESP-IDF 5.2.1 (198 656 B), **neotestován na HW** |
| Host nástroj TAP → pulzy/WAV + zpětné dekódování | `firmware/tap-rmt/tools/tap2pulses.py` | round-trip OK, ověřil jsem ho sám znovu |
| Popularizační stránka s živou simulací v prohlížeči | `docs/index.html` | viz konec reportu |
| Kontrola v audio doméně + diagnostika selhání | `audiocheck/` | běží (~15 s a ~4 min), závěr revidován |
| Hledání optimálního pulzního formátu | `optimum/` | běží (~1 min), optimum na okraji mřížky |
| Deník | `JOURNAL.md` | včetně předregistrovaných předpovědí |

## Hlavní výsledky

- **Tolerance rychlosti pásky** (100 % úspěch, bez šumu): ZX 0,72–1,42; Apple II 0,67–1,33; MSX (počítání pulzů) 0,71–1,41; C64 s pevnými prahy 0,87–1,13; KCS s pevnými hodinami 0,97–1,04. Předem jsem tyto meze spočítal z prahů a u čtyř formátů s nimi simulace souhlasí na krok 0,01. U KCS dává výpočet 0,952–1,048 a simulace užší pásmo 0,97–1,04, Příčinu jsem neověřil. Pravděpodobně jde o detaily dekodéru, které odhad driftu hodin nezahrnuje (vážené hlasování v buňce, pravidlo resynchronizace na start bitu). Jednu předpověď jsem měl špatně: horní mez C64 jsem odhadl na 1,18, vyšlo 1,13, protože jako první překročí práh dlouhý pulz značky L. Shoda s výpočtem je ale hlavně kontrola konzistence simulátoru, nezávislý důkaz to není.
- **Jitter hran** (σ, při které úspěšnost klesne pod 50 %): Apple II 55 µs, ZX 45 µs, C64, MSX i KCS 20 µs. Rozhoduje absolutní vzdálenost délky symbolu od prahu: u ZX je rezerva asi 197 µs, u C64 80 µs a u MSX/KCS asi 87 µs na jedné půlperiodě.
- **Realistická kombinace** (wow 0,3 %, flutter 0,1 %, jitter 20 µs, rychlost 0,9–1,1): ZX a Apple II mají 100 % v celém pásmu, ostatní formáty dosáhly nejvýše 35 % (C64), KCS 25 %, MSX 10 %.
- **Vzorkování přehrávače:** ZX a Apple II dekódují 100 % i z 8 kHz. C64, MSX a KCS potřebují aspoň 22,05 kHz.
- **Turbo ZX:** z WAV (22,05–48 kHz) jde zkrátit pulzy na 0,25 nominální délky, tj. asi 5 430 bit/s. S přesným časováním (RMT) jde zkrátit na 0,15, tj. asi 9 040 bit/s, což je zhruba 1,67× víc. Hypotéza H3 se tím potvrdila, ale jen pro turbo. Při standardní rychlosti přesné hrany nic nepřinášejí.
- **Optimum dvousymbolového formátu** (`optimum/`, stejný model kanálu): ve scénáři ESP32 RMT + dobrá páska je nejlepší nalezený formát (poměr délek symbolů r = 3) 7,3× rychlejší než ROM, ale pouhé zkrácení formátu Spectra se zachovanými poměry dá 6,6×. Ve scénáři WAV 44,1 kHz + opotřebená páska je to 1,71× proti 1,57×. **Tvar formátu Spectra je tedy blízko optima a rezerva je v délce pulzů.** Nezávislá kontrola: zkrácený tvar ROM vyšel na 0,15 nominální délky, stejně jako v experimentu s turbem, který počítá jiný kód.
- **Kontrola se skutečným zvukem** (`audiocheck/`: 44,1 kHz, horní propust 100 Hz, dolní propust 2. řádu, bílý šum, průchody nulou, stejné dekodéry): **hlavní závěr se v původní podobě nepotvrdil.** Při aditivním šumu selže všech pět formátů při podobném SNR. S pásmově omezeným šumem je to 9,5–12 dB, při fc 3 kHz jsou všechny formáty v rozmezí asi 1 dB. Při úzkém pásmu (fc 2 kHz) jsou ZX a Apple II dokonce horší. Diagnostika ukázala proč: šum posune skutečné hrany jen o 9–14 µs RMS, ale přidá falešné průchody nulou (~140 na pokus) a ty rozbijí každý dekodér měřící periody bez ohledu na rezervu prahu.
- **Shrnutí (revidované):** Rezerva mezi délkou pulzu a prahem chrání proti chybám, které *posouvají* hrany: odchylce rychlosti, wow/flutter a hrubému vzorkování přehrávače. Tam vedou nejjednodušší formáty (Apple II, ROM ZX Spectra). Proti aditivnímu šumu rezerva nepomáhá, tam rozhoduje průměrování přes víc cyklů na bit a kvalita vstupního obvodu (hystereze). Redundance C64 (dvojí záznam, parita) v žádném z modelů nevyvážila těsné rozestupy jeho pulzů.

## Co nefungovalo nebo je sporné

- **Můj hlavní závěr byl přehnaný a vyvrátila ho moje vlastní kontrola.** Z modelu nezávislého jitteru hran jsem vyvodil obecnou odolnost ZX a Apple II. Audio kontrola ukázala, že šum selhává jiným mechanismem. Obě předregistrované předpovědi pro audio kanál (výhoda ZX/Apple v šumu i v úzkém pásmu) vyšly špatně. Je to nejdůležitější poučení experimentu: model poruchy rozhoduje o pořadí víc než formát sám.
- **H1 byla špatně formulovaná.** Čekal jsem, že formáty s absolutními prahy (ZX, Apple) budou citlivé na rychlost. Ve skutečnosti mají široké rozsahy, protože jejich symboly jsou v poměru 1 : 2 a práh leží zhruba uprostřed.
- **Adaptivní C64** (model korekce rychlosti podle pilotního tónu, kterou Kernal podle zdroje dělá): bez šumu odstraní limit rychlosti, ale při jitteru 20 µs dopadl hůř než pevné prahy (5 % proti 28 %). Nevím, jestli je to vlastnost reálného Kernalu, nebo jen mého modelu kalibrace.
- **Dekodér MSX s oknem 3/4 bitu** a pevnými nominálními hodinami snese jen ±1 %. To je artefakt mého zadání. Skutečný BIOS si podle MSX2 Technical Handbook určuje rychlost z hlavičky. O reálném MSX proto nic netvrdím.
- **Modely jsou zjednodušené.** Dekodéry jsou idealizace podle prahů z ROM, ne emulace Z80/6502 s přesností na cyklus. Timeout ZX (~5300 T) je můj odhad. Jitter je nezávislý gaussovský šum na každé hraně, kdežto skutečný šum pásky je pásmově omezený a korelovaný. C64 je v časování NTSC.
- **Firmware neběžel na hardwaru**, žádné ESP32 nebylo připojené. Dělič pro EAR je typické zapojení, nevyzkoušené. `export.ps1` ESP-IDF v tomto prostředí selhává kvůli chybějícímu Python env pro py3.13, sestavení proběhlo ručně přes env py3.11.
- **Ověření proti skutečné ROM se neuskutečnilo.** Plánovaná emulace rutiny LD-BYTES s přesností na T-stav (vlastní minimální interpret Z80 + originální 48K ROM) byla zamítnuta klasifikátorem oprávnění, protože zahrnovala stažení ROM z internetu. Neobcházel jsem to.
- **Na začátku deníku byly odhadnuté časy**, opravil jsem je podle skutečných hodin.

## Čemu bych se věnoval další hodinu

1. **Emulace s přesností na cyklus.** Pustil bych skutečnou ROM Spectra v emulátoru Z80 (LD-BYTES včetně oken pilotu a synchronizace) proti stejnému kanálu a zjistil, nakolik se idealizovaný dekodér liší od reality. Stejně tak skutečný Kernal C64 s jeho adaptací.
2. **Měření na hardwaru.** ESP32 + firmware + skutečné ZX Spectrum (nebo aspoň logický analyzátor na GPIO), ověřit 50ns přesnost a nahrát demo program. Pak zkusit turbo s vlastním loaderem a najít reálnou hranici místo simulované.
3. **Dotáhnout audio model.** První verze proběhla a pořadí změnila. Dál bych přidal růžový šum, výpadky (dropouty), azimut/fázové zkreslení a frekvenční dekodéry pro MSX/KCS, jaké měl skutečný hardware. A zjistit, jestli adaptivní hystereze nebo filtr před komparátorem (na straně ESP32 jako *nahrávače*) dají ZX/Apple zpět výhodu.
4. **Dotáhnout hledání optima.** První verze proběhla (viz výše), ale optimum leží na okraji mřížky. Rozšířil bych prostor o r > 3, adaptivní prahy a víc než dva symboly (jako má C64) a odvodil strop propustnosti pro kazetu s jednoduchým dekodérem.


---

# Druhá hodina (13:13–14:13): body 1–3 z „další hodiny“

## Co vzniklo

| Část | Kde | Stav |
|---|---|---|
| JS jádro: kódování TAP, model posunu hran, zvukový model, idealizovaný dekodér ZX, **skutečná ROM 48K v emulátoru Z80** | `romlab/engine/` | běží v Node (~500 M T-stavů/s) i v prohlížeči |
| Emulátor | `romlab/vendor/minzx/` | MinZX (MIT), jádro Z80.js (Molly Howell, MIT), ROM 48K CRC32 0xddee531f, distribuce podle povolení Amstradu (jen pro emulaci, s povinnou poznámkou) |
| Srovnání ROM a idealizovaného dekodéru | `romlab/run_rom_experiments.mjs`, `results_rom.json` | spárované vstupy |
| Rozšířené modely šumu + tónové dekodéry | `audiocheck2/` | včetně rozboru artefaktu azimutu |
| Laboratoř | `docs/laborator.html` | viz níže |

## Výsledky

**1. Skutečná ROM.**
- **Rychlost pásky:** ROM snese 0,69–1,25, idealizovaný dekodér 0,72–1,42. Horní mez je nejspíš dána oknem pilotního tónu. To jsem jen spočítal z konstant ROM, neměřil.
- **Šum hran:** ROM je *odolnější*, při jitteru 40 µs projde 85 % pokusů proti 20 %. Předpověď ✘.
- **Prahy změřené v emulaci:** přechod z nuly na jedničku kolem 2500 T (disassembly uvádí „approx. 2400“), timeout kolem 5550 T.
- **Nové zjištění:** ROM po první hraně asi 1 s čeká a pak teprve počítá pilot. Pilot proto musí mít aspoň ~2130 půlpulzů, takže krátký pilot z mého simulátoru by skutečné Spectrum nenačetlo.
- **Ukázka z firmwaru:** demo TAP pro ESP32 se v emulaci nahrál.

**2. Šum.**
- **Tónové dekodéry:** dekodér rozlišující tón přes celou bitovou buňku je proti šumu a výpadkům výrazně lepší. KCS s ním snese o 7,5–9 dB víc šumu a při výpadcích 1× za sekundu projde 100 % pokusů, s dekodérem přes hrany jen 45 %.
- **Dekodéry měřící hrany** jsou si v šumu podobné (±2 dB).
- **Artefakt azimutu:** selhání Apple II a C64 při šikmé hlavě byl artefakt mého modelu. Fázovací filtr zapnutý skokem na začátku vyrobil jednu falešnou hranu. Po opravě oba formáty prošly.
- **Složený scénář:** v jediném scénáři „opotřebovaná páska“ vyšel nejlépe Apple II. Výsledek je ale nestabilní, proto ho neberu jako obecný.

**3. Laboratoř.** Viz `docs/laborator.html` a konec deníku.

## Revidované závěry (robustní napříč modely)
1. Proti posunu hran (rychlost, wow/flutter, vzorkování přehrávače) rozhoduje rezerva prahu. Potvrzuje to i skutečná ROM.
2. Proti aditivnímu šumu rezerva nepomáhá. Dekodéry měřící hrany jsou si podobné, výrazně pomůže až tónový dekodér.
3. Pořadí formátů ve složitých scénářích závisí na modelu poruchy víc než na formátu.

## Co nefungovalo
- **Předpovědi:** u bodu 2 jsem je předem nezapsal, to je chyba v postupu. U bodu 1 nevyšla předpověď pro šum hran.
- **Dva artefakty mých modelů:** falešná hrana při startu filtru a příliš krátký pilot pro skutečnou ROM. Oba jsem našel a opravil, ale ukazují, jak snadno se simulace mýlí.
- **Emulace bez contention a přerušení:** naměřené prahy proto mají nejistotu desítek T.
