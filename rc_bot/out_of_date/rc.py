import network
import socket
import time
from machine import Pin, PWM

SPEED = 100
ESCALATOR_SPEED = 100


class Motor:
    def __init__(self, pin_a, pin_b, invert=False):
        self.a = PWM(Pin(pin_a), freq=10000, duty_u16=0)
        self.b = PWM(Pin(pin_b), freq=10000, duty_u16=0)
        self.invert = invert

    def set(self, speed):
        if self.invert:
            speed = -speed
        duty = min(abs(speed), 100) * 655
        self.a.duty_u16(duty if speed > 0 else 0)
        self.b.duty_u16(duty if speed < 0 else 0)


left_motor = Motor(12, 13, invert=False)
right_motor = Motor(14, 27, invert=False)
escalator = Motor(25, 26, invert=False)

pwm_a = PWM(Pin(4), freq=50, duty_u16=0)
pwm_b = PWM(Pin(5), freq=50, duty_u16=0)
servos = (pwm_a, pwm_b)
jobs = [None, None]

MOVES = {b"w": (1, 1), b"s": (-1, -1), b"a": (1, -1), b"d": (-1, 1)}


def drive(l, r):
    left_motor.set(l)
    right_motor.set(r)


def stop():
    drive(0, 0)


def wasd(keys):
    l, r = MOVES.get(keys[:1], (0, 0))
    drive(l * SPEED, r * SPEED)


def angle(deg):
    return 1638 + deg * 6554 // 180


def start_job(i, steps):
    if jobs[i] is None:
        jobs[i] = [steps, 0, time.ticks_ms()]


def update_jobs():
    now = time.ticks_ms()
    for i, job in enumerate(jobs):
        if job is None or time.ticks_diff(now, job[2]) < 0:
            continue
        steps, k, _ = job
        if k == len(steps):
            jobs[i] = None
            continue
        deg, hold_ms = steps[k]
        servos[i].duty_u16(angle(deg))
        job[1] = k + 1
        job[2] = time.ticks_add(now, hold_ms)


def drop_ball():
    start_job(0, ((180, 500), (0, 500)))


def sweep():
    start_job(1, ((90, 500), (0, 500)))


def start_ap():
    ap = network.WLAN(network.AP_IF)
    ap.active(True)
    ap.config(essid="MaggieBot", password="12345678", authmode=network.AUTH_WPA2_PSK)
    return ap


def open_socket():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", 4210))
    sock.setblocking(False)
    return sock


def poll(sock):
    pkt = None
    try:
        while True:
            pkt = sock.recvfrom(8)
    except OSError:
        return pkt


def run():
    start_ap()
    sock = open_socket()
    pwm_a.duty_u16(0)
    pwm_b.duty_u16(0)

    while True:
        pkt = poll(sock)
        if pkt:
            key = pkt[0][:1]
            if key == b"q":
                drop_ball()
            elif key == b"e":
                sweep()
            elif key == b"r":
                escalator.set(ESCALATOR_SPEED)
            elif key == b"f":
                escalator.set(0)
            else:
                wasd(key)
        update_jobs()
        time.sleep_ms(10)


try:
    run()
finally:
    stop()
    escalator.set(0)
    pwm_a.duty_u16(0)
    pwm_b.duty_u16(0)
