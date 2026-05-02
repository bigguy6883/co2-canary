# Canary CO2 Monitor — Project Context for Claude Code

> Drop this file in your project root as `CLAUDE.md`. Claude Code will automatically read it as project context.

---

## Project Overview

A decorative bird-shaped air quality monitor inspired by the "Canary" concept — a yellow bird that physically **droops on its perch when CO₂ rises**, giving an intuitive, glanceable air quality signal.

**Current status:** Hardware selected, 3D print design phase, MicroPython code scaffolding in progress.

### Bring-up test — 2026-04-26 (Pico 2 W on breadboard)
- **SCD41**: detected at I²C `0x62` on GP4/GP5. Baseline reading **776 ppm CO₂, 25.6 °C, 39.5 % RH** (sane indoor values, ~5s warm-up).
- **SG90 servo**: clean 90° → 30° → 90° sweep on GP15, powered from VBUS. Calibrated against test arm: **0° = upright**, **180° = drooped**.
- **WS2812B 16-LED ring**: verified on GP16 with VBUS power. Initial run failed due to miswire; worked after correcting (DIN pad + VBUS for power, not 3V3).
- **Wi-Fi logger end-to-end (2026-04-26)**: Pico joined SSID `RoutersOfTheLostArk`, got `192.168.0.137`, resolved `homelab.local` via mDNS, POSTed sample reading to `co2-collector` on homelab:5004 → 200 OK, row in SQLite.
- Test script lives at `test_hardware.py` in this repo; run with `mpremote connect /dev/ttyACM0 run test_hardware.py`.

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
| Microcontroller | Raspberry Pi Pico W (RP2040) | Wi-Fi capable, MicroPython |
| CO₂ Sensor | Sensirion SCD41 | NDIR, true CO₂ (not eCO₂), I²C |
| Servo | SG90 micro servo | Drives the droop mechanism |
| LED | WS2812B NeoPixel ring | Color = air quality indicator |
| Power | USB-C 5V | Via Pico W onboard regulator |
| Enclosure | 3D printed, yellow PETG | Gyroid infill 15–20% body, 40%+ base |

---

## Wiring / Pin Assignments

```
Pico W GPIO  →  Peripheral
─────────────────────────────────────────
GP4  (SDA)   →  SCD41 SDA
GP5  (SCL)   →  SCD41 SCL
3V3          →  SCD41 VDD
GND          →  SCD41 GND

GP15         →  SG90 Signal (PWM)
5V (VBUS)    →  SG90 VCC
GND          →  SG90 GND

GP16         →  WS2812B Data In
3V3          →  WS2812B VCC  (small ring only; larger rings need 5V direct)
GND          →  WS2812B GND
```

**I2C note:** GP4/GP5 is I2C0 on the Pico W. Valid alternative pairs: GP0/GP1, GP8/GP9. Always declare explicitly in MicroPython:
```python
from machine import I2C, Pin
i2c = I2C(0, sda=Pin(4), scl=Pin(5), freq=400_000)
```

---

## CO₂ Sensor — SCD41 Details

- **Protocol:** I²C (address `0x62`)
- **Measurement range:** 400–5000 ppm CO₂
- **Accuracy:** ±40 ppm + 5% of reading
- **Also reads:** Temperature (±0.8°C) and Humidity (±6% RH)
- **Warm-up:** ~5 seconds after `start_periodic_measurement()`; first reliable reading at ~30s
- **Auto Self-Calibration (ASC):** Enabled by default. Assumes sensor sees ~400 ppm fresh air once per week. Leave enabled for normal indoor use.
- **MicroPython library:** Use `scd4x-micropython` or Adafruit's SCD4x CircuitPython port adapted for MicroPython

**Recommended MicroPython driver:**
```python
# Basic I2C communication pattern for SCD41
START_PERIODIC = 0x21B1
READ_MEASUREMENT = 0xEC05
GET_DATA_READY = 0xE4B8

def send_cmd(i2c, cmd):
    i2c.writeto(0x62, bytes([(cmd >> 8) & 0xFF, cmd & 0xFF]))

def read_measurement(i2c):
    send_cmd(i2c, READ_MEASUREMENT)
    time.sleep_ms(1)
    data = i2c.readfrom(0x62, 9)
    co2 = (data[0] << 8 | data[1])
    temp_raw = (data[3] << 8 | data[4])
    hum_raw = (data[6] << 8 | data[7])
    temp = -45 + 175 * temp_raw / 65535
    hum = 100 * hum_raw / 65535
    return co2, temp, hum
```

---

## Servo Droop Mechanism

The bird body pivots on a pin in the perch. The SG90 servo pulls a linkage arm to tilt the bird forward (droop) as CO₂ increases.

**Servo PWM on Pico W (MicroPython):**
```python
from machine import PWM, Pin

servo = PWM(Pin(15))
servo.freq(50)  # 50 Hz standard servo

def set_angle(degrees):
    # SG90: ~500µs (0°) to ~2400µs (180°)
    min_us, max_us = 500, 2400
    us = min_us + (max_us - min_us) * degrees / 180
    duty = int(us / 20000 * 65535)
    servo.duty_u16(duty)

# Upright = good air (low CO2)
# Drooped = bad air (high CO2)
UPRIGHT_ANGLE = 0     # bench-calibrated 2026-04-26 with test arm
DROOP_ANGLE   = 180   # bench-calibrated 2026-04-26 with test arm

def co2_to_angle(ppm):
    # Map 400–2000 ppm → 90° to 30°
    ppm = max(400, min(2000, ppm))
    t = (ppm - 400) / (2000 - 400)
    return int(UPRIGHT_ANGLE + t * (DROOP_ANGLE - UPRIGHT_ANGLE))
```

---

## LED Color Scheme (WS2812B)

| CO₂ (ppm) | Color | Status |
|---|---|---|
| < 800 | Green | Good |
| 800–1200 | Yellow | Moderate |
| 1200–1600 | Orange | Poor |
| > 1600 | Red | Bad |

**WS2812B on Pico W:**
```python
from machine import Pin
import neopixel

NUM_LEDS = 8  # adjust for your ring
np = neopixel.NeoPixel(Pin(16), NUM_LEDS)

def set_color(r, g, b):
    for i in range(NUM_LEDS):
        np[i] = (r, g, b)
    np.write()

def co2_to_color(ppm):
    if ppm < 800:
        return (0, 40, 0)      # dim green
    elif ppm < 1200:
        return (40, 40, 0)     # yellow
    elif ppm < 1600:
        return (40, 15, 0)     # orange
    else:
        return (40, 0, 0)      # red
```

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

## MicroPython Project Structure

```
canary_co2/
├── main.py           # Boot entry point
├── canary.py         # Main control loop
├── scd41.py          # SCD41 I2C driver
├── servo.py          # Servo PWM helper
├── leds.py           # NeoPixel color logic
├── wifi_config.py    # Wi-Fi credentials (gitignored)
└── config.py         # Thresholds, pin assignments
```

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

**Flash MicroPython to Pico W:**
```bash
# Hold BOOTSEL, plug in USB → appears as RPI-RP2 drive
# Download: https://micropython.org/download/RPI_PICO_W/
# Drag .uf2 file onto the drive
```

**Recommended tools:**
- **Thonny IDE** — easiest for MicroPython file transfer and REPL
- **mpremote** — CLI tool for file sync: `mpremote cp canary.py :canary.py`
- **rshell** — alternative CLI

**Test sensor connection:**
```python
# Run in Thonny REPL to verify I2C scan
from machine import I2C, Pin
i2c = I2C(0, sda=Pin(4), scl=Pin(5))
print(i2c.scan())  # Should include 98 (0x62 = SCD41)
```

---

## Known Issues / Decisions Pending

- [ ] Linkage arm geometry — need to finalize pivot-to-servo distance
- [ ] LED ring size — 8 LED vs 12 LED ring depending on body diameter
- [ ] Wi-Fi logging — optional: POST readings to Home Assistant or local server
- [ ] ASC calibration — leaving enabled; revisit if readings drift
- [ ] Enclosure ventilation placement — must not block LED glow path

---

## Key Prior Decisions

- **PETG over PLA** — better heat resistance for electronics enclosure, slightly flexible for pivot joint
- **Gyroid infill** — equal strength in all directions, important for repeated droop motion
- **SG90 over larger servo** — fits in base, sufficient torque for lightweight bird body
- **GP4/GP5 for I2C** — clean pair, no conflicts with servo (GP15) or LED (GP16)
