"""Artwork shared by the first render and inline GIF effect changes."""
from html import escape
from io import BytesIO

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

from steward.helpers.screenshot import render_screenshot


def _png(image):
    out = BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def _typeset(html, size, *, centered=False, color="white", background="black"):
    align = "center" if centered else "left"
    body = (
        f'<div dir="auto" style="background:{background};color:{color};white-space:pre-wrap;'
        f'font-size:{size}px;font-weight:bold;line-height:1.22;text-align:{align};'
        f'overflow-wrap:anywhere;orphans:1;widows:1">{html}</div>'
    )
    for data in render_screenshot(body, {}):
        page = Image.open(BytesIO(data)).convert("RGB")
        area = ImageChops.invert(page).getbbox()
        if not area:
            continue
        page = page.crop(area)
        # Discard antialiased edges of the CSS background.
        page = page.crop((2, 2, page.width - 2, page.height - 2))
        ink = ImageChops.difference(page, Image.new("RGB", page.size, background))
        bounds = ink.convert("L").point(lambda p: 255 if p > 8 else 0).getbbox()
        if bounds:
            yield page.crop(bounds)


def author_mask(author):
    name = next(_typeset(escape(author.strip() or "Автор"), 34), None)
    if name is None:
        return None
    name.thumbnail((540, 33), Image.Resampling.LANCZOS)
    return name.convert("L")


def message_pages(html, length, author="", bubble=False):
    size = 74 if length < 12 else 57 if length < 21 else 46 if length < 72 else 38 if length < 200 else 32
    pages = []
    for ink in _typeset(html, size, centered=not author, background="#087aff" if bubble else "black"):
        if bubble:
            pages.append(_png(ink))
            continue
        ink.thumbnail((570, 780), Image.Resampling.LANCZOS)
        ink_height = ink.height + (60 if author else 0)
        h = max(360, ink_height + 166)
        h += h % 2
        canvas = ImageOps.colorize(Image.linear_gradient("L").resize((720, h)), "#232745", "#101526")
        draw = ImageDraw.Draw(canvas)
        x = 86 if author else (720 - ink.width) // 2
        y = (h - ink_height) // 2
        if author:
            draw.rounded_rectangle((56, y - 6, 62, y + ink_height + 6), radius=3, fill="#7fb6ff")
            if name := author_mask(author):
                canvas.paste("#91c6ff", (x, y, x + name.width, y + name.height), name)
            y += 60
        canvas.paste(ImageChops.lighter(canvas.crop((x, y, x + ink.width, y + ink.height)), ink), (x, y))
        pages.append(_png(canvas))
    if not pages:
        raise ValueError("В сообщении нет видимого текста.")
    return pages


def overlay(data, html):
    with Image.open(BytesIO(data), formats=("PNG", "JPEG", "WEBP", "GIF")) as source:
        if source.width * source.height > 24000000:
            raise ValueError("Картинка слишком большая. Пришли её как фото.")
        source.thumbnail((720, 720))
        photo = ImageOps.exif_transpose(source).convert("RGB")
    w, h = photo.size
    pages = []
    for ink in _typeset(html, 55, centered=True):
        ink.thumbnail((max(1, int(w * .88)), max(1, int(h * .42))), Image.Resampling.LANCZOS)
        mask = ink.convert("L")
        x, y = (w - ink.width) // 2, h - ink.height - int(h * .14)
        shade = Image.linear_gradient("L").resize((w, h)).point(
            lambda a: max(0, min(155, (a - 100) * 1.15))
        )
        canvas = Image.composite(Image.new("RGB", photo.size), photo, shade)
        outline = Image.new("L", photo.size)
        outline.paste(mask, (x, y))
        canvas.paste("black", (0, 0, w, h), outline.filter(ImageFilter.MaxFilter(5)))
        canvas.paste(ink, (x, y), mask)
        pages.append(_png(canvas))
    if not pages:
        raise ValueError("В подписи нет видимого текста.")
    return pages
