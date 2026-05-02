"""
Canary CO2 Monitor — main control loop.
Reads SCD41 every ~5 s, maps CO2 -> servo droop angle + LED color.
Smooth servo easing so the bird doesn't snap.
"""
import time
from machine import I2C, Pin, PWM
import neopixel
import config as C

# Logger is optional — if wifi_config.py is missing or import fails,
# the canary still functions standalone.
try:
    import wifi_logger
    _LOGGER_OK = True
except Exception as _e:
    print("wifi logger disabled:", _e)
    _LOGGER_OK = False

# ---------------- SCD41 driver ----------------
SCD_ADDR = 0x62
CMD_START_PERIODIC = 0x21B1
CMD_STOP_PERIODIC = 0x3F86
CMD_READ_MEAS = 0xEC05
CMD_DATA_READY = 0xE4B8

i2c = I2C(0, sda=Pin(C.I2C_SDA), scl=Pin(C.I2C_SCL), freq=100000)

def _scd_cmd(cmd):
    i2c.writeto(SCD_ADDR, bytes([(cmd >> 8) & 0xFF, cmd & 0xFF]))

def scd_data_ready():
    _scd_cmd(CMD_DATA_READY)
    time.sleep_ms(2)
    d = i2c.readfrom(SCD_ADDR, 3)
    return ((d[0] << 8) | d[1]) & 0x07FF != 0

def scd_read():
    _scd_cmd(CMD_READ_MEAS)
    time.sleep_ms(2)
    d = i2c.readfrom(SCD_ADDR, 9)
    co2 = (d[0] << 8) | d[1]
    t = -45 + 175 * ((d[3] << 8) | d[4]) / 65535
    h = 100 * ((d[6] << 8) | d[7]) / 65535
    return co2, t, h

def scd_start():
    _scd_cmd(CMD_STOP_PERIODIC)
    time.sleep_ms(500)
    _scd_cmd(CMD_START_PERIODIC)

# ---------------- Servo ----------------
servo = PWM(Pin(C.SERVO_PIN))
servo.freq(50)
_current_angle = float(C.UPRIGHT_ANGLE)

def _angle_to_duty(deg):
    deg = max(0, min(180, deg))
    us = C.SERVO_MIN_US + (C.SERVO_MAX_US - C.SERVO_MIN_US) * deg / 180
    return int(us / 20000 * 65535)

def servo_set(deg):
    servo.duty_u16(_angle_to_duty(deg))

def servo_ease_to(target, duration_ms=1500, step_ms=20):
    """Linear ease from current angle to target over duration."""
    global _current_angle
    target = max(0, min(180, target))
    steps = max(1, duration_ms // step_ms)
    start = _current_angle
    for s in range(1, steps + 1):
        angle = start + (target - start) * s / steps
        servo_set(angle)
        time.sleep_ms(step_ms)
    _current_angle = target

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

# ---------------- CO2 -> droop mapping ----------------
def co2_to_angle(ppm):
    """Linear: CO2_GOOD -> upright, CO2_BAD -> fully drooped. Clamped."""
    ppm = max(C.CO2_GOOD, min(C.CO2_BAD, ppm))
    t = (ppm - C.CO2_GOOD) / (C.CO2_BAD - C.CO2_GOOD)
    return C.UPRIGHT_ANGLE + t * (C.DROOP_ANGLE - C.UPRIGHT_ANGLE)

# ---------------- Boot animation ----------------
def boot_anim():
    for color in [(C.LED_BRIGHTNESS_MAX, 0, 0),
                  (0, C.LED_BRIGHTNESS_MAX, 0),
                  (0, 0, C.LED_BRIGHTNESS_MAX),
                  (0, 0, 0)]:
        led_fill(color)
        time.sleep(0.25)
    servo_ease_to(C.DROOP_ANGLE, 800)
    servo_ease_to(C.UPRIGHT_ANGLE, 800)

# ---------------- Main loop ----------------
def run():
    boot_anim()
    if _LOGGER_OK:
        try:
            wifi_logger.connect_wifi(timeout_s=20)
        except Exception as e:
            print("wifi connect failed (continuing offline):", e)
    print("starting SCD41...")
    scd_start()
    time.sleep(5)  # warm-up

    last_post = None  # post on first reading
    while True:
        try:
            if scd_data_ready():
                co2, t, h = scd_read()
                target = co2_to_angle(co2)
                color = co2_to_color(co2)
                t_f = t * 9 / 5 + 32
                print("CO2={:4d} ppm  T={:.1f}F ({:.1f}C)  RH={:.1f}%  -> angle={:.0f}  rgb={}".format(
                    co2, t_f, t, h, target, color))
                led_fill(color)
                servo_ease_to(target)

                due = (last_post is None or
                       time.ticks_diff(time.ticks_ms(), last_post) >= C.LOG_INTERVAL_S * 1000)
                if _LOGGER_OK and due:
                    print("[canary] posting to collector...")
                    ok = wifi_logger.post({
                        "device": C.DEVICE_NAME,
                        "co2_ppm": co2,
                        "temp_c": round(t, 2),
                        "humidity": round(h, 2),
                        "servo_angle": round(target, 1),
                    })
                    print("[canary] post:", "ok" if ok else "FAILED")
                    if ok:
                        last_post = time.ticks_ms()
            time.sleep(2)
        except Exception as e:
            print("loop error:", e)
            time.sleep(5)

if __name__ == "__main__":
    run()
