"""
icon.py

Generates the tray icon image: a ring that fills up (like a battery/meter)
based on current CPU load, colored green/yellow/red by threshold. Kept
separate from tray_app.py so it can be unit-tested without needing an
actual system tray or display.
"""

from __future__ import annotations

from PIL import Image, ImageDraw

ICON_SIZE = 64
_PAD = 5
_RING_WIDTH = 6

GREEN = (46, 204, 113)
YELLOW = (241, 196, 15)
RED = (231, 76, 60)


def color_for_percent(percent: float) -> tuple:
    if percent < 50:
        return GREEN
    if percent < 80:
        return YELLOW
    return RED


def make_icon_image(percent: float, size: int = ICON_SIZE) -> Image.Image:
    """A ring outline with a bottom-up fill proportional to `percent`,
    colored by load threshold. Renders crisply at typical tray sizes
    (16-32px) because it's drawn at a larger size and let the OS/tray
    backend downscale it."""
    percent = max(0.0, min(100.0, percent))
    color = color_for_percent(percent)

    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse([_PAD, _PAD, size - _PAD, size - _PAD], fill=255)

    fill_layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    fill_height = (size - 2 * _PAD) * (percent / 100.0)
    top = size - _PAD - fill_height
    ImageDraw.Draw(fill_layer).rectangle([0, top, size, size], fill=color + (255,))

    img = Image.composite(fill_layer, img, mask)
    ImageDraw.Draw(img).ellipse(
        [_PAD, _PAD, size - _PAD, size - _PAD],
        outline=(255, 255, 255, 255),
        width=_RING_WIDTH,
    )
    return img
