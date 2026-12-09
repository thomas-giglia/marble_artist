# marble.py - carriage (color select) and drop servos.
import math
import time
from machine import Pin, PWM
import auto_bot.config as C


class Servo:
    def __init__(self, pin, step_deg, step_ms):
        self.pwm = PWM(Pin(pin), freq=50)
        self.step_deg = step_deg
        self.step_ms = step_ms
        self.angle_now = None

    def write_deg(self, deg):
        deg = max(0, min(C.SERVO_RANGE_DEG, deg))
        us = C.SERVO_MIN_US + (C.SERVO_MAX_US - C.SERVO_MIN_US) * deg / C.SERVO_RANGE_DEG
        self.pwm.duty_ns(int(us * 1000))
        self.angle_now = deg

    def sweep_deg(self, target):
        """Move in small steps instead of snapping."""
        target = max(0, min(C.SERVO_RANGE_DEG, target))
        if self.angle_now is None:
            self.write_deg(target)
            return
        a = self.angle_now
        while abs(target - a) > self.step_deg:
            a += self.step_deg if target > a else -self.step_deg
            self.write_deg(a)
            time.sleep_ms(self.step_ms)
        self.write_deg(target)

    def off(self):
        self.pwm.deinit()


class Marble:
    def __init__(self):
        self.offset = C.RED_OFFSET_RAD
        self.carriage = Servo(C.CARRIAGE_PIN, C.CARRIAGE_STEP_DEG, C.CARRIAGE_STEP_MS)
        self.dropper = Servo(C.DROP_PIN, C.DROP_STEP_DEG, C.DROP_STEP_MS)
        # Start positions: dropper closed, carriage at the first slot
        self.dropper.write_deg(C.DROP_CLOSED_DEG)
        self.current = C.CARRIAGE_SLOTS[0]
        self.carriage.write_deg(self.color_deg(self.current))
        time.sleep_ms(500)

    @staticmethod
    def has(color):
        return color in C.CARRIAGE_SLOTS

    def color_rad(self, color):
        return self.offset + C.CARRIAGE_SLOTS.index(color) * C.STEP_RAD

    def color_deg(self, color):
        deg = math.degrees(self.color_rad(color))
        if C.CARRIAGE_DIRECTION < 0:
            deg = C.SERVO_RANGE_DEG - deg   # mirror so reversed travel stays in range
        if not 0 <= deg <= C.SERVO_RANGE_DEG:
            print("  WARNING: {} is at {:.1f} deg, outside the servo's 0-{} range"
                  .format(color.upper(), deg, C.SERVO_RANGE_DEG))
        return deg

    def load(self, color):
        """Move the carriage to a color. Does NOT drop."""
        deg = self.color_deg(color)
        print("  Loading {}  ({:.2f} rad = {:.1f} deg)".format(
            color.upper(), self.color_rad(color), deg))
        self.carriage.sweep_deg(deg)
        self.current = color
        time.sleep_ms(C.SETTLE_MS)

    def drop(self):
        """Drop the marble at whatever color is loaded: 180 -> 0 -> 180."""
        print("  Dropping {}...".format(self.current.upper()))
        self.dropper.sweep_deg(C.DROP_OPEN_DEG)
        time.sleep_ms(C.DROP_HOLD_MS)
        self.dropper.sweep_deg(C.DROP_CLOSED_DEG)
        print("  Dropped")

    def adjust(self, delta_rad):
        """Nudge the slot-0 offset and move the carriage to show the change."""
        self.offset = round(self.offset + delta_rad, 3)
        self.carriage.sweep_deg(self.color_deg(self.current))
        print("  RED_OFFSET_RAD = {:.3f}   (showing {})".format(self.offset, self.current.upper()))

    def off(self):
        self.carriage.off()
        self.dropper.off()

