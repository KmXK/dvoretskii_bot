from io import BytesIO
from pathlib import Path
from random import Random

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

_FONT = Path(__file__).resolve().parents[2] / "assets/recap/RobotoCondensed-Italic.ttf"


def avatar_announcement(name: str) -> str:
    from steward.helpers.morphy import morph

    name = " ".join(name.split()) or "Участник"
    if name.isalpha() and name.istitle():
        for parse in morph.parse(name):
            if "Name" in parse.tag and parse.is_known and (form := parse.inflect({"gent"})):
                name = form.word.capitalize()
                break
    return f"У {name} новая ава!"


def render_avatar_story(image: Image.Image, announcement: str) -> bytes:
    """Frame the whole photograph and leave room for Telegram's story controls."""
    photo = ImageOps.exif_transpose(image).convert("RGB")
    tint = photo.resize((1, 1), Image.Resampling.BOX)
    gradient = Image.linear_gradient("L").resize((1080, 1920))
    warm_tint = Image.blend(tint, Image.new("RGB", (1, 1), "#d69c77"), 0.53)
    canvas = ImageOps.colorize(gradient, "#f5e4ce", warm_tint.getpixel((0, 0))).convert("RGBA")

    confetti = ImageDraw.Draw(canvas)
    rng = Random(31)
    for _ in range(72):
        x, y = rng.randrange(canvas.width), rng.randrange(canvas.height)
        dx, dy = rng.choice((-12, -9, 8, 14)), rng.randrange(9, 24)
        color = rng.choice(("#c96446", "#997339", "#f7e9bf", "#518477", "#d19181"))
        confetti.polygon([(x, y), (x + 5, y - 2), (x + dx + 5, y + dy),
                          (x + dx, y + dy + 2)], fill=color)

    photo = ImageOps.contain(photo, (824, 950), Image.Resampling.LANCZOS)
    card = Image.new("RGBA", (max(840, photo.width + 66), photo.height + 188), "#fffaf2")
    card.paste(photo, ((card.width - photo.width) // 2, 33))
    draw = ImageDraw.Draw(card)
    font = ImageFont.truetype(str(_FONT), 63)
    available = card.width - 44
    while font.getlength(announcement) > available and font.size > 34:
        font = font.font_variant(size=font.size - 2)
    if font.getlength(announcement) > available:
        name = announcement.removeprefix("У ").removesuffix(" новая ава!")
        while name and font.getlength(f"У {name}… новая ава!") > available:
            name = name[:-1]
        announcement = f"У {name}… новая ава!"
    draw.text((card.width / 2, photo.height + 103), announcement,
              font=font, anchor="mm", fill="#393128")

    card = card.rotate(3, Image.Resampling.BICUBIC, expand=True)
    left = (canvas.width - card.width) // 2
    top = (canvas.height - card.height) // 2
    shadow = Image.new("L", canvas.size)
    shadow.paste(card.getchannel("A").point(lambda alpha: alpha // 3), (left + 6, top + 20))
    canvas.paste("#463325", mask=shadow.filter(ImageFilter.GaussianBlur(24)))
    canvas.alpha_composite(card, (left, top))
    output = BytesIO()
    canvas.convert("RGB").save(output, "JPEG", quality=91)
    return output.getvalue()
