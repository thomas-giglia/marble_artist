import cv2
import json
import math
import time
import numpy as np
import paho.mqtt.client as mqtt

# ---------- Settings ----------

ROBOT_ID = 42

# Each zone: which marker it uses, and where the objective point is relative
# to that marker, in the marker's own frame ("right" / "down" / "center").
LOADING_OFFSET_CM = 10    # loading zones: 10 cm to the right of the marker
DRAWING_OFFSET_CM = 11    # drawing zone: 10 cm down from the marker
DOCK_OFFSET_CM = 20
PEN_FORWARD_CM = 20    # robot's drawing point: 21.75 cm forward of marker center

ZONES = {
    "A":    {"id": 43, "mode": "right"},    # loading zone A
    "B":    {"id": 27, "mode": "right"},    # loading zone B
    "C":    {"id": 18, "mode": "right"},    # loading zone C
    "DRAW": {"id": 12, "mode": "down"},     # drawing zone
    "DOCK": {"id": 5,  "mode": "above"},    # loading dock (marker itself)
}

ID_TO_ZONE = {z["id"]: name for name, z in ZONES.items()}

# Maps the robot's state message to the zone it is heading for. Keys are
# upper-case. Edit these to match whatever strings your robot actually sends.
# Any state not listed here (e.g. "IDLE") means nothing is published.
STATE_TO_ZONE = {
    "A": "A", "B": "B", "C": "C", "DRAW": "DRAW", "DOCK": "DOCK",
    "LOADING_A": "A", "LOADING_B": "B", "LOADING_C": "C",
    "DRAWING": "DRAW", "DOCKING": "DOCK",
}

BROKER = "localhost"   
PORT = 1883
TOPIC_STATE = "robot/state"    # tracker LISTENS here (robot publishes its state)
TOPIC_TARGET = "robot/target"  # tracker PUBLISHES here (distance + direction)
TOPIC_DRAW = "robot/draw"      # 2D Array of colors published here

CAMERA_INDEX = 0                  # change if your camera is on a different index

# Printed side length of the markers in cm. Required, since the offsets are
# in cm. Only accurate if all markers lie on the same flat plane with the
# camera looking roughly straight down.
MARKER_SIZE_CM = 4.95

SEND_HZ = 10                       # how often to publish

current_state = ""                # latest state received from the robot

BACKUP_CM = 10          # reverse this far at the start of each new leg
BACKUP_TIMEOUT_S = 3    # give up on backing up after this long
BACKUP_AFTER_FIRST = True   # don't back up on the very first leg (IDLE -> A)

prev_zone = None
backing = False
backup_start = None
backup_t0 = 0.0

# ---------- MQTT ----------

def parse_state(raw):
    """Accepts plain text ("A"), a JSON string ("\\"A\\""), or a JSON object
    like {"state":"A"}. Returns an upper-case string."""
    raw = raw.strip()
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            raw = str(data.get("state", data.get("z", "")))
        else:
            raw = str(data)
    except ValueError:
        pass   # not JSON: treat as plain text
    return raw.strip().upper()


def on_connect(client, userdata, flags, reason_code, properties):
    print("MQTT connected:", reason_code)
    client.subscribe(TOPIC_STATE)   # subscribe here so it survives reconnects


def on_message(client, userdata, msg):
    global current_state
    current_state = parse_state(msg.payload.decode(errors="replace"))
    print(f"state -> {current_state!r} (zone: {STATE_TO_ZONE.get(current_state)})")


client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
client.on_connect = on_connect
client.on_message = on_message
client.connect(BROKER, PORT)
client.loop_start()

cam = cv2.VideoCapture(CAMERA_INDEX)

dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
detector = cv2.aruco.ArucoDetector(dictionary, cv2.aruco.DetectorParameters())

# -------- JPEG Declassifier -------

# Reference colors in BGR (OpenCV's channel order), with codes 1-4
REFERENCE = {
    1: ("red",   (0, 0, 255)),
    2: ("green", (0, 255, 0)),
    3: ("blue",  (255, 0, 0)),
    4: ("black", (0, 0, 0)),
}

def classify_pixel(bgr):
    """Return the code ("1".."4") of the reference color closest to this pixel."""
    bgr = np.array(bgr, dtype=int)
    best_code, best_dist = None, float("inf")
    for code, (_, ref) in REFERENCE.items():
        dist = np.linalg.norm(bgr - np.array(ref))
        if dist < best_dist:
            best_code, best_dist = code, dist
    return best_code

def read_grid(path, rows=3, cols=3):
    img = cv2.imread(path)
    if img is None:
        raise FileNotFoundError(f"Could not read image: {path}")

    h, w = img.shape[:2]
    grid = []
    for r in range(rows):
        row = []
        for c in range(cols):
            y = int((2 * r + 1) * h / (2 * rows))
            x = int((2 * c + 1) * w / (2 * cols))
            row.append(classify_pixel(img[y, x]))
        grid.append(row)
    return grid

def json_colors(image_path="goal.jpg", output_path="grid.json", rows=3, cols=3):
    """Write the grid to a JSON file and return the JSON string."""
    grid = read_grid(image_path, rows, cols)
    payload = json.dumps(grid)

    with open(output_path, "w") as f:
        f.write(payload)

    return payload  # the JSON string, ready to publish

payload = json_colors()  # note the parentheses
client.publish(TOPIC_DRAW, payload, retain=True)

# ---------- geometry helpers ----------

def angle_cw(v):
    """Angle of an image-space vector in degrees, 0 = screen up, clockwise positive."""
    return math.degrees(math.atan2(v[0], -v[1])) % 360


def wrap180(a):
    """Wrap an angle to the range [-180, 180)."""
    return (a + 180) % 360 - 180


def unit(v):
    return v / (np.linalg.norm(v) + 1e-9)


def marker_info(pts):
    """Center, unit up/right/down vectors (image space) and pixels-per-cm.

    OpenCV corner order is TL, TR, BR, BL in the marker's own frame.
    """
    pts = pts.astype(float)
    center = pts.mean(axis=0)
    sides = [np.linalg.norm(pts[i] - pts[(i + 1) % 4]) for i in range(4)]
    side = float(np.mean(sides))
    return {
        "center": center,
        "up": unit(pts[0] - pts[3]),      # TL - BL
        "right": unit(pts[1] - pts[0]),   # TR - TL
        "down": unit(pts[3] - pts[0]),    # BL - TL
        "px_per_cm": side / MARKER_SIZE_CM,
        "side": side,
    }


def zone_target(info, mode):
    """Objective point (image space) for a zone, based on its marker."""
    if mode == "right":
        return info["center"] + info["right"] * LOADING_OFFSET_CM * info["px_per_cm"]
    if mode == "down":
        return info["center"] + info["down"] * DRAWING_OFFSET_CM * info["px_per_cm"]
    if mode == "above":
        return info["center"] + info["up"] * DOCK_OFFSET_CM * info["px_per_cm"]
    return info["center"]


def draw_arrow(frame, start, vec, length, color):
    end = (int(start[0] + vec[0] * length), int(start[1] + vec[1] * length))
    cv2.arrowedLine(frame, (int(start[0]), int(start[1])), end, color, 2, tipLength=0.3)


def build_payload(zone, m, backing=False):
    """Compact JSON for the active zone only, e.g.
    {"z":"A","d":21,"b":135,"t":-40}
      z = zone name (A, B, C, DRAW, DOCK)
      d = distance from the robot's pen point to the zone's objective point (cm)
      b = bearing from the objective point to the pen point, relative to the
          zone marker's north (0 = north, 90 = east, clockwise, 0-359)
      t = turn needed for the robot to face the objective
          (+ = clockwise/right, - = counter-clockwise/left, -180..179)
    """
    p = {"z": zone, "d": m["d"], "b": m["b"], "t": m["t"]}
    if backing:
        p["r"] = 1
    return json.dumps(p, separators=(",", ":"))


# ---------- main loop ----------

last_sent = 0.0

while True:
    ret, frame = cam.read()
    if not ret:
        break

    corners, ids, _ = detector.detectMarkers(frame)

    robot = None     # marker info dict
    zones = {}       # zone name -> marker info dict

    if ids is not None:
        for c, marker_id in zip(corners, ids.flatten()):
            marker_id = int(marker_id)
            if marker_id != ROBOT_ID and marker_id not in ID_TO_ZONE:
                continue

            pts = c[0]
            info = marker_info(pts)
            is_robot = marker_id == ROBOT_ID
            color = (0, 0, 255) if is_robot else (0, 255, 0)

            cv2.polylines(frame, [pts.astype(int).reshape(-1, 1, 2)], True, color, 2)
            x, y = pts[0].astype(int)
            label = f"ROBOT {marker_id}" if is_robot else f"{ID_TO_ZONE[marker_id]} ({marker_id})"
            cv2.putText(frame, label, (x, y - 10),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)

            draw_arrow(frame, info["center"], info["up"], info["side"] * 0.9, color)

            if is_robot:
                robot = info
            else:
                zones[ID_TO_ZONE[marker_id]] = info

    # which zone the robot is currently heading for (None if idle/unknown)
    active_zone = STATE_TO_ZONE.get(current_state)

    cv2.putText(frame, f"state: {current_state or '-'}  target: {active_zone or '-'}",
                (10, 60), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 0), 2)

    if robot is not None:
        r_heading = angle_cw(robot["up"])

        # --- back-up phase: starts whenever the target zone changes ---
        if active_zone != prev_zone:
            if active_zone and (prev_zone or not BACKUP_AFTER_FIRST):
                backing = True
                backup_start = robot["center"].copy()
                backup_t0 = time.time()
            else:
                backing = False
            prev_zone = active_zone

        if backing:
            moved_cm = float(np.linalg.norm(robot["center"] - backup_start)) / robot["px_per_cm"]
            if moved_cm >= BACKUP_CM or time.time() - backup_t0 > BACKUP_TIMEOUT_S:
                backing = False

        # robot's drawing point: PEN_FORWARD_CM forward of the marker center
        pen = robot["center"] + robot["up"] * PEN_FORWARD_CM * robot["px_per_cm"]
        cv2.circle(frame, (int(pen[0]), int(pen[1])), 6, (0, 0, 255), -1)
        cv2.line(frame, tuple(robot["center"].astype(int)), tuple(pen.astype(int)),
                 (0, 0, 255), 1)

        measurements = {}   # zone name -> {"d","b","t"}

        for name, info in zones.items():
            target = zone_target(info, ZONES[name]["mode"])
            is_active = name == active_zone

            cv2.circle(frame, (int(target[0]), int(target[1])), 6, (0, 255, 255), -1)
            # active target: thick blue line; the others: thin gray
            cv2.line(frame, tuple(pen.astype(int)), tuple(target.astype(int)),
                     (255, 0, 0) if is_active else (150, 150, 150),
                     3 if is_active else 1)

            # px -> cm using the average scale of the robot and zone markers
            px_per_cm = (robot["px_per_cm"] + info["px_per_cm"]) / 2
            dist_cm = float(np.linalg.norm(target - pen)) / px_per_cm

            # direction from the objective to the pen, relative to the zone marker's north
            bearing = (angle_cw(pen - target) - angle_cw(info["up"])) % 360

            # turn needed for the robot's heading to point at the objective
            turn = wrap180(angle_cw(target - pen) - r_heading)

            measurements[name] = {
                "d": int(round(dist_cm)),
                "b": int(round(bearing)) % 360,
                "t": int(round(turn)),
            }

            mid = (int(pen[0] + target[0]) // 2, int(pen[1] + target[1]) // 2)
            lines = [f"{name} {dist_cm:.1f}cm", f"brg {bearing:.0f} deg",
                     f"turn {turn:+.0f} deg"]
            for i, t in enumerate(lines):
                cv2.putText(frame, t, (mid[0], mid[1] + i * 20),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.55,
                            (255, 0, 0) if is_active else (150, 150, 150), 2)

        # publish only the zone the robot's state is asking about
        now = time.time()
        if active_zone in measurements and now - last_sent >= 1.0 / SEND_HZ:
            client.publish(TOPIC_TARGET, build_payload(active_zone, measurements[active_zone], backing))
            last_sent = now
    else:
        cv2.putText(frame, "Robot (ID 42) not visible", (10, 30),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2)

    cv2.imshow("aruco", frame)
    if cv2.waitKey(1) & 0xFF == ord('q'):
        break

cam.release()
cv2.destroyAllWindows()
client.loop_stop()
client.disconnect()
