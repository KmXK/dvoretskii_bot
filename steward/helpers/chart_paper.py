"""Print-style chart layout, sized for a Telegram photo on a phone."""
from datetime import date
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from steward.helpers.analytics_tables import display_number

PAPER = "#F8F6EF"
INK = "#1A1D23"
MUTED = "#5E6269"
RULE = "#D2D1C9"
BLUE = "#254BCB"
COLORS = (BLUE, "#EE7948", "#14917D", "#E6B442", "#8364B3", "#9FC1DC",
          "#B03652", "#91A84D", "#674431", "#534E8E", "#CE7D98", "#445B61")
W, PAD = 1200, 64
RIGHT = W - PAD
FONT = Path(__file__).resolve().parents[2] / "assets/recap/GolosText.ttf"
WEEKDAYS = ("пн", "вт", "ср", "чт", "пт", "сб", "вс")


def number(value):
    return "—" if value is None else display_number(round(value, 2))


class Paper:
    def __init__(self, height):
        self.image = Image.new("RGB", (W, height), PAPER)
        self.draw = ImageDraw.Draw(self.image)
        self.fonts = {}

    def text(self, x, y, label, size, weight=500, color=INK, anchor="lm", width=W):
        text = " ".join(str(label).split())[:160]
        while True:
            if (size, weight) not in self.fonts:
                face = ImageFont.truetype(str(FONT), size)
                face.set_variation_by_axes([weight])
                self.fonts[size, weight] = face
            font = self.fonts[size, weight]
            if font.getlength(text) <= width or size <= 26:
                break
            size -= 3
        if font.getlength(text) > width:
            while text and font.getlength(text + "…") > width:
                text = text[:-1]
            text += "…"
        self.draw.text((x, y), text, color, font=font, anchor=anchor)
        return font.getlength(text)

    def header(self, title, context, period="", total=""):
        # Bow tie and the two shirt studs of the butler.
        for sign in (-1, 1):
            self.draw.polygon([(100 + sign * x, y) for x, y in ((7, 55), (32, 44), (32, 78), (7, 67))], INK)
        self.draw.rounded_rectangle((94, 54, 106, 68), 3, INK)
        for y in (78, 89):
            self.draw.ellipse((97, y - 3, 103, y + 3), INK)
        self.text(151, 64, "Дворецкий", 38, 700)
        self.text(RIGHT, 64, period, 34, 500, anchor="rm", width=680)
        self.draw.line((PAD, 121, RIGHT, 121), INK, 3)
        left = PAD
        if total:
            left += self.text(PAD - 6, 223, total, 166, 650, BLUE, width=444) + 35
        self.text(left, 192, title, 62, 680, width=RIGHT - left)
        self.text(left + 2, 265, context, 36, 450, MUTED, width=RIGHT - left - 2)

    def png(self):
        output = BytesIO()
        self.image.save(output, "PNG", compress_level=3)
        return output.getvalue()

    def stripes(self, x, y, w, h):
        swatch = Image.new("RGB", (w, h), "#E0E6FC")
        pen = ImageDraw.Draw(swatch)
        for i in range(-h, w, 14):
            pen.line((i, h, i + h, 0), BLUE, 6)
        self.image.paste(swatch, (x, y))

    def columns(self, items, partial):
        step = (RIGHT - PAD) / len(items)
        width = min(158, round(step * .68))
        floor = 718
        peak = max(v for _, v in items if v is not None) or 1
        for i, (key, value) in enumerate(items):
            x = round(PAD + (i + .5) * step)
            height = max(2, round(322 * value / peak)) if value else 0
            if height:
                if key in partial:
                    self.stripes(x - width // 2, floor - height, width, height)
                else:
                    self.draw.rectangle((x - width // 2, floor - height, x + width // 2, floor), BLUE)
            self.text(x, floor - height - 42, number(value), 43, 620, anchor="mm", width=step - 5)
            try:
                d = date.fromisoformat(str(key))
            except ValueError:
                self.text(x, floor + 56, key, 34, 500, anchor="mm", width=step - 6)
            else:
                self.text(x, floor + 47, d.strftime("%d.%m"), 32, 580, anchor="mm", width=step - 6)
                self.text(x, floor + 91, WEEKDAYS[d.weekday()], 31, 430, MUTED, "mm")
        self.draw.line((PAD, floor, RIGHT, floor), INK, 3)
        if self.image.height < 900:
            return
        self.draw.line((PAD, 862, RIGHT, 862), RULE, 2)
        x = PAD
        if partial:
            self.stripes(x, 899, 36, 32)
            legend = "Часть часа" if ":" in str(items[0][0]) else "Часть дня"
            x += self.text(x + 54, 913, legend, 32, color=MUTED) + 110
        if any(v is None for _, v in items):
            self.text(x, 913, "—   Нет данных", 32, color=MUTED)
        self.text(RIGHT, 913, "Время Минска", 32, color=MUTED, anchor="rm")

    def rows(self, items, kind):
        peak = max(v for _, v in items if v is not None) or 1
        circle = kind in ("pie", "donut")
        if circle:
            total = sum(v for _, v in items)
            start = -90
            mid = (self.image.height + 264) // 2
            disc = Image.new("RGB", (1380, 1380), PAPER)
            pen = ImageDraw.Draw(disc)
            for i, (_, v) in enumerate(items):
                end = start + v / total * 360
                if v:
                    pen.pieslice((0, 0, 1379, 1379), start, end, COLORS[i])
                start = end
            if kind == "donut":
                pen.ellipse((228, 228, 1151, 1151), PAPER)
            self.image.paste(disc.resize((460, 460), Image.Resampling.LANCZOS), (PAD, mid - 230))
            if kind == "donut":
                self.text(PAD + 230, mid - 20, number(total), 68, 650, anchor="mm", width=274)
                self.text(PAD + 230, mid + 42, "Всего", 32, color=MUTED, anchor="mm")
        left = 575 if circle else PAD
        start = (self.image.height + 264 - len(items) * 86) // 2
        for i, (key, value) in enumerate(items):
            y = start + 86 * i
            self.draw.line((left, y, RIGHT, y), RULE, 2)
            x = left
            if circle:
                self.draw.rectangle((x, y + 33, x + 20, y + 53), COLORS[i])
                x += 38
            if kind == "barh":
                self.draw.rectangle((454, y + 31, 950, y + 55), "#E4E4DF")
                if value:
                    self.draw.rectangle((454, y + 31, 454 + round(496 * value / peak), y + 55), BLUE)
            if circle:
                self.text(x, y + 43, key, 34, width=298)
                self.text(RIGHT - 120, y + 43, f"{100 * value / total:.0f}%", 31, color=MUTED, anchor="rm")
            else:
                self.text(x, y + 43, key, 36, width=(430 if kind == "barh" else RIGHT - 196) - x)
            self.text(RIGHT, y + 43, number(value), 38, 630, anchor="rm", width=108 if circle else 174)

    def summary(self, items):
        for i, (name, value) in enumerate(items):
            y = 333 + (i // 2) * 207
            x = PAD if i % 2 == 0 else W // 2 + 38
            self.draw.line((x, y, x + 498, y), RULE, 2)
            self.text(x, y + 52, name, 34, color=MUTED, width=490)
            self.text(x, y + 130, number(value), 84, 640, BLUE, width=490)
