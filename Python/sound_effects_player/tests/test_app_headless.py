"""Headless test: drives the real app's Tkinter UI (and a real pystray
tray icon, docked into stalonetray under Xvfb) end-to-end, without a
physical/mock module attached - just the folder scan, listbox, and
Play/Stop buttons."""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import wave
import struct
import math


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


def main():
    from tray_app import SoundEffectsApp

    with tempfile.TemporaryDirectory() as tmp:
        _make_wav(os.path.join(tmp, "boop.wav"))
        _make_wav(os.path.join(tmp, "alarm.wav"))
        with open(os.path.join(tmp, "notes.txt"), "w") as f:
            f.write("not a sound file")

        app = SoundEffectsApp()

        # No device plugged in (mock not used here) - auto-connect should
        # fail silently and leave the app in a clean, usable state.
        deadline = time.time() + 5
        while time.time() < deadline and app._device_connecting:
            app.root.update()
            time.sleep(0.1)
        assert app.device is None
        assert app.device_status_var.get() == "Not connected"
        print("no device attached: auto-connect failed silently as expected")

        app.folder_var.set(tmp)
        app._refresh_files()
        app.root.update()
        assert app.listbox.size() == 2, app.listbox.size()
        names = [app.listbox.get(i) for i in range(app.listbox.size())]
        assert names == ["alarm.wav", "boop.wav"], names
        print("folder scan populated the listbox correctly (sorted, .txt excluded):", names)

        assert app._selected_index == 0
        app._move_selection(1)
        assert app._selected_index == 1
        app._move_selection(1)  # already at the end - should clamp, not raise
        assert app._selected_index == 1
        app._move_selection(-5)  # big jump back past the start - should clamp to 0
        assert app._selected_index == 0
        print("selection moves and clamps at both ends correctly")

        app.show_window()
        app.root.update()
        assert app.root.state() != "withdrawn"
        app.hide_window()
        app.root.update()
        print("show_window()/hide_window() work")

        app._play_selected()
        assert app._playing_index == 0
        assert app.player.is_busy()
        assert "alarm.wav" in app.status_var.get()
        print("Play button starts playback and updates status:", app.status_var.get())

        app._stop_playback()
        assert app._playing_index is None
        assert not app.player.is_busy()
        assert app.status_var.get() == "Idle"
        print("Stop button stops playback and resets status")

        # Let it finish naturally this time, and confirm the playback
        # poll loop notices and clears state without anyone calling Stop.
        app._play_selected()
        deadline = time.time() + 3
        while time.time() < deadline and app._playing_index is not None:
            app.root.update()
            time.sleep(0.05)
        assert app._playing_index is None, "playback poll loop should have cleared this once the sound finished"
        assert app.status_var.get() == "Idle"
        print("natural finish is detected by the poll loop without an explicit Stop")

        app.icon.stop()
        app.root.destroy()
        print("HEADLESS APP TEST PASSED")


if __name__ == "__main__":
    main()
