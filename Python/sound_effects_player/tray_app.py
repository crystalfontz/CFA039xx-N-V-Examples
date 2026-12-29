#!/usr/bin/env python3
"""
tray_app.py

A Windows/macOS/Linux system tray app that shows a scrollable list of
.mp3/.wav sound-effect files (by default from C:\\sound-effects) on a
physical Crystalfontz CFA039xx-N-VDNT display, and plays them through the
PC's normal audio output.

- Scroll the list with the module's own **up/down** keypad buttons.
- Press the **checkmark (tick)** button to play the highlighted file.
- Press the **X (cross)** button to stop whatever's currently playing.

The same list/selection is also mirrored in this app's own window (a
plain Listbox with Play/Stop buttons), so it's fully usable from the PC
too, without a module plugged in.

Requires: Python 3.8+, pyserial, pygame, Pillow, pystray.
    pip install -r requirements.txt

Run with:  python tray_app.py

Note for macOS: pystray needs its event loop on the *main* thread there.
This app runs it on a background thread instead (needed to share the
process with Tkinter), which works fine on Windows and Linux. On macOS,
swap the threading.Thread(...).start() call below for
`icon.run_detached()` if you hit issues - see the pystray docs.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import List, Optional

import pystray

from cfa039xx import (
    CFA039xx,
    CFA039xxError,
    CFA039xxTimeout,
    KEY_CROSS_PRESSED,
    KEY_DOWN_PRESSED,
    KEY_TICK_PRESSED,
    KEY_UP_PRESSED,
    REPORT_TYPE_KEYPAD,
)
from device_list import DeviceList
from icon import make_icon_image
from sound_files import DEFAULT_FOLDER, SoundFile, scan_sound_files
from sound_player import SoundPlayer, SoundPlayerError, list_output_devices

DEVICE_REPORT_POLL_MS = 50
PLAYBACK_POLL_MS = 150
SYSTEM_DEFAULT_LABEL = "System default"

# Every connect attempt (worker start/finish, and how the result was
# handled once polled) is logged here, in addition to whatever the UI
# shows. This exists specifically so a silent/confusing Connect failure
# can be diagnosed from this file even if nothing useful appeared on
# screen or in a terminal (e.g. the app was launched by double-clicking,
# which has no visible console at all).
LOG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sound_effects_player.log")
logging.basicConfig(
    filename=LOG_PATH,
    level=logging.DEBUG,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger("sound_effects_player")

# Remembers the chosen audio output device (e.g. a Voicemeeter/VB-Cable
# virtual input) across runs, added 2026-08-18 so routing sound effects
# into a voice call is a one-time setup rather than something to redo
# every time the app starts. Deliberately tiny/single-purpose rather than
# a general settings system - if more persisted settings show up later
# (remembered folder path, etc.) this is the natural place to grow.
SETTINGS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sound_effects_player_settings.json")


def _load_settings() -> dict:
    try:
        with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except Exception as exc:  # noqa: BLE001 - a corrupt settings file should never crash startup
        log.warning("could not read %s, starting with default settings: %s", SETTINGS_PATH, exc)
        return {}


def _save_settings(data: dict):
    try:
        with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception as exc:  # noqa: BLE001 - failing to persist a preference shouldn't crash anything
        log.warning("could not write %s: %s", SETTINGS_PATH, exc)


class SoundEffectsApp:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Sound Effects Player")
        self.root.geometry("420x560")
        self.root.minsize(360, 460)
        self.root.protocol("WM_DELETE_WINDOW", self.hide_window)

        self.device: Optional[CFA039xx] = None
        self.device_list: Optional[DeviceList] = None
        self._device_connecting = False
        self._connect_generation = 0
        self._device_connect_results: dict = {}
        self._device_connect_lock = threading.Lock()

        self._settings = _load_settings()
        saved_output_device = self._settings.get("output_device")
        self.player = SoundPlayer(device_name=saved_output_device)
        self.folder_var = tk.StringVar(value=DEFAULT_FOLDER)
        self.status_var = tk.StringVar(value="Idle")
        self._files: List[SoundFile] = []
        self._selected_index = 0
        self._playing_index: Optional[int] = None

        self._build_ui()
        self.root.withdraw()  # start hidden - this is a tray-first app

        self.icon = self._build_tray_icon()
        self._icon_thread = threading.Thread(target=self.icon.run, daemon=True)
        self._icon_thread.start()

        self._refresh_files()
        # Best-effort, silent auto-connect to the CFA039xx display if one
        # happens to be plugged in - no error popup if it isn't found,
        # since nobody may be watching at startup.
        self._connect_device_async(port=None, is_auto=True)
        self.root.after(DEVICE_REPORT_POLL_MS, self._poll_device_reports)
        self.root.after(PLAYBACK_POLL_MS, self._poll_playback)

    # ------------------------------------------------------------- UI

    def _build_ui(self):
        pad = {"padx": 10, "pady": 6}

        display_frame = ttk.LabelFrame(self.root, text="Physical Display (CFA039xx-N-VDNT)")
        display_frame.pack(fill="x", **pad)
        row1 = ttk.Frame(display_frame)
        row1.pack(fill="x", padx=8, pady=(6, 2))
        ttk.Label(row1, text="Port:").pack(side="left")
        self.port_var = tk.StringVar(value="Auto-detect")
        self.port_combo = ttk.Combobox(row1, textvariable=self.port_var, width=14, state="readonly")
        self._refresh_ports()
        self.port_combo.pack(side="left", padx=(4, 6))
        ttk.Button(row1, text="Refresh", command=self._refresh_ports).pack(side="left")
        self.device_connect_btn = ttk.Button(row1, text="Connect", command=self._on_connect_clicked)
        self.device_connect_btn.pack(side="left", padx=(6, 0))
        self.device_status_var = tk.StringVar(value="Not connected")
        ttk.Label(display_frame, textvariable=self.device_status_var, foreground="#666").pack(
            anchor="w", padx=8, pady=(0, 6)
        )
        ttk.Label(
            display_frame,
            text="On the module: Up/Down scrolls, checkmark plays, X stops.",
            foreground="#666",
            wraplength=380,
        ).pack(anchor="w", padx=8, pady=(0, 6))

        folder_frame = ttk.LabelFrame(self.root, text="Sound effects folder")
        folder_frame.pack(fill="x", **pad)
        row2 = ttk.Frame(folder_frame)
        row2.pack(fill="x", padx=8, pady=6)
        self.folder_entry = ttk.Entry(row2, textvariable=self.folder_var)
        self.folder_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        ttk.Button(row2, text="Browse…", command=self._on_browse_folder).pack(side="left")
        ttk.Button(row2, text="Refresh list", command=self._refresh_files).pack(side="left", padx=(6, 0))

        output_frame = ttk.LabelFrame(self.root, text="Audio output")
        output_frame.pack(fill="x", **pad)
        row3 = ttk.Frame(output_frame)
        row3.pack(fill="x", padx=8, pady=(6, 2))
        ttk.Label(row3, text="Play through:").pack(side="left")
        self.output_device_var = tk.StringVar(value=SYSTEM_DEFAULT_LABEL)
        self.output_device_combo = ttk.Combobox(
            row3, textvariable=self.output_device_var, width=26, state="readonly"
        )
        self._refresh_output_devices(select=self.player.get_output_device())
        self.output_device_combo.pack(side="left", padx=(4, 6), fill="x", expand=True)
        self.output_device_combo.bind("<<ComboboxSelected>>", self._on_output_device_selected)
        ttk.Button(row3, text="Refresh", command=lambda: self._refresh_output_devices()).pack(side="left")
        ttk.Label(
            output_frame,
            text="Pick a virtual audio device here (e.g. a Voicemeeter/VB-Cable "
            "input) to send sound effects into a voice call, without changing "
            "your microphone in Discord/Zoom/Teams.",
            foreground="#666",
            wraplength=380,
        ).pack(anchor="w", padx=8, pady=(0, 6))

        list_frame = ttk.LabelFrame(self.root, text="Sound effects")
        list_frame.pack(fill="both", expand=True, **pad)
        list_inner = ttk.Frame(list_frame)
        list_inner.pack(fill="both", expand=True, padx=8, pady=8)
        scrollbar = ttk.Scrollbar(list_inner, orient="vertical")
        self.listbox = tk.Listbox(list_inner, yscrollcommand=scrollbar.set, activestyle="none", exportselection=False)
        scrollbar.config(command=self.listbox.yview)
        self.listbox.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.listbox.bind("<<ListboxSelect>>", self._on_listbox_select)
        self.listbox.bind("<Double-Button-1>", self._on_listbox_double_click)

        controls = ttk.Frame(self.root)
        controls.pack(fill="x", padx=10, pady=(0, 6))
        ttk.Button(controls, text="▶ Play", command=self._play_selected).pack(side="left")
        ttk.Button(controls, text="■ Stop", command=self._stop_playback).pack(side="left", padx=(6, 0))
        ttk.Label(controls, textvariable=self.status_var, foreground="#333").pack(side="left", padx=(12, 0))

        ttk.Button(self.root, text="Hide to tray", command=self.hide_window).pack(pady=(0, 8))

    # ------------------------------------------------------- tray icon

    def _build_tray_icon(self) -> pystray.Icon:
        image = make_icon_image(False)
        menu = pystray.Menu(
            pystray.MenuItem("Show Sound Effects", self._on_show, default=True),
            pystray.MenuItem("Refresh file list", self._on_refresh_now),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", self._on_quit),
        )
        return pystray.Icon("sound_effects_player", image, "Sound Effects Player", menu)

    # Menu callbacks run on pystray's own thread - hop back onto the
    # Tkinter thread via root.after(0, ...) before touching any widgets.
    def _on_show(self, icon, item):
        self.root.after(0, self.show_window)

    def _on_refresh_now(self, icon, item):
        self.root.after(0, self._refresh_files)

    def _on_quit(self, icon, item):
        icon.stop()
        self.root.after(0, self._shutdown_and_destroy)

    def _shutdown_and_destroy(self):
        self.player.shutdown()
        self._disconnect_device()
        self.root.destroy()

    def show_window(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def hide_window(self):
        self.root.withdraw()

    def _update_tray_icon(self):
        playing = self._playing_index is not None
        self.icon.icon = make_icon_image(playing)
        self.icon.title = self.status_var.get() if playing else f"Sound Effects ({len(self._files)} files)"

    # ------------------------------------------------------ device connect

    def _refresh_ports(self):
        ports = ["Auto-detect"] + CFA039xx.list_candidate_ports()
        self.port_combo["values"] = ports
        if self.port_var.get() not in ports:
            self.port_var.set("Auto-detect")

    def _on_connect_clicked(self):
        if self.device is not None:
            self._disconnect_device()
            return
        chosen = self.port_var.get()
        port = None if chosen in ("Auto-detect", "") else chosen
        self._connect_device_async(port=port, is_auto=False)

    def _connect_device_async(self, port: Optional[str], is_auto: bool):
        if self.device is not None:
            return
        # See PC Stats Monitor's tray_app.py for why this uses a
        # generation counter rather than a simple boolean guard: a silent
        # startup auto-detect can take a couple of seconds, and a manual
        # Connect click during that window must never be silently lost.
        #
        # Each attempt's result is stored under its own generation key
        # (rather than a single shared FIFO queue) so that, if more than
        # one attempt is ever in flight at once, each attempt's own
        # polling loop can only ever consume ITS OWN result - never
        # another attempt's. A shared queue let whichever poll tick fired
        # next grab whatever was at the head of the queue regardless of
        # which attempt it actually belonged to, which could both apply
        # the wrong is_auto flag (silently swallowing a real manual-click
        # error instead of showing it) and orphan the true result of the
        # attempt that got its item stolen.
        self._connect_generation += 1
        my_generation = self._connect_generation
        self._device_connecting = True
        self.device_connect_btn.config(state="disabled")
        self.device_status_var.set("Connecting…")
        log.info(
            "connect attempt #%d starting: port=%r is_auto=%r candidates=%r",
            my_generation, port, is_auto, CFA039xx.list_candidate_ports(),
        )

        def worker():
            dev = CFA039xx()
            try:
                used_port = dev.connect(port)
                result = ("ok", dev, used_port)
                log.info("connect attempt #%d succeeded on %s", my_generation, used_port)
            except Exception as exc:  # noqa: BLE001
                result = ("error", str(exc), None)
                log.exception("connect attempt #%d failed", my_generation)
            with self._device_connect_lock:
                self._device_connect_results[my_generation] = result

        threading.Thread(target=worker, daemon=True).start()
        self.root.after(100, lambda: self._poll_device_connect_result(my_generation, is_auto))

    def _poll_device_connect_result(self, my_generation: int, is_auto: bool):
        with self._device_connect_lock:
            result = self._device_connect_results.pop(my_generation, None)
        if result is None:
            self.root.after(100, lambda: self._poll_device_connect_result(my_generation, is_auto))
            return
        kind, payload, port = result
        if my_generation != self._connect_generation:
            log.info(
                "connect attempt #%d result (%s) discarded as stale (current generation is #%d)",
                my_generation, kind, self._connect_generation,
            )
            if kind == "ok":
                try:
                    payload.close()
                except Exception:
                    log.exception("error closing stale connection from attempt #%d", my_generation)
            return
        self._device_connecting = False
        self.device_connect_btn.config(state="normal")

        if kind == "ok":
            self.device = payload
            self.device_list = DeviceList(self.device)
            try:
                self.device_list.setup()
                self.device_list.set_files([f.display_name for f in self._files])
                self.device_list.show(self._selected_index, self._playing_index)
            except (CFA039xxError, CFA039xxTimeout) as exc:
                log.exception("connect attempt #%d: display setup failed after connecting", my_generation)
                self._handle_device_error(exc)
                return
            info = self.device.info.version_string if self.device.info else "?"
            self.device_status_var.set(f"Connected on {port} ({info})")
            self.device_connect_btn.config(text="Disconnect")
            log.info("connect attempt #%d: UI updated to Connected on %s (%s)", my_generation, port, info)
        else:
            self.device = None
            self.device_status_var.set("Not connected")
            log.info(
                "connect attempt #%d: UI updated to Not connected (is_auto=%r, error=%r)",
                my_generation, is_auto, payload,
            )
            if not is_auto:
                try:
                    messagebox.showerror("Connection failed", str(payload))
                except Exception:
                    log.exception("connect attempt #%d: showing the error popup itself failed", my_generation)

    def _disconnect_device(self, status_text: str = "Not connected"):
        if self.device_list is not None:
            try:
                self.device_list.clear()
            except Exception:
                pass
        if self.device is not None:
            try:
                self.device.close()
            except Exception:
                pass
        self.device = None
        self.device_list = None
        # NOTE: this used to unconditionally set "Not connected" here,
        # which silently overwrote whatever message _handle_device_error()
        # had just set a moment earlier (e.g. "Display error: ...") -
        # both happen synchronously before Tkinter ever repaints, so the
        # real error text was never actually visible, just briefly set
        # and then immediately clobbered. Accepting the final status text
        # as a parameter lets callers that already know the real reason
        # (like _handle_device_error) have it stick.
        self.device_status_var.set(status_text)
        self.device_connect_btn.config(text="Connect")

    def _handle_device_error(self, exc: Exception):
        log.exception("device error while talking to the display")
        self._disconnect_device(status_text=f"Display error: {exc}")
        try:
            messagebox.showerror("Display error", str(exc))
        except Exception:
            log.exception("showing the display-error popup itself failed")

    # -------------------------------------------------------- keypad polling

    def _poll_device_reports(self):
        if self.device is not None and self.device.is_connected():
            try:
                for ptype, data in self.device.poll_reports():
                    if ptype == REPORT_TYPE_KEYPAD and data:
                        self._handle_key(data[0])
            except Exception:
                pass
        self.root.after(DEVICE_REPORT_POLL_MS, self._poll_device_reports)

    def _handle_key(self, code: int):
        if code == KEY_UP_PRESSED:
            self._move_selection(-1)
        elif code == KEY_DOWN_PRESSED:
            self._move_selection(1)
        elif code == KEY_TICK_PRESSED:
            self._play_selected()
        elif code == KEY_CROSS_PRESSED:
            self._stop_playback()

    # ------------------------------------------------------------ file list

    def _on_browse_folder(self):
        chosen = filedialog.askdirectory(initialdir=self.folder_var.get() or None)
        if chosen:
            self.folder_var.set(chosen)
            self._refresh_files()

    def _refresh_files(self):
        self._files = scan_sound_files(self.folder_var.get())

        if self._selected_index >= len(self._files):
            self._selected_index = max(0, len(self._files) - 1)

        self.listbox.delete(0, tk.END)
        for f in self._files:
            self.listbox.insert(tk.END, f.display_name)
        self._sync_listbox_selection()

        if self.device_list is not None and self.device_list.is_built:
            self.device_list.set_files([f.display_name for f in self._files])

        if self._playing_index is not None and self._playing_index >= len(self._files):
            self._stop_playback()
        else:
            self._refresh_device_list_view()

        self._update_tray_icon()

    # --------------------------------------------------------- selection

    def _sync_listbox_selection(self):
        self.listbox.selection_clear(0, tk.END)
        if self._files:
            self.listbox.selection_set(self._selected_index)
            self.listbox.see(self._selected_index)

    def _refresh_device_list_view(self):
        if self.device_list is not None and self.device_list.is_built:
            try:
                self.device_list.show(self._selected_index, self._playing_index)
            except (CFA039xxError, CFA039xxTimeout) as exc:
                self._handle_device_error(exc)

    def _move_selection(self, delta: int):
        if not self._files:
            return
        new_index = max(0, min(self._selected_index + delta, len(self._files) - 1))
        if new_index == self._selected_index:
            return
        self._selected_index = new_index
        self._sync_listbox_selection()
        self._refresh_device_list_view()

    def _on_listbox_select(self, event=None):
        sel = self.listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        if idx == self._selected_index:
            return
        self._selected_index = idx
        self._refresh_device_list_view()

    def _on_listbox_double_click(self, event=None):
        sel = self.listbox.curselection()
        if sel:
            idx = sel[0]
            if idx != self._selected_index:
                self._selected_index = idx
                self._refresh_device_list_view()
        self._play_selected()

    # ---------------------------------------------------- audio output

    def _refresh_output_devices(self, select: Optional[str] = None):
        """Repopulate the output-device dropdown from what's currently
        available. `select`, if given, is the raw device name (or None
        for the system default) to show as selected afterward - falls
        back to the system default if that device isn't in the list
        (e.g. a saved device from a previous run whose virtual-cable app
        isn't running yet)."""
        devices = list_output_devices()
        values = [SYSTEM_DEFAULT_LABEL] + devices
        self.output_device_combo["values"] = values
        if select is not None and select in devices:
            self.output_device_var.set(select)
        else:
            self.output_device_var.set(SYSTEM_DEFAULT_LABEL)

    def _on_output_device_selected(self, event=None):
        chosen = self.output_device_var.get()
        device_name = None if chosen == SYSTEM_DEFAULT_LABEL else chosen
        try:
            self.player.set_output_device(device_name)
        except SoundPlayerError as exc:
            messagebox.showerror("Audio output error", str(exc))
            # Revert the dropdown to whatever's actually in effect, rather
            # than leaving it showing a choice that didn't take.
            self.output_device_var.set(
                self.player.get_output_device() or SYSTEM_DEFAULT_LABEL
            )
            return
        self._settings["output_device"] = device_name
        _save_settings(self._settings)
        if self._playing_index is not None:
            # set_output_device() stops playback (a sound already playing
            # can't be moved to a different device mid-stream) - reflect
            # that in the rest of the UI instead of leaving it looking
            # like something's still playing.
            self._playing_index = None
            self.status_var.set("Idle")
            self._refresh_device_list_view()
            self._update_tray_icon()

    # --------------------------------------------------------- playback

    def _play_selected(self):
        if not self._files:
            return
        f = self._files[self._selected_index]
        try:
            self.player.play(f.path)
        except SoundPlayerError as exc:
            messagebox.showerror("Playback error", str(exc))
            return
        self._playing_index = self._selected_index
        self.status_var.set(f"Playing: {f.display_name}")
        self._refresh_device_list_view()
        self._update_tray_icon()

    def _stop_playback(self, *, natural: bool = False):
        if self._playing_index is None:
            return
        if not natural:
            self.player.stop()
        self._playing_index = None
        self.status_var.set("Idle")
        self._refresh_device_list_view()
        self._update_tray_icon()

    def _poll_playback(self):
        if self._playing_index is not None and not self.player.is_busy():
            self._stop_playback(natural=True)
        self.root.after(PLAYBACK_POLL_MS, self._poll_playback)

    def run(self):
        self.root.mainloop()


def main():
    app = SoundEffectsApp()
    app.run()


if __name__ == "__main__":
    main()
