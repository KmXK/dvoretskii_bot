"""Iridescent poster stock for the recap, sampled in the plane of the card."""

from functools import lru_cache
from hashlib import blake2b
from pathlib import Path

import numpy as np
from PIL import Image, ImageColor


# Each lens is an offset, tilt and pair of radii in image coordinates.
# The same surface is viewed from different angles for different story layouts.
_VIEWS = {
    "horizon": ((0.48, -0.10, 0.97, 0.37, 0.02), (1.16, 1.20, 0.57, 0.25, -0.43)),
    "sweep": ((-0.18, 0.05, 0.96, 0.27, -0.69), (1.24, 1.08, 0.93, 0.30, -0.63)),
    "portrait": ((0.53, -0.16, 0.83, 0.42, 0.12), (0.32, 1.23, 1.14, 0.44, 0.22)),
}


def _spectrum(palette):
    coral, lime, blue = [np.array(ImageColor.getrgb(c)) for c in palette]
    blue = np.clip(blue + (-40, -30, 25), 0, 255)
    lime = np.clip(lime + (-35, 18, -50), 0, 255)
    # The wide blue face picks up green along its grazing edge, then turns
    # burgundy and disappears into the emulsion.
    levels = (0, .13, .22, .29, .33, .38, .44, .53, .59, .63, .67, .72,
              .80, .85, .90, .95, 1.00, 1.04, 1.10, 1.18, 1.23, 1.28, 1.35)
    dark = np.array([3, 2, 2])
    colors = (dark, dark, coral * .35, lime * .65, blue, (135, 205, 255), blue * .72,
              lime * .67, coral * .71, coral * .30, (37, 15, 14), (26, 13, 9),
              coral * .54, lime * .9, blue * .94, (135, 211, 255), blue * .89,
              lime * .48, coral * .64, coral * .10, (15, 5, 3), (6, 2, 2), dark)
    sample = np.linspace(0, levels[-1], 1024)
    return np.stack([np.interp(sample, levels, channel) for channel in zip(*colors)], axis=1).astype("float32")


def _optical_ink(field, levels, inks):
    # Sampling the transfer curve rather than drawing nested solid ellipses
    # gives a diffuse, continuous edge to each band of ink.
    return np.stack([np.interp(field, levels, channel) for channel in zip(*inks)], axis=-1)


def field_echo(x, y, phase, density):
    """Three receding crescent lenses at either end of the number panel."""
    x, y = np.broadcast_arrays(x, y)
    dark = np.array([30., 29., 31.])
    edge = np.minimum(y, 1. - y)
    center = .50 + .015 * np.sin(phase)
    # A busy part of the year slightly compresses the focal length.
    focus = 1. + .05 * np.mean(density)
    field = np.full(x.shape, 2., dtype="float32")
    levels = (0., .45, .64, .77, .87, .96, 1.10, 1.28, 1.55, 1.85)
    inks = ((86, 119, 12), (88, 122, 12), (97, 141, 72), (121, 177, 201),
            (125, 165, 239), (104, 119, 226), (87, 69, 184), (62, 48, 125),
            (40, 35, 62), dark)
    for position, width, depth, bend in ((-.002, .63, .080, .045),
                                         (.099, .46, .051, .038),
                                         (.207, .252, .025, .026)):
        u = (x - center) / width
        v = (edge - position * focus - bend * u ** 2) / depth
        lens = np.hypot(u, v)
        if position > .2:
            # Atmospheric blur and a shallower olive core in the furthest lens.
            lens = np.sqrt(lens ** 2 + .47)
        field = np.minimum(field, lens)
    return _optical_ink(field, levels, inks)


def field_islands(x, y, phase, density):
    """Separated gold-hearted lenses along the edges of an album display."""
    x, y = np.broadcast_arrays(x, y)
    dark = np.array([29., 28., 30.])
    field = np.full(x.shape, 2., dtype="float32")
    levels = (0., .19, .30, .45, .56, .65, .71, .83, .91, 1.04, 1.24, 1.51)
    inks = ((252, 183, 77), (255, 202, 105), (239, 223, 157), (165, 231, 234),
            (151, 223, 234), (113, 158, 118), (99, 130, 39), (101, 138, 64),
            (128, 174, 231), (103, 105, 223), (69, 49, 142), dark)
    shift = .014 * np.sin(phase)
    swell = 1. + .10 * np.mean(density)
    # Cluster the lenses across the upper half, leaving the central artwork
    # and its caption distinct. An extrapolated ellipse enters each edge.
    for cx, cy, width, depth, slope in ((1.05, -.018, .27, .036, .17),
                                        (.72, .128, .18, .044, .111),
                                        (-.14, .32, .56, .081, .30),
                                        (.97, .445, .13, .031, .105),
                                        (1.17, .543, .42, .047, .27)):
        u = (x - cx - shift) / width
        v = (y - cy - slope * (x - cx)) / (depth * swell)
        lens = np.hypot(u + .10 * v, v + .12 * u ** 2)
        field = np.minimum(field, lens)
    return _optical_ink(field, levels, inks)


@lru_cache(maxsize=1)
def _land_plate():
    with Image.open(Path(__file__).resolve().parents[3] / "assets/recap/globe-land.png") as land:
        return np.asarray(land, dtype="float32") / 255


def field_globe(x, y, phase, density):
    x, y = np.broadcast_arrays(x, y)
    center_y, radius = 1.17, .448
    dx = (x - .50) / (radius * 16/9)
    dy = (y - center_y) / radius
    radius2 = dx*dx + dy*dy
    rim = np.sqrt(radius2)
    halo = np.exp(-((rim - 1.06) / .125) ** 2)
    corners = np.clip(np.abs(2*x - 1) ** 4 + .31*np.exp(-((y+.03)/.12)**2), 0, 1)
    backing = np.array([28., 27., 27.]) + (1.-.56*y)[...,None]*corners[...,None]*np.array([3,14,2])
    backing += halo[...,None] * np.array([33,46,6])

    # The visible cap is viewed obliquely from the equator. Rotate towards
    # northern latitudes so the upper, cropped hemisphere includes the coast.
    z = np.sqrt(np.maximum(0., 1.-radius2))
    bearing = (-1.20 if phase > .35 else .06) + .035*np.sin(phase)
    lat = np.arcsin(np.clip(-dy*np.cos(bearing) + z*np.sin(bearing), -1, 1))
    east = np.arctan2(dx, z*np.cos(bearing) + dy*np.sin(bearing))
    east += np.deg2rad(144 if phase > .35 else -95) + .05*np.sin(phase)
    lon = (np.rad2deg(east) + 180) % 360
    latitude = np.rad2deg(lat)
    texture = _land_plate()
    col = ((lon + .55*np.sin(latitude*1.6)) * 2).astype(int) % 720
    row = ((90 - latitude + .4*np.sin(lon*2.7)) * 2).astype(int).clip(0,359)
    land = texture[row,col]

    # Refracted pigment pools on the continents and rolls off into the limb.
    a = 1.6 * dx + .65*dy + .25*np.sin(7*dy + 2.8*dx+phase)
    b = 1.5 * dy - .76*dx + .20*np.sin(7*dx-4*dy)
    dye = (.52*np.sin(6*a + 3*b + 1.7*np.sin(4*b)) + .29*np.cos(5*b-1.6*np.cos(4*a))
           + .17*np.sin(10*b+1.8*np.sin(7*a)) + .06*np.sin(15*a+10*b) + .06*np.mean(density))
    stops = [-1.10,-.72,-.50,-.28,-.06,.14,.35,.57,.78,1.10]
    rgb = [(166,181,64),(251,149,100),(247,128,133),(170,140,233),(135,168,250),
           (210,240,249),(100,220,222),(112,211,218),(223,239,243),(255,167,136)]
    pigment = np.stack([np.interp(dye,stops,c) for c in zip(*rgb)],axis=-1)
    light = (.74+.26*z-.06*dx).clip(.48,1.)
    ocean = np.array([30.,28.,28.]) + (1-z)[...,None] * np.array([4.,4.,0.])
    globe = ocean + land[...,None]*(pigment * light[...,None] - ocean)
    edge = np.clip((1.012-rim)/.025,0,1)
    field = backing*(1.-edge[...,None]) + globe*edge[...,None]

    return field


def render_surface(size: tuple[int, int], *, composition: str, seed: str, palette: tuple[str, ...],
                   months: tuple[int, ...] = ()) -> Image.Image:
    width, height = size
    # Use a fixed film sampling scale; large JPEGs retain the soft optical edges.
    sample_width = min(width, 420)
    sample_height = max(1, round(height * sample_width / width))
    y, x = np.mgrid[0:sample_height, 0:sample_width].astype("float32")
    x /= sample_width
    y /= sample_height
    rng = np.random.default_rng(int.from_bytes(blake2b(seed.encode(), digest_size=8).digest(), "big"))
    phase = rng.uniform(-0.75, 0.75)
    density = np.array(months or (0,) * 12, dtype="float32")
    density = (.5 * density + .25 * np.roll(density, 1) + .25 * np.roll(density, -1))
    density /= max(1., density.max())
    # Cyclic interpolation maps the month peaks to undulations across the sheet.
    month = (x * len(density) + 2 * y) % len(density)
    month_i = month.astype(int)
    blend = (1 - np.cos(np.pi * (month - month_i))) * 0.5
    contour = (1 - blend) * density[month_i] + blend * density[(month_i + 1) % len(density)]

    warm = np.exp(-2.2 * ((x + .16) ** 2 + (y - .48) ** 2))
    base = np.stack([22 + 15 * warm, 20 + 6 * warm, 20 + 3 * warm], axis=2)
    dye = _spectrum(palette)
    if composition == "hero":
        # A broad reflection across the title, like a sheet bent towards light.
        middle = .49 - .15 * x + .08 * np.sin(6 * x + phase) + .032 * contour
        distance = np.abs(y - middle) / (.30 + .10 * np.cos(4 * x - phase))
        # Light pooling at the bend produces cyan highlights inside the blue face.
        distance += .17 * np.sin(x * 7 - y * 4 + phase) + .11 * np.cos(x * 4 + y * 8)
        stops = [0, .30, .53, .68, .80, .91, 1.05, 1.24, 1.49]
        colors = [(187, 241, 252), (152, 224, 250), (134, 159, 249), (153, 135, 233),
                  (245, 139, 142), (249, 119, 90), (135, 154, 66), (69, 58, 35), (24, 20, 20)]
        base = np.stack([np.interp(distance, stops, channel) for channel in zip(*colors)], axis=2)
        # A detached lens floats above the diagonal film, divided by a dark saddle.
        dx = x - .79 - .04*np.sin(phase)
        edge = .185 - .070*dx + .057*np.cos(x*3.1)
        reveal = np.clip((y - edge)/.092, 0, 1)
        ultraviolet = np.array([29, 27, 35])
        base = ultraviolet + (base - ultraviolet)*reveal[..., None]
        dy = y - .125 + .132*dx
        orbit = np.hypot(dx / .215, dy / .052)
        levels = (0, .35, .50, .64, .79, .93, 1.12, 1.27, 1.58)
        inks = ((255,187,94),(251,205,127),(176,230,222),(132,201,235),(123,146,63),
                (122,153,76),(138,159,230),(93,78,165),(29,27,35))
        upper = _optical_ink(orbit, levels, inks)
        base += (upper - ultraviolet) * (1 - reveal[..., None])
    if composition == "collection":
        base = field_islands(x, y, phase, density)
    if composition == "globe":
        base = field_globe(x, y, phase, density)
    if composition == "echo":
        base = field_echo(x, y, phase, density)
    if composition == "tunnel":
        dx, dy = x - .5, (y - .48) * height / width
        radius = np.hypot(dx, dy)
        theta = np.arctan2(dy, dx)
        phase_angle = phase + 2 * np.pi * density.argmax() / 12
        rays = (.5 + .5 * np.cos(13 * theta + 2.4 * np.sin(3 * theta + phase_angle))) ** 10
        rim = np.clip((radius - .27) * 2.1, 0, 1) ** 1.8
        spectrum = dye[(640 + 160 * np.sin(3 * theta + radius * 9)).astype(int)]
        base += spectrum * (rays * rim * 1.55)[..., None]
    if composition == "packet":
        reflection = np.exp(-3.2*((x-.82)**2 + (y-.64-.25*np.sin(phase))**2))
        base = np.array([21, 21, 26]) + reflection[..., None]*[89, 77, 134]
    if composition == "trading":
        bloom = np.exp(-3.2*((x-.98)**2 + (y-.75)**2)) + .44*np.exp(-6*((x+.1)**2 + y**2))
        base = np.array([25, 23, 26]) + bloom[..., None]*[47, 42, 87]
    for cx, cy, rx, ry, angle in _VIEWS.get(composition, ()):
        dx = x - cx
        dy = (y - cy) * height / width
        u = (dx * np.cos(angle) + dy * np.sin(angle)) / rx
        v = (dy * np.cos(angle) - dx * np.sin(angle)) / (ry * height / width)
        # Liquid interference: the thinner side of a fold reflects more sky.
        v += .17 * np.sin(3.8 * u + phase) + .18 * u ** 2 - .065 * contour
        u += .27 * np.sin(2.5 * v - phase)
        thickness = np.sqrt(u * u + v * v)
        reflection = dye[np.clip((thickness * (1023 / 1.35)).astype(int), 0, 1023)]
        light = .82 + .19 * np.cos(3 * u - 1.7 * v + phase)
        light *= 1 + .19 * np.exp(-15 * (u + .28 * v + .22) ** 2)
        base += (reflection - dye[-1]) * light[..., None]

    # Project the folds onto matte stock under the text. Keep the specular
    # interior between lettering zones, especially behind discs and the foil card.
    if composition == "hero":
        shade = np.interp(y, [.60, .74, .94, 1], [0, .85, .86, .58])
    elif composition in {"echo", "collection", "trading", "globe", "packet"}:
        shade = 0.
    else:
        shade = np.interp(y, [.09, .24, .285, .68, .75, .88],
                         [0, .22, .76, .76, .40, 0])
    base = base * (1 - np.asarray(shade)[..., None]) + np.array([31, 22, 21]) * np.asarray(shade)[..., None]
    # Grain is shared by the color channels, like luminance grain on a print.
    base += rng.normal(0, 1.55, (sample_height, sample_width, 1))
    image = Image.fromarray(np.uint8(np.clip(base, 0, 255)))
    return image.resize(size, Image.Resampling.BICUBIC)
