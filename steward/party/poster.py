"""Invitation artwork. The six-character code and game are the only room data rendered."""
import math
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import TITLES

FONTS = Path(__file__).resolve().parents[2] / "assets"
COLORS = {
    "spy": ("#09111f", "#1a3856", "#ffcb75"),
    "mafia": ("#160e1b", "#6a1e35", "#ff8e74"),
    "alias": ("#180f36", "#413496", "#b8fb84"),
    "crocodile": ("#091f22", "#126253", "#ffcb75"),
}


def font(size, *, display=False):
    path = "recap/Unbounded.ttf" if display else "belarus/Manrope.ttf"
    face = ImageFont.truetype(FONTS / path, size)
    face.set_variation_by_axes([760])
    return face


def emblem(draw, game, ink, accent):
    x, y = 880, 300

    def diamond(cx, cy, w, h, color):
        draw.polygon([(cx-w, cy), (cx, cy-h), (cx+w, cy), (cx, cy+h)], color)

    if game == "crocodile":
        draw.circle((x, y), 201, accent)
        draw.rounded_rectangle((738, 222, 1070, 379), 75, ink)
        for dx in (-84, 10):
            draw.circle((x+dx, 212), 57, ink)
            draw.circle((x+dx, 212), 28, accent)
            draw.circle((x+dx+7, 212), 15, ink)
        draw.line((797, 312, 1070, 312), accent, 8)
        for i in range(5):
            left = 808 + 47*i
            draw.polygon([(left,312), (left+14,337), (left+28,312)], accent)
        diamond(x, 439, 40, 38, ink)
        return
    if game == "spy":
        for i in range(120):
            a = math.pi * i / 60
            length = 215 if i % 5 else 201
            draw.line([(x + math.cos(a)*r, y + math.sin(a)*r) for r in (length, 223)], accent, 3)
        for r in (175, 154):
            draw.circle((x, y), r, outline=accent, width=2)
        diamond(x, y, 184, 184, accent)
        diamond(x, y, 180, 180, ink)
        eye = [(x + dx, y + sign*85*math.cos(dx*math.pi/374))
               for sign in (-1, 1) for dx in range(-187*sign, 188*sign, sign*2)]
        draw.polygon(eye, accent)
        draw.circle((x, y), 75, ink)
        draw.circle((x, y), 55, outline=accent, width=4)
        diamond(x, y, 28, 37, accent)
    elif game == "mafia":
        draw.circle((x, y), 205, accent)
        for height, color in [(55, "#ad4253"), (125, "#78283e")]:
            for i in range(-5, 6):
                left = x + i*36 - 16
                top = y + height - (i*i*17 % 80)
                draw.rectangle((left, top, left+31, y+163), color)
                for j in range(3):
                    draw.rectangle((left+5, top+9+j*14, left+10, top+13+j*14), accent)
        # Fedora, tilted brim, lapels and tie.
        draw.polygon([(753,257),(777,135),(877,162),(968,131),(1002,255)], ink)
        draw.polygon([(760,221),(997,206),(999,225),(757,245)], "#ae3249")
        draw.polygon([(639,261),(1111,211),(1020,267),(746,294)], ink)
        draw.polygon([(774,272),(799,373),(693,417),(642,529),(1117,529),
                      (1067,417),(961,373),(986,255)], ink)
        draw.polygon([(897,305),(970,277),(940,341),(880,403),(917,327)], accent)
        for s in (-1, 1):
            draw.polygon([(880+s*124,366),(880+s*151,414),(880+s*97,426),
                          (880+s*128,444),(880+s*38,513)], "#a63b50")
        diamond(880, 439, 25, 30, accent)
        draw.polygon([(880,458),(854,518),(906,518)], accent)
    else:
        draw.rounded_rectangle((666, 119, 996, 344), 80, "#ff9774")
        draw.polygon([(695,300),(686,398),(791,330)], "#ff9774")
        draw.text((804,224), "?!", ink, font(107, display=True), anchor="mm")
        draw.rounded_rectangle((781,264,1093,463), 75, accent, outline=ink, width=9)
        draw.polygon([(988,436),(1072,503),(1053,423)], accent)
        for dx in (-59, 0, 59):
            draw.circle((937+dx,364), 18, ink)
        for dx, dy in [(182,-124), (-176,144), (147,-179)]:
            diamond(x+dx, y+dy, 17, 26, "#fff3c9")


def render_invite(game, code):
    ink, highlight, accent = COLORS[game]
    fade = Image.radial_gradient("L").resize((1340, 1100)).crop((0, 250, 1200, 850))
    image = Image.composite(Image.new("RGB", fade.size, ink), Image.new("RGB", fade.size, highlight), fade)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((20, 20, 1179, 579), 44, outline=accent, width=2)
    draw.text((78, 99), "ДВОРЕЦКИЙ    /    ИГРЫ", accent, font(29), anchor="lm")
    draw.text((72, 231), TITLES[game], "#fff8ef", font(82 if game == "crocodile" else 110, display=True), anchor="lm")
    draw.text((79, 364), "КОД КОМНАТЫ", "#e0e0ea", font(25), anchor="lm")
    digits = font(49, display=True)
    for i, char in enumerate(code):
        x = 78 + i*83
        draw.rounded_rectangle((x, 404, x+74, 498), 15, fill=ink, outline=highlight, width=3)
        draw.text((x+37,450), char, accent, digits, anchor="mm")
    emblem(draw, game, ink, accent)
    output = BytesIO()
    image.save(output, "PNG")
    return output.getvalue()
