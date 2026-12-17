"""wilson_controller.py - keyboard control page for Wilson.

Drive and mechanism keys go straight to Wilson over UDP.
Marble colors go to the MQTT broker on robot/loading for the marble bot.

Runs on your laptop (which must also be on tufts_eecs):

    pip install paho-mqtt
    python wilson_controller.py                       # IPs from secrets.py
    python wilson_controller.py <wilson ip>           # override Wilson's IP
    python wilson_controller.py <wilson ip> <broker>  # override both

Put a copy of secrets.py next to this file. The broker IP comes from it, and
Wilson's IP too if you add WILSON_IP = "10.5.x.x". Both can also be changed on
the page while it runs. Then open http://localhost:8000:

    W A S D     drive              E  sweep
    R  escalator on                F  escalator off
    1 2 3 4     add red / green / blue / black to the marble queue
    Backspace   remove the last color from the queue
    Q           drop the whole queue, one marble at a time
    0           send "done" to robot/loading
"""

import importlib.util
import json
import os
import re
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

import paho.mqtt.client as mqtt

# -------------------------------------------------------------------------
# Settings
# -------------------------------------------------------------------------
WILSON_PORT = 4210
MQTT_PORT = 1883
WEB_PORT = 8000

TOPIC_LOADING = "robot/loading"             # the marble bot's color-slot topic
COLORS = ("red", "green", "blue", "black")  # keys 1-4, same order as CARRIAGE_SLOTS

# ---- Tuning ----
HEARTBEAT_TIMEOUT_S = 0.25  # browser goes quiet this long -> send stop
ACTION_COPIES = 3           # Q/E/R/F are sent this many times (Wilson acts once)
COPY_GAP_S = 0.015          # spacing between the copies

# Queue drop sequence, for each marble:
#   send color -> wait REACT_S (marble bot moves its carriage) -> drop
#   -> wait DROP_CLEAR_S (Wilson's drop servo opens and closes) -> next marble
REACT_S = 2.0
DROP_CLEAR_S = 1.0
DROP_WHEN_EMPTY = False     # True: Q with an empty queue still drops one marble


# -------------------------------------------------------------------------
# Default IPs: secrets.py next to this file, then the command line
# -------------------------------------------------------------------------
def load_secrets():
    # Loaded by path, because Python has its own built-in "secrets" module.
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "secrets.py")
    if not os.path.exists(path):
        print("No secrets.py next to this file - set the IPs on the page.")
        return None
    spec = importlib.util.spec_from_file_location("robot_secrets", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def first_attr(mod, names):
    for name in names:
        if mod is not None and getattr(mod, name, None):
            return str(getattr(mod, name))
    return ""


secrets = load_secrets()
BROKER = first_attr(secrets, ("BROKER", "MQTT_BROKER", "BROKER_IP", "MQTT_HOST",
                              "MQTT_SERVER", "BROKER_ADDRESS"))
WILSON_IP = first_attr(secrets, ("WILSON_IP", "ROBOT_IP"))

if len(sys.argv) > 1:
    WILSON_IP = sys.argv[1]
if len(sys.argv) > 2:
    BROKER = sys.argv[2]

HOST_RE = re.compile(r"^[A-Za-z0-9.\-]{1,253}$")

# -------------------------------------------------------------------------
# UDP to Wilson
# -------------------------------------------------------------------------
udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)


def send_wilson(key):
    if not WILSON_IP:
        return
    try:
        udp.sendto(key.encode(), (WILSON_IP, WILSON_PORT))
    except OSError as e:
        print("UDP send failed:", e)


# -------------------------------------------------------------------------
# MQTT (marble colors and "done")
# -------------------------------------------------------------------------
try:  # paho-mqtt 2.x
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="wilson-controller")
except AttributeError:  # paho-mqtt 1.x
    client = mqtt.Client(client_id="wilson-controller")

client.on_connect = lambda *a: print(f"MQTT connected to {BROKER}:{MQTT_PORT}")
client.on_disconnect = lambda *a: print("MQTT disconnected, retrying...")
client.reconnect_delay_set(min_delay=1, max_delay=5)
mqtt_lock = threading.Lock()


def set_broker(host):
    global BROKER
    with mqtt_lock:
        try:
            client.disconnect()
        except Exception:
            pass
        client.loop_stop()
        BROKER = host
        if host:
            print("Connecting to broker", host)
            client.connect_async(host, MQTT_PORT, keepalive=30)
            client.loop_start()


def publish_loading(payload):
    client.publish(TOPIC_LOADING, payload, qos=1)
    print(TOPIC_LOADING, payload)


set_broker(BROKER)

# -------------------------------------------------------------------------
# Drive state + safety stop
# -------------------------------------------------------------------------
lock = threading.Lock()
last_cmd = "x"
last_seen = time.monotonic()
last_seq = 0.0
action_count = 0


def send_copies(msg, copies):
    def worker():
        for i in range(copies):
            send_wilson(msg)
            if i < copies - 1:
                time.sleep(COPY_GAP_S)
    threading.Thread(target=worker, daemon=True).start()


def set_drive(cmd, seq):
    global last_cmd, last_seen, last_seq
    with lock:
        # Browser requests can arrive out of order. Ignore older ones, so a
        # late "w" can never undo the "x" from letting go of the key.
        if seq and seq <= last_seq:
            return
        last_seq = seq
        changed = cmd != last_cmd
        last_cmd = cmd
        last_seen = time.monotonic()
    # Changes go out twice in case one packet is lost. Repeats go out once.
    send_copies(cmd, 2 if changed else 1)
    if changed:
        print("drive", cmd)


def send_action(key):
    global action_count
    with lock:
        action_count = action_count % 99999 + 1
        msg = f"{key}{action_count}"
    send_copies(msg, ACTION_COPIES)


def watchdog():
    global last_cmd
    while True:
        time.sleep(0.1)
        with lock:
            stale = last_cmd != "x" and time.monotonic() - last_seen > HEARTBEAT_TIMEOUT_S
            if stale:
                last_cmd = "x"
        if stale:
            send_wilson("x")
            print("drive x (page went quiet)")


threading.Thread(target=watchdog, daemon=True).start()

# -------------------------------------------------------------------------
# Marble queue
# -------------------------------------------------------------------------
queue_lock = threading.Lock()
queue = []            # colors still waiting
current = None        # color being dropped right now
running = False
message = ""


def set_message(text):
    global message
    message = text
    print(text)


def run_queue():
    global current, running
    done_count = 0
    while True:
        if not client.is_connected():
            with queue_lock:
                if current:
                    queue.insert(0, current)   # put it back, it was never sent
                current, running = None, False
            set_message("Stopped: lost the MQTT broker")
            return
        with queue_lock:
            if not queue:
                current, running = None, False
                break
            current = queue.pop(0)
            color = current
        publish_loading(color)
        time.sleep(REACT_S)
        send_action("q")
        done_count += 1
        set_message(f"Dropped {color} ({done_count})")
        time.sleep(DROP_CLEAR_S)
        with queue_lock:
            current = None
    set_message(f"Queue finished: {done_count} marble(s) dropped")


def start_queue():
    global running
    with queue_lock:
        if running:
            return "Already dropping"
        if not queue:
            if DROP_WHEN_EMPTY:
                send_action("q")
                return "Queue empty - dropped one marble"
            return "Queue is empty - press 1-4 to add colors"
        if not client.is_connected():
            return "Can't start: not connected to the MQTT broker"
        running = True
        n = len(queue)
    threading.Thread(target=run_queue, daemon=True).start()
    return f"Dropping {n} marble(s)..."


def status():
    with queue_lock:
        return {
            "mqtt": client.is_connected(),
            "broker": BROKER,
            "wilson": WILSON_IP,
            "queue": list(queue),
            "current": current,
            "running": running,
            "message": message,
        }


# -------------------------------------------------------------------------
# Web page
# -------------------------------------------------------------------------
HTML = """<!DOCTYPE html>
<html>
<head>
    <title>WilsonBot Control</title>
    <style>
        body { font-family: Arial; text-align: center; margin-top: 30px; user-select: none; }
        .status { font-weight: bold; }
        .busy { color: #d9534f; }
        .ready { color: #5cb85c; }
        .row { margin: 6px; }
        button { width: 90px; height: 70px; font-size: 16px; margin: 4px; cursor: pointer;
                 border: 2px solid #888; border-radius: 8px; background: #f4f4f4; }
        button b { display: block; font-size: 24px; }
        button.on { background: #5cb85c; color: white; border-color: #3d8b3d; }
        button.wide { width: 120px; }
        .spacer { display: inline-block; width: 98px; }
        h2 { margin-top: 24px; }
        .swatch { width: 14px; height: 14px; display: inline-block; border-radius: 3px;
                  vertical-align: middle; margin-right: 4px; border: 1px solid #555; }
        #log { color: #666; margin-top: 10px; min-height: 1.2em; }
        .config { margin: 4px; }
        .config input { font-size: 15px; padding: 5px; width: 150px; user-select: text; }
        .config button { width: auto; height: auto; padding: 6px 12px; font-size: 14px; }
        .config label { display: inline-block; width: 110px; text-align: right; }
        #queue { min-height: 48px; margin: 10px auto; max-width: 700px; display: flex;
                 flex-wrap: wrap; justify-content: center; gap: 6px; }
        .chip { width: 40px; height: 40px; border-radius: 50%; border: 2px solid #555;
                color: white; font-weight: bold; line-height: 40px; font-size: 14px; }
        .chip.current { outline: 4px solid #f0ad4e; animation: pulse 0.8s infinite alternate; }
        @keyframes pulse { from { transform: scale(1); } to { transform: scale(1.15); } }
        #queueEmpty { color: #999; line-height: 48px; }
    </style>
</head>
<body>
    <h1>WilsonBot Control</h1>

    <div class="config">
        <label>WilsonBot IP:</label>
        <input id="wilsonIp" placeholder="10.5.x.x">
        <button onclick="setConfig('wilson')">Set</button>
        <span id="wilsonShown"></span>
    </div>
    <div class="config">
        <label>MQTT broker:</label>
        <input id="brokerIp" placeholder="10.5.x.x">
        <button onclick="setConfig('broker')">Set</button>
        <span id="mqtt" class="status">Checking...</span>
    </div>

    <h2>Drive</h2>
    <div class="row"><span class="spacer"></span><button data-key="w"><b>W</b>Forward</button><span class="spacer"></span></div>
    <div class="row">
        <button data-key="a"><b>A</b>Left</button>
        <button data-key="s"><b>S</b>Back</button>
        <button data-key="d"><b>D</b>Right</button>
    </div>

    <h2>Mechanisms</h2>
    <div class="row">
        <button data-key="e"><b>E</b>Sweep</button>
        <button data-key="r"><b>R</b>DC on</button>
        <button data-key="f"><b>F</b>DC off</button>
    </div>

    <h2>Marble queue</h2>
    <div class="row">
        <button data-key="1"><b>1</b><span class="swatch" style="background:red"></span>Red</button>
        <button data-key="2"><b>2</b><span class="swatch" style="background:green"></span>Green</button>
        <button data-key="3"><b>3</b><span class="swatch" style="background:blue"></span>Blue</button>
        <button data-key="4"><b>4</b><span class="swatch" style="background:black"></span>Black</button>
    </div>
    <div id="queue"></div>
    <div class="row">
        <button class="wide" data-key="backspace"><b>&#9003;</b>Backspace</button>
        <button class="wide" data-key="q"><b>Q</b>Drop queue</button>
        <button class="wide" data-key="clear"><b>&#10005;</b>Clear</button>
        <button class="wide" data-key="0"><b>&#x2713</b>Send done</button>
    </div>

    <p id="log"></p>

    <script>
        const DRIVE = ["w", "a", "s", "d"];
        const ACTIONS = ["e", "r", "f"];
        const COLORS = { "1": "red", "2": "green", "3": "blue", "4": "black" };
        let held = [];  // drive keys being held, newest last

        function post(path, body) {
            return fetch(path, { method: "POST", body: body })
                .then(r => r.ok ? r.json() : null)
                .then(data => { if (data && data.queue) render(data); })
                .catch(() => {});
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
            // timeOrigin + now() always increases, even across page reloads
            fetch("/drive", { method: "POST",
                body: current() + " " + (performance.timeOrigin + performance.now()) }).catch(() => {});
        }

        function press(k) {
            if (DRIVE.includes(k)) {
                if (!held.includes(k)) { held.push(k); sendDrive(); }
                return;
            }
            flash(k);
            if (ACTIONS.includes(k)) post("/action", k);
            else if (k === "q") post("/action", "q");
            else if (k in COLORS) post("/queue", "add " + COLORS[k]);
            else if (k === "backspace") post("/queue", "back");
            else if (k === "clear" || k === "escape") post("/queue", "clear");
            else if (k === "0") post("/loading", "done");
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
            if (e.target.tagName === "INPUT") {
                if (e.key === "Enter") setConfig(e.target.id === "wilsonIp" ? "wilson" : "broker");
                return;  // typing an IP must not drive the robot
            }
            if (e.ctrlKey || e.metaKey || e.altKey) return;
            const k = e.key.toLowerCase();
            if (DRIVE.includes(k) || k === "backspace") e.preventDefault();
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

        function setConfig(which) {
            const input = document.getElementById(which === "wilson" ? "wilsonIp" : "brokerIp");
            post("/config", which + "=" + encodeURIComponent(input.value.trim()));
            input.blur();
        }

        const CHIP_COLORS = { red: "#d9534f", green: "#3c9a3c", blue: "#2a6fdb", black: "#222" };

        function chip(color, label, isCurrent) {
            const d = document.createElement("div");
            d.className = "chip" + (isCurrent ? " current" : "");
            d.style.background = CHIP_COLORS[color] || "#888";
            d.innerText = label;
            d.title = color;
            return d;
        }

        let firstRender = true;
        function render(data) {
            const q = document.getElementById("queue");
            q.innerHTML = "";
            if (data.current) q.appendChild(chip(data.current, "now", true));
            data.queue.forEach((c, i) => q.appendChild(chip(c, i + 1, false)));
            if (!data.current && !data.queue.length) {
                q.innerHTML = '<span id="queueEmpty">Queue empty - press 1-4 to add colors</span>';
            }

            const el = document.getElementById("mqtt");
            el.innerText = data.mqtt ? "CONNECTED" : "NOT CONNECTED";
            el.className = "status " + (data.mqtt ? "ready" : "busy");
            document.getElementById("wilsonShown").innerText = data.wilson ? "" : "(not set - driving is off)";
            document.getElementById("log").innerText = data.message || "";

            // Fill the boxes once, and never while someone is typing in them
            const w = document.getElementById("wilsonIp"), b = document.getElementById("brokerIp");
            if (firstRender || document.activeElement !== w) w.value = data.wilson;
            if (firstRender || document.activeElement !== b) b.value = data.broker;
            firstRender = false;
        }

        // Heartbeat: re-send the drive state 20x a second
        setInterval(sendDrive, 50);

        async function updateStatus() {
            try {
                render(await (await fetch("/status")).json());
            } catch (e) {
                const el = document.getElementById("mqtt");
                el.innerText = "Controller script not running";
                el.className = "status busy";
            }
        }
        setInterval(updateStatus, 300);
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

    def send_status(self):
        self.send_body(json.dumps(status()), "application/json")

    def do_GET(self):
        if self.path == "/status":
            self.send_status()
        else:
            self.send_body(HTML, "text/html")

    def do_POST(self):
        global WILSON_IP
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length).decode("utf-8").strip()
        value = raw.lower()
        parts = value.split()
        key = parts[0] if parts else ""

        if self.path == "/drive" and key in ("w", "a", "s", "d", "x"):
            try:
                seq = float(parts[1]) if len(parts) > 1 else 0.0
            except ValueError:
                seq = 0.0
            set_drive(key, seq)
            self.send_body('{"status": "ok"}', "application/json")
            return

        if self.path == "/action" and key in ("e", "r", "f"):
            send_action(key)
            print("action", key)
        elif self.path == "/action" and key == "q":
            set_message(start_queue())
        elif self.path == "/queue" and key == "add" and len(parts) > 1 and parts[1] in COLORS:
            with queue_lock:
                queue.append(parts[1])
            set_message(f"Added {parts[1]}")
        elif self.path == "/queue" and key == "back":
            with queue_lock:
                removed = queue.pop() if queue else None
            set_message(f"Removed {removed}" if removed else "Nothing to remove")
        elif self.path == "/queue" and key == "clear":
            with queue_lock:
                queue.clear()
            set_message("Queue cleared" + (" (finishing the current marble)" if running else ""))
        elif self.path == "/loading" and value == "done":
            publish_loading("done")
            set_message("Sent done to robot/loading")
        elif self.path == "/config":
            fields = parse_qs(raw)
            for name, vals in fields.items():
                host = vals[0].strip()
                if not HOST_RE.match(host):
                    set_message(f"'{host}' doesn't look like an IP address")
                elif name == "wilson":
                    WILSON_IP = host
                    set_message(f"WilsonBot IP set to {host}")
                elif name == "broker":
                    set_broker(host)
                    set_message(f"Broker set to {host} - connecting...")
        else:
            self.send_response(400)
            self.end_headers()
            return
        self.send_status()

    def log_message(self, *args):
        pass  # the heartbeat would flood the terminal


if __name__ == "__main__":
    print("WilsonBot IP:", WILSON_IP or "(not set)", "| Broker:", BROKER or "(not set)")
    # Only reachable from this laptop, so nobody else on tufts_eecs can drive Wilson.
    server = ThreadingHTTPServer(("127.0.0.1", WEB_PORT), Handler)
    print(f"Open http://localhost:{WEB_PORT}  (Ctrl+C to quit)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        send_wilson("x")
        time.sleep(0.2)
        client.loop_stop()
        client.disconnect()
        print("Stopped.")
