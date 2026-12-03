"""Printed objects for the collection and ranking stories on a 900 × 1200 poster."""
from collections.abc import Callable

import re

import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageFilter

from steward.features.recap.stories import Story, number

CREAM = "#fff2dd"


def _fit(draw, xy, text, size, width, font, fill, *, weight=700, anchor="lt"):
    while size > 16 and font(size, weight).getlength(text) > width:
        size -= 2
    face = font(size, weight)
    if face.getlength(text) > width:
        while text and face.getlength(text + "…") > width:
            text = text[:-1]
        text += "…"
    draw.text(xy, text, font=face, fill=fill, anchor=anchor)


def _paper_object(image, item, center, tilt):
    item = item.rotate(tilt, Image.Resampling.BICUBIC, expand=True)
    x, y = center[0] - item.width // 2, center[1] - item.height // 2
    mask = item.getchannel("A")
    shadow = Image.new("L", image.size)
    shadow.paste(mask.point(lambda a: a * .48), (x + 7, y + 13))
    image.paste("#130f0d", (0, 0, *image.size), shadow.filter(ImageFilter.GaussianBlur(12)))
    image.paste(item, (x, y), mask)


def draw_columns(draw, chart, accent, font, *, top, bottom):
    if not chart:
        return
    peak = max(1, max(value for _, value in chart))
    step = 760 / len(chart)
    for index, (label, value) in enumerate(chart):
        left = round(70 + index * step)
        right = round(70 + (index + 1) * step - 10)
        height = round((bottom - top) * value / peak)
        draw.rounded_rectangle((left, bottom - max(4, height), right, bottom), radius=3,
                               fill=accent if value == peak else "#ac9dc9")
        _fit(draw, ((left+right)//2, bottom+16), label, 23, right-left+6, font, CREAM, weight=520, anchor="mt")


def draw_collection(image: Image.Image, story: Story, accent: str, font: Callable, prints=()) -> None:
    draw = ImageDraw.Draw(image)
    _fit(draw, (450, 138), story.title, 52, 784, font, accent, weight=850, anchor="mt")
    rows = story.rows
    if prints:
        count = min(3, len(prints))
        centers = {1: [450], 2: [326, 586], 3: [450, 244, 656]}[count]
        for i in reversed(range(count)):
            photo = prints[i]
            side = 316 if i == 0 else 266
            panel = Image.new("RGBA", (side+14, side+61), CREAM)
            panel.paste(photo.image.resize((side, side), Image.Resampling.LANCZOS), (7, 7))
            _fit(ImageDraw.Draw(panel), (13, side+16), f"{photo.source} · {photo.day:%d.%m}",
                 23, side-12, font, "#242126", weight=530)
            _paper_object(image, panel, (centers[i], 493 if i == 0 else 454), (0, 7, -7)[i])
        _fit(draw,(450,215),"Последние скачивания",32,780,font,CREAM,weight=530,anchor="mt")
    else:
        _fit(draw,(450,252),"Скачивания по месяцам",34,780,font,CREAM,weight=530,anchor="mt")
        draw.rounded_rectangle((48, 331, 852, 641), radius=20, fill="#29252f")
        draw_columns(draw, story.chart, accent, font, top=368, bottom=577)
    _fit(draw,(450,700),story.fact.value,93,790,font,accent,weight=900,anchor="mt")
    _fit(draw,(450,803),story.fact.label,30,786,font,"#f4ecdf",weight=530,anchor="mt")
    for row,(source,count) in enumerate(rows):
        y = 880 + 56*row
        text = f"{row+1}   {source}   ·   {number(count)}"
        _fit(draw,(450,y),text,33 if row == 0 else 28,786,font,
             accent if row == 0 else "#e2d9ce",weight=780 if row == 0 else 550,anchor="mt")


def draw_source(image: Image.Image, story: Story, accent: str, font: Callable, prints=()) -> None:
    draw = ImageDraw.Draw(image)
    photo = next((p for p in prints if p.source == story.fact.value), None)
    if photo is not None:
        _paper_object(image, photo.image.convert("RGBA"), (450, 435), 0)
        _fit(draw, (450, 705), f"Последнее скачивание с превью · {photo.day:%d.%m}",
             30, 790, font, CREAM, weight=530, anchor="mt")
    elif story.chart:
        count, total = (value for _, value in story.chart)
        box = (255, 263, 645, 653)
        draw.ellipse(box, outline="#4e4551", width=33)
        draw.arc(box, -90, -90 + 360*count/total, fill=accent, width=33)
        _fit(draw, (450, 409), f"{count/total:.0%}", 86, 330, font, CREAM, weight=850, anchor="mt")
    _fit(draw, (450, 798), story.title, 38, 790, font, accent, weight=540, anchor="mt")
    _fit(draw, (450, 871), story.fact.value, 87, 790, font, accent, weight=900, anchor="mt")
    _fit(draw, (450, 998), story.detail, 35, 790, font, CREAM, weight=520, anchor="mt")


def _cut_mask(size):
    w,h=size
    mask=Image.new("L",size)
    draw=ImageDraw.Draw(mask)
    draw.rounded_rectangle((0,0,w-1,h-1),radius=29,fill=255)
    draw.rectangle((0,0,124,122),fill=0)
    draw.pieslice((0,0,248,244),180,270,fill=255)
    return mask


def draw_trading_card(image: Image.Image, story: Story, accent: str, font: Callable, *,
                      name: str, year: int) -> None:
    rank = story.rank
    draw = ImageDraw.Draw(image)
    _fit(draw,(450,147),f"№ {number(rank.place)}",69,770,font,accent,weight=900,anchor="mt")
    w,h = 476,610
    mask = _cut_mask((w,h))
    packet = Image.new("RGBA",(w+45,h+45))
    for offset,ink in [(36,"#586057"),(28,"#939947"),(18,"#deb655"),(9,"#f1bb86")]:
        layer = Image.new("RGBA",(w,h),ink)
        layer.putalpha(mask)
        packet.alpha_composite(layer,(offset,offset))
    y,x = np.mgrid[:h,:w]
    grain = np.random.default_rng(24).normal(0,3.8,(h,w))
    speckle = np.maximum(0,grain-8)*6*np.exp(-((x-250)**2+(y-331)**2)/60000)
    base = np.array([19,19,23]) + (grain+speckle)[...,None]
    card = Image.fromarray(np.uint8(base.clip(0,255))).convert("RGBA")
    rail = x >= w-68
    gleam = y/h + .035*np.cos(x*.21)
    foil = np.stack([np.interp(gleam,[0,.36,.78,1],[147,179,255,255]),
                     np.interp(gleam,[0,.36,.78,1],[131,200,215,179]),
                     np.interp(gleam,[0,.36,.78,1],[253,241,177,102])],axis=-1)
    card.paste(Image.fromarray(np.uint8((foil+grain[...,None]*.6).clip(0,255))),
               (0,0),Image.fromarray(np.uint8(rail)*255))
    card.putalpha(mask)
    face=ImageDraw.Draw(card)
    # Print the participant’s initials on a rank-specific guilloche medallion.
    parts = name.split()
    initials = "".join(p[0] for p in (parts[:1] if len(parts)<2 else [parts[0],parts[-1]])).upper() or "Д"
    row, col = np.mgrid[:263, :263]
    theta = np.arctan2(row-131, col-131)
    radius = np.hypot(row-131, col-131)
    depth = .5 + .5*np.cos(radius*.20 + 2.8*np.cos(5*theta + rank.place))
    intensity = (.18 + .62*depth**3) * (.8 + .2*np.cos(theta))
    stock = np.array([43, 36, 63])
    artwork = Image.fromarray(np.uint8(stock + intensity[...,None] * (np.array(ImageColor.getrgb(accent))-stock)))
    circle = Image.new("L",artwork.size)
    ImageDraw.Draw(circle).ellipse((0,0,262,262),fill=255)
    face.ellipse((35,27,304,296), fill="#d5ddcd")
    card.paste(artwork,(38,30),circle)
    _fit(face,(169,120),initials,81,224,font,"#fffff0",weight=900,anchor="mt")
    _fit(face,(33,334),name,44,352,font,"#f1faeb",weight=900)
    _fit(face,(33,402),story.fact.label,24,348,font,"#f1faeb",weight=580)
    face.line((32,460,380,460),fill="#818186",width=2)
    _fit(face,(33,478),"МЕСТО",18,141,font,"#bdbbb2",weight=650)
    _fit(face,(190,478),"УЧАСТНИКОВ",18,195,font,"#bdbbb2",weight=650)
    _fit(face,(33,517),number(rank.place),41,142,font,"#f7f6ec",weight=850)
    _fit(face,(190,517),number(rank.people),41,195,font,"#f7f6ec",weight=850)
    spine=Image.new("RGBA",(536,44))
    _fit(ImageDraw.Draw(spine),(8,7),f"ДВОРЕЦКИЙ   /   {year}",27,514,font,"#231b26",weight=820)
    card.alpha_composite(spine.rotate(-90,expand=True),(w-56,35))
    packet.alpha_composite(card)
    _paper_object(image,packet,(450,592),0)
    _fit(draw,(450,930),story.title,39,786,font,accent,weight=800,anchor="mt")
    _fit(draw,(450,991),story.fact.label,34,790,font,CREAM,weight=540,anchor="mt")
    _fit(draw,(450,1051),story.detail,25,790,font,CREAM,weight=550,anchor="mt")


def _wrap(draw, xy, text, width, font, *, size, weight, fill, minimum=24):
    """Two lines of print, keeping short Russian prepositions with their nouns."""
    words = re.sub(r"\b(на|в|к|с|из|по|за) +", r"\1 ", text, flags=re.I).split(" ")
    while size >= minimum:
        face = font(size, weight)
        lines = []
        for word in words:
            if lines and face.getlength(lines[-1] + " " + word) <= width:
                lines[-1] += " " + word
            else:
                lines.append(word)
        if len(lines) <= 2 and all(face.getlength(line) <= width for line in lines):
            break
        if size == minimum:
            lines = [lines[0], " ".join(lines[1:])] if len(lines) > 1 else lines
            for i, line in enumerate(lines):
                if face.getlength(line) > width:
                    while line and face.getlength(line + "…") > width:
                        line = line[:-1]
                    lines[i] = line.rstrip() + "…"
            break
        size = max(minimum, size - 2)
    for i, line in enumerate(lines):
        draw.text((xy[0], xy[1] + i * (size + 7)), line, font=face, fill=fill, anchor="lt")


def draw_votes(image: Image.Image, story: Story, color: str, font: Callable) -> None:
    """Community portrait: two voices in an interference ring, then the voting record."""
    side = 268
    yy, xx = np.mgrid[:side, :side].astype(np.float32)
    xx -= (side - 1) / 2
    yy -= (side - 1) / 2
    radius = np.hypot(xx, yy)
    angle = np.arctan2(yy, xx)
    ring = 108 + 2.4 * np.sin(angle * 2 - .7)
    field = radius - ring
    heat = np.exp(-((field - 4.5) / 4.7) ** 2)
    cold = np.exp(-((field + 2.8) / 5.1) ** 2)
    gold = np.exp(-((field + 9.5) / 4.0) ** 2) * (.5 + .5 * np.cos(angle - 1.0))
    warm_ink = np.array([255, 91, 104])
    cold_ink = np.array([96, 236, 250])
    gold_ink = np.array([217, 240, 98])
    strength = heat + cold + gold
    inks = (heat[..., None] * warm_ink + cold[..., None] * cold_ink + gold[..., None] * gold_ink)
    inks /= np.maximum(strength[..., None], .001)
    alpha = np.clip(strength + .19 * np.exp(-(field / 12) ** 2), 0, 1)
    film = Image.fromarray(np.uint8(np.dstack((inks, alpha * 255)).clip(0, 255)))
    badge = Image.new("RGBA", (side, side))
    ImageDraw.Draw(badge).ellipse((28, 28, side-29, side-29), fill=(20, 20, 23, 229))
    badge.alpha_composite(film)
    # Facing speech bubbles share a lens where their outlines cross.
    pen = ImageDraw.Draw(badge)
    for left, top, tail, ink in ((66, 100, -1, "#f5b69a"), (122, 91, 1, "#b6c8fc")):
        right, bottom = left + 78, top + 60
        oval = (left, top, right, bottom)
        pen.arc(oval, 70 if tail == 1 else 140, 400 if tail == 1 else 473, fill=ink, width=5)
        if tail == -1:
            pen.line([(left+12, bottom-9), (left+9, bottom+9), (left+28, bottom-1)], fill=ink, width=5)
        else:
            pen.line([(right-9, bottom-10), (right-6, bottom+8), (right-25, bottom-2)], fill=ink, width=5)
        for dx in (31, 47):
            pen.ellipse((left+dx-3, top+26, left+dx+3, top+32), fill=ink)
    image.paste(badge, ((image.width - side)//2, 35), badge.getchannel("A"))
    draw = ImageDraw.Draw(image)
    _fit(draw, (450, 321), story.title, 44, 790, font, color, weight=540, anchor="mt")
    _fit(draw, (450, 406), story.fact.value, 134, 760, font, color, weight=880, anchor="mt")
    _fit(draw, (450, 555), story.fact.label, 42, 790, font, color, weight=700, anchor="mt")
    for row in range(0, len(story.details[:4]), 2):
        pair = story.details[row:row+2]
        centers = (450,) if len(pair) == 1 else (256, 644)
        cell_width = 710 if len(pair) == 1 else 346
        y = 693 + (row // 2) * 157
        for center, fact in zip(centers, pair):
            _fit(draw, (center, y), fact.label, 32, cell_width, font, color, weight=475, anchor="mt")
            _fit(draw, (center, y+57), fact.value, 44, cell_width, font, color, weight=800, anchor="mt")


def _foil_packet(size: tuple[int, int], accent: str) -> Image.Image:
    w, h = size
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    u, v = x / (w-1), y / (h-1)
    # A taut membrane joins four pinched corners to the inflated centre.
    # Tangential interference fans out at each corner and curls into the seals.
    side = np.minimum(u, 1-u)
    end = np.minimum(v, 1-v)
    angle = np.arctan2(end + .008, side + .012)
    phase = (1.3*u + .32*np.sin(v*5.2 + u*2.7) + .28*np.cos(u*6.7-v*2.2)
             + .85*angle*np.exp(-3.8*(side+end))) * np.pi * 2
    strength = .59 + .30 * np.cos(v * 4 - .85)
    dye = np.array(ImageColor.getrgb(accent)) / 255
    # Silver-white in unlit areas, with distinct cyan, lilac and amber reflections.
    cyan = ((1 + np.cos(phase))*.5)**1.9 * strength
    lilac = ((1 + np.cos(phase-2.37))*.5)**2 * strength
    honey = ((1 + np.cos(phase+2.10))*.5)**2 * strength
    color = (np.array([237.,240.,232.]) + cyan[...,None]*[-89,-5,-9]
             + lilac[...,None]*[-2,-60,-5] + honey[...,None]*[12,-8,-38])
    # Thin creases radiate from the welded corners into the bag. Their
    # coloured highlight and neighbouring shadow give the stock actual depth.
    for left, top, direction in ((0,0,.24),(1,0,.46),(0,1,.37),(1,1,.19)):
        dx = abs(u-left)
        dy = abs(v-top) - .047
        aperture = .009 + .16*np.maximum(dy,0)
        line = (dx - direction*dy - .18*dy**2) / aperture
        fade = np.exp(-6.5*np.maximum(dy,0)) * np.clip(dy*100,0,1)
        highlight = np.exp(-((line-.45)/.62)**2)*fade
        shadow = np.exp(-((line+.7)/.63)**2)*fade
        color += highlight[...,None]*[28,17,28] - shadow[...,None]*[27,14,15]
    color += (dye - .5) * 7
    seam = end*h
    warp = 3.8*np.sin(u*6 + v*3) + 2.4*np.sin(u*12-v)
    seal_phase = (seam + warp)/2.8
    seal = np.exp(-((seam-21)/16)**2)
    color += (seal*np.sin(seal_phase))[...,None]*[24,18,26]
    color += (seal*np.cos(seal_phase + u*3))[...,None]*[14,-16,11]
    # The outer edge catches reflected light from the silver bag.
    rim = 14*np.exp(-side*w/2.5) + 11*np.exp(-seam/3.2)
    grain = np.random.default_rng(26).normal(0, 1.65, (h,w))
    color += (rim+grain)[...,None]
    return Image.fromarray(np.uint8(color.clip(0,255))).convert("RGBA")


def _packet_spine(packet, font, imprint):
    w, h = packet.size
    strip = Image.new("RGBA", (h-140, 62))
    draw = ImageDraw.Draw(strip)
    _fit(draw, (strip.width//2, 6), imprint, 41, strip.width-10,
         font, "#121418", weight=700, anchor="mt")
    packet.alpha_composite(strip.rotate(-90,expand=True),(w-72,70))


def draw_idea_packet(image: Image.Image, story: Story, accent: str, font: Callable, *, year: int):
    w,h = 680,920
    packet = _foil_packet((w,h),accent)
    face = ImageDraw.Draw(packet)
    black = "#101217"
    _packet_spine(packet, font, f"ДВОРЕЦКИЙ  /  {year}")
    _fit(face,(34,317),story.title,54,w-135,font,black,weight=900)
    _fit(face,(31,399),story.fact.value,120,w-135,font,black,weight=900)
    _wrap(face,(35,541),story.fact.label,w-136,font,size=37,minimum=24,weight=760,fill=black)
    if story.detail:
        _wrap(face,(35,658),story.detail,w-135,font,size=28,minimum=22,weight=520,fill=black)
    _paper_object(image,packet,(450,594),0)


def _packet_name(draw, xy, text, width, font):
    # Telegram names may be a single uninterrupted word. The packet reserves
    # a fixed-height block and wraps such names so the complete name can be kept.
    for size in range(63,15,-2):
        face = font(size,850)
        lines = []
        rest = text
        while rest:
            count = len(rest)
            while count > 1 and face.getlength(rest[:count]) > width:
                count -= 1
            if count < len(rest):
                space = rest.rfind(" ",0,count+1)
                if space > 0:
                    count = space
            lines.append(rest[:count].strip())
            rest = rest[count:].lstrip()
        if len(lines)*(size+5) <= 144:
            break
    for i,line in enumerate(lines):
        draw.text((xy[0],xy[1]+i*(size+5)),line,font=face,fill="#101217",anchor="lt")


def draw_share_packet(image: Image.Image, story: Story, accent: str, font: Callable, *,
                      name: str, year: int, scope: str):
    w,h = 752,1000
    packet = _foil_packet((w,h),accent)
    face = ImageDraw.Draw(packet)
    black = "#101217"
    _packet_spine(packet, font, "ДВОРЕЦКИЙ")
    content = w-140
    _fit(face,(35,66),f"{story.title.upper()}   /   {year}",33,content,font,black,weight=780)
    _packet_name(face,(34,112),name,content,font)
    for i,fact in enumerate(story.highlights):
        top = (283,502,690)[i]
        face.line((36,top,w-106,top), fill="#49404d", width=2)
        _fit(face,(33,top+22),fact.value,81 if i == 0 else 61,content,font,black,weight=900)
        _wrap(face,(36,top+(119 if i == 0 else 100)),fact.label,content,font,
              size=31,minimum=22,weight=580,fill=black)
    face.line((36,882,w-106,882),fill="#49404d",width=2)
    _fit(face,(36,905),scope,26,content,font,black,weight=650)
    _paper_object(image,packet,(450,598),0)
