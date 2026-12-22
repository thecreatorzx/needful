"""Draws the app icons (a bold N over a thin 'day line', off-white on the app's teal) into the phone and laptop folders.
A development tool, not part of the app: needs Pillow, which the app's own environment does not have. Run it with a Python that has Pillow:
    python3 scripts/make_icons.py
The artwork stays inside the central 60% so a round or squircle mask on Android never cuts it."""
from pathlib import Path

from PIL import Image, ImageDraw

TEAL, PAPER = (31, 111, 102), (243, 244, 241)
ROOT = Path(__file__).resolve().parents[1]
FOLDERS = [ROOT / "cloud/app", ROOT / "src/needful/api/web/static"]


def draw(size: int) -> Image.Image:
    k = 4                                   # draw large, then shrink: smooth edges without anti-alias code
    s = size * k
    u = s / 512
    img = Image.new("RGB", (s, s), TEAL)
    d = ImageDraw.Draw(img)
    p = lambda pts: [(x * u, y * u) for x, y in pts]
    d.rectangle([150 * u, 130 * u, 200 * u, 330 * u], fill=PAPER)                      # N: left stem
    d.rectangle([312 * u, 130 * u, 362 * u, 330 * u], fill=PAPER)                      # N: right stem
    d.polygon(p([(150, 130), (205, 130), (362, 330), (307, 330)]), fill=PAPER)         # N: diagonal
    track = tuple(round(t + (q - t) * 0.35) for t, q in zip(TEAL, PAPER))              # the day line: a faint track ...
    d.rounded_rectangle([150 * u, 385 * u, 362 * u, 413 * u], radius=14 * u, fill=track)
    d.rounded_rectangle([150 * u, 385 * u, 300 * u, 413 * u], radius=14 * u, fill=PAPER)   # ... mostly filled, with a knob at the end
    d.ellipse([(300 - 24) * u, (399 - 24) * u, (300 + 24) * u, (399 + 24) * u], fill=PAPER)
    return img.resize((size, size), Image.LANCZOS)


if __name__ == "__main__":
    for size in (180, 192, 512):
        img = draw(size)
        for folder in FOLDERS:
            img.save(folder / f"icon-{size}.png", optimize=True)
    print("wrote icon-180/192/512.png to", ", ".join(str(f.relative_to(ROOT)) for f in FOLDERS))
