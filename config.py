"""Canary CO2 Monitor — pin assignments and tunable thresholds."""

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
SERVO_DEADBAND_DEG = 2   # skip easing when target moved less than this

# ---- CO2 thresholds (ppm) ----
CO2_GOOD = 800        # below this = fully upright
CO2_BAD = 1600        # above this = fully drooped

# ---- Wi-Fi logger ----
DEVICE_NAME = "canary-01"
LOG_INTERVAL_S = 60          # post a reading at least this often
COLLECTOR_PORT = 5004
# Resolution priority (left -> right). mDNS first survives DHCP IP changes;
# fallback IPs are last-resort if mDNS fails. Cached last-known is tried first
# at runtime regardless of this list.
COLLECTOR_HOSTNAMES = ["homelab.local", "homelab"]
COLLECTOR_FALLBACK_IPS = ["192.168.0.117"]
