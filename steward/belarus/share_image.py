from datetime import date
from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

from steward.data.models.belarus import BelarusGuess


def distance(meters: int) -> str:
    if meters < 1000:
        return f"{meters} м"
    return f"{meters / 1000:.1f}".removesuffix(".0").replace(".", ",") + " км"


def render_daily_result(day: date, guesses: tuple[BelarusGuess, ...]) -> bytes:
    image = Image.new("RGB", (880, 580), "#181a1b")
    draw = ImageDraw.Draw(image)
    title = ImageFont.truetype("DejaVuSans-Bold.ttf", 37)
    score_font = ImageFont.truetype("DejaVuSans-Bold.ttf", 72)
    body = ImageFont.truetype("DejaVuSans.ttf", 29)
    small = ImageFont.truetype("DejaVuSans.ttf", 24)
    gold, muted, white = "#e7bb72", "#bec3bd", "#f5f4ed"

    draw.text((48, 36), "Беларусь дня", font=title, fill=white)
    draw.text((832, 46), day.strftime("%d.%m.%Y"), font=small, fill=muted, anchor="rt")
    score = sum(guess.points for guess in guesses)
    draw.text((48, 99), f"{score:,}".replace(",", " "), font=score_font, fill=gold)
    draw.text((832, 139), "из 3 000 очков", font=body, fill=white, anchor="rt")

    for number, guess in enumerate(guesses, 1):
        y = 207 + 85 * (number - 1)
        draw.text((48, y), f"Раунд {number}", font=body, fill=white)
        draw.text((832, y + 6), f"{distance(guess.distance_m)}  ·  {guess.points} очк.",
                  font=small, fill=muted, anchor="rt")
        bar_y = y + 47
        draw.rounded_rectangle((48, bar_y, 832, bar_y + 9), radius=4, fill="#363b39")
        filled = round(784 * guess.points / 1000)
        if filled:
            draw.rounded_rectangle((48, bar_y, 48 + filled, bar_y + 9), radius=4, fill=gold)

    closest = min(guesses, key=lambda g: g.distance_m)
    draw.rounded_rectangle((36, 477, 844, 546), radius=16, fill="#293b32")
    draw.text((59, 498), "Ближайшая метка", font=body, fill=white, anchor="lt")
    draw.text((820, 498), distance(closest.distance_m), font=body, fill="#a5e0b0", anchor="rt")
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()
