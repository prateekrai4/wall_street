"""Draws windows/app.ico, the desktop shortcut's icon: green candles climbing under a rising arrow.

Run from the project folder (needs Pillow, which comes with Streamlit):
    .venv/bin/python windows/make_icon.py
"""

from pathlib import Path

from PIL import Image, ImageDraw

SIZE = 1024                      # drawn large, then scaled down so every size stays smooth
ICON_SIZES = [16, 24, 32, 48, 64, 128, 256]
BACKGROUND, GRID = (15, 23, 42), (51, 65, 85)
GREEN, RED, ARROW = (34, 197, 94), (239, 68, 68), (250, 204, 21)
OUT = Path(__file__).resolve().parent / "app.ico"


def draw() -> Image.Image:
    image = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(image)
    d.rounded_rectangle((32, 32, SIZE - 32, SIZE - 32), radius=180, fill=BACKGROUND)
    for y in (330, 530, 730):
        d.line((130, y, SIZE - 130, y), fill=GRID, width=10)

    # Candles: (centre x, open, close, low, high) in canvas pixels, y grows downwards; one small red dip
    candles = [(220, 800, 700, 840, 660), (370, 700, 610, 740, 570), (520, 610, 660, 690, 580),
               (670, 650, 470, 690, 430), (820, 470, 300, 510, 250)]
    for x, open_, close, low, high in candles:
        color = GREEN if close < open_ else RED
        d.line((x, high, x, low), fill=color, width=22)
        d.rectangle((x - 48, min(open_, close), x + 48, max(open_, close)), fill=color)

    # Rising arrow across the candles, ending in a head at the top right
    points = [(150, 760), (380, 560), (520, 640), (760, 330)]
    d.line(points, fill=ARROW, width=64, joint="curve")
    for x, y in points[:-1]:
        d.ellipse((x - 32, y - 32, x + 32, y + 32), fill=ARROW)
    d.polygon([(880, 180), (650, 250), (820, 410)], fill=ARROW)
    return image


def main():
    big = draw()
    images = [big.resize((s, s), Image.LANCZOS) for s in ICON_SIZES]
    images[-1].save(OUT, format="ICO", sizes=[(s, s) for s in ICON_SIZES], append_images=images[:-1])
    big.resize((256, 256), Image.LANCZOS).save(OUT.with_suffix(".png"))
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
