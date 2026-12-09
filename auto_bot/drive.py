# drive.py - the two drive motors.
#   drive(left, right): each -1..1, + = forward. 0 = stop.
#   Speeds map onto MIN_DUTY..MAX_DUTY so small numbers still move the robot.
from machine import Pin, PWM
import auto_bot.config as C


def _clamp(x, lo, hi):
    return lo if x < lo else hi if x > hi else x


class Motors:
    def __init__(self):
        f = C.MOTOR_PWM_FREQ
        # Creating these with duty 0 also stops any creep left over from boot
        self.lf = PWM(Pin(C.LEFT_FWD_PIN), freq=f, duty_u16=0)
        self.lr = PWM(Pin(C.LEFT_REV_PIN), freq=f, duty_u16=0)
        self.rf = PWM(Pin(C.RIGHT_FWD_PIN), freq=f, duty_u16=0)
        self.rr = PWM(Pin(C.RIGHT_REV_PIN), freq=f, duty_u16=0)
        self.left = 0.0
        self.right = 0.0

    @staticmethod
    def _duty(speed, trim):
        s = abs(speed)
        if s < C.DEADBAND:
            return 0
        s = min(1.0, s)
        duty = (C.MIN_DUTY + (C.MAX_DUTY - C.MIN_DUTY) * s) * trim
        return int(_clamp(duty, 0, 1) * 65535)

    @staticmethod
    def _write(fwd, rev, signed_duty):
        """signed_duty: -65535..65535. Turn the other side off first."""
        if signed_duty >= 0:
            rev.duty_u16(0)
            fwd.duty_u16(signed_duty)
        else:
            fwd.duty_u16(0)
            rev.duty_u16(-signed_duty)

    def drive(self, left, right):
        self.left, self.right = left, right
        dl = self._duty(left, C.LEFT_TRIM) * (1 if left >= 0 else -1)
        dr = self._duty(right, C.RIGHT_TRIM) * (1 if right >= 0 else -1)
        if C.LEFT_REVERSED:
            dl = -dl
        if C.RIGHT_REVERSED:
            dr = -dr
        self._write(self.lf, self.lr, dl)
        self._write(self.rf, self.rr, dr)

    def raw(self, side, duty):
        """Bypass the speed mapping: duty -1..1 straight to one motor
        ('l' or 'r'). Used by motor_test.py to find MIN_DUTY."""
        d = int(_clamp(duty, -1, 1) * 65535)
        if side == "l":
            self._write(self.lf, self.lr, -d if C.LEFT_REVERSED else d)
        else:
            self._write(self.rf, self.rr, -d if C.RIGHT_REVERSED else d)

    def stop(self):
        self.left = self.right = 0.0
        for p in (self.lf, self.lr, self.rf, self.rr):
            p.duty_u16(0)

    def off(self):
        """Stop and hold every driver input LOW (no floating pins)."""
        for p in (self.lf, self.lr, self.rf, self.rr):
            p.deinit()
        for pin in (C.LEFT_FWD_PIN, C.LEFT_REV_PIN, C.RIGHT_FWD_PIN, C.RIGHT_REV_PIN):
            Pin(pin, Pin.OUT, value=0)

