"""
device_panel.py

Renders CPU / RAM / Disk stats onto a physical CFA039xx-N-VDNT display
using its built-in Progress Bar graphics objects (command 51) - each one
is a self-contained labeled bar that already knows how to show a
"LABEL  NN%" value, so no manual text layout is needed here.

Uses the same cfa039xx.py driver as the CFA039xx teleprompter project.
"""

from __future__ import annotations

from typing import Dict, Optional

from cfa039xx import (
    CFA039xx,
    DISPLAY_WIDTH,
    STATUS_LED_ONBOARD_ALL,
    STYLE_BORDER_A,
    STYLE_CONTROL_A,
    STYLE_CONTROL_B,
    STYLE_FILL_A,
    STYLE_TEXT_A,
    STYLE_TEXT_B,
    rgb_to_565,
)
from icon import GREEN, RED, YELLOW, color_for_percent  # reuse the same green/yellow/red palette as the tray icon

MARGIN_X = 8
MARGIN_TOP = 6
BAR_HEIGHT = 32
BAR_GAP = 5

CPU_ID, RAM_ID, DISK_ID = 1, 2, 3

BG_COLOR = rgb_to_565(10, 10, 16)
WIDGET_FILL = rgb_to_565(28, 28, 38)
WIDGET_BORDER = rgb_to_565(60, 60, 78)
TRACK_COLOR = rgb_to_565(50, 50, 62)
TEXT_COLOR = rgb_to_565(255, 255, 255)

# The module's 4 onboard status LEDs sit in a vertical strip on the left
# side of the module. Per Aaron's request they show a fixed decorative
# gradient - red at the top, green at the bottom, with a yellow/orange
# blend in between - independent of the CPU/RAM/Disk keypad rotation.
STATUS_LED_COUNT = 4


def _lerp_color(c1: tuple, c2: tuple, t: float) -> tuple:
    return tuple(round(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))


def _status_led_gradient_color(index: int, count: int = STATUS_LED_COUNT) -> tuple:
    """index 0 = topmost LED, index (count - 1) = bottommost LED. Blends
    RED -> YELLOW -> GREEN top to bottom so the middle LEDs land on a
    warm orange/yellow rather than a muddy direct red-green mix."""
    t = index / (count - 1)
    if t <= 0.5:
        return _lerp_color(RED, YELLOW, t / 0.5)
    return _lerp_color(YELLOW, GREEN, (t - 0.5) / 0.5)


class DevicePanel:
    """Owns the three progress-bar objects (CPU/RAM/Disk) on the module
    and knows how to build them once, then cheaply update just their
    values (and, only when it actually changes, their fill color) every
    tick."""

    def __init__(self, device: CFA039xx):
        self.device = device
        self._built = False
        self._last_colors: Dict[int, int] = {}

    def setup(self, disk_label: str, status_led_brightness: float = 100.0):
        d = self.device
        d.set_default_font_size(20)
        d.set_background_color(BG_COLOR)

        # Default style applies to every object created after this point,
        # until overridden per-object - set it once before creating the
        # three bars.
        d.set_object_style_color(0, STYLE_FILL_A, WIDGET_FILL)
        d.set_object_style_color(0, STYLE_BORDER_A, WIDGET_BORDER)
        d.set_object_style_color(0, STYLE_TEXT_A, TEXT_COLOR)
        d.set_object_style_color(0, STYLE_TEXT_B, TEXT_COLOR)
        d.set_object_style_color(0, STYLE_CONTROL_A, TRACK_COLOR)
        d.set_object_style_color(0, STYLE_CONTROL_B, rgb_to_565(*color_for_percent(0)))

        width = DISPLAY_WIDTH - 2 * MARGIN_X
        y = MARGIN_TOP
        d.new_progress_bar(CPU_ID, MARGIN_X, y, width, BAR_HEIGHT, "CPU", value=0)
        y += BAR_HEIGHT + BAR_GAP
        d.new_progress_bar(RAM_ID, MARGIN_X, y, width, BAR_HEIGHT, "RAM", value=0)
        y += BAR_HEIGHT + BAR_GAP
        d.new_progress_bar(DISK_ID, MARGIN_X, y, width, BAR_HEIGHT, disk_label, value=0)

        d.flush_display()
        self._last_colors = {CPU_ID: None, RAM_ID: None, DISK_ID: None}
        self._built = True
        self.set_status_led_gradient(status_led_brightness)

    @property
    def is_built(self) -> bool:
        return self._built

    def update(self, cpu_percent: float, ram_percent: float, disk_percent: Optional[float]):
        if not self._built:
            return
        d = self.device
        for obj_id, pct in ((CPU_ID, cpu_percent), (RAM_ID, ram_percent), (DISK_ID, disk_percent)):
            if pct is None:
                continue
            d.set_progress_bar_value(obj_id, pct)
            color = rgb_to_565(*color_for_percent(pct))
            if self._last_colors.get(obj_id) != color:
                d.set_object_style_color(obj_id, STYLE_CONTROL_B, color)
                self._last_colors[obj_id] = color
        d.flush_display()

    def clear(self):
        if not self._built:
            return
        for obj_id in (CPU_ID, RAM_ID, DISK_ID):
            try:
                self.device.remove_object(obj_id)
            except Exception:
                pass
        try:
            self.set_keypad_color(0, 0, 0)
        except Exception:
            pass
        try:
            self.device.set_keypad_led_color(0, 0, 0, keypad_mask=0x00, status_led_mask=STATUS_LED_ONBOARD_ALL)
        except Exception:
            pass
        self._built = False

    def set_keypad_color(self, r: int, g: int, b: int):
        """Set all six keypad key LEDs to one solid color at once - used
        to turn the keypad off (see clear()) and while rotation is
        paused (see tray_app.py)."""
        self.device.set_keypad_led_color(r, g, b)

    def set_keypad_key_color(self, key_mask: int, r: int, g: int, b: int):
        """Set just the keypad key(s) selected by `key_mask` to a color,
        leaving every other key's current color untouched (per command
        14's semantics) - used to build the one-key-at-a-time rolling
        color-wipe effect in tray_app.py."""
        self.device.set_keypad_led_color(r, g, b, keypad_mask=key_mask)

    def set_status_led_gradient(self, brightness_percent: float = 100.0):
        """Light the 4 onboard status LEDs (left side of the module) as a
        fixed top-to-bottom red -> yellow -> green gradient. Static and
        independent of the CPU/RAM/Disk keypad rotation.

        `brightness_percent` (0-100) scales the gradient's R/G/B values
        down together - the module's LED Control command has no separate
        brightness byte for individually-colored RGB LEDs, so dimming is
        done the same way any RGB LED is dimmed: send a proportionally
        darker color. 0 turns the LEDs fully off; 100 is full brightness.
        Called once by setup() (with whatever brightness was last set in
        the UI) and again any time the brightness control changes."""
        scale = max(0.0, min(100.0, brightness_percent)) / 100.0
        for index in range(STATUS_LED_COUNT):
            r, g, b = _status_led_gradient_color(index)
            r, g, b = round(r * scale), round(g * scale), round(b * scale)
            self.device.set_keypad_led_color(r, g, b, keypad_mask=0x00, status_led_mask=(1 << index))
