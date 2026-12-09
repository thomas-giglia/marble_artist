# nav_test.py - test the camera link and driving to ONE zone (no marbles).
# Needs config.py, secrets.py, drive.py, net.py, nav.py on the board, and your
# partner's camera code running.
#
#   watch A   -> tells the camera we're heading to A, prints its readings,
#                motors stay OFF. Push the robot around by hand and check:
#                  * d shrinks as the drop point gets closer to the zone
#                  * t > 0 when the zone is to the robot's RIGHT
#   go A      -> actually drives to A and stops. If the robot turns AWAY
#                from the zone, set TURN_SIGN = -1 in config.py.
#   Zones: A, B, C, DRAW (and DOCK if the camera knows it)
#
#   go DRAW    -> goes to DOCK first, then straight to DRAW.
import time
import auto_bot.config as C
from auto_bot.drive import Motors
from net import Net
import nav

HELP = """
Commands
  watch <zone>   print camera readings for 20 s, motors off
  go <zone>      drive to the zone, then stop (go DRAW: via DOCK)
  idle           publish IDLE (camera stops sending)
  h = help   q = quit
(If you sit at the prompt a while, the MQTT link may drop; it reconnects
 by itself on the next command.)
"""
WATCH_S = 20


def watch(net, zone):
    net.set_state(zone)
    print("  Watching {} for {} s (motors off)...".format(zone, WATCH_S))
    t0 = time.ticks_ms()
    last = net.target_seq
    while time.ticks_diff(time.ticks_ms(), t0) < WATCH_S * 1000:
        net.poll()
        if net.target_seq != last:
            last = net.target_seq
            t = net.target
            if t["z"] == zone:
                side = "right" if t["t"] > 0 else "left" if t["t"] < 0 else "ahead"
                print("    d={:5.1f} cm   t={:+4.0f} deg  (zone is to the {})".format(
                    t["d"], t["t"], side))
        time.sleep_ms(20)
    net.set_state(C.IDLE_STATE)


def main():
    motors = Motors()
    net = Net(on_lost=motors.stop)
    try:
        net.connect()
        print(HELP)
        while True:
            words = input("nav> ").strip().upper().split()
            net.poll()   # catch up on messages that arrived while typing
            if not words:
                continue
            cmd = words[0]
            zone = words[1] if len(words) > 1 else None
            if cmd == "Q":
                break
            elif cmd == "H":
                print(HELP)
            elif cmd == "IDLE":
                net.set_state(C.IDLE_STATE)
            elif cmd == "WATCH" and zone:
                watch(net, zone)
            elif cmd == "GO" and zone:
                net.set_state(zone)
                if zone == C.DRAW_ZONE:
                    ok = nav.go_to_draw(net, motors)
                else:
                    ok = nav.go_to(net, motors, zone)
                motors.stop()
                net.set_state(C.IDLE_STATE)
                print("  Result:", "arrived" if ok else "timed out")
            else:
                print("  ?  (h for help)")
    except KeyboardInterrupt:
        pass
    finally:
        motors.stop()
        motors.off()
        net.close()
        print("Stopped.")


main()

