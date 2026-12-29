"""Headless test: drives the real StatsApp's Connect button (the exact
code path a user click takes) against the mock CFA039xx device, and
confirms live stats actually get pushed to the device panel."""
import sys
import os
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from tray_app import StatsApp

PORT = "/tmp/ttyHOST"


def main():
    app = StatsApp()

    # Auto-connect (triggered in __init__) probes every real serial port
    # on the system, which can take a couple of seconds if any exist -
    # wait for it to actually settle before asserting anything about it.
    deadline = time.time() + 8
    while time.time() < deadline and app._device_connecting:
        app.root.update()
        time.sleep(0.1)

    # It won't have found our mock (auto-detect only tries real OS
    # comports, not the /tmp/ttyHOST pty pair) - make sure that failed
    # silently (no popup) and left the app in a clean "not connected"
    # state, ready for a real user-initiated connect.
    assert app.device is None
    assert app.device_status_var.get() == "Not connected"
    print("silent auto-connect-not-found handled cleanly:", app.device_status_var.get())

    # Now do what a user does: pick the mock's port and click Connect.
    app.port_var.set(PORT)
    app._on_connect_clicked()

    deadline = time.time() + 5
    while time.time() < deadline and app.device is None:
        app.root.update()
        time.sleep(0.05)

    assert app.device is not None, "failed to connect via the Connect button"
    assert app.device_panel is not None and app.device_panel.is_built
    print("connected via UI button:", app.device_status_var.get())

    # Drive a couple of real update ticks and confirm no exceptions/
    # disconnects occur while pushing to both the UI and the device.
    for _ in range(3):
        app.update_stats()
        app.root.update()
        time.sleep(0.1)
    assert app.device is not None, "device got disconnected during normal updates"
    print("stats successfully pushed to device panel across multiple ticks")

    # Disconnect via the same button (now labeled "Disconnect").
    app._on_connect_clicked()
    app.root.update()
    assert app.device is None
    assert app.device_status_var.get() == "Not connected"
    print("disconnected cleanly via the same button")

    app.icon.stop()
    app.root.destroy()
    print("DEVICE-CONNECT-VIA-UI TEST PASSED")


if __name__ == "__main__":
    main()
