"""Regression test for the race this app used to have: a manual Connect
click while the silent startup auto-detect was still probing real serial
ports used to be silently swallowed by an in-flight guard. This clicks
Connect immediately, without waiting for auto-detect to settle first, and
confirms the click still wins (via the generation-counter fix)."""
import sys
import os
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from tray_app import StatsApp

PORT = "/tmp/ttyHOST"


def main():
    app = StatsApp()
    # Deliberately do NOT wait for the startup auto-connect to finish -
    # this is the exact race that used to lose the click.
    assert app._device_connecting, "expected auto-connect to still be probing at this point"

    app.port_var.set(PORT)
    app._on_connect_clicked()
    print("clicked Connect while auto-detect was still in flight; generation is now", app._connect_generation)
    assert app._connect_generation >= 2, "expected the click to start a new, higher-generation attempt"

    deadline = time.time() + 8
    while time.time() < deadline and app.device is None:
        app.root.update()
        time.sleep(0.05)

    assert app.device is not None, "the manual click's result was lost to the race"
    assert app.device_panel is not None and app.device_panel.is_built
    print("manual click won the race - connected on", app.device.port)

    # Let the (now-stale) auto-detect attempt finish in the background
    # too, and make sure its late result doesn't clobber the real
    # connection once it eventually reports in.
    time.sleep(2.0)
    for _ in range(5):
        app.root.update()
        time.sleep(0.1)
    assert app.device is not None, "a stale auto-connect result incorrectly disconnected the real connection"
    print("stale auto-connect result correctly ignored; still connected")

    app.icon.stop()
    app.root.destroy()
    print("CONNECT RACE REGRESSION TEST PASSED")


if __name__ == "__main__":
    main()
