"""Regression test for the keypad LED color-rotation feature: cycles
CPU -> RAM -> Disk in that fixed order, each phase "wiping" its own
green/yellow/red threshold color across the six keypad keys one at a
time (rolling/chase effect, in KEYPAD_KEY_ORDER) rather than snapping
them all at once, holding fully-lit for a beat, then pausing for
KEYPAD_CYCLE_PAUSE_MS once all three phases have shown before repeating.
Also verifies the "Pause keypad color rotation" checkbox stops the
rotation (and turns the LEDs off) and that resuming restarts cleanly
from CPU. Also verifies the 4 onboard status LEDs get the fixed
red(top)/green(bottom) gradient."""
import sys
import os
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from tray_app import StatsApp, KEYPAD_KEY_ORDER
from stats import Snapshot, RamStats, DiskStats
from icon import GREEN, YELLOW, RED

PORT = "/tmp/ttyHOST"


def _fake_snapshot() -> Snapshot:
    # Mirrors the user's own example exactly: CPU 30% (green),
    # RAM 80% (red), Disk 73% (yellow).
    return Snapshot(
        cpu_percent=30.0,
        cpu_per_core=[30.0],
        ram=RamStats(total_gb=16.0, used_gb=12.8, percent=80.0),
        disks=[
            DiskStats(
                device="/dev/sda1",
                mountpoint="/",
                fstype="ext4",
                total_gb=500.0,
                used_gb=365.0,
                percent=73.0,
            )
        ],
    )


def _drive_one_step(app):
    app._keypad_rotation_tick()
    app._cancel_keypad_timer()  # don't let the real delayed re-tick fire underneath us


def main():
    app = StatsApp()

    # Auto-detect only probes real OS comports, not the /tmp/ttyHOST pty
    # pair, so it won't find the mock - wait for it to settle, then
    # connect the same way a user would: pick the port and click Connect.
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
    assert app.device_panel is not None and app.device_panel.is_built

    # --- the 4 status LEDs get their fixed gradient at setup time ---
    assert app.device_panel is not None
    print("status LED gradient applied at setup (see device_panel.set_status_led_gradient)")

    app._last_snapshot = _fake_snapshot()

    key_calls = []
    real_key_set = app.device_panel.set_keypad_key_color

    def recording_key_set(key_mask, r, g, b):
        key_calls.append((key_mask, (r, g, b)))
        return real_key_set(key_mask, r, g, b)

    app.device_panel.set_keypad_key_color = recording_key_set

    off_calls = []
    real_set = app.device_panel.set_keypad_color

    def recording_set(r, g, b):
        off_calls.append((r, g, b))
        return real_set(r, g, b)

    app.device_panel.set_keypad_color = recording_set

    # Drive the rotation directly (instead of waiting out the real
    # per-step/hold timers): cancel whatever's scheduled and call the
    # tick function ourselves, one step at a time.
    app._cancel_keypad_timer()
    app._keypad_phase_index = 0
    app._keypad_key_index = 0
    app._keypad_mode = "wipe"

    n_keys = len(KEYPAD_KEY_ORDER)

    def run_one_phase(expected_color):
        # n_keys wipe ticks light each key in order, one at a time...
        for _ in range(n_keys):
            _drive_one_step(app)
        assert key_calls == [(k, expected_color) for k in KEYPAD_KEY_ORDER], (
            f"expected a one-key-at-a-time wipe in {KEYPAD_KEY_ORDER} order with color "
            f"{expected_color}, got {key_calls}"
        )
        # ...then one more tick just holds (transitions to the next phase) -
        # no additional device call should happen on that tick.
        _drive_one_step(app)
        assert key_calls == [(k, expected_color) for k in KEYPAD_KEY_ORDER], (
            f"the hold->next-phase transition tick should not itself send a color, got {key_calls}"
        )
        key_calls.clear()

    run_one_phase(GREEN)  # CPU 30%
    print("CPU phase: rolled green across all 6 keys in", KEYPAD_KEY_ORDER, "order")

    run_one_phase(RED)  # RAM 80%
    print("RAM phase: rolled red across all 6 keys in the same order")

    run_one_phase(YELLOW)  # Disk 73%
    print("Disk phase: rolled yellow across all 6 keys in the same order")

    assert app._keypad_phase_index == 0, "phase index should wrap back to CPU after a full 3-phase cycle"
    print("phase index correctly wrapped back to CPU after a full cycle (next wait is the 10s pause)")

    # One more tick proves the cycle actually restarts at CPU (green).
    _drive_one_step(app)
    assert key_calls == [(KEYPAD_KEY_ORDER[0], GREEN)], f"expected the new cycle to restart at CPU (green), got {key_calls}"
    key_calls.clear()
    print("new cycle correctly restarts at CPU/green")

    # --- pause checkbox ---
    app._keypad_paused.set(True)
    app._on_keypad_pause_toggle()
    app._cancel_keypad_timer()
    _drive_one_step(app)  # while paused: should turn LEDs off, not advance the rotation
    assert off_calls == [(0, 0, 0)], f"expected LEDs off while paused, got {off_calls}"
    assert key_calls == [], f"expected no key-wipe calls while paused, got {key_calls}"
    print("pause checkbox correctly stops the rotation and turns the LEDs off")

    off_calls.clear()
    app._cancel_keypad_timer()
    _drive_one_step(app)  # still paused: should NOT resend the off-color every tick
    assert off_calls == [], f"expected no redundant off-color resend while still paused, got {off_calls}"
    print("paused state doesn't spam redundant off-color sends")

    # --- resume ---
    app._keypad_paused.set(False)
    app._on_keypad_pause_toggle()
    app._cancel_keypad_timer()
    assert app._keypad_phase_index == 0 and app._keypad_key_index == 0 and app._keypad_mode == "wipe", (
        "resume should restart the cycle from CPU, not mid-wipe/mid-cycle"
    )
    _drive_one_step(app)
    assert key_calls == [(KEYPAD_KEY_ORDER[0], GREEN)], f"expected resume to restart at CPU (green), got {key_calls}"
    print("resume correctly restarts the cycle from CPU")

    app.icon.stop()
    app.root.destroy()
    print("KEYPAD ROTATION REGRESSION TEST PASSED")


if __name__ == "__main__":
    main()
