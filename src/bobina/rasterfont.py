"""Raster text: blocks whose font is not the printer's own (front matter `fonts:` roles and aliases).

Fonts resolve to bundled files first (same result on every machine), then to system fonts via
fontconfig. Sizes are physical (named sizes -> mm -> dots for the profile's dpi). Quality is judged
from the font test registry (docs/printers/mtp-ii-58.md, tests F1/F2/R5) or, for untested fonts,
by measuring the stem."""

from __future__ import annotations

import dataclasses
import re
import shutil
import subprocess
from dataclasses import dataclass
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

from . import imaging, paths

SIZES_MM = {"small": 1.5, "normal": 2.5, "large": 3.5, "title": 5.0, "huge": 8.0}
SIZE_RE = re.compile(r"^(\d)x(?:(\d))?$")  # 2x, 1x2: the printer font's multipliers (width x height)
SIZE_HINT = "16px, 2mm, small, normal, large, title, huge or 2x"

# family -> (regular, bold) bundled files
BUNDLED = {
    "atkinson hyperlegible": ("AtkinsonHyperlegible-Regular.ttf", "AtkinsonHyperlegible-Bold.ttf"),
    "ibm plex mono": ("IBMPlexMono-Regular.ttf", "IBMPlexMono-Bold.ttf"),
    "barlow condensed": ("BarlowCondensed-Regular.ttf", "BarlowCondensed-SemiBold.ttf"),
    "terminus": ("TerminusTTF-4.49.3.ttf", "TerminusTTF-Bold-4.49.3.ttf"),
    "spleen": ("spleen-12x24.otf", "spleen-12x24.otf"),
    "dejavu sans": ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf"),
}
# tested minimum px at 203 dpi (F1, F2, R5): below this, a nudge with the evidence
TESTED_MIN = {
    "terminus": (12, "R5-04"),
    "spleen": (12, "F2"),
    "atkinson hyperlegible": (14, "F2"),
    "ibm plex mono": (16, "F1"),
    "barlow condensed": (20, "F2"),
    "z003": (28, "F1-16"),
    "dejavu sans": (16, "F1"),
    "liberation sans narrow": (20, "F2"),
    "charter": (20, "F2"),
}
DEFAULT_ROLES = {"body": "native", "title": "native", "code": "IBM Plex Mono"}


@dataclass
class FontRef:
    family: str
    path: str
    bundled: bool


@lru_cache(maxsize=64)  # each unknown family runs fc-match once; bounded for long-running callers
def resolve(family: str, bold: bool = False) -> FontRef | None:
    key = family.strip().lower()
    if key in BUNDLED:
        f = BUNDLED[key][1 if bold else 0]
        return FontRef(family, str(paths.fonts_dir() / f), True)
    if not shutil.which("fc-match"):
        return None
    pattern = f"{family}:style=Bold" if bold else family
    try:
        r = subprocess.run(["fc-match", "-f", "%{family}\n%{file}", pattern], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    lines = r.stdout.splitlines()
    if len(lines) < 2:
        return None
    fams = [x.strip().lower() for x in lines[0].split(",")]
    if key not in fams and not any(key in x for x in fams):
        return None  # fontconfig substituted another font: treat as missing
    return FontRef(family, lines[1], False)


@lru_cache(maxsize=64)  # a document cannot grow memory with 1000 sizes (sizes are clamped too, px_for)
def load(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


PX_MIN, PX_MAX = 6, 400  # 400 px = 50 mm: taller than the paper is wide


def px_for(size: str | None, profile, default_px: int = 20, nudges=None, line: int | None = None) -> int:
    """A raster font's size in dots, the same for every block that draws text: a name (small…huge, physical), Npx,
    Nmm, N, or a printer multiplier (2x, 1x2: the printer font's height times the second digit). Out of range:
    clamped (F205); not a size: default_px (M101)."""
    px = _px(size, profile, default_px)
    if px is None:
        if nudges is not None:
            nudges.add("M101", f"size={size}: not a size", line, SIZE_HINT)
        return default_px
    m = SIZE_RE.match(str(size or ""))
    if m and m.group(2) and m.group(1) != m.group(2) and nudges is not None:
        nudges.add("F303", f"size {size}: a raster font scales evenly, so the height was used ({px}px)", line,
                   f"write {m.group(2)}x or {px}px")  # fmt: skip
    if PX_MIN <= px <= PX_MAX:
        return px
    clamped = min(max(px, PX_MIN), PX_MAX)
    if nudges is not None:
        nudges.add("F205", f"font size {size} is out of range: using {clamped}px", line, f"use {PX_MIN} to {PX_MAX}px")
    return clamped


def readable(size, profile) -> bool:
    """Whether px_for can read this size (a name, Npx, Nmm, N, 2x or 1x2)."""
    return _px(size, profile, 0) is not None


def _px(size, profile, default_px: int) -> int | None:
    if not size:
        return default_px
    s = str(size)
    if s in SIZES_MM:
        return profile.mm_to_dots(SIZES_MM[s])
    if s.endswith("px") and s[:-2].replace(".", "", 1).isdigit():
        return int(float(s[:-2]))
    if s.endswith("mm") and s[:-2].replace(".", "", 1).isdigit():
        return profile.mm_to_dots(float(s[:-2]))
    if s.isdigit():
        return int(s)
    m = SIZE_RE.match(s)
    if m:
        return profile.cell[1] * int(m.group(2) or m.group(1))
    return None


def stem_width(path: str, size: int) -> int:
    """Measured thickness (dots) of the vertical stem of 'l' at this size."""
    f = load(path, size)
    im = Image.new("L", (size * 2, size * 2), 255)
    ImageDraw.Draw(im).text((size // 2, size // 4), "l", font=f, fill=0)
    bw = im.point(lambda v: 0 if v < 128 else 255)
    box = Image.eval(bw, lambda v: 255 - v).getbbox()
    if not box:
        return 0
    y = (box[1] + box[3]) // 2
    row = [bw.getpixel((x, y)) for x in range(box[0], box[2])]
    best = run = 0
    for v in row:
        run = run + 1 if v == 0 else 0
        best = max(best, run)
    return best


def user_registry() -> dict:
    """Fonts the user tested and marked: ~/.config/bobina/fonts.toml  {family: {min_px, note}}."""
    import tomllib

    p = paths.config_dir() / "fonts.toml"
    try:
        return {k.lower(): v for k, v in tomllib.loads(p.read_text()).items() if isinstance(v, dict)}
    except (OSError, ValueError):
        return {}


def mark(family: str, min_px: int, note: str = ""):
    reg = user_registry()
    reg[family.lower()] = {"family": family, "min_px": int(min_px), "note": note}
    lines = []
    for k, v in reg.items():
        lines.append(f'["{v.get("family", k)}"]')
        lines.append(f"min_px = {int(v['min_px'])}")
        if v.get("note"):
            lines.append('note = "' + str(v["note"]).replace('"', "'") + '"')
        lines.append("")
    p = paths.config_dir() / "fonts.toml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(lines))


def judge(family: str, ref: FontRef, px: int, bold: bool, nudges, line: int):
    key = family.lower()
    user = user_registry().get(key)
    if user:
        if px < int(user["min_px"]):
            nudges.add(
                "F201",
                f'font "{family}" at {px}px is below the minimum you marked',
                line,
                f"use ≥ {user['min_px']}px",
                "fonts.toml",
            )
        return
    if key in TESTED_MIN:
        lo, ev = TESTED_MIN[key]
        if px < lo:
            nudges.add("F201", f'font "{family}" at {px}px is below its tested minimum', line, f"use ≥ {lo}px", ev)
        return
    w = stem_width(ref.path, px)
    if w < 2:
        nudges.add(
            "F202",
            f'untested font "{family}" at {px}px: stems {w} dot(s) thick print broken',
            line,
            "use a larger size or a bold weight; or test it: bobina fonts test",
            "R4-01",
        )


@lru_cache(maxsize=64)
def cmap(path: str) -> frozenset[int]:
    from fontTools.ttLib import TTFont

    try:
        return frozenset(TTFont(path, lazy=True, fontNumber=0).getBestCmap())
    except Exception:  # noqa: BLE001 - Type1 and odd formats: assume full coverage
        return frozenset()


@dataclass
class Tok:
    text: str
    path: str
    px: int
    bold: bool = False
    italic: bool = False
    underline: bool = False
    strike: bool = False
    invert: bool = False
    space: bool = False
    brk: bool = False
    tracking: int = 0
    glue: bool = False  # part of the word before it (another script, another font): never a line break before it
    icon: str = ""  # an icon (:fragile:) drawn as a square the height of the letters, not a glyph of the font
    heavy: bool = False  # white on black below the size the paper holds (layout.whiten): bold, and a synthetic bold
    # (no bold file: the printer font's look) a dot taller too
    shade: bool = False  # grey text (.shade): its ink on a chessboard (imaging.grey_ink)

    @property
    def font(self):
        return load(self.path, self.px)

    def icon_px(self) -> int:
        asc, desc = self.font.getmetrics()
        return max(8, round((asc + desc) * 0.9))

    def width(self) -> int:
        if self.icon:
            return self.icon_px() + self.tracking
        w = self.font.getlength(self.text) + self.tracking * len(self.text)
        return int(round(w + (self.px * 0.1 if self.italic and not self.space else 0)))


def _heavy(im: Image.Image, t: Tok, line_h: int, top: int = 0, bottom: int | None = None) -> Image.Image:
    """The one place a raster glyph is drawn heavy (Tok.heavy): a font without a bold file (the printer font's look)
    a dot taller, into one more row (a descender in the last row grows into the leading below); a bold face is heavy
    enough (R2-12). Inverted, its black box (rows top to bottom: a span smaller than its line has its own) stays as
    it is: only the white ink grows, inside it."""
    if not t.heavy or "bold" in t.path.lower():
        return im
    tall = Image.new("L", (im.width, line_h + 1), 255)
    tall.paste(im, (0, 0))
    if not t.invert:
        return imaging.thicken_down(tall)
    box = (0, top, im.width, (line_h - 1 if bottom is None else bottom) + 1)
    tall.paste(imaging.thicken_down(tall.crop(box), 255), box[:2])
    return tall


def draw_tok(t: Tok, ascent: int, line_h: int, line_px: int = 0) -> Image.Image:
    """A token drawn on a line whose letters rise `ascent` dots above the baseline, `line_h` tall. line_px: the
    biggest size on the line; an inverted token smaller than it (a span's size=) gets a box of its own height."""
    w = max(1, t.width())
    im = Image.new("L", (w, line_h), 255)
    d = ImageDraw.Draw(im)
    fa, fd = t.font.getmetrics()
    top, bottom = 0, line_h - 1
    if t.invert:
        if t.px < line_px:  # beside bigger letters (a span's size=): its own letters' height on the baseline
            top, bottom = ascent - fa, ascent + fd - 1
        d.rectangle((0, top, w - 1, bottom), fill=0)
    ink = 255 if t.invert else 0
    if t.icon:
        from . import icons

        s = t.icon_px()
        mark = icons.load(t.icon, s).convert("L")
        if t.invert:
            mark = mark.point(lambda v: 255 - v)
        im.paste(mark, (0, max(0, (line_h - s) // 2)))
    elif not t.space:
        pieces = [(0.0, t.text)]
        if t.tracking:  # letter spacing: glyph by glyph (kerning is dropped, as it would be anyway)
            pieces, x = [], 0.0
            for ch in t.text:
                pieces.append((x, ch))
                x += t.font.getlength(ch) + t.tracking
        for x, txt in pieces:
            d.text((x, ascent - fa), txt, font=t.font, fill=ink)
            if t.bold and "bold" not in t.path.lower():  # synthetic bold for fonts without a bold file
                d.text((x + 1, ascent - fa), txt, font=t.font, fill=ink)
        im = _heavy(im, t, line_h, top, bottom)
    if t.italic and not t.icon:  # an icon is not slanted
        im = im.transform(
            im.size,
            Image.AFFINE,
            (1, 0.2, -0.2 * ascent, 0, 1, 0),
            resample=Image.BICUBIC,
            fillcolor=0 if t.invert else 255,
        )
    th = max(2, t.px // 12)
    if t.underline:
        d = ImageDraw.Draw(im)
        d.rectangle((0, ascent + 2, w - 1, ascent + 1 + th), fill=ink)
    if t.strike:
        d = ImageDraw.Draw(im)
        y = ascent - int(t.px * 0.3)
        d.rectangle((0, y, w - 1, y + th - 1), fill=ink)
    if t.shade:  # grey text: its letters and lines on the chessboard (inverted: its black box)
        im = imaging.grey_ink(im)
    return im


def checkbox(px: int, done: bool) -> Image.Image:
    s = max(10, int(px * 0.75))
    im = Image.new("L", (s + 6, s), 255)
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, s - 1, s - 1), outline=0, width=2)
    if done:
        d.line((3, s // 2, s // 2 - 1, s - 4, s - 3, 3), fill=0, width=max(2, s // 6))
    return im


# Scripts written without spaces between words: a line may break between any two letters (clusters)
UNSPACED = {"Hani", "Hira", "Kana", "Bopo", "Thai", "Laoo", "Khmr", "Mymr", "Tibt"}
PREPOSED = set("\u0e40\u0e41\u0e42\u0e43\u0e44\u0ec0\u0ec1\u0ec2\u0ec3\u0ec4")  # Thai, Lao: before their consonant


def _unspaced(text: str) -> bool:
    from .scriptfonts import script_of

    return any(script_of(c) in UNSPACED for c in text)


def _breaks(text: str) -> list[int]:
    """Offsets where a line may break inside `text`: before a letter, never before a combining mark or a skin
    tone, after a virama (conjunct) or after a vowel written before its consonant."""
    import unicodedata

    out = []
    for i in range(1, len(text)):
        a, b = text[i - 1], text[i]
        if unicodedata.category(b).startswith("M") or b in "\u200c\u200d" or a in "\u200c\u200d":
            continue
        if unicodedata.combining(a) == 9 or a in PREPOSED or "\U0001f3fb" <= b <= "\U0001f3ff":
            continue
        out.append(i)
    return out


SOFT_AFTER = frozenset("/?&=-_.#")  # a word longer than the line is cut right after one of these when it can


def soft_break(text: str, at: int) -> bool:
    """Whether a word cut at offset `at` of its `text` is cut where an address reads well: right after / ? & = - _
    . or # (consulta?|chave=\u2026, gov.|br/\u2026), never between two of them (https:/|/), nor after a . between digits
    (19.|90 is a decimal; a - between digits, a date or a range, is a fine place). The cut itself is wrap_words'
    and layout_lines': they prefer the last such place that leaves the line at least half full."""
    if not 0 < at < len(text) or text[at - 1] not in SOFT_AFTER or text[at] in SOFT_AFTER:
        return False
    return not (text[at - 1] == "." and at > 1 and text[at - 2].isdigit() and text[at].isdigit())


def _cut(u: list[Tok], room: int) -> tuple[list[Tok], list[Tok]]:
    """A word (a token and the parts glued to it) wider than a line, cut in two: the head that fills `room` dots,
    cut at the last soft_break that leaves the line at least half full, else at the last letter that fits (never
    inside a cluster, an icon or a wide character: _breaks). Nothing fits (one letter or icon wider than the line):
    that one alone, so nothing is lost; nothing left to cut (one letter or icon): the word whole and no rest."""
    text = "".join(t.text for t in u)
    places: list[tuple[int, int, int]] = []  # (token, offset in it, offset in text) of each place that fits
    x = g = 0
    for i, t in enumerate(u):
        if i:
            places.append((i, 0, g))
        tw = t.width()
        if x + tw > room:
            for o in _breaks(t.text):
                if x + dataclasses.replace(t, text=t.text[:o]).width() > room:
                    break
                places.append((i, o, g + o))
            break
        x, g = x + tw, g + len(t.text)
    if not places:  # the first letter (or icon) alone
        o = next(iter(_breaks(u[0].text)), 0)
        if o:
            places.append((0, o, o))
        elif len(u) > 1:
            places.append((1, 0, len(u[0].text)))
        else:
            return u, []
    i, o, _ = places[-1]
    for p in reversed(places):
        head = u[: p[0]] + ([dataclasses.replace(u[p[0]], text=u[p[0]].text[: p[1]])] if p[1] else [])
        if 2 * sum(t.width() for t in head) < room:
            break
        if soft_break(text, p[2]):
            i, o = p[0], p[1]
            break
    if not o:
        return u[:i], [dataclasses.replace(u[i], glue=False), *u[i + 1 :]]
    t = u[i]
    return [*u[:i], dataclasses.replace(t, text=t.text[:o])], [
        dataclasses.replace(t, text=t.text[o:], glue=False),
        *u[i + 1 :],
    ]


def _split(t: Tok, room: int) -> tuple[Tok | None, Tok]:
    """The longest head of `t` that fits in `room` dots (at a break), and the rest."""
    best = None
    for i in _breaks(t.text):
        head = dataclasses.replace(t, text=t.text[:i])
        if head.width() > room:
            break
        best = i
    if best is None:
        return None, t
    return dataclasses.replace(t, text=t.text[:best]), dataclasses.replace(t, text=t.text[best:], glue=False)


def letter_width(toks: list[Tok]) -> int:
    """How wide one letter of these tokens is drawn: a digit of the first that is text (no slant), else the first
    icon. A line narrower than that holds no letter: a word is not cut for it (each letter on a line of its own,
    off the paper)."""
    t = next((t for t in toks if not t.icon), None)
    return dataclasses.replace(t, text="0", italic=False).width() if t else toks[0].width() if toks else 0


def layout_lines(toks: list[Tok], width: int, hang: int, split=None) -> list[list[Tok]]:
    """Tokens wrapped at their spaces into lines `width` dots wide (`width - hang` after the first). A word wider
    than a whole line is cut to fill lines (_cut), never drawn past the paper; split(word, room) is called once for
    each word that was cut (to say it: L101). A line too narrow for one letter (letter_width) cuts nothing."""
    units: list[list[Tok]] = []  # words: a token and the glued parts after it
    for t in toks:
        if t.glue and units and not units[-1][0].brk and not units[-1][-1].space:
            units[-1].append(t)
        else:
            units.append([t])
    lines, cur, cw, avail = [], [], 0, width
    units.reverse()
    while units:
        u = units.pop()
        t = u[0]
        if t.brk:
            lines.append(cur)
            cur, cw, avail = [], 0, width - hang
            continue
        tw = sum(x.width() for x in u)
        if t.space:
            if cur:
                cur.append(t)
                cw += tw
            continue
        if cw + tw > avail and any(_unspaced(x.text) for x in u):  # Chinese, Thai: fill the line, then go on
            room, k, taken = avail - cw, 0, []
            while u[k].width() <= room:  # whole parts first (a digit, a bracket, a Latin word glued in)
                room -= u[k].width()
                taken.append(u[k])
                k += 1
            head, rest = _split(u[k], room) if _unspaced(u[k].text) else (None, u[k])
            if taken or head is not None or cur:
                cur.extend(taken)
                if head is not None:
                    cur.append(head)
                while cur and cur[-1].space:
                    cur.pop()
                lines.append(cur)
                cur, cw, avail = [], 0, width - hang
                units.append([dataclasses.replace(rest, glue=False), *u[k + 1 :]])
                continue
        if cur and cw + tw > avail:
            while cur and cur[-1].space:
                cw -= cur.pop().width()
            lines.append(cur)
            cur, cw, avail = [], 0, width - hang
        whole, room = u, avail
        while tw > avail and width - hang >= letter_width(u):  # wider than a whole line: cut to fill lines
            head, rest = _cut(u, avail)
            if not rest:  # one letter or icon wider than the line: whole, it sticks out
                break
            lines.append(head)
            u, avail = rest, width - hang
            tw = sum(x.width() for x in u)
        if u is not whole and split is not None:
            split(whole, room)
        cur.extend(u)
        cw += tw
    while cur and cur[-1].space:
        cur.pop()
    lines.append(cur)
    return lines


def visual_order(line: list[Tok], rtl: bool) -> list[Tok]:
    """Tokens of one line in the order they are drawn, left to right (Unicode bidi, simplified to whole tokens:
    each token is drawn by raqm, which orders the letters inside it). Digits and punctuation take the direction
    of the tokens around them when both agree, else the paragraph's."""
    from .scriptfonts import direction

    base = "R" if rtl else "L"
    dirs = [direction(t.text) for t in line]
    if "R" not in dirs:
        return line
    res = []
    for i, d in enumerate(dirs):
        if not d:
            before = next((x for x in reversed(dirs[:i]) if x), base)
            after = next((x for x in dirs[i + 1 :] if x), base)
            d = before if before == after else base
        res.append(d)
    runs: list[list] = []
    for t, d in zip(line, res, strict=True):
        if runs and runs[-1][0] == d:
            runs[-1][1].append(t)
        else:
            runs.append([d, [t]])
    for r in runs:
        if r[0] == "R":
            r[1].reverse()
    if rtl:
        runs.reverse()
    return [t for _, ts in runs for t in ts]


def render_block(
    toks: list[Tok],
    width: int,
    align: str,
    leading: int,
    prefix: Image.Image | None,
    indent: int = 0,
    rtl: bool = False,
    split=None,
) -> tuple[Image.Image, list[list[Tok]]]:
    """The tokens drawn as lines (mode '1'), and each line's tokens in logical order (for the terminal views);
    split: layout_lines' (a word cut to fit the line)."""
    pw = prefix.width if prefix else 0
    lines = layout_lines(toks, width - indent - pw, 0, split)
    imgs, texts = [], []
    for i, logical in enumerate(lines):
        ln = visual_order(logical, rtl)
        ascent = max([t.font.getmetrics()[0] for t in ln] or [toks[0].font.getmetrics()[0] if toks else 16])
        descent = max([t.font.getmetrics()[1] for t in ln] or [4])
        h = ascent + descent + leading
        row = Image.new("L", (width, h), 255)
        x0 = 0 if rtl else indent + pw  # right to left: indent and bullet on the right
        avail = width - indent - pw
        line_px = max([t.px for t in ln] or [0])  # from the tokens ascent and descent come from
        parts = [draw_tok(t, ascent, ascent + descent, line_px) for t in ln]
        used = sum(p.width for p in parts)
        gaps = [k for k, t in enumerate(ln) if t.space]
        extra = {}
        if align == "justify" and i < len(lines) - 1 and gaps:
            slack = avail - used
            extra = {g: slack // len(gaps) + (1 if n < slack % len(gaps) else 0) for n, g in enumerate(gaps)}
        x = {"center": x0 + (avail - used) // 2, "right": x0 + avail - used}.get(align, x0)
        if i == 0 and prefix is not None:
            px = width - indent - pw if rtl else indent
            row.paste(prefix, (px, max(0, (ascent + descent - prefix.height) // 2 + 1)))
        for k, p in enumerate(parts):
            row.paste(p, (int(x), 0))
            x += p.width + extra.get(k, 0)
        imgs.append(row)
        texts.append(logical)
    out = Image.new("L", (width, sum(i.height for i in imgs)), 255)
    y = 0
    for im in imgs:
        out.paste(im, (0, y))
        y += im.height
    return out.point(lambda v: 0 if v < 128 else 255).convert("1", dither=Image.NONE), texts
