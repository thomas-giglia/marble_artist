"""wilson_controller.py - keyboard control page for Wilson, over MQTT.

Runs on your laptop (which must also be on tufts_eecs):

    pip install paho-mqtt
    python wilson_controller.py              # uses BROKER below
    python wilson_controller.py 10.x.x.x     # or pass the broker IP

Then open http://localhost:8000 and drive with the keyboard:
    W A S D   drive          Q  drop ball      E  sweep
    R  escalator on          F  escalator off
    1 2 3 4   send red / green / blue / black to robot/loading
"""

import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import paho.mqtt.client as mqtt

# -------------------------------------------------------------------------
# Settings
# -------------------------------------------------------------------------
BROKER = "10.5.15.99" # 208 same IP as in your friend's secrets.py
MQTT_PORT = 1883
WEB_PORT = 8000

TOPIC_DRIVE = "wilson/drive"
TOPIC_ACTION = "wilson/action"
TOPIC_LOADING = "robot/loading"           # the marble bot's color-slot topic
COLORS = ("red", "green", "blue", "black")  # keys 1-4, same order as CARRIAGE_SLOTS

HEARTBEAT_TIMEOUT_S = 0.4   # browser goes quiet this long -> send stop

if len(sys.argv) > 1:
    BROKER = sys.argv[1]
if BROKER == "PUT_BROKER_IP_HERE":
    sys.exit("Set BROKER at the top of this file, or run: python wilson_controller.py <broker ip>")

# -------------------------------------------------------------------------
# MQTT
# -------------------------------------------------------------------------
try:  # paho-mqtt 2.x
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="wilson-controller")
except AttributeError:  # paho-mqtt 1.x
    client = mqtt.Client(client_id="wilson-controller")


def on_connect(*args):
    print(f"MQTT connected to {BROKER}:{MQTT_PORT}")


def on_disconnect(*args):
    print("MQTT disconnected, retrying...")


client.on_connect = on_connect
client.on_disconnect = on_disconnect
client.reconnect_delay_set(min_delay=1, max_delay=5)
client.connect_async(BROKER, MQTT_PORT, keepalive=30)
client.loop_start()


def publish(topic, payload):
    client.publish(topic, payload, qos=0)


# -------------------------------------------------------------------------
# Drive state + safety stop
# -------------------------------------------------------------------------
lock = threading.Lock()
last_cmd = "x"
last_seen = time.monotonic()


def set_drive(cmd):
    global last_cmd, last_seen
    with lock:
        changed = cmd != last_cmd
        last_cmd = cmd
        last_seen = time.monotonic()
    # Repeat while moving (keeps the robot's watchdog happy), stop only once.
    if cmd != "x" or changed:
        publish(TOPIC_DRIVE, cmd)
    if changed:
        print("drive", cmd)


def watchdog():
    global last_cmd
    while True:
        time.sleep(0.1)
        with lock:
            stale = last_cmd != "x" and time.monotonic() - last_seen > HEARTBEAT_TIMEOUT_S
            if stale:
                last_cmd = "x"
        if stale:
            publish(TOPIC_DRIVE, "x")
            print("drive x (page went quiet)")


threading.Thread(target=watchdog, daemon=True).start()

# -------------------------------------------------------------------------
# Web page
# -------------------------------------------------------------------------
HTML = """<!DOCTYPE html>
<html>
<head>
    <title>Wilson Control</title>
    <style>
        body { font-family: Arial; text-align: center; margin-top: 40px; user-select: none; }
        .status { font-weight: bold; }
        .busy { color: #d9534f; }
        .ready { color: #5cb85c; }
        .row { margin: 6px; }
        button { width: 90px; height: 70px; font-size: 16px; margin: 4px; cursor: pointer;
                 border: 2px solid #888; border-radius: 8px; background: #f4f4f4; }
        button b { display: block; font-size: 24px; }
        button.on { background: #5cb85c; color: white; border-color: #3d8b3d; }
        .spacer { display: inline-block; width: 98px; }
        h2 { margin-top: 30px; }
        .swatch { width: 14px; height: 14px; display: inline-block; border-radius: 3px;
                  vertical-align: middle; margin-right: 4px; border: 1px solid #555; }
        #log { color: #666; margin-top: 20px; min-height: 1.2em; }
    </style>
</head>
<body>
    <h1>Wilson Control</h1>
    <p>Broker: <span id="mqtt" class="status">Checking...</span></p>

    <h2>Drive</h2>
    <div class="row"><span class="spacer"></span><button data-key="w"><b>W</b>Forward</button><span class="spacer"></span></div>
    <div class="row">
        <button data-key="a"><b>A</b>Left</button>
        <button data-key="s"><b>S</b>Back</button>
        <button data-key="d"><b>D</b>Right</button>
    </div>

    <h2>Mechanisms</h2>
    <div class="row">
        <button data-key="q"><b>Q</b>Drop ball</button>
        <button data-key="e"><b>E</b>Sweep</button>
        <button data-key="r"><b>R</b>DC on</button>
        <button data-key="f"><b>F</b>DC off</button>
    </div>

    <h2>Marble color (robot/loading)</h2>
    <div class="row">
        <button data-key="1"><b>1</b><span class="swatch" style="background:red"></span>Red</button>
        <button data-key="2"><b>2</b><span class="swatch" style="background:green"></span>Green</button>
        <button data-key="3"><b>3</b><span class="swatch" style="background:blue"></span>Blue</button>
        <button data-key="4"><b>4</b><span class="swatch" style="background:black"></span>Black</button>
    </div>

    <p id="log"></p>

    <script>
        const DRIVE = ["w", "a", "s", "d"];
        const ACTIONS = ["q", "e", "r", "f"];
        const COLORS = { "1": "red", "2": "green", "3": "blue", "4": "black" };
        let held = [];  // drive keys being held, newest last

        function post(path, body) {
            return fetch(path, { method: "POST", body: body }).catch(() => {});
        }

        function current() {
            return held.length ? held[held.length - 1] : "x";
        }

        function light(key, on) {
            const b = document.querySelector('button[data-key="' + key + '"]');
            if (b) b.classList.toggle("on", on);
        }

        function flash(key) {
            light(key, true);
            setTimeout(() => light(key, false), 200);
        }

        function sendDrive() {
            DRIVE.forEach(k => light(k, k === current()));
            post("/drive", current());
        }

        function press(k) {
            if (DRIVE.includes(k)) {
                if (!held.includes(k)) { held.push(k); sendDrive(); }
            } else if (ACTIONS.includes(k)) {
                flash(k);
                post("/action", k);
                document.getElementById("log").innerText = "Sent " + k.toUpperCase();
            } else if (k in COLORS) {
                flash(k);
                post("/color", COLORS[k]);
                document.getElementById("log").innerText = "Sent " + COLORS[k] + " to robot/loading";
            }
        }

        function release(k) {
            if (held.includes(k)) {
                held = held.filter(h => h !== k);
                sendDrive();
            }
        }

        function releaseAll() {
            held = [];
            sendDrive();
        }

        document.addEventListener("keydown", e => {
            if (e.ctrlKey || e.metaKey || e.altKey) return;
            const k = e.key.toLowerCase();
            if (DRIVE.includes(k)) e.preventDefault();
            if (e.repeat && !DRIVE.includes(k)) return;
            press(k);
        });
        document.addEventListener("keyup", e => release(e.key.toLowerCase()));
        window.addEventListener("blur", releaseAll);
        document.addEventListener("visibilitychange", () => { if (document.hidden) releaseAll(); });

        // Mouse / touch also works
        document.querySelectorAll("button[data-key]").forEach(b => {
            const k = b.dataset.key;
            b.addEventListener("pointerdown", e => { e.preventDefault(); press(k); });
            b.addEventListener("pointerup", () => release(k));
            b.addEventListener("pointerleave", () => release(k));
        });

        // Heartbeat: re-send the drive state 10x a second
        setInterval(sendDrive, 100);

        async function updateStatus() {
            const el = document.getElementById("mqtt");
            try {
                const data = await (await fetch("/status")).json();
                el.innerText = data.mqtt ? "CONNECTED (" + data.broker + ")" : "NOT CONNECTED (" + data.broker + ")";
                el.className = "status " + (data.mqtt ? "ready" : "busy");
            } catch (e) {
                el.innerText = "Controller script not running";
                el.className = "status busy";
            }
        }
        setInterval(updateStatus, 1000);
        updateStatus();
    </script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    def send_body(self, body, ctype):
        data = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/status":
            body = json.dumps({"mqtt": client.is_connected(), "broker": BROKER})
            self.send_body(body, "application/json")
        else:
            self.send_body(HTML, "text/html")

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        value = self.rfile.read(length).decode("utf-8").strip().lower()

        if self.path == "/drive" and value in ("w", "a", "s", "d", "x"):
            set_drive(value)
        elif self.path == "/action" and value in ("q", "e", "r", "f"):
            publish(TOPIC_ACTION, value)
            print("action", value)
        elif self.path == "/color" and value in COLORS:
            publish(TOPIC_LOADING, value)
            print(TOPIC_LOADING, value)
        else:
            self.send_response(400)
            self.end_headers()
            return
        self.send_body('{"status": "ok"}', "application/json")

    def log_message(self, *args):
        pass  # the heartbeat would flood the terminal


if __name__ == "__main__":
    # Only reachable from this laptop, so nobody else on tufts_eecs can drive Wilson.
    server = ThreadingHTTPServer(("127.0.0.1", WEB_PORT), Handler)
    print(f"Open http://localhost:{WEB_PORT}  (Ctrl+C to quit)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        publish(TOPIC_DRIVE, "x")
        time.sleep(0.2)
        client.loop_stop()
        client.disconnect()
        print("Stopped.")
