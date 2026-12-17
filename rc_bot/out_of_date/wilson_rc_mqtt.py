# wilson_rc.py - runs on Wilson's ESP32 (MicroPython).
# Joins tufts_eecs and takes commands over MQTT from wilson_controller.py.
#
# Needs a secrets.py on this board with SSID, PASSWORD and the broker IP.
# Easiest: copy your friend's secrets.py onto Wilson as-is.

import network
import time
from machine import Pin, PWM
from umqtt.simple import MQTTClient

import secrets

SPEED = 100
ESCALATOR_SPEED = 100

# ---- MQTT ----
CLIENT_ID = b"wilson-bot"          # must be different from the marble bot's "marble-bot"
TOPIC_DRIVE = b"wilson/drive"      # payload: w a s d, or x for stop
TOPIC_ACTION = b"wilson/action"    # payload: q e r f
MQTT_PORT = 1883
KEEPALIVE_S = 30
PING_MS = 10000                    # ping the broker this often so it keeps us connected
DRIVE_TIMEOUT_MS = 500             # no drive message this long -> stop the wheels


def broker_address():
    # Accept whatever name your friend's secrets.py uses for the broker IP.
    for name in ("BROKER", "MQTT_BROKER", "BROKER_IP", "MQTT_HOST", "MQTT_SERVER", "BROKER_ADDRESS"):
        if hasattr(secrets, name):
            return getattr(secrets, name)
    raise RuntimeError("secrets.py needs the broker IP, e.g. BROKER = '10.x.x.x'")


# =====================================================================
# Hardware (unchanged from the UDP version)
# =====================================================================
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


left_motor = Motor(12, 13, invert=True)
right_motor = Motor(14, 27, invert=True)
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


def stop_all():
    stop()
    escalator.set(0)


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


# =====================================================================
# Commands from MQTT
# =====================================================================
last_drive_ms = time.ticks_ms()
moving = False


def on_message(topic, msg):
    global last_drive_ms, moving
    key = msg[:1]

    if topic == TOPIC_DRIVE:
        last_drive_ms = time.ticks_ms()
        l, r = MOVES.get(key, (0, 0))
        drive(l * SPEED, r * SPEED)
        moving = (l, r) != (0, 0)

    elif topic == TOPIC_ACTION:
        print("action", key)
        if key == b"q":
            drop_ball()
        elif key == b"e":
            sweep()
        elif key == b"r":
            escalator.set(ESCALATOR_SPEED)
        elif key == b"f":
            escalator.set(0)


# =====================================================================
# Network
# =====================================================================
wlan = network.WLAN(network.STA_IF)


def connect_wifi():
    # Turn off the old "MaggieBot" access point in case it is still saved as on.
    network.WLAN(network.AP_IF).active(False)
    wlan.active(True)
    if wlan.isconnected():
        return
    print("Connecting to", secrets.SSID, end="")
    wlan.connect(secrets.SSID, secrets.PASSWORD)
    start = time.ticks_ms()
    while not wlan.isconnected():
        if time.ticks_diff(time.ticks_ms(), start) > 20000:
            print("\nWi-Fi timed out, retrying")
            wlan.disconnect()
            wlan.connect(secrets.SSID, secrets.PASSWORD)
            start = time.ticks_ms()
        print(".", end="")
        time.sleep_ms(250)
    print("\nConnected! IP Address:", wlan.ifconfig()[0])


def connect_mqtt():
    broker = broker_address()
    print("Connecting to MQTT broker", broker)
    client = MQTTClient(CLIENT_ID, broker, port=MQTT_PORT, keepalive=KEEPALIVE_S)
    client.set_callback(on_message)
    client.connect()
    client.subscribe(TOPIC_DRIVE)
    client.subscribe(TOPIC_ACTION)
    print("MQTT ready, listening on", TOPIC_DRIVE, "and", TOPIC_ACTION)
    return client


# =====================================================================
# Main loop
# =====================================================================
def run():
    global moving
    pwm_a.duty_u16(0)
    pwm_b.duty_u16(0)
    connect_wifi()

    client = None
    last_ping = time.ticks_ms()

    while True:
        now = time.ticks_ms()

        if client is None:
            stop_all()
            moving = False
            try:
                connect_wifi()
                client = connect_mqtt()
                last_ping = time.ticks_ms()
            except OSError as e:
                print("MQTT connect failed:", e, "- retrying in 2 s")
                time.sleep(2)
                continue

        try:
            client.check_msg()
            if time.ticks_diff(now, last_ping) > PING_MS:
                client.ping()
                last_ping = now
        except OSError as e:
            print("MQTT connection lost:", e)
            stop_all()
            try:
                client.disconnect()
            except OSError:
                pass
            client = None
            continue

        # Safety: the controller sends drive commands 10x a second while a key
        # is held. If they stop arriving (laptop asleep, tab closed), stop.
        if moving and time.ticks_diff(now, last_drive_ms) > DRIVE_TIMEOUT_MS:
            print("No drive commands, stopping")
            stop()
            moving = False

        update_jobs()
        time.sleep_ms(10)


try:
    run()
finally:
    stop_all()
    pwm_a.duty_u16(0)
    pwm_b.duty_u16(0)
