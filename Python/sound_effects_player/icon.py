"""
icon.py

Generates the tray icon: a simple speaker glyph, colored green while a
sound is actively playing and gray while idle, so there's an at-a-glance
signal even with the window hidden. Kept separate so it's unit-testable
without needing an actual system tray.
"""

from __future__ import annotations

from PIL import Image, ImageDraw

ICON_SIZE = 64

IDLE_COLOR = (150, 150, 160)
PLAYING_COLOR = (46, 204, 113)


def make_icon_image(playing: bool, size: int = ICON_SIZE) -> Image.Image:
    color = PLAYING_COLOR if playing else IDLE_COLOR
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Speaker body (a rectangle + triangle "cone").
    cx, cy = size * 0.32, size * 0.5
    body_w, body_h = size * 0.18, size * 0.28
    draw.rectangle(
        [cx - body_w, cy - body_h / 2, cx, cy + body_h / 2],
        fill=color,
    )
    draw.polygon(
        [
            (cx, cy - body_h / 2),
            (cx + size * 0.22, cy - size * 0.22),
            (cx + size * 0.22, cy + size * 0.22),
            (cx, cy + body_h / 2),
        ],
        fill=color,
    )

    # Sound-wave arcs, only drawn while playing.
    if playing:
        for i, r in enumerate((0.08, 0.16, 0.24)):
            bbox = [
                cx + size * 0.20 - size * r,
                cy - size * r,
                cx + size * 0.20 + size * r,
                cy + size * r,
            ]
            draw.arc(bbox, start=-40, end=40, fill=color, width=3)

    return img
