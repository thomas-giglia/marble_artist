# marble_color_select.py - manual test of the marble servos (no Wi-Fi).
# Needs config.py and marble.py on the board. Run from Thonny, then type
# commands in the Shell.
#
# LOAD: carriage moves to the color, no drop.
# DROP: drop servo 180 -> 0 -> 180. If you pick a color that isn't
#       loaded, it loads it first.
# + / -: fine-tune RED_OFFSET_RAD, then copy the value into config.py.

import auto_bot.config as C
from auto_bot.marble import Marble
from auto_bot.drive import Motors

# Shortcuts: first letter (k = black) and slot numbers 1-4
ALIASES = {"r": "red", "g": "green", "b": "blue", "k": "black"}
ALIASES.update(C.COLOR_ALIASES)
for i, name in enumerate(C.CARRIAGE_SLOTS):
    ALIASES[str(i + 1)] = name


def parse_color(text):
    text = text.strip().lower()
    color = text if text in C.CARRIAGE_SLOTS else ALIASES.get(text)
    return color if Marble.has(color) else None


def ask_color(prompt, default=None):
    """Ask for a color. Enter picks the default (if given). Returns None to cancel."""
    while True:
        text = input(prompt).strip().lower()
        if text == "" and default:
            return default
        if text in ("c", "cancel"):
            return None
        color = parse_color(text)
        if color:
            return color
        print("  Didn't recognize '{}'. Colors: {} (or 1-{}), c to cancel."
              .format(text, ", ".join(C.CARRIAGE_SLOTS), len(C.CARRIAGE_SLOTS)))


def print_help():
    print("\nMarble servo test")
    print("  l = LOAD  - move the carriage to a color (no drop)")
    print("  d = DROP  - drop a marble (asks which color; Enter = the one loaded)")
    print("  + / - = nudge the first slot's position by {} rad".format(C.ADJUST_STEP_RAD))
    print("  h = help   q = quit (releases the servos)")
    print("  Colors: " + "  ".join("{}={}".format(i + 1, n) for i, n in enumerate(C.CARRIAGE_SLOTS)))
    print("  Shortcut: type 'l g' or 'd b' to do it in one line\n")


def main():
    motors = Motors()     # holds the wheels still
    m = Marble()

    print_help()
    print("  RED_OFFSET_RAD = {:.3f}".format(m.offset))

    try:
        while True:
            words = input("[{} loaded] Load or drop? (l/d) ".format(m.current.upper())).strip().lower().split()
            if not words:
                continue
            cmd = words[0]
            inline = parse_color(words[1]) if len(words) > 1 else None

            if cmd in ("q", "quit", "exit"):
                break
            elif cmd in ("h", "help", "?"):
                print_help()
            elif all(c == "+" for c in cmd):
                m.adjust(C.ADJUST_STEP_RAD * len(cmd))
            elif all(c == "-" for c in cmd):
                m.adjust(-C.ADJUST_STEP_RAD * len(cmd))
            elif cmd in ("l", "load"):
                color = inline or ask_color("  Load which color? ")
                if color:
                    m.load(color)
            elif cmd in ("d", "drop"):
                color = inline or ask_color(
                    "  Drop which color? [Enter = {}] ".format(m.current.upper()), m.current)
                if color:
                    if color != m.current:
                        m.load(color)
                    m.drop()
            else:
                print("  Didn't recognize '{}'. Type l, d, +, -, h or q.".format(cmd))
    except KeyboardInterrupt:
        pass   # Thonny's Stop button
    finally:
        m.off()
        motors.off()
        print("Servos released. Bye.")
        print("Final RED_OFFSET_RAD = {:.3f}  <- put this in config.py".format(m.offset))


main()

