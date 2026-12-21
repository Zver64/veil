"""The app icon, drawn in code: a shield, green while redacting, orange in direct mode, red on error."""

from __future__ import annotations

from PIL import Image, ImageDraw

COLORS = {"on": (31, 138, 59), "direct": (211, 84, 0), "loading": (138, 138, 138), "error": (192, 57, 43)}


def image(status: str = "on", size: int = 64) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = size / 64
    shield = [(32 * s, 4 * s), (56 * s, 13 * s), (54 * s, 36 * s), (32 * s, 60 * s), (10 * s, 36 * s), (8 * s, 13 * s)]
    d.polygon(shield, fill=COLORS.get(status, COLORS["loading"]))
    d.line([(21 * s, 32 * s), (29 * s, 41 * s), (44 * s, 23 * s)], fill=(255, 255, 255), width=max(2, int(5 * s)))
    return img
