import socket
import time
import ctypes

BOT = ("192.168.4.1", 4210)
sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)


def down(c):
    return ctypes.windll.user32.GetAsyncKeyState(ord(c.upper())) & 0x8000


last = None
was_down = set()
try:
    while True:
        cmd = next((c for c in "wsad" if down(c)), ":")
        sock.sendto(cmd.encode(), BOT)
        if cmd != last:
            print(cmd)
            last = cmd
        for c in "qerf":
            if down(c):
                if c not in was_down:
                    sock.sendto(c.encode(), BOT)
                    print(c)
                    was_down.add(c)
            else:
                was_down.discard(c)
        time.sleep(0.05)
finally:
    sock.sendto(b"x", BOT)
    print("x")
