# wilson_rc.py - runs on Wilson's ESP32 (MicroPython). This is the brain:
#   - drives the motors, servos and escalator
#   - keeps the marble queue and runs the drop sequence
#   - talks to the MQTT broker (colors and "done" on robot/loading)
# The laptop (wilson_controller.py) only sends key presses over UDP and
# shows the status Wilson sends back.
#
# secrets.py on this board needs SSID, PASSWORD and the broker IP
# (BROKER = "10.5.x.x"). The broker can also be changed from the web page.

import json
import network
import socket
import time
from machine import Pin, PWM

import secrets

try:
    from umqtt.simple import MQTTClient
except ImportError:
    MQTTClient = None
    print("umqtt.simple not found - install it with mip to send colors")

# ---- Driving ----
SPEED = 100              # forward / back (0-100)
TURN_SPEED = 70          # spinning with A / D - lower = easier to aim
ESCALATOR_SPEED = 100
MIN_MOVE_MS = 80         # a tap always moves at least this long (0 = off)
DRIVE_TIMEOUT_MS = 300   # no drive packet this long -> stop the wheels
DEBUG_GAPS_MS = 150      # print a warning if packets arrive this late (0 = off)

# ---- Marble queue ----
# For each marble: send color -> wait REACT_MS (marble bot moves its carriage)
# -> drop -> wait DROP_CLEAR_MS (drop servo opens and closes) -> next marble
REACT_MS = 2000
DROP_CLEAR_MS = 1000
SEND_DONE_AFTER_QUEUE = True   # send "done" when the queue finishes
DROP_WHEN_EMPTY = False        # True: Q with an empty queue still drops one marble
COLORS = ("red", "green", "blue", "black")   # keys 1-4
MAX_QUEUE = 40

# ---- Network ----
UDP_PORT = 4210
CLIENT_ID = b"wilson-bot"
TOPIC_LOADING = b"robot/loading"
MQTT_PORT = 1883
MQTT_TIMEOUT_S = 2       # give up on a broker connect after this long
MQTT_RETRY_MS = 10000    # retry a lost broker this often (only while idle)
MQTT_PING_MS = 10000


def broker_from_secrets():
    for name in ("BROKER", "MQTT_BROKER", "BROKER_IP", "MQTT_HOST", "MQTT_SERVER", "BROKER_ADDRESS"):
        if getattr(secrets, name, None):
            return str(getattr(secrets, name))
    return ""


# =====================================================================
# Hardware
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


def stop_all():
    drive(0, 0)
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
# Status message shown on the web page
# =====================================================================
message = ""


def set_message(text):
    global message
    message = text
    print(text)


# =====================================================================
# Driving
# =====================================================================
last_drive_ms = time.ticks_ms()
moving = False
current_move = b"x"
started_ms = 0
pending_stop = False


def apply_drive(key):
    global current_move, moving
    l, r = MOVES.get(key, (0, 0))
    speed = SPEED if key in (b"w", b"s") else TURN_SPEED
    drive(l * speed, r * speed)
    current_move = key if key in MOVES else b"x"
    moving = current_move != b"x"


def set_drive(key):
    global last_drive_ms, started_ms, pending_stop
    now = time.ticks_ms()
    if DEBUG_GAPS_MS and moving:
        gap = time.ticks_diff(now, last_drive_ms)
        if gap > DEBUG_GAPS_MS:
            print("late packet:", gap, "ms")
    last_drive_ms = now

    if key not in MOVES:
        # Stop - but let a quick tap finish its minimum nudge first.
        if moving and time.ticks_diff(now, started_ms) < MIN_MOVE_MS:
            pending_stop = True
            return
        pending_stop = False
        apply_drive(b"x")
    else:
        pending_stop = False
        if key != current_move:
            started_ms = now
        apply_drive(key)


def update_drive(now):
    global pending_stop
    if pending_stop and time.ticks_diff(now, started_ms) >= MIN_MOVE_MS:
        pending_stop = False
        apply_drive(b"x")
    # Safety: the laptop sends drive packets 20x a second. If they stop, stop.
    if moving and time.ticks_diff(now, last_drive_ms) > DRIVE_TIMEOUT_MS:
        print("No drive packets, stopping")
        pending_stop = False
        apply_drive(b"x")


# =====================================================================
# MQTT
# =====================================================================
broker = broker_from_secrets()
mqtt = None
mqtt_next_try = 0
mqtt_last_ping = 0


def mqtt_drop():
    global mqtt
    if mqtt is not None:
        try:
            mqtt.disconnect()
        except OSError:
            pass
    mqtt = None


def mqtt_connect():
    """Blocks for up to MQTT_TIMEOUT_S, so the wheels are stopped first."""
    global mqtt, mqtt_last_ping
    mqtt_drop()
    if not broker or MQTTClient is None:
        return False
    apply_drive(b"x")
    try:
        client = MQTTClient(CLIENT_ID, broker, port=MQTT_PORT, keepalive=30)
        try:
            client.connect(timeout=MQTT_TIMEOUT_S)
        except TypeError:   # older umqtt without a timeout option
            client.connect()
        mqtt = client
        mqtt_last_ping = time.ticks_ms()
        set_message("MQTT connected to " + broker)
        return True
    except OSError as e:
        set_message("Can't reach MQTT broker " + broker + " (" + str(e) + ")")
        return False


def mqtt_publish(payload):
    if mqtt is None and not mqtt_connect():
        return False
    try:
        mqtt.publish(TOPIC_LOADING, payload)
        print("robot/loading", payload)
        return True
    except OSError:
        mqtt_drop()
        return False


def update_mqtt(now):
    global mqtt_next_try, mqtt_last_ping
    if mqtt is not None:
        try:
            mqtt.check_msg()
            if time.ticks_diff(now, mqtt_last_ping) > MQTT_PING_MS:
                mqtt.ping()
                mqtt_last_ping = now
        except OSError:
            set_message("Lost the MQTT broker")
            mqtt_drop()
            mqtt_next_try = time.ticks_add(now, MQTT_RETRY_MS)
    elif broker and not moving and not running and time.ticks_diff(now, mqtt_next_try) >= 0:
        # Only retry while idle, since a connect attempt pauses everything.
        mqtt_next_try = time.ticks_add(now, MQTT_RETRY_MS)
        mqtt_connect()


def set_broker(host):
    global broker, mqtt_next_try
    broker = host
    mqtt_drop()
    if not mqtt_connect():
        mqtt_next_try = time.ticks_add(time.ticks_ms(), MQTT_RETRY_MS)


# =====================================================================
# Marble queue
# =====================================================================
queue = []            # colors waiting
current = None        # color being dropped now
running = False
cancelled = False     # Clear was pressed during a run
phase = None          # "react" (waiting for marble bot) or "clear" (servo moving)
phase_until = 0
dropped = 0


def start_queue():
    global running, cancelled, dropped
    if running:
        set_message("Already dropping")
        return
    if not queue:
        if DROP_WHEN_EMPTY:
            drop_ball()
            set_message("Queue empty - dropped one marble")
        else:
            set_message("Queue is empty - press 1-4 to add colors")
        return
    if mqtt is None and not mqtt_connect():
        set_message("Can't start: not connected to the MQTT broker")
        return
    running, cancelled, dropped = True, False, 0
    set_message("Dropping " + str(len(queue)) + " marble(s)...")
    next_marble()


def next_marble():
    global current, running, phase, phase_until
    if not queue:
        finish_queue()
        return
    current = queue.pop(0)
    if not mqtt_publish(current):
        queue.insert(0, current)   # never sent, so keep it for next time
        current, running = None, False
        set_message("Stopped: lost the MQTT broker")
        return
    phase = "react"
    phase_until = time.ticks_add(time.ticks_ms(), REACT_MS)


def finish_queue():
    global running, current, cancelled
    running, current = False, None
    if cancelled:
        set_message("Queue cleared: " + str(dropped) + " marble(s) dropped, done not sent")
    elif SEND_DONE_AFTER_QUEUE:
        sent = mqtt_publish(b"done")
        set_message("Queue finished: " + str(dropped) + " marble(s) dropped"
                    + (", sent done" if sent else ", could NOT send done"))
    else:
        set_message("Queue finished: " + str(dropped) + " marble(s) dropped")
    cancelled = False


def update_queue(now):
    global phase, phase_until, dropped, current
    if not running or time.ticks_diff(now, phase_until) < 0:
        return
    if phase == "react":
        if jobs[0] is not None:
            return   # drop servo still moving from the last marble - wait for it
        drop_ball()
        dropped += 1
        set_message("Dropped " + current + " (" + str(dropped) + ")")
        phase = "clear"
        phase_until = time.ticks_add(now, DROP_CLEAR_MS)
    else:
        current = None
        next_marble()


# =====================================================================
# Commands from the laptop
#   drive:    one letter, w a s d or x, sent 20x a second
#   commands: letter + id number (+ ":" + argument), sent 3 times,
#             e.g. b"q12", b"27", b"B30:10.5.14.208". Each id runs once.
#   status:   b"?" -> Wilson replies with JSON
# =====================================================================
recent_ids = []


def status_json():
    return json.dumps({
        "queue": queue,
        "current": current,
        "running": running,
        "mqtt": mqtt is not None,
        "broker": broker,
        "message": message,
    })


def handle(data, addr, sock):
    global cancelled
    if data == b"?":
        try:
            sock.sendto(status_json().encode(), addr)
        except OSError:
            pass
        return
    if len(data) == 1 and data in b"wasdx":
        set_drive(data)
        return

    # Commands come 3 times in case one is lost. Run each id only once.
    if data in recent_ids:
        return
    recent_ids.append(data)
    if len(recent_ids) > 20:
        recent_ids.pop(0)

    key = data[:1]
    arg = data.split(b":", 1)[1].decode() if b":" in data else ""

    if key == b"e":
        sweep()
    elif key == b"r":
        escalator.set(ESCALATOR_SPEED)
    elif key == b"f":
        escalator.set(0)
    elif key == b"q":
        start_queue()
    elif key in (b"1", b"2", b"3", b"4"):
        color = COLORS[int(key) - 1]
        if len(queue) < MAX_QUEUE:
            queue.append(color)
            cancelled = False   # adding after a Clear means keep going
            set_message("Added " + color)
    elif key == b"b":
        set_message("Removed " + queue.pop() if queue else "Nothing to remove")
    elif key == b"c":
        queue.clear()
        if running:
            cancelled = True
        set_message("Queue cleared" + (" (finishing the current marble)" if running else ""))
    elif key == b"0":
        set_message("Sent done" if mqtt_publish(b"done") else "Could NOT send done (no broker)")
    elif key == b"B" and arg:
        set_message("Connecting to broker " + arg + "...")
        set_broker(arg)


# =====================================================================
# Network
# =====================================================================
wlan = network.WLAN(network.STA_IF)


def connect_wifi():
    network.WLAN(network.AP_IF).active(False)   # turn off the old MaggieBot AP
    wlan.active(True)
    # Wi-Fi power saving makes packets arrive late and in bunches.
    try:
        wlan.config(pm=wlan.PM_NONE)
    except (AttributeError, ValueError):
        print("Can't turn off Wi-Fi power save - update MicroPython to 1.20+")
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
    print("\n*** Wilson IP:", wlan.ifconfig()[0], "***")


def open_socket():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", UDP_PORT))
    sock.setblocking(False)
    return sock


def read_packets(sock):
    """Every packet waiting, oldest first."""
    packets = []
    try:
        while True:
            data, addr = sock.recvfrom(64)
            packets.append((data.strip(), addr))
    except OSError:
        return packets


# =====================================================================
# Main loop
# =====================================================================
def run():
    pwm_a.duty_u16(0)
    pwm_b.duty_u16(0)
    connect_wifi()
    sock = open_socket()
    print("Listening for commands on UDP port", UDP_PORT)
    if broker:
        mqtt_connect()
    else:
        set_message("No broker IP in secrets.py - set one on the page")

    while True:
        if not wlan.isconnected():
            print("Wi-Fi lost")
            stop_all()
            apply_drive(b"x")
            mqtt_drop()
            connect_wifi()

        for data, addr in read_packets(sock):
            handle(data, addr, sock)

        now = time.ticks_ms()
        update_drive(now)
        update_jobs()
        update_queue(now)
        update_mqtt(now)
        time.sleep_ms(10)


try:
    run()
finally:
    stop_all()
    pwm_a.duty_u16(0)
    pwm_b.duty_u16(0)
