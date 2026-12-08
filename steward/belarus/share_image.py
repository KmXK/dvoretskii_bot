from datetime import date
from io import BytesIO

from PIL import Image, ImageDraw, ImageFont


def distance(meters: int) -> str:
    if meters < 1000:
        return f"{meters} м"
    return f"{meters / 1000:.1f}".removesuffix(".0").replace(".", ",") + " км"


def draw_compass(draw: ImageDraw.ImageDraw, x: int, y: int) -> None:
    for radius in (58, 68):
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), outline="#658278", width=2)
    for dx, dy, length in ((0, -1, 84), (1, 0, 60), (0, 1, 84), (-1, 0, 60)):
        tip = (x + dx * length, y + dy * length)
        draw.polygon([(x, y), (x - dy * 12, y + dx * 12), tip], fill="#e8c67d")
        draw.polygon([(x, y), (x + dy * 12, y - dx * 12), tip], fill="#96a78e")


def render_daily_result(day: date, score: int, distances_m: tuple[int, ...]) -> bytes:
    pine, cream, gold = "#183c34", "#faf4e5", "#f2cd84"
    image = Image.new("RGB", (880, 710), cream)
    draw = ImageDraw.Draw(image)
    title_font = ImageFont.truetype("DejaVuSerif-Bold.ttf", 50)
    score_font = ImageFont.truetype("DejaVuSans-Bold.ttf", 108)
    label_font = ImageFont.truetype("DejaVuSans.ttf", 30)
    value_font = ImageFont.truetype("DejaVuSans-Bold.ttf", 38)

    draw.rectangle((0, 0, 880, 318), fill=pine)
    draw.text((48, 39), "Беларусь дня", font=title_font, fill=cream, anchor="lt")
    draw.text((832, 54), day.strftime("%d.%m.%Y"), font=label_font, fill="#cee0cf", anchor="rt")
    draw.line((48, 112, 832, 112), fill="#537268", width=2)
    draw_compass(draw, 746, 215)

    draw.text((48, 145), "Общий счёт", font=label_font, fill="#cee0cf", anchor="lt")
    score_text = f"{score:,}".replace(",", " ")
    draw.text((44, 284), score_text, font=score_font, fill=gold, anchor="ls")
    after_score = 44 + draw.textlength(score_text, font=score_font) + 18
    draw.text((after_score, 282), "из 3 000", font=label_font, fill=cream, anchor="ls")

    draw.text((48, 357), "Ошибка по раундам", font=value_font, fill=pine, anchor="lt")
    for number, meters in enumerate(distances_m, 1):
        y = 418 + (number - 1) * 92
        draw.line((48, y, 832, y), fill="#cfc8b5", width=2)
        draw.text((48, y + 47), f"Раунд {number}", font=label_font, fill="#42584c", anchor="lm")
        draw.text((832, y + 45), distance(meters), font=value_font, fill=pine, anchor="rm")

    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()
