"""Interactive servo tuner. Loaded onto Pico, called via mpremote exec."""
from machine import PWM, Pin
import time

_servo = PWM(Pin(15))
_servo.freq(50)

MIN_US = 500
MAX_US = 2400

def go(deg, hold=0.4, release=False):
    deg = max(0, min(180, deg))
    us = MIN_US + (MAX_US - MIN_US) * deg / 180
    duty = int(us / 20000 * 65535)
    _servo.duty_u16(duty)
    print("angle={:.1f} deg  ({:.0f} us)".format(deg, us))
    time.sleep(hold)
    if release:
        _servo.duty_u16(0)  # cut PWM, lets servo rest (no holding torque, no buzz)

def sweep(start=0, end=180, step=10, dwell=0.3):
    a = start
    while (a <= end if step > 0 else a >= end):
        go(a, hold=dwell)
        a += step

def relax():
    _servo.duty_u16(0)
    print("servo released")
