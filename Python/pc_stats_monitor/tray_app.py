#!/usr/bin/env python3
"""
tray_app.py

A Windows/macOS/Linux system tray app that shows live PC stats: total RAM,
used RAM, RAM %, overall CPU %, per-core CPU %, and % used for every fixed
disk/partition. GPU is intentionally left out for now - see stats.py's
`get_gpu_stats()` docstring for how to add it later.

- The tray icon itself is a ring that fills up with CPU load, colored
  green/yellow/red by threshold, and its tooltip always shows a one-line
  summary.
- Click the tray icon (or its "Show Stats" menu item) to open a small
  details window with per-core CPU and per-drive disk usage. Closing that
  window just hides it - use "Quit" in the tray menu to actually exit.

Requires: Python 3.8+, psutil, pystray, Pillow.
    pip install -r requirements.txt

Run with:  python tray_app.py

Note for macOS: pystray needs its event loop on the *main* thread there.
This app runs it on a background thread instead (needed to share the
process with Tkinter), which works fine on Windows and Linux. On macOS,
swap the threading.Thread(...).start() call below for
`icon.run_detached()` if you hit issues - see the pystray docs.
"""

from __future__ import annotations

import logging
import os
import threading
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Dict, List, Optional, Tuple

import pystray

import stats as sysstats
from cfa039xx import (
    CFA039xx,
    CFA039xxError,
    CFA039xxTimeout,
    KEYPAD_LED_CROSS,
    KEYPAD_LED_DOWN,
    KEYPAD_LED_LEFT,
    KEYPAD_LED_RIGHT,
    KEYPAD_LED_TICK,
    KEYPAD_LED_UP,
)
from device_panel import DevicePanel
from icon import color_for_percent, make_icon_image

UPDATE_INTERVAL_MS = 1500

# Every connect attempt (worker start/finish, and how the result was
# handled once polled) is logged here, in addition to whatever the UI
# shows. This exists specifically so a silent/confusing Connect failure
# can be diagnosed from this file even if nothing useful appeared on
# screen or in a terminal (e.g. the app was launched by double-clicking,
# which has no visible console at all).
LOG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pc_stats_monitor.log")
logging.basicConfig(
    filename=LOG_PATH,
    level=logging.DEBUG,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger("pc_stats_monitor")

# Keypad LED color rotation: cycles CPU -> RAM -> Disk (in that fixed
# order), each phase showing that stat's own green/yellow/red threshold
# color. Rather than snapping all six keys to the new color at once, each
# phase "wipes" the new color across the keys one at a time (rolling /
# chase effect) in KEYPAD_KEY_ORDER, holds fully lit for a moment, then
# the next phase wipes its own color across in the same order. After all
# three phases have shown, it waits KEYPAD_CYCLE_PAUSE_MS before the next
# cycle starts back at CPU.
KEYPAD_KEY_ORDER = [
    KEYPAD_LED_LEFT,
    KEYPAD_LED_UP,
    KEYPAD_LED_RIGHT,
    KEYPAD_LED_DOWN,
    KEYPAD_LED_TICK,
    KEYPAD_LED_CROSS,
]
KEYPAD_STEP_MS = 150  # time between each key lighting up during a wipe
KEYPAD_HOLD_MS = 900  # how long to hold fully-lit before the next phase's wipe begins
KEYPAD_CYCLE_PAUSE_MS = 10000


def _primary_disk(snap: "sysstats.Snapshot") -> Optional["sysstats.DiskStats"]:
    return snap.disks[0] if snap.disks else None


def _disk_label_for_panel(d: "sysstats.DiskStats") -> str:
    mp = (d.mountpoint or d.device or "").rstrip("\\/") or d.device
    return f"DISK {mp}" if len(mp) <= 5 else "DISK"


class StatsApp:
    def __init__(self):
        sysstats.prime_cpu_percent()

        self.root = tk.Tk()
        self.root.title("PC Stats Monitor")
        self.root.geometry("380x480")
        self.root.minsize(320, 360)
        self.root.protocol("WM_DELETE_WINDOW", self.hide_window)

        self._core_widgets: List[Tuple[ttk.Progressbar, tk.StringVar]] = []
        self._disk_widgets: Dict[str, Tuple[ttk.Label, ttk.Progressbar, tk.StringVar]] = {}

        self.device: Optional[CFA039xx] = None
        self.device_panel: Optional[DevicePanel] = None
        self._device_connecting = False
        self._connect_generation = 0
        self._device_connect_results: dict = {}
        self._device_connect_lock = threading.Lock()

        self._last_snapshot: Optional["sysstats.Snapshot"] = None
        self._keypad_paused = tk.BooleanVar(value=False)
        self._keypad_phase_index = 0  # 0=CPU, 1=RAM, 2=Disk
        self._keypad_key_index = 0  # how many keys have been wiped to the current color
        self._keypad_mode = "wipe"  # "wipe" (lighting keys one at a time) or "hold"
        self._keypad_phase_color: Optional[tuple] = None
        self._keypad_rotation_timer: Optional[str] = None
        self._keypad_off_applied = False

        self._status_led_brightness = tk.IntVar(value=100)
        self._status_led_brightness_job: Optional[str] = None

        self._build_ui()
        self.root.withdraw()  # start hidden - this is a tray-first app

        self.icon = self._build_tray_icon()
        self._icon_thread = threading.Thread(target=self.icon.run, daemon=True)
        self._icon_thread.start()

        self._schedule_update()
        # Best-effort, silent auto-connect to the CFA039xx display if one
        # happens to be plugged in - no error popup if it isn't found,
        # since nobody may be watching at startup.
        self._connect_device_async(port=None, is_auto=True)
        self._keypad_rotation_timer = self.root.after(1000, self._keypad_rotation_tick)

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
        ttk.Checkbutton(
            display_frame,
            text="Pause keypad color rotation",
            variable=self._keypad_paused,
            command=self._on_keypad_pause_toggle,
        ).pack(anchor="w", padx=8, pady=(0, 6))

        row2 = ttk.Frame(display_frame)
        row2.pack(fill="x", padx=8, pady=(0, 6))
        ttk.Label(row2, text="Status LED brightness:").pack(side="left")
        self.status_led_brightness_scale = ttk.Scale(
            row2,
            from_=0,
            to=100,
            orient="horizontal",
            variable=self._status_led_brightness,
            command=self._on_status_led_brightness_changed,
        )
        self.status_led_brightness_scale.pack(side="left", fill="x", expand=True, padx=(6, 6))
        self.status_led_brightness_label_var = tk.StringVar(value="100%")
        ttk.Label(row2, textvariable=self.status_led_brightness_label_var, width=4).pack(side="left")

        cpu_frame = ttk.LabelFrame(self.root, text="CPU")
        cpu_frame.pack(fill="x", **pad)
        self.cpu_var = tk.StringVar(value="—")
        ttk.Label(cpu_frame, textvariable=self.cpu_var, font=("Segoe UI", 14, "bold")).pack(anchor="w", padx=8, pady=(4, 0))
        self.cpu_pb = ttk.Progressbar(cpu_frame, maximum=100)
        self.cpu_pb.pack(fill="x", padx=8, pady=(2, 8))

        self.cores_frame = ttk.Frame(cpu_frame)
        self.cores_frame.pack(fill="x", padx=8, pady=(0, 8))

        ram_frame = ttk.LabelFrame(self.root, text="RAM")
        ram_frame.pack(fill="x", **pad)
        self.ram_var = tk.StringVar(value="—")
        ttk.Label(ram_frame, textvariable=self.ram_var, font=("Segoe UI", 14, "bold")).pack(anchor="w", padx=8, pady=(4, 0))
        self.ram_pb = ttk.Progressbar(ram_frame, maximum=100)
        self.ram_pb.pack(fill="x", padx=8, pady=(2, 8))

        disk_frame = ttk.LabelFrame(self.root, text="Disks")
        disk_frame.pack(fill="both", expand=True, **pad)
        self.disks_frame = ttk.Frame(disk_frame)
        self.disks_frame.pack(fill="both", expand=True, padx=8, pady=8)

        gpu_frame = ttk.LabelFrame(self.root, text="GPU")
        gpu_frame.pack(fill="x", **pad)
        ttk.Label(
            gpu_frame,
            text="Not enabled yet - ask to add NVIDIA/AMD/Intel GPU support.",
            foreground="#888",
            wraplength=320,
        ).pack(anchor="w", padx=8, pady=8)

        ttk.Button(self.root, text="Hide to tray", command=self.hide_window).pack(pady=(0, 8))

    def _ensure_core_rows(self, n: int):
        while len(self._core_widgets) < n:
            i = len(self._core_widgets)
            row = ttk.Frame(self.cores_frame)
            row.pack(fill="x", pady=1)
            ttk.Label(row, text=f"Core {i}", width=8).pack(side="left")
            pb = ttk.Progressbar(row, maximum=100)
            pb.pack(side="left", fill="x", expand=True, padx=(4, 4))
            var = tk.StringVar(value="0%")
            ttk.Label(row, textvariable=var, width=5).pack(side="left")
            self._core_widgets.append((pb, var))

    def _ensure_disk_rows(self, disks: List["sysstats.DiskStats"]):
        for d in disks:
            if d.mountpoint in self._disk_widgets:
                continue
            row = ttk.Frame(self.disks_frame)
            row.pack(fill="x", pady=3)
            label = ttk.Label(row, text=f"{d.device} ({d.mountpoint})", width=20, anchor="w")
            label.pack(side="left")
            pb = ttk.Progressbar(row, maximum=100)
            pb.pack(side="left", fill="x", expand=True, padx=(4, 4))
            var = tk.StringVar(value="0%")
            ttk.Label(row, textvariable=var, width=5).pack(side="left")
            self._disk_widgets[d.mountpoint] = (label, pb, var)

    # ------------------------------------------------------- tray icon

    def _build_tray_icon(self) -> pystray.Icon:
        image = make_icon_image(0)
        menu = pystray.Menu(
            pystray.MenuItem("Show Stats", self._on_show, default=True),
            pystray.MenuItem("Refresh now", self._on_refresh_now),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", self._on_quit),
        )
        return pystray.Icon("pc_stats_monitor", image, "PC Stats Monitor", menu)

    # Menu callbacks run on pystray's own thread - hop back onto the
    # Tkinter thread via root.after(0, ...) before touching any widgets.
    def _on_show(self, icon, item):
        self.root.after(0, self.show_window)

    def _on_refresh_now(self, icon, item):
        self.root.after(0, self.update_stats)

    def _on_quit(self, icon, item):
        icon.stop()
        self.root.after(0, self._shutdown_and_destroy)

    def _shutdown_and_destroy(self):
        self._cancel_keypad_timer()
        if self._status_led_brightness_job is not None:
            try:
                self.root.after_cancel(self._status_led_brightness_job)
            except Exception:
                pass
            self._status_led_brightness_job = None
        self._disconnect_device()
        self.root.destroy()

    def show_window(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def hide_window(self):
        self.root.withdraw()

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
        # A silent startup auto-detect can spend a couple of seconds
        # probing real serial ports before it gives up. Rather than block
        # a manual click during that window (which used to be silently
        # swallowed), every call here starts a fresh, authoritative
        # attempt and tags it with a generation number - whichever
        # attempt is newest wins, and any earlier attempt's result is
        # simply discarded when it eventually arrives.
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
            # A newer attempt has since started (e.g. the user clicked
            # Connect while a silent auto-detect was still probing ports) -
            # this result is stale, drop it without touching any state.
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
            self.device_panel = DevicePanel(self.device)
            snap = sysstats.get_snapshot()
            disk = _primary_disk(snap)
            try:
                self.device_panel.setup(
                    _disk_label_for_panel(disk) if disk else "DISK",
                    status_led_brightness=self._status_led_brightness.get(),
                )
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
        if self.device_panel is not None:
            try:
                self.device_panel.clear()
            except Exception:
                pass
        if self.device is not None:
            try:
                self.device.close()
            except Exception:
                pass
        self.device = None
        self.device_panel = None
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

    # -------------------------------------------------- status LED brightness

    def _on_status_led_brightness_changed(self, value_str: str):
        # ttk.Scale calls this on every drag tick with the new value as a
        # string - update the "NN%" label immediately, but debounce the
        # actual device write so dragging the slider doesn't flood the
        # serial link with one packet per pixel of motion.
        try:
            value = int(round(float(value_str)))
        except ValueError:
            value = self._status_led_brightness.get()
        self.status_led_brightness_label_var.set(f"{value}%")

        if self._status_led_brightness_job is not None:
            try:
                self.root.after_cancel(self._status_led_brightness_job)
            except Exception:
                pass
        self._status_led_brightness_job = self.root.after(80, self._apply_status_led_brightness)

    def _apply_status_led_brightness(self):
        self._status_led_brightness_job = None
        if self.device_panel is not None and self.device_panel.is_built:
            try:
                self.device_panel.set_status_led_gradient(self._status_led_brightness.get())
            except (CFA039xxError, CFA039xxTimeout) as exc:
                self._handle_device_error(exc)

    # ---------------------------------------------- keypad color rotation

    def _on_keypad_pause_toggle(self):
        if self._keypad_paused.get():
            self._apply_keypad_off()
        else:
            # Resume: start a fresh cycle from CPU rather than picking up
            # mid-cycle, so the order is always predictable after a pause.
            self._keypad_phase_index = 0
            self._keypad_key_index = 0
            self._keypad_mode = "wipe"
            self._keypad_off_applied = False
            self._restart_keypad_timer(delay_ms=200)

    def _apply_keypad_off(self):
        if self.device_panel is not None and self.device_panel.is_built and not self._keypad_off_applied:
            try:
                self.device_panel.set_keypad_color(0, 0, 0)
                self._keypad_off_applied = True
            except (CFA039xxError, CFA039xxTimeout) as exc:
                self._handle_device_error(exc)

    def _restart_keypad_timer(self, delay_ms: int = 100):
        self._cancel_keypad_timer()
        self._keypad_rotation_timer = self.root.after(delay_ms, self._keypad_rotation_tick)

    def _cancel_keypad_timer(self):
        if self._keypad_rotation_timer is not None:
            try:
                self.root.after_cancel(self._keypad_rotation_timer)
            except Exception:
                pass
            self._keypad_rotation_timer = None

    def _keypad_rotation_tick(self):
        if self._keypad_paused.get():
            self._apply_keypad_off()
            self._keypad_rotation_timer = self.root.after(500, self._keypad_rotation_tick)
            return

        if self.device_panel is None or not self.device_panel.is_built:
            self._keypad_rotation_timer = self.root.after(500, self._keypad_rotation_tick)
            return

        self._keypad_off_applied = False
        snap = self._last_snapshot
        if snap is None:
            self._keypad_rotation_timer = self.root.after(300, self._keypad_rotation_tick)
            return

        if self._keypad_mode == "wipe":
            if self._keypad_key_index == 0:
                # Starting a new phase's wipe - lock in this phase's
                # color for the whole wipe+hold so it doesn't shift
                # mid-wipe if the stat changes between steps.
                disk = _primary_disk(snap)
                # Fixed order: CPU -> RAM -> Disk.
                phases = [snap.cpu_percent, snap.ram.percent, disk.percent if disk else 0.0]
                pct = phases[self._keypad_phase_index]
                self._keypad_phase_color = color_for_percent(pct)

            key_bit = KEYPAD_KEY_ORDER[self._keypad_key_index]
            try:
                self.device_panel.set_keypad_key_color(key_bit, *self._keypad_phase_color)
            except (CFA039xxError, CFA039xxTimeout) as exc:
                self._handle_device_error(exc)
                self._keypad_rotation_timer = self.root.after(1000, self._keypad_rotation_tick)
                return

            self._keypad_key_index += 1
            if self._keypad_key_index >= len(KEYPAD_KEY_ORDER):
                # Full wipe done - every key is now lit in this phase's
                # color. Hold there for a beat before the next phase
                # starts wiping its own color across.
                self._keypad_mode = "hold"
                delay = KEYPAD_HOLD_MS
            else:
                delay = KEYPAD_STEP_MS
        else:  # "hold" - this phase's wipe finished; move on to the next phase
            self._keypad_key_index = 0
            self._keypad_mode = "wipe"
            self._keypad_phase_index += 1
            if self._keypad_phase_index >= 3:
                self._keypad_phase_index = 0
                delay = KEYPAD_CYCLE_PAUSE_MS
            else:
                delay = KEYPAD_STEP_MS

        self._keypad_rotation_timer = self.root.after(delay, self._keypad_rotation_tick)

    # ------------------------------------------------------- updating

    def _schedule_update(self):
        try:
            self.update_stats()
        finally:
            self.root.after(UPDATE_INTERVAL_MS, self._schedule_update)

    def update_stats(self):
        snap = sysstats.get_snapshot()
        self._last_snapshot = snap
        disk = _primary_disk(snap)
        primary_disk_pct = disk.percent if disk else 0.0

        self.icon.icon = make_icon_image(snap.cpu_percent)
        self.icon.title = (
            f"CPU {snap.cpu_percent:.0f}%  |  RAM {snap.ram.percent:.0f}%  |  Disk {primary_disk_pct:.0f}%"
        )

        if self.device_panel is not None and self.device_panel.is_built:
            try:
                self.device_panel.update(snap.cpu_percent, snap.ram.percent, primary_disk_pct)
            except (CFA039xxError, CFA039xxTimeout) as exc:
                self._handle_device_error(exc)

        self.cpu_var.set(f"{snap.cpu_percent:.1f}%")
        self.cpu_pb["value"] = snap.cpu_percent

        self._ensure_core_rows(len(snap.cpu_per_core))
        for i, pct in enumerate(snap.cpu_per_core):
            pb, var = self._core_widgets[i]
            pb["value"] = pct
            var.set(f"{pct:.0f}%")

        ram = snap.ram
        self.ram_var.set(f"{ram.used_gb:.1f} GB / {ram.total_gb:.1f} GB  ({ram.percent:.1f}%)")
        self.ram_pb["value"] = ram.percent

        self._ensure_disk_rows(snap.disks)
        for d in snap.disks:
            label, pb, var = self._disk_widgets[d.mountpoint]
            label.config(text=f"{d.device} ({d.mountpoint})  {d.used_gb:.0f}/{d.total_gb:.0f} GB")
            pb["value"] = d.percent
            var.set(f"{d.percent:.0f}%")

    def run(self):
        self.root.mainloop()


def main():
    app = StatsApp()
    app.run()


if __name__ == "__main__":
    main()
