# nav.py - drive to a zone using the camera's distance/turn readings.
#
# The camera measures from the robot's DROP POINT (21.75 cm in front of the
# ArUco marker), so "arrived" means the drop point is on the zone point.
#
# Far away (d > NEAR_CM):  heading off by > ALIGN_DEG -> spin in place,
#                          otherwise drive forward and steer.
# Close in (d <= NEAR_CM): never spin (spinning swings the drop point in a
#                          big circle); creep forward, or backward if we
#                          overshot and the target is behind us.
#
# The DRAW zone uses go_to_draw(): DOCK first, then DRAW (bottom of this file).
import time
import config as C


def clamp(x, lo, hi):
    return lo if x < lo else hi if x > hi else x


def wrap180(a):
    return (a + 180) % 360 - 180


def command(d, t):
    """Camera reading -> (left, right, mode). + t = target is to the right."""
    t = t * C.TURN_SIGN
    if d > C.NEAR_CM:
        if abs(t) > C.ALIGN_DEG:
            s = clamp(C.KP_SPIN * abs(t), C.SPIN_MIN, C.SPIN_MAX)
            if t < 0:
                s = -s
            return s, -s, "spin"
        fwd = clamp(C.KP_DIST * d, C.DRIVE_MIN, C.DRIVE_MAX)
        steer = C.KP_STEER * t
        return fwd + steer, fwd - steer, "drive"
    if abs(t) <= 90:
        fwd, err, mode = C.CREEP, t, "creep"
    else:
        # target is behind: back up, steering the tail toward it
        fwd, err, mode = -C.CREEP, wrap180(t - 180), "back"
    steer = C.KP_STEER_NEAR * err
    return fwd + steer, fwd - steer, mode


def go_to(net, motors, zone, arrive_cm=None, verbose=True, backup=True):
    """Drive until the camera says we're at `zone` (within arrive_cm,
    default ARRIVE_CM). Returns True if we arrived, False on NAV_TIMEOUT_S.
    backup: if True (default), reverse straight back while the camera sends
    the back-up flag; if False, ignore the flag and drive normally.
    Motors are stopped either way."""
    if arrive_cm is None:
        arrive_cm = C.ARRIVE_CM
    t0 = time.ticks_ms()
    last_seq = net.target_seq
    confirm = 0
    waiting = False
    while True:
        net.poll()
        if time.ticks_diff(time.ticks_ms(), t0) > C.NAV_TIMEOUT_S * 1000:
            motors.stop()
            print("  {}: gave up after {} s".format(zone, C.NAV_TIMEOUT_S))
            return False

        tgt = net.target_for(zone)
        if tgt is None:
            # camera can't see us (or hasn't started on this zone yet)
            motors.stop()
            if not waiting:
                print("  {}: waiting for camera...".format(zone))
                waiting = True
            time.sleep_ms(20)
            continue
        if waiting:
            print("  {}: camera reading OK".format(zone))
            waiting = False

        if net.target_seq == last_seq:   # nothing new since last time
            time.sleep_ms(10)
            continue
        last_seq = net.target_seq
        d, t = tgt["d"], tgt["t"]

        if backup and tgt.get("r"):       # camera says: still backing up
            confirm = 0
            motors.drive(-C.BACKUP_SPEED, -C.BACKUP_SPEED)   # straight back, no steering
            if verbose:
                print("  {}: backing up".format(zone))
            continue

        if d <= arrive_cm:
            motors.stop()
            confirm += 1
            if verbose:
                print("  {}: d={:.0f} t={:+.0f}  at target ({}/{})".format(
                    zone, d, t, confirm, C.ARRIVE_CONFIRM))
            if confirm >= C.ARRIVE_CONFIRM:
                print("  {}: ARRIVED".format(zone))
                return True
            continue
        confirm = 0

        left, right, mode = command(d, t)
        motors.drive(left, right)
        if verbose:
            print("  {}: d={:.0f} t={:+.0f}  {:5s} L={:+.2f} R={:+.2f}".format(
                zone, d, t, mode, left, right))


# =====================================================================
# DRAW zone: go to DOCK first, then DRAW
# =====================================================================
# Driving DOCK -> DRAW in a straight line makes the robot arrive at the
# receptacle pointing the same way every time, so it lines up.
def go_to_draw(net, motors, verbose=True):
    """Drive to DOCK, then to DRAW. Returns True if both were reached."""
    print("  DRAW: going to DOCK first")
    net.set_state(C.DOCK_ZONE)
    if not go_to(net, motors, C.DOCK_ZONE, C.DOCK_ARRIVE_CM, verbose, False):
        return False
    print("  DRAW: now to the receptacle")
    net.set_state(C.DRAW_ZONE)
    # backup=False keeps the straight DOCK -> DRAW alignment.
    # Change to backup=True if you want it to reverse here too.
    return go_to(net, motors, C.DRAW_ZONE, C.DRAW_ARRIVE_CM, verbose, backup=False)