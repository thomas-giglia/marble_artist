# main.py - autonomous marble robot.
#
# 1. Connect to Wi-Fi + MQTT, publish state IDLE.
# 2. Wait for robot/zone: {"A":"red","B":"green","C":"blue"}
# 3. For each zone A, B, C in order:
#      load that color in the carriage, publish the zone as our state,
#      drive there using robot/target from the camera, drop the marble.
# 4. Drive to DOCK, then straight to DRAW so it lines up with the
#    receptacle, wait for robot/draw, then drop marbles in that order
#    to fill the 3x3 grid (its numbers stand for marble colors).
# 5. Publish DONE, then wait for the next loading message.
#
# Needs on the board: config.py, secrets.py, marble.py, drive.py, net.py, nav.py
import time
import config as C
from marble import Marble
from drive import Motors
from net import Net
import nav


def wait_for_zones(net):
    net.zone = None
    net.set_state(C.IDLE_STATE)
    print("\nWaiting for a dropping plan on '{}'...".format(C.TOPIC_ZONE))
    while net.zone is None:
        net.poll()
        time.sleep_ms(50)
    plan = net.zone
    net.zone = None   # so the next run needs a new message

    for zone in C.DROP_ZONES:
        color = plan.get(zone)
        if color is None:
            print("  WARNING: no color for zone {} - will visit but not drop".format(zone))
        elif not Marble.has(color):
            print("  WARNING: '{}' for zone {} is not in CARRIAGE_SLOTS {} - will visit "
                  "but not drop".format(color, zone, C.CARRIAGE_SLOTS))
    return plan


# ---------------- Drawing ----------------
def draw_color(number):
    """Turn a color number from robot/draw into a carriage color.
    Example: draw_color(2) -> "green" (see DRAW_COLORS in config.py).
    Returns None if the number isn't in the table."""
    try:
        return C.DRAW_COLORS.get(int(number))
    except (ValueError, TypeError):
        return None


def wait_for_draw(net):
    """Wait up to DRAW_WAIT_S for a robot/draw message. Returns it, or None.
    A message that arrived earlier in the run counts too."""
    if net.draw is None:
        print("  Waiting for a draw message on '{}'...".format(C.TOPIC_DRAW))
    t0 = time.ticks_ms()
    while net.draw is None:
        if time.ticks_diff(time.ticks_ms(), t0) > C.DRAW_WAIT_S * 1000:
            print("  No draw message after {} s".format(C.DRAW_WAIT_S))
            return None
        net.poll()
        time.sleep_ms(50)
    msg = net.draw
    net.draw = None   # so the next run needs a new message
    return msg


def draw_numbers(msg):
    """Pull the color numbers out of a robot/draw message, in drop order.
    A 3x3 grid [[top], [middle], [bottom]] is dropped middle row, then top,
    then bottom, and each row right to left (index 2, 1, 0).
    A flat list, a digit string, or a dict holding one of those is assumed
    to already be in drop order and is read as-is."""
    numbers = []
    if isinstance(msg, dict):
        # e.g. {"grid": [...]}: use the first value that holds the numbers
        for value in msg.values():
            if isinstance(value, (list, str, int)):
                return draw_numbers(value)
        return numbers
    if isinstance(msg, list):
        if len(msg) == 3 and all(isinstance(row, list) and len(row) == 3 for row in msg):
            for r in C.ROW_ORDER:
                row = msg[r]
                for c in (2, 1, 0):
                    numbers.append(row[c])
            return numbers
        for item in msg:                      # flat or irregular list
            if isinstance(item, list):
                for cell in item:
                    numbers.append(cell)
            else:
                numbers.append(item)
        return numbers
    # a string or a number: every digit is one marble
    for ch in str(msg):
        if ch.isdigit():
            numbers.append(int(ch))
    return numbers


def turn(net, motors, direction, ms):
    """Spin in place at DRAW_SPEED for ms milliseconds, then stop.
    direction: "l" or "r" (same signs as turn_calibrate.py)."""
    if direction == "l":
        motors.drive(-C.DRAW_SPEED, C.DRAW_SPEED)
    else:
        motors.drive(C.DRAW_SPEED, -C.DRAW_SPEED)
    time.sleep_ms(ms)
    motors.stop()
    time.sleep_ms(300)      # let the robot settle before dropping
    net.poll()              # keep MQTT alive after the turn


def draw(net, motors, marble):
    """Parked at the receptacle facing the middle row. Drops the middle row,
    turns left to the top row, then turns right to the bottom row."""
    msg = wait_for_draw(net)
    if msg is None:
        return
    print("  Draw message:", msg)

    # Turn the numbers into colors. Check them ALL before dropping anything:
    # one wrong marble would shift every later marble into the wrong cell.
    numbers = draw_numbers(msg)
    colors = []
    for n in numbers:
        color = draw_color(n)
        if color is None or not Marble.has(color):
            print("  ERROR: color number {} isn't in DRAW_COLORS {} - not drawing"
                  .format(n, C.DRAW_COLORS))
            return
        colors.append(color)
    if len(colors) != C.GRID_CELLS:
        print("  WARNING: {} marbles in the message, the grid has {} cells".format(
            len(colors), C.GRID_CELLS))
    print("  Drop order:", colors)

    # Drop order is middle row (marbles 1-3), top row (4-6), bottom row (7-9).
    # Turn only when moving to the next row.
    for i in range(len(colors)):
        if i == 3:
            print("  -> turning LEFT to the top row")
            turn(net, motors, "l", C.TOP_MS)
        elif i == 6:
            print("  -> turning RIGHT to the bottom row")
            turn(net, motors, "r", C.BOTTOM_MS)

        print("  Marble {}/{}: {}".format(i + 1, len(colors), colors[i].upper()))
        marble.load(colors[i])
        marble.drop()
        # wait for the marble to settle, keeping MQTT alive meanwhile
        t0 = time.ticks_ms()
        while time.ticks_diff(time.ticks_ms(), t0) < C.DRAW_DROP_GAP_MS:
            net.poll()
            time.sleep_ms(50)
    print("  Drawing done")


def run_mission(net, motors, marble, plan):

    print("\n=== Drawing zone ===")
    net.set_state(C.DRAW_ZONE)
    if nav.go_to(net, motors, C.DRAW_ZONE, C.DRAW_ARRIVE_CM):     # DOCK first, then DRAW
        draw(net, motors, marble)
        
    for zone in C.DROP_ZONES:
        color = plan.get(zone)
        print("\n=== Zone {}: {} ===".format(zone, color))
        if color and Marble.has(color):
            marble.load(color)
        net.set_state(zone)
        arrived = nav.go_to(net, motors, zone)
        if not arrived:
            print("  Didn't reach {} - skipping the drop".format(zone))
        elif color and Marble.has(color):
            marble.drop()


    net.set_state(C.DOCK_ZONE)
    nav.go_to(net, motors, C.DOCK_ZONE, C.DOCK_ARRIVE_CM, False)
    print("\nMission done.")


def main():
    motors = Motors()       # first, so the wheels can't creep
    marble = Marble()
    net = Net(on_lost=motors.stop)
    try:
        net.connect()
        while True:
            while not net.exit():
                net.poll()
                color = net.load_color()
                if color is not None:
                    net.load = None
                    marble.load(color)
                time.sleep_ms(50)
            net.exit_load = False   # reset so the next mission waits for a new "done"
            plan = wait_for_zones(net)
            run_mission(net, motors, plan=plan, marble=marble)
    except KeyboardInterrupt:
        print("Stopped.")
    finally:
        motors.stop()
        motors.off()
        marble.off()
        net.close()


main()


