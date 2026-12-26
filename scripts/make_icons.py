"""Draws the app icons into the phone and laptop folders: an off-white N drawn in one stroke, whose last leg points at an amber dot
(the one thing you need next), on a teal gradient. The phone's opening animation (cloud/app/index.html) draws the same shape.
A development tool, not part of the app: needs Pillow. Run it with:
    uv run --with pillow python scripts/make_icons.py
"mark-*" are the plain icons (rounded corners, gradient); "mark-maskable-*" fill the square so Android can cut any shape; the art stays in the safe circle.
The maskable ones are one flat colour, the same as background_color in the phone's manifest: Android's start screen shows this icon cut to a circle on that
colour, so the circle disappears and the opening animation can carry on from it without a jump."""
from math import hypot
from pathlib import Path

from PIL import Image, ImageDraw

TOP, BOTTOM, FLAT, PAPER, AMBER = (40, 137, 123), (19, 76, 67), (28, 106, 94), (246, 247, 244), (245, 184, 65)
ROOT = Path(__file__).resolve().parents[1]
FOLDERS = [ROOT / "cloud/app", ROOT / "src/needful/api/web/static"]
STROKE = [(176, 356), (176, 172), (336, 356), (336, 248)]   # on a 512 grid; the same path as the opening animation
DOT = (336, 166, 36)


def draw(size: int, rounded: bool, flat: bool = False) -> Image.Image:
    s = 2048                                    # draw large, then shrink: smooth edges
    u = s / 512
    ramp = Image.linear_gradient("L").resize((s, s))
    img = Image.composite(Image.new("RGB", (s, s), BOTTOM), Image.new("RGB", (s, s), TOP), ramp).convert("RGBA")
    if flat:
        img = Image.new("RGBA", (s, s), FLAT)
    d = ImageDraw.Draw(img)
    k = u if flat else u * 1.25                 # nothing is cut off the plain icon, so its art can be larger
    at = lambda x, y: (s / 2 + (x - 256) * k, s / 2 + (y - 256) * k)
    pts, h = [at(x, y) for x, y in STROKE], 25 * k
    for (x1, y1), (x2, y2) in zip(pts, pts[1:]):   # each leg as an exact box, then round ends and corners
        n = hypot(x2 - x1, y2 - y1)
        ox, oy = (y1 - y2) / n * h, (x2 - x1) / n * h
        d.polygon([(x1 + ox, y1 + oy), (x2 + ox, y2 + oy), (x2 - ox, y2 - oy), (x1 - ox, y1 - oy)], fill=PAPER)
    for x, y in pts:
        d.ellipse([x - h, y - h, x + h, y + h], fill=PAPER)
    (x, y), r = at(*DOT[:2]), DOT[2] * k
    d.ellipse([x - r, y - r, x + r, y + r], fill=AMBER)
    if rounded:
        mask = Image.new("L", (s, s), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, s - 1, s - 1], radius=112 * u, fill=255)
        img.putalpha(mask)
    else:
        img = img.convert("RGB")
    return img.resize((size, size), Image.LANCZOS)


if __name__ == "__main__":
    for folder in FOLDERS:
        for size in (192, 512):
            draw(size, True).save(folder / f"mark-{size}.png", optimize=True)
            draw(size, False, flat=True).save(folder / f"mark-maskable-{size}.png", optimize=True)
        draw(180, False).save(folder / "mark-180.png", optimize=True)   # iPhone rounds it itself
    print("wrote mark icons to", ", ".join(str(f.relative_to(ROOT)) for f in FOLDERS))
