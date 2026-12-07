"""Raster text: blocks whose font is not the printer's own (front matter `fonts:` roles and aliases).

Fonts resolve to bundled files first (same result on every machine), then to system fonts via
fontconfig. Sizes are physical (named sizes -> mm -> dots for the profile's dpi). Quality is judged
from the font test registry (docs/printers/mtp-ii-58.md, tests F1/F2/R5) or, for untested fonts,
by measuring the stem."""

from __future__ import annotations

import dataclasses
import os
import re
import shutil
import subprocess
import unicodedata
from dataclasses import dataclass
from functools import lru_cache

from PIL import Image, ImageChops, ImageDraw, ImageFont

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
    path: str  # the file, or file#Instance: a named instance of a variable font (load, font_file)
    bundled: bool
    lost: str = ""  # the instance of a variable font that could not be chosen (Pillow without variations): F211


INSTANCE = "#"  # file#Light: that named instance of a variable font


def font_file(path: str) -> str:
    """The file of a font path (file#Instance: a variable font's named instance)."""
    head, sep, _ = path.rpartition(INSTANCE)
    return head if sep and not os.path.exists(path) else path


def _fc(pattern: str) -> tuple[list[str], str, str] | None:
    """fc-match's answer for a pattern: its family names (lower case), style and file."""
    try:
        r = subprocess.run(["fc-match", "-f", "%{family}\n%{style}\n%{file}", pattern], capture_output=True,
                           text=True, timeout=5)  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return None
    lines = r.stdout.splitlines()
    if len(lines) < 3:
        return None
    return [x.strip().lower() for x in lines[0].split(",")], lines[1].split(",")[0].strip(), lines[2]


def _named(key: str, fams: list[str]) -> bool:
    return key in fams or any(key in x for x in fams)


def _squash(s: str) -> str:
    return s.lower().replace(" ", "").replace("-", "")


@lru_cache(maxsize=64)  # each unknown family runs fc-match once; bounded for long-running callers
def resolve(family: str, bold: bool = False) -> FontRef | None:
    """A family's font file: bundled first, then fontconfig's. A variable font is drawn at the named instance asked
    for, never at its default (which may be Thin): Bold for bold, else Regular; a name ending in a style ("Ubuntu
    Light", "Ubuntu Condensed Bold") is that family at that instance."""
    key = family.strip().lower()
    if key in BUNDLED:
        f = BUNDLED[key][1 if bold else 0]
        return FontRef(family, str(paths.fonts_dir() / f), True)
    if not shutil.which("fc-match"):
        return None
    got = _fc(f"{family}:style=Bold" if bold else family)
    if got and _named(key, got[0]):
        return _instance(family, got[2], got[1], "Bold" if bold else "Regular")
    words = family.split()
    for k in range(len(words) - 1, 0, -1):  # "Ubuntu Light": the family Ubuntu, its style Light
        head, style = " ".join(words[:k]), " ".join(words[k:])
        got = _fc(f"{head}:style={style}")
        if got and _named(head.lower(), got[0]) and _squash(got[1]) == _squash(style):
            if bold:  # bold in "Ubuntu Light": the family's bold (its own instance or file), else Light drawn wider
                return resolve(head, True) or _instance(family, got[2], style, style)
            return _instance(family, got[2], style, style)
    return None  # fontconfig substituted another font: treat as missing


def _instance(family: str, file: str, style: str, want: str) -> FontRef:
    """The font file, at the named instance `style` (fontconfig's) or else `want` when it is a variable font."""
    try:
        names = [n.decode() if isinstance(n, bytes) else n for n in ImageFont.truetype(file, 12).get_variation_names()]
    except (OSError, ValueError):  # not a variable font (or not one FreeType can read): the file as it is
        return FontRef(family, file, False)
    except (AttributeError, NotImplementedError):  # a Pillow or FreeType without variations: is the file one?
        return FontRef(family, file, False, lost=style if _variable(file) else "")
    pick = next((n for n in names if _squash(n) == _squash(style)), None)
    pick = pick or next((n for n in names if _squash(n) == _squash(want)), None)
    if pick is None:
        return FontRef(family, file, False)
    ref = FontRef(family, f"{file}{INSTANCE}{pick}", False)
    try:
        load(ref.path, 12)
    except (OSError, ValueError, AttributeError, NotImplementedError):
        return FontRef(family, file, False, lost=pick)
    return ref


def _variable(file: str) -> bool:
    from fontTools.ttLib import TTFont

    try:
        return "fvar" in TTFont(file, lazy=True, fontNumber=0)
    except Exception:  # noqa: BLE001 - odd formats: not one bobina can tell
        return False


@lru_cache(maxsize=64)  # a document cannot grow memory with 1000 sizes (sizes are clamped too, px_for)
def load(path: str, size: int) -> ImageFont.FreeTypeFont:
    file = font_file(path)
    f = ImageFont.truetype(file, size)
    if file != path:
        f.set_variation_by_name(path[len(file) + len(INSTANCE) :])
    return f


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


BOLD_SAMPLE = "Detalhe da Venda 0123456789 HOxae"
BOLDER = 1.2  # a bold face inks at least this much more than the regular one (every bold measured: 1.28 to 2.1)


@lru_cache(maxsize=512)
def ink(path: str, px: int, text: str = BOLD_SAMPLE) -> int:
    """The dots `text` inks at this size, drawn as a token is (thresholded at half grey)."""
    f = load(path, px)
    im = Image.new("L", (int(f.getlength(text)) + px, px * 2), 255)
    ImageDraw.Draw(im).text((0, 0), text, font=f, fill=0)
    return im.point(lambda v: 255 if v < 128 else 0).histogram()[255]


def bolder(bold: str, regular: str, px: int) -> bool:
    """Whether the bold face prints bolder than the regular one at this size (Terminus 12px: its bold strike is the
    regular one, dot for dot)."""
    return bold == regular or ink(bold, px) >= BOLDER * ink(regular, px)


def bold_from(bold: str, regular: str, px: int) -> int | None:
    """The nearest larger size whose bold face is bold (Terminus 12px: 14px), up to twice as large."""
    return next((n for n in range(px + 1, min(PX_MAX, 2 * px) + 1) if bolder(bold, regular, n)), None)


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


def judge(family: str, px: int, nudges, line: int) -> bool:
    """F201: below the size the font was tested at (bobina's tests, or the one you marked). Whether the font was
    tested at all (an untested one: judge_glyphs measures its strokes, F202)."""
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
        return True
    if key in TESTED_MIN:
        lo, ev = TESTED_MIN[key]
        if px < lo:
            nudges.add("F201", f'font "{family}" at {px}px is below its tested minimum', line, f"use ≥ {lo}px", ev)
        return True
    return False


# ------------------------------------------------------------------ how each glyph prints at a size
# The print is FreeType's anti-aliased glyph cut at half grey (draw_tok). That grey is the share of each dot the
# outline covers (what a drawing supersampled and reduced to the size gives), aligned dot for dot with the print: a
# stroke thinner than a dot, or split across two, covers each dot by less than half and vanishes.

FAINT = 0.2  # a dot this covered (and less than half) is ink the outline meant and the print drops
THIN = 0.5  # untested fonts: less than this share of their ink in strokes 2 dots thick, they print broken (F202)
UNEVEN = 0.5  # a digit this much heavier (its share of ink in 2-dot strokes) than the others prints bold among them
LOOKS = {"$": "S", ",": ".", ";": ":", "¢": "c", "€": "C"}  # what a character that lost a stroke reads as
JUDGED_PX = 96  # larger letters are not judged (their strokes are several dots; and drawing them takes time)
SAMPLE = "0123456789aenosRD"  # added to the glyphs judged when a job uses too few letters to tell


@lru_cache(maxsize=8192)
def _grey(path: str, px: int, ch: str, synth: bool) -> tuple[int, int, bytes]:
    """The glyph drawn as a token draws it (synth: twice, a dot apart: a synthetic bold), cropped to its ink with a
    blank dot around: width, height and how much of each dot is covered (0 … 255)."""
    f = load(path, px)
    asc, desc = f.getmetrics()
    im = Image.new("L", (int(f.getlength(ch)) + 2 * px + 2, asc + desc + px), 255)
    d = ImageDraw.Draw(im)
    d.text((px, px // 2), ch, font=f, fill=0)
    if synth:
        d.text((px + 1, px // 2), ch, font=f, fill=0)
    box = im.point(lambda v: 255 - v).getbbox()
    if not box:
        return 0, 0, b""
    crop = Image.new("L", (box[2] - box[0] + 2, box[3] - box[1] + 2), 255)
    crop.paste(im.crop(box), (1, 1))
    return crop.width, crop.height, bytes(255 - v for v in crop.tobytes())


def _shape(cells: set) -> tuple[int, int, tuple[int, int, int, int]]:
    """The parts (8-connected), holes (white closed in, 4-connected) and box of a set of (x, y) dots of ink."""
    xs, ys = [x for x, _ in cells], [y for _, y in cells]
    x0, y0, x1, y1 = min(xs) - 1, min(ys) - 1, max(xs) + 1, max(ys) + 1
    parts, seen = 0, set()
    for c in cells:
        if c in seen:
            continue
        parts += 1
        stack = [c]
        seen.add(c)
        while stack:
            x, y = stack.pop()
            for n in [(x + a, y + b) for a in (-1, 0, 1) for b in (-1, 0, 1)]:
                if n in cells and n not in seen:
                    seen.add(n)
                    stack.append(n)
    holes, seen = 0, set()
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            if (x, y) in cells or (x, y) in seen:
                continue
            stack, edge = [(x, y)], False
            seen.add((x, y))
            while stack:
                cx, cy = stack.pop()
                edge = edge or cx in (x0, x1) or cy in (y0, y1)
                for n in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                    if x0 <= n[0] <= x1 and y0 <= n[1] <= y1 and n not in cells and n not in seen:
                        seen.add(n)
                        stack.append(n)
            holes += not edge
    return parts, holes, (x0 + 1, y0 + 1, x1 - 1, y1 - 1)


@lru_cache(maxsize=8192)
def lost(path: str, px: int, ch: str, synth: bool = False) -> bool:
    """Whether the glyph loses a stroke in print: a run of 2 or more dots along a stroke, each the most covered
    across it but by less than half (the $'s bar, a comma's tail), whose ink would change the glyph's shape: add or
    join a part, close a hole, or reach 2 dots further."""
    w, h, g = _grey(path, px, ch, synth)
    faint = [(i % w, i // w) for i, v in enumerate(g) if FAINT * 255 <= v < 128]
    if not faint:
        return False

    def at(x: int, y: int) -> int:
        return g[y * w + x] if 0 <= x < w and 0 <= y < h else 0

    dropped: set = set()
    for (ax, ay), (bx, by) in (((0, 1), (1, 0)), ((1, 0), (0, 1)), ((1, 1), (1, -1)), ((1, -1), (1, 1))):
        ridge = {(x, y) for x, y in faint if at(x, y) >= at(x - bx, y - by) and at(x, y) >= at(x + bx, y + by)}
        for x, y in ridge:  # runs of ridge dots along (ax, ay), from their first
            if (x - ax, y - ay) in ridge:
                continue
            run = []
            while (x + len(run) * ax, y + len(run) * ay) in ridge:
                run.append((x + len(run) * ax, y + len(run) * ay))
            if len(run) >= 2 and sum(at(*p) for p in run) >= 0.7 * 255:
                dropped.update(run)
    if not dropped:
        return False
    printed = {(i % w, i // w) for i, v in enumerate(g) if v >= 128}
    if not printed:
        return True  # nothing of it prints
    a, b = _shape(printed), _shape(printed | dropped)
    grow = max(a[2][0] - b[2][0], a[2][1] - b[2][1], b[2][2] - a[2][2], b[2][3] - a[2][3])
    return a[:2] != b[:2] or grow >= 2


@lru_cache(maxsize=8192)
def weight(path: str, px: int, ch: str, synth: bool = False) -> tuple[int, int]:
    """(dots in strokes 2 dots thick, dots of ink) of the glyph as printed: a dot is in a thick stroke when a 2×2
    square of ink holds it. Strokes 1 dot thick print broken (R4-01)."""
    w, _, g = _grey(path, px, ch, synth)
    ink = {(i % w, i // w) for i, v in enumerate(g) if v >= 128}
    thick: set = set()
    for x, y in ink:
        if (x + 1, y) in ink and (x, y + 1) in ink and (x + 1, y + 1) in ink:
            thick |= {(x, y), (x + 1, y), (x, y + 1), (x + 1, y + 1)}
    return len(thick), len(ink)


def _share(path: str, px: int, chars, synth: bool) -> float:
    ws = [weight(path, px, c, synth) for c in chars]
    ink = sum(n for _, n in ws)
    return sum(t for t, _ in ws) / ink if ink else 1.0


def meaningful(ch: str) -> bool:
    """A character whose lost stroke changes what is read: a digit, punctuation or a symbol (not a bracket or a
    quote, whose tips only shorten), a letter with an accent. A plain letter's thin strokes are F202's."""
    import unicodedata

    cat = unicodedata.category(ch)
    if cat[0] in "NS" or (cat[0] == "P" and cat not in ("Ps", "Pe", "Pi", "Pf")):
        return True
    return cat[0] == "L" and unicodedata.normalize("NFD", ch) != ch


def reads_as(ch: str) -> str:
    """What a character that lost a stroke reads as: its look-alike ($ as S, a comma as a period), a letter
    without its accent; '' when there is none to name."""
    import unicodedata

    if ch in LOOKS:
        return LOOKS[ch]
    base = unicodedata.normalize("NFD", ch)[0]
    return base if base != ch and unicodedata.category(ch)[0] == "L" else ""


def _quoted(chars) -> str:
    q = [f'"{c}"' for c in chars]
    return q[0] if len(q) == 1 else ", ".join(q[:-1]) + " and " + q[-1]


def _nearest(px: int, good) -> int | None:
    """The nearest larger size (at most 8 more) for which good(size) holds, else the nearest smaller one (not below
    8): a smaller size thins every stroke, so it comes second."""
    sizes = [*range(px + 1, min(px + 8, JUDGED_PX) + 1), *range(px - 1, max(8, px - 8) - 1, -1)]
    return next((n for n in sizes if good(n)), None)


def _heavier(path: str, px: int, digits: list[str], synth: bool) -> list[str]:
    """The digits whose share of ink in 2-dot strokes is UNEVEN above the middle of the others' (Liberation Serif
    14px: its 4 is 2 dots thick, the other digits 1)."""
    share = {}
    for d in digits:
        t, n = weight(path, px, d, synth)
        share[d] = t / n if n else 0.0
    out = []
    for d in digits:
        rest = sorted(v for k, v in share.items() if k != d)
        if share[d] >= rest[(len(rest) - 1) // 2] + UNEVEN:
            out.append(d)
    return out


def judge_glyphs(family: str, path: str, px: int, synth: bool, chars: str, tested: bool) -> list[tuple]:
    """How the characters a job prints in this font and size come out: (code, message, suggestion, evidence) for
    each problem. F208: characters that lose a stroke (and the nearest size that keeps them, or bold); F209: digits
    of uneven weight; F202 (an untested font): most of its strokes 1 dot thick. Above JUDGED_PX nothing: strokes
    are dots thick there."""
    out: list[tuple] = []
    if px > JUDGED_PX:
        return out
    bolded = synth or "bold" in path.lower()
    name = f"{family}{' bold' if bolded else ''} {px}px"
    shown = sorted({c for c in chars if not c.isspace()})
    bad = [c for c in shown if meaningful(c) and lost(path, px, c, synth)]
    if bad:
        said, looks = bad[:8], [reads_as(c) for c in bad[:8]]
        msg = f"{_quoted(said)}{' …' if len(bad) > 8 else ''} lose{'s' if len(bad) == 1 else ''} strokes in {name}"
        if all(looks):
            msg += f": {'it prints' if len(said) == 1 else 'they print'} as {_quoted(looks)}"
        hint = []
        at = _nearest(px, lambda n: not any(lost(path, n, c, synth) for c in bad))
        if at:
            hint.append(f"use {at}px (keeps {'it' if len(bad) == 1 else 'them'})")
        bold = None if bolded else resolve(family, True)
        if bold is not None:  # bold as it would print: its face, or this one a dot wider when that is no bolder
            face, wider = (bold.path, False) if bolder(bold.path, path, px) else (path, True)
            if not any(lost(face, px, c, wider) for c in bad):
                hint.append("bold")
        out.append(("F208", msg, " or ".join(hint) or "use a bolder font or a tested one (bobina fonts list)", ""))
    digits = [c for c in shown if c in "0123456789"]
    if len(digits) >= 3:  # two: no middle to stand out from
        heavy = _heavier(path, px, digits, synth)
        if heavy:
            at = _nearest(px, lambda n: not _heavier(path, n, digits, synth))
            hint = f"use {at}px" if at else "use a font with even digits: Terminus or IBM Plex Mono"
            out.append(("F209", f"digits print uneven in {name}: {_quoted(heavy)} heavier than the others", hint, ""))
    if not tested:
        pool = [c for c in shown if c.isalnum()][:40]
        pool += [c for c in SAMPLE if c not in pool] if len(pool) < 6 else []
        if _share(path, px, pool, synth) < THIN:
            at = next((n for n in range(px + 1, min(JUDGED_PX, 2 * px) + 1) if _share(path, n, pool, synth) >= THIN),
                      None)  # fmt: skip
            hint = f"use {at}px" if at else "use a larger size"
            hint += ("" if bolded else " or bold") + f'; or test it: bobina fonts test "{family}"'
            out.append(("F202", f'untested font "{family}" at {px}px: most strokes 1 dot thick print broken', hint,
                        "R4-01"))  # fmt: skip
    return out


@lru_cache(maxsize=64)
def cmap(path: str) -> frozenset[int]:
    from fontTools.ttLib import TTFont

    try:
        return frozenset(TTFont(font_file(path), lazy=True, fontNumber=0).getBestCmap())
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

    def adv(self) -> float:
        """How far the next token starts after this one, in dots (fractions kept: a line of words is the sum of
        its advances, as it is drawn, not of each word rounded)."""
        if self.icon:
            return self.icon_px() + self.tracking
        w = self.font.getlength(self.text) + self.tracking * len(self.text)
        return w + (self.px * 0.1 if self.italic and not self.space else 0)

    def width(self) -> int:
        """The dots one token alone takes (its picture's width)."""
        return int(round(self.adv()))


def advance(toks) -> float:
    """The width of tokens side by side, in dots: their advances summed (render_block draws each where the sum
    before it ends, rounded)."""
    return sum(t.adv() for t in toks)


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


SOFT_AFTER = frozenset("/?&=-_.#@")  # a word longer than the line is cut right after one of these when it can


def soft_break(text: str, at: int) -> bool:
    """Whether a word cut at offset `at` of its `text` is cut where an address reads well: right after / ? & = - _
    . or # (consulta?|chave=\u2026, gov.|br/\u2026), never between two of them (https:/|/), nor after a . between digits
    (19.|90 is a decimal; a - between digits, a date or a range, is a fine place). The cut itself is wrap_words'
    and layout_lines': they prefer the last such place that leaves the line at least half full."""
    if not 0 < at < len(text) or text[at - 1] not in SOFT_AFTER or text[at] in SOFT_AFTER:
        return False
    return not (text[at - 1] == "." and at > 1 and text[at - 2].isdigit() and text[at].isdigit())


def _sign(ch: str) -> bool:
    return ch in SOFT_AFTER or unicodedata.category(ch).startswith("P")


def mid_word(text: str, at: int) -> bool:
    """Whether a word cut at offset `at` of its `text` was cut between two of its letters (or digits, or icons),
    which L101 says: a cut next to a sign (Wiśniewska-|Kowalczyk, /path|/, gov.|br) loses nothing; a number is
    cut wherever it is cut (19.|90, 1.234|.567)."""
    if not 0 < at < len(text):
        return False
    a, b = text[at - 1], text[at]
    if a.isdigit() and b.isdigit():
        return True
    if (a in ".,:/" and b.isdigit() and at > 1 and text[at - 2].isdigit()) or (
        b in ".,:/" and a.isdigit() and at + 1 < len(text) and text[at + 1].isdigit()
    ):
        return True  # inside a number: 19.|90, 1.234|,56
    return not (_sign(a) or _sign(b))


def _cut(u: list[Tok], room: int) -> tuple[list[Tok], list[Tok]]:
    """A word (a token and the parts glued to it) wider than a line, cut in two: the head that fills `room` dots,
    cut at the last soft_break that leaves the line at least half full, else at the last letter that fits (never
    inside a cluster, an icon or a wide character: _breaks). Nothing fits (one letter or icon wider than the line):
    that one alone, so nothing is lost; nothing left to cut (one letter or icon): the word whole and no rest."""
    text = "".join(t.text for t in u)
    places: list[tuple[int, int, int]] = []  # (token, offset in it, offset in text) of each place that fits
    x, g = 0.0, 0
    for i, t in enumerate(u):
        if i:
            places.append((i, 0, g))
        tw = t.adv()
        if x + tw > room:
            for o in _breaks(t.text):
                if x + dataclasses.replace(t, text=t.text[:o]).adv() > room:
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
        if 2 * advance(head) < room:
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
        if head.adv() > room:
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
    than a whole line is cut to fill lines (_cut), never drawn past the paper; split(word, room, mid) is called once
    for each word that was cut, mid: a cut fell between two letters (mid_word; L101 says only those). A line too
    narrow for one letter (letter_width) cuts nothing."""
    units: list[list[Tok]] = []  # words: a token and the glued parts after it
    for t in toks:
        if t.glue and units and not units[-1][0].brk and not units[-1][-1].space:
            units[-1].append(t)
        else:
            units.append([t])
    lines, cur, cw, avail = [], [], 0.0, width
    units.reverse()
    while units:
        u = units.pop()
        t = u[0]
        if t.brk:
            lines.append(cur)
            cur, cw, avail = [], 0.0, width - hang
            continue
        tw = advance(u)
        if t.space:
            if cur:
                cur.append(t)
                cw += tw
            continue
        if cw + tw > avail and any(_unspaced(x.text) for x in u):  # Chinese, Thai: fill the line, then go on
            room, k, taken = avail - cw, 0, []
            while u[k].adv() <= room:  # whole parts first (a digit, a bracket, a Latin word glued in)
                room -= u[k].adv()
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
                cur, cw, avail = [], 0.0, width - hang
                units.append([dataclasses.replace(rest, glue=False), *u[k + 1 :]])
                continue
        if cur and cw + tw > avail:
            while cur and cur[-1].space:
                cw -= cur.pop().adv()
            lines.append(cur)
            cur, cw, avail = [], 0.0, width - hang
        whole, room, mid = u, avail, False
        while tw > avail and width - hang >= letter_width(u):  # wider than a whole line: cut to fill lines
            head, rest = _cut(u, avail)
            if not rest:  # one letter or icon wider than the line: whole, it sticks out
                break
            lines.append(head)
            ends = "".join(t.text for t in head)[-1:] + "".join(t.text for t in rest)[:2]
            pre = "".join(t.text for t in head)[-2:-1]
            mid = mid or mid_word(pre + ends, len(pre) + 1)
            u, avail = rest, width - hang
            tw = advance(u)
        if u is not whole and split is not None:
            split(whole, room, mid)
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


def _put(row: Image.Image, p: Image.Image, x: int, invert: bool) -> None:
    """A token's picture onto its line at x: its ink added to what is there (a word placed by the summed advances
    may start on the last column of the one before it, which keeps its ink); an inverted token's box as it is."""
    if invert:
        row.paste(p, (x, 0))
        return
    left = max(0, x)  # a token starting left of the paper (right to left, a word wider than the line): cut there
    box = (left, 0, min(row.width, x + p.width), min(row.height, p.height))
    if box[2] > box[0]:
        row.paste(ImageChops.darker(row.crop(box), p.crop((left - x, 0, box[2] - x, box[3]))), box[:2])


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
        used = round(advance(ln))
        gaps = [k for k, t in enumerate(ln) if t.space]
        extra = {}
        if align == "justify" and i < len(lines) - 1 and gaps:
            slack = max(0, avail - used)
            extra = {g: slack // len(gaps) + (1 if n < slack % len(gaps) else 0) for n, g in enumerate(gaps)}
        x = {"center": x0 + (avail - used) // 2, "right": x0 + avail - used}.get(align, x0)
        if i == 0 and prefix is not None:
            px = width - indent - pw if rtl else indent
            row.paste(prefix, (px, max(0, (ascent + descent - prefix.height) // 2 + 1)))
        end, dark = 0, False  # where the token before ends, and whether it was inverted
        for k, (t, p) in enumerate(zip(ln, parts, strict=True)):
            at = round(x)
            if t.invert and not dark and k:  # an inverted box never covers the last column of a plain word
                at = max(at, end)
            _put(row, p, at, t.invert)
            end, dark = at + p.width, t.invert
            x += t.adv() + extra.get(k, 0)
        imgs.append(row)
        texts.append(logical)
    out = Image.new("L", (width, sum(i.height for i in imgs)), 255)
    y = 0
    for im in imgs:
        out.paste(im, (0, y))
        y += im.height
    return out.point(lambda v: 0 if v < 128 else 255).convert("1", dither=Image.NONE), texts
