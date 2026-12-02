# tap-rmt - ZX Spectrum TAP player on ESP32 (RMT)

ESP32 (classic) plays a `.TAP` file as a square wave on a GPIO (default GPIO 4) into the
Spectrum EAR input. Timing is done by the RMT peripheral (new driver API, `driver/rmt_tx.h`,
`rmt_new_tx_channel` + custom encoder), so CPU jitter does not affect pulse lengths.

Built with ESP-IDF v5.2.1 (`idf.py set-target esp32 && idf.py build`). Not tested on hardware.

## Wiring

GPIO is 3.3 V, the Spectrum EAR input wants a small signal. Use a divider (typical values):

```
GPIO4 --[ 10k ]--+--[ 1k ]-- GND
                 |
                 +-- 100n --> EAR (tip of the 3.5 mm jack)
ESP GND ------------------------ GND (sleeve)
```

(~0.3 V peak; 10k/1k plus coupling cap. Adjust 10k..33k if loading is unreliable. Many
people simply use 4.7k-10k in series straight to EAR; tune on your machine.)

## Timing / RMT resolution

3.5 MHz is not an integer divisor of the 80 MHz APB clock (22.857), so the RMT runs at
**10 MHz** (divider 8). One Z80 T-state (285.714 ns) = 2.857 ticks; durations are converted
`ticks = round(T * 100/turbo * 10e6/3.5e6)` (integer math, round half up).

Resulting error at 100 % (ideal vs. generated), per half-pulse:

| pulse | T-states | ticks | error |
|-------|----------|-------|-------|
| pilot | 2168 | 6194 | -28.6 ns |
| sync1 | 667 | 1906 | +28.6 ns |
| sync2 | 735 | 2100 | 0 |
| bit 0 | 855 | 2443 | +14.3 ns |
| bit 1 | 1710 | 4886 | +28.6 ns |

Worst case for any pulse length is 0.5 tick = **50 ns** (<= 0.018 % of the shortest pulse);
errors are systematic per pulse type, no accumulation beyond the crystal tolerance. The ROM
loader tolerates several percent. (20 MHz would halve this; change `TAP_RMT_RES_HZ`.)

RMT symbol durations are 15 bit (max 32767 ticks = 3.28 ms at 10 MHz): the longest pulse
(bit 1 = 4886 ticks) fits; the 1000 ms pause (10,000,000 ticks) is split into ~306 low halves.
The encoder streams symbols in 32-symbol chunks (pilot is generated on the fly, ~8000 halves).

## TAP / signal

Per block `[u16 LE len][flag, data..., checksum]`: pilot (8063 half-pulses of 2168 T if
flag < 128, else 3223), sync 667 + 735, data MSB first (bit 0 = 2x855, bit 1 = 2x1710),
then pause (default 1000 ms, line low). The signal starts high.

## Turbo

`menuconfig` -> "TAP player (RMT)" -> `TAP_TURBO_PERCENT` (default 100), also `TAP_GPIO`,
`TAP_PAUSE_MS`. It scales all pulses (pilot/sync/bits; not the pause). **The stock ROM loader
only accepts 100 %**; any other value needs a matching custom (turbo) loader on the Spectrum.

## Files

- `main/tap_encoder.[ch]` - custom RMT encoder (half-pulse stream -> chunked copy encoder)
- `main/main.c` - parses the embedded `demo.tap` (EMBED_FILES) and transmits all blocks
- `main/demo.tap` - `10 PRINT "AHOJ Z ESP32"`, autostart line 10 (`tools/make_demo_tap.py`)
- `tools/tap2pulses.py` - TAP -> pulse list (CSV) + 44.1 kHz WAV, with round-trip decode check

```
python tools/make_demo_tap.py
python tools/tap2pulses.py main/demo.tap --pulses demo.csv --wav demo.wav
```

To play another tape, replace `main/demo.tap` and rebuild (it must fit in flash; max 32 blocks
in `main.c`, adjust `MAX_BLOCKS`). On the Spectrum: `LOAD ""`.
