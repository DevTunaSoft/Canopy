"""Host listener for the isolated CDX guest first-boot shell.
Binds only to the VirtualBox host-only adapter address. Run with a PTY.
"""
import os
import socket
import sys
import threading

BIND = sys.argv[1] if len(sys.argv) > 1 else "192.168.56.1"
srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.bind((BIND, 4444))
srv.listen(1)
print("LISTENER_READY %s:4444" % BIND, flush=True)
conn, addr = srv.accept()
print("GUEST_CONNECTED %s" % (addr,), flush=True)


def pump_in():
    while True:
        data = os.read(0, 1024)
        if not data:
            break
        conn.sendall(data)


threading.Thread(target=pump_in, daemon=True).start()
while True:
    data = conn.recv(4096)
    if not data:
        break
    os.write(1, data)
print("GUEST_DISCONNECTED", flush=True)
