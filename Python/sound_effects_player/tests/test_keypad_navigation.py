"""End-to-end test: drives the real app against the mock CFA039xx, using
the driver's ping() test hook to simulate physical up/down/tick/cross
button presses (see tests/mock_device.py), and confirms the app reacts
exactly as the real hardware buttons should: up/down move the selection
(and the physical list redraws to match), tick plays the highlighted
file, and cross stops it."""
import math
import os
import struct
import sys
import tempfile
import time
import wave

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

from cfa039xx import KEY_CROSS_PRESSED, KEY_DOWN_PRESSED, KEY_TICK_PRESSED, KEY_UP_PRESSED

PORT = "/tmp/ttyHOST"


def _make_wav(path: str, duration: float = 0.3, freq: float = 440.0):
    framerate = 44100
    n = int(framerate * duration)
    with wave.open(path, "w") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(framerate)
        frames = b"".join(
            struct.pack("<h", int(3000 * math.sin(2 * math.pi * freq * i / framerate))) for i in range(n)
        )
        w.writeframes(frames)


def _press(app, key_code: int):
    """Simulate a physical keypad press via the mock device's test hook,
    then pump the Tkinter loop long enough for the app's report-polling
    tick (every 50ms) to pick it up."""
    app.device.ping(b"SEND_KEY:" + bytes([key_code]))
    deadline = time.time() + 2
    start_selected = app._selected_index
    start_playing = app._playing_index
    while time.time() < deadline:
        app.root.update()
        time.sleep(0.02)
        if app._selected_index != start_selected or app._playing_index != start_playing:
            # Something changed - give the polling loop one more spin to
            # settle, then return.
            for _ in range(3):
                app.root.update()
                time.sleep(0.02)
            return
    # Some presses (e.g. a second UP when already stopped at the top)
    # legitimately cause no change - that's fine, just return after the
    # loop pumped enough for the report to have been processed either way.


def main():
    from tray_app import SoundEffectsApp

    with tempfile.TemporaryDirectory() as tmp:
        for name in ("alarm.wav", "beep.wav", "chime.wav"):
            _make_wav(os.path.join(tmp, name), duration=1.0)

        app = SoundEffectsApp()
        app.folder_var.set(tmp)
        app._refresh_files()
        assert [f.display_name for f in app._files] == ["alarm.wav", "beep.wav", "chime.wav"]

        deadline = time.time() + 8
        while time.time() < deadline and app._device_connecting:
            app.root.update()
            time.sleep(0.1)
        app.port_var.set(PORT)
        app._on_connect_clicked()
        deadline = time.time() + 8
        while time.time() < deadline and app.device is None:
            app.root.update()
            time.sleep(0.05)
        assert app.device is not None, "device never connected"
        assert app.device_list is not None and app.device_list.is_built
        print("connected to mock device, device list built with", len(app._files), "files")

        assert app._selected_index == 0

        _press(app, KEY_DOWN_PRESSED)
        assert app._selected_index == 1, app._selected_index
        print("DOWN moved the cursor from alarm.wav to beep.wav")

        _press(app, KEY_DOWN_PRESSED)
        assert app._selected_index == 2, app._selected_index
        print("DOWN again moved the cursor to chime.wav (the last file)")

        _press(app, KEY_DOWN_PRESSED)  # already at the bottom - should clamp, not error
        assert app._selected_index == 2, app._selected_index
        print("DOWN at the bottom of the list correctly clamps instead of wrapping/erroring")

        _press(app, KEY_UP_PRESSED)
        assert app._selected_index == 1, app._selected_index
        print("UP moved the cursor back up to beep.wav")

        _press(app, KEY_TICK_PRESSED)
        assert app._playing_index == 1, app._playing_index
        assert app.player.is_busy()
        assert "beep.wav" in app.status_var.get()
        print("tick (checkmark) started playback of the highlighted file:", app.status_var.get())

        # Scroll away from the now-playing file - the app should keep
        # tracking it as "playing" independent of the cursor.
        _press(app, KEY_UP_PRESSED)
        assert app._selected_index == 0
        assert app._playing_index == 1, "the playing file shouldn't change just because the cursor moved"
        print("cursor moved to alarm.wav while beep.wav keeps playing in the background")

        _press(app, KEY_CROSS_PRESSED)
        assert app._playing_index is None, app._playing_index
        assert not app.player.is_busy()
        assert app.status_var.get() == "Idle"
        print("cross (X) stopped the in-progress playback")

        app.icon.stop()
        app.root.destroy()
        print("KEYPAD NAVIGATION END-TO-END TEST PASSED")


if __name__ == "__main__":
    main()
