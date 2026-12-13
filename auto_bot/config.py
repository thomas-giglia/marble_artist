# config.py - every pin and tunable number for the marble robot lives here.
# Board: Cytron Robo ESP32, MicroPython.

# =====================================================================
# Pins
# =====================================================================
CARRIAGE_PIN = 4        # D4, servo port 1 - rack and pinion (color select)
DROP_PIN = 5            # D5, servo port 2 - marble drop

LEFT_FWD_PIN = 27       # MOTOR 2 (M2B)
LEFT_REV_PIN = 14       # MOTOR 2 (M2A)
RIGHT_FWD_PIN = 12      # MOTOR 1 (M1A)
RIGHT_REV_PIN = 13      # MOTOR 1 (M1B)

# =====================================================================
# Drive motors  (tune with motor_test.py)
# =====================================================================
MOTOR_PWM_FREQ = 20000
LEFT_REVERSED = False   # set True if "left forward" spins that wheel backward
RIGHT_REVERSED = False
MIN_DUTY = 0.12         # lowest duty that still turns the wheels (ramp: both moved at 0.10)
MAX_DUTY = 0.80         # duty at speed 1.0 (caps top speed)
LEFT_TRIM = 1.00        # lower one side a little if the robot curves on 'f'
RIGHT_TRIM = 1.00
DEADBAND = 0.02         # speeds smaller than this count as stopped

# Speeds everywhere else are 0..1 of the usable range:
#   0 = stopped, 0.01 = MIN_DUTY (just moving), 1.0 = MAX_DUTY

# =====================================================================
# Servos
# =====================================================================
SERVO_MIN_US = 500      # pulse width at 0 deg
SERVO_MAX_US = 2500     # pulse width at 180 deg
SERVO_RANGE_DEG = 180

# ---- Carriage (rack and pinion) ----
# Colors in carriage order. Slot n sits at RED_OFFSET_RAD + n * STEP_RAD.
# The names must match the colors your partner sends on robot/loading.
CARRIAGE_SLOTS = ("red", "green", "blue", "black")
# Other names that mean one of the slots above (left side = what might be
# sent on robot/loading, right side = the slot it means).
COLOR_ALIASES = {"white": "black"}
STEP_RAD = 0.55
RED_OFFSET_RAD = 0.120  # fine adjustment of slot 0 (tune in marble_color_select.py)
ADJUST_STEP_RAD = 0.01
CARRIAGE_DIRECTION = 1  # -1 if the rack runs the wrong way
CARRIAGE_STEP_DEG = 1   # smaller = smoother rack motion
CARRIAGE_STEP_MS = 8    # delay per step; bigger = slower
SETTLE_MS = 300         # wait after the carriage stops

# ---- Drop servo ----
DROP_CLOSED_DEG = 180   # resting position (holding the marble)
DROP_OPEN_DEG = 0       # released position
DROP_STEP_DEG = 3       # bigger = faster swing
DROP_STEP_MS = 5
DROP_HOLD_MS = 500      # time held open so the marble falls clear

# =====================================================================
# MQTT  (Wi-Fi name/password and broker address live in secrets.py)
# =====================================================================
CLIENT_ID = "marble-bot"
TOPIC_STATE = "robot/state"      # we PUBLISH the zone we're heading for
TOPIC_TARGET = "robot/target"    # we LISTEN: {"z":"A","d":21,"b":135,"t":-40}
TOPIC_ZONE = "robot/zone"        # we LISTEN: {"A":"red","B":"green","C":"blue"}
TOPIC_DRAW = "robot/draw"        # we LISTEN: drawing instructions (format TBD)
TOPIC_LOADING = "robot/loading"  # we LISTEN: receives color to change slot

# Drawing = dropping marbles into the receptacle, in order, to fill a
# 3x3 grid. robot/draw gives the order as color numbers, e.g.
#   [1,2,3,4,1,2,3,4,1]   or   [[1,2,3],[4,1,2],[3,4,1]]   or   "123412341"
# CHECK the number -> color table with your partner - it is a guess
# (slot order, starting at 1).
DRAW_COLORS = {1: "red", 2: "green", 3: "blue", 4: "black"}
GRID_CELLS = 9                   # 3x3 grid
DRAW_WAIT_S = 30                 # at the drawing zone, wait this long for a robot/draw message
DRAW_DROP_GAP_MS = 1000          # pause after each drop so the marble settles in the grid
MQTT_KEEPALIVE_S = 30
STATE_REPUBLISH_MS = 2000        # re-send our state this often

# Mission order. State strings must match STATE_TO_ZONE in the camera code.
DROP_ZONES = ("A", "B", "C")
DRAW_ZONE = "DRAW"
IDLE_STATE = "IDLE"              # camera publishes nothing for these
DONE_STATE = "DONE"

# =====================================================================
# Navigation  (tune with nav_test.py)
#   d = distance from the robot's drop point to the zone point (cm)
#   t = turn needed to face the zone point (+ = clockwise / right)
# =====================================================================
TURN_SIGN = 1           # -1 if the robot turns AWAY from the target
ARRIVE_CM = 2           # close enough to stop
ARRIVE_CONFIRM = 2      # readings in a row within ARRIVE_CM (while stopped)
NEAR_CM = 8             # inside this: no spinning, just creep fwd/back

# Far away: spin in place if heading is off by more than ALIGN_DEG ...
ALIGN_DEG = 20
KP_SPIN = 0.005         # spin speed per degree of error (was 0.01: overshot)
SPIN_MIN = 0.10
SPIN_MAX = 0.25         # (was 0.40)
# ... otherwise drive forward and steer.
KP_DIST = 0.02          # forward speed per cm of distance
DRIVE_MIN = 0.15
DRIVE_MAX = 0.50
KP_STEER = 0.004        # steering per degree of error (was 0.008: zigzag)

BACKUP_SPEED = 0.4

# Close in
CREEP = 0.10            # slow forward/backward speed
KP_STEER_NEAR = 0.004

TARGET_TIMEOUT_MS = 700 # no fresh camera reading this long -> stop and wait
NAV_TIMEOUT_S = 90      # give up on a zone after this long

# Drawing Config
ROW_ORDER = (1, 0, 2)   # middle, then top, then bottom
DRAW_SPEED = 0.06
TOP_MS = 440
BOTTOM_MS = 930


# =====================================================================
# DRAW zone approach  (nav.go_to_draw)
# The robot goes to DOCK first, then drives straight to DRAW, so it
# always reaches the receptacle from the same direction and lines up.
# =====================================================================
DOCK_ZONE = "DOCK"         # must match the camera code's zone name
DOCK_ARRIVE_CM = 4         # DOCK is just a stop on the way: doesn't need to be exact
DRAW_ARRIVE_CM = 1         # DRAW has to line up with the receptacle: tighter

