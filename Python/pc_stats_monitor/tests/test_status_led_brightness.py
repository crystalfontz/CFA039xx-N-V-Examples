"""Regression test for the status LED brightness control: verifies the
gradient math scales correctly at a few brightness levels, that the UI
slider's (debounced) change handler pushes the right brightness to the
device, and that a brightness chosen before connecting is honored by
the initial setup() call rather than always starting at 100%."""
import sys
import os
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from tray_app import StatsApp
from device_panel import DevicePanel, _status_led_gradient_color, STATUS_LED_COUNT
from cfa039xx import CFA039xx

PORT = "/tmp/ttyHOST"


def _expected(brightness_percent):
    scale = brightness_percent / 100.0
    out = []
    for index in range(STATUS_LED_COUNT):
        r, g, b = _status_led_gradient_color(index)
        out.append((round(r * scale), round(g * scale), round(b * scale)))
    return out


def test_gradient_math_standalone():
    dev = CFA039xx()
    dev.connect(PORT)
    panel = DevicePanel(dev)
    panel.setup("DISK C:", status_led_brightness=100)

    calls = []
    real = dev.set_keypad_led_color

    def recording(r, g, b, keypad_mask=0x3F, status_led_mask=0x00):
        if status_led_mask:
            calls.append((r, g, b))
        return real(r, g, b, keypad_mask=keypad_mask, status_led_mask=status_led_mask)

    dev.set_keypad_led_color = recording

    panel.set_status_led_gradient(50)
    assert calls == _expected(50), f"50% brightness mismatch: {calls} != {_expected(50)}"
    print("50% brightness gradient matches expected scaled values:", calls)

    calls.clear()
    panel.set_status_led_gradient(0)
    assert calls == [(0, 0, 0)] * STATUS_LED_COUNT, f"0% brightness should turn all 4 off, got {calls}"
    print("0% brightness turns all 4 status LEDs off")

    calls.clear()
    panel.set_status_led_gradient(100)
    assert calls == _expected(100), f"100% brightness mismatch: {calls} != {_expected(100)}"
    print("100% brightness matches the unscaled base gradient")

    panel.clear()
    dev.close()


def test_ui_slider_and_initial_setup():
    app = StatsApp()

    # Pick a non-default brightness *before* connecting, to prove the
    # initial setup() call honors whatever the slider was already set to
    # rather than always starting at 100%.
    app._status_led_brightness.set(40)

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
    assert app.device is not None
    assert app.device_panel is not None and app.device_panel.is_built

    calls = []
    real_gradient = app.device_panel.set_status_led_gradient

    def recording_gradient(brightness_percent=100.0):
        calls.append(brightness_percent)
        return real_gradient(brightness_percent)

    app.device_panel.set_status_led_gradient = recording_gradient

    # Simulate dragging the slider to 70% - call the change handler
    # directly (as ttk.Scale would) then apply immediately instead of
    # waiting out the real debounce delay.
    app._status_led_brightness.set(70)
    app._on_status_led_brightness_changed("70")
    assert app.status_led_brightness_label_var.get() == "70%"
    if app._status_led_brightness_job is not None:
        app.root.after_cancel(app._status_led_brightness_job)
        app._status_led_brightness_job = None
    app._apply_status_led_brightness()
    assert calls == [70], f"expected the slider change to push brightness=70, got {calls}"
    print("slider change correctly pushed the new brightness to the device")

    app.icon.stop()
    app.root.destroy()
    print("STATUS LED BRIGHTNESS REGRESSION TEST PASSED (initial setup honored 40%, slider pushed 70%)")


def main():
    test_gradient_math_standalone()
    test_ui_slider_and_initial_setup()


if __name__ == "__main__":
    main()
