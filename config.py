"""Canary CO2 Monitor — pin assignments and tunable thresholds."""

# ---- Pins (Pico W / Pico 2 W) ----
I2C_SDA = 4
I2C_SCL = 5
SERVO_PIN = 15
LED_PIN = 16
NUM_LEDS = 16

# ---- Servo calibration (SG90 + test arm, 2026-04-26) ----
# Verified on bench: 0 deg = bird upright, 180 deg = bird fully drooped
SERVO_MIN_US = 500
SERVO_MAX_US = 2400
UPRIGHT_ANGLE = 0
DROOP_ANGLE = 180

# ---- CO2 thresholds (ppm) ----
CO2_GOOD = 800        # below this = green / fully upright
CO2_BAD = 1600        # above this = red / fully drooped
# 800-1200 ppm = yellow, 1200-1600 = orange (see canary.py)

# ---- LED brightness (0-255 per channel; whole ring is filled) ----
LED_BRIGHTNESS_MAX = 40  # keep modest — 16 LEDs at full white = ~960 mA

# ---- Wi-Fi logger ----
DEVICE_NAME = "canary-01"
LOG_INTERVAL_S = 60          # post a reading at least this often
COLLECTOR_PORT = 5004
# Resolution priority (left -> right). mDNS first survives DHCP IP changes;
# fallback IPs are last-resort if mDNS fails. Cached last-known is tried first
# at runtime regardless of this list.
COLLECTOR_HOSTNAMES = ["homelab.local", "homelab"]
COLLECTOR_FALLBACK_IPS = ["192.168.0.117"]
