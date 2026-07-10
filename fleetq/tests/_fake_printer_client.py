"""Drive the REAL prusa-connect-sdk-printer 0.8.1 client against fleetq.

Proves fleetq speaks the genuine printer<->Connect protocol: register, poll for
token (via the SDK comms loop), stream telemetry, receive a command, download.
"""
import sys
import threading
import time
from urllib.request import urlopen

from prusa.connect.printer import Printer, const

SERVER = sys.argv[1]
SN = "FAKESN123"
FINGERPRINT = "fake-fingerprint-0001"

printer = Printer(const.PrinterType.I3MK3S, SN, FINGERPRINT)
printer.firmware = "6.0.0"
printer.set_connection(SERVER, None)   # server set; token still unknown

got = {"download_url": None, "printed": False}

def on_download(caller):
    kwargs = caller.kwargs or {}
    got["download_url"] = kwargs.get("url")
    print("CLIENT: received START_URL_DOWNLOAD ->", kwargs, flush=True)
    data = urlopen(kwargs["url"], timeout=5).read()
    got["printed"] = data.startswith(b"; fleetq-test")
    print(f"CLIENT: downloaded {len(data)} bytes, valid={got['printed']}", flush=True)
    return dict(source=const.Source.CONNECT)

printer.set_handler(const.Command.START_URL_DOWNLOAD, on_download)

# 1. Register -> enqueues a Register object; the comms loop polls for the token.
code = printer.register()
print("CLIENT: registration code =", code, flush=True)

threading.Thread(target=printer.loop, daemon=True).start()

# The SDK loop does NOT execute command handlers itself — the consumer app
# (here, our fake firmware) must run an accepted command. Mirror PrusaLink.
def command_driver():
    while True:
        try:
            if printer.command.state == const.Event.ACCEPTED:
                printer.command()
        except Exception as exc:  # noqa: BLE001
            print("CLIENT: command error:", exc, flush=True)
        time.sleep(0.2)

threading.Thread(target=command_driver, daemon=True).start()

# 2. Wait until an operator approves us (loop sets printer.token on HTTP 200).
for _ in range(120):
    if printer.token:
        break
    time.sleep(0.5)
assert printer.token, "never received a token"
print("CLIENT: got token =", printer.token[:8] + "...", flush=True)

# 3. Mark ourselves IDLE + ready, then stream telemetry until the server
#    pushes a print command. (In 0.8.1 the telemetry state comes from set_state.)
printer.set_state(const.State.IDLE, const.Source.CONNECT, ready=True)
deadline = time.time() + 20
while time.time() < deadline:
    printer.telemetry()
    if got["download_url"]:
        break
    time.sleep(1)

time.sleep(1.5)
print("RESULT:", "PASS" if got["printed"] else "FAIL", flush=True)
sys.exit(0 if got["printed"] else 1)
