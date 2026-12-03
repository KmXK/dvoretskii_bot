import math
from datetime import date
from functools import lru_cache
from hashlib import blake2b
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from steward.features.recap.objects import draw_columns, draw_collection, draw_idea_packet, draw_share_packet, draw_source, draw_trading_card, draw_votes
from steward.features.recap.stories import Story
from steward.features.recap.surface import render_surface

W, H = 900, 1600
STAGE_TOP = 200
STAGE_HEIGHT = 1200
MARGIN = 60
PAPER = "#fff4ea"
FONT = Path(__file__).resolve().parents[3] / "assets/recap/Unbounded.ttf"
# Scene, lettering and reflected inks are chosen for the subject.
DEFAULT = ("horizon", "#ffbaaa", ("#ec785f", "#aed35f", "#919ee7"))
SCENES = {
    "cover": ("hero", PAPER, DEFAULT[2]),
    "summary": ("packet", "#ff98ae", DEFAULT[2]),
    "downloads": ("collection", "#ffab9d", DEFAULT[2]),
    "source": ("collection", "#ffae91", DEFAULT[2]),
    "peers": ("trading", "#c5b5ff", ("#bf7168", "#a3c36c", "#9393eb")),
    "streak": ("tunnel", "#c9bfff", ("#ab6a56", "#b3c85e", "#aaa2fa")),
    "first": ("tunnel", "#ffc9a9", DEFAULT[2]),
    "return": ("tunnel", "#dec1ff", DEFAULT[2]),
    "month": ("sweep", "#ffba9d", DEFAULT[2]),
    "action": ("echo", "#a6a0fa", ("#575286", "#b9ed22", "#b1a3ff")),
    "days": ("echo", "#b2a6ff", ("#5d537d", "#9278dc", "#b1b2fe")),
    "votes": ("globe", "#c5e849", ("#fb7357", "#c5e93a", "#bca4eb")),
    "mix": ("trading", "#d4bdff", DEFAULT[2]),
    "week_split": ("packet", "#bbec83", DEFAULT[2]),
    "best_week": ("trading", "#ffba9d", DEFAULT[2]),
    "weeks": ("echo", "#b2a6ff", DEFAULT[2]),
    "milestone": ("packet", "#ffbd9d", DEFAULT[2]),
    "media_peak": ("echo", "#aca8ff", DEFAULT[2]),
    "ideas": ("packet", "#d9f38b", ("#aa6636", "#b6eb48", "#96c9b3")),
}


@lru_cache(maxsize=96)
def _font(size, weight=None):
    if weight is None:
        weight = 900 if size >= 48 else 650 if size >= 32 else 480
    family = FONT.with_name("GolosText.ttf") if weight <= 560 else FONT
    font = ImageFont.truetype(str(family), size)
    font.set_variation_by_axes([weight])
    return font


def _line(draw, x, y, text, size, fill=PAPER, width=W - 2 * MARGIN):
    while size > 22 and _font(size).getlength(text) > width:
        size -= 2
    while len(text) > 1 and _font(size).getlength(text) > width:
        text = text[:-2].rstrip() + "…"
    draw.text((x, y), text, font=_font(size), fill=fill, anchor="lt")


def _center(draw, text, y, size, color, *, weight=700, width=W-2*MARGIN):
    while size > 22 and _font(size, weight).getlength(text) > width:
        size -= 2
    draw.text((W // 2, y), text, font=_font(size, weight), fill=color, anchor="mt")


def _spotlight(draw, story, color):
    value = story.fact.value
    _center(draw, story.title, 325, 42, color, weight=640)
    # The figure occupies the bright opening between the two bands of film.
    display_size = 244 if value.replace(" ", "").isdecimal() else 116
    _center(draw, value, 478, display_size, color, weight=900)
    _center(draw, story.fact.label, 734, 42, PAPER, weight=540)
    if story.detail:
        _center(draw, story.detail, 805, 34, "#e5d6cd", weight=440)


def _echo_fact(image, story, color):
    draw = ImageDraw.Draw(image)
    _center(draw, story.title, 309, 42, color, weight=640)
    face = _font(432, 900)
    value = story.fact.value
    # Match the tall figures on the listening-age screen without narrowing text.
    bounds = face.getbbox(value)
    mask = Image.new("L", (bounds[2]-bounds[0], bounds[3]-bounds[1]))
    ImageDraw.Draw(mask).text((-bounds[0], -bounds[1]), value, font=face, fill=255)
    ratio = min(320 / mask.height, 809 / (.77 * mask.width))
    mask = mask.resize((max(1, round(mask.width * ratio * .77)), max(1, round(mask.height * ratio))),
                       Image.Resampling.LANCZOS)
    x, y = (W-mask.width)//2, 570-mask.height//2
    image.paste(color, (x, y, x+mask.width, y+mask.height), mask)
    _center(draw, story.fact.label, 795, 46, color, weight=610)
    if story.detail:
        _center(draw, story.detail, 872, 36, "#dedbea", weight=460)


def _season(draw, story, color):
    # The upper ridge is the monthly series. Repeated fine contour lines give
    # it depth without changing the horizontal positions of the twelve samples.
    months = story.months
    high = max(months)
    _center(draw, story.title, 235, 47, PAPER)
    _center(draw, story.fact.value, 340, 112, color, weight=900)
    _center(draw, story.fact.label, 499, 36, PAPER)
    _center(draw, story.detail, 568, 29, PAPER, weight=480)
    left, step = 76, 68
    points = []
    for pixel in range(11 * step + 1):
        m = min(10, pixel // step)
        mix = .5 - .5 * math.cos(math.pi * (pixel - m * step) / step)
        count = months[m] * (1 - mix) + months[m + 1] * mix
        points.append((left + pixel, 900 - count * 193 / high))
    draw.polygon([*points, (left + 11 * step, 940), (left, 940)], fill="#332629")
    for band in range(18):
        t = band / 18
        ink = (color, "#d99594", "#bb90cf", "#a9b5df", "#b9d591", "#b59a79")[band // 3]
        draw.line([(x, y + (940 - y) * t) for x, y in points], fill=ink, width=3)
    for m, label in enumerate("янв фев мар апр май июн июл авг сен окт ноя дек".split()):
        x = left + m * step
        y = 900 - months[m] * 193 / high
        r = 9 if months[m] == high else 4
        draw.ellipse((x-r, y-r, x+r, y+r), fill=PAPER)
        # Stagger the labels so even the wide Cyrillic "июн" and "июл" have air.
        label_y = 959 + 37 * (m % 2)
        draw.line((x, 942, x, label_y - 6), fill="#a89889", width=2)
        draw.text((x, label_y), label, font=_font(28, 680), fill=PAPER, anchor="mt")


@lru_cache(maxsize=4)
def _title_font(size, weight):
    font = ImageFont.truetype(str(FONT.with_name("RobotoCondensed-Italic.ttf")), size)
    font.set_variation_by_axes([weight])
    return font


def _wordmark(image, year):
    # Shape the two halves independently: dense heavy figures and tall italic Cyrillic.
    mask = Image.new("L", (1800, 340))
    draw = ImageDraw.Draw(mask)
    year_font = _title_font(282, 900)
    draw.text((25, 16), str(year), font=year_font, fill=255, anchor="lt", stroke_width=3)
    draw.text((25 + year_font.getlength(str(year)) - 3, 16), "РЕКАП",
              font=_title_font(282, 540), fill=255, anchor="lt")
    mask = mask.transform(mask.size, Image.Transform.AFFINE,
                          (1, .21, -64, 0, 1, 0), Image.Resampling.BICUBIC)
    mask = mask.crop(mask.getbbox()).resize((795, 195), Image.Resampling.LANCZOS)
    for offset, color in [(3, "#e38786"), (-2, "#84c7cc"), (0, "#201919")]:
        image.paste(color, (52 + offset, 414, 847 + offset, 609), mask)


def render_cards(stories: list[Story], *, user_id: int, name: str, as_of: date, scope: str,
                 chat_title: str | None = None, monthly_activity: tuple[int, ...] = (), prints=()) -> list[bytes]:
    name = " ".join(name.split())[:100]
    seed = f"{user_id}/{as_of.year}"
    signature = tuple((story.kind, story.fact, story.months) for story in stories)
    months = monthly_activity or next((story.months for story in stories if story.months), ())
    images = []
    for index, story in enumerate(stories):
        view, color, ink = SCENES.get(story.kind, DEFAULT)
        edition = blake2b(f"{seed}/{story.kind}".encode(), digest_size=1).digest()[0] % 3
        if story.kind == "cover" and edition:
            view, color = (("echo", "#b8abff") if edition == 1 else ("tunnel", "#ffba9d"))
        elif story.kind in {"days", "action", "peak", "weeks"}:
            view, color = (("echo", "#b5a8ff"), ("tunnel", "#f7bd98"), ("sweep", "#cde997"))[edition]
        poster = render_surface((W, H), composition=view, seed=f"{seed}/{story.kind}/{signature}",
                               palette=ink, months=months)
        image = poster.crop((0, STAGE_TOP, W, STAGE_TOP + STAGE_HEIGHT))
        draw = ImageDraw.Draw(image)
        # A compact maker's mark belongs to the exported image; Telegram owns
        # the playback and navigation controls around it.
        ui = ImageDraw.Draw(poster, "RGBA")
        ui.rounded_rectangle((327, 48, 573, 107), radius=29, fill=(18, 18, 21, 197))
        ui.polygon([(349, 65), (370, 77), (349, 89)], fill=PAPER)
        ui.polygon([(391, 65), (370, 77), (391, 89)], fill=PAPER)
        ui.text((402, 76), "Дворецкий", font=_font(27, 530), fill=PAPER, anchor="lm")

        if story.kind == "cover":
            if edition == 0:
                _wordmark(image, as_of.year)
                _line(draw, MARGIN, 890, "Твой год в Дворецком", 43, PAPER)
                _line(draw, MARGIN, 962, name, 78, PAPER)
            elif edition == 1:
                _center(draw, name, 330, 65, PAPER)
                _center(draw, str(as_of.year), 451, 227, color, weight=900)
                _center(draw, "Твой год в Дворецком", 771, 44, color, weight=530)
            else:
                _line(draw, MARGIN, 327, str(as_of.year), 71, color)
                _line(draw, MARGIN, 435, "ТВОЙ ГОД", 146, PAPER)
                _line(draw, MARGIN, 631, name, 77, color)
                _line(draw, MARGIN, 811, "в Дворецком", 42, PAPER)
        elif story.kind == "summary":
            share_scope = f"Чат · {chat_title}" if chat_title else scope
            draw_share_packet(image, story, color, _font, name=name, year=as_of.year, scope=share_scope)
        elif story.rank:
            draw_trading_card(image, story, color, _font, name=name, year=as_of.year)
        elif story.kind == "ideas":
            draw_idea_packet(image, story, color, _font, year=as_of.year)
        elif story.kind == "votes":
            draw_votes(image, story, color, _font)
        elif story.kind == "source":
            draw_source(image, story, color, _font, prints)
        elif story.rows:
            draw_collection(image, story, color, _font, prints)
        elif story.chart:
            _center(draw, story.title, 210, 47, color)
            _center(draw, story.fact.value, 315, 132, PAPER, weight=900)
            _center(draw, story.fact.label, 499, 35, color, weight=540)
            draw_columns(draw, story.chart, color, _font, top=669, bottom=914)
            if story.detail:
                _center(draw, story.detail, 1024, 33, PAPER, weight=520)
        elif story.kind == "milestone":
            draw.rounded_rectangle((95, 291, 805, 890), radius=29, fill=PAPER)
            draw.rounded_rectangle((95, 289, 805, 411), radius=26, fill=color)
            for x in (179, 721):
                draw.rounded_rectangle((x, 255, x+19, 331), radius=9, fill="#7e738c")
            _center(draw, story.title, 353, 35, "#2c2430", width=675)
            _center(draw, story.fact.value, 512, 96, "#241d24", width=654, weight=900)
            _center(draw, story.fact.label, 731, 36, "#332736", width=654, weight=530)
        elif view == "echo":
            _echo_fact(image, story, color)
        elif story.months:
            _season(draw, story, color)
        else:
            _spotlight(draw, story, color)

        poster.paste(image, (0, STAGE_TOP))
        if story.kind != "summary":
            footer = scope if index == 0 else name
            caption = f"{footer}  ·  {as_of.year}"
            # Each mark has its own backing so the illustration reaches the bottom edge.
            label_end = min(637, round(_font(29).getlength(caption)) + 89)
            ui.rounded_rectangle((42, H-100, label_end, H-42), radius=29, fill=(18, 18, 20, 190))
            _line(ImageDraw.Draw(poster), 66, H-83, caption, 29, width=label_end-84)
            ui.rounded_rectangle((W-174, H-100, W-42, H-42), radius=29, fill=(18, 18, 20, 190))
            ui.text((W-108, H-71), f"{index+1} / {len(stories)}",
                    font=_font(28, 520), fill=PAPER, anchor="mm")
        output = BytesIO()
        poster.save(output, "JPEG", quality=91)
        images.append(output.getvalue())
    return images
