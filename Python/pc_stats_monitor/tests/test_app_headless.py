"""Headless smoke test: builds the real StatsApp (real Tkinter + real
pystray xorg-backend icon under Xvfb), drives a few update cycles, opens
and hides the details window via the same code path the tray menu uses,
and checks the widgets actually reflect live psutil data."""
import sys
import os
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from tray_app import StatsApp


def main():
    app = StatsApp()

    # Let a couple of scheduled update ticks run.
    for _ in range(3):
        app.root.update()
        time.sleep(0.2)

    assert app.cpu_var.get().endswith("%")
    assert "GB" in app.ram_var.get()
    assert len(app._disk_widgets) >= 1, "expected at least one disk row"
    assert app.icon.title and "CPU" in app.icon.title
    print("initial stats rendered:", app.cpu_var.get(), "|", app.ram_var.get())
    print("tray tooltip:", app.icon.title)

    # Simulate the tray menu's "Show Stats" action (normally called from
    # pystray's own thread via root.after(0, ...) - call it directly here
    # since we're already on the Tkinter thread in this test).
    assert str(app.root.state()) in ("withdrawn", "iconic")
    app.show_window()
    app.root.update()
    assert str(app.root.state()) == "normal"
    print("show_window() correctly deiconifies the window")

    app.hide_window()
    app.root.update()
    assert str(app.root.state()) == "withdrawn"
    print("hide_window() correctly withdraws the window")

    # Force another manual refresh (the "Refresh now" tray menu path).
    before = app.cpu_pb["value"]
    app.update_stats()
    app.root.update()
    print("cpu progressbar value after manual refresh:", app.cpu_pb["value"])

    # Per-core rows should match the actual core count.
    import stats as sysstats
    assert len(app._core_widgets) == len(sysstats.get_cpu_per_core())

    app.icon.stop()
    app.root.destroy()
    print("HEADLESS APP TEST PASSED")


if __name__ == "__main__":
    main()
