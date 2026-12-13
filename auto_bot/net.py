# net.py - Wi-Fi + MQTT for the marble robot.
#
#   PUBLISH  robot/state    "A" / "B" / "C" / "DRAW" / "IDLE" / "DONE"
#   LISTEN   robot/target   {"z":"A","d":21,"b":135,"t":-40}   (camera, 5 Hz)
#   LISTEN   robot/zone  {"A":"red","B":"green","C":"black"}
#                           ("white" is treated as "black", see COLOR_ALIASES)
#   LISTEN   robot/draw     drawing instructions (format TBD, stored as-is)
#   LISTEN   robot/loading  load to a slot (red, green, blue and black)
import json
import time
import network
from umqtt.simple import MQTTClient
import config as C
import secrets


def parse_target(text):
    """Camera message -> {"z": str, "d": number, "b": number, "t": number} or None."""
    try:
        data = json.loads(text)
        return {"z": str(data["z"]).upper(), "d": float(data["d"]),
        "b": float(data.get("b", 0)), "t": float(data["t"]),
        "r": int(data.get("r", 0))}
    except Exception:
        return None


def parse_zone(text):
    """Loading message -> {"A": "red", ...} or None.
    Accepts curly quotes too, in case someone types it in a word processor."""
    for q in ("“", "”", "‘", "’"):
        text = text.replace(q, '"')
    try:
        data = json.loads(text)
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    plan = {}
    for k, v in data.items():
        color = str(v).strip().lower()
        plan[str(k).strip().upper()] = C.COLOR_ALIASES.get(color, color)
    return plan


def parse_draw(text):
    """Draw message -> whatever JSON it holds (list, dict, number...).
    If it isn't JSON, the plain text is kept so nothing is lost."""
    for q in ("“", "”", "‘", "’"):
        text = text.replace(q, '"')
    try:
        return json.loads(text)
    except Exception:
        return text.strip()


class Net:
    def __init__(self, on_lost=None):
        """on_lost: called (e.g. to stop the motors) before any blocking reconnect."""
        self.on_lost = on_lost
        self.wlan = network.WLAN(network.STA_IF)
        self.client = None
        self.state = C.IDLE_STATE
        self._state_ms = 0
        self.target = None      # latest camera reading (dict) for any zone
        self.target_ms = 0      # when it arrived
        self.target_seq = 0     # counts readings, so callers can spot new ones
        self.zone = None        # latest loading plan (dict), None until one arrives
        self.draw = None        # latest robot/draw message, None until one arrives
        self.load = None        # Latest load published if in list
        self.exit_load = False  # When to exit loading stage

    # ---------------- connection ----------------
    def _connect_wifi(self, timeout_ms=15000):
        self.wlan.active(True)
        if not self.wlan.isconnected():
            print("Connecting to Wi-Fi '{}'...".format(secrets.SSID))
            try:
                self.wlan.connect(secrets.SSID, secrets.PWD)
            except OSError as e:
                print("  wifi connect error:", e)
            t0 = time.ticks_ms()
            while not self.wlan.isconnected() and time.ticks_diff(time.ticks_ms(), t0) < timeout_ms:
                time.sleep_ms(100)
        if self.wlan.isconnected():
            print("Wi-Fi connected, IP:", self.wlan.ifconfig()[0])
            return True
        print("Wi-Fi failed")
        return False

    def _connect_mqtt(self):
        c = MQTTClient(C.CLIENT_ID, secrets.mqtt_url, port=secrets.port,
                       keepalive=C.MQTT_KEEPALIVE_S)
        c.set_callback(self._on_message)
        c.connect()
        c.subscribe(C.TOPIC_TARGET)
        c.subscribe(C.TOPIC_LOADING)
        c.subscribe(C.TOPIC_ZONE)
        c.subscribe(C.TOPIC_DRAW)
        print("MQTT connected to {}:{} as {}".format(secrets.mqtt_url, secrets.port, C.CLIENT_ID))
        self.client = c
        self._send_state()

    def connect(self):
        """Blocks until Wi-Fi and MQTT are both up."""
        while True:
            if self._connect_wifi():
                try:
                    self._connect_mqtt()
                    return
                except Exception as e:
                    print("MQTT connect failed:", e)
                    print("  Is the broker running and reachable at {}:{}?"
                          .format(secrets.mqtt_url, secrets.port))
            time.sleep(2)

    def _lost(self, reason):
        if self.on_lost:
            self.on_lost()
        print("CONNECTION LOST:", reason, "-> reconnecting")
        try:
            self.client.disconnect()
        except Exception:
            pass
        self.client = None
        self.connect()

    # ---------------- messages ----------------
    def _on_message(self, topic, msg):
        topic = topic.decode()
        text = msg.decode()
        if topic == C.TOPIC_TARGET:
            tgt = parse_target(text)
            if tgt:
                self.target = tgt
                self.target_ms = time.ticks_ms()
                self.target_seq += 1
            else:
                print("Bad target message:", text)
        elif topic == C.TOPIC_LOADING:
            color = text.strip().strip('"').lower()
            if color in C.CARRIAGE_SLOTS:
                self.load = color
            elif color == "done":
                self.exit_load = True
            else:
                print("Unknown color:", color)
        elif topic == C.TOPIC_ZONE:
            plan = parse_zone(text)
            if plan:
                print("ZONE plan received:", plan)
                self.zone = plan
            else:
                print("Bad Zone message (need JSON like "
                      '{"A":"red","B":"green","C":"blue"}):', text)
        elif topic == C.TOPIC_DRAW:
            # Saved for the drawing part (main.py -> draw()), which reads it
            # when the robot reaches the drawing zone.
            self.draw = parse_draw(text)
            print("Draw message received:", self.draw)

    def poll(self):
        """Call often. Handles incoming messages, re-sends our state, and
        reconnects if the link drops."""
        try:
            self.client.check_msg()
            if time.ticks_diff(time.ticks_ms(), self._state_ms) >= C.STATE_REPUBLISH_MS:
                self._send_state()
            if not self.wlan.isconnected():
                raise OSError("Wi-Fi dropped")
        except Exception as e:
            self._lost(e)

    def target_for(self, zone):
        """Latest camera reading for this zone if it is fresh, else None."""
        t = self.target
        if t is None or t["z"] != zone:
            return None
        if time.ticks_diff(time.ticks_ms(), self.target_ms) > C.TARGET_TIMEOUT_MS:
            return None
        return t


    # ---------------- Loading ----------------

    def load_color(self):
        return self.load
    
    def exit(self):
        return self.exit_load

    # ---------------- state ----------------
    def set_state(self, state):
        if state != self.state:
            print("STATE ->", state)
        self.state = state
        self._send_state()

    def _send_state(self):
        # retain=True: if the camera code (re)starts later it still gets our state
        self.client.publish(C.TOPIC_STATE.encode(), self.state.encode(), retain=True)
        self._state_ms = time.ticks_ms()

    def close(self):
        try:
            self.set_state(C.IDLE_STATE)
            self.client.disconnect()
        except Exception:
            pass

