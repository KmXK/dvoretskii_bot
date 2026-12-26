from math import cos, exp
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageOps

BLUE = "#087aff"


def bubble_image(frame: Image.Image, text_only: bool) -> Image.Image:
    frame.thumbnail((606, 600), Image.Resampling.LANCZOS)
    px, py = (30, 21) if text_only else (12, 12)
    w, h = frame.width + 2 * px, frame.height + 2 * py
    r = min(40, h // 2, w // 2)
    mask = Image.new("L", ((w + 16) * 3, h * 3))
    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle((0, 0, w * 3 - 1, h * 3 - 1), r * 3, fill=255)
    draw.polygon([((w + x) * 3, (h + y) * 3) for x, y in (
        (-36, -34), (-2, -34), (-2, -25), (0, -16), (4, -9), (12, -2),
        (4, -2), (-8, -4), (-19, -9), (-36, -17),
    )], fill=255)
    bubble = Image.new("RGBA", (w + 16, h), BLUE if text_only else "white")
    bubble.paste(frame, (px, py))
    bubble.putalpha(mask.resize(bubble.size, Image.Resampling.LANCZOS))
    return bubble


def write_bubble(root: Path, page: int, frame: Image.Image, text_only: bool):
    bubble = bubble_image(frame, text_only)
    size = (768, max(352, bubble.height + 118 + bubble.height % 2))
    background = ImageOps.colorize(
        Image.linear_gradient("L").resize(size), "#fafcff", "#dce6f6"
    )
    for n in range(90):
        path = root / f"{page * 90 + n}.png"
        if 21 <= n < 81:
            path.hardlink_to(root / f"{page * 90 + 20}.png")
            continue
        t = n / 30
        scale = 1 - 0.88 * exp(-10 * t) * cos(13 * t)
        opacity = min(1, n / 4, (89 - n) / 8)
        if n >= 81:
            scale = 1 - 0.15 * (1 - opacity) ** 2
        w, h = (round(v * scale) for v in bubble.size)
        tile = bubble.resize((w, h), Image.Resampling.LANCZOS)
        x = (768 + bubble.width) // 2 - w
        y = (size[1] + bubble.height) // 2 - h + round(38 * (1 - opacity))
        canvas = background.copy()
        alpha = tile.getchannel("A").point(lambda a: a * opacity)
        shadow = Image.new("L", canvas.size)
        shadow.paste(alpha, (x, y + 9))
        canvas.paste("#bdcde6", (0, 0, *size), shadow.filter(ImageFilter.GaussianBlur(14)))
        canvas.paste(tile, (x, y), alpha)
        canvas.save(path, compress_level=1)
