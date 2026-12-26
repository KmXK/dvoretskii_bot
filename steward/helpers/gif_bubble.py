from math import cos, exp
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

BLUE = "#087aff"


def bubble_image(frame: Image.Image, text_only: bool) -> Image.Image:
    if text_only:
        bounds = ImageChops.invert(frame).getbbox()
        if bounds:
            frame = frame.crop(bounds)
        frame = ImageOps.colorize(frame.convert("L"), "white", BLUE)
    frame.thumbnail((606, 600), Image.Resampling.LANCZOS)
    px, py = (30, 21) if text_only else (12, 12)
    w, h = frame.width + 2 * px, frame.height + 2 * py
    r = min(40, h // 2, w // 2)
    mask = Image.new("L", ((w + 16) * 3, h * 3))
    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle((0, 0, w * 3 - 1, h * 3 - 1), r * 3, fill=255)
    draw.ellipse(((w - 48)*3, (h - 58)*3, (w + 15)*3, h*3), fill=255)
    draw.ellipse((w*3, (h - 64)*3, (w + 56)*3, (h - 2)*3), fill=0)
    bubble = Image.new("RGBA", (w + 16, h), BLUE if text_only else "white")
    bubble.paste(frame, (px, py))
    bubble.putalpha(mask.resize(bubble.size, Image.Resampling.LANCZOS))
    return bubble


def write_bubble(root: Path, page: int, frame: Image.Image, text_only: bool):
    bubble = bubble_image(frame, text_only)
    background = ImageOps.colorize(
        Image.linear_gradient("L").resize((768, 768)), "#fafcff", "#dce6f6"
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
        y = (768 + bubble.height) // 2 - h + round(38 * (1 - opacity))
        canvas = background.copy()
        alpha = tile.getchannel("A").point(lambda a: a * opacity)
        shadow = Image.new("L", canvas.size)
        shadow.paste(alpha, (x, y + 9))
        canvas.paste("#bdcde6", (0, 0, 768, 768), shadow.filter(ImageFilter.GaussianBlur(14)))
        canvas.paste(tile, (x, y), alpha)
        canvas.save(path, compress_level=1)
