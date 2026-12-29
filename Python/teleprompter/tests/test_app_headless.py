"""Headless smoke test of the Tkinter app against the mock device, run
under Xvfb. Exercises: connecting, loading a script, windowing/highlight
math, playback ticking, keypad-driven play/pause via a simulated report,
and font-size/word-count changes triggering a clean re-layout."""
import time
import tkinter as tk

import sys, os; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."));
from teleprompter_app import TeleprompterApp, tokenize

SCRIPT = " ".join([f"word{i:02d}" for i in range(40)])


def main():
    root = tk.Tk()
    app = TeleprompterApp(root)

    app.script_text.delete("1.0", "end")
    app.script_text.insert("1.0", SCRIPT)

    app.port_var.set("/tmp/ttyHOST")
    app._on_connect_clicked()

    deadline = time.time() + 5
    while time.time() < deadline and not (app.device and app.device.is_connected()):
        root.update()
        time.sleep(0.05)
    assert app.device and app.device.is_connected(), "failed to connect to mock device"
    print("connected:", app.status_var.get())

    app.play()
    assert app.playing
    for _ in range(6):
        root.update()
        time.sleep(0.05)

    # Let the playback timer fire a few real ticks.
    t_end = time.time() + 1.5
    while time.time() < t_end:
        root.update()
        time.sleep(0.02)
    idx_after = app.engine.current_index
    print("current word index after ~1.5s of play:", idx_after, "word:", app.engine.words[idx_after])
    assert idx_after > 0, "engine did not advance during playback"

    words, hi, ws = app.engine.window()
    print("window:", words, "highlight_slot:", hi, "window_start:", ws)
    assert 0 <= hi < len(words)
    assert words[hi] == app.engine.words[app.engine.current_index]

    # Exercise keypad-driven control: pause via TICK, then step via LEFT/RIGHT.
    app.pause()
    assert not app.playing
    before = app.engine.current_index
    app.step(-1)
    assert app.engine.current_index == before - 1
    app.step(1)
    assert app.engine.current_index == before

    # Change word count + font size live, make sure device re-layout doesn't error.
    app.word_count_var.set(6)
    app.font_size_var.set(40)
    app._on_layout_setting_changed()
    for _ in range(4):
        root.update()
        time.sleep(0.05)
    words2, hi2, ws2 = app.engine.window()
    print("after word-count/font change, window size:", len(words2))
    assert len(words2) <= 6

    # Stop should reset to the beginning.
    app.stop()
    assert app.engine.current_index == 0

    # Send a synthetic TICK keypress through the real device path and make
    # sure the app's report-poll loop picks it up as Play.
    app.device.ping(b"SEND_TICK")
    t_end = time.time() + 2
    while time.time() < t_end and not app.playing:
        root.update()
        time.sleep(0.05)
    assert app.playing, "app did not start playing after simulated device TICK keypress"
    print("device TICK keypress correctly triggered Play via report packet")

    app.on_close()
    print("HEADLESS APP TEST PASSED")


if __name__ == "__main__":
    main()
