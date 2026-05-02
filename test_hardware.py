"""
Canary hardware bring-up test.
Exercises SCD41 (I2C), SG90 servo (PWM on GP15), and WS2812B ring (GP16).
Safe to re-run. Designed for Pico W / Pico 2 W with MicroPython.
"""
import time
from machine import I2C, Pin, PWM
import neopixel

NUM_LEDS = 16          # change to 8 if you have an 8-LED ring
SERVO_PIN = 15
LED_PIN = 16
SDA_PIN, SCL_PIN = 4, 5
SCD41_ADDR = 0x62

# ---------- LEDs ----------
np = neopixel.NeoPixel(Pin(LED_PIN), NUM_LEDS)

def fill(r, g, b):
    for i in range(NUM_LEDS):
        np[i] = (r, g, b)
    np.write()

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
print("== LED test ==")
for color in [(40,0,0),(0,40,0),(0,0,40),(40,40,0),(0,0,0)]:
    fill(*color)
    time.sleep(0.4)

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
