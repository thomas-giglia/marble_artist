# turn_calibrate.py - find hardcoded turn times for each row.
#
#   l  = spin left, r = spin right: type it, press Enter to start,
#        press Enter again to stop. The time is recorded.
#   Then type a label for that turn (e.g. 1, 2, 3 or A, B, C).
#   p = print summary, u = undo last, s = save to turns.json, q = quit
import time
import json
from drive import Motors
import config as C

TURN_SPEED = getattr(C, "TURN_SPEED", 0.6)   # keep the SAME speed in the real run
SAVE_FILE = "turns.json"


def spin(motors, direction):
    if direction == "l":
        motors.drive(-TURN_SPEED, TURN_SPEED)    # left wheel back, right wheel forward
    else:
        motors.drive(TURN_SPEED, -TURN_SPEED)


def timed_turn(motors, direction):
    input("Press Enter to START turning {}...".format("LEFT" if direction == "l" else "RIGHT"))
    t0 = time.ticks_ms()
    spin(motors, direction)
    input("Turning... press Enter to STOP.")
    motors.stop()
    return time.ticks_diff(time.ticks_ms(), t0)


def summary(results):
    """Average the times per (label, direction)."""
    groups = {}
    for label, d, ms in results:
        groups.setdefault((label, d), []).append(ms)
    print("\n--- Summary ---")
    for key in sorted(groups):
        vals = groups[key]
        avg = sum(vals) // len(vals)
        print("  row {:>3} {}: {} ms  (avg of {}: {})".format(
            key[0], "LEFT " if key[1] == "l" else "RIGHT", avg, len(vals), vals))
    print("\nPaste into config.py:")
    print("TURN_SPEED =", TURN_SPEED)
    print("TURN_MS = {")
    for key in sorted(groups):
        vals = groups[key]
        print('    ("{}", "{}"): {},'.format(key[0], key[1], sum(vals) // len(vals)))
    print("}")


def save(results):
    with open(SAVE_FILE, "w") as f:
        json.dump(results, f)
    print("Saved", len(results), "turns to", SAVE_FILE)


def main():
    motors = Motors()
    results = []   # list of [label, direction, ms]
    print("Turn speed:", TURN_SPEED)
    print("Commands: l, r, p (summary), u (undo), s (save), q (quit)")
    try:
        while True:
            cmd = input("\n> ").strip().lower()
            if cmd in ("l", "r"):
                ms = timed_turn(motors, cmd)
                print("  Turned {} ms".format(ms))
                label = input("  Row label (Enter to skip, 'x' to discard): ").strip()
                if label.lower() == "x":
                    print("  Discarded")
                    continue
                results.append([label or "?", cmd, ms])
                print("  Recorded row {} {} = {} ms".format(label or "?", cmd.upper(), ms))
            elif cmd == "p":
                summary(results)
            elif cmd == "u":
                if results:
                    print("  Removed", results.pop())
            elif cmd == "s":
                save(results)
            elif cmd == "q":
                break
            else:
                print("  Unknown command")
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        motors.stop()
        motors.off()
        if results:
            summary(results)


main()