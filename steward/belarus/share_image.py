from datetime import date
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


_ASSETS = Path(__file__).resolve().parents[2] / "assets" / "belarus"
# Ink surfaces and brand accents from web/src/index.css, composed for an opaque PNG.
_INK = "#0C0D11"
_CARD = "#1C1F28"
_LINE = "#2A2E39"
_MUTED = "#8C93A0"
_GOLD = "#F2B85A"
_GOLD_SOFT = "#28221A"  # gold at 12% over ink


def distance(meters: int) -> str:
    if meters < 1000:
        return f"{meters} м"
    return f"{meters / 1000:.1f}".removesuffix(".0").replace(".", ",") + " км"


def _manrope(size: int, weight: int) -> ImageFont.FreeTypeFont:
    font = ImageFont.truetype(_ASSETS / "Manrope.ttf", size)
    font.set_variation_by_axes([weight])
    return font


def render_daily_result(day: date, score: int, distances_m: tuple[int, ...]) -> bytes:
    image = Image.new("RGB", (880, 660), _INK)
    draw = ImageDraw.Draw(image)
    label_font = ImageFont.truetype("DejaVuSans.ttf", 32)
    value_font = _manrope(40, 750)

    draw.rounded_rectangle((36, 30, 124, 118), radius=27, fill=_GOLD_SOFT)
    with Image.open(_ASSETS / "flag-mask.png") as flag:
        image.paste(_GOLD, (56, 50), flag)
    draw.text((148, 32), "Беларусь дня", font=_manrope(50, 800), fill="white", anchor="lt")
    draw.text((148, 91), day.strftime("%d.%m.%Y"), font=label_font, fill=_MUTED, anchor="lt")

    draw.rounded_rectangle((36, 147, 844, 329), radius=30, fill=_GOLD_SOFT, outline="#33302B", width=2)
    draw.text((72, 179), "Общий счёт", font=_manrope(34, 700), fill="white", anchor="lt")
    score_text = f"{score:,}".replace(",", " ")
    score_font = _manrope(92, 800)
    draw.text((68, 296), score_text, font=score_font, fill="white", anchor="ls")
    after_score = 68 + draw.textlength(score_text, font=score_font) + 18
    draw.text((after_score, 294), "/ 3 000", font=label_font, fill=_MUTED, anchor="ls")

    draw.rounded_rectangle((36, 355, 844, 630), radius=30, fill=_CARD, outline=_LINE, width=2)
    draw.text((72, 385), "Ошибка по раундам", font=_manrope(36, 750), fill="white", anchor="lt")
    for number, meters in enumerate(distances_m, 1):
        y = 462 + (number - 1) * 64
        if number > 1:
            draw.line((72, y - 32, 808, y - 32), fill=_LINE, width=2)
        draw.text((72, y), f"Раунд {number}", font=label_font, fill=_MUTED, anchor="lm")
        draw.text((808, y), distance(meters), font=value_font, fill="white", anchor="rm")

    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()
