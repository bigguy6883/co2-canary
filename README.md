# CO2 Canary

A bird-shaped air quality monitor that **physically droops on its perch when indoor CO₂ rises**. No screen, no LEDs — the bird's posture is the reading. Glance at it from across the room and you know whether to open a window.

Runs on a Seeed XIAO ESP32-C3 with MicroPython, a Sensirion SCD41 NDIR sensor, and an SG90 servo. Posts readings every 60 s to the [co2-collector](https://github.com/bigguy6883/co2-collector) dashboard over Wi-Fi (and keeps drooping locally if the network is down).

## How it works

The SCD41 takes a true-NDIR CO₂ reading every ~5 s. The firmware maps ppm linearly to a servo angle:

| CO₂ (ppm) | Bird |
|-----------|------|
| ≤ 800 | Fully upright |
| 800 – 1600 | Tilting forward |
| ≥ 1600 | Fully drooped |

Thresholds are tunable in `config.py`. The servo eases between angles so the bird never snaps, and ignores changes under 2° (`SERVO_DEADBAND_DEG`) so sensor noise doesn't keep it twitching.

## Hardware

| Part | Notes |
|---|---|
| Seeed XIAO ESP32-C3 | RISC-V, USB-C, MicroPython |
| Sensirion SCD41 | I²C @ `0x62`, true NDIR (not eCO₂) |
| SG90 micro servo | Drives the droop linkage |
| 3D-printed enclosure | Yellow PETG body, gyroid infill |

### Wiring

```
XIAO ESP32-C3       →  Peripheral
─────────────────────────────────────────
D4 (GPIO 6, SDA)    →  SCD41 SDA
D5 (GPIO 7, SCL)    →  SCD41 SCL
3V3                 →  SCD41 VDD
GND                 →  SCD41 GND

D1 (GPIO 3)         →  SG90 Signal (PWM)
5V                  →  SG90 VCC (VBUS-derived)
GND                 →  SG90 GND
```

D1 was chosen for the servo to avoid the onboard LED (GPIO 8), BOOT button (GPIO 9), and UART pins (GPIO 20/21).

## Software layout

```
main.py            # Boot entry point
canary.py          # Main loop: SCD41 read -> servo ease -> Wi-Fi POST
config.py          # Pin assignments and tunable thresholds
wifi_logger.py     # Wi-Fi + collector POST (mDNS-aware, DHCP-resilient)
wifi_config.py     # SSID/password (gitignored)
servo_tune.py      # Interactive servo tuner for bench calibration
test_hardware.py   # SCD41 + servo bring-up test
```

## Setup

1. **Flash MicroPython** to the XIAO ESP32-C3 (firmware: `ESP32_GENERIC_C3` v1.28.0+):
   ```bash
   esptool.py --chip esp32c3 --port /dev/ttyACM0 erase_flash
   esptool.py --chip esp32c3 --port /dev/ttyACM0 --baud 460800 \
       write_flash -z 0x0 ESP32_GENERIC_C3-*.bin
   ```

2. **Create `wifi_config.py`** (gitignored) with your network:
   ```python
   WIFI_SSID = "your-ssid"
   WIFI_PASS = "your-password"
   ```

3. **Point at your collector** in `config.py` — the default expects a host named `homelab.local` running [co2-collector](https://github.com/bigguy6883/co2-collector) on port 5004. If no collector answers, the bird still droops; the logger just retries once a minute and prints `post: FAILED` on the serial console. To turn the logger off entirely, leave `wifi_config.py` off the board.

4. **Copy the source** to the board:
   ```bash
   mpremote cp main.py canary.py config.py wifi_logger.py wifi_config.py :
   mpremote reset
   ```

## Bench testing

```bash
# Verify SCD41 + servo before deploying main.py
mpremote connect /dev/ttyACM0 run test_hardware.py

# Interactive servo angle tuner
mpremote connect /dev/ttyACM0 run servo_tune.py
```

## Wi-Fi logger

The logger resolves the collector in priority order: cached last-known address → mDNS hostnames → fallback IPs. The cache is invalidated on POST failure, so the bird stays reachable across DHCP IP changes without manual intervention.

POST payload:
```json
{
  "device": "canary-01",
  "co2_ppm": 742,
  "temp_c": 22.4,
  "humidity": 41.2,
  "servo_angle": 12.3
}
```

## Reference: indoor CO₂

| ppm | Condition |
|---|---|
| 400 | Outdoor fresh air |
| 600 – 800 | Good indoor air |
| 800 – 1000 | Acceptable |
| 1000 – 1500 | Stuffy, ventilate soon |
| 1500 – 2000 | Poor — open windows |
| > 2000 | Cognition impact |

## License

MIT
