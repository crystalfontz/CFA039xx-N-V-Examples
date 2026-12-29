#!/usr/bin/env python3
"""
teleprompter_app.py

A desktop teleprompter for the Crystalfontz CFA039xx-N-VDNT display module.

- Paste/type a script into the text box.
- Press "Play" (or the green checkmark / TICK button on the module itself)
  to start scrolling the script, word by word, with the current word
  highlighted - both in the on-screen preview and on the physical display.
- Adjust font size and how many words are shown at once, live.
- The module's other keys double as a remote control while connected:
      TICK (center check)  -> Play / Pause
      CROSS (X)            -> Stop & rewind to the start
      LEFT / RIGHT         -> step one word back/forward while paused
      UP / DOWN            -> speed up / slow down (words per minute)

Requires: Python 3.8+, pyserial (`pip install pyserial`), tkinter
(included with most Python installs; on Debian/Ubuntu: `sudo apt install
python3-tk`).

Run with:  python teleprompter_app.py
"""

from __future__ import annotations

import queue
import re
import threading
import tkinter as tk
import tkinter.font as tkfont
from tkinter import colorchooser, messagebox, ttk
from typing import List, Optional, Tuple

from cfa039xx import (
    CFA039xx,
    CFA039xxError,
    CFA039xxTimeout,
    COLOR_BLACK,
    COLOR_GRAY,
    COLOR_WHITE,
    COLOR_YELLOW,
    DISPLAY_HEIGHT,
    DISPLAY_WIDTH,
    KEY_CROSS_PRESSED,
    KEY_DOWN_PRESSED,
    KEY_LEFT_PRESSED,
    KEY_RIGHT_PRESSED,
    KEY_TICK_PRESSED,
    KEY_UP_PRESSED,
    REPORT_TYPE_KEYPAD,
    rgb_to_565,
)

MARGIN_X = 6
DEFAULT_FONT_SIZE = 28
MIN_FONT_SIZE = 12
MAX_FONT_SIZE = 72
DEFAULT_WORD_COUNT = 10
MIN_WORD_COUNT = 3
MAX_WORD_COUNT = 20
DEFAULT_WPM = 170
MIN_WPM = 40
MAX_WPM = 500


# --------------------------------------------------------------------------
# Script tokenizing / windowing logic (shared by preview and hardware
# renderers so both always show exactly the same thing).
# --------------------------------------------------------------------------

def tokenize(script: str) -> List[str]:
    return [w for w in re.split(r"\s+", script.strip()) if w]


def word_delay_ms(word: str, base_ms: float) -> float:
    """Small, natural-feeling pacing adjustment: pause a little longer
    after punctuation and for longer words."""
    delay = base_ms
    if word.endswith((".", "!", "?")):
        delay += base_ms * 0.6
    elif word.endswith((",", ";", ":")):
        delay += base_ms * 0.3
    delay += max(0, len(word) - 5) * 10
    return delay


class TeleprompterEngine:
    """Tracks the script, the current word, and the sliding window of
    words that should be visible at once."""

    def __init__(self):
        self.words: List[str] = []
        self.current_index: int = 0
        self.window_size: int = DEFAULT_WORD_COUNT

    def load_script(self, text: str):
        self.words = tokenize(text)
        self.current_index = 0

    def has_script(self) -> bool:
        return len(self.words) > 0

    def at_end(self) -> bool:
        return self.current_index >= max(0, len(self.words) - 1)

    def advance(self) -> bool:
        if self.current_index < len(self.words) - 1:
            self.current_index += 1
            return True
        return False

    def step(self, delta: int):
        if not self.words:
            return
        self.current_index = max(0, min(len(self.words) - 1, self.current_index + delta))

    def window(self) -> Tuple[List[str], int, int]:
        """Returns (visible_words, highlight_slot_index, window_start).

        Windows are page-aligned (0..N-1, N..2N-1, ...) rather than
        continuously re-centered on the current word. A continuously
        re-centered window shifts by one word on almost every tick once
        past the first page, which means a full multi-object redraw of
        the whole line every single word - visibly janky over a serial
        link. Page-aligned windows only need a full redraw once every
        `window_size` words; every tick in between is a cheap
        highlight-only recolor (see DeviceRenderer.render)."""
        if not self.words:
            return [], -1, 0
        window_start = (self.current_index // self.window_size) * self.window_size
        visible = self.words[window_start: window_start + self.window_size]
        highlight_slot = self.current_index - window_start
        return visible, highlight_slot, window_start


# --------------------------------------------------------------------------
# Hardware renderer: mirrors the engine's window onto the physical module
# --------------------------------------------------------------------------

class DeviceRenderer:
    def __init__(self, device: CFA039xx):
        self.device = device
        self.normal_color = COLOR_WHITE
        self.highlight_color = COLOR_YELLOW
        self.font_size = DEFAULT_FONT_SIZE
        self._line_height = 0
        self._y = 0
        self._created_slots = 0
        self._last_window_start: Optional[int] = None
        self._last_words: Optional[Tuple[str, ...]] = None
        self._last_highlight: int = -1
        self._space_width = 6
        self._positions: List[Tuple[int, int]] = []  # (relative_x, width) per slot, pan-independent
        self._content_width = 0
        self._pan_offset = 0

    @staticmethod
    def _slot_id(index: int) -> int:
        return index + 1  # object ids 1..N reserved for word slots

    def reset_layout(self, font_size: int):
        """Call after a font size / word-count / background change: clears
        all word-slot objects and re-measures line height."""
        for i in range(self._created_slots):
            self.device.remove_object(self._slot_id(i))
        self._created_slots = 0
        self._last_window_start = None
        self._last_words = None
        self._last_highlight = -1
        self._positions = []
        self._content_width = 0
        self._pan_offset = 0

        self.font_size = font_size
        self.device.set_default_font_size(font_size)
        _, height = self.device.measure_text("Ag")
        self._line_height = max(1, height)
        self._y = max(0, (DISPLAY_HEIGHT - self._line_height) // 2)

        # The module measures text width from the rendered glyph ink
        # extents, so a trailing space on its own contributes no width
        # (it gets silently trimmed) - packing words together with no
        # visible gap. A space *between* two glyphs isn't trimmed (there's
        # ink on both sides), so measure it that way instead and add it
        # explicitly between words during layout.
        two_chars = self.device.measure_text("II")[0]
        with_space = self.device.measure_text("I I")[0]
        self._space_width = max(2, with_space - two_chars)

    def set_colors(self, normal_565: int, highlight_565: int):
        self.normal_color = normal_565
        self.highlight_color = highlight_565

    def _available_width(self) -> int:
        return DISPLAY_WIDTH - 2 * MARGIN_X

    def _compute_pan(self, highlight_slot: int) -> int:
        """Pixel offset to subtract from every word's natural x position so
        the highlighted word stays on-screen when the line is wider than
        the display. 0 if the line fits, or if there's no valid highlight."""
        available = self._available_width()
        if self._content_width <= available:
            return 0
        if not (0 <= highlight_slot < len(self._positions)):
            return max(0, min(self._pan_offset, self._content_width - available))
        rel_x, w = self._positions[highlight_slot]
        pan = (rel_x + w / 2) - available / 2
        return int(max(0, min(pan, self._content_width - available)))

    def _apply_pan(self, n: int, new_pan: int):
        for i in range(n):
            rel_x, _w = self._positions[i]
            self.device.move_object(self._slot_id(i), MARGIN_X + rel_x - new_pan, self._y)
        self._pan_offset = new_pan

    def render(self, words: List[str], highlight_slot: int, window_start: int) -> bool:
        """Draw the given window on the device. Returns True if the line is
        wider than the physical display (480px) - in that case the whole
        line auto-pans so the current word always stays visible, sliding
        left/right as needed rather than being clipped off-screen."""
        n = len(words)
        same_window = (
            window_start == self._last_window_start
            and tuple(words) == self._last_words
            and n == len(self._last_words or ())
        )

        if same_window and highlight_slot == self._last_highlight:
            # Nothing actually changed (e.g. Stop then Play at the same
            # word) - avoid re-sending identical commands to the module.
            return self._content_width > self._available_width()

        if same_window and highlight_slot != self._last_highlight:
            if 0 <= self._last_highlight < n:
                self.device.set_object_text_color(self._slot_id(self._last_highlight), self.normal_color)
            if 0 <= highlight_slot < n:
                self.device.set_object_text_color(self._slot_id(highlight_slot), self.highlight_color)
            new_pan = self._compute_pan(highlight_slot)
            if new_pan != self._pan_offset:
                self._apply_pan(n, new_pan)
            self.device.flush_display()
            self._last_highlight = highlight_slot
            return self._content_width > self._available_width()

        # Full redraw: lay words out at their natural (unpanned) positions
        # first, since we only learn each word's actual rendered width from
        # the module's response.
        x_rel = 0
        positions: List[Tuple[int, int]] = []
        for i, word in enumerate(words):
            color = self.highlight_color if i == highlight_slot else self.normal_color
            abs_x = MARGIN_X + x_rel
            if i < self._created_slots:
                self.device.move_object(self._slot_id(i), abs_x, self._y)
                w, _h = self.device.modify_text_object(self._slot_id(i), word)
            else:
                w, _h = self.device.new_text_object(self._slot_id(i), abs_x, self._y, word)
                self._created_slots += 1
            self.device.set_object_text_color(self._slot_id(i), color)
            positions.append((x_rel, w))
            x_rel += w + self._space_width

        for j in range(n, self._created_slots):
            self.device.remove_object(self._slot_id(j))
        self._created_slots = n

        self._positions = positions
        self._content_width = (x_rel - self._space_width) if positions else 0
        overflow = self._content_width > self._available_width()

        new_pan = self._compute_pan(highlight_slot)
        if new_pan != 0:
            self._apply_pan(n, new_pan)
        else:
            self._pan_offset = 0

        self.device.flush_display()
        self._last_window_start = window_start
        self._last_words = tuple(words)
        self._last_highlight = highlight_slot
        return overflow

    def clear(self):
        for i in range(self._created_slots):
            self.device.remove_object(self._slot_id(i))
        self._created_slots = 0
        self._last_window_start = None
        self._last_words = None
        self._last_highlight = -1
        self._positions = []
        self._content_width = 0
        self._pan_offset = 0


# --------------------------------------------------------------------------
# Main application
# --------------------------------------------------------------------------

class TeleprompterApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("CFA039xx Teleprompter")
        self.root.geometry("900x700")
        self.root.minsize(760, 560)

        self.engine = TeleprompterEngine()
        self.device: Optional[CFA039xx] = None
        self.renderer: Optional[DeviceRenderer] = None
        self.playing = False
        self._timer_id = None
        self._connect_result_q: "queue.Queue" = queue.Queue()
        self._connecting = False

        self.highlight_hex = "#E6FF00"

        self._build_ui()
        self._poll_device_reports()

    # ---------------------------------------------------------------- UI

    def _build_ui(self):
        pad = {"padx": 6, "pady": 4}

        top = ttk.Frame(self.root)
        top.pack(fill="x", **pad)

        ttk.Label(top, text="Serial port:").pack(side="left")
        self.port_var = tk.StringVar(value="Auto-detect")
        self.port_combo = ttk.Combobox(top, textvariable=self.port_var, width=22, state="readonly")
        self._refresh_ports()
        self.port_combo.pack(side="left", padx=(2, 6))

        ttk.Button(top, text="Refresh", command=self._refresh_ports).pack(side="left")
        self.connect_btn = ttk.Button(top, text="Connect", command=self._on_connect_clicked)
        self.connect_btn.pack(side="left", padx=(6, 6))

        self.status_var = tk.StringVar(value="Not connected")
        ttk.Label(top, textvariable=self.status_var, foreground="#555").pack(side="left", padx=(6, 0))

        # -- script input ---------------------------------------------
        script_frame = ttk.LabelFrame(self.root, text="Script")
        script_frame.pack(fill="both", expand=True, **pad)
        self.script_text = tk.Text(script_frame, wrap="word", height=10, font=("Segoe UI", 11))
        self.script_text.pack(fill="both", expand=True, padx=6, pady=6)
        self.script_text.insert("1.0", "Paste or type your script here, then press Play.")

        # -- controls ----------------------------------------------------
        controls = ttk.Frame(self.root)
        controls.pack(fill="x", **pad)

        self.play_btn = ttk.Button(controls, text="▶ Play", command=self.toggle_play)
        self.play_btn.pack(side="left")
        ttk.Button(controls, text="■ Stop", command=self.stop).pack(side="left", padx=(4, 12))

        ttk.Label(controls, text="Font size:").pack(side="left")
        self.font_size_var = tk.IntVar(value=DEFAULT_FONT_SIZE)
        font_spin = ttk.Spinbox(
            controls, from_=MIN_FONT_SIZE, to=MAX_FONT_SIZE, width=4,
            textvariable=self.font_size_var, command=self._on_layout_setting_changed,
        )
        font_spin.pack(side="left", padx=(2, 12))
        font_spin.bind("<Return>", lambda e: self._on_layout_setting_changed())

        ttk.Label(controls, text="Words shown:").pack(side="left")
        self.word_count_var = tk.IntVar(value=DEFAULT_WORD_COUNT)
        wc_spin = ttk.Spinbox(
            controls, from_=MIN_WORD_COUNT, to=MAX_WORD_COUNT, width=4,
            textvariable=self.word_count_var, command=self._on_layout_setting_changed,
        )
        wc_spin.pack(side="left", padx=(2, 12))
        wc_spin.bind("<Return>", lambda e: self._on_layout_setting_changed())

        ttk.Label(controls, text="Speed (WPM):").pack(side="left")
        self.wpm_var = tk.IntVar(value=DEFAULT_WPM)
        wpm_scale = ttk.Scale(
            controls, from_=MIN_WPM, to=MAX_WPM, orient="horizontal", length=140,
            variable=self.wpm_var, command=lambda v: self.wpm_var.set(int(float(v))),
        )
        wpm_scale.pack(side="left", padx=(2, 4))
        self.wpm_label = ttk.Label(controls, textvariable=self.wpm_var, width=3)
        self.wpm_label.pack(side="left", padx=(0, 12))

        ttk.Button(controls, text="Highlight color…", command=self._choose_highlight_color).pack(side="left")

        help_var = tk.StringVar(
            value="Module keys: ✓ tick = Play/Pause  ✖ cross = Stop  ◀/▶ = step (paused)  ▲/▼ = speed"
        )
        ttk.Label(self.root, textvariable=help_var, foreground="#777").pack(fill="x", padx=8, pady=(0, 4))

        # -- preview -------------------------------------------------------
        preview_frame = ttk.LabelFrame(self.root, text="Preview (mirrors the physical display, 480x128px)")
        preview_frame.pack(fill="x", padx=6, pady=(0, 8))
        self.preview_scale = 1.6
        self.canvas = tk.Canvas(
            preview_frame,
            width=int(DISPLAY_WIDTH * self.preview_scale),
            height=int(DISPLAY_HEIGHT * self.preview_scale),
            bg="black",
            highlightthickness=1,
            highlightbackground="#333",
        )
        self.canvas.pack(padx=8, pady=8)

    def _refresh_ports(self):
        ports = ["Auto-detect"] + CFA039xx.list_candidate_ports()
        self.port_combo["values"] = ports
        if self.port_var.get() not in ports:
            self.port_var.set("Auto-detect")

    # -------------------------------------------------------- connection

    def _on_connect_clicked(self):
        if self.device and self.device.is_connected():
            self._disconnect()
            return
        if self._connecting:
            return
        self._connecting = True
        self.connect_btn.config(state="disabled")
        self.status_var.set("Connecting…")
        chosen = self.port_var.get()
        port = None if chosen in ("Auto-detect", "") else chosen

        def worker():
            dev = CFA039xx()
            try:
                used_port = dev.connect(port)
                self._connect_result_q.put(("ok", dev, used_port))
            except (CFA039xxTimeout, CFA039xxError, Exception) as exc:  # noqa: BLE001
                self._connect_result_q.put(("error", str(exc), None))

        threading.Thread(target=worker, daemon=True).start()
        self.root.after(100, self._poll_connect_result)

    def _poll_connect_result(self):
        try:
            kind, payload, port = self._connect_result_q.get_nowait()
        except queue.Empty:
            self.root.after(100, self._poll_connect_result)
            return
        self._connecting = False
        self.connect_btn.config(state="normal")
        if kind == "ok":
            self.device = payload
            self.renderer = DeviceRenderer(self.device)
            info = self.device.info.version_string if self.device.info else "?"
            self.status_var.set(f"Connected on {port} ({info})")
            self.connect_btn.config(text="Disconnect")
            self._apply_layout_and_colors()
            self._render_current()
        else:
            messagebox.showerror("Connection failed", str(payload))
            self.status_var.set("Not connected")

    def _disconnect(self):
        self._stop_timer()
        self.playing = False
        self.play_btn.config(text="▶ Play")
        if self.device:
            try:
                self.device.close()
            except Exception:
                pass
        self.device = None
        self.renderer = None
        self.status_var.set("Not connected")
        self.connect_btn.config(text="Connect")

    # ----------------------------------------------------------- layout

    def _apply_layout_and_colors(self):
        if not self.renderer:
            return
        try:
            self.renderer.reset_layout(self.font_size_var.get())
            self.renderer.set_colors(COLOR_WHITE, self._highlight_565())
        except (CFA039xxError, CFA039xxTimeout) as exc:
            messagebox.showerror("Device error", str(exc))

    def _on_layout_setting_changed(self):
        self.engine.window_size = max(MIN_WORD_COUNT, min(MAX_WORD_COUNT, self.word_count_var.get()))
        if self.renderer:
            self._apply_layout_and_colors()
        self._render_current()

    def _highlight_565(self) -> int:
        return _hex_to_565(self.highlight_hex)

    def _choose_highlight_color(self):
        color = colorchooser.askcolor(initialcolor=self.highlight_hex, title="Highlight color")
        if color and color[1]:
            self.highlight_hex = color[1]
            if self.renderer:
                self.renderer.set_colors(COLOR_WHITE, self._highlight_565())
            self._render_current()

    # ----------------------------------------------------------- playback

    def toggle_play(self):
        if self.playing:
            self.pause()
        else:
            self.play()

    def play(self):
        text = self.script_text.get("1.0", "end")
        if not self.engine.has_script() or self.engine.words != tokenize(text):
            self.engine.load_script(text)
            self.engine.window_size = max(MIN_WORD_COUNT, min(MAX_WORD_COUNT, self.word_count_var.get()))
        if not self.engine.has_script():
            messagebox.showinfo("No script", "Type or paste a script first.")
            return
        self.playing = True
        self.play_btn.config(text="⏸ Pause")
        self._render_current()
        self._schedule_next()

    def pause(self, finished: bool = False):
        self.playing = False
        self._stop_timer()
        self.play_btn.config(text="▶ Play")
        if finished:
            self.status_var.set(self.status_var.get().split(" — ")[0] + " — Finished")

    def stop(self):
        self.pause()
        self.engine.current_index = 0
        self._render_current()

    def step(self, delta: int):
        if self.playing:
            return
        self.engine.step(delta)
        self._render_current()

    def adjust_speed(self, delta_wpm: int):
        self.wpm_var.set(max(MIN_WPM, min(MAX_WPM, self.wpm_var.get() + delta_wpm)))

    def _stop_timer(self):
        if self._timer_id is not None:
            try:
                self.root.after_cancel(self._timer_id)
            except Exception:
                pass
            self._timer_id = None

    def _schedule_next(self):
        if not self.playing:
            return
        if self.engine.at_end():
            self.pause(finished=True)
            return
        base_ms = 60000.0 / max(1, self.wpm_var.get())
        word = self.engine.words[self.engine.current_index]
        delay = word_delay_ms(word, base_ms)
        self._timer_id = self.root.after(int(delay), self._tick)

    def _tick(self):
        if not self.playing:
            return
        self.engine.advance()
        self._render_current()
        self._schedule_next()

    # ----------------------------------------------------------- render

    def _render_current(self):
        words, highlight_slot, window_start = self.engine.window()
        self._render_preview(words, highlight_slot)
        if self.renderer and self.device and self.device.is_connected():
            try:
                overflow = self.renderer.render(words, highlight_slot, window_start)
                if overflow:
                    self.status_var.set(
                        "Line is wider than the display - auto-scrolling to keep the current word in view"
                    )
            except (CFA039xxError, CFA039xxTimeout) as exc:
                self.status_var.set(f"Device error: {exc}")

    def _render_preview(self, words: List[str], highlight_slot: int):
        self.canvas.delete("all")
        if not words:
            return
        s = self.preview_scale
        font_pt = max(6, int(self.font_size_var.get() * 0.62))
        font_obj = tkfont.Font(family="Consolas", size=font_pt)
        space_width = font_obj.measure(" ")
        y = int(DISPLAY_HEIGHT * s / 2)
        margin = int(MARGIN_X * s)
        available = int(DISPLAY_WIDTH * s) - 2 * margin

        positions = []
        x_rel = 0
        for word in words:
            w = font_obj.measure(word)
            positions.append((x_rel, w))
            x_rel += w + space_width
        content_width = x_rel - space_width if positions else 0

        pan = 0
        if content_width > available and 0 <= highlight_slot < len(positions):
            rel_x, w = positions[highlight_slot]
            pan = (rel_x + w / 2) - available / 2
            pan = int(max(0, min(pan, content_width - available)))

        for i, word in enumerate(words):
            rel_x, _w = positions[i]
            color = self.highlight_hex if i == highlight_slot else "white"
            self.canvas.create_text(
                margin + rel_x - pan, y, text=word, anchor="w", fill=color,
                font=font_obj, tags="word",
            )

    # ------------------------------------------------------ device polling

    def _poll_device_reports(self):
        if self.device and self.device.is_connected():
            try:
                for ptype, data in self.device.poll_reports():
                    if ptype == REPORT_TYPE_KEYPAD and data:
                        self._handle_key(data[0])
            except Exception:
                pass
        self.root.after(50, self._poll_device_reports)

    def _handle_key(self, code: int):
        if code == KEY_TICK_PRESSED:
            self.toggle_play()
        elif code == KEY_CROSS_PRESSED:
            self.stop()
        elif code == KEY_LEFT_PRESSED:
            self.step(-1)
        elif code == KEY_RIGHT_PRESSED:
            self.step(1)
        elif code == KEY_UP_PRESSED:
            self.adjust_speed(10)
        elif code == KEY_DOWN_PRESSED:
            self.adjust_speed(-10)

    def on_close(self):
        self._stop_timer()
        if self.device:
            try:
                self.device.close()
            except Exception:
                pass
        self.root.destroy()


def _hex_to_565(hex_color: str) -> int:
    hex_color = hex_color.lstrip("#")
    r = int(hex_color[0:2], 16)
    g = int(hex_color[2:4], 16)
    b = int(hex_color[4:6], 16)
    return rgb_to_565(r, g, b)


def main():
    root = tk.Tk()
    app = TeleprompterApp(root)
    root.protocol("WM_DELETE_WINDOW", app.on_close)
    root.mainloop()


if __name__ == "__main__":
    main()
