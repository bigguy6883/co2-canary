# Canary CO2 Monitor — Project Context for Claude Code

---

## Project Overview

A decorative bird-shaped air quality monitor inspired by the "Canary" concept — a yellow bird that physically **droops on its perch when CO₂ rises**, giving an intuitive, glanceable air quality signal.

**Current status:** Running on Seeed XIAO ESP32-C3 with SCD41 + SG90; bench-verified 2026-05-02. Wi-Fi logger posting to homelab:5004 collector.

**2026-07-12 review fixes deployed:** CRC-8 validation on SCD41 reads, 60 s post backoff on failure, 2° servo deadband, cached-host trust (single connection per post). Bench-verified end-to-end: readings sane, post ok, no CRC errors.

### Bring-up test — 2026-05-02 (XIAO ESP32-C3 on breadboard)
- **MicroPython firmware:** `ESP32_GENERIC_C3` v1.28.0 (2026-04-06), flashed via `esptool.py erase_flash` + `write_flash -z 0x0`. REPL came up on `/dev/ttyACM0`, `os.uname()` reported `'ESP32C3 module with ESP32C3'`.
- **SCD41:** detected at I²C `0x62` on D4/D5 (GPIO 6/7). Settled reading after ~30 s: **~358 ppm CO₂, 19.7 °C, 38.9 % RH**. Initial readings ran ~290–340 ppm (below outdoor baseline) because SCD41 ASC needs continuous operation to re-baseline after long idle — same algorithm on both ports, not chip-related.
- **SG90 servo:** clean 0° → 180° → 0° sweep on D1 (GPIO 3), powered from the XIAO 5V pin. Calibration unchanged from the Pico W bench (0° = upright, 180° = drooped). No buzz, no brown-outs observed during the sweep.
- **Wi-Fi logger end-to-end:** XIAO joined SSID `RoutersOfTheLostArk`, got `192.168.0.146`, resolved `homelab.local` via mDNS, POSTed three readings 60 s apart to `co2-collector` on homelab:5004 → all 200 OK, rows visible via `GET /co2/recent`.

Hardware bring-up test script lives at `test_hardware.py` in this repo; run with `mpremote connect /dev/ttyACM0 run test_hardware.py`.

### Wi-Fi logger architecture
- Credentials in `wifi_config.py` (gitignored).
- `wifi_logger.py` resolves the collector in priority order: **cached last-known address → mDNS hostnames (`homelab.local`, `homelab`) → fallback IPs (`192.168.0.117`)**. Cache (`last_collector.txt`) is invalidated on POST failure. This makes it DHCP-resilient: when the homelab IP changes, mDNS still resolves.
- Posts every `LOG_INTERVAL_S` seconds (default 60).
- Tunable in `config.py`: `COLLECTOR_HOSTNAMES`, `COLLECTOR_FALLBACK_IPS`, `COLLECTOR_PORT`, `LOG_INTERVAL_S`, `DEVICE_NAME`.

### Temperature units
- SCD41 reports °C natively; the DB stores `temp_c` as the canonical value.
- `canary.py` serial log prints temperature as **°F (with °C in parens)** for the human watching the output.
- Collector's `GET /co2/recent` includes a derived `temp_f` field alongside `temp_c`.

### Gotcha: MicroPython tick math
`time.ticks_ms() - N` is **not** the same as `time.ticks_add(time.ticks_ms(), -N)`. The first returned a value outside the valid tick range, which made `time.ticks_diff` produce nonsense and silently broke the 60 s post scheduler. Use a `None` sentinel for "post on first reading" instead, and only do tick math through `ticks_add`/`ticks_diff`.

### Collector (homelab side)
- Repo: `~/co2-collector` — Flask app on port **5004**, SQLite at `co2.db`.
- systemd service: `co2-collector.service` (enabled, auto-starts on boot).
- Endpoints:
  - `POST /co2` — JSON `{device, co2_ppm, temp_c, humidity, servo_angle, ts?}`
  - `GET /co2/recent?limit=N` — last N readings
  - `GET /health` — `{ok, readings}` count

---

## Hardware Stack

| Component | Part | Notes |
|---|---|---|
| Microcontroller | Seeed XIAO ESP32-C3 (RISC-V) | Wi-Fi capable, MicroPython, USB-C |
| CO₂ Sensor | Sensirion SCD41 | NDIR, true CO₂ (not eCO₂), I²C |
| Servo | SG90 micro servo | Drives the droop mechanism |
| Power | USB-C 5V | XIAO 5V pin sources from VBUS (no onboard 5V regulator) |
| Enclosure | 3D printed, yellow PETG | Gyroid infill 15–20% body, 40%+ base |

---

## Wiring / Pin Assignments

```
XIAO ESP32-C3       →  Peripheral
─────────────────────────────────────────
D4 (GPIO 6, SDA)    →  SCD41 SDA
D5 (GPIO 7, SCL)    →  SCD41 SCL
3V3                 →  SCD41 VDD
GND                 →  SCD41 GND

D1 (GPIO 3)         →  SG90 Signal (PWM)
5V                  →  SG90 VCC   (VBUS-derived)
GND                 →  SG90 GND
```

**I2C note:** D4/D5 (GPIO 6/7) are the hardware-default SDA/SCL on the XIAO ESP32-C3 and map to MicroPython `I2C(0, ...)`. Always declare explicitly:
```python
from machine import I2C, Pin
i2c = I2C(0, sda=Pin(6), scl=Pin(7), freq=400_000)
```

**Servo pin choice:** D1 (GPIO 3) avoids the onboard LED on GPIO 8, the BOOT button on GPIO 9, and the UART pins on GPIO 20/21.

---

## CO₂ Sensor — SCD41 Details

- **Protocol:** I²C (address `0x62`)
- **Measurement range:** 400–5000 ppm CO₂
- **Accuracy:** ±40 ppm + 5% of reading
- **Also reads:** Temperature (±0.8°C) and Humidity (±6% RH)
- **Warm-up:** ~5 seconds after `start_periodic_measurement()`; first reliable reading at ~30s
- **Auto Self-Calibration (ASC):** Enabled by default. Assumes sensor sees ~400 ppm fresh air once per week. Leave enabled for normal indoor use.
- **Driver:** custom raw-I²C driver in this repo (see `canary.py`)

---

## Servo Droop Mechanism

The bird body pivots on a pin in the perch. The SG90 servo pulls a linkage arm to tilt the bird forward (droop) as CO₂ increases.

SG90 pulse range ~500 µs (0°) to ~2400 µs (180°) at 50 Hz. Bench-calibrated 2026-04-26 with test arm: **0° = upright** (good air), **180° = drooped** (bad air). Mapping code lives in `canary.py`/`config.py`.

---

## 3D Print Design

**Parts:**
1. `bird_body.stl` — Pivots on perch pin, hollow belly for LED glow-through, thin walls (~1.5mm) for diffusion
2. `perch_base.stl` — Houses Pico W, SCD41, SG90. Has vertical perch rod and crossbar
3. `base_lid.stl` — Snap-fit cover with ventilation holes near SCD41
4. `linkage_arm.stl` — Connects servo horn to bird (print 100% infill)

**Print settings:**
- Material: Yellow PETG (bird body), any color PETG (base)
- Infill: 15–20% gyroid (body), 40%+ gyroid (base), 100% solid (linkage)
- Walls: 3 perimeters minimum
- Supports: Not needed if designed with flat back face
- Ventilation: Critical — SCD41 needs airflow. Add 4× 3mm holes near sensor bay

---

## CO₂ Thresholds (Reference)

| ppm | Condition |
|---|---|
| 400 | Outdoor fresh air |
| 600–800 | Good indoor air |
| 800–1000 | Acceptable |
| 1000–1500 | Stuffy, ventilate soon |
| 1500–2000 | Poor — open windows |
| > 2000 | Bad — significant impact on cognition |

---

## Sensor Comparison (Why SCD41)

We evaluated three approaches:

| Type | Example | True CO₂? | Accuracy | Cost |
|---|---|---|---|---|
| **NDIR** (chosen) | SCD41, MH-Z19B | ✅ Yes | ±40 ppm | $20–25 |
| Electrochemical | Industrial units | ✅ Yes | Good | $50+ |
| MOX/eCO₂ | CCS811, BME680 | ❌ No (proxy) | Poor | $5–15 |

**SCD41 advantages over MH-Z19B:** Compact (fits enclosure), native I²C (vs UART), built-in temp/humidity, better ASC algorithm.

---

## Development Setup

**Flash MicroPython to the XIAO ESP32-C3:**
```bash
# Plug in via USB-C; the board will appear as /dev/ttyACM0
# Download the latest ESP32_GENERIC_C3 firmware:
#   https://micropython.org/download/ESP32_GENERIC_C3/

esptool.py --chip esp32c3 --port /dev/ttyACM0 erase_flash
esptool.py --chip esp32c3 --port /dev/ttyACM0 --baud 460800 \
    write_flash -z 0x0 ESP32_GENERIC_C3-*.bin
```

**Recommended tools:**
- **mpremote** — CLI for file sync and REPL: `mpremote cp canary.py :canary.py`, `mpremote connect /dev/ttyACM0`
- **Thonny IDE** — friendlier file transfer / REPL for one-off pokes

**Test sensor connection:**
```python
# Run in mpremote REPL to verify I2C scan
from machine import I2C, Pin
i2c = I2C(0, sda=Pin(6), scl=Pin(7))
print(i2c.scan())  # Should include 98 (0x62 = SCD41)
```

---

## Key Prior Decisions

- **PETG over PLA** — better heat resistance for electronics enclosure, slightly flexible for pivot joint
- **Gyroid infill** — equal strength in all directions, important for repeated droop motion
- **SG90 over larger servo** — fits in base, sufficient torque for lightweight bird body
- **D4/D5 (GPIO 6/7) for I2C** — hardware-default SDA/SCL on the XIAO ESP32-C3
- **D1 (GPIO 3) for servo PWM** — avoids onboard LED (GPIO 8), BOOT button (GPIO 9), and UART pins (GPIO 20/21)
- **Removed WS2812B ring (2026-05-02)** — bird now signals air quality via droop angle alone; simplifies enclosure and BOM
