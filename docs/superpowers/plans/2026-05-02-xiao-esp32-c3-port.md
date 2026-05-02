# XIAO ESP32-C3 Port — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Port the canary firmware from Raspberry Pi Pico W to Seeed XIAO ESP32-C3 and remove the WS2812B NeoPixel ring, keeping the SCD41 + SG90 + Wi-Fi-logger paths intact.

**Architecture:** Minimal port. Source files stay in their current monolithic shape. The code changes are entirely (a) repointed GPIO pins in `config.py`, (b) deletion of `neopixel`-touching code, and (c) doc updates in `CLAUDE.md`. `wifi_logger.py` and `main.py` are untouched. Bring-up is staged: code first, then bench verification on the XIAO with the existing SCD41 + SG90 + linkage.

**Tech Stack:** MicroPython (`ESP32_GENERIC_C3` build), `mpremote`, `esptool.py`, Sensirion SCD41 over I²C, SG90 over LEDC PWM, `urequests` to the homelab `co2-collector` on port 5004. Repo is `~/co2-canary` (git, branch `main`, baseline commit `d01d80f`).

**Spec:** `docs/superpowers/specs/2026-05-02-xiao-esp32-c3-port-design.md`

**Two phases:**
- **Phase 1 (Tasks 1–6)** is pure file editing + commit. Can be completed entirely on `homelab` — no XIAO needed.
- **Phase 2 (Tasks 7–12)** is bench bring-up. Requires the XIAO ESP32-C3 plugged in via USB-C (will appear at `/dev/ttyACM0`), the SCD41 wired, the SG90 wired, and a known Wi-Fi network. Each Phase 2 task assumes the human is at the bench running `mpremote` interactively.

**Verification approach:** MicroPython on-device has no pytest; the "tests" in Phase 1 are static checks (grep, file reads) that confirm a code change actually happened. Phase 2 tests are the bench checkpoints from the spec — the script's printed output IS the test.

---

## File Structure

| File | Phase 1 action | Notes |
|---|---|---|
| `config.py` | Modify | New I2C/servo pins; delete LED keys |
| `canary.py` | Modify | Remove all `neopixel` references |
| `test_hardware.py` | Modify | Remove LED block, repin |
| `servo_tune.py` | Modify | Repin (single line) |
| `CLAUDE.md` | Modify | Hardware/wiring/dev-setup updates; LED section deleted |
| `wifi_logger.py` | — | No change |
| `main.py` | — | No change |

---

## Phase 1 — Code changes

### Task 1: Update `config.py` pins and remove LED keys

**Files:**
- Modify: `config.py`

- [ ] **Step 1: Read the current file**

```bash
cat config.py
```

Confirm pin lines `I2C_SDA = 4`, `I2C_SCL = 5`, `SERVO_PIN = 15`, and the LED block (`LED_PIN`, `NUM_LEDS`, `LED_BRIGHTNESS_MAX`) all exist. If your local copy diverges from the baseline, stop and reconcile before proceeding.

- [ ] **Step 2: Apply the edit**

Replace the Pins block and delete the LED brightness block. The new file contents should make `config.py` look like this (from top of `# ---- Pins` through the line above `# ---- Wi-Fi logger ----`):

```python
# ---- Pins (XIAO ESP32-C3) ----
# I2C0 hardware-default SDA/SCL on the XIAO.
# Servo on D1 / GPIO 3 — avoids GPIO 8 (onboard LED), GPIO 9 (BOOT button),
# and GPIO 20/21 (UART).
I2C_SDA = 6
I2C_SCL = 7
SERVO_PIN = 3

# ---- Servo calibration (SG90 + test arm, 2026-04-26) ----
# Verified on bench: 0 deg = bird upright, 180 deg = bird fully drooped
SERVO_MIN_US = 500
SERVO_MAX_US = 2400
UPRIGHT_ANGLE = 0
DROOP_ANGLE = 180

# ---- CO2 thresholds (ppm) ----
CO2_GOOD = 800        # below this = fully upright
CO2_BAD = 1600        # above this = fully drooped
```

The whole `# ---- LED brightness ----` block (the comment line + `LED_BRIGHTNESS_MAX = 40`) is gone. The Wi-Fi logger block at the bottom of the file (`DEVICE_NAME`, `LOG_INTERVAL_S`, `COLLECTOR_PORT`, `COLLECTOR_HOSTNAMES`, `COLLECTOR_FALLBACK_IPS`) is unchanged.

Also remove the line `# 800-1200 ppm = yellow, 1200-1600 = orange (see canary.py)` — it described LED bands that no longer exist.

- [ ] **Step 3: Verify removals**

```bash
grep -nE '^(I2C_SDA|I2C_SCL|SERVO_PIN)' config.py
grep -nE 'LED_PIN|NUM_LEDS|LED_BRIGHTNESS_MAX' config.py
```

Expected output of the first grep (exact):
```
I2C_SDA = 6
I2C_SCL = 7
SERVO_PIN = 3
```
(line numbers will vary). Expected output of the second grep: nothing — no LED keys remain.

- [ ] **Step 4: Verify file still parses as Python**

```bash
python3 -c "import ast; ast.parse(open('config.py').read()); print('ok')"
```

Expected: `ok`.

- [ ] **Step 5: Commit**

```bash
git add config.py
git commit -m "config: repin for XIAO ESP32-C3 and drop LED keys"
```

---

### Task 2: Strip NeoPixel from `canary.py`

**Files:**
- Modify: `canary.py`

- [ ] **Step 1: Apply the edit — top-of-file imports**

Delete the `import neopixel` line. The imports block should read exactly:

```python
import time
from machine import I2C, Pin, PWM
import config as C
```

- [ ] **Step 2: Apply the edit — delete the LED section**

Delete the entire `# ---------------- LEDs ----------------` block. That includes:

```python
# ---------------- LEDs ----------------
np = neopixel.NeoPixel(Pin(C.LED_PIN), C.NUM_LEDS)

def led_fill(rgb):
    for i in range(C.NUM_LEDS):
        np[i] = rgb
    np.write()

def co2_to_color(ppm):
    b = C.LED_BRIGHTNESS_MAX
    if ppm < C.CO2_GOOD:           # < 800 ppm
        return (0, b, 0)
    elif ppm < 1200:
        return (b, b, 0)
    elif ppm < C.CO2_BAD:          # < 1600 ppm
        return (b, b // 3, 0)
    else:
        return (b, 0, 0)
```

After deletion, the next section (`# ---------------- CO2 -> droop mapping ----------------`) follows the servo section directly.

- [ ] **Step 3: Apply the edit — simplify `boot_anim()`**

Replace the entire `boot_anim` function with this servo-only version:

```python
def boot_anim():
    """Quick servo wiggle on boot so the user knows firmware came up."""
    servo_ease_to(C.DROOP_ANGLE, 800)
    servo_ease_to(C.UPRIGHT_ANGLE, 800)
```

- [ ] **Step 4: Apply the edit — strip LED calls from the main loop**

In `run()`, remove the line `color = co2_to_color(co2)` and the line `led_fill(color)`. Update the `print(...)` call inside `if scd_data_ready():` to drop `rgb={}` from the format string and `color` from the args. The block becomes:

```python
            if scd_data_ready():
                co2, t, h = scd_read()
                target = co2_to_angle(co2)
                t_f = t * 9 / 5 + 32
                print("CO2={:4d} ppm  T={:.1f}F ({:.1f}C)  RH={:.1f}%  -> angle={:.0f}".format(
                    co2, t_f, t, h, target))
                servo_ease_to(target)
```

The `due = ...` block, the post call, and the rest of the loop are unchanged.

- [ ] **Step 5: Verify removals**

```bash
grep -nE 'neopixel|NeoPixel|led_fill|co2_to_color|LED_PIN|NUM_LEDS|LED_BRIGHTNESS_MAX|rgb=|color' canary.py
```

Expected: no matches. (If `color` shows up and you've genuinely removed every reference, double-check it isn't a leftover.)

- [ ] **Step 6: Verify file still parses as Python**

```bash
python3 -c "import ast; ast.parse(open('canary.py').read()); print('ok')"
```

Expected: `ok`.

- [ ] **Step 7: Commit**

```bash
git add canary.py
git commit -m "canary: remove NeoPixel ring code"
```

---

### Task 3: Strip NeoPixel from `test_hardware.py` and repin

**Files:**
- Modify: `test_hardware.py`

- [ ] **Step 1: Apply the edit**

Replace the entire file with this version:

```python
"""
Canary hardware bring-up test.
Exercises SCD41 (I2C on D4/D5) and SG90 servo (PWM on D1).
Safe to re-run. Designed for Seeed XIAO ESP32-C3 with MicroPython.
"""
import time
from machine import I2C, Pin, PWM

SERVO_PIN = 3
SDA_PIN, SCL_PIN = 6, 7
SCD41_ADDR = 0x62

# ---------- Servo ----------
servo = PWM(Pin(SERVO_PIN))
servo.freq(50)

def servo_angle(deg):
    deg = max(0, min(180, deg))
    us = 500 + (2400 - 500) * deg / 180
    servo.duty_u16(int(us / 20000 * 65535))

# ---------- SCD41 ----------
i2c = I2C(0, sda=Pin(SDA_PIN), scl=Pin(SCL_PIN), freq=100000)

def scd_cmd(cmd):
    i2c.writeto(SCD41_ADDR, bytes([(cmd >> 8) & 0xFF, cmd & 0xFF]))

def scd_read_measurement():
    scd_cmd(0xEC05)  # read_measurement
    time.sleep_ms(2)
    d = i2c.readfrom(SCD41_ADDR, 9)
    co2 = (d[0] << 8) | d[1]
    t_raw = (d[3] << 8) | d[4]
    h_raw = (d[6] << 8) | d[7]
    return co2, -45 + 175 * t_raw / 65535, 100 * h_raw / 65535

def scd_data_ready():
    scd_cmd(0xE4B8)
    time.sleep_ms(2)
    d = i2c.readfrom(SCD41_ADDR, 3)
    return ((d[0] << 8) | d[1]) & 0x07FF != 0

# ---------- Test sequence ----------
print("== Servo test (90 -> 30 -> 90) ==")
servo_angle(90); time.sleep(0.6)
servo_angle(30); time.sleep(0.6)
servo_angle(90); time.sleep(0.6)
servo.deinit()

print("== SCD41 test ==")
# stop_periodic_measurement first (in case it was running), then start fresh
scd_cmd(0x3F86); time.sleep_ms(500)
scd_cmd(0x21B1); time.sleep(5)  # start_periodic, ~5s for first sample
for _ in range(10):
    if scd_data_ready():
        co2, t, h = scd_read_measurement()
        print("CO2 = {} ppm   T = {:.1f} C   RH = {:.1f} %".format(co2, t, h))
        break
    time.sleep(1)
else:
    print("No SCD41 data after 10s")
scd_cmd(0x3F86)  # stop_periodic

print("== Done ==")
```

Key differences from the previous version: docstring mentions XIAO ESP32-C3 and D-pin labels; `import neopixel` removed; `NUM_LEDS`, `LED_PIN`, `np`, and `fill()` removed; the LED test block before "Servo test" is gone; pins changed (4→6, 5→7, 15→3).

- [ ] **Step 2: Verify removals**

```bash
grep -nE 'neopixel|NeoPixel|LED|fill\(' test_hardware.py
```

Expected: no matches.

- [ ] **Step 3: Verify pins**

```bash
grep -nE '^(SERVO_PIN|SDA_PIN, SCL_PIN)' test_hardware.py
```

Expected:
```
SERVO_PIN = 3
SDA_PIN, SCL_PIN = 6, 7
```

- [ ] **Step 4: Verify file still parses as Python**

```bash
python3 -c "import ast; ast.parse(open('test_hardware.py').read()); print('ok')"
```

Expected: `ok`.

- [ ] **Step 5: Commit**

```bash
git add test_hardware.py
git commit -m "test_hardware: drop LED test, repin for XIAO ESP32-C3"
```

---

### Task 4: Repin `servo_tune.py`

**Files:**
- Modify: `servo_tune.py`

- [ ] **Step 1: Apply the edit**

Change `_servo = PWM(Pin(15))` to `_servo = PWM(Pin(3))`. Nothing else in the file changes.

- [ ] **Step 2: Verify**

```bash
grep -n 'PWM(Pin(' servo_tune.py
```

Expected: a single line, `_servo = PWM(Pin(3))`.

- [ ] **Step 3: Verify file still parses as Python**

```bash
python3 -c "import ast; ast.parse(open('servo_tune.py').read()); print('ok')"
```

Expected: `ok`.

- [ ] **Step 4: Commit**

```bash
git add servo_tune.py
git commit -m "servo_tune: repin to GPIO 3 (XIAO D1)"
```

---

### Task 5: Update `CLAUDE.md` (chip-specific sections only)

This task does NOT add a new bench-verification entry — that is deferred to Task 12 once the bench actually passes.

**Files:**
- Modify: `CLAUDE.md`

- [ ] **Step 1: Update the project-overview status line**

Find the line starting `**Current status:**` and replace it with:

```markdown
**Current status:** Porting from Raspberry Pi Pico W to Seeed XIAO ESP32-C3. NeoPixel ring removed. Bench bring-up on the XIAO is pending.
```

- [ ] **Step 2: Replace the Hardware Stack table**

Find the section `## Hardware Stack` and replace the table with:

```markdown
| Component | Part | Notes |
|---|---|---|
| Microcontroller | Seeed XIAO ESP32-C3 (RISC-V) | Wi-Fi capable, MicroPython, USB-C |
| CO₂ Sensor | Sensirion SCD41 | NDIR, true CO₂ (not eCO₂), I²C |
| Servo | SG90 micro servo | Drives the droop mechanism |
| Power | USB-C 5V | XIAO 5V pin sources from VBUS (no onboard 5V regulator) |
| Enclosure | 3D printed, yellow PETG | Gyroid infill 15–20% body, 40%+ base |
```

The `LED` row is gone.

- [ ] **Step 3: Replace the Wiring / Pin Assignments code block**

Find the section `## Wiring / Pin Assignments` and replace its body so it reads:

````markdown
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
````

- [ ] **Step 4: Delete the LED Color Scheme section entirely**

Find the entire `## LED Color Scheme (WS2812B)` section — from that heading down to (but not including) the `## 3D Print Design` heading — and delete it. Also delete the row `| LED | WS2812B NeoPixel ring | Color = air quality indicator |` if it survived Step 2 (it shouldn't have).

- [ ] **Step 5: Update the MicroPython Project Structure block**

Find the `## MicroPython Project Structure` code block and replace it with:

```
canary_co2/
├── main.py           # Boot entry point
├── canary.py         # Main control loop (SCD41 + servo + Wi-Fi logger)
├── config.py         # Pin assignments and tunable thresholds
├── wifi_logger.py    # Wi-Fi + collector POST helper
├── wifi_config.py    # Wi-Fi credentials (gitignored)
├── servo_tune.py     # Interactive servo tuner (bench tool)
└── test_hardware.py  # SCD41 + servo bring-up test
```

This drops the planned-but-never-created `scd41.py`, `servo.py`, and `leds.py` placeholders and reflects what actually exists.

- [ ] **Step 6: Replace the Development Setup section**

Find the section `## Development Setup` and replace it with:

````markdown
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
````

- [ ] **Step 7: Drop the LED ring decision item**

In the `## Known Issues / Decisions Pending` list, delete the line:
```
- [ ] LED ring size — 8 LED vs 12 LED ring depending on body diameter
```

- [ ] **Step 8: Update Key Prior Decisions**

In the `## Key Prior Decisions` list, replace the line `**GP4/GP5 for I2C** — clean pair, no conflicts with servo (GP15) or LED (GP16)` with these two lines:

```
- **D4/D5 (GPIO 6/7) for I2C** — hardware-default SDA/SCL on the XIAO ESP32-C3
- **D1 (GPIO 3) for servo PWM** — avoids onboard LED (GPIO 8), BOOT button (GPIO 9), and UART pins (GPIO 20/21)
```

The `**PETG over PLA**`, `**Gyroid infill**`, and `**SG90 over larger servo**` lines are unchanged — leave them alone.

Append this new line at the bottom of Key Prior Decisions:

```
- **Removed WS2812B ring (2026-05-02)** — bird now signals air quality via droop angle alone; simplifies enclosure and BOM
```

- [ ] **Step 9: Verify the LED Color Scheme is gone**

```bash
grep -nE 'WS2812B|NeoPixel|LED Color Scheme|LED_PIN|NUM_LEDS|LED_BRIGHTNESS' CLAUDE.md
```

Expected: no matches except possibly inside the `Key Prior Decisions` line that explicitly says "Removed WS2812B ring". If anything else lights up, find it and delete it.

- [ ] **Step 10: Verify pin updates landed**

```bash
grep -nE 'GPIO 6|GPIO 7|GPIO 3|D4|D5|D1' CLAUDE.md | head -20
```

Expected: several matches in the Wiring section, the I²C note, the servo note, and Key Prior Decisions.

- [ ] **Step 11: Commit**

```bash
git add CLAUDE.md
git commit -m "docs: update CLAUDE.md for XIAO ESP32-C3 and LED removal"
```

---

### Task 6: Confirm Phase 1 is clean

**Files:**
- None (verification only)

- [ ] **Step 1: Confirm working tree is clean**

```bash
git status
```

Expected: `nothing to commit, working tree clean`.

- [ ] **Step 2: Confirm git log shows the five Phase 1 commits stacked on the baseline**

```bash
git log --oneline -10
```

Expected (top to bottom):
```
<hash> docs: update CLAUDE.md for XIAO ESP32-C3 and LED removal
<hash> servo_tune: repin to GPIO 3 (XIAO D1)
<hash> test_hardware: drop LED test, repin for XIAO ESP32-C3
<hash> canary: remove NeoPixel ring code
<hash> config: repin for XIAO ESP32-C3 and drop LED keys
9096bac Add design spec for XIAO ESP32-C3 port
d01d80f Initial commit: Pico W baseline before XIAO ESP32-C3 port
```

- [ ] **Step 3: Repo-wide sanity grep for stale LED references**

```bash
grep -rnE 'neopixel|NeoPixel|WS2812|LED_PIN|NUM_LEDS|LED_BRIGHTNESS' \
    --include='*.py' --include='*.md' . \
    | grep -v '^\./docs/superpowers/specs/' \
    | grep -v '^\./docs/superpowers/plans/' \
    | grep -v 'Removed WS2812B'
```

Expected: no matches. The exclusions skip the spec, the plan, and the Key Prior Decisions retrospective line — those are allowed to mention LEDs because they describe history.

If anything else matches, the LED removal is incomplete; go fix the file before declaring Phase 1 done.

---

## Phase 2 — Bench bring-up on the XIAO ESP32-C3

> **Pause point.** Phase 2 requires the XIAO physically plugged into the bench machine via USB-C, with SCD41 and SG90 wired per the Wiring section of `CLAUDE.md`. Do not attempt these tasks on `homelab` — `homelab` has no XIAO connected. The user is the human in the loop here, running `mpremote` and `esptool.py` interactively at the bench.

### Task 7: Flash MicroPython on the XIAO

**Files:**
- None on the host repo

- [ ] **Step 1: Confirm board appears as `/dev/ttyACM0`**

```bash
ls /dev/ttyACM*
```

Expected: at least `/dev/ttyACM0`. If it's missing, unplug/replug. If it appears as `/dev/ttyUSB0` instead (rare on the XIAO), substitute that path everywhere below.

- [ ] **Step 2: Download the firmware**

From <https://micropython.org/download/ESP32_GENERIC_C3/>, grab the latest stable `.bin` (filename pattern: `ESP32_GENERIC_C3-<date>-vX.Y.Z.bin`).

- [ ] **Step 3: Erase and flash**

```bash
esptool.py --chip esp32c3 --port /dev/ttyACM0 erase_flash
esptool.py --chip esp32c3 --port /dev/ttyACM0 --baud 460800 \
    write_flash -z 0x0 ESP32_GENERIC_C3-*.bin
```

Expected: `Hard resetting via RTS pin...` at the end of the second command.

- [ ] **Step 4: Verify the REPL is alive**

```bash
mpremote connect /dev/ttyACM0 exec "import sys; print(sys.implementation)"
```

Expected: a line starting `(name='micropython', version=...)` mentioning ESP32C3 in the platform fields.

---

### Task 8: I²C scan for SCD41

**Files:**
- None on the host repo

- [ ] **Step 1: Wire SCD41 to D4 (SDA) / D5 (SCL) / 3V3 / GND**

Double-check power orientation before plugging USB back in.

- [ ] **Step 2: Run an I²C scan from the REPL**

```bash
mpremote connect /dev/ttyACM0 exec \
  "from machine import I2C, Pin; print(I2C(0, sda=Pin(6), scl=Pin(7)).scan())"
```

Expected: a list containing `98` (decimal for `0x62`), e.g. `[98]`.

If the list is empty, **stop**. The most likely causes are reversed SDA/SCL, no power on VDD, or a wiring break. Fix the wiring before continuing.

---

### Task 9: Run `test_hardware.py` end-to-end

**Files:**
- None on the host repo (running the file already in the repo)

- [ ] **Step 1: Wire the SG90**

Signal → D1 (GPIO 3), VCC → 5V, GND → GND. Keep SCD41 wired.

- [ ] **Step 2: Copy `test_hardware.py` to the board and run it**

```bash
mpremote connect /dev/ttyACM0 cp test_hardware.py :test_hardware.py
mpremote connect /dev/ttyACM0 run test_hardware.py
```

Expected output (PPM, °C, %RH values will vary with room conditions):

```
== Servo test (90 -> 30 -> 90) ==
== SCD41 test ==
CO2 = 800 ppm   T = 24.5 C   RH = 41.2 %
== Done ==
```

The servo should visibly move during the servo block. If `No SCD41 data after 10s` prints, see Task 8 — the sensor may have lost wiring during the swap.

---

### Task 10: Servo calibration sanity check

**Files:**
- None on the host repo

- [ ] **Step 1: Copy `servo_tune.py` to the board**

```bash
mpremote connect /dev/ttyACM0 cp servo_tune.py :servo_tune.py
```

- [ ] **Step 2: Sweep the servo and confirm calibration matches the linkage**

```bash
mpremote connect /dev/ttyACM0 exec \
  "import servo_tune; servo_tune.go(0, hold=0.6); servo_tune.go(180, hold=0.6); servo_tune.relax()"
```

Expected: the bird sits fully upright at 0° and fully drooped at 180°. If either endpoint is off, the linkage moved during the chip swap — re-mount it; do **not** change `UPRIGHT_ANGLE` / `DROOP_ANGLE` in `config.py` yet.

If the servo buzzes after `relax()`, that's expected — the line is released and the servo isn't holding torque. Buzzing while holding 0° or 180° at idle suggests LEDC PWM oddness; capture the symptom for Task 12 notes but continue.

---

### Task 11: End-to-end canary loop with Wi-Fi POST

**Files:**
- None on the host repo, but you'll create `wifi_config.py` on-device.

- [ ] **Step 1: Copy the existing `wifi_config.py` to the board**

The repo's `wifi_config.py` (gitignored — do **not** transcribe its contents into anywhere committed) already holds the working SSID/password from the Pico W bench. Copy it as-is:

```bash
ls -l wifi_config.py   # sanity-check it's present in the repo
mpremote connect /dev/ttyACM0 cp wifi_config.py :wifi_config.py
```

If `wifi_config.py` is missing locally, recreate it on disk with your `SSID` and `PASSWORD` constants — but keep it gitignored, never commit credentials.

- [ ] **Step 2: Copy the rest of the firmware**

```bash
mpremote connect /dev/ttyACM0 cp config.py :config.py
mpremote connect /dev/ttyACM0 cp wifi_logger.py :wifi_logger.py
mpremote connect /dev/ttyACM0 cp canary.py :canary.py
mpremote connect /dev/ttyACM0 cp main.py :main.py
```

- [ ] **Step 3: Get the homelab collector's current state for comparison**

From `homelab` (a separate shell):

```bash
curl -s http://homelab:5004/health
```

Expected: a JSON `{"ok": true, "readings": <some-number>}`. Note the count.

- [ ] **Step 4: Run `canary.py` and watch the output**

From the bench machine:

```bash
mpremote connect /dev/ttyACM0 run main.py
```

Expected output sequence (timing varies):

```
[logger] connecting to RoutersOfTheLostArk
[logger] wifi ok ip= 192.168.0.<N>
starting SCD41...
CO2= 832 ppm  T=75.4F (24.1C)  RH=42.0%  -> angle=24
[canary] posting to collector...
[logger] collector at homelab.local
[canary] post: ok
CO2= 845 ppm  T=75.5F (24.2C)  RH=42.1%  -> angle=29
...
```

- [ ] **Step 5: Confirm the row reached the homelab collector**

```bash
curl -s 'http://homelab:5004/co2/recent?limit=1' | python3 -m json.tool
```

Expected: the most recent row's `device` field is `canary-01` (matches `DEVICE_NAME` in `config.py`) and the `co2_ppm` matches what the canary just printed.

The reading count from `/health` should also have incremented.

- [ ] **Step 6: Soak for a few minutes**

Let `canary.py` run for at least 3 minutes, exhale on the sensor once, and watch the bird ease toward droop and then back. Confirm `[canary] post: ok` recurs every ~60 s (the `LOG_INTERVAL_S` value).

- [ ] **Step 7: Stop the loop**

`Ctrl-C` in the `mpremote` session, or `mpremote connect /dev/ttyACM0 exec "import sys; sys.exit()"` from another shell.

---

### Task 12: Document the bench bring-up in `CLAUDE.md`

This is the deferred CLAUDE.md update from the spec. Only run this task if Task 11 succeeded end-to-end.

**Files:**
- Modify: `CLAUDE.md`

- [ ] **Step 1: Add a fresh bench-up entry**

In the project-overview area (just below the existing Pico W bring-up entry — keep that one for history), insert a new section:

```markdown
### Bring-up test — 2026-05-02 (XIAO ESP32-C3 on breadboard)
- **MicroPython firmware:** ESP32_GENERIC_C3, flashed via `esptool.py erase_flash` + `write_flash -z 0x0`. REPL came up on `/dev/ttyACM0`.
- **SCD41:** detected at I²C `0x62` on D4/D5 (GPIO 6/7). Baseline reading <fill in: ppm CO₂, °C, %RH from Task 9>.
- **SG90 servo:** clean 0° → 180° → 0° sweep on D1 (GPIO 3), powered from the XIAO 5V pin. Calibration unchanged from Pico W bench (0° = upright, 180° = drooped).
- **Wi-Fi logger end-to-end:** XIAO joined `RoutersOfTheLostArk`, got <IP from Task 11 step 4>, resolved `homelab.local`, POSTed reading to `co2-collector` on homelab:5004 → 200 OK, row in SQLite.
- **Note (if applicable):** <only fill in if you saw the LEDC buzz or 5V brown-out — otherwise delete this bullet>.
```

Replace the angle-bracketed placeholders with the actual values you saw at the bench. Do **not** ship the angle brackets.

- [ ] **Step 2: Update the project-overview status line again**

Replace the line set in Task 5 Step 1 with:

```markdown
**Current status:** Running on Seeed XIAO ESP32-C3 with SCD41 + SG90; bench-verified <date>. Wi-Fi logger posting to homelab:5004 collector.
```

(`<date>` = today, e.g. `2026-05-02`.)

- [ ] **Step 3: Verify**

```bash
grep -n 'XIAO ESP32-C3 on breadboard' CLAUDE.md
grep -n '^\*\*Current status:\*\*' CLAUDE.md
```

Expected: one match each, both pointing at the just-edited content.

- [ ] **Step 4: Commit**

```bash
git add CLAUDE.md
git commit -m "docs: record XIAO ESP32-C3 bench bring-up"
```

---

## Done criteria

- All Task 6 verification greps return clean.
- Task 11 produced a 200 OK from the homelab collector with `device: canary-01`.
- `git log --oneline` shows the baseline + spec + five Phase 1 commits + (after bench) the bench-up commit.
- `wifi_logger.py` and `main.py` were never modified.
