# Port CO2 Canary from Pico W to Seeed XIAO ESP32-C3

**Date:** 2026-05-02
**Status:** Approved design, pending implementation plan
**Baseline commit:** `d01d80f` (Pico W firmware as bench-verified on 2026-04-26)

## Goal

Move the canary firmware from the Raspberry Pi Pico W (RP2040) to the Seeed XIAO ESP32-C3, and remove the WS2812B NeoPixel ring. Keep the SCD41 CO2 sensor, the SG90 servo droop mechanism, and the Wi-Fi logger that posts readings to `co2-collector` on `homelab:5004`.

This is a minimal port: only the changes that the chip swap and LED removal require. No refactors, no module splits, no new features.

## Non-goals

- No file restructure (no separate `scd41.py`/`servo.py` modules — `canary.py` stays monolithic).
- No deep-sleep or battery-power features, despite the ESP32-C3 supporting them well.
- No BLE features.
- No changes to the homelab-side `co2-collector` service or its schema.
- No changes to the bench-calibrated servo angles (`UPRIGHT_ANGLE=0`, `DROOP_ANGLE=180`) — the mechanical linkage is unchanged.
- No changes to CO2 thresholds, log interval, or device name.

## Hardware

| Component | Part | Status |
|---|---|---|
| Microcontroller | **Seeed XIAO ESP32-C3** (RISC-V, USB-C) | New |
| CO2 sensor | Sensirion SCD41 (I2C 0x62) | Unchanged |
| Servo | SG90 micro servo | Unchanged |
| LED ring | ~~WS2812B NeoPixel~~ | **Removed** |
| Power | USB-C 5V to XIAO | Unchanged source, smaller form factor |

## Pin assignments (XIAO ESP32-C3)

Silkscreen labels with GPIO numbers in parentheses:

| Function | Pin | Note |
|---|---|---|
| I2C SDA → SCD41 SDA | **D4 / GPIO 6** | Hardware-default SDA on XIAO; MicroPython `I2C(0, ...)` |
| I2C SCL → SCD41 SCL | **D5 / GPIO 7** | Hardware-default SCL |
| Servo PWM → SG90 signal | **D1 / GPIO 3** | Avoids GPIO 8 (onboard LED), GPIO 9 (BOOT button), GPIO 20/21 (UART) |
| SCD41 VDD | 3V3 | — |
| SG90 VCC | 5V | VBUS-derived (no onboard 5V regulator) |
| GND | GND (any) | — |

The mapping in `config.py` becomes `I2C_SDA=6`, `I2C_SCL=7`, `SERVO_PIN=3`. The `LED_PIN`, `NUM_LEDS`, and `LED_BRIGHTNESS_MAX` keys are deleted entirely.

## File-by-file changes

| File | Change |
|---|---|
| `config.py` | New pin numbers (above). Delete `LED_PIN`, `NUM_LEDS`, `LED_BRIGHTNESS_MAX`. Servo calibration, CO2 thresholds, and Wi-Fi logger config unchanged. |
| `canary.py` | Drop `import neopixel`, the `np = NeoPixel(...)` init, `led_fill()`, `co2_to_color()`. Strip the LED color sequence from `boot_anim()` (servo wiggle stays). Remove the `color = co2_to_color(co2)` call and `led_fill(color)` from the loop, plus `rgb={}` from the print format. SCD41 driver, servo easing, and Wi-Fi posting paths unchanged. |
| `test_hardware.py` | Update pins (4→6, 5→7, 15→3). Delete the LED test block, the `neopixel` import, `NUM_LEDS`/`LED_PIN`, `np`/`fill()`. SCD41 and servo test sections kept. |
| `servo_tune.py` | Pin 15 → 3. Otherwise unchanged. |
| `wifi_logger.py` | **No changes.** `network`, `socket`, and `urequests` are identical APIs on ESP32-C3 MicroPython; the cache/mDNS/fallback resolution chain stays meaningful. |
| `main.py` | **No changes.** |
| `CLAUDE.md` | Hardware Stack table: Pico W → XIAO ESP32-C3, drop WS2812B row. Wiring/Pin Assignments section: new pins. Delete the entire LED Color Scheme section. Development Setup: replace UF2 drag-and-drop with `esptool.py` flash steps. Add a fresh XIAO bring-up entry once the bench tests pass (deferred — not part of the code change). Drop the LED ring decision item from "Known Issues". The MicroPython tick-math gotcha and `wifi_logger` resolution-priority commentary stay (chip-agnostic). |

## Bring-up sequence

Each step is a checkpoint that fails loud before more variables are added.

1. **Flash MicroPython.** Download the official `ESP32_GENERIC_C3` build. Then:
   ```
   esptool.py --chip esp32c3 --port /dev/ttyACM0 erase_flash
   esptool.py --chip esp32c3 --port /dev/ttyACM0 --baud 460800 write_flash -z 0x0 ESP32_GENERIC_C3-*.bin
   ```
   Confirm REPL via `mpremote connect /dev/ttyACM0`.
2. **I2C scan.** Wire SCD41 to D4/D5/3V3/GND. From REPL: `I2C(0, sda=Pin(6), scl=Pin(7)).scan()` should include `98` (0x62). If not, stop and debug wiring before going further.
3. **SCD41 + servo bench test.** Wire the servo too — `test_hardware.py` exercises both peripherals in one shot. Run `mpremote run test_hardware.py`. Expect a quick servo sweep (90° → 30° → 90°) followed by sane SCD41 indoor values (~600–1200 ppm, ~20–28 °C, ~30–60 %RH) within 5–10 s of `start_periodic_measurement`.
4. **Servo calibration check.** Run `servo_tune.sweep()` to verify 0° = upright, 180° = drooped against the test arm. Angles must not change because the linkage hasn't — this is a sanity check, not a re-calibration.
5. **Wi-Fi + collector POST.** Copy `wifi_config.py` to the board, run `canary.py`. Watch for `[logger] wifi ok ip=…`, `[logger] collector at homelab.local`, and `[canary] post: ok`. Confirm a fresh row via `curl http://homelab:5004/co2/recent?limit=1`.
6. **Full-loop soak.** Run a few minutes. CO2 should rise visibly when you breathe near the sensor; the bird should ease toward droop. Posts every 60 s.

## Risks

- **PWM behavior on ESP32-C3.** MicroPython's `machine.PWM` on ESP32 uses the LEDC peripheral. `freq(50)` and `duty_u16` are supported, but LEDC's automatic resolution choice at 50 Hz may differ slightly from RP2040 PIO PWM. The SG90 only sees the pulse width — in practice this is fine. Mitigation if the servo buzzes or jitters at idle: call `_servo.duty_u16(0)` to release the line between motions (already implemented in `servo_tune.relax()`).
- **SG90 brown-out on the 5V rail.** The XIAO's 5V pin sources from VBUS through the USB-C connector with no onboard regulator headroom. SG90 stall current can spike to ~600 mA momentarily. If Wi-Fi drops or REPL resets occur during servo motion, add a ~470 µF electrolytic across 5V/GND near the servo header.

A non-risk worth noting: mDNS resolution in `wifi_logger.py` uses `socket.getaddrinfo()`, which delegates to lwIP on both ports. The cached / mDNS / fallback chain behaves the same.

## Success criteria

- The XIAO boots into `canary.py` automatically (via `main.py`).
- SCD41 readings are sane indoors and respond to a breath puff.
- The bird droops smoothly between `UPRIGHT_ANGLE` and `DROOP_ANGLE` based on CO2.
- A reading reaches the homelab `co2-collector` within ~60 s of boot, and continues to post every `LOG_INTERVAL_S` seconds with a 200 OK.
- No `neopixel` import remains, and removed config keys do not appear in any file.

## Out-of-scope follow-ups

Possible future work, intentionally not included here:

- Deep-sleep + battery operation (would change the loop architecture).
- BLE-based provisioning instead of `wifi_config.py`.
- Module split (`scd41.py`, `servo.py`).
- Onboard LED (GPIO 8) used as a coarse status indicator now that the ring is gone.
