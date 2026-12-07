"""Raster objects: photos (R6 defaults), dividers, QR in raster mode."""

from __future__ import annotations

import functools
import io
import math
import re

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageOps

Image.MAX_IMAGE_PIXELS = 40_000_000  # far above any photo a 58/80 mm roll needs; refuses bombs early

DITHERS = {"floyd-steinberg": "fs", "fs": "fs", "atkinson": "atkinson", "bayer": "bayer", "threshold": "threshold"}


RASTER_FORMATS = ["PNG", "JPEG", "GIF", "BMP", "WEBP", "TIFF"]  # no EPS/PS: Pillow would run Ghostscript


def open_image(
    src: str,
    base_dir: str,
    *,
    width: int | None = None,
    page: int = 1,
    allow_net: bool = False,
    confine=None,
    draft: bool = True,
):
    """Opens a photo, a PDF page or an SVG (rendered at `width` dots). Above MAX_IMAGE_PIXELS a raster is
    refused (Pillow alone only warns below 2x the limit). info['bobina.kind'|'bobina.host'] tell the caller
    what it got. draft=False: a JPEG keeps all its pixels (crop= counts them). Raises sources.ImageError."""
    import warnings

    from . import sources

    s = sources.load(src, base_dir, allow_net=allow_net, confine=confine)
    if s.kind == "pdf":
        im = sources.render_pdf(s.data, width or 384, page)
    elif s.kind == "svg":
        im = sources.render_svg(s.data, width or 384)
    else:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            try:
                im = Image.open(io.BytesIO(s.data), formats=RASTER_FORMATS)
                if draft and width and im.format == "JPEG":  # decode at 1/2, 1/4 or 1/8 when it still covers
                    im.draft("L", (width, width))  # the paper (square: any EXIF rotation keeps >= width)
                im.load()
            except Image.DecompressionBombWarning:
                raise sources.ImageError("I101", "image too large (decompression bomb guard)") from None
            except Exception as e:  # noqa: BLE001
                raise sources.ImageError(
                    "I101",
                    f"not a supported image format ({e.__class__.__name__})",
                    "supported: PNG, JPEG, GIF, BMP, WebP, TIFF, SVG, PDF; export other formats as PDF or PNG",
                ) from None
    im.info["bobina.kind"] = "vector" if s.kind in ("pdf", "svg") else "raster"
    im.info["bobina.host"] = s.host
    return im


def flatten(im: Image.Image) -> Image.Image:
    """The image as the paper sees it: EXIF orientation applied, transparency over white, RGB."""
    im = ImageOps.exif_transpose(im)
    if im.mode in ("RGBA", "LA", "P", "PA"):
        im = im.convert("RGBA")
        bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
        im = Image.alpha_composite(bg, im)
    return im.convert("RGB")


LINE_ART_INK = 0.70  # the 3 main ink colours cover this much of the ink (flat colours, not shading) …
LINE_ART_SPREAD = 64  # … and the main ink differs from the paper in brightness (not a foggy photo)
FLAT_DARK = 64  # an image of one colour this dark (or this light) is drawn black (or left white); greys are dithered


def line_art(im: Image.Image) -> bool:
    """A logo, a drawing or flat text rather than a photo, decided on the ink only: the commonest colour is the
    paper (a plain background, transparency already white) and does not count, so a product photographed on
    white is still a photo. Sampled on a 64-dot copy without blending (NEAREST keeps the real colours), 16 levels
    per channel; measured on logos (also as JPEG, up to 4 colours), text and products on a white background."""
    scale = min(1.0, 64 / max(im.size))
    small = im.resize((max(1, round(im.width * scale)), max(1, round(im.height * scale))), Image.NEAREST)
    q = small.convert("RGB").point(lambda v: v & 0xF0)  # the copy is small, never the whole photo
    colors = sorted(q.getcolors(64 * 64) or [], reverse=True)
    paper, ink = colors[0] if colors else None, colors[1:]
    total_ink = sum(n for n, _ in ink)
    if paper is None:
        return False
    if not total_ink:  # one flat colour: a black square or a blank card is a drawing; a flat grey stays a grey tone
        r, g, b = paper[1]
        light = (299 * r + 587 * g + 114 * b) / 1000
        return light < FLAT_DARK or light > 255 - FLAT_DARK
    if sum(n for n, _ in ink[:3]) / total_ink < LINE_ART_INK:
        return False

    def light(rgb):
        r, g, b = rgb
        return (299 * r + 587 * g + 114 * b) / 1000

    return abs(light(paper[1]) - light(ink[0][1])) >= LINE_ART_SPREAD


def otsu(hist: list[int]) -> int:
    """Otsu's cut on a 256-level histogram: levels up to it are the dark class (ink), above it the light one
    (paper). 128 when there are not two levels to split."""
    total, everything, below, below_sum, best = sum(hist), sum(i * c for i, c in enumerate(hist)), 0, 0, (0.0, 128)
    for t in range(256):
        below += hist[t]
        if not below or below == total:
            continue
        below_sum += t * hist[t]
        m0, m1 = below_sum / below, (everything - below_sum) / (total - below)
        spread = below * (total - below) * (m0 - m1) ** 2
        if spread > best[0]:
            best = (spread, t)
    return best[1]


TWO_INKS = (0.005, 0.10, 0.10)  # least share of the image of the dark ink, the lighter ink and the paper …
TWO_INKS_SPREAD = 64  # … whose mean brightness differ this much: a drawing in two inks (text on a light fill)


def ink_levels(im: Image.Image) -> tuple[int, int] | None:
    """A drawing in two inks and paper (black text on a pink fill): the cuts (dark, light) of Otsu's three classes,
    black below `dark`, grey up to `light`, paper above. None when the image is one ink on paper (a cut is enough):
    a class too small (the grey edges of a black logo) or too close in brightness to its neighbour."""
    hist = im.convert("L").histogram()[:256]
    total = sum(hist)
    count, mass = [0] * 257, [0] * 257
    for i, c in enumerate(hist):
        count[i + 1], mass[i + 1] = count[i] + c, mass[i] + i * c
    present = [i for i, c in enumerate(hist) if c]
    if len(present) < 3:
        return None
    best = (0.0, 0, 0)
    for a, t1 in enumerate(present[1:-1], 1):  # cuts at levels that occur: classes [0,t1) [t1,t2) [t2,256)
        w0, s0 = count[t1], mass[t1]
        for t2 in present[a + 1 :]:
            w1, s1 = count[t2] - w0, mass[t2] - s0
            w2, s2 = total - count[t2], mass[256] - mass[t2]
            spread = s0 * s0 / w0 + s1 * s1 / w1 + s2 * s2 / w2
            if spread > best[0]:
                best = (spread, t1, t2)
    _, t1, t2 = best
    w = (count[t1], count[t2] - count[t1], total - count[t2])
    if not all(n >= share * total for n, share in zip(w, TWO_INKS, strict=True)):
        return None
    m = (mass[t1] / w[0], (mass[t2] - mass[t1]) / w[1], (mass[256] - mass[t2]) / w[2])
    if m[1] - m[0] < TWO_INKS_SPREAD or m[2] - m[1] < TWO_INKS_SPREAD:
        return None
    return t1, t2


def threshold_level(im: Image.Image) -> int:
    """The level for a threshold chosen from the image ('L'): black below it. One grey level only: nothing to
    split, so the middle decides (a flat black square prints black, a flat light one stays paper)."""
    hist = im.histogram()[:256]
    if sum(1 for c in hist if c) < 2:
        return 128
    return otsu(hist) + 1


def dither(im: Image.Image, kind: str, level: int | tuple[int, int] = 128) -> Image.Image:
    """'L' -> '1'. kind: fs | atkinson | bayer | threshold (black below `level`; a pair (dark, light): black below
    dark, the grey chessboard up to light, paper above: ink_levels)."""
    if kind == "fs":
        return im.convert("1")
    if kind == "threshold" and isinstance(level, tuple):
        dark, light = level
        black = im.point(lambda p: 0 if p < dark else 255)
        grey = ImageChops.lighter(im.point(lambda p: 0 if p < light else 255), chessboard(im.width, im.height))
        return ImageChops.darker(black, grey).convert("1", dither=Image.NONE)
    if kind == "threshold":
        return im.point(lambda p: 255 if p >= level else 0).convert("1", dither=Image.NONE)
    w, h = im.size
    px = list(im.tobytes())
    if kind == "bayer":
        B = [
            [0, 32, 8, 40, 2, 34, 10, 42],
            [48, 16, 56, 24, 50, 18, 58, 26],
            [12, 44, 4, 36, 14, 46, 6, 38],
            [60, 28, 52, 20, 62, 30, 54, 22],
            [3, 35, 11, 43, 1, 33, 9, 41],
            [51, 19, 59, 27, 49, 17, 57, 25],
            [15, 47, 7, 39, 13, 45, 5, 37],
            [63, 31, 55, 23, 61, 29, 53, 21],
        ]
        out = [0 if px[y * w + x] < (B[y % 8][x % 8] + 0.5) * 4 else 255 for y in range(h) for x in range(w)]
    else:  # atkinson: spreads 6/8 of the error -> lighter, keeps contrast
        buf = [float(v) for v in px]
        out = [255] * (w * h)
        for y in range(h):
            row = y * w
            for x in range(w):
                i = row + x
                old = buf[i]
                new = 0 if old < 128 else 255
                out[i] = new
                err = (old - new) / 8
                if err:
                    for dx, dy in ((1, 0), (2, 0), (-1, 1), (0, 1), (1, 1), (0, 2)):
                        xx, yy = x + dx, y + dy
                        if 0 <= xx < w and yy < h:
                            buf[yy * w + xx] += err
    o = Image.new("L", (w, h))
    o.putdata(out)
    return o.convert("1", dither=Image.NONE)


def photo(
    im: Image.Image,
    width: int,
    gamma: float,
    kind: str,
    brightness: float = 1.0,
    level: int | tuple[int, int] | None = None,
    flat: bool = False,
) -> Image.Image:
    """Prepared like the R6 winners: autocontrast, gamma, unsharp, dither. threshold: black below `level`
    (0-255; a pair: two inks, dither); None picks the level between ink and paper on the resized image. flat:
    already through flatten()."""
    im = (im if flat else flatten(im)).convert("L")
    h = max(1, round(im.height * width / im.width))
    im = im.resize((width, h), Image.LANCZOS)
    if kind != "threshold":
        im = ImageOps.autocontrast(im, cutoff=1)
        if gamma != 1.0:
            lut = [round(255 * (i / 255) ** (1 / gamma)) for i in range(256)]
            im = im.point(lut)
        if brightness != 1.0:
            im = ImageEnhance.Brightness(im).enhance(brightness)
        im = im.filter(ImageFilter.UnsharpMask(radius=1.5, percent=80, threshold=2))
        return dither(im, kind)
    return dither(im, kind, threshold_level(im) if level is None else level)


MASKS = ("circle", "ellipse", "rounded")  # mask=: the shape kept; outside it is paper


def parse_crop(text) -> tuple[tuple[float, bool], ...] | None:
    """crop=x,y,w,h -> four (number, is a percentage): pixels (120, 120px) or % of the image's width (x, w) or height
    (y, h), mixed as written. None when it is not four numbers."""
    parts = [p for p in re.split(r"[,\s]+", str(text).strip().lower()) if p]
    if len(parts) != 4:
        return None
    out = []
    for p in parts:
        pct = p.endswith("%")
        try:
            v = float(p[:-1] if pct else p.removesuffix("px"))
        except ValueError:
            return None
        if not math.isfinite(v):
            return None
        out.append((v, pct))
    return tuple(out)


def crop_box(spec, size: tuple[float, float]) -> tuple[tuple[float, float, float, float] | None, bool]:
    """(left, top, right, bottom) of crop= `spec` in an image of `size`, kept inside the image, and whether it had to
    be (a box partly outside); None when nothing is left of it (outside the image, or no width or height)."""
    W, H = size
    x, y, w, h = (v * (H if i % 2 else W) / 100 if pct else v for i, (v, pct) in enumerate(spec))
    if w <= 0 or h <= 0:
        return None, False
    asked = (x, y, x + w, y + h)
    box = (max(0.0, x), max(0.0, y), min(float(W), x + w), min(float(H), y + h))
    if box[2] - box[0] < 1 or box[3] - box[1] < 1:  # less than a pixel of the image in it
        return None, False
    return box, box != asked


def masked(im: Image.Image, shape: str, radius: int = 0) -> Image.Image:
    """A mode '1' image kept inside `shape` (MASKS), white (paper) outside it: a circle centred, as wide as the
    shorter side; an ellipse touching the four sides; a rectangle with corners rounded by `radius` dots. Drawn at
    the printed size without blending, so its edge is a clean line of dots (no grey to dither)."""
    w, h = im.size
    keep = Image.new("1", (w, h), 0)
    d = ImageDraw.Draw(keep)
    if shape == "circle":
        s = min(w, h)
        x0, y0 = (w - s) // 2, (h - s) // 2
        d.ellipse((x0, y0, x0 + s - 1, y0 + s - 1), fill=1)
    elif shape == "ellipse":
        d.ellipse((0, 0, w - 1, h - 1), fill=1)
    else:
        d.rounded_rectangle((0, 0, w - 1, h - 1), radius=max(0, min(radius, min(w, h) // 2)), fill=1)
    return Image.composite(im.convert("1"), Image.new("1", (w, h), 1), keep)


# The light grey of a table's style=zebra rows: square dots of SHADE_DOT dots, every SHADE_STEP dots, every other
# one left out like a chessboard of cells (12.5% ink). Chosen on paper (MTP-II, 16/11) among 2-dot squares every 3, 4
# and 6 dots and 3-dot squares every 6: every 3 is heavy, every 6 reads as a texture, 3-dot squares read as accents
# above the letters. Never a 1-dot checkerboard: it smears into black on the MTP-II.
SHADE_DOT, SHADE_STEP = 2, 4
SHADE_HALO = (8, 2)  # dots of paper kept white beside and above/below every letter: no dot between two letters
# or in the column of space between two cells (a dot there reads as a colon or a comma), none touching the text


def shade(im: Image.Image, box: tuple[int, int, int, int]) -> Image.Image:
    """The grey dots behind the text in box (x0, y0, x1, y1) of a mode 'L' or '1' image, away from its ink. The
    pattern is anchored to the image, so rows shaded one after the other line up."""
    g = im.convert("L")
    x0, y0, x1, y1 = box
    across, down = SHADE_HALO
    near = g.crop(box).filter(ImageFilter.MinFilter(2 * down + 1))  # the ink, grown by the halo
    wide = near.copy()
    for dx in range(down + 1, across + 1):  # then sideways, to the halo's width
        for sx in (dx, -dx):
            shifted = Image.new("L", near.size, 255)
            shifted.paste(near, (sx, 0))
            wide = ImageChops.darker(wide, shifted)
    px, out = wide.load(), g.copy()
    d = ImageDraw.Draw(out)
    for y in range(y0 - y0 % SHADE_STEP, y1, SHADE_STEP):
        for x in range(x0 - x0 % SHADE_STEP, x1, SHADE_STEP):
            if (x // SHADE_STEP + y // SHADE_STEP) % 2:
                continue
            cells = [(a, b) for a in range(x, x + SHADE_DOT) for b in range(y, y + SHADE_DOT)]
            if all(x0 <= a < x1 and y0 <= b < y1 and px[a - x0, b - y0] > 127 for a, b in cells):
                d.rectangle((x, y, x + SHADE_DOT - 1, y + SHADE_DOT - 1), fill=0)
    return out.convert("1", dither=Image.NONE) if im.mode == "1" else out


# Grey text (.shade on text): the glyphs' black kept on a chessboard of GREY_DOT-dot squares, half their dots (an
# ordered dither at 50%). Not the light grey behind table text (12.5%, made to stay off the letters): on strokes of
# 2-3 dots it would leave almost nothing. Never a 1-dot chessboard: it smears into black on the MTP-II. Below
# GREY_TEXT_MIN_PX the strokes are 1-2 dots and half of them may vanish on paper (F207).
GREY_DOT, GREY_TEXT_MIN_PX = 2, 20  # paper, 07/12: 20px and up read well, 16px faint


def grey_ink(im: Image.Image, x0: int = 0, y0: int = 0) -> Image.Image:
    """A glyph drawn grey (mode L, black on white; its ink: below 128): its ink kept on the chessboard, the rest
    paper. (x0, y0): where the picture's corner falls on its line, so glyphs side by side share one chessboard."""
    g = im.convert("L")
    ink = g.point(lambda v: 0 if v < 128 else 255)
    return ImageChops.lighter(ink, chessboard(g.width, g.height, x0, y0))


def chessboard(width: int, height: int, x0: int = 0, y0: int = 0) -> Image.Image:
    """The grey of grey text, GREY_DOT-dot squares ('L': 0 where it keeps ink), its corner at (x0, y0) of the
    pattern."""
    step = 2 * GREY_DOT
    rows = [bytes(0 if ((x + x0) // GREY_DOT + k) % 2 == 0 else 255 for x in range(width)) for k in (0, 1)]
    band = b"".join(rows[(y + y0) // GREY_DOT % 2] for y in range(step))  # one period down: row by row from y0
    data = band * (height // step + 1)
    return Image.frombytes("L", (width, height), data[: width * height])


def thicken_down(im: Image.Image, ink: int = 0) -> Image.Image:
    """A glyph's ink grown one dot down (mode L; ink 0: black on white, 255: white on black): the printer font's
    1-dot horizontal strokes (a hyphen, the bar of a T) become 2 dots, as at 2x. White on black they closed up at
    1 dot, even bold (MTP-II, paper 18/11); with the bold's dot to the right, a heavy glyph is 2 dots both ways."""
    g = im.convert("L")
    down = Image.new("L", g.size, 255 - ink)
    down.paste(g.crop((0, 0, g.width, max(1, g.height - 1))), (0, 1))
    return ImageChops.darker(g, down) if ink == 0 else ImageChops.lighter(g, down)


def vstack(parts: list, width: int, mode: str = "1", margin: int = 0) -> Image.Image:
    """Images one under the other on a white page `width` wide (and `margin` white dots above and below)."""
    out = Image.new(mode, (width, max(1, sum(p.height for p in parts) + 2 * margin)), 1 if mode == "1" else 255)
    y = margin
    for p in parts:
        out.paste(p.convert(mode) if p.mode != mode else p, (0, y))
        y += p.height
    return out


def place(im: Image.Image, width: int, align: str = "center") -> Image.Image:
    """Pads a '1' image to the full paper width."""
    out = Image.new("1", (width, im.height), 1)
    x = {"left": 0, "right": width - im.width}.get(align, (width - im.width) // 2)
    out.paste(im, (max(0, x), 0))
    return out


@functools.lru_cache(maxsize=8)
def mark_line(width: int) -> Image.Image:
    """The printed cut/tear mark (--marks): 1 dot, 4 on / 4 off. Chosen on paper 08/11 among 11 shapes: the most
    discreet, and cutting or tearing on it leaves only faint dots on either piece. Cached: do not modify it."""
    row = (bytes([0x0F]) * (width // 8 + 1))[: (width + 7) // 8]  # mode '1': 0 bits are black
    return Image.frombytes("1", (width, 1), row)


def divider(width: int, style: str = "solid", thickness: int = 2, pad: int = 6) -> Image.Image:
    t = max(1, thickness)
    h = pad * 2 + (t * 3 if style == "double" else t * 3 if style == "wavy" else t)
    im = Image.new("1", (width, h), 1)
    d = ImageDraw.Draw(im)
    y = pad
    if style == "dashed" or style == "cut":
        x0 = 28 if style == "cut" else 0
        for x in range(x0, width, 12):
            d.rectangle((x, y, min(x + 7, width - 1), y + t - 1), fill=0)
    elif style == "dotted":
        step = max(6, t * 3)
        for x in range(0, width, step):
            d.rectangle((x, y, x + t - 1, y + t - 1), fill=0)
    elif style == "double":
        d.rectangle((0, y, width - 1, y + t - 1), fill=0)
        d.rectangle((0, y + 2 * t, width - 1, y + 3 * t - 1), fill=0)
    elif style == "wavy":
        amp, per = t, 16
        pts = [(x, y + amp + amp * math.sin(2 * math.pi * x / per)) for x in range(width)]
        d.line(pts, fill=0, width=t)
    else:
        d.rectangle((0, y, width - 1, y + t - 1), fill=0)
    if style == "cut":
        _scissors(d, 2, y + t // 2)
    return im


def frame(width: int, height: int, style: str = "solid", thickness: int = 2, top: int = 0) -> Image.Image:
    """A box's frame (mode '1'), its top line `top` dots down (a title on the border sits above it), drawn with the
    divider's lines (dashes of 8 dots, dots as thick as the line; double: two lines, one line apart). The dashes and
    dots are spread so that each side starts and ends on one: the corners are always inked and the frame reads
    closed."""
    t = max(1, thickness)
    im = Image.new("1", (width, height), 1)
    d = ImageDraw.Draw(im)

    def rect(x0: int, y0: int, x1: int, y1: int, line: str) -> None:
        for a0, a1, b, across in ((x0, x1, y0, True), (x0, x1, y1 - t + 1, True), (y0, y1, x0, False),
                                  (y0, y1, x1 - t + 1, False)):  # fmt: skip
            for p, q in _pieces(a1 - a0 + 1, line, t):
                box = (a0 + p, b, a0 + q, b + t - 1) if across else (b, a0 + p, b + t - 1, a0 + q)
                d.rectangle(box, fill=0)

    if style == "double":
        rect(0, top, width - 1, height - 1, "solid")
        rect(2 * t, top + 2 * t, width - 1 - 2 * t, height - 1 - 2 * t, "solid")
    else:
        rect(0, top, width - 1, height - 1, style)
    return im


def _pieces(length: int, style: str, t: int) -> list[tuple[int, int]]:
    """Where the inked pieces of a side `length` dots long go: (start, end) from its start, the first and the last
    at its ends."""
    piece, period = (8, 12) if style == "dashed" else (t, max(6, t * 3)) if style == "dotted" else (length, length)
    if piece >= length:
        return [(0, length - 1)]
    n = max(2, round((length - piece) / period) + 1)
    step = (length - piece) / (n - 1)
    return [(round(i * step), round(i * step) + piece - 1) for i in range(n)]


# corner= on a box: its corners cut diagonally, rounded, or its ends half circles as tall as it is. k, the "reach"
# of a corner: how far it goes along each side (a chamfer's leg, a round corner's radius, half a pill's height).
CORNERS = ("chamfer", "round", "pill")


def corner_mask(w: int, h: int, corner: str, k: int, inset: int = 0) -> Image.Image:
    """The shape of a box w x h with these corners, `inset` dots in from its edge (mode 'L', 255 inside): the line
    parallel to the edge, so a frame's inner edge, or how far from it text must stay."""
    m = Image.new("L", (w, h), 0)
    x0 = y0 = inset
    x1, y1 = w - 1 - inset, h - 1 - inset
    if x1 < x0 or y1 < y0:
        return m
    d = ImageDraw.Draw(m)
    most = min(x1 - x0 + 1, y1 - y0 + 1) // 2
    if corner == "chamfer":  # the diagonal moved in by `inset` cuts the inner corner's legs by inset x (2 - √2)
        c = max(0, min(most, round(k - inset * (2 - math.sqrt(2)))))
        d.polygon([(x0 + c, y0), (x1 - c, y0), (x1, y0 + c), (x1, y1 - c), (x1 - c, y1), (x0 + c, y1), (x0, y1 - c),
                   (x0, y0 + c)], fill=255)  # fmt: skip
    else:  # round and pill: the same centre, a radius `inset` shorter
        d.rounded_rectangle((x0, y0, x1, y1), radius=max(0, min(most, k - inset)), fill=255)
    return m


def corner_inside(w: int, h: int, corner: str, k: int, x: float, y: float, inset: float, sides: bool = True) -> bool:
    """Whether the point (x, y) of a box w x h with these corners is `inset` dots or more inside its edge (sides=False:
    inside its corners' diagonal or arc only, however near its straight sides)."""
    u, v = min(x, w - 1 - x), min(y, h - 1 - y)  # from the nearest side, and from the nearest top or bottom
    if sides and (u < inset or v < inset):
        return False
    if corner == "chamfer":
        return u + v >= k + inset * math.sqrt(2)
    if u >= k or v >= k:
        return True
    return math.hypot(k - u, k - v) <= k - inset


def cornered_frame(width: int, height: int, style: str, thickness: int, top: int, corner: str, k: int):
    """frame() with corners (CORNERS): the line follows the diagonal or the curve, `thickness` dots across it, and
    nothing is drawn outside the shape. Dashes and dots are spread on each straight side and on each corner, so
    both ends of a corner are inked, as frame() inks its corners."""
    t, h = max(1, thickness), height - top
    rings = [(0, t), (2 * t, t)] if style == "double" else [(0, t)]  # (where each line starts, how thick)
    ring = Image.new("L", (width, h), 0)
    for at, across in rings:
        outer, inner = corner_mask(width, h, corner, k, at), corner_mask(width, h, corner, k, at + across)
        ring = ImageChops.lighter(ring, ImageChops.subtract(outer, inner))
    dots = None
    if style in ("dashed", "dotted"):
        pattern, dots = _corner_pattern(width, h, style, t, corner, k)
        ring = ImageChops.multiply(ring, pattern)
    if dots is not None:
        ring = ImageChops.lighter(ring, dots)
    im = Image.new("1", (width, height), 1)
    im.paste(0, (0, top), ring.point(lambda p: 255 if p > 127 else 0).convert("1"))
    return im


def _corner_pattern(w: int, h: int, style: str, t: int, corner: str, k: int) -> tuple:
    """Where a dashed or dotted frame with corners is inked: (the part of the line kept, the dots drawn whole; mode
    'L', 255). The pieces of each straight side as frame() spreads them; on each corner, those spread along its
    diagonal or arc, measured on the line's middle: a dash, the line there; a dot, a square as thick as the line
    centred on it (a sliver of the line would be a speck)."""
    m = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(m)
    deep = max(k, t)
    for length, across in ((w - 2 * k, True), (h - 2 * k, False)):
        if length <= 0:
            continue
        for p, q in _pieces(length, style, t):
            if across:  # the top and the bottom
                d.rectangle((k + p, 0, k + q, deep - 1), fill=255)
                d.rectangle((k + p, h - deep, k + q, h - 1), fill=255)
            else:  # the two sides
                d.rectangle((0, k + p, deep - 1, k + q), fill=255)
                d.rectangle((w - deep, k + p, w - 1, k + q), fill=255)
    if corner == "chamfer":
        mid = max(1, round((k - t / 2 * (2 - math.sqrt(2))) * math.sqrt(2)))
    else:
        mid = max(1, round(math.pi / 2 * max(1, k - t / 2)))
    pieces = _pieces(mid, style, t)
    if style == "dotted":
        dots = Image.new("L", (w, h), 0)
        dd, r, far = ImageDraw.Draw(dots), k - t / 2, k + t / math.sqrt(2) - t / 2  # (far: the diagonal's ends)
        for p, _ in pieces:
            f = (p + (t - 1) / 2) / max(1, mid - 1)  # from the side (u = 0, v = k) to the top (u = k, v = 0)
            if corner == "chamfer":
                u, v = t / 2 + f * (far - t / 2), far - f * (far - t / 2)
            else:
                u, v = k - r * math.cos(f * math.pi / 2), k - r * math.sin(f * math.pi / 2)
            x0, y0 = round(u - t / 2), round(v - t / 2)
            for x in (x0, w - x0 - t):
                for y in (y0, h - y0 - t):
                    dd.rectangle((x, y, x + t - 1, y + t - 1), fill=255)
        return m, dots
    px = m.load()
    for u in range(min(k, w)):
        for v in range(min(k, h)):
            if corner == "chamfer":  # from the side (u = 0, v = k) to the top (u = k, v = 0)
                f = min(1.0, max(0.0, (u - v + k) / (2 * k)))
            else:
                f = math.atan2(k - v, k - u) / (math.pi / 2)
            s = f * (mid - 1)
            if any(p - 0.5 <= s <= q + 0.5 for p, q in pieces):
                for x, y in ((u, v), (w - 1 - u, v), (u, h - 1 - v), (w - 1 - u, h - 1 - v)):
                    px[x, y] = 255
    return m, None


def _scissors(d, x, y):
    # two rings and crossing blades, 2-dot strokes
    d.ellipse((x, y - 9, x + 7, y - 2), outline=0, width=2)
    d.ellipse((x, y + 2, x + 7, y + 9), outline=0, width=2)
    d.line((x + 6, y - 4, x + 22, y + 4), fill=0, width=2)
    d.line((x + 6, y + 4, x + 22, y - 4), fill=0, width=2)


@functools.lru_cache(maxsize=256)
def qr_matrix(data: str, ecc: str, version: int) -> tuple:
    """Cached: layout, preview heights and drawing each need the matrix (3 encodings per label before); always called
    with the version positionally, so they share one key. version: the one a firmware draws (QRRow.version), at the
    error correction asked; 0: the smallest the content fits."""
    import segno

    if version:
        q = segno.make(data, error=ecc.lower(), version=version, micro=False, boost_error=False)
    else:
        q = segno.make(data, error=ecc.lower(), micro=False)
    return tuple(tuple(r) for r in q.matrix)


@functools.lru_cache(maxsize=256)
def qr_versions(data: str, ecc: str) -> tuple[int, int]:
    """(the version the content needs with segno's mode choice, the version it needs if the printer encodes it in
    byte mode). Numeric content stays numeric (a firmware does it, MTP-II 16/11); anything else counts as the UTF-8
    bytes sent, the most a firmware could need (41: more than any QR holds). Raises when no QR holds it at all."""
    import segno

    q = segno.make(data, error=ecc.lower(), micro=False)
    if q.mode == "numeric":
        return q.version, q.version
    try:
        worst = segno.make(data.encode("utf-8"), error=ecc.lower(), micro=False, mode="byte").version
    except Exception:  # noqa: BLE001 - segno.DataOverflowError: more than version 40 holds in bytes
        worst = 41
    return q.version, max(q.version, worst)


def qr_image(data: str, module: int, ecc: str, border: int = 0, version: int = 0) -> Image.Image:
    m = qr_matrix(data, ecc, version)
    n = len(m) + 2 * border
    im = Image.new("1", (n * module, n * module), 1)
    d = ImageDraw.Draw(im)
    for y, row in enumerate(m):
        for x, v in enumerate(row):
            if v:
                X, Y = (x + border) * module, (y + border) * module
                d.rectangle((X, Y, X + module - 1, Y + module - 1), fill=0)
    return im


def matrix_image(m, module: int, border: int = 2) -> Image.Image:
    n_h, n_w = len(m) + 2 * border, len(m[0]) + 2 * border
    im = Image.new("1", (n_w * module, n_h * module), 1)
    d = ImageDraw.Draw(im)
    for y, row in enumerate(m):
        for x, v in enumerate(row):
            if v:
                X, Y = (x + border) * module, (y + border) * module
                d.rectangle((X, Y, X + module - 1, Y + module - 1), fill=0)
    return im


def datamatrix_image(data: str, module: int, border: int = 2) -> Image.Image:
    from ppf.datamatrix import DataMatrix

    return matrix_image(DataMatrix(data).matrix, module, border)


def pdf417_image(data: str, module: int, ratio: int = 3, columns: int = 4, padding: int = 4) -> Image.Image:
    import pdf417gen

    codes = pdf417gen.encode(data, columns=columns, security_level=2)
    return pdf417gen.render_image(codes, scale=module, ratio=ratio, padding=padding).convert("1", dither=Image.NONE)
