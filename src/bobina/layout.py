"""Document -> rows, guided by the printer profile. bobina decides every line break."""

from __future__ import annotations

import contextlib
import copy
import functools
import itertools
import math
import re
import unicodedata
from dataclasses import dataclass, field, replace

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

from . import charts, emulator, icons, imaging, preview, rasterfont, scriptfonts, sources
from .emulator import CHECKBOX, Emulator
from .model import CELL_BREAK, Attrs, Div, Divider, Document, Fence, Heading, ListBlock, Paragraph, Quote, Run, Table
from .model import Image as ImageBlock
from .nudges import Nudges, SecurityError, not_a_value
from .rows import BarcodeRow, BitmapRow, Boxed, Cell, Column, Columned, FeedRow, QRRow, RawRow, TextRow, columns
from .templating import PH_RE, RESERVED_CHARS, Rendered

NO_CAPTION = {"", "auto", "none", "no", "false", "off"}  # caption= words that print no caption on a plain QR
PAY_HINT = 'write ```pay {scheme=pix to="your key" name="Shop" city="Rio" amount=10.00} (bobina help pay)'

# CLDR dates/currencies use no-break and narrow spaces ("6:44\u202fPM", "R$\u00a04,50"): the printer font has
# no glyph for them, so the whole line would become an image. They print as a plain space.
SPACES = str.maketrans({c: " " for c in "\u00a0\u2007\u2009\u202f\u2002\u2003\u205f"})
NBSP = "\u00a0\u2007\u202f"  # non-breaking spaces: at the start of a line they are kept (an indent), never dropped
KEPT = "\u00a0"  # one of them on its way through the wrap (a letter there, never a gap): a space once wrapped
CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")  # never let text carry printer commands
SIZE_RE = rasterfont.SIZE_RE
UNIT_RE = re.compile(r"^(\d+(?:\.\d+)?)(px|mm)$")
QUOTE_BAR = "│"  # in front of the lines of a > quote, in the gutter it leaves (checked like any glyph: F301)
GS_MAX = 8  # the largest multiplier GS ! takes, in width and in height
MULTIPLIER_RE = re.compile(r"^(\d+)x(?:(\d+))?$")  # 2x, 1x2, and those GS ! cannot take (0x, 17x)
MULTIPLIER_HINT = "2x, 3x, 1x2 or a name: small, normal, large, title, huge"
QUOTE_GUTTER = 2  # columns (at 1x) a quote takes: its bar and a space
TABLE_MIN = 6  # orientation=auto turns a table whose columns cannot keep this many characters (or their own width)
TURN_FREE_MM = 80  # … when the turned table is no longer than this, or than twice the standing one
TABLE_TEXT = ("bold", "italic", "underline")  # on a table's {…} line: every cell's text, titles too (they add up)
TABLE_CLASSES = {"compact", "left", "center", "right", "flip", *TABLE_TEXT}  # what a table takes; the rest: M101
TABLE_KEYS = {"align", "orientation", "width", "rotate", "id", "font", "size", "style", "leading"}
# style= on a table; plain: the default
TABLE_STYLES = ("plain", "receipt", "lines", "grid", "header-invert", "zebra", "bare")
CELL_HINT = (
    "a cell prints in its table's font: **bold**, *italic*, ~~strike~~, .underline and .invert work in it; size= at "
    "the end of the cell or after its row's last pipe sizes them (| 9,00 {size=2x} |); font= goes on the table's {…} "
    "line"
)
TABLE_HINT = (
    "a table takes "
    + ", ".join([*(f".{c}" for c in sorted(TABLE_CLASSES)), *(f"{k}=" for k in sorted(TABLE_KEYS - {"id"}))])
    + " and #id (docs/guides/tables.md); a chart: chart=line|bar|area|sparkline, data=FILE (bobina help chart)"
)
OBJECT_WIDTH_HINT = "full, half, third, 50%, 30mm or dots (200)"
BOX_LINES = ("solid", "dashed", "dotted", "double")  # a box's frame: the divider's lines
TITLE_STYLES = ("border", "inside", "band")  # title-style=: on the top line (the default), first line, black band
BOX_TAKES = (frozenset({"box", *BOX_LINES, "left", "center", "right", "shade", "flip", "invert"}),
             frozenset({"title", "title-style", "thickness", "width", "align", "rotate", "id", "corner",
                        "radius"}))  # fmt: skip
CORNER_RADII = {"small": 1, "medium": 2, "large": 3}  # radius= of a box's corner=chamfer|round, in mm: 8, 16, 24 dots
CORNER_HINT = "small, medium (the default), large, 2mm, 16px or 16 (dots)"
CORNER_ROOM = 4  # dots of paper at least between a box's corner (its diagonal or arc) and what the box holds
CORNER_ROOM_MOST = 96  # dots of room a box adds at most above or below what it holds, to keep it clear of corners
BLOCK_TAKES = (frozenset({"flip"}), frozenset({"rotate", "id"}))  # a ::: block that is not a box
DIVIDER_STYLES = ("solid", "dashed", "dotted", "double", "wavy", "cut")  # a drawn divider's line
DIVIDER_TAKES = (frozenset({*DIVIDER_STYLES, "flip"}), frozenset({"thickness", "rotate", "id"}))  # a drawn one
DIVIDER_HINT = '--- takes .dashed .dotted .double .wavy .cut and thickness=; --- {char="="} repeats a character'
BOX_HINT = (
    'a box takes title="…" title-style=border|inside|band .solid .dashed .dotted .double thickness= width= .center '
    ".right .shade .invert corner=chamfer|round|pill radius= (docs/guides/layout.md)"
)
BOX_WIDTH_HINT = "full, half, third, 50%, 30mm or 16ch (letters)"
COLUMNS_TAKES = (frozenset({"columns", "flip", "divided"}),  # .divided: said by column_rule
                 frozenset({"wrap", "valign", "gap", "rotate", "id", "orientation", "length", "rule",
                            "thickness"}))  # fmt: skip
COLUMN_TAKES = (frozenset({"column"}), frozenset({"width", "valign", "id"}))
COLUMNS_HINT = (":::: {.columns wrap=nowrap|wrap|wrap-reverse valign=top|middle|bottom gap=1ch "
                "rule=solid|dashed|dotted orientation=horizontal|vertical length=72mm} holds the columns "
                "(docs/guides/layout-columns.md)")  # fmt: skip
RULES = ("solid", "dashed", "dotted")  # rule= on columns: a line between them, as a divider draws it
RULE_HINT = "rule=solid, rule=dashed or rule=dotted draws a line in the middle of each gap (thickness=3: dots)"
TURNED_LENGTH_MM = 72  # orientation=vertical on columns: a label this long along the roll, unless length= says
TURNED_MOST_MM = 300  # … and never longer than this (length=auto too: a column's content measured up to it)
LENGTH_HINT = "72mm (the default), 7.2cm, 575 (dots) or auto (as long as the columns' content needs)"
PRE_TAKES = (frozenset({"left", "center", "right", "flip", "shade"}),
             frozenset({"font", "size", "align", "indent", "rotate", "id"}))  # ```text  # fmt: skip
PRE_HINT = "```text takes font=, size=, .center, .right and indent= (docs/FORMAT.md §6.6)"
CODE_KINDS = frozenset({"qr", "barcode", "datamatrix", "pdf417"})  # rows a turned label never resamples (fit_label)
LABEL_GAP_MM = 3  # between two turned labels, each side of the dashed line that parts them (between_labels)
BAR_MIN_DOTS = 40  # a barcode fitted to a turned label keeps bars this tall (5 mm), else Q108: on paper 18/11, a
# standing EAN-13 with 40-dot bars scanned (MTP-II)
COLUMN_HINT = "a column takes width=auto|40%|30mm|12ch and valign=top|middle|bottom (docs/guides/layout-columns.md)"
WRAPS = ("nowrap", "wrap", "wrap-reverse")  # wrap= on columns: CSS flex-wrap's names
VALIGNS = {"top": "top", "middle": "middle", "center": "middle", "bottom": "bottom"}  # center (CSS's word): middle
GAP_HINT = "1ch (letters: the default), 0, 2ch, 3mm or dots"
# what a column's content says when it is squeezed below its minimum (a word cut, a QR below the module that scans,
# a table narrowed or turned, a box title cut, a turned block cropped, …): wrap=wrap moves a column that would say
# one of them
SQUEEZED = frozenset({"L101", "L119", "L103", "L104", "L106", "L107", "L109", "Q101", "Q104", "Q108", "Q110", "I102"})
BOX_ROOM = 10  # dots of paper between a box's frame and what it holds, above and below (at least: ink is measured)
BOX_MIN_SIDE = 6  # … and beside it: the frame and this room take whole letters, so the text keeps the paper's grid
COLUMN_CH_RE = re.compile(r"(\d+(?:\.\d+)?)ch")  # width=7ch at the end of a title cell; other units: object_width
COLUMN_WIDTH_HINT = "auto, 7ch, 20mm, 30% (of the text room) or dots (96); the column shares what is left (auto)"
# a number, never cut (text_block): digits with . , : / between them, a currency sign or code glued to them
NUMBER_RE = re.compile(r"(?:[A-Z]{0,3}[$€£¥₹₩₽¢])?[-+−]?\d+(?:[.,:/]\d+)*%?(?:[$€£¥₹₩₽¢]|[A-Z]{3})?")
ICON_SPLIT = f"([{chr(icons.PUA)}-\U0010fffd])"  # one icon character, kept by re.split


def is_wide(ch: str) -> bool:
    return unicodedata.east_asian_width(ch) in ("W", "F") or icons.is_icon(ch)  # an icon is a square: 2 columns


def fit_columns(s: str, cols: int) -> str:
    """The start of s that fits in cols columns (wide characters and icons take 2)."""
    used = 0
    for i, ch in enumerate(s):
        used += 2 if is_wide(ch) else 1
        if used > cols:
            return s[:i]
    return s


def _groups(cells: list[Cell]) -> list[list[Cell]]:
    """Cells as runs of spaces and of the rest: words and the gaps between them."""
    out: list[list[Cell]] = []
    for c in cells:
        if out and (out[-1][0].ch == " ") == (c.ch == " "):
            out[-1].append(c)
        else:
            out.append([c])
    return out


def _pieces(word: list[Cell]) -> list[list[Cell]]:
    """A word in the pieces a table cell may wrap between: after . - / between two letters (VL.|TOTAL, e-|mail),
    before a ( after a letter (UNIT|(R$)), never inside a number (18,00, 15/11)."""
    out, start = [], 0
    for k in range(1, len(word) - 1):
        if word[k].ch in ".-/" and word[k - 1].ch.isalpha() and word[k + 1].ch.isalpha():
            out.append(word[start : k + 1])
            start = k + 1
        elif word[k].ch == "(" and word[k - 1].ch.isalpha() and k > start:
            out.append(word[start:k])
            start = k
    return [*out, word[start:]]


def _longest(cells_list, measure=columns) -> int:
    """The widest piece of word in these cells: what a column keeps whole when it can."""
    return max([0, *(measure(p) for c in cells_list for ln in _cell_lines(c) for g in _groups(ln) if g[0].ch != " "
                     for p in _pieces(g))])  # fmt: skip


BREAK = "\n"  # a table cell's line break (<br> in it): a Cell of its own, never printed


def _cell_lines(cells: list[Cell]) -> list[list[Cell]]:
    """A table cell's text in its lines, split at its breaks (<br>): one line when it has none."""
    out: list[list[Cell]] = [[]]
    for c in cells:
        if c.ch == BREAK:
            out.append([])
        else:
            out[-1].append(c)
    return out


def word_tokens(cells: list[Cell], pieces: bool = False) -> list[tuple[list[Cell], list[Cell]]]:
    """Cells as (the spaces before a word, the word); pieces: a table cell's words in their pieces (_pieces), with
    nothing between them."""
    out, gap = [], []
    for g in _groups(cells):
        if g[0].ch == " ":
            gap = g
            continue
        for k, p in enumerate(_pieces(g) if pieces else [g]):
            out.append((gap if k == 0 else [], p))
        gap = []
    return out


def wrap_words(tokens, cap: int, hang: int, split, measure=columns) -> list[list[Cell]]:
    """Greedy word wrap of word_tokens into lines of at most cap columns (cap - hang after the first): the spaces
    before a word that starts a line are dropped. A word longer than a line is cut, never between the two columns
    of a wide character: right after the last / ? & = - _ . # that leaves the line at least half full
    (rasterfont.soft_break: an address reads gov.|br/consulta?|chave=…), else at the last letter that fits;
    split(word, room, mid) is called once for each word that was cut, mid: between two letters (rasterfont.mid_word:
    L101 says only those, a cut after a hyphen or a slash loses nothing). A wide
    character on a line narrower than itself is put there whole (it sticks out: nothing to cut). measure: how wide
    cells are, in the unit of cap (columns; a table in a raster font measures in its own unit)."""
    lines: list[list[Cell]] = []
    cur: list[Cell] = []
    width, avail = 0, cap
    for gap, word in tokens:
        ww = measure(word)
        if cur and width + measure(gap) + ww > avail:
            lines.append(cur)
            cur, width, avail = [], 0, cap - hang
        elif cur:
            cur += gap
            width += measure(gap)
        whole, room, done, mid = word, avail, 0, False
        text = "".join(c.ch[:1] or " " for c in word)  # one letter per cell: soft_break's offsets are cells
        while ww > avail and len(word) > 1:  # a word longer than a full line
            k, take = 0, 0
            while k < len(word) and take + measure(word[k : k + 1]) <= avail:
                take += measure(word[k : k + 1])
                k += 1
            k = max(k, 1)  # a wide character on a line of one column: on a line of its own, never lost
            for j in range(k, 0, -1):  # the last soft place that leaves the line at least half full
                if 2 * measure(word[:j]) < avail:
                    break
                if rasterfont.soft_break(text, done + j):
                    k = j
                    break
            lines.append(word[:k])
            word, avail, done = word[k:], cap - hang, done + k
            mid = mid or rasterfont.mid_word(text, done)
            ww = measure(word)
        if word is not whole:
            split(whole, room, mid)
        cur += word
        width += ww
    lines.append(cur)
    return lines


_IMAGES: dict = {}  # finished image rows (local files, data: URIs) of this process; oldest dropped first
_IMAGES_MAX = 64
IMAGE_ONLY = ("mirror", "threshold", "dither")  # attributes that only images read (as classes or keys)


def _characters(s: str) -> list[str]:
    """`s` as the characters a reader sees: a letter with its accents, variation selectors, skin tones and joined
    parts (é, ❤️, 👍🏽) is one."""
    out: list[str] = []
    for c in s:
        joins = unicodedata.category(c) in ("Mn", "Me", "Cf") or 0x1F3FB <= ord(c) <= 0x1F3FF
        if out and (joins or out[-1].endswith("\u200d")):
            out[-1] += c
        else:
            out.append(c)
    return out


CROP_HINT = "x,y,width,height: pixels of the file or percentages, crop=0,0,25%,15%"
MASK_RADIUS = "10%"  # mask=rounded without radius=: of the shorter side
MIRRORS = {"x": (True, False), "y": (False, True), "xy": (True, True), "yx": (True, True)}
OBJECTS = ("qr", "barcode", "pay", "contact", "datamatrix", "pdf417")  # and images: sized by width=, placed by .left…
FRACTIONS = {"full": 1.0, "half": 1 / 2, "third": 1 / 3}  # width=full|half|third on every object
SAID_BY_OBJECT = {"size", "align"}  # object_words already says what to write instead (no second warning)


def _turn(ang: float) -> tuple[float, float]:
    """|cos| and |sin| of a clockwise turn in degrees, exact at right angles (the turned box: w·cos + h·sin)."""
    if ang % 90 == 0:
        return (0.0, 1.0) if ang % 180 else (1.0, 0.0)
    rad = math.radians(ang)
    return abs(math.cos(rad)), abs(math.sin(rad))


def _image_key(src: str, base_dir: str, attrs, extra: tuple):
    """Same file (path, size, modification time) or same URL/data, same attributes -> same dots. None: not cached
    (the file cannot be read now: open_image reports why)."""
    import hashlib
    from pathlib import Path

    attrs_key = tuple(sorted((str(k), str(v)) for k, v in attrs.kv.items())) + tuple(sorted(map(str, attrs.classes)))
    if src.startswith(("https://", "http://")):
        return None  # the download cache (sources) decides when a URL is fetched again; never cached here
    if src.startswith("data:"):
        ident = ("data", hashlib.sha256(src.encode()).hexdigest())
    else:
        try:
            p = (Path(base_dir) / Path(src).expanduser()).resolve()
            st = p.stat()
        except (OSError, ValueError):
            return None
        ident = ("file", str(p), st.st_size, st.st_mtime_ns)
    return ident, attrs_key, extra


def _real(folder):
    from pathlib import Path

    return Path(folder).expanduser().resolve()


IMAGE_LONG_MM = 1000  # an image that prints longer than this is said (I112): a metre of paper is rarely meant


def _image_name(src: str, phrase: bool = True) -> str:
    """How a message names an image: its file name (logo.png; phrase: image 'logo.png'), or 'the image' (data:, or
    a name over 40 characters)."""
    from pathlib import PurePosixPath

    name = PurePosixPath(src).name if not src.startswith("data:") else ""
    if not name or len(name) > 40:
        return "the image"
    return f"image '{name}'" if phrase else name


def _encodes(draw, *args) -> bool:
    """Whether a code's drawing function encodes these arguments (too much content raises)."""
    try:
        draw(*args)
    except Exception:  # noqa: BLE001 - each library's own error for too much content
        return False
    return True


def _qr_fits(text: str, ecc: str) -> bool:
    """Whether a QR at this error correction holds `text` (segno raises when no version does)."""
    import segno

    try:
        segno.make(text, error=ecc.lower(), micro=False)
    except Exception:  # noqa: BLE001 - DataOverflowError
        return False
    return True


def _remember(key, value) -> None:
    if len(_IMAGES) >= _IMAGES_MAX:
        _IMAGES.pop(next(iter(_IMAGES)))
    _IMAGES[key] = value


class Layout:
    def __init__(self, profile, doc: Document, rendered: Rendered | None, nudges: Nudges, net: bool = False,
                 locale=None, image_dirs: tuple[str, ...] | None = None):  # fmt: skip
        self.p, self.doc, self.r, self.n = profile, doc, rendered, nudges
        self.net = net  # https images allowed (only from the command line: --allow-net)
        # --sandbox / MCP: local images only from these folders (None: anywhere)
        self.image_dirs = None if image_dirs is None else tuple(_real(d) for d in image_dirs)
        self.locale = locale  # the job's locales.Choice (payment captions), the same as its templates use
        self.em = Emulator(profile)
        self.W = profile.width_dots
        self.cols = profile.columns
        meta = doc.meta
        self.align = str(meta.get("align", "left"))
        self.size = self.document_size(meta)
        tasks = meta.get("tasks") or {}
        self.done = str(tasks.get("done", "strike")) if isinstance(tasks, dict) else "strike"
        img = meta.get("image") or {}
        self.img = img if isinstance(img, dict) else {}
        fonts = meta.get("fonts") or {}
        self.fonts = {**rasterfont.DEFAULT_ROLES, **(fonts if isinstance(fonts, dict) else {})}
        given = fonts if isinstance(fonts, dict) else {}
        px = rasterfont.px_for(self.size, profile, 0) if UNIT_RE.match(self.size) else 0
        if px and px % profile.cell[1] and "body" not in given:
            # size: 12px and no body font: the printer font has no 12px (only 24, 48…), so the text is drawn in
            # Terminus at that size, its titles too unless a title font is chosen: one look for the document
            self.fonts["body"] = "Terminus"
            if "title" not in given:
                self.fonts["title"] = "Terminus"
            nudges.add("F303", f"size: {self.size} in the front matter: the printer font has no {self.size}, the text "
                       f"is drawn in Terminus {self.size}", doc.meta_lines.get("size"),
                       "fonts: {body: native} keeps the printer font (at 1x); fonts: {body: …} draws it in another "
                       "font")  # fmt: skip
        self._judged: set = set()
        self._tested: dict = {}  # (family, px, bold) -> whether the font was tested (rasterfont.judge)
        self.font_said: dict = {}  # (code, family…) -> (message, first line, hint): F210, F211 said once at the end
        self.glyphs: dict = {}  # (path, px, drawn bold) -> (family, first line, tested, characters printed in it)
        lang = str(meta.get("locale") or meta.get("lang") or "")
        self.scripts = scriptfonts.Resolver(nudges, lang)  # fonts for other scripts, downloaded once
        self.bars: tuple[int, ...] = ()  # the column (at 1x) of the bar of each quote being laid out, outermost first
        self.within = ""  # "column": laid out in a column of :::: {.columns} (narrow)
        self.wrapping = False  # those columns move what does not fit (wrap=wrap): a hint does not suggest it
        self.tall_max: int | None = None  # in a turned label: its height, which a code is laid out to fit
        self.dark = False  # laid out inside a ::: {.box .invert}: printed white on black
        self.dark_lost = False  # ... and in turned columns there: a code's tile is turned with them, not kept
        self.reversed = False  # laid out to be inverted once more (the band title of a box in an inverted box): its
        # white is black on paper (whiten)
        self.untested: set[str] = set()  # features not tested on paper this job used that no row records (P301)
        self.upright = False  # laying out the text of a column it turns as a whole (along_column): not turned here
        self.spacing_said = False  # the front matter's leading was too large: said once (leading_too_large)
        self.block_gap, self.leading = self.spacing(meta)  # spacing: {block, leading} in the front matter
        self.whitened: dict[str, set] = {}  # size -> (line, is a table) of the white text made bold: one F206 (run)
        self.cut_words = 0  # words cut to fill lines so far, said (L101) or not (said_cut)
        self.cut_numbers: list[str] = []  # … and the numbers among them (text_block lays those out smaller)

    # ------------------------------------------------------------ quotes
    def bars_in(self, gutter: int) -> list[int]:
        """The quote bars that a row indented `gutter` columns (at 1x) has room for: only the quotes it is inside
        of, never over its own text (a code's caption laid out at no indent in a quote gets none)."""
        return [c for c in self.bars if c + QUOTE_GUTTER <= gutter]

    def lead(self, cols: int, gutter: int | None = None) -> list[Cell]:
        """`cols` blank cells for the start of a 1x line, with the bar │ of each quote it is inside of."""
        cells = [Cell(" ") for _ in range(cols)]
        for c in self.bars_in(cols if gutter is None else gutter):
            cells[c] = Cell(QUOTE_BAR)
        return cells

    def draw_bars(self, im: Image.Image, gutter: int, ink: int, rtl: bool = False) -> Image.Image:
        """The quote bars drawn into a row printed as an image, where the printer font draws │ in a 1x cell (right
        to left: mirrored, on the side where the text starts). ink 0 is black; 255 white, across an inverted band."""
        cw = self.p.cell[0]
        stroke = max(2, int(self.p.get("raster.min_stroke_dots", 2)))
        draw = ImageDraw.Draw(im)
        for c in self.bars_in(gutter):
            x = c * cw + cw // 2 - 1
            x = im.width - x - stroke if rtl else x
            draw.rectangle((x, 0, x + stroke - 1, im.height - 1), fill=ink)
        return im

    def view_with_bars(self, cells: list[Cell], gutter: int, rtl: bool = False) -> list[Cell]:
        """What the terminal views show for a row printed as an image: its words after the bars (before them, right
        to left), every letter (a smaller font has more of them than the paper's columns: the views widen)."""
        lead = self.lead(gutter)
        if not any(c.ch == QUOTE_BAR for c in lead):
            return cells
        return [*cells, *reversed(lead)] if rtl else [*lead, *cells]

    # ------------------------------------------------------------ helpers
    def document_size(self, meta: dict) -> str:
        """The front matter's size: (normal when absent). One it cannot read is said once, at its line, and every
        block uses normal instead (never one problem per block)."""
        size = str(meta.get("size", "normal"))
        m = MULTIPLIER_RE.match(size)
        if m and not all(1 <= int(k) <= GS_MAX for k in m.groups(m.group(1))):
            self.n.add("M101", f"size: {size} in the front matter: the printer font takes 1x to {GS_MAX}x, normal is "
                       "used", self.doc.meta_lines.get("size"), MULTIPLIER_HINT)  # fmt: skip
            return "normal"
        if size in self.p.get("native.sizes", {}) or rasterfont.readable(size, self.p):
            return size
        self.n.add("M101", f"size: {size} in the front matter is not a size: normal is used",
                   self.doc.meta_lines.get("size"), rasterfont.SIZE_HINT)  # fmt: skip
        return "normal"

    def text(self, s: str) -> str:
        if self.r is not None:
            s = self.r.resolve(s)
        s = RESERVED_CHARS.sub("", s)  # a placeholder a template cut in two: never printed as a glyph
        return CTRL.sub("", s.replace("\t", "    ")).translate(SPACES)

    def kept_text(self, s: str, start: bool) -> tuple[str, bool]:
        """text(), the non-breaking spaces at the start of a line (`start`: s starts one) kept as KEPT: Markdown
        drops a line's leading spaces, so &nbsp; indents a line by hand (a card slip's own layout). Returns the text
        and whether its end is still the start of a line."""
        if self.r is not None:
            s = self.r.resolve(s)
        s = CTRL.sub("", RESERVED_CHARS.sub("", s).replace("\t", "    "))
        out = []
        for ch in s:
            if ch in NBSP:
                out.append(KEPT if start else " ")
                continue
            start = ch == "\n" or (start and ch == " ")
            out.append(ch.translate(SPACES))
        return "".join(out), start

    def scale_for(self, size: str | None, line: int, fallback: tuple[int, int] | None = None,
                  span: bool = False) -> tuple[int, int]:  # fmt: skip
        """A size= as printer-font multipliers (width, height). A multiplier GS ! cannot take (0x, 9x): M101 and
        `fallback` (a span: its line's; a heading: its own), else the document's size. span: said as a span's."""
        if not size:
            size = self.size
        named = self.p.get("native.sizes", {})
        if size in named:
            return tuple(named[size])
        m = MULTIPLIER_RE.match(size)
        if m:
            w = int(m.group(1))
            h = int(m.group(2) or m.group(1))
            if 1 <= w <= GS_MAX and 1 <= h <= GS_MAX:
                return (w, h)
            where = " on a span" if span else ""
            self.n.add("M101", f"size={size}{where}: the printer font takes 1x to {GS_MAX}x", line, MULTIPLIER_HINT)
            return fallback or (self.scale_for(None, line) if size != self.size else (1, 1))
        m = UNIT_RE.match(size)
        if m:
            v = float(m.group(1))
            dots = v if m.group(2) == "px" else self.p.mm_to_dots(v)
            s = max(1, min(4, round(dots / self.p.cell[1])))
            said = f"on a span: the printer font's nearest, {s}x" if span else f"printed natively at {s}x"
            self.n.add("F303", f"size {size} {said}", line,
                       "set a raster font (fonts: body: Atkinson Hyperlegible) for exact sizes")  # fmt: skip
            return (s, s)
        self.n.add("M101", f"unknown size '{size}'", line, "small, normal, large, title, huge, 2x, 1x2, 20px, 3mm")
        return (1, 1)

    @staticmethod
    def stretch(size) -> tuple[int, int] | None:
        """(width, height) of a printer multiplier taller than wide or wider than tall (1x2, 2x1): the printer font
        stretches its cells (GS !) and keeps its columns, where a raster font can only scale evenly (F303)."""
        m = SIZE_RE.match(str(size or ""))
        wh = (int(m.group(1)), int(m.group(2))) if m and m.group(2) else (0, 0)
        return wh if min(wh) > 0 and wh[0] != wh[1] else None  # 1x0: a size of nothing (F205, as before)

    def jagged(self, scale: tuple[int, int], line: int) -> None:
        """F303 for a multiplier the printer draws jagged (above 4x on most)."""
        ok = self.p.get("native.scales_ok", [1, 2, 3, 4])
        if scale[0] not in ok or scale[1] not in ok:
            self.n.add("F303", f"size {scale[0]}x{scale[1]} is jagged on this printer", line, "use up to 4x", "N1")

    def cells_from_runs(self, runs: list[Run], extra: dict, sized=None) -> list[Cell | None]:
        """Runs -> cells; None marks a forced line break. sized(run): the GS ! size of a span's own size= (None:
        the line's), kept on each of its cells."""
        out: list[Cell | None] = []
        start = True  # at the start of a line: a non-breaking space there is kept (kept_text)
        for r in runs:
            if r.text == "\n":
                out.append(None)
                start = True
                continue
            own = sized(r) if sized and r.size else None
            text, start = self.kept_text(r.text, start)
            for ch in text:
                if ch == "\n":
                    out.append(None)
                    continue
                out.append(
                    Cell(
                        ch,
                        bold=r.bold or extra.get("bold", False),
                        underline=r.underline or extra.get("underline", False),
                        invert=r.invert,
                        italic=r.italic or extra.get("italic", False),
                        strike=r.strike or extra.get("strike", False),
                        wide=is_wide(ch),
                        scale=own,
                        shade=r.shade,
                    )
                )
        return out

    def wrap(self, cells: list[Cell | None], cap: int, hang: int, line: int, measure=columns,
             unit: int = 1) -> list[list[Cell]]:  # fmt: skip
        """Greedy word wrap on columns; `hang` columns already used on continuation lines. measure, unit: a line
        whose spans have their own size is measured in dots (cap too), `unit` dots to a column of the line."""

        def split(word, at, mid=True):
            hint = "shorten it or use a smaller size"
            self.said_cut("".join(c.ch for c in word), f"{at // unit} columns", line, hint, mid=mid)

        lines: list[list[Cell]] = []
        para: list[Cell] = []
        for c in cells:
            if c is None:
                lines += wrap_words(word_tokens(para), cap, hang, split, measure)
                para = []
            else:
                para.append(c)
        return lines + wrap_words(word_tokens(para), cap, hang, split, measure)

    def said_cut(self, word: str, at: str, line: int, hint: str, around: str = "", mid: bool = True) -> None:
        """L101 for a word longer than the line, cut to fill lines (`at`: the line's width, as it is counted); an
        address is better carried by a QR code (looked for in `around` too: a table cell's whole text, as its words
        reach wrap_words in pieces). mid False: every cut fell next to a sign (Wiśniewska-|Kowalczyk), no letter was
        cut: not said, only counted (cut_words: char_divider's lines)."""
        self.cut_words += 1
        if NUMBER_RE.fullmatch(word.strip("()[]:;!?\"'.,")):
            self.cut_numbers.append(word)
        if not mid:
            return
        if any(m in (word + " " + around).lower() for m in ("://", "www.")):
            hint += "; a ```qr block carries the address whole"
        self.n.add("L101", f"word '{''.join(icons.shown(ch) for ch in word)[:20]}…' split at {at}", line, hint)

    def native_ok(self, cells: list[Cell]) -> str:
        """'' if the line can be printed natively, else the reason. Letters of a span's own size: GS ! would stand
        each size on its cells' feet, not on one baseline, so the line is drawn in the printer font's look."""
        icon = grey = False
        for c in cells:
            if c.italic:
                return "italic"
            grey = grey or c.shade  # the printer has no grey: bobina draws it (after a missing glyph is said)
            if c.strike:
                return "strike"
            if c.ch in CHECKBOX:
                return "checkbox"
            if icons.is_icon(c.ch):
                icon = True  # drawn; a glyph the printer lacks later in the line must still be said (F301)
                continue
            if c.ch != " " and not self.p.native_glyph(c.ch):
                return f"glyph {c.ch}"
        if grey:
            return "grey"
        if any(c.scale for c in cells):  # after the reasons that are said (a glyph the printer lacks: F301)
            return "sizes"
        return "icon" if icon else ""

    def missing(self, ch: str) -> bool:
        """A letter that prints as a box: neither the printer's font nor any font bobina draws with has it."""
        return not self.p.native_glyph(ch) and not self.em.has_glyph(ch) and not emulator.script_font(ch)

    def drawn_whole(self, runs) -> str:
        """The first letter that makes a native block go raster as a whole ('' for none): one the printer lacks
        and that cannot be drawn cell by cell (a script that shapes or runs right to left), or that only a
        script font has (Chinese on a printer without it)."""
        decided: dict[str, tuple[bool, bool]] = {}  # script -> (shapes, a script font draws it): once per script
        for r in runs:
            for ch in self.text(r.text):
                if ch.isspace() or self.p.native_glyph(ch) or ch in CHECKBOX or icons.is_icon(ch):
                    continue
                s = scriptfonts.script_of(ch)
                if s not in decided:
                    decided[s] = (s not in scriptfonts.SIMPLE, bool(scriptfonts.packs_for(s)))
                shapes, has_font = decided[s]
                if shapes or (has_font and not self.em.has_glyph(ch)):
                    return ch
        return ""

    def leading_too_large(self, leading: int, tallest: int, line: int, own: bool) -> None:
        """M101: the printer font's line (its height plus leading) cannot pass 255 dots (ESC 3). Said where the
        leading was written: on the block, or once on the front matter's spacing: line."""
        if own:
            self.n.add("M101", f"leading={leading} too large for {tallest}x height", line)
        elif not self.spacing_said:
            self.spacing_said = True
            self.n.add("M101", f"spacing: leading: {leading} too large for {tallest}x height",
                       self.doc.meta_lines.get("spacing", line), "a smaller spacing: {leading: …}")  # fmt: skip

    def spacing(self, meta: dict) -> tuple[int, int | None]:
        """The front matter's spacing: {block: N, leading: N}: the dots between blocks (else the profile's
        margins.block_gap_dots) and the leading= of every text block and table without its own (else None: each
        its default). Values as leading= takes them: 4, 4px, 1mm. Anything else: M101, the default kept."""
        block = int(self.p.get("margins.block_gap_dots", 12))
        given = meta.get("spacing")
        if given is None:
            return block, None
        line = self.doc.meta_lines.get("spacing", 0)
        hint = "spacing: {block: 4, leading: 2} (dots, px or mm)"
        if not isinstance(given, dict):
            self.n.add("M101", f"spacing: {given} is not a value it takes: the profile's spacing", line, hint)
            return block, None
        for k in sorted(set(given) - {"block", "leading"}, key=str):  # YAML keys may be numbers too
            self.n.add("M101", f"spacing: {k} does nothing: spacing takes block and leading", line, hint)
        kv = {k: str(v) for k, v in given.items() if k in ("block", "leading")}
        attrs = Attrs(set(), kv)
        got = {k: self.attr_dots(attrs, k, line, 200, said="spacing") for k in kv}
        return (block if got.get("block") is None else got["block"]), got.get("leading")

    def attr_dots(self, attrs, key: str, line: int, hi: int, said: str = "") -> int | None:
        """`key=N` (dots), `Npx` or `Nmm` -> dots, or None when absent/invalid (M101). said: how the value was
        written when not as key= (the front matter's spacing: {block: …})."""
        v = attrs.kv.get(key)
        if v is None:
            return None
        named = f"spacing: {key}: {v}" if said else f"{key}={v}"
        m = UNIT_RE.match(str(v)) or re.match(r"^(\d+)()$", str(v))
        if not m:
            hint = f"spacing: {{{key}: 4}}, 4px or 1mm" if said else f"{key}=4, {key}=4px or {key}=1mm"
            self.n.add("M101", f"{named} is not a value it takes: the default" if said else named, line, hint)
            return None
        n = float(m.group(1))
        dots = self.p.mm_to_dots(n) if m.group(2) == "mm" else round(n)
        if dots > hi:
            self.n.add("M101", f"{named} is too large: using {hi} dots", line)
            dots = hi
        return int(dots)

    def family(self, name: str | None) -> str:
        name = name or "native"
        return str(self.fonts.get(name, name))

    def raster_family(self, attrs, role: str, runs) -> str | None:
        """Font family for a raster block, or None when the block stays native."""
        render = attrs.kv.get("render")
        if render == "native":  # explicit: printer font, even if a role says otherwise
            return None
        fam = self.family(attrs.kv.get("font") or self.fonts.get(role, "native"))
        span_fonts = any(r.font and self.family(r.font).lower() != "native" for r in runs)
        if fam.lower() == "native":
            return "Spleen" if (span_fonts or render == "raster") else None
        return fam

    def body_font(self) -> tuple[str, int] | None:
        """(family, px) of the document's body when the front matter sets a raster font for it (fonts: body:), at
        the document's size; None: the body is the printer font."""
        fam = self.family(self.fonts.get("body", "native"))
        return None if fam.lower() == "native" else (fam, rasterfont.px_for(self.size, self.p, 20))

    def letter(self, fam: str | None = None, px: int = 0) -> int:
        """Dots of one letter of a font (its digit's advance, as CSS's ch): what ch, indent=N and the letters in
        messages count. fam None: the body's letter (body_font), the printer font's column when it has none."""
        if fam is None:
            body = self.body_font()
            if body is None:
                return self.p.cell[0]
            fam, px = body
        cache = self.__dict__.setdefault("_letters", {})
        if (fam.lower(), px) not in cache:
            ref = rasterfont.resolve(fam, False) or rasterfont.resolve("Atkinson Hyperlegible", False)
            cache[fam.lower(), px] = max(1, rasterfont.Tok("0", ref.path, px).width())
        return cache[fam.lower(), px]

    def ch_columns(self, n: float) -> int:
        """n letters of the body (12ch, gap=2ch) as the printer columns that hold them, which columns and boxes are
        built of: the same number when the body is the printer font."""
        return max(1, math.ceil(n * self.letter() / self.p.cell[0] - 1e-9)) if n > 0 else 0

    def said_letters(self, columns: int) -> int:
        """Printer columns as the body's letters, for a message that counts letters (the inverse of ch_columns)."""
        n = round(columns * self.p.cell[0] / self.letter())
        return max(1, n) if columns > 0 else n

    def raster_px(self, size, base: int, fallback: int, line) -> int:
        """size= of text drawn in a raster font, in dots. In a document whose body is a raster font, a multiplier
        multiplies `base`, the size the text has without it (2x of a 16px body is 32px; 1x2: its height, F303);
        otherwise as px_for reads it (2x: twice the printer font)."""
        m = SIZE_RE.match(str(size or ""))
        if not (m and self.body_font()):
            return rasterfont.px_for(size, self.p, fallback, self.n, line)
        n = int(m.group(2) or m.group(1))
        if m.group(2) and m.group(1) != m.group(2):
            self.n.add("F303", f"size {size}: a raster font scales evenly, so the height was used ({n}x)", line,
                       f"write {n}x or {base * n}px")  # fmt: skip
        return rasterfont.px_for(f"{base * n}px", self.p, fallback, self.n, line)

    def font_path(self, family: str, bold: bool, px: int, line: int) -> str:
        ref = rasterfont.resolve(family, bold)
        if ref is None:
            self.n.add(
                "F203",
                f'font "{family}" not found: using Atkinson Hyperlegible',
                line,
                "install it, or use a bundled font (bobina fonts list)",
            )
            ref = rasterfont.resolve("Atkinson Hyperlegible", bold)
            shown = "Atkinson Hyperlegible"
        else:
            shown = family
        if ref.lost:  # said once, at the end (glyphs_said): a trial's problems may be dropped
            self.font_said.setdefault(
                ("F211", family),
                (
                    f'font "{family}" is variable and this Pillow cannot set it to {ref.lost}: printed at its default '
                    "weight",
                    line,
                    f"install its {ref.lost} weight as a font file of its own, or update Pillow",
                ),
            )
        key = (family.lower(), px, bold)
        if key not in self._judged:
            self._judged.add(key)
            self._tested[key] = rasterfont.judge(shown, px, self.n, line)
        path = ref.path
        if bold:  # a bold face no bolder than the regular one at this size (Terminus 12px): bold drawn a dot wider
            reg = rasterfont.resolve(family) or rasterfont.resolve("Atkinson Hyperlegible")
            if not rasterfont.bolder(ref.path, reg.path, px):
                if ("F210", shown, px) not in self.font_said:
                    at = rasterfont.bold_from(ref.path, reg.path, px)
                    self.font_said[("F210", shown, px)] = (f'font "{shown}" has no bold at {px}px: bold drawn a dot '
                                                           "wider", line, f"its own bold from {at}px" if at else
                                                           "nothing to fix")  # fmt: skip
                self.untested.add("drawn-bold")
                path = reg.path
        synth = bold and "bold" not in path.lower()
        self.glyphs.setdefault((path, px, synth), (shown, line, self._tested.get(key, True), set()))
        return path

    def glyphs_of(self, path: str, px: int, bold: bool, text: str) -> None:
        """The characters a job prints in a font (a path font_path gave) at a size: judged at the end (glyphs_said)."""
        got = self.glyphs.get((path, px, bold and "bold" not in path.lower()))
        if got is not None:
            got[3].update(text)

    def glyphs_said(self) -> None:
        """F208, F209, F202 for each font and size the job printed in: how the characters it used come out (a font
        only charts drew in: its strokes, judged on a sample); and F210, F211, once each."""
        for (code, *_), (msg, line, hint) in self.font_said.items():
            self.n.add(code, msg, line, hint)
        for (path, px, synth), (family, line, tested, chars) in self.glyphs.items():
            for code, msg, hint, ev in rasterfont.judge_glyphs(family, path, px, synth, "".join(chars), tested):
                self.n.add(code, msg, line, hint, ev)

    def script_parts(self, piece: str, path: str, fallback: str, line, context: str) -> list[tuple[str, str]]:
        """A word the block's font cannot draw -> [(text, font file)]: the block's font, the bundled fallback,
        else the font for that script (downloaded once, scriptfonts). Mixed text (Olá(สวัสดี)) picks per run;
        digits and punctuation the script font lacks come from the block's font."""
        fb = rasterfont.cmap(fallback)
        if all(ord(ch) in fb for ch in piece if not ch.isspace()):
            return [(piece, fallback)]
        parts: list[tuple[str, str]] = []

        def add(txt: str, pth: str):
            if parts and parts[-1][1] == pth:
                parts[-1] = (parts[-1][0] + txt, pth)
            else:
                parts.append((txt, pth))

        for script, txt in scriptfonts.split_runs(piece):
            own = next((f for f in (path, fallback) if scriptfonts.covers(f, txt)), None)
            if own is not None:
                add(txt, own)
                continue
            pth = None if script in scriptfonts.NEUTRAL else self.scripts.path(script, txt, line, context)
            told = pth is None and bool(scriptfonts.packs_for(script))  # F305 said why: no F302 on top of it
            miss = []
            for ch in txt:
                if parts and unicodedata.category(ch).startswith("M"):  # a mark stays with its letter
                    add(ch, parts[-1][1])
                    continue
                f = next((f for f in (pth, path, fallback) if f and scriptfonts.covers(f, ch)), None)
                if f is None:
                    f = pth or fallback
                    miss.append(ch)
                add(ch, f)
            if miss and not told:
                self.n.add(
                    "F302",
                    f"glyph(s) {''.join(dict.fromkeys(miss))} missing in every font",
                    line,
                    self.scripts.hints.get(script, ""),
                )
        return parts

    def shaped_line(self, cells: list[Cell], base: str, px: int, line: int) -> tuple[Image.Image, int]:
        """A table cell's line whose letters join, stack or run right to left (Arabic, Hebrew, Thai…), drawn whole
        as a paragraph draws it (shaped, in visual order: render_block), in `base` (the table's font path) or the
        font for that script: (its picture, mode L, as wide as its letters; its ascent). Its letters' fonts are
        judged (F302: a letter no font has)."""
        text = "".join(c.ch for c in cells)
        bold = any(c.bold for c in cells)
        fallback = rasterfont.resolve("DejaVu Sans").path
        cm = rasterfont.cmap(base)
        toks: list = []
        for piece in re.split(r"( +)", text):
            if not piece:
                continue
            if piece.isspace():
                toks.append(rasterfont.Tok(piece, base, px, space=True))
                continue
            parts = (self.script_parts(piece, base, fallback, line, text)
                     if cm and any(ord(ch) not in cm for ch in piece) else [(piece, base)])  # fmt: skip
            toks += [rasterfont.Tok(txt, pth, px, bold=bold, glue=k > 0) for k, (txt, pth) in enumerate(parts)]
        for t in toks:
            if not t.space:
                self.glyphs_of(t.path, px, bold, t.text)
        width = math.ceil(rasterfont.advance(toks)) + 2
        im, _ = rasterfont.render_block(toks, width, "left", 0, None, rtl=scriptfonts.base_rtl(text))
        asc = max(t.font.getmetrics()[0] for t in toks) if toks else px
        return im.convert("L").crop((0, 0, max(1, width - 2), im.height)), asc

    def raster_block(
        self,
        runs,
        fam: str,
        *,
        line,
        attrs,
        px: int,
        bold: bool,
        extra: dict,
        prefix: list[Cell] | None,
        indent: int,
        tracking: int = 0,
        leading: int | None = None,
        indent_dots: int = 0,
        printer: tuple[int, int] | None = None,
        cuts: bool = True,
    ) -> list:
        """printer: the printer-font size this line stands for (a line drawn whole: Thai, Hebrew…), drawn evenly at
        its height: its white text is made bold as at that size (a 1x2 line as its 24 dots, as a native one).
        cuts: a word cut to fit the line is said (L101); preformatted text says its long lines itself (L103)."""
        toks: list = []
        fallback = rasterfont.resolve("DejaVu Sans").path
        context = "".join(r.text for r in runs)  # Han next to kana is Japanese (scriptfonts.packs_for)
        whole = attrs.has("invert") or self.dark
        thin: dict[str, None] = {}  # the sizes of white text made bold that was not (F206)
        light = False  # white text left as it is, not bold (F204 below)

        def small(rpx: int, own: bool = False) -> tuple[bool, str]:  # white text this tall: bold, and said as
            if printer and not own:
                w, h = printer
                return self.p.invert_bold(rpx * min(w, h) // h), f"{w}x" if w == h else f"{w}x{h}"
            return self.p.invert_bold(rpx), f"{rpx}px"

        start = True  # at the start of a line: a non-breaking space there is kept (kept_text)
        for r in runs:
            if r.text == "\n":
                toks.append(rasterfont.Tok("", fallback, px, brk=True))
                start = True
                continue
            rfam = self.family(r.font) if r.font else (self.family("code") if r.mono else fam)
            if rfam.lower() == "native":
                rfam = "Spleen"
            b = r.bold or bold or extra.get("bold", False)
            rpx = self.raster_px(r.size, px, px, line) if r.size else px  # 2x: twice the block's size
            white = ((whole or r.white) != self.reversed) != r.invert  # in an inverted box, what is not inverted
            # on its own; inverted twice: black on paper
            bolder, size = small(rpx, bool(r.size))
            heavy = white and bolder
            if heavy and not b and r.text.strip():
                thin[size] = None
            light = light or (white and not b and not heavy and bool(r.text.strip()))
            b = b or heavy
            path = self.font_path(rfam, b, rpx, line)
            if heavy and "bold" not in path.lower():  # a synthetic bold (the printer font's look): drawn a dot taller
                self.untested.add("inverted-bold")  # (rasterfont.draw_tok), not tested on paper
            text, start = self.kept_text(r.text, start)
            for piece in re.split(r"( +|\n)", text):
                if not piece:
                    continue
                if piece == "\n":
                    toks.append(rasterfont.Tok("", path, rpx, brk=True))
                    continue
                cm = rasterfont.cmap(path)
                parts = []
                for seg in re.split(ICON_SPLIT, piece):  # icons: their own tokens, glued to the word around them
                    if not seg:
                        continue
                    if icons.is_icon(seg):
                        parts.append((seg, path))
                    elif cm and any(ord(ch) not in cm for ch in seg if not ch.isspace()):
                        parts += self.script_parts(seg, path, fallback, line, context)
                    else:
                        parts.append((seg, path))
                for k, (txt, pth) in enumerate(parts):
                    toks.append(
                        rasterfont.Tok(
                            txt.replace(KEPT, " "),  # a kept indent: drawn as spaces, never dropped as one
                            pth,
                            rpx,
                            bold=b,
                            italic=r.italic or extra.get("italic", False),
                            underline=r.underline or extra.get("underline", False),
                            strike=r.strike or extra.get("strike", False),
                            invert=r.invert,
                            shade=r.shade,
                            heavy=heavy,
                            space=txt.isspace() and KEPT not in txt,
                            glue=k > 0,  # the parts of one word stay on one line
                            icon=icons.name_of(txt) or "" if len(txt) == 1 else "",
                        )
                    )
        for t in toks:
            if not (t.icon or t.space or t.brk):
                self.glyphs_of(t.path, t.px, t.bold, t.text)
        rtl = scriptfonts.base_rtl(self.text(context))
        pimg = None
        if prefix:
            ptxt = "".join(c.ch for c in prefix)
            if rtl:  # the bullet goes on the right: its space between it and the first letter
                ptxt = " " * (len(ptxt) - len(ptxt.rstrip())) + ptxt.rstrip()
            if prefix[0].ch in CHECKBOX:
                pimg = rasterfont.checkbox(px, prefix[0].ch != "☐")
                if rtl:  # its gap on the inner side, next to the first letter
                    box = pimg.crop((0, 0, pimg.width - 6, pimg.height))
                    pimg = Image.new("L", pimg.size, 255)
                    pimg.paste(box, (6, 0))
            else:  # a list's number or bullet: white on black and small as its text, bold and heavy too
                heavy, size = small(px)
                heavy = heavy and (attrs.has("invert") or self.dark) != self.reversed
                if heavy and not bold and ptxt.strip():
                    thin[size] = None
                path = self.font_path(fam, heavy or bold, px, line)
                if heavy and "bold" not in path.lower():
                    self.untested.add("inverted-bold")
                t = rasterfont.Tok(ptxt, path, px, bold=heavy or bold, heavy=heavy)
                asc, desc = t.font.getmetrics()
                pimg = rasterfont.draw_tok(t, asc, asc + desc, px)
        align = attrs.kv.get("align") or next(
            (a for a in ("center", "right", "left", "justify") if attrs.has(a)),
            "right" if rtl and "align" not in self.doc.meta else self.align,  # Arabic, Hebrew: from the right
        )
        if leading is None:
            leading = max(2, round(px * 0.25))
        for t in toks:  # letters that join or stack are never spaced apart: tracking stays off for them
            t.tracking = 0 if tracking and scriptfonts.shaped(t.text) else tracking
        if tracking and any(scriptfonts.shaped(t.text) for t in toks):
            self.n.add(
                "M103",
                "tracking= is ignored for letters that join, stack or run right to left (Thai, Arabic, Devanagari…)",
                line,
                "nothing to fix; the other words keep their spacing",
            )
        for size in thin:
            self.white_note(size, line)
        if not toks:
            return []

        def split(word, room, mid=True):  # a word wider than the line, cut: its width in columns of its font
            if not cuts:
                return
            t = next((t for t in word if not t.icon), word[0])
            cols = room * 10 // max(1, replace(t, text="0" * 10, icon="", italic=False).width())  # no slant
            name = f"{fam} {t.px}px"  # the block's font: a word in a run of another font= is rare
            smaller = "use a smaller size (size=12px) or " if t.px > 12 else ""
            self.said_cut("".join(x.text for x in word), f"{cols} columns in {name}", line,
                          f"{smaller}add a space or a hyphen to the word", mid=mid)  # fmt: skip

        room = self.W - indent * self.p.cell[0] - indent_dots - (pimg.width if pimg else 0)  # render_block's
        if room < rasterfont.letter_width(toks):  # as the printer font says it (layout_lines cuts nothing then)
            self.n.add(
                "L101", "indent and letter spacing leave no room on the line", line, "reduce indent= or tracking="
            )
        im, texts = rasterfont.render_block(
            toks, self.W, align, leading, pimg, indent * self.p.cell[0] + indent_dots, rtl=rtl, split=split
        )
        small = self.smaller_font(toks)
        drawn = [t for t in toks if t.text.strip() and not t.icon]  # (a line break's token is the fallback's)
        grid = self.W // max(1, rasterfont.letter_width(drawn)) if small and drawn else 0  # its letters across
        step = self.W / grid if grid else self.p.cell[0]  # dots of one letter in the views
        bars = any(c.ch == QUOTE_BAR for c in self.lead(indent))  # (view_with_bars shows the quote's gutter)
        moved = indent_dots + (0 if bars else indent * self.p.cell[0])
        placed = align in ("left", "justify") or bars  # the views place the line where the paper has it; centred
        # and right lines after a quote's bar too, never the bar with them (else the views align them)

        def lead(t: list) -> list[Cell]:
            if rtl or not placed:
                return []
            free = room - sum(x.width() for x in t)
            x = min(self.W, moved + {"center": free // 2, "right": free}.get(align, 0))  # never past the paper
            return [Cell(" ")] * round(x / step)

        view_rows = [
            TextRow(
                self.view_with_bars([*lead(t), *self.view_cells(t, room)], indent, rtl),
                (1, 1),
                "left" if placed and not rtl else align,
                line,
            )  # fmt: skip
            for t in texts
        ]
        wide = small and any(r.columns() > self.cols for r in view_rows)  # the views widen
        tiny = px < int(self.p.get("raster.invert_min_px", 20))
        if (attrs.has("invert") or self.dark) and (tiny or light):  # white on black, in its own band or in an
            # inverted box: bold below raster.invert_bold_below_px (F206), not above it (a light face closes up)
            hint = "use bold and ≥ 20px" if tiny and light else "use 20px or more" if tiny else "use bold"
            self.n.add("F204", f"inverted text at {px}px{' (not bold)' if light else ''} closes up", line, hint,
                       "R2-12")  # fmt: skip
        if attrs.has("invert"):
            m = int(self.p.get("raster.invert_margin_dots", 4))
            band = Image.new("L", (self.W, im.height + 2 * m), 255)
            band.paste(im.convert("L"), (0, m))
            band = self.draw_bars(band, indent, 0, rtl)  # black here: white once the band is inverted
            return [BitmapRow(ImageOps.invert(band).convert("1", dither=Image.NONE), line, "band",
                              [_as_paper(r) for r in view_rows], wide_view=wide, grid=grid)]  # fmt: skip
        return [BitmapRow(self.draw_bars(im, indent, 0, rtl), line, "text", view_rows, wide_view=wide, grid=grid)]

    def whiten(self, cells: list, whole: bool | list[bool], line: int, size_of, table: bool = False,
               untested: bool = True) -> list:  # fmt: skip
        """The cells that print white on black (whole: on a black band or in an inverted box, where a cell's own
        .invert turns it back to black), when smaller than the paper holds (Profile.invert_bold), heavy and bold
        (whiten). size_of(cell): its height in dots and the size said for it (1x, 2x1, 20px). F206 says so when one
        was not bold, P301 that it is not tested on paper (untested=False: a raster bold face, R2-12)."""
        if self.reversed:  # to be inverted once more: white on black is black on paper
            whole = [not w for w in whole] if isinstance(whole, list) else not whole
        out, thin = whiten(cells, whole, lambda c: self.p.invert_bold(size_of(c)[0]))
        if untested and any(c is not None and c.heavy for c in out):
            self.untested.add("inverted-bold")
        for size in dict.fromkeys(size_of(c)[1] for c in thin):
            self.white_note(size, line, table)
        return out

    def white_note(self, size: str, line: int, table: bool = False) -> None:
        """White text at this size made bold on this line (a table's: its first line); said once (white_said)."""
        self.whitened.setdefault(size, set()).add((line, table))

    def white_said(self, into=None, where: str = "") -> None:
        """F206 once for the document: every size made bold and where (a receipt with many inverted lines and rows
        gets one note, not one per line), and the size that keeps its weight. into, where: said in those nudges, at
        no line, as `where` (text laid out for a picture: a black chat bubble)."""
        if not self.whitened:
            return
        parts = []
        for size, at in self.whitened.items():
            lines = sorted(n for n, table in at if not table)
            tables = sorted(n for n, table in at if table)
            places = [f"line{'s' if len(lines) > 1 else ''} {', '.join(map(str, lines))}"] if lines else []
            if tables:
                many = len(tables) > 1
                places.append(
                    f"the table{'s' if many else ''} at line{'s' if many else ''} {', '.join(map(str, tables))}"
                )
            parts.append(f"{size} {where}" if where else f"{size} on {' and '.join(places)}")
        least = int(self.p.get("raster.invert_bold_below_px", 48))
        k = -(-least // self.p.cell[1])
        first = None if where else min(n for at in self.whitened.values() for n, _ in at)
        (into if into is not None else self.n).add(
            "F206", f"inverted text printed bold ({'; '.join(parts)}): ink fills thin white strokes", first,
            f"nothing to fix; size={k}x or {least}px and larger keep their weight",
        )  # fmt: skip

    def printer_size(self, scale: tuple[int, int]):
        """size_of for whiten: a printer-font cell's height in dots and its size (2x, 1x2), at its own scale (a
        span's size=) or the line's."""

        def size_of(c: Cell) -> tuple[int, str]:
            w, h = c.scale or scale
            return self.p.cell[1] * min(w, h), f"{w}x" if w == h else f"{w}x{h}"

        return size_of

    def view_cells(self, toks, room: int) -> list[Cell]:
        """A line of drawn text as cells for the terminal views, every letter the paper shows (in a smaller font,
        more than the paper's columns: the views widen), a letter or icon wider than the line's `room` dots (left
        whole by layout_lines, which cuts longer words onto new lines) cut where the paper cuts it. Inverted words
        stay inverted (the rest of a drawn line is plain, as on paper)."""
        out, x = [], 0.0
        for t in toks:
            w = t.adv()
            k = len(t.text)
            while k and x + w > room and replace(t, text=t.text[:k]).adv() > room - x:
                k -= 1  # the letters whose advance ends on the paper (render_block draws past it: the paper cuts it)
            out += [Cell(ch, wide=is_wide(ch), invert=t.invert, shade=t.shade) for ch in t.text[:k]]
            x += w
        return out

    def smaller_font(self, toks) -> bool:
        """Text drawn in a smaller font than the printer's: a digit narrower than a printer column (Terminus 16px: 8
        dots of 12), so its lines can hold more letters than the paper's columns and the views widen for them. A
        proportional font at the same size or larger keeps the paper's columns (a long line cut with …). An icon
        (two columns in the views) counts when it is drawn narrower than two printer columns."""
        drawn = [t for t in toks if t.text.strip()]
        cell = self.p.cell[0]
        return bool(drawn) and all(t.width() < 2 * cell if t.icon else replace(t, text="0").width() < cell
                                   for t in drawn)  # fmt: skip

    def text_block(self, runs, *, line, attrs, scale=None, **kw) -> list:
        """A paragraph, heading or list item laid out (_text_block). A number is never cut: when a number of it
        (1.234.567,89, R$1.234,56, 15/11/2026) is wider than its line, the block is laid out again a size smaller
        (3x, 2x, 1x, then Terminus 20, 16, 12px; a raster font a tenth smaller at a time, down to 12px) until it
        fits, said once (L119); when even the smallest cuts it, the block keeps its size and the cut is said
        (L101)."""
        before, saved = len(self.cut_numbers), self.layout_state()
        first, said = self.trial(lambda: self._text_block(runs, line=line, attrs=attrs, scale=scale, **kw))
        cut = self.cut_numbers[before:]
        if not cut:
            self.hear(said)
            return first
        for name, a, sc in self.smaller_sizes(runs, attrs, scale, line, kw.get("role", "body"), kw.get("level", 0)):
            self.layout_state(saved)  # what a size that does not print judged (fonts, white text) is forgotten
            mark = len(self.cut_numbers)
            rows, again = self.trial(lambda a=a, sc=sc: self._text_block(runs, line=line, attrs=a, scale=sc, **kw))
            if len(self.cut_numbers) == mark:
                self.hear(again)
                self.n.add("L119", f"number '{cut[0][:24]}' is wider than its line: printed at {name}, never cut",
                           line, "a smaller size=, a wider column or box, or fewer digits")  # fmt: skip
                return rows
        self.layout_state(saved)  # even the smallest cuts it: the size asked, laid out again to say its own
        return self._text_block(runs, line=line, attrs=attrs, scale=scale, **kw)

    def layout_state(self, saved: tuple | None = None) -> tuple:
        """What laying a block out records besides its rows (the fonts judged and said, white text made bold,
        features not tested on paper, the spacing said): a copy of it, or, given one, put back (text_block's
        sizes that do not print leave nothing behind)."""
        names = ("_judged", "_tested", "font_said", "glyphs", "whitened", "untested", "spacing_said")
        if saved is None:
            return tuple(copy.deepcopy(getattr(self, k)) for k in names)
        for k, v in zip(names, saved, strict=True):
            setattr(self, k, copy.deepcopy(v))
        return saved

    def smaller_sizes(self, runs, attrs, scale, line, role: str, level: int) -> list[tuple[str, Attrs, tuple | None]]:
        """The sizes text_block tries for a number wider than its line, largest first: (as said, its attrs, its
        printer-font scale or None). The printer font: its multipliers below its own (3x, 2x, 1x) and, between them
        and under 1x, Terminus sizes (64, 56, 40, 32, 28, 20, 16, 12px), by height, the printer font first at a
        tie: the text gets only as much smaller as the number needs; a raster font: its px a tenth smaller at a
        time, down to 12px."""
        out: list[tuple[str, Attrs, tuple | None]] = []
        outer, self.n = self.n, Nudges()  # what a size is (F303, M101) is said by the layout that prints
        try:
            fam = self.raster_family(attrs, role, runs)
            if fam is None:
                w, h = scale or self.scale_for(attrs.kv.get("size"), line)
                tall = self.p.cell[1] * h  # the height asked for, in dots
                steps: list[tuple[int, int, tuple]] = []  # (height, order, entry): the printer font before Terminus
                for k in range(w - 1, 0, -1):
                    kh = max(1, round(h * k / w))
                    steps.append((self.p.cell[1] * kh, 0, (f"{k}x" if kh == k else f"{k}x{kh}", attrs, (k, kh))))
                for p in (64, 56, 40, 32, 28, 20, 16, 12):
                    if p < tall:
                        steps.append(
                            (
                                p,
                                1,
                                (
                                    f"{p}px",
                                    Attrs(set(attrs.classes), {**attrs.kv, "size": f"{p}px", "font": "Terminus"}),
                                    None,
                                ),
                            )
                        )
                return [entry for _, _, entry in sorted(steps, key=lambda e: (-e[0], e[1]))]
            else:
                named = {1: "title", 2: "large", 3: "normal"}.get(level) if role == "title" else None
                base = rasterfont.px_for(named or self.size, self.p, 20)
                px = self.raster_px(attrs.kv["size"], base, base, line) if attrs.kv.get("size") else base
                px_list = sorted({max(12, round(px * f / 10)) for f in range(9, 0, -1)}, reverse=True)
                px_list = [p for p in px_list if p < px]
        finally:
            self.n = outer
        for p in px_list:
            out.append((f"{p}px", Attrs(set(attrs.classes), {**attrs.kv, "size": f"{p}px", "font": fam}), None))
        return out

    def _text_block(
        self,
        runs,
        *,
        line,
        attrs,
        scale=None,
        bold=False,
        prefix: list[Cell] | None = None,
        indent: int = 0,
        extra=None,
        role: str = "body",
        level: int = 0,
    ) -> list:
        extra = dict(extra or {})
        if attrs.has("shade"):  # grey text: every word of it
            runs = [replace(r, shade=True) for r in runs]
        shaded = [r for r in runs if r.shade and r.text.strip()]
        if self.dark and attrs.has("invert"):  # its band would print black on white in the box's black
            self.n.add("M101", ".invert does nothing inside an inverted box: its text is white on black already",
                       line, "remove .invert here")  # fmt: skip
            attrs = Attrs(attrs.classes - {"invert"}, dict(attrs.kv))
        tracking = self.attr_dots(attrs, "tracking", line, 32) or 0
        leading = self.attr_dots(attrs, "leading", line, 200)
        leading = self.leading if leading is None else leading  # the front matter's spacing: {leading: …}
        raw_indent = str(attrs.kv.get("indent", ""))
        indent_dots = self.attr_dots(attrs, "indent", line, self.W // 2) or 0
        indent_is_columns = raw_indent.isdigit()  # indent=4 means 4 columns; 4px / 2mm are physical
        fam = self.raster_family(attrs, role, runs)
        # render=raster on the printer font at 1x2 or 2x1: its stretched cells, drawn as the printer draws them
        # (a raster font cannot stretch: it would scale evenly)
        emulated = bool(
            fam == "Spleen"
            and attrs.kv.get("render") == "raster"
            and self.stretch(attrs.kv.get("size"))
            and self.family(attrs.kv.get("font") or self.fonts.get(role, "native")).lower() == "native"
            and not any(r.font or r.mono or r.size for r in runs)
        )  # a span's own font or size: raster
        if emulated:
            fam = None
        if fam is not None:
            named = {1: "title", 2: "large", 3: "normal"}.get(level) if role == "title" else None
            fallback = rasterfont.px_for(named or self.size, self.p, 20)  # an unreadable size= falls back to it
            if attrs.kv.get("size"):  # 2x: twice the size the block has without it (a heading's, the body's)
                px = self.raster_px(attrs.kv["size"], fallback, fallback, line)
            else:
                px = rasterfont.px_for(named or self.size, self.p, fallback, self.n, line)
            own = self.family(attrs.kv.get("font") or self.fonts.get(role, "native")).lower() != "native"
            if shaded:
                self.grey_said(min(rasterfont.px_for(r.size, self.p, px) if r.size else px for r in shaded), line)
            return self.raster_block(
                runs,
                fam,
                line=line,
                attrs=attrs,
                px=px,
                bold=bold or attrs.has("bold"),
                extra={**extra, **{k: True for k in ("italic", "underline", "strike") if attrs.has(k)}},
                prefix=prefix,
                indent=indent,
                tracking=tracking,
                leading=leading,  # indent=4: four letters of the block's font (the printer font's look: its columns)
                indent_dots=indent_dots
                * ((self.letter(fam, px) if own else self.p.cell[0]) if indent_is_columns else 1),  # fmt: skip
            )
        if shaded:  # in the printer font's look: 24 dots tall at least
            self.grey_said(self.p.cell[1], line)
        drawn = self.drawn_whole(runs)
        if drawn:  # Thai, Arabic, Devanagari…: letters join, stack or run right to left, so never cell by cell
            scale = scale or self.scale_for(attrs.kv.get("size"), line)
            self.n.add(
                "F301",
                f"glyph {drawn} is not in the printer font: line printed as an image",
                line,
                "keep it (fine) or use a character from the native set",
            )
            return self.raster_block(
                runs,
                "Spleen",  # the printer font's look for the letters it has
                line=line,
                attrs=attrs,
                px=self.p.cell[1] * scale[1],
                printer=scale,
                bold=bold or attrs.has("bold"),
                extra={**extra, **{k: True for k in ("italic", "underline", "strike") if attrs.has(k)}},
                prefix=prefix,
                indent=indent,
                tracking=tracking,
                leading=leading,
                indent_dots=indent_dots * (self.p.cell[0] if indent_is_columns else 1),
            )
        if bold or attrs.has("bold"):
            extra["bold"] = True
        for k in ("italic", "underline", "strike"):
            if attrs.has(k):
                extra[k] = True
        scale = scale or self.scale_for(attrs.kv.get("size"), line)
        self.jagged(scale, line)
        align = attrs.kv.get("align") or next(
            (a for a in ("center", "right", "left", "justify") if attrs.has(a)), self.align
        )
        sizes: dict[str, tuple[int, int]] = {}

        def sized(r: Run) -> tuple[int, int] | None:  # a span's size= as the line's size= maps it (F303, M101)
            if r.size not in sizes:
                own = self.scale_for(r.size, line, scale, span=True)  # one GS ! cannot take: the line's
                self.jagged(own, line)
                sizes[r.size] = own
            return None if sizes[r.size] == scale else sizes[r.size]

        cells = self.cells_from_runs(runs, extra, sized)
        whole = attrs.has("invert") or self.dark  # in an inverted box, its text is white on black
        if any(r.white for r in runs):  # each cell as its run says (a black chat bubble)
            whole = [whole or r.white for r in runs for _ in ([None] if r.text == "\n" else self.text(r.text))]
        cells = self.whiten(cells, whole, line, self.printer_size(scale))
        prefix = self.whiten(prefix or [], attrs.has("invert") or self.dark, line, self.printer_size(scale))  # a
        # list's number, bullet or task box: white as its text
        pw = columns(prefix)
        advance = self.p.cell[0] * scale[0] + self.p.tracking_gap(tracking, scale[0])  # as the printer spaces them
        measure, unit = columns, 1  # columns of the line's size; spans of their own size: dots
        if any(c is not None and c.scale for c in cells):

            def measure(cs: list[Cell]) -> int:
                return sum((2 if c.wide else 1) * self.p.cell[0] * (c.scale or scale)[0]
                           + self.p.tracking_gap(tracking, (c.scale or scale)[0]) for c in cs)  # fmt: skip

            unit = advance
        gutter = indent  # columns at 1x: quote gutters and list indents
        quoted = bool(self.bars_in(gutter))
        drawn_bars = quoted and scale[0] > 1  # a 2x line cannot hold a 1x │: drawn into it as an image
        if drawn_bars:  # the same gutter in wider columns: only as much as it takes, not 2x of it
            indent = -(-indent // scale[0])
        if indent_dots:
            indent += indent_dots if indent_is_columns else round(indent_dots / advance)
        cap = self.W // advance - indent
        if cap - pw < 1:
            self.n.add(
                "L101", "indent and letter spacing leave no room on the line", line, "reduce indent= or tracking="
            )
            cap = pw + 1
        tallest = max([scale[1], *(c.scale[1] for c in cells if c is not None and c.scale)])
        if leading is not None and self.p.cell[1] * tallest + leading > 255:
            self.leading_too_large(leading, tallest, line, own="leading" in attrs.kv)
        lines = self.wrap(cells, (cap - pw) * unit, 0, line, measure, unit)
        rows = []
        for i, lc in enumerate(lines):
            if align == "justify" and i < len(lines) - 1:
                lc = _justify(lc, (cap - pw) * unit, measure, unit)
            lc = [replace(c, ch=" ") if c.ch == KEPT else c for c in lc]  # a kept indent: spaces on paper
            lead = (self.lead(indent, gutter) if not drawn_bars else [Cell(" ")] * indent) + (
                prefix if i == 0 else [Cell(" ")] * pw
            )
            row_align = "left" if align == "justify" else align
            if quoted and row_align != "left":  # centred in the room after the bar, never the bar with it
                free = max(0, (cap - pw) * unit - measure(lc)) // unit
                lead += [Cell(" ")] * (free // 2 if row_align == "center" else free)
                row_align = "left"
            cells_line = lead + lc
            own, line_scale = {c.scale for c in cells_line}, scale
            if len(own) == 1 and None not in own:  # a line all of one span's size: that size is the line's
                line_scale = own.pop()
                cells_line = [replace(c, scale=None) for c in cells_line]
            reason = self.native_ok(cells_line)
            if reason.startswith("glyph"):
                self.n.add(
                    "F301",
                    f"{reason} is not in the printer font: line printed as an image",
                    line,
                    "keep it (fine) or use a character from the native set",
                )
                for c in cells_line:
                    if c.ch != " " and c.ch not in CHECKBOX and not icons.is_icon(c.ch) and not self.em.has_glyph(c.ch):
                        self.n.add("F302", f"glyph {c.ch} is missing in every font: printed as a box", line)
            rows.append(
                TextRow(
                    cells_line,
                    line_scale,
                    row_align,
                    line,
                    native=not reason,
                    reason=reason,
                    tracking=tracking,
                    gap=leading,
                )
            )
        if emulated and not attrs.has("invert") and not drawn_bars:
            return [BitmapRow(self.em.render_row(r, self.W, drawn=True), line, "text", [r]) for r in rows]
        if attrs.has("invert"):
            band = self.band(rows, line)
            self.draw_bars(band.image, gutter, 255)  # white, from edge to edge of the band (its margins too)
            return [band]
        if drawn_bars:
            return [
                BitmapRow(
                    self.draw_bars(self.em.render_row(r, self.W, drawn=True), gutter, 0),
                    line,
                    "text",
                    [self.quoted_view(r, indent, gutter)],
                )
                for r in rows
            ]
        if quoted:  # a span's size= makes a line taller than its │: the bars drawn its whole height, as at 2x
            return [self.tall_quoted(r, gutter) if r.height() > r.scale[1] else r for r in rows]
        return rows

    def grey_said(self, px: int, line: int) -> None:
        """Grey text (.shade) laid out: P301 (its dots never printed yet), and F207 when its letters are smaller
        than imaging.GREY_TEXT_MIN_PX, whose thin strokes lose half their dots."""
        self.untested.add("grey-text")
        if px < imaging.GREY_TEXT_MIN_PX:
            self.n.add("F207", f"grey text at {px}px may fade on paper: half its dots are left out", line,
                       f"use {imaging.GREY_TEXT_MIN_PX}px or more, or bold")  # fmt: skip

    def quoted_view(self, row: TextRow, indent: int, gutter: int) -> TextRow:
        """What the views show for a quoted line wider than 1x (its bars drawn into it): its letters at 1x after
        the bars; with spans of their own size, every letter at its size (the line's letters at the line's)."""
        cells = row.cells[indent:]
        if row.mixed():
            cells = [c if c.scale else replace(c, scale=row.scale) for c in cells]
        return replace(row, cells=[*self.lead(gutter), *cells], scale=(1, 1), align="left")

    def tall_quoted(self, row: TextRow, gutter: int) -> BitmapRow:
        """A quoted line taller than its 1x │ (a span's own size): printed as an image with the quote bars drawn
        from its top to its foot; the views show its letters as they are, the bars on each of their lines."""
        bare = replace(row, cells=[replace(c, ch=" ") if c.ch == QUOTE_BAR else c for c in row.cells])
        return BitmapRow(self.draw_bars(self.em.render_row(bare, self.W, drawn=True), gutter, 0), row.line, "text",
                         [row])  # fmt: skip

    def band(self, rows: list[TextRow], line: int) -> BitmapRow:
        """Continuous inverted band (GS B leaves spaces white, so it goes raster)."""
        m = int(self.p.get("raster.invert_margin_dots", 4))
        imgs = [self.em.render_row(r, self.W, drawn=True).convert("L") for r in rows]
        out = imaging.vstack(imgs, self.W, "L", margin=m)
        view = [_as_paper(r) for r in rows]
        return BitmapRow(ImageOps.invert(out).convert("1", dither=Image.NONE), line, "band", view)

    # ------------------------------------------------------------ blocks
    def run(self) -> list:
        rows: list = [FeedRow(int(self.p.get("margins.top_dots", 24))), *self.blocks(self.doc.blocks, 0)]
        feed = int(self.p.get("margins.feed_after_dots", 96))
        tear_at = None
        if self.p.get("marks", "none") in ("tear", "both"):  # printed so that the feed leaves it on the tear bar
            tear_at = max(0, feed - min(feed, max(1, int(self.p.get("margins.tear_dots", 40)))))  # 1 dot after it
        rows.append(FeedRow(feed, mark="tear", tear_at=tear_at))
        self.white_said()
        self.glyphs_said()
        return rows

    def blocks(self, blocks, indent: int) -> list:
        """Blocks one under the other, the block gap between them (none before a paragraph's next lines): the
        document's, and the ones inside a ::: block."""
        rows: list = []
        gap = self.block_gap
        for b in blocks:
            out = self.block(b, indent)
            if not out:
                continue
            if rows and not (isinstance(b, Paragraph) and b.follows):
                rows.append(FeedRow(gap))
            rows += out
        return rows

    @contextlib.contextmanager
    def narrow(self, width: int, within: str = ""):
        """Lays out as if the paper were `width` dots wide (inside a box or a column): text wraps, objects fit and %
        sizes are of that width. A QR code there is part of the box's image, so it is sized as an image (qr.native
        off). within: "column" when a wider room is the fix a problem suggests (a QR squeezed in a column)."""
        saved = self.p, self.W, self.cols, self.bars, self.within
        qr = {**(self.p.get("qr") or {}), "native": False}
        self.p = replace(self.p, width_dots=width, data={**self.p.data, "qr": qr})
        self.W, self.cols, self.bars, self.within = width, self.p.columns, (), within
        try:
            yield
        finally:
            self.p, self.W, self.cols, self.bars, self.within = saved

    def block(self, b, indent: int) -> list:
        rows = self._block(b, indent)
        a = getattr(b, "attrs", None)
        if a is not None and a.has("shade") and not _greyed(b):  # a box, a table and columns say it themselves
            self.n.add("M101", "'.shade' does nothing here: it greys text, a box's inside and table cells", b.line,
                       "put it on a paragraph, a ```text block or [words]{.shade}")  # fmt: skip
        if a is None or not rows:
            return rows
        if isinstance(b, ImageBlock) or (isinstance(b, Fence) and (b.kind or "").lower() == "image"):
            return rows  # images turn their source (Layout.turn): the paper width applies after the turn
        for name in IMAGE_ONLY:  # mirror= is not a key of other blocks: the parser already said "unknown key"
            if a.has(name) or (name in a.kv and name != "mirror"):
                self.n.add("M101", f"'{name}' works on images only: it does nothing here", b.line, "remove it")
        if isinstance(b, Div) and b.attrs.has("box") and getattr(rows[0], "kind", "") == "box":
            return rows  # a box turns itself (Layout.box): placed as written, the quote bars upright
        if isinstance(b, Div) and b.attrs.has("columns") and any(isinstance(r, BitmapRow) and r.columns
                                                                and r.columns.turned for r in rows):  # fmt: skip
            return rows  # turned columns are a turned label already: rotate= and .flip ignored (columns_orientation)
        raws = [r for r in rows if isinstance(r, RawRow)]  # bytes cannot be turned: sent after the turned block
        rows = [r for r in rows if not isinstance(r, RawRow)]
        if not rows:
            return raws
        if a.has("flip") and not a.kv.get("rotate") and all(isinstance(r, TextRow) and r.native for r in rows):
            for r in rows:
                r.upside_down = True
            return [*reversed(rows), *raws]
        ang = self.angle(a, b.line)
        if self.upright and ang % 360 in (90, 270):
            return [*rows, *raws]  # turned with the rest of its column, along its height (along_column)
        return [self.rotate(rows, ang, a, b.line), *raws] if ang % 360 else [*rows, *raws]

    def angle(self, attrs, line: int, image: bool = False) -> float:
        """rotate= (clockwise, like CSS; any angle, B102 when not a right angle) or .flip (180), in degrees. An
        image turned by any angle is fitted to the paper whole (I110 says when its corners make it smaller)."""
        rot = attrs.kv.get("rotate")
        if not rot:
            return 180.0 if attrs.has("flip") else 0.0
        try:
            ang = float(rot)
            if not math.isfinite(ang):  # nan, inf: no turn PIL can draw (it raised)
                raise ValueError
        except ValueError:
            self.n.add("M101", not_a_value("rotate", rot, "not turned"), line, "0, 90, 180, 270 or degrees")
            return 0.0
        if ang % 90 and not image:
            self.n.add("B102", f"rotate={ang:g}: slanted strokes look jagged at {self.p.dpi} dpi", line,
                       "prefer 90/180/270")  # fmt: skip
        return ang

    def compose(self, rows) -> Image.Image:
        return self.stacked([preview.row_image(r, self.p, self.em, drawn=True) for r in rows], self.W)

    def rotate(self, rows, ang: float, attrs, line: int) -> BitmapRow:
        pics = [preview.row_image(r, self.p, self.em, drawn=True) for r in rows]
        im = self.stacked(pics, self.W)
        codes = _code_spans(rows, pics)
        keep, darks = _stacked_rects(rows, pics, "keep"), _stacked_rects(rows, pics, "dark")
        box = ImageOps.invert(im).getbbox()
        if box:
            im = im.crop(
                (max(0, box[0] - 4), max(0, box[1] - 4), min(im.width, box[2] + 4), min(im.height, box[3] + 4))
            )
            codes = tuple((a - max(0, box[1] - 4), b - max(0, box[1] - 4), k) for a, b, k in codes)
            dx, dy = -max(0, box[0] - 4), -max(0, box[1] - 4)
            keep, darks = _moved(keep, dx, dy), _moved(darks, dx, dy)
        size = im.size
        im = im.rotate(
            -ang,
            expand=True,
            fillcolor=255,  # minus: clockwise, like CSS
            resample=Image.NEAREST if ang % 90 == 0 else Image.BICUBIC,
        )
        keep, darks = self.turned_rects(keep, size, ang, line), _turned_rects(darks, size, ang) or ()
        if im.width > self.W:
            self.n.add(
                "L104",
                f"rotated block is {im.width} dots wide: cropped to {self.W}",
                line,
                "shorten the lines or use rotate=90/270",
            )
            cut = (im.width - self.W) // 2
            im = im.crop((cut, 0, cut + self.W, im.height))
            keep, darks = _moved(keep, -cut, 0), _moved(darks, -cut, 0)
        align = attrs.kv.get("align") or next((x for x in ("left", "right", "center") if attrs.has(x)), "center")
        bw = im.point(lambda v: 0 if v < 128 else 255).convert("1", dither=Image.NONE)
        marks = tuple(sorted({u for r in rows if isinstance(r, BitmapRow) for u in r.untested}))  # P301 stays
        spans = _turned_spans(codes, bw.height, ang)
        at = max(0, {"left": 0, "right": self.W - bw.width}.get(align, (self.W - bw.width) // 2))
        return BitmapRow(imaging.place(bw, self.W, align), line, "rotated", untested=marks, code_spans=spans,
                         keep=_moved(keep, at, 0), dark=_moved(darks, at, 0))  # fmt: skip

    def _block(self, b, indent: int) -> list:
        if isinstance(b, Heading):
            h = self.p.get(f"native.headings.h{min(b.level, 3)}", {"scale": [1, 1], "bold": True})
            scale = tuple(h["scale"])
            scale = self.scale_for(b.attrs.kv["size"], b.line, scale) if "size" in b.attrs.kv else scale
            return self.text_block(
                b.runs,
                line=b.line,
                attrs=b.attrs,
                scale=scale,
                bold=h.get("bold", True),
                indent=indent,
                role="title",
                level=b.level,
            )
        if isinstance(b, Paragraph):
            return self.text_block(b.runs, line=b.line, attrs=b.attrs, indent=indent)
        if isinstance(b, ListBlock):
            return self.list_block(b, indent)
        if isinstance(b, Quote):  # the children wrap QUOTE_GUTTER columns in; the bar goes in the first of them
            outer = self.bars
            self.bars = (*outer, indent)
            try:
                return [r for c in b.children for r in self.block(c, indent + QUOTE_GUTTER)]
            finally:
                self.bars = outer
        if isinstance(b, Divider):
            return self.char_divider(b, indent) if "char" in b.attrs.kv else [self.divider(b)]
        if isinstance(b, Fence):
            return self.fence(b, indent)
        if isinstance(b, ImageBlock):
            return self.image(b.src, b.attrs, b.line, b.alt)
        if isinstance(b, Table):  # a chart, or rows from a data= file: charts.py
            return charts.table_block(self, b, indent) if charts.claims(b) else self.table(b, indent)
        if isinstance(b, Div):
            if b.attrs.has("columns"):
                return self.columns(b, indent)
            if b.attrs.has("box"):
                return self.box(b, indent)
            takes = BLOCK_TAKES
            if b.attrs.has("column"):  # a column outside columns: what it holds, one block under the other
                self.n.add("M101", "::: {.column} outside :::: {.columns}: its blocks print one under the other",
                           b.line, "put the columns in :::: {.columns} … ::::")  # fmt: skip
                takes = (takes[0] | COLUMN_TAKES[0], takes[1] | COLUMN_TAKES[1])  # said once, by the line above
            self.idle(b.attrs, b.line, takes, "on a ::: block without .box",
                      "::: {.box} draws a frame around blocks (docs/guides/layout.md)")  # fmt: skip
            return self.blocks(b.children, indent)  # a ::: block bobina does not draw: what it holds, as it is
        return []

    def list_block(self, b: ListBlock, indent: int) -> list:
        rows = []
        n = b.start
        numw = len(f"{b.start + len(b.items) - 1}.")
        for it in b.items:
            if it.task is not None:
                if self.done == "plain":
                    prefix = [Cell(c) for c in ("[x] " if it.task else "[ ] ")]
                else:
                    prefix = [Cell("☑" if it.task else "☐", wide=True), Cell(" ")]
            elif b.ordered:
                prefix = [Cell(c) for c in f"{n}.".rjust(numw) + " "]
            else:
                prefix = [Cell("•"), Cell(" ")]
            n += 1
            pw = columns(prefix)
            strike = it.task is True and self.done == "strike"  # a done task: its first paragraph struck
            first = False  # the item's first paragraph, every line of it (after an inner line's {…} too): one path
            for k, child in enumerate(it.children):
                if isinstance(child, Paragraph) and (k == 0 or (first and child.follows)):
                    first = True
                    self.item_text_attrs(child)
                    rows += self.text_block(
                        child.runs,
                        line=child.line,
                        attrs=child.attrs,
                        prefix=prefix if k == 0 else None,
                        indent=indent if k == 0 else indent + pw,
                        extra={"strike": strike},
                    )
                else:  # a loose paragraph or any other block: laid out as a block of its own, never struck
                    first = False
                    rows += self.block(child, indent + pw)
        return rows

    def item_text_attrs(self, p: Paragraph) -> None:
        """rotate= and .flip do nothing on the first text of a list item (it is laid out with its bullet): M101."""
        idle = [x for x, on in (("rotate=", "rotate" in p.attrs.kv), (".flip", p.attrs.has("flip"))) if on]
        if idle:
            self.n.add("M101", f"{' and '.join(idle)} {'does' if len(idle) == 1 else 'do'} nothing on a list item's "
                       "text", p.line, "a {…} line after the list turns the whole list")  # fmt: skip

    def divider(self, b) -> BitmapRow:
        """A drawn line across the paper. font= and size= do nothing on it (a character's line is char=), nor does
        anything else it does not take (M101)."""
        a = b.attrs
        typed = [k for k in ("font", "size") if k in a.kv]
        if typed:
            said = " and ".join(f"{k}=" for k in typed)
            self.n.add("M101", f"{said} {'does' if len(typed) == 1 else 'do'} nothing on a drawn divider: "
                       f'--- {{char="-" {typed[0]}=…}} repeats a character', b.line, DIVIDER_HINT)  # fmt: skip
            a = Attrs(a.classes, {k: v for k, v in a.kv.items() if k not in typed})
        self.idle(a, b.line, DIVIDER_TAKES, "on a drawn divider", DIVIDER_HINT)
        style = next((s for s in DIVIDER_STYLES if b.attrs.has(s)), "solid")
        given = str(b.attrs.kv.get("thickness", 2))
        t = int(given) if given.isdigit() else 2
        if not given.isdigit():
            self.n.add("M101", not_a_value("thickness", given, "2 dots, the default"), b.line, "dots: thickness=3")
        elif t < int(self.p.get("raster.min_stroke_dots", 2)):
            self.n.add("B101", f"divider thickness {t} prints broken", b.line, "use thickness=2")
        return BitmapRow(imaging.divider(self.W, style, t), b.line, "divider")

    def char_divider(self, b, indent: int) -> list:
        """--- {char="="}: the character repeated to fill the line (the paper's, a box's, a column's, a quote's), as
        a line of text in the block's font: font= and size= on it, else the body's. How many fit is found by laying
        the line out, so any font, size, tracking=, indent= or quote bar counts."""
        a, line = b.attrs, b.line
        given = self.text(str(a.kv["char"]))  # a value from data: its text
        chars = _characters(given)
        ch = next((c for c in chars if not c.isspace()), "")
        if len(chars) != 1 or not ch:
            then = f'"{ch}" repeated' if ch else "a drawn line"
            self.n.add("M101", not_a_value("char", f'"{given}"', then), line,
                       'one character: char="=" (any, as char="─" or char="·")')  # fmt: skip
        if not ch:
            return [self.divider(replace(b, attrs=Attrs(a.classes, {k: v for k, v in a.kv.items() if k != "char"})))]
        drawn = [f".{s}" for s in DIVIDER_STYLES if a.has(s)] + [f"{k}=" for k in ("thickness",) if k in a.kv]
        if drawn:
            self.n.add("M101", f"{' and '.join(drawn)} and char= on one divider: char= repeats the character, "
                       f"{' and '.join(drawn)} {'does' if len(drawn) == 1 else 'do'} nothing", line,
                       'choose one: --- {.dashed} draws a line, --- {char="="} repeats a character')  # fmt: skip
        attrs = Attrs(
            a.classes - set(DIVIDER_STYLES), {k: v for k, v in a.kv.items() if k not in ("char", "thickness")}
        )

        def lay(n: int) -> list:
            return self.text_block([Run(ch * n)], line=line, attrs=attrs, indent=indent)

        def fits(n: int) -> bool:  # on one line: no word cut to fill lines (said or not: cut_words)
            before = self.cut_words
            _rows, said = self.probe(lambda: lay(n))
            return self.cut_words == before and not any(x.code == "L101" for x in said)

        lo, hi = 1, self.W + 1  # lo fits (or nothing does), hi does not: a character is a dot wide at least
        while hi - lo > 1:
            mid = (lo + hi) // 2
            lo, hi = (mid, hi) if fits(mid) else (lo, mid)
        return lay(lo)

    # ------------------------------------------------------------ boxes (::: {.box})
    def idle(self, a: Attrs, line: int, takes: tuple, where: str, hint: str) -> None:
        """The classes and keys bobina knows that a ::: block does not take, said once (M101). Unknown ones: the
        parser; the images' own ones: block()."""
        from .parser import DIV_CLASSES, DIV_KEYS, KNOWN_CLASSES, KNOWN_KEYS

        classes, keys = takes
        names = [f".{c}" for c in sorted(a.classes & (KNOWN_CLASSES | DIV_CLASSES) - classes - set(IMAGE_ONLY))]
        names += [f"{k}=" for k in sorted(a.kv) if k in KNOWN_KEYS | DIV_KEYS and k not in keys | set(IMAGE_ONLY)]
        if names:
            self.n.add("M101", f"{', '.join(names)} {'does' if len(names) == 1 else 'do'} nothing {where}", line, hint)

    def box(self, d: Div, indent: int) -> list:
        """A frame around blocks (::: {.box}). What it holds is laid out at the width inside the frame by the usual
        engine, then drawn with the frame, its title and its grey as one image: the frame's sides share the rows
        with the text, so the text inside is drawn too (in the printer font's look, the same dots). Never wider
        than the room it has, and always 4 letters inside: a frame too thick for its box is made thinner, and where
        there is no room for even the thinnest one (boxes deep in boxes) the blocks print without it. The frame and
        the room beside it take whole letters, so the text stays on the paper's grid (a full box holds 30 of the
        32 letters of 58 mm). rotate= and .flip turn the box here, before it is placed and the quote bars drawn."""
        a, line = d.attrs, d.line
        self.idle(a, line, BOX_TAKES, "on a box", BOX_HINT)
        if not d.children:
            self.n.add("L115", "an empty box: only its frame prints", line,
                       "put what it frames between its ::: lines; room to write in: a line of &nbsp; each")  # fmt: skip
        cw, ch = self.p.cell
        raw = str(a.kv.get("title", ""))
        title = " ".join(self.text(raw).split())
        how = a.kv.get("title-style", "border")
        if how not in TITLE_STYLES:
            self.n.add("M101", not_a_value("title-style", how, "border, the default"), line, "border, inside or band")
            how = "border"
        if "title-style" in a.kv and not title:
            self.n.add("M101", f"title-style={how} with no title=: nothing to place", line, 'title="TABLE 4"')
        room = self.W - indent * cw
        least = _box_least(cw)
        if room < least:
            self.n.add("L111", f"no room for a box here ({room // cw} letters, a box needs {least // cw}): what it "
                       "holds prints without its frame", line, "fewer boxes inside each other here")  # fmt: skip
            head = [Paragraph(line=line, runs=[Run(raw, bold=True)])] if title else []
            return self.blocks([*head, *d.children], indent)
        drawn = [s for s in BOX_LINES if a.has(s)]
        style = drawn[0] if drawn else "solid"
        if len(drawn) > 1:
            self.n.add("M101", f"{' '.join('.' + s for s in drawn)}: a box has one line, .{style} is used", line,
                       "keep one of .solid .dashed .dotted .double")  # fmt: skip
        t = self.attr_dots(a, "thickness", line, 12)
        t = 2 if t is None else t
        if t < int(self.p.get("raster.min_stroke_dots", 2)):
            self.n.add("B101", f"box thickness {t} prints broken", line, "use thickness=2")
        t = max(1, t)
        width = self.box_width(a, line, room)
        asked = t
        while t > 2 and 2 * _box_side(t, style, cw) + 4 * cw > width:  # 4 letters inside, whatever the line
            t -= 1
        if style == "double" and 2 * _box_side(t, style, cw) + 4 * cw > width:  # a small cell: one line
            self.n.add("M101", f".double: no room for two lines in a {width // cw}-letter box, one is drawn", line,
                       "a wider box")  # fmt: skip
            style = "solid"
        if t < asked:
            self.n.add("M101", f"thickness={a.kv['thickness']}: no room for that line in a {width // cw}-letter "
                       f"box, {t} dots used", line, "a wider box, or a thinner line")  # fmt: skip
        dark = a.has("invert")  # all black, frame and room too; what it holds white
        if dark and self.dark:
            self.n.add("M101", ".invert does nothing on a box inside an inverted box: it is white on black already",
                       line, "remove .invert here")  # fmt: skip
            dark = False
        if dark and a.has("shade"):
            self.n.add("M101", ".shade does nothing on an inverted box: it is black", line, "remove .shade")
        if dark and (drawn or "thickness" in a.kv):
            names = [*(f".{s}" for s in drawn), *(["thickness="] if "thickness" in a.kv else [])]
            self.n.add("M101", f"{' '.join(names)}: an inverted box has no line to draw, it is black to its edges",
                       line, f"remove {' '.join(names)}")  # fmt: skip
        corner, asked_r = self.box_corner(a, line)
        stroke = 3 * t if style == "double" else t
        side = _box_side(t, style, cw)
        kids = d.children
        role = self.family(self.fonts.get("title", "native"))  # fonts: title: draws a box's title (else the body)
        named = {} if role.lower() == "native" else {"font": role}
        if title and how == "inside":  # the first line inside, bold: a paragraph like any other, it wraps
            kids = [Paragraph(line=line, attrs=Attrs(set(), dict(named)), runs=[Run(raw, bold=True)]), *kids]
        on_border = bool(title) and how == "border"
        top = max(0, (ch - stroke) // 2) if on_border else 0  # the title sits across the top line, never clipped
        title_y = max(0, top + stroke // 2 - ch // 2)
        ang = self.angle(a, line) % 360
        ftop = 0 if dark else top  # where the shape the corners cut starts: an inverted box is black from its top

        turned = bool(self.tall_max) and ang % 180 != 90  # in a turned label: its codes fit what is left of it

        def lay(inner: int, spare: int = 0) -> tuple:
            """What the box holds, laid out `inner` dots wide; in a turned label, `spare` dots of its height left
            for the room its corners take."""
            outer, was_dark, was_lost = self.tall_max, self.dark, self.dark_lost
            try:
                with self.narrow(inner):
                    self.dark = False  # the band is the box's own: in an inverted box it prints the other way round
                    self.reversed = was_dark  # (its title black on paper: not made heavy)
                    band = (self.text_block([Run(raw)], line=line, attrs=Attrs({"invert", "center"}, dict(named)),
                                            bold=True) if title and how == "band" else [])  # fmt: skip
                    self.reversed = False
                    band_pics = [preview.row_image(r, self.p, self.em, drawn=True) for r in band]
                    band_im = self.stacked(band_pics, self.W) if band else None
                    if outer and ang % 180 != 90:  # in a turned label: what the frame, its room and a border or
                        above = max(top + stroke + (band_im.height if band_im else 0) + BOX_ROOM,  # band title
                                    title_y + ch + 2 if on_border else 0)  # fmt: skip
                        self.tall_max = max(1, outer - above - BOX_ROOM - stroke - spare)  # take off (turned 90:
                        # its width), and the room its corners take
                    self.dark, self.dark_lost = was_dark or dark, was_lost and not dark  # its own tiles: kept here
                    rows = self.blocks(kids, 0)
                    raws = [r for r in rows if isinstance(r, RawRow)]
                    rows = [r for r in rows if not isinstance(r, RawRow)]
                    pics = [preview.row_image(r, self.p, self.em, drawn=True) for r in rows]
                    body = self.stacked(pics, inner) if any(not isinstance(r, FeedRow) for r in rows) else None
            finally:
                self.tall_max, self.dark, self.dark_lost, self.reversed = outer, was_dark, was_lost, False
            return band, band_pics, band_im, rows, raws, pics, body

        def geometry(band_h: int, edges, body_h: int, pads: tuple[int, int, int]) -> tuple[int, int]:
            """(where the body starts, the box's height) with `pads` more room: above what it holds, below it, and
            black above a band title's letters; `edges`: its blank rows above and below (None: it holds nothing)."""
            y = top + stroke + (band_h + pads[2] if band_h else 0)
            if edges is None:
                return y, y + BOX_ROOM + pads[0] + pads[1] + stroke
            under = title_y + ch + 2 - y - edges[0] if on_border else 0  # clear of a border title's letters
            y += max(2, BOX_ROOM - edges[0], under) + pads[0]
            return y, y + body_h + max(2, BOX_ROOM - edges[1]) + pads[1] + stroke

        def clear(band_im, body, side: int, qrs: list) -> tuple:
            """How the corners fit: (the room added above and below what the box holds and above its band title's
            letters, the corners' reach, the box's height, whether its ink keeps CORNER_ROOM inside the line). A
            chamfer or round corner takes the radius asked, or half the box (one a few dots short grows to take
            it); then the room grows a dot at a time (arithmetic only) until each corner of the ink's box, and of
            the band's letters, is inside: at most CORNER_ROOM_MOST. A pill's ends grow with that room. A QR
            (`qrs`, _qr_inks) keeps 4 modules of white between its ink and a corner's line, its quiet zone."""
            edges = _blank_edges(body) if body is not None else None
            ink = ImageOps.invert(body.convert("L")).getbbox() if body is not None else None
            letters = band_im.convert("L").getbbox() if band_im is not None else None  # white on the black band
            band_h, body_h = (band_im.height if band_im is not None else 0), (body.height if body is not None else 0)
            d, pads = stroke + CORNER_ROOM, (0, 0, 0)
            hh = geometry(band_h, edges, body_h, pads)[1] - ftop
            short = 2 * min(asked_r, width // 2) - hh
            if corner != "pill" and 0 < short <= ch // 2:  # a box a little taller, not a smaller corner
                pads = ((short + 1) // 2, short // 2, 0)
            k = min(asked_r, width // 2, (hh + sum(pads)) // 2)

            def reach(hh: int) -> int:
                return min(width, hh) // 2 if corner == "pill" else k

            def inside(box, x0: int, y0: int, hh: int, dd: int = d, sides: bool = True) -> list[bool]:  # (its top
                return [
                    all(
                        imaging.corner_inside(width, hh, corner, reach(hh), x0 + x, y0 + yy - ftop, dd, sides)
                        for x in (box[0], box[2] - 1)
                    )
                    for yy in (box[1], box[3] - 1)
                ]  # corners, its bottom ones)

            fits = True
            while ink or letters:
                y, height = geometry(band_h, edges, body_h, pads)
                hh = height - ftop
                ok = inside(ink, side, y, hh) if ink else [True, True]
                for q in qrs:  # a QR: 4 modules from the diagonal or the arc (its quiet zone; the sides: as before)
                    clear_q = inside(q, side, y, hh, max(d, stroke + 4 * q[4]), False)
                    ok = [ok[0] and clear_q[0], ok[1] and clear_q[1]]
                up = inside(letters, side, top + stroke + pads[2], hh) if letters else [True, True]
                if all(ok) and all(up):
                    break
                if max(pads) >= CORNER_ROOM_MOST:
                    fits = False
                    break
                pads = (pads[0] + (not ok[0]), pads[1] + (not ok[1] or (not ink and not up[1])), pads[2] + (not up[0]))
            height = geometry(band_h, edges, body_h, pads)[1]
            return pads, reach(height - ftop), height, fits

        if not corner:
            laid = lay(width - 2 * side)
            pads, reach, height, fits = (0, 0, 0), 0, 0, True
        else:  # laid out apart (trial) until it fits its corners, then its problems said once
            more = 0
            if corner == "pill" and width - 2 * (side + cw) >= 4 * cw:  # a letter more of room at a pill's round
                plain = self.trial(lambda: lay(width - 2 * side))[0][6]  # ends, unless it costs the text a line (or
                less = self.trial(lambda: lay(width - 2 * (side + cw)))[0][6]  # a code its size): then the room
                more = int(_tall(plain) == _tall(less))  # above and below keeps the text clear of the ends
            spare, first = 0, None
            for _ in range(12):
                at = side + more * cw
                laid, said = self.trial(lambda at=at, s=spare: lay(width - 2 * at, s))
                qrs = _qr_inks(laid[3], laid[5])
                first = min((q[4] for q in qrs), default=0) if first is None else first
                pads, reach, height, fits = clear(laid[2], laid[6], at, qrs)
                if turned and sum(pads) > spare:  # the room the corners take comes out of the label's height
                    spare = sum(pads)
                elif qrs and (not fits or max(pads[:2]) > ch // 2) and width - 2 * (at + cw) >= 4 * cw:
                    more += 1  # a QR further in, smaller: its quiet zone clear of the corners
                else:
                    break
            self.hear(said)
            side += more * cw
            used = min((q[4] for q in qrs), default=0)
            if qrs and used < first:
                self.n.add("Q103", f"QR in a box with corner={corner}: module reduced to {used}, its quiet zone clear "
                           "of the corners", line, "a square box, or corner=round radius=small")  # fmt: skip
        inner = width - 2 * side
        band, band_pics, band_im, rows, raws, pics, body = laid
        if corner and corner != "pill" and reach < asked_r and "radius" in a.kv:  # the default: made to fit
            limit = "width" if width // 2 <= (height - ftop) // 2 else "height"
            self.n.add("M101", f"radius={a.kv['radius']} is more than half the box's {limit}: {reach} dots used",
                       line, "a smaller radius=, or corner=pill: ends as round as the box is tall")  # fmt: skip
        if not fits and corner == "pill":
            lines = sum(1 for r in rows if not isinstance(r, FeedRow))
            self.n.add("M101", f"corner=pill around {lines} lines: its ends come too close to the text", line,
                       "corner=round keeps the text clear; or less in the box")  # fmt: skip
        elif not fits:
            self.n.add("M101", f"corner={corner}: what the box holds is too tall to keep clear of its corners", line,
                       "corner=round with a smaller radius=, a wider box, or less in it")  # fmt: skip
        codes = _code_spans(rows, pics)
        keep, darks = _stacked_rects(rows, pics, "keep"), _stacked_rects(rows, pics, "dark")
        if raws:
            self.n.add("M101", "a ```raw block cannot go inside a box: its bytes are sent after the box", raws[0].line,
                       "put the raw block after the ::: line that closes the box")  # fmt: skip
        y = top + stroke
        parts = []
        tops = _tops(band_pics, y + pads[2]) if band_im is not None else []  # each row's top (a box cut in pieces)
        if band_im is not None:  # black from side to side of the frame, the title centred in it
            black = Image.new("L", (width - 2 * stroke, band_im.height + pads[2]), 0)
            black.paste(band_im, (side - stroke, pads[2]))  # (its letters lower: clear of the corners)
            parts.append((black, stroke, y))
            y += black.height
        shade_top = y
        if body is not None:  # BOX_ROOM of white between the ink and the frame, above and below
            lead, trail = _blank_edges(body)
            under = title_y + ch + 2 - y - lead if on_border else 0  # and clear of a border title's letters
            y += max(2, BOX_ROOM - lead, under) + pads[0]  # (and clear of the corners)
            parts.append((body, side, y))
            codes = tuple((y + a, y + b, k) for a, b, k in codes)
            keep, darks = _moved(keep, side, y), _moved(darks, side, y)
            tops += _tops(pics, y)
            y += body.height + max(2, BOX_ROOM - trail) + pads[1]
        else:
            y += BOX_ROOM + sum(pads)
        height = y + stroke
        if not corner:
            im = Image.new("L", (width, height), 255) if dark else imaging.frame(width, height, style, t, top)
            im = im.convert("L")
            for part, x, py in parts:
                im.paste(part, (x, py))
        else:  # what it holds first, then the line over it: a corner's diagonal or arc crosses the room
            im = Image.new("L", (width, height), 255)
            for part, x, py in parts:
                im.paste(part, (x, py))
            if a.has("shade") and not dark:  # the grey before the line: kept 2 dots inside it, all along the corners
                grey = imaging.shade(im, (stroke + 2, shade_top + 2, width - stroke - 2, height - stroke - 2))
                im = Image.composite(grey, im, _corner_area(width, height, ftop, corner, reach, stroke + 2))
            if not dark:
                line_im = imaging.cornered_frame(width, height, style, t, top, corner, reach)
                im = ImageChops.darker(im, line_im.convert("L"))
        if a.has("shade") and not dark and not corner:  # the whole inside, 2 dots clear of the frame; the halo: off
            # the letters
            im = imaging.shade(im, (stroke + 2, shade_top + 2, width - stroke - 2, height - stroke - 2))
        shown = (self.border_title(im, title, line, top, stroke, title_y, dark or self.dark, reach)
                 if on_border else "")  # fmt: skip
        if dark:  # one black band from edge to edge, no white between its blocks; a band title stays as it is
            plain, im = im, ImageOps.invert(im)
            for part, x, py in parts[:1] if band_im is not None else ():
                im.paste(part, (x, py))
            for rect in keep:  # each code's white tile, laid out with its quiet zone (code_tile): black on white
                im.paste(plain.crop(rect), rect[:2])
            if keep:
                self.n.add("Q114", "a code in an inverted box prints black on white, in its white margin, so it scans",
                           line, "put it outside the box for an unbroken band")  # fmt: skip
            keep, darks = [], [(0, 0, width, height)]
            if corner:  # its corners print white: black from side to side only between them, and above and below
                darks = [(reach, 0, width - reach, height), (0, ftop + reach, width, height - reach)]  # them
                darks = [r for r in darks if r[2] > r[0] and r[3] > r[1]]
        if corner:  # nothing outside the shape: its corners stay paper (an inverted box's too)
            im = Image.composite(im, Image.new("L", im.size, 255), _corner_area(width, height, ftop, corner, reach))
        if ang:
            exact = Image.NEAREST if ang % 90 == 0 else Image.BICUBIC
            size = im.size
            im = im.rotate(-ang, expand=True, fillcolor=255, resample=exact)
            codes = _turned_spans(codes, im.height, ang)
            keep, darks = self.turned_rects(keep, size, ang, line), _turned_rects(darks, size, ang) or []
            if im.width > room:
                self.n.add("L104", f"turned box is {im.width} dots wide: cropped to {room}", line,
                           "a narrower box, or rotate=90/270 of a short one")  # fmt: skip
                cut = (im.width - room) // 2
                im = im.crop((cut, 0, cut + room, im.height))
                keep, darks = _moved(keep, -cut, 0), _moved(darks, -cut, 0)
        self.align_word(a, line)
        if a.kv.get("align") == "justify":  # spreads text; a box is only placed
            self.n.add("M101", "align=justify", line, "left, center or right")
        align = self.object_align(a, "left")

        def place(w: int) -> int:  # where a box w dots wide starts on the paper: on a letter when it can
            free = room - w
            return indent * cw + {"left": 0, "center": free // cw // 2 * cw, "right": free}[align]

        full = Image.new("L", (self.W, im.height), 255)
        full.paste(im, (place(im.width), 0))
        full = self.draw_bars(full, indent, 0)  # after the turn: the bars stay upright, beside the box
        marks = {u for r in [*band, *rows] if isinstance(r, BitmapRow) for u in r.untested} | {"box"}
        marks |= {"inverted-box"} if dark else set()
        marks |= {"box-corners"} if corner else set()
        lead = "".join(c.ch for c in self.lead(indent))
        left = min(place(im.width), indent * cw + room - width) // cw  # where it is, as far as it fits standing
        view = Boxed([*band, *rows], inner, left, width // cw, shown, style, lead, ang,
                     tuple(tops) if not ang and len(tops) == len(band) + len(rows) else (), invert=dark,
                     corner=corner)  # fmt: skip
        at = place(im.width)
        return [BitmapRow(_bw(full), line, "box", untested=tuple(sorted(marks)), box=view, code_spans=codes,
                          keep=_moved(keep, at, 0), dark=_moved(darks, at, 0)), *raws]  # fmt: skip

    def box_corner(self, a: Attrs, line: int) -> tuple[str, int]:
        """corner=chamfer|round|pill of a box ("": square, the default) and the reach radius= asks for, in dots:
        small, medium (the default), large (CORNER_RADII), 2mm, 16px or 16 (dots). A pill's ends are as tall as the
        box, so it takes no radius=; radius= without corner= does nothing (M101 for each)."""
        given = a.kv.get("corner")
        corner = "" if given is None else str(given).strip().lower()
        if corner and corner not in imaging.CORNERS:
            self.n.add("M101", not_a_value("corner", given, "square corners, the default"), line,
                       "chamfer, round or pill")  # fmt: skip
            corner = ""
        medium = self.p.mm_to_dots(CORNER_RADII["medium"])
        if "radius" not in a.kv:
            return corner, medium if corner else 0
        if given is None:
            self.n.add("M101", "radius= does nothing without corner=", line, "corner=round radius=2mm")
        elif not corner:  # corner= given, but not a value it takes (said above): square corners, no radius
            self.n.add("M101", "radius= does nothing without corner=chamfer or round", line, "corner=round radius=2mm")
        if corner == "pill":
            self.n.add("M101", "radius= does nothing on corner=pill: its ends are half circles as tall as the box",
                       line, "corner=round radius=large")  # fmt: skip
        if corner in ("", "pill"):
            return corner, 0
        text = str(a.kv["radius"]).strip().lower().replace(",", ".")
        if text in CORNER_RADII:
            return corner, self.p.mm_to_dots(CORNER_RADII[text])
        n, unit = _length(text) or (None, "%")
        if n is None or unit == "%":
            self.n.add("M101", not_a_value("radius", a.kv["radius"], "medium, the default"), line, CORNER_HINT)
            return corner, medium
        dots = self.p.mm_to_dots(n) if unit == "mm" else round(n)
        if dots <= 0:  # square corners, as asked: said, as corner= then does nothing
            self.n.add("M101", f"radius={a.kv['radius']}: square corners; leave out corner=", line,
                       "corner=round radius=small")  # fmt: skip
            return "", 0
        return corner, dots

    def box_width(self, a: Attrs, line: int, room: int) -> int:
        """width= of a box, of the room it has (a quote's or a list's is narrower than the paper): full, half,
        third, 50%, 16ch (letters), or 30mm and dots. In whole letters, the room when absent, never more (M101
        when asked), never less than _box_least (4 letters inside)."""
        cw = self.p.cell[0]
        given = a.kv.get("width")
        w = room
        if given is not None:
            text = str(given).strip().lower().replace(",", ".")
            letters = COLUMN_CH_RE.fullmatch(text)
            pct = re.fullmatch(r"(\d+(?:\.\d+)?)%", text)
            if letters:  # the body's letters, in as many whole printer columns as hold them
                w = self.ch_columns(math.floor(float(letters.group(1)))) * cw
            elif text in FRACTIONS:
                w = int(room * FRACTIONS[text])
            elif pct:
                w = int(room * float(pct.group(1)) / 100)
            else:
                w = self.object_width(given, line, BOX_WIDTH_HINT) or room
            if w > room:
                self.n.add("L118", f"width={given}: wider than the {self.said_letters(room // cw)} letters there are, "
                           "the box takes them",
                           line, "width=full, or less")  # fmt: skip
                w = room
        least = _box_least(cw)
        if w // cw * cw < least:
            self.n.add("L118", f"width={given}: a box needs {self.said_letters(least // cw)} letters "
                       f"({self.said_letters(4)} inside)", line, BOX_WIDTH_HINT)  # fmt: skip
        return max(least, w // cw * cw)

    def border_title(self, im: Image.Image, title: str, line: int, top: int, stroke: int, y: int,
                     white: bool = False, reach: int = 0) -> str:  # fmt: skip
        """The title across a box's top line (its letters from `y` down), centred, bold in the printer font's look,
        the line cut around it (half a letter each side); longer than the line holds: cut with … (L109). white: the
        box prints white on black (an inverted box, or one in it), so its letters are heavy (whiten). reach: how far
        its corners go along the line (corner=), kept clear with a letter more. Returns it as printed."""
        cw = self.p.cell[0]
        if self.title_font():
            return self.raster_title(im, title, line, top, stroke, y, white, reach)
        most = max(1, (im.width - 2 * max(3 * cw, reach + cw)) // cw)  # three letters of line each side, as the
        # views draw ┌─ TITLE ─┐ (a box is whole letters wide)
        if columns([Cell(c, wide=is_wide(c)) for c in title]) > most:
            self.n.add("L109", f'title "{title[:40]}" is longer than the border holds ({most} letters): cut with …',
                       line, "title-style=band or title-style=inside wrap a long title into lines")  # fmt: skip
            title = fit_columns(title, most - 1).rstrip() + "…"
        cells = [Cell(c, bold=True, wide=is_wide(c)) for c in title]
        if white:
            cells = self.whiten(cells, True, line, self.printer_size((1, 1)))
        drawn = self.em.line_image(cells, drawn=True)
        x, gap = (im.width - drawn.width) // 2, cw // 2
        im.paste(255, (x - gap, top, x + drawn.width + gap, top + stroke))
        im.paste(0, (x, y), ImageOps.invert(drawn))  # its ink only: nothing under it is wiped
        return title

    def title_font(self) -> str | None:
        """The family a box's title is drawn in, in a document set in a raster font: its title font (fonts: title:),
        else its body font; None: the printer font."""
        for role in ("title", "body"):
            fam = self.family(self.fonts.get(role, "native"))
            if fam.lower() != "native":
                return fam
        return None

    def raster_title(self, im: Image.Image, title: str, line: int, top: int, stroke: int, y: int, white: bool,
                     reach: int) -> str:  # fmt: skip
        """border_title in the document's font (title_font), bold, as tall as the printer font's line it replaces
        (the largest size whose line fits its 24 dots), cut with … at the same room (L109, in its letters)."""
        cw, ch = self.p.cell
        fam = str(self.title_font())
        ref = rasterfont.resolve(fam, True) or rasterfont.resolve("Atkinson Hyperlegible", True)  # (F203: font_path)
        px = ch
        while px > rasterfont.PX_MIN and sum(rasterfont.load(ref.path, px).getmetrics()) > ch:
            px -= 1
        path = self.font_path(fam, True, px, line)
        heavy = white and self.p.invert_bold(px)  # white on black: made heavy, as whiten does
        if heavy:
            self.white_note(f"{px}px", line)
            if "bold" not in path.lower():
                self.untested.add("inverted-bold")
        room = im.width - 2 * max(3 * cw, reach + cw)
        fallback = rasterfont.resolve("DejaVu Sans").path
        cm = rasterfont.cmap(path)

        def toks(text: str) -> list[rasterfont.Tok]:  # letters the font lacks: another script's font, as in text
            parts = (self.script_parts(text, path, fallback, line, text)
                     if cm and any(ord(c) not in cm for c in text if not c.isspace()) else [(text, path)])  # fmt: skip
            return [rasterfont.Tok(t, p, px, bold=True, heavy=heavy) for t, p in parts]

        def wide(text: str) -> int:
            return sum(t.width() for t in toks(text))

        if wide(title) > room:
            most = max(1, room // self.letter(fam, px))
            self.n.add("L109", f'title "{title[:40]}" is longer than the border holds ({most} letters): cut with …',
                       line, "title-style=band or title-style=inside wrap a long title into lines")  # fmt: skip
            while len(title) > 1 and wide(title.rstrip() + "…") > room:
                title = title[:-1]
            title = title.rstrip() + "…"
        line_toks = toks(title)
        asc = max(t.font.getmetrics()[0] for t in line_toks)
        tall = max(asc + t.font.getmetrics()[1] for t in line_toks)
        pics = [rasterfont.draw_tok(t, asc, tall) for t in line_toks]
        drawn = Image.new("L", (sum(p.width for p in pics), max(p.height for p in pics)), 255)
        at = 0
        for pic in pics:
            drawn.paste(pic.convert("L"), (at, 0))
            at += pic.width
        x, gap = (im.width - drawn.width) // 2, cw // 2
        im.paste(255, (x - gap, top, x + drawn.width + gap, top + stroke))
        im.paste(0, (x, max(0, y + (ch - drawn.height) // 2)), ImageOps.invert(drawn))
        return title

    # ------------------------------------------------------------ columns (:::: {.columns})
    def columns(self, d: Div, indent: int) -> list:
        """Columns side by side (:::: {.columns}; each ::: {.column} in it is one, left to right). Each column is laid
        out at its width by the usual engine, then a row of columns is drawn side by side as one image (the text in
        them in the printer font's look, as in a box). Widths are whole letters, so the text keeps the paper's grid:
        width=40% is of the text room (the room less the gaps: 40% and 60% fill it), 12ch letters, 30mm and dots as
        many letters as fit, auto (the default) shares what is left; never wider than the room. wrap=nowrap (the
        default) keeps one row and squeezes the content (text wraps, codes and images shrink: Q101 when a QR gets
        too small to scan); wrap=wrap starts a new row with a column that does not fit (column_rows), wrap-reverse
        puts each new row above the one before (L110 says when a column moves). orientation=vertical lays them out
        along the roll instead, a label read sideways (columns_turned)."""
        a, line = d.attrs, d.line
        self.idle(a, line, COLUMNS_TAKES, "on :::: {.columns}", COLUMNS_HINT)
        turned = self.columns_orientation(a, line, indent) == "vertical"
        cols = [c for c in d.children if isinstance(c, Div)]  # the parser made each child a column
        cw = self.p.cell[0]
        room = (self.W - indent * cw) // cw
        if not cols:
            return []
        if room < 1:
            self.n.add("L111", "no room for columns here (not a letter left): what they hold prints one under the "
                       "other", line, "fewer quotes, lists or boxes around the columns")  # fmt: skip
            return self.blocks([b for c in cols for b in c.children], indent)
        wrap = a.kv.get("wrap", "nowrap")
        if wrap not in WRAPS:
            self.n.add(
                "M101",
                not_a_value("wrap", wrap, "nowrap, the default"),
                line,
                "nowrap (squeezed side by side: the default), wrap or wrap-reverse",
            )
            wrap = "nowrap"
        valign = self.valign(a, line, "top")
        gap = self.column_gap(a, line)
        rule = self.column_rule(a, line)
        for c in cols:
            self.idle(c.attrs, c.line, COLUMN_TAKES, "on a column", COLUMN_HINT)
        asked = [self.column_width(c) for c in cols]
        aligns = [self.valign(c.attrs, c.line, valign) for c in cols]
        outer, self.wrapping = self.wrapping, wrap != "nowrap"
        if turned:
            lost, self.dark_lost = self.dark_lost, self.dark_lost or self.dark  # turned: their tiles are not kept
            try:
                return self.columns_turned(cols, asked, aligns, gap, wrap, a, line, rule)
            finally:
                self.wrapping, self.dark_lost = outer, lost
        try:
            rows = self.column_rows(cols, asked, room, gap, wrap, line)
            if wrap == "wrap-reverse":
                rows.reverse()
            out: list = []
            for row in rows:
                if out:
                    out.append(FeedRow(self.block_gap))
                out += self.column_row([cols[i] for i in row], [asked[i] for i in row], [aligns[i] for i in row],
                                       indent, room, gap, a, line, rule)  # fmt: skip
        finally:
            self.wrapping = outer
        return out

    def valign(self, a: Attrs, line: int, default: str) -> str:
        """valign=top|middle|bottom (center is middle, as CSS says it), or `default`."""
        given = a.kv.get("valign")
        if given is None:
            return default
        if given in VALIGNS:
            return VALIGNS[given]
        self.n.add("M101", not_a_value("valign", given, "the default"), line, "top, middle or bottom")
        return default

    def column_rule(self, a: Attrs, line: int) -> tuple[str, int] | None:
        """rule=solid|dashed|dotted on columns: (the line, its thickness in dots) drawn in the middle of each gap
        between them, as tall as their row (across a turned label); thickness= 2 dots by default (thinner: B101).
        None: no line (rule=none too). .divided, a value it does not take, thickness= alone: M101, no line."""
        if a.has("divided"):
            self.n.add("M101", ".divided is not a class columns take: no line between them", line, RULE_HINT)
        given = a.kv.get("rule")
        if given is None:
            if "thickness" in a.kv:
                self.n.add("M101", "thickness= does nothing without rule=: no line between the columns", line,
                           RULE_HINT)  # fmt: skip
            return None
        style = str(given).strip()
        if style == "none":
            return None
        if style not in RULES:
            self.n.add("M101", not_a_value("rule", given, "no line between the columns"), line, RULE_HINT)
            return None
        t = self.attr_dots(a, "thickness", line, 12)
        t = 2 if t is None else t
        if t < int(self.p.get("raster.min_stroke_dots", 2)):
            self.n.add("B101", f"column rule thickness {t} prints broken", line, "use thickness=2")
        return style, max(1, t)

    def draw_rules(self, im: Image.Image, views: list[Column], rule: tuple[str, int] | None, at: int,
                   top: int = 0, tall: int = 0) -> bool:  # fmt: skip
        """The rule between columns (`views`: where each is, left to right): a line in the middle of each gap,
        `tall` dots from `top` (0: the whole of `im`: across a turned label), dashed and dotted as a divider is.
        Columns with no gap between them (gap=0, or none left) get no line: it would cross their letters (M101,
        said at line `at`). Whether a line was drawn."""
        if not rule:
            return False
        style, t = rule
        tall = tall or im.height - top
        line = ImageOps.invert(imaging.divider(tall, style, t, pad=0).rotate(90, expand=True).convert("L"))
        cw, drawn = self.p.cell[0], False
        for before, after in itertools.pairwise(views):
            end, start = before.left * cw + before.inner, after.left * cw
            if start - end < t:
                self.n.add("M101", f"rule={style}: no gap between the columns, so no line (it would cross their "
                           "letters)", at, "gap=1ch or more makes room for it")  # fmt: skip
                continue
            im.paste(0, ((end + start) // 2 - t // 2, top), line)
            drawn = True
        return drawn

    def column_gap(self, a: Attrs, line: int) -> int:
        """gap= on columns, in whole letters: 1ch (the default), 0, 2ch; 3mm, a % of the paper and dots as the
        nearest whole letters."""
        given = a.kv.get("gap")
        if given is None:
            return self.ch_columns(1)  # 1ch, as gap=1ch
        text = str(given).strip().lower().replace(",", ".")
        if m := COLUMN_CH_RE.fullmatch(text):  # letters of the body: as many printer columns as hold them
            return self.ch_columns(math.floor(float(m.group(1))))
        if re.fullmatch(r"0+(?:\.0*)?(?:mm|px|dots|%)?", text):
            return 0
        dots, _ = self.trial(lambda: self.object_width(given, line, GAP_HINT))  # said below, as gap=
        if dots is None:
            self.n.add("M101", not_a_value("gap", given, "a gap of one column"), line, GAP_HINT)
            return self.ch_columns(1)
        return round(dots / self.p.cell[0])

    def column_width(self, c: Div) -> int | float | None:
        """A column's width=: letters (12ch; 30mm and dots as many as fit), a share of the text room (40%, half), or
        None: auto (absent, auto, or unreadable: M101)."""
        given = c.attrs.kv.get("width")
        if given is None or given == "auto":
            return None
        if given != given.lower():
            self.n.add("M101", f"width={given}: values are lowercase", c.line,
                       f"write width={given.lower()} (the column shares what is left until then)")  # fmt: skip
            return None
        w = self.column_units(given, _NativeInk(self), c.line)
        if isinstance(w, int) and COLUMN_CH_RE.fullmatch(given.replace(",", ".")):  # 12ch: the body's letters
            return self.ch_columns(w)
        return w

    def row_widths(self, asked: list, room: int, gap: int) -> tuple[list[int], int, int]:
        """The letters each column of a row gets: (widths, the gap used, the letters the widths ask for). A share is
        of the text room (column_shares: 40% and 60% fill it exactly), letters as asked, and the auto columns share
        what is left (the first ones get a letter more). Asked for more than there is, the widths shrink in
        proportion, each auto column keeping a letter. A gap too wide for one letter per column gets narrower."""
        n = len(asked)
        g = gap if n == 1 else min(gap, max(0, (room - n) // (n - 1)))
        text = max(n, room - g * (n - 1))
        got = self.column_shares(list(asked), text)
        fixed = [k for k, w in enumerate(got) if w is not None]
        autos = [k for k, w in enumerate(got) if w is None]
        need = sum(got[k] for k in fixed) + len(autos)
        if need > text:
            for k, w in zip(fixed, _shrink([got[k] for k in fixed], text - len(autos)), strict=True):
                got[k] = w
        left = text - sum(got[k] for k in fixed)
        for j, k in enumerate(autos):
            got[k] = left // len(autos) + (1 if j < left % len(autos) else 0)
        return [max(1, w) for w in got], g, need

    def column_rows(self, cols: list[Div], asked: list, room: int, gap: int, wrap: str, line: int,
                    tall: int | None = None) -> list[list[int]]:  # fmt: skip
        """Which columns go on each row, top to bottom: all on one row (wrap=nowrap), or, with wrap=wrap, a new row
        from the first column that does not fit beside the ones before it: their widths ask for more letters than
        there are, or a column's content does not fit the width it would get (content_fits). L110 says each new
        row. More columns than letters (1 each and the gaps) never stand side by side: the rest go on new rows.
        Turned columns (tall: the label's height in dots) start a new label instead, after this one."""
        n = len(cols)
        most = max(1, (room + gap) // (1 + gap))
        row = "label" if tall else "row"
        if wrap == "nowrap":
            rows = [list(range(i, min(n, i + most))) for i in range(0, n, most)]
            if len(rows) > 1:
                self.n.add("L110", f"{n} columns do not fit across {self.said_letters(room)} letters, even of one "
                           f"letter each: the ones after column {most} print on new {row}s", line,
                           "fewer columns, or gap=0")  # fmt: skip
            return rows
        rows, cur = [], []
        for i in range(n):
            why = self.row_misfit(cols, asked, [*cur, i], room, gap, tall) if cur else ""
            if not why:
                cur.append(i)
                continue
            rows.append(cur)
            cur = [i]
            if tall:
                where = "a new label, " + ("after this one" if wrap == "wrap" else "before this one")
            else:
                where = "a new row of columns, " + ("under them" if wrap == "wrap" else "above them")
            fix = ("a smaller gap= keeps" if why.startswith("the gap") else "smaller widths or a smaller gap= keep"
                   if why.startswith("the widths and the gap") else "smaller widths keep")  # fmt: skip
            self.n.add("L110", f"column {i + 1} does not fit beside column {i} ({why}): it starts {where}",
                       cols[i].line, f"wrap=nowrap keeps the columns side by side, squeezed; {fix} them on one "
                       f"{row}")  # fmt: skip
        rows.append(cur)
        return rows

    def row_misfit(self, cols: list[Div], asked: list, idx: list[int], room: int, gap: int,
                   tall: int | None = None) -> str:  # fmt: skip
        """Why these columns do not fit side by side in `room` letters ("" when they do)."""
        L = self.said_letters  # noqa: N806 - said in the body's letters
        widths, _, need = self.row_widths([asked[i] for i in idx], room, gap)
        between = gap * (len(idx) - 1)  # the gap asked for, as CSS flex-wrap keeps it: one too wide moves a column
        if need + between > room and (need > room or all(asked[i] is None for i in idx)):
            if need <= room:
                return (f"the gap of {L(gap)} letter{'s' if L(gap) != 1 else ''} between {len(idx)} columns leaves "
                        f"{L(max(0, room - between))} of the {L(room)} letters for them")  # fmt: skip
            return f"the widths ask for {L(need + between)} of the {L(room)} letters"
        if need + between > room:
            return (f"the widths and the gap of {L(gap)} letter{'s' if L(gap) != 1 else ''} ask for "
                    f"{L(need + between)} of the {L(room)} letters")  # fmt: skip
        for i, w in zip(idx, widths, strict=True):
            alone = self.row_widths([asked[i]], room, gap)[0][0]  # what it gets on a row of its own
            if not self.content_fits(cols[i], w, alone, tall):
                return f"{'its' if i == idx[-1] else f'column {i + 1}'} content does not fit in {L(w)} letters"
        return ""

    def content_fits(self, col: Div, w: int, alone: int, tall: int | None = None) -> bool:
        """Whether a column's content fits w letters: laid out at that width it has no problem of being squeezed
        (SQUEEZED: its longest word cut, a QR below the smallest module that scans, a table narrowed, an image
        given in mm or dots made smaller, a turned block cropped, …) that it does not have at `alone`, the width it
        would get on a row of its own, as well: a column squeezed even there gains nothing by moving, so it stays.
        Turned columns (tall: the label's height in dots) must also be no taller than the label, unless even alone
        they are."""

        if tall is None:
            return self.column_squeezed(col, w) <= self.column_squeezed(col, alone)

        def high(letters: int) -> bool:
            return self.column_height(col, letters, tall)[0] > tall

        squeezed = self.column_height(col, w, tall)[1] <= self.column_height(col, alone, tall)[1]
        return squeezed and (not high(w) or high(alone))

    def column_squeezed(self, col: Div, letters: int) -> frozenset:
        """The SQUEEZED problems a standing column has laid out at `letters` (a trial: nothing drawn)."""
        cache = self.__dict__.setdefault("_squeezed", {})
        key = (id(col), letters, self.tall_max)
        if key not in cache:
            _, said = self.probe(lambda: self.laid_column(col, letters, pictures=False))
            cache[key] = frozenset({x.code for x in [*said, *said.check_only]} & SQUEEZED)
        return cache[key]

    def column_height(self, col: Div, letters: int, tall: int) -> tuple[int, frozenset]:
        """A column of a turned label `tall` dots high, laid out at `letters` as a trial: (its height in dots, the
        SQUEEZED problems it has)."""
        cache = self.__dict__.setdefault("_heights", {})
        key = (id(col), letters, tall)
        if key not in cache:

            def build() -> int:
                _, _, pics = self.laid_column(col, letters, tall)
                return sum(im.height for im in pics if im is not None)

            height, said = self.probe(build)
            cache[key] = (height, frozenset({x.code for x in [*said, *said.check_only]} & SQUEEZED))
        return cache[key]

    def laid_column(self, col: Div, letters: int, tall: int | None = None, pictures: bool = True,
                    length: int | None = None):  # fmt: skip
        """A column laid out `letters` wide by the usual engine, its codes no taller than `tall` (a turned label's
        height): (its rows, the raw ones apart; its raw rows; each row's picture, None for a row that draws nothing,
        when `pictures`). What column_row, the trials and turned_label draw from. A column of text turned 90 or 270
        (_along) is laid out along its height instead: lines `length` dots long (the paper's room when None)."""
        ang = _along(col) if tall is None else 0
        if ang:
            row = self.along_column(col, ang, length or self.W, letters * self.p.cell[0], trim=length is None)
            return ([row], [], [row.image] if pictures else []) if row else ([], [], [])
        outer = self.tall_max
        self.tall_max = outer if tall is None else tall  # nested in a turned label, its codes still fit it
        try:
            with self.narrow(letters * self.p.cell[0], "column"):
                rows = self.blocks(col.children, 0)
                raws = [r for r in rows if isinstance(r, RawRow)]
                rows = [r for r in rows if not isinstance(r, RawRow)]
                pics = [preview.row_image(r, self.p, self.em, drawn=True) for r in rows] if pictures else []
        finally:
            self.tall_max = outer
        return rows, raws, pics

    def along_column(self, col: Div, ang: float, length: int, room: int | None, trim: bool = False) -> BitmapRow | None:
        """A column's text turned 90 or 270 as a whole, laid out along the column: its lines `length` dots long (the
        height of the tallest other column, so the text runs beside it; more lines when it is longer), turned. The
        picture is `length` tall (where a line starts and ends kept: .center and .right too) and as wide as the
        lines' ink, cropped to the column's `room` dots (L104: an auto column is made wide enough, along_widths;
        None: not cropped; its last lines go, the first stay). trim: no column beside it gives a length: the
        picture only as long as its ink, as rotate= draws it.
        Grey text shows in the views as braille of its letters filled in. None: no ink."""
        with self.narrow(length, "column"):
            outer, self.upright = self.upright, True
            try:
                rows = [r for r in self.blocks(col.children, 0) if not isinstance(r, RawRow)]
            finally:
                self.upright = outer
            pics = [preview.row_image(r, self.p, self.em, drawn=True) for r in rows]
        im = self.stacked(pics, length)
        box = ImageOps.invert(im).getbbox()
        if not box:
            return None
        x0, x1 = (box[0], box[2]) if trim else (0, im.width)
        im = im.crop((x0, box[1], x1, box[3])).rotate(-ang, expand=True, fillcolor=255, resample=Image.NEAREST)
        if room is not None and im.width > room:
            auto = col.attrs.kv.get("width", "auto") == "auto"
            self.n.add("L104", f"turned text is {im.width} dots wide, its column {room}: cropped", col.line,
                       "shorter text or a smaller size=" if auto else "width=auto lets the column grow to hold it, or "
                       "shorter text")  # fmt: skip
            cut = im.width - room if ang == 90 else 0  # turned clockwise, its first line is on the right
            im = im.crop((cut, 0, cut + room, im.height))
        marks = tuple(sorted({u for r in rows if isinstance(r, BitmapRow) for u in r.untested}))
        grey = any(c.shade for r in rows if isinstance(r, TextRow) for c in r.cells) or any(
            c.shade for r in rows if isinstance(r, BitmapRow) for t in r.text_rows or () for c in t.cells
        )
        if grey:
            from .view import braille

            view = braille(im.filter(ImageFilter.MinFilter(3)), self.p.cell)
        return BitmapRow(_bw(im), col.line, "rotated", untested=marks, view=view if grey else None)

    @staticmethod
    def stacked(pics: list, width: int) -> Image.Image:
        """Row pictures one under the other, `width` dots wide (mode L)."""
        return imaging.vstack([im.convert("L") for im in pics if im is not None], width, "L")

    def probe(self, build) -> tuple:
        """trial(), and what it judged (a font's size, said once) forgotten: the layout that prints says it."""
        judged = set(self._judged)
        try:
            return self.trial(build)
        finally:
            self._judged = judged

    def said_widths(self, asked: list, room: int, gap: int, a: Attrs, line: int, row: str,
                    content: bool = False) -> tuple[list[int], int]:  # fmt: skip
        """row_widths (the widths and the gap used), saying a gap with no room and widths asking for more letters
        than there are (L118); `row` is what wrap=wrap would move a column to: a row, or a turned label. content:
        the widths are what the content needs (length=auto), so the content is what asks for too much."""
        widths, g, need = self.row_widths(asked, room, gap)
        n = len(asked)
        L = self.said_letters  # noqa: N806 - said in the body's letters
        if g < gap:
            one = f"{L(1)} letter{'s' if L(1) != 1 else ''}"
            said = f"gap={a.kv['gap']}" if "gap" in a.kv else f"the gap ({one}, the default)"
            self.n.add("L118", f"{said}: no room for it between {n} columns in {L(room)} letters, {L(g)} used", line,
                       "a smaller gap=, or fewer columns")  # fmt: skip
        part = sum(w for w in asked if isinstance(w, float))
        if need + g * (n - 1) > room and content and part > 1:
            self.n.add("L118", f"the columns' % widths add up to {part:.0%}, more than the label: each narrowed to "
                       f"{' + '.join(str(L(w)) for w in widths)}", line, "smaller % widths: 100% at most")  # fmt: skip
        elif need + g * (n - 1) > room and content:
            self.n.add("L118", f"the columns' content needs {L(need + g * (n - 1))} letters, more than the "
                       f"{TURNED_MOST_MM} mm ({L(room)} letters) a label can have: each narrowed to "
                       f"{' + '.join(str(L(w)) for w in widths)}", line, "less text or smaller sizes"
                       + ("" if self.wrapping else ", or wrap=wrap for a label of its own"))  # fmt: skip
        elif need + g * (n - 1) > room and any(w is not None for w in asked):
            move = "" if self.wrapping else f", or wrap=wrap to move a column that does not fit to a new {row}"
            self.n.add("L118", f"the columns' widths ask for {L(need + g * (n - 1))} of the {L(room)} letters: each "
                       f"narrowed to {' + '.join(str(L(w)) for w in widths)}", line,
                       "smaller width=" + move)  # fmt: skip
        return widths, g

    def column_row(self, cols: list[Div], asked: list, aligns: list[str], indent: int, room: int, gap: int,
                   a: Attrs, line: int, rule: tuple[str, int] | None = None) -> list:  # fmt: skip
        """One row of columns as one image across the paper: each column laid out at its width, placed by valign=
        (by its ink: middle centres it on the tallest column's ink), the quote bars beside them."""
        cw = self.p.cell[0]
        along = [_along(c) for c in cols]
        beside = any(along) and not all(along)  # text turned along a column, beside others: as long as they are tall
        if beside:
            asked = self.along_widths(cols, asked, along, room, gap)
        widths, g = self.said_widths(asked, room, gap, a, line, "row")
        parts, raws, rects = [None] * len(cols), [], [None] * len(cols)
        length = None
        for k in sorted(range(len(cols)), key=lambda k: bool(along[k])):  # the others first: their height
            if along[k] and beside and length is None:
                length = max((p[3] for p, on in zip(parts, along, strict=True) if not on), default=0) or None
            rows, raw, pics, im, lead, h, keep = self.column_part(cols[k], widths[k], length if along[k] else None)
            raws += raw
            parts[k] = (rows, im, lead, h, _code_spans(rows, pics))
            rects[k] = (keep, _stacked_rects(rows, pics, "dark"))
        if beside:  # the turned text runs from the top of the others' ink to its foot: the white above it is theirs
            above = min((p[2] for p, on in zip(parts, along, strict=True) if not on and p[3]), default=0)
            for k in (k for k in range(len(cols)) if along[k] and parts[k][1] is not None):
                rows, im, _, h, codes = parts[k]
                parts[k] = (rows, imaging.vstack([Image.new("L", (im.width, above), 255), im], im.width, "L")
                            if above else im, above, im.height, codes)  # fmt: skip
        if raws:
            self.n.add("M101", "a ```raw block cannot go inside a column: its bytes are sent after the columns",
                       raws[0].line, "put the raw block after the line of colons that closes the columns")  # fmt: skip
        inked = [(lead, h) for _, _, lead, h, _ in parts if h > 0]
        if not inked:
            return raws
        top, tall = min(lead for lead, _ in inked), max(h for _, h in inked)
        ys = []
        for (_, _, lead, h, _), va in zip(parts, aligns, strict=True):
            at = top + {"top": 0, "middle": (tall - h) // 2, "bottom": tall - h}[va]
            ys.append(at - lead if h else 0)  # only the white above a column's ink goes past the top
        height = max(top + tall, *(y + im.height for (_, im, _, h, _), y in zip(parts, ys, strict=True) if h))
        full = Image.new("L", (self.W, height), 255)
        x, views, keep, darks = indent * cw, [], (), ()
        for (rows, im, _, h, _), w, y, va, (k, dk) in zip(parts, widths, ys, aligns, rects, strict=True):
            if h:
                full.paste(im, (x, y))
                keep, darks = keep + _moved(k, x, y), darks + _moved(dk, x, y)
            views.append(Column(rows, w * cw, x // cw, max(0, y), va))
            x += (w + g) * cw
        if rule:  # as tall as the row's lines, ascender to descender (not their ink: one short line read as ":")
            boxes = [(max(0, y), y + im.height - self.trailing_gap(rows))
                     for (rows, im, _, h, _), y in zip(parts, ys, strict=True) if h]  # fmt: skip
            above, foot = min(top, *(b[0] for b in boxes)), max(top + tall, *(b[1] for b in boxes))
            top, tall = above, min(foot, height) - above
        ruled = self.draw_rules(full, views, rule, line, top, tall)
        full = self.draw_bars(full, indent, 0)
        marks = {u for rows, *_ in parts for r in rows if isinstance(r, BitmapRow) for u in r.untested} | {"columns"}
        marks |= {"column-rules"} if ruled else set()
        lead = "".join(c.ch for c in self.lead(indent))
        view = Columned(views, lead, rule=rule[0] if ruled and rule else "")
        spans = tuple((y + a, y + b, k) for (*_, codes), y in zip(parts, ys, strict=True) for a, b, k in codes)
        return [BitmapRow(_bw(full), line, "columns", untested=tuple(sorted(marks)), columns=view, code_spans=spans,
                          keep=keep, dark=darks), *raws]  # fmt: skip

    def trailing_gap(self, rows: list) -> int:
        """The leading after the last line of a column's rows (the dots below its descender), 0 when it does not end
        in a line of the printer font."""
        last = rows[-1] if rows else None
        if isinstance(last, TextRow):
            return self.em.row_height(last) - self.em.ch * last.height()
        return 0

    def column_part(self, col: Div, w: int, length: int | None = None) -> tuple:
        """A column laid out `w` letters wide (laid_column) and drawn: (rows, raw rows, pictures, its image or None
        when it draws nothing, the white rows above its ink, its ink's height, its codes' white tiles)."""
        rows, raw, pics = self.laid_column(col, w, length=length)
        im = self.stacked(pics, w * self.p.cell[0]) if any(not isinstance(r, FeedRow) for r in rows) else None
        lead, trail = _blank_edges(im) if im is not None else (0, 0)
        if _along(col):
            lead, trail = 0, 0  # turned text: its picture is the column's length, where its lines start kept
        keep = _stacked_rects(rows, pics, "keep")
        if keep:  # a code's white tile is part of it, never white to leave out
            lead, trail = min(lead, *(r[1] for r in keep)), min(trail, *(im.height - r[3] for r in keep))
        return rows, raw, pics, im, lead, 0 if im is None else im.height - lead - trail, keep

    def along_widths(self, cols: list[Div], asked: list, along: list, room: int, gap: int) -> list:
        """The widths asked, with each auto column of turned text (along_column) as few letters as hold its turned
        lines beside the others. The wider it is, the narrower and taller the others, so the fewer lines it needs:
        the least width that holds them, found by halving (trials), the most the others leave it when none does
        (along_column crops it, L104)."""
        cw = self.p.cell[0]
        est, n = list(asked), len(cols)
        for k in (k for k, on in enumerate(along) if on and asked[k] is None):
            hi = max(1, room - min(gap, max(0, (room - n) // max(1, n - 1))) * (n - 1) - (n - 1))
            lo = max(1, min(hi, -(-self.p.cell[1] // cw)))  # one line of the printer font

            def holds(t: int, k: int = k) -> bool:
                trial = [t if i == k else w for i, w in enumerate(est)]
                widths = self.row_widths(trial, room, gap)[0]
                hs = [self.probe(lambda i=i, w=widths[i]: self.column_part(cols[i], w)[5])[0]
                      for i in range(n) if not along[i]]  # fmt: skip
                length = max(hs, default=0) or self.W
                row = self.probe(lambda: self.along_column(cols[k], along[k], length, None))[0]
                return row is None or row.image.width <= widths[k] * cw

            while lo < hi:
                mid = (lo + hi) // 2
                lo, hi = (lo, mid) if holds(mid) else (mid + 1, hi)
            est[k] = lo
        return est

    def columns_orientation(self, a: Attrs, line: int, indent: int) -> str:
        """orientation= on columns: horizontal (the default: across the paper) or vertical (along the roll, a label
        read sideways: columns_turned). Said: length= on columns that do not turn; rotate=90/270 on standing ones,
        which turns their picture and is rarely what is meant (L113); rotate= and .flip on turned ones, which are
        ignored (block() does not turn the label again)."""
        given = a.kv.get("orientation", "horizontal")
        if given not in ("horizontal", "vertical"):
            self.n.add("M101", not_a_value("orientation", given, "across the paper, the default"), line,
                       "horizontal (across the paper: the default) or vertical (along the roll)")  # fmt: skip
            given = "horizontal"
        if given == "vertical" and indent:  # a quote's bar or a list's indent cannot follow a turned label
            self.n.add("M101", "orientation=vertical: only columns outside quotes and lists turn", line,
                       "move the columns out of the quote or list")  # fmt: skip
            given = "horizontal"
        if given != "vertical" and "length" in a.kv:
            self.n.add("M101", f"length={a.kv['length']} does nothing on columns across the paper", line,
                       "orientation=vertical lays them out along the roll, length= long")  # fmt: skip
        rot = a.kv.get("rotate")
        if given == "vertical":
            for name, on in ((f"rotate={rot}", rot is not None), (".flip", a.has("flip"))):
                if on:
                    self.n.add("M101", f"orientation=vertical already turns the label: {name} ignored", line,
                               f"remove {name.split('=')[0] + ('=' if '=' in name else '')}")  # fmt: skip
            return given
        try:
            quarter = rot is not None and float(rot) % 180 == 90
        except ValueError:
            quarter = False  # angle() says it
        if quarter:
            self.n.add("L113", f"rotate={rot} turns the picture of the columns as they stand across the paper", line,
                       "orientation=vertical lays them out along the roll instead: a label read sideways, 72 mm "
                       "long unless length= says")  # fmt: skip
        return given

    def columns_turned(self, cols: list[Div], asked: list, aligns: list[str], gap: int, wrap: str, a: Attrs,
                       line: int, rule: tuple[str, int] | None = None) -> list:  # fmt: skip
        """Columns along the roll (orientation=vertical): a label length= long (72 mm by default; auto: as long as
        the columns' content needs) and as tall as the paper is wide, read sideways. Its widths share the label's
        length as standing columns share the paper's width; each column is laid out at its width by the usual
        engine and placed by valign= within the label's height; then the label is turned 90 degrees clockwise, like
        a turned table: its top on the right of the paper, its first column printed first. With wrap=wrap a column
        that does not fit (the widths, or its content too tall for the label) starts a new label after this one
        (wrap-reverse: before it, L110); content taller than the label otherwise goes on in more labels."""
        tall, cw = self.W, self.p.cell[0]
        most = self.p.mm_to_dots(TURNED_MOST_MM) // cw
        length = self.label_length(a, line)
        if length is None:
            asked = [self.column_need(c) if w is None else w for c, w in zip(cols, asked, strict=True)]
            room = min(most, self.auto_room(cols, asked, gap))
        else:
            room = length // cw
        labels = self.column_rows(cols, asked, room, gap, wrap, line, tall)
        if wrap == "wrap-reverse":
            labels.reverse()
        out: list = []
        for idx in labels:
            sub, mine = [cols[i] for i in idx], [asked[i] for i in idx]
            here = room if length is not None or len(idx) == len(cols) else min(most, self.auto_room(sub, mine, gap))
            if out:
                out += self.between_labels(line)
            out += self.turned_label(sub, mine, [aligns[i] for i in idx], here, gap,
                                     length or here * cw, a, line, auto=length is None, rule=rule)  # fmt: skip
        return out

    def between_labels(self, line: int) -> list:
        """What parts two turned labels on the paper, so one is seen to end: 3 mm, a dashed line across, 3 mm."""
        gap = self.p.mm_to_dots(LABEL_GAP_MM)
        return [FeedRow(gap), BitmapRow(imaging.divider(self.W, "dashed", 2, pad=0), line, "divider"), FeedRow(gap)]

    def label_length(self, a: Attrs, line: int) -> int | None:
        """length= of turned columns, in dots along the roll: 72mm (the default, 575 dots at 203 dpi), 7.2cm, 480 or
        480dots (dots), or None for auto. Never shorter than a letter, never longer than TURNED_MOST_MM (L118 says
        what is used; M101 a value it cannot read)."""
        default = self.p.mm_to_dots(TURNED_LENGTH_MM)
        given = a.kv.get("length")
        if given is None:
            return default
        text = str(given).strip().replace(",", ".")
        if text != text.lower():
            self.n.add("M101", f"length={given}: values are lowercase", line, f"write length={text.lower()}")
            text = text.lower()
        if text == "auto":
            return None
        m = re.fullmatch(r"(\d+(?:\.\d+)?)(mm|cm|px|dots)?", text)
        dots = 0
        if m:
            n, unit = float(m.group(1)), m.group(2)
            dots = self.p.mm_to_dots(n * 10 if unit == "cm" else n) if unit in ("mm", "cm") else int(n)
        most = self.p.mm_to_dots(TURNED_MOST_MM)
        if not m:
            self.n.add("M101", not_a_value("length", given, f"{TURNED_LENGTH_MM} mm, the default"), line, LENGTH_HINT)
            return default
        if dots < self.p.cell[0]:  # not even a letter long
            self.n.add("L118", f"length={given} is shorter than a letter: {TURNED_LENGTH_MM} mm used", line,
                       LENGTH_HINT)  # fmt: skip
            return default
        if dots > most:
            self.n.add("L118", f"length={given} is longer than {TURNED_MOST_MM} mm: {TURNED_MOST_MM} mm used", line,
                       "a shorter length=")  # fmt: skip
            return most
        return dots

    def column_need(self, col: Div) -> int:
        """length=auto: the letters a column's content needs: the fewest at which it is as tall as at the longest
        label (no line wraps that need not, no code drawn smaller) and squeezed no more. Content that grows with its
        width (an image without width= fills its column) would be too tall there: it gets the most letters at which
        it still fits the label's height (its text wraps less as it widens, its image grows: tried at a few widths,
        then the last one that fits narrowed down to the letter)."""
        most, tall = self.p.mm_to_dots(TURNED_MOST_MM) // self.p.cell[0], self.W

        def probe(letters: int) -> tuple[int, frozenset]:
            return self.column_height(col, letters, tall)

        best = probe(most)

        def least(ok, lo: int, hi: int) -> int:  # the first letters in lo..hi at which ok() holds, and above them
            while lo < hi:
                mid = (lo + hi) // 2
                lo, hi = (lo, mid) if ok(*probe(mid)) else (mid + 1, hi)
            return lo

        if best[0] > tall:
            tries = sorted({min(most, round(math.sqrt(2) ** k)) for k in range(40)})
            fits = [w for w in tries if probe(w)[0] <= tall]
            if fits:
                after = next((w for w in tries if w > fits[-1]), most)
                return least(lambda height, _: height > tall, fits[-1], after) - 1  # the last letters that fit
        return least(lambda height, squeezed: height == best[0] and squeezed <= best[1], 1, most)

    def auto_room(self, cols: list[Div], asked: list, gap: int) -> int:
        """length=auto: the letters of a label just long enough for these columns side by side: each at least a
        letter, the letters they ask for, and each share (40%) of the text room no narrower than its content needs
        (column_need); shares adding up to more than 100% are narrowed as row_widths does, never below that. The
        caller keeps it within TURNED_MOST_MM."""
        n, most = len(asked), self.p.mm_to_dots(TURNED_MOST_MM) // self.p.cell[0]
        between = gap * (n - 1)
        text = max(n, sum(w for w in asked if isinstance(w, int)))
        shares = {i: self.column_need(c) for i, (c, w) in enumerate(zip(cols, asked, strict=True))
                  if isinstance(w, float)}  # fmt: skip
        part = sum(asked[i] for i in shares)
        if shares and part < 1:
            text = max(text, math.ceil(text / (1 - part)))  # what the letters leave is the shares' room
        while shares and text < most:
            widths, g, need = self.row_widths(list(asked), text + between, gap)
            if g == gap and all(widths[i] >= w for i, w in shares.items()) and (part > 1 or need <= text):
                break
            text += 1
        return text + between

    def turned_label(self, cols: list[Div], asked: list, aligns: list[str], room: int, gap: int, length: int,
                     a: Attrs, line: int, auto: bool = False,
                     rule: tuple[str, int] | None = None) -> list:  # fmt: skip
        """One label of turned columns, `length` dots along the roll and as tall as the paper is wide, then
        turned: each column laid out at its width (its codes no taller than the label) and placed by valign=
        within the label's height, as read. Content taller than the label is never cut off: it goes on in more
        labels after this one, each column at its place (label_bands)."""
        cw, tall = self.p.cell[0], self.W
        widths, g = self.said_widths(asked, room, gap, a, line, "label", content=auto)
        stacks, raws = [], []
        for k, (c, w) in enumerate(zip(cols, widths, strict=True)):
            rows, raw, pics = self.laid_column(c, w, tall)
            raws += raw
            bands, height, cut = self.label_bands(rows, pics, tall, w * cw, k + 1)
            stacks.append(bands)
            if len(bands) - 1 > cut:  # labels its cut blocks do not account for (fit_label said those)
                more = len(bands) - 1
                alone = ", too tall even on a label of its own" if self.wrapping else ""
                move = "" if self.wrapping else "; wrap=wrap moves a column to a label of its own"
                self.n.add("L112", f"column {k + 1} is taller than the label ({height} of the {tall} dots across the "
                           f"paper{alone}): what does not fit goes on in {more} more label{'s' if more > 1 else ''} "
                           "after it", c.line,
                           f"a longer length= (or length=auto), less text or smaller sizes{move}")  # fmt: skip
        if raws:
            self.n.add("M101", "a ```raw block cannot go inside a column: its bytes are sent after the columns",
                       raws[0].line, "put the raw block after the line of colons that closes the columns")  # fmt: skip
        out: list = []
        for b in range(max(len(s) for s in stacks)):
            canvas = Image.new("L", (length, tall), 255)
            views, x = [], 0
            for bands, w, va in zip(stacks, widths, aligns, strict=True):
                rows, im = bands[b][:2] if b < len(bands) else ([], None)
                lead, trail = _blank_edges(im) if im is not None else (0, 0)
                h = 0 if im is None else im.height - lead - trail
                y = {"top": 0, "middle": (tall - h) // 2, "bottom": tall - h}[va] - lead if h else 0
                if h:
                    canvas.paste(im, (x, y))
                views.append(Column(rows, w * cw, x // cw, max(0, y), va))
                x += (w + g) * cw
            if out:
                out += self.between_labels(line)
            ruled = self.draw_rules(canvas, views, rule, line)
            marks = {u for bands in stacks for rows, *_ in bands for r in rows if isinstance(r, BitmapRow)
                     for u in r.untested} | {"columns", "turned-columns"}  # fmt: skip
            marks |= {"column-rules"} if ruled else set()
            turned = canvas.rotate(-90, expand=True)  # clockwise, like a turned table: the top goes to the right
            view = Columned(views, "", turned=True, lines=round(tall / self.em.row_height(TextRow([Cell(" ")]))),
                            rule=rule[0] if ruled and rule else "")  # fmt: skip
            spans = _turned_spans([s for bands in stacks if b < len(bands) for s in bands[b][2]], turned.height, 90)
            out.append(BitmapRow(_bw(turned), line, "columns", untested=tuple(sorted(marks)), columns=view,
                                 code_spans=spans))  # fmt: skip
        return [*out, *raws]

    def label_bands(self, rows: list, pics: list, tall: int, width: int, column: int = 0) -> tuple[list, int, int]:
        """A turned column's rows in bands no taller than the label (tall dots): (each band's rows, its picture and
        the codes in it; the column's whole height; the labels added by cutting a row too tall, which fit_label
        said). Cut between rows, never inside one; a gap at a band's edge is left out. A row taller than the label
        is fitted to it, or cut into pieces that go on in the next labels (fit_label)."""
        bands, cur, used, height, cut = [], [], 0, 0, 0

        def close() -> int:
            while cur and isinstance(cur[-1][0], FeedRow):
                cur.pop()
            if cur:
                rs, ims = [r for r, _ in cur], [im for _, im in cur]
                bands.append((rs, self.stacked(ims, width), _code_spans(rs, ims)))
            cur.clear()
            return 0

        for r, im in zip(rows, pics, strict=True):
            if im is None:
                continue
            height += im.height
            pieces = [(r, im)]
            if im.height > tall and not isinstance(r, FeedRow):
                pieces = self.fit_label(r, im, tall, width, column)
                cut += len(pieces) - 1
            for k, (piece, pic) in enumerate(pieces):
                if cur and (used + pic.height > tall or k):  # a piece cut at a label's edge starts the next label
                    used = close()
                if isinstance(piece, FeedRow) and not cur:
                    continue
                cur.append((piece, pic))
                used += pic.height
        close()
        return bands, height, cut

    def fit_label(self, r, im: Image.Image, tall: int, width: int,
                  column: int = 0) -> list[tuple[BitmapRow, Image.Image]]:  # fmt: skip
        """A row taller than a turned label (its ink), as pieces no taller than the label, each fact said once,
        naming its column:
        - a photo or drawing (an image) is drawn smaller to fit it (L112);
        - anything else holds text or a code, never resampled (18/11: a box drawn at 75% printed "texto" as
          "texlo"; a code is laid out to fit the label already, laid_column): it goes on in the next labels, cut
          where no code is: at a blank line near each cut
          (a box's side lines aside) or at a code's edge, a clean cut (L112, a note); across its lines when there is
          no such place (L114, a warning); through a code only when the code itself is taller than the label
          (Q101, Q108 for a barcode: it will not scan). A block cut both ways says both."""
        line = getattr(r, "line", 0)
        g = im.convert("L")
        box = ImageOps.invert(g).getbbox() or (0, 0, im.width, im.height)
        ink = g.crop(box)
        align = "left" if box[0] == 0 else "right" if box[2] >= im.width else "center"
        spans = [(a - box[1], b - box[1], k) for a, b, k in _code_spans([r], [im])]
        photo = isinstance(r, BitmapRow) and r.kind == "image" and not spans
        kind = r.kind if isinstance(r, BitmapRow) else spans[0][2] if spans else "text"
        mark = getattr(r, "untested", ())
        framed = getattr(r, "box", None)
        sides = (ink.width - framed.inner) // 2 if framed and framed.turned % 180 != 90 else 0  # a box's side lines

        def row(piece: Image.Image, top: int = 0) -> tuple[BitmapRow, Image.Image]:
            small = imaging.place(_bw(piece), width, align)
            inside = tuple((max(0, a - top), min(piece.height, b - top), k) for a, b, k in spans
                           if b > top and a < top + piece.height)  # fmt: skip
            view = None
            if framed and framed.row_tops:  # a piece of a box: the view draws its rows, its cut sides open
                first, last = top == 0, top + piece.height >= ink.height
                at, ends = top + box[1], (*framed.row_tops[1:], im.height)
                mids = [(t + e) / 2 for t, e in zip(framed.row_tops, ends, strict=True)]  # a row: where its middle is
                keep = [x for x, m in zip(framed.rows, mids, strict=True)
                        if (first or m >= at) and (last or m < at + piece.height)]  # fmt: skip
                view = replace(framed, rows=keep, title=framed.title if first else "", row_tops=(),
                               open_top=not first, open_bottom=not last)  # fmt: skip
            return BitmapRow(small, line, kind, untested=mark, code_spans=inside, box=view), small

        if ink.height <= tall:  # only the white around it was too tall
            return [row(ink)]
        who = f"column {column}: " if column else ""
        what = (f"{who}{'a picture' if photo else 'a block'} {ink.height} dots tall at line {line} is taller than the "
                f"label ({tall} dots across the paper)")  # fmt: skip
        if photo:
            self.n.add("L112", f"{what}: drawn smaller to fit it", line, "a smaller width= for it")
            return [row(ink.resize((max(1, round(ink.width * tall / ink.height)), tall), Image.BOX))]

        def free(y: int) -> bool:  # a row that cuts no code
            return not any(a < y < b for a, b, _ in spans)

        darks = _moved(getattr(r, "dark", ()), -box[0], -box[1])  # inverted boxes: their blank lines are black

        def clean(y: int) -> bool:  # a blank line (inside a box's side lines), or a code's edge
            return _blank_row(ink, y, sides, darks) or any(y in (a, b) for a, b, _ in spans)

        pieces, top, across, through = [], 0, False, []
        while ink.height - top > tall:
            cut = top + tall
            at = next((y for y in range(cut, top + tall * 2 // 3, -1) if free(y) and clean(y)), None)
            if at is None:  # no clean place near the edge: the lowest place that cuts no code, else the edge
                at = next((y for y in range(cut, top, -1) if free(y)), None)
                if at is None:
                    at = cut
                    through += [s for s in spans if s[0] < cut < s[1] and s not in through]
                else:
                    across = across or not clean(at)
            pieces.append((top, ink.crop((0, top, ink.width, at))))
            top = at
        pieces.append((top, ink.crop((0, top, ink.width, ink.height))))
        more = f"{len(pieces) - 1} more label{'s' if len(pieces) > 2 else ''}"
        for a, b, k in through:
            name = {"qr": "QR code", "datamatrix": "Data Matrix", "pdf417": "PDF417"}.get(k, "barcode")
            turn = ", or orientation=horizontal on the barcode" if name == "barcode" else ""
            labels = sum(1 for t, p in pieces if t < b and a < t + p.height)  # the labels the code itself is on
            self.n.add("Q108" if name == "barcode" else "Q101", f"{who}a {name} at line {line} is cut across "
                       f"{labels} turned labels: it will not scan", line,
                       f"a longer length=, a smaller module={turn}")  # fmt: skip
        if across:
            self.n.add("L114", f"{what}: it goes on in {more}, cut across its lines", line,
                       "read the labels together; a smaller size= or width=, or less in it")  # fmt: skip
        elif not through:
            self.n.add("L112", f"{what}: it goes on in {more}, cut between its lines", line,
                       "a smaller size= or width=, or less in it")  # fmt: skip
        return [row(p, t) for t, p in pieces]

    def fence(self, f: Fence, indent: int) -> list:
        kind = f.kind
        if kind in OBJECTS:  # an image says it in image(), for both ![](…) and ```image
            self.object_words(f.attrs, f.line)
        if kind == "qr":
            return self.qr(f)
        if kind == "barcode":
            rows = self.barcode(f)
            return rows + self.caption_for(f.attrs, f.line, rows)
        if kind == "pay":
            return self.pay(f)
        if kind == "contact":
            return self.contact(f)
        if kind == "pix":  # Pix is a pay scheme now: say so loudly, a payment code is missing from the print
            self.n.add("Q111", "the pix block is gone: Pix is pay {scheme=pix}, nothing printed", f.line, PAY_HINT)
            return []
        if kind in ("datamatrix", "pdf417"):
            rows = self.matrix_code(f, kind)
            return rows + self.caption_for(f.attrs, f.line, rows)
        if kind == "raw":
            if PH_RE.search(f.content):
                raise SecurityError("M314", "variables cannot be used inside raw blocks", f.line)
            hexs = re.sub(r"#.*", "", f.content)
            try:
                data = bytes.fromhex("".join(hexs.split()))
            except ValueError:
                raise ValueError(f"line {f.line}: raw block must contain hex bytes") from None
            self.n.add("P201", f"{len(data)} raw bytes sent as-is", f.line)
            return [RawRow(data, f.line)]
        if kind == "image":
            return self.image(f.content.strip(), f.attrs, f.line)
        if kind not in ("", "text", "txt", "plain"):
            hint = None
            if kind in ("chart", "graph", "plot", "sparkline", "vega", "vega-lite"):  # charts are tables here
                hint = "a chart is a table with {chart=line} under it: bobina help chart, docs/guides/charts.md"
            self.n.add("M102", f"block type '{kind}' is not supported (yet): printed as text", f.line, hint)
        return self.preformatted(f, indent)

    def preformatted(self, f: Fence, indent: int) -> list:
        """```text (or no type): the lines as they are, every space kept, in the printer font, or in font= at size=
        (size= alone: Terminus, or Spleen at a whole multiple of the printer's height, as a table's; a multiplier
        alone: the printer font at that size). .center and .right place the block as a whole, its lines keeping
        their places among each other; indent= moves it in, in letters of its font. A line wider than the room
        wraps (L103). What else it is given does nothing (M101)."""
        a, line = f.attrs, f.line
        if f.kind in ("", "text", "txt", "plain"):  # another language: M102 says it prints as text already
            self.idle(a, line, PRE_TAKES, "on a ```text block", PRE_HINT)
        align = a.kv.get("align") or next((x for x in ("center", "right", "left") if a.has(x)), "left")
        if align not in ("left", "center", "right"):
            self.n.add("M101", not_a_value("align", align, "left, the default"), line, "left, center or right")
            align = "left"
        given = str(a.kv.get("indent", ""))
        moved = self.attr_dots(a, "indent", line, self.W // 2) or 0
        fam = self.family(a.kv["font"]) if a.kv.get("font") else None
        fam = None if fam and fam.lower() == "native" else fam
        size = str(a.kv.get("size") or "")
        scale = (1, 1)
        if fam is None and size and (size in self.p.get("native.sizes", {}) or MULTIPLIER_RE.match(size)
                                     or not rasterfont.readable(size, self.p)):  # fmt: skip
            scale = self.scale_for(size, line)  # the printer font at that size (one it cannot read: M101, 1x)
        elif fam is None and size:  # 12px, 3mm: a font made for that size
            px = rasterfont.px_for(size, self.p, 20, self.n, line)
            fam = "Spleen" if px % self.p.cell[1] == 0 else "Terminus"
        raw = f.content.rstrip("\n").split("\n")
        texts = [self.text(ln) for ln in raw]
        if fam is not None:
            body = rasterfont.px_for(self.size, self.p, 20)
            px = self.raster_px(size, body, body, line) if size else body
            moved *= self.letter(fam, px) if given.isdigit() else 1  # indent=3: three letters of its font
            return self.preformatted_raster(raw, texts, fam, px, align, moved, indent, line, a.has("shade"))
        advance = self.p.cell[0] * scale[0]
        gutter = indent if scale[0] == 1 else -(-indent // scale[0])  # a quote's, in letters of this size
        lead = gutter + (moved if given.isdigit() else round(moved / advance))
        cap = self.W // advance - lead
        if cap < 1:
            self.n.add("L101", "indent leaves no room on the line", line, "reduce indent=")
            cap = 1
        widest = min(cap, max(columns([Cell(ch, wide=is_wide(ch)) for ch in t]) for t in texts))
        lead += {"center": (cap - widest) // 2, "right": cap - widest}.get(align, 0)
        rows = []
        grey = f.attrs.has("shade")
        if grey and f.content.strip():
            self.grey_said(self.p.cell[1] * scale[1], line)
        for t in texts:
            cells = [Cell(ch, wide=is_wide(ch), shade=grey) for ch in t]
            if self.dark:  # in an inverted box: white on black, small
                cells = self.whiten(cells, True, line, self.printer_size(scale))
            if columns(cells) > cap and not self.upright:  # turned along a column: its lines wrap there
                self.n.add("L103", f"line longer than {cap} columns wrapped", line)
            while True:
                piece, rest, w = [], [], 0
                for i, c in enumerate(cells):
                    cw = columns([c])
                    if w + cw > cap and piece:  # a wide letter on a line of one column: alone, never lost
                        rest = cells[i:]
                        break
                    piece.append(c)
                    w += cw
                bars = self.lead(indent) if scale[0] == 1 else []  # a 2x line cannot hold a 1x │: spaces
                cl = [*bars, *[Cell(" ")] * (lead - len(bars)), *piece]
                reason = self.native_ok(cl)
                rows.append(TextRow(cl, scale, "left", line, native=not reason, reason=reason))
                if not rest:
                    break
                cells = rest
        return rows

    def preformatted_raster(self, raw: list[str], texts: list[str], fam: str, px: int, align: str, moved: int,
                            indent: int, line: int, grey: bool = False) -> list:  # fmt: skip
        """```text in a raster font: its lines drawn as they are (the spaces before a line's first letter kept, as a
        non-breaking space keeps them in a paragraph), the block placed as a whole: `moved` dots in, then centred
        or to the right in what is left, by its widest line."""
        path = self.font_path(fam, False, px, line)
        letter = self.letter(fam, px)
        room = self.W - indent * self.p.cell[0] - moved
        widths = [rasterfont.Tok(t, path, px).width() if t.strip() else 0 for t in texts]
        if any(w > room for w in widths) and not self.upright:  # turned along a column: they wrap there
            self.n.add("L103", f"line longer than {max(0, room) // letter} letters of {fam} {px}px wrapped", line,
                       "a smaller size=, or less indent=")  # fmt: skip
        widest = min(room, max(widths))
        moved += {"center": max(0, room - widest) // 2, "right": max(0, room - widest)}.get(align, 0)
        runs: list[Run] = []
        if grey and any(t.strip() for t in raw):
            self.grey_said(px, line)
        for k, t in enumerate(raw):  # raw: raster_block reads each run as text() does
            if k:
                runs.append(Run("\n"))
            words = t.lstrip(" \t")
            if words:  # the spaces before the first letter: kept, as a non-breaking space keeps them (kept_text)
                runs.append(Run(" " * len(self.text(t[: len(t) - len(words)])) + words, shade=grey))
        return self.raster_block(runs, fam, line=line, attrs=Attrs({"left"}), px=px, bold=False, extra={},
                                 prefix=None, indent=indent, leading=self.leading, indent_dots=moved,
                                 cuts=False)  # fmt: skip

    def fit_module(self, target: int, units: int, default: int, hi: int) -> int:
        """Integer module so that `units` modules fill `target` dots (width=). Integer modules keep codes scannable
        (no uneven bars)."""
        return max(1, min(hi, int(min(target, self.W) // units))) if target else default

    def object_width(
        self, value, line: int, hint: str = OBJECT_WIDTH_HINT, then: str = "the default width"
    ) -> int | None:
        """width= on any object (image, QR, barcode, Data Matrix, PDF417, pay, contact): full, half, third, 50%,
        30mm or dots (200, 200px). None when absent or unreadable (M101, with `hint`: a table column's says ch)."""
        if value is None or str(value).strip() == "":
            return None
        text = str(value).strip().lower().replace(",", ".")
        try:
            if text in FRACTIONS:
                w = int(self.W * FRACTIONS[text])
            else:
                unit = next((u for u in ("%", "mm", "px", "dots") if text.endswith(u)), "")
                n = float(text.removesuffix(unit))
                if not math.isfinite(n):  # inf, nan: no width (int() of them raised)
                    raise ValueError
                w = int(self.W * n / 100) if unit == "%" else self.p.mm_to_dots(n) if unit == "mm" else int(n)
            if w < 1:
                raise ValueError
        except ValueError:
            self.n.add("M101", not_a_value("width", value, then), line, hint)
            return None
        return w

    def object_align(self, attrs, default: str = "center") -> str:
        """left, center (the default for objects; a box's is left) or right: the classes .left .center .right, or
        align=."""
        given = next((a for a in ("left", "right", "center") if attrs.has(a)), attrs.kv.get("align"))
        return given if given in ("left", "right", "center") else default

    def caption_align(self, attrs, line: int) -> str:
        """caption-align=left|center|right; by default the caption follows its object."""
        given = attrs.kv.get("caption-align")
        if given is None:
            return self.object_align(attrs)
        if given in ("left", "center", "right"):
            return given
        self.n.add(
            "M101", not_a_value("caption-align", given, "aligned like what it is under"), line, "left, center or right"
        )
        return self.object_align(attrs)

    def caption_for(self, attrs, line: int, rows: list, auto: str = "", alt: str | None = None) -> list:
        """The caption line under an object that printed (none when it did not): caption="text", caption=auto (the
        block's own text: a payment's scheme and amount, a contact's network; none for the others), caption=alt
        (an image's alt text), none/no/off: no line. Placed by caption-align=, else as its object. A value from
        --data/--set is laid out as text: never Markdown, never an icon."""
        if not rows:
            return []
        raw = attrs.kv.get("caption", "auto" if auto else "")
        text = self.text(str(raw)).strip()
        word = text.lower()
        if word == "auto":
            text = auto
        elif word == "alt" and alt is not None:
            text = self.text(alt).strip()
            if not text:
                self.n.add("M101", "caption=alt: this image has no alt text", line, "write it: ![Shop sign](logo.png)")
        elif word in NO_CAPTION:
            text = ""
        return self.caption_rows(text, line, self.caption_align(attrs, line)) if text else []

    def object_words(self, attrs, line: int) -> None:
        """One way to size and place an object: width= and .left/.center/.right. size= is a text size and .justify
        spreads text: on an object they say what to write instead."""
        if "size" in attrs.kv:
            size = attrs.kv["size"]
            self.n.add("M101", f"size={size} is a text size", line, f"for an object: width={size}")
        if attrs.has("justify") or attrs.kv.get("align") == "justify":
            self.n.add("M101", ".justify spreads text", line, "an object fills the paper with width=full")
        self.align_word(attrs, line)

    def align_word(self, attrs, line: int) -> None:
        """align= on an object or a box that is not a placement: said (object_align then uses the default)."""
        given = attrs.kv.get("align")
        if given is not None and given not in ("left", "center", "right", "justify"):
            self.n.add("M101", not_a_value("align", given, "the default"), line, "left, center or right")

    def qr(self, f: Fence, resolved: bool = False) -> list:
        """A QR code, and under it the caption= line if there is one (1 mm of air: glued, it reads as part of it)."""

        rows = self._qr_code(f, resolved)
        return rows + self.caption_for(f.attrs, f.line, rows)  # auto: a plain QR has nothing to say on its own

    def caption_rows(self, text: str, line: int, align: str = "center") -> list:
        """The line under a code or an image, aligned as its object (1 mm of air: glued, it reads as part of it)."""
        from .model import Attrs, Run

        if not text:
            return []
        return [FeedRow(self.p.mm_to_dots(1)), *self.text_block([Run(text)], line=line, attrs=Attrs({align}))]

    def _qr_code(self, f: Fence, resolved: bool = False) -> list:
        """The form first (the printer's own code, or an image), then one sizing path. A fixed-module printer's own
        code (profile.FixedQR) is drawn as it prints; a size it cannot give or more data than it prints: an image."""
        kv = f.attrs.kv
        data = f.content if resolved else self.text(f.content.strip("\n"))
        if not data.strip():
            self.n.add("Q109", "empty QR code: nothing printed", f.line, "write its content between the fences")
            return []
        ecc = kv.get("ecc", self.p.get("qr.default_ecc", "M")).upper()
        mod = int(kv.get("module", self.p.get("qr.default_module", 4)))
        align = self.object_align(f.attrs)
        render = kv.get("render", "native" if self.p.get("qr.native") else "raster")
        if self.dark:  # in an inverted box: an image on its white tile (a box is one image anyway)
            render = "raster"
        if ecc == "L":
            self.n.add("Q102", "QR with ECC L", f.line, "use ecc=M")
        if ecc not in ("L", "M", "Q", "H"):
            self.n.add("M101", f"unknown ecc '{ecc}'", f.line, "L, M, Q or H")
            ecc = "M"
        fixed = self.p.qr_fixed() if render == "native" else None
        try:  # a fixed-module printer's code is sized by its versions; any other by its matrix
            versions = imaging.qr_versions(data, ecc) if fixed else None
            m = None if fixed else imaging.qr_matrix(data, ecc, 0)
        except Exception:  # noqa: BLE001 - segno: DataOverflowError and friends
            from . import codes

            low = "" if ecc == "L" else f"ecc=L holds about {codes.holds(lambda t: _qr_fits(t, 'L'), data)}"
            self.too_much("QR", data, lambda t, e=ecc: _qr_fits(t, e), f.line, f"ecc={ecc}", low)
            return []
        target = self.object_width(kv.get("width"), f.line)
        if fixed:
            row = self._fixed_native_qr(f, data, ecc, versions, target, fixed, align)
            if row:
                return [row]
            render, m = "raster", imaging.qr_matrix(data, ecc, 0)  # an image: the smallest version, as any raster QR
            if "module" not in kv:  # no size asked: the printer's own module, as its codes, if it fits the paper
                mod = max(1, min(fixed.dots, self.W // (len(m) + 4)))
        border = 4 if self.dark else 2  # an image carries its quiet zone; in an inverted box, a white tile of 4
        units = len(m) + (0 if render == "native" else 2 * border)
        lo = int(self.p.get(f"qr.min_module_{render}", 4))
        cannot = units * lo > self.W  # even the smallest module that scans would not fit the paper
        less = f"less data or ecc=L (module {lo} would not fit the paper)"
        if self.within:  # squeezed in a column: the room is the column's
            need = -(-units * lo // self.letter())  # the body's letters, as width=12ch counts them
            less = f"a wider {self.within}: module {lo} needs {need} letters; or " + (
                "less data" if self.wrapping else "wrap=wrap, less data"
            )
        asked = mod = self.fit_module(target, units, mod, 16 if render == "native" else 64)
        while units * mod > self.W and mod > 1:  # the paper, or the column it is in: the largest module that fits
            mod -= 1
        if mod < asked:  # said once, for the module it gets
            self.n.add("Q103", f"QR does not fit: module reduced to {mod}", f.line,
                       less if self.within else "shorten the content")  # fmt: skip
        fitted = mod
        if self.tall_max and units * mod > self.tall_max and mod > 1:  # a turned label: the largest whole module
            mod = max(1, self.tall_max // units)  # that fits its height (never resampled: fit_label)
        if mod < lo:  # below what scans: said once, for the module printed, never as if fine
            if mod < fitted:
                self.n.add("Q101", f"QR module {mod} in {render} mode, to fit the turned label's height: it may not "
                           "scan", f.line, "less data or ecc=L; or take the QR out of the turned columns")  # fmt: skip
            elif mod < asked:  # the paper took it below what scans
                self.n.add("Q101", f"QR module {mod} in {render} mode: it may not scan", f.line, less)
            else:
                what = f"width={kv['width']} gives module {mod}" if target else f"QR module {mod}"
                hint = f"a larger width or less data (module ≥ {lo})" if target else f"use module={lo}"
                self.n.add("Q101", f"{what} in {render} mode" + (": it may not scan" if cannot else ""), f.line,
                           less if cannot else hint)  # fmt: skip
        if render == "native":
            return [QRRow(data, mod, ecc, align, f.line)]
        if self.dark:
            return [self.code_tile(imaging.qr_image(data, mod, ecc), "qr", align, f.line, mod, 4)]
        return [BitmapRow(imaging.place(imaging.qr_image(data, mod, ecc, border=2), self.W, align), f.line, "qr")]

    def too_much(self, name: str, data: str, fits, line: int, given: str = "", more: str = "") -> None:
        """Q109 for content a code cannot hold, in bobina's words: how many characters like these it holds (`fits`:
        whether a text encodes), how many were given, and what to do (`more`: another setting that holds more)."""
        from . import codes

        setting = f" ({given})" if given else ""
        if fits(data):  # it holds this content: something else failed (a setting the code cannot take)
            self.n.add("Q109", f"a {name}{setting} could not be drawn with these settings: not printed", line,
                       "check module=, columns= and ratio=")  # fmt: skip
            return
        n = codes.holds(fits, data)
        what = ", ".join(x for x in (f"cut about {len(data) - n}", more, "or split it in two codes") if x)
        self.n.add("Q109", f"a {name}{setting} holds about {n} characters like these; this has {len(data)}", line, what)

    def whole(self, attrs, key: str, default: int, lo: int, line: int) -> int:
        """A whole-number attribute of a code (columns=, ratio=): `default` when absent, or not a whole number of at
        least `lo` (M101 says so)."""
        given = attrs.kv.get(key)
        try:
            n = int(str(given).strip()) if given is not None else default
            if n < lo:
                raise ValueError
        except ValueError:
            self.n.add("M101", not_a_value(key, given, f"{default}, the default"), line, f"a whole number from {lo}")
            n = default
        return n

    def turned_rects(self, keep, size: tuple[int, int], ang: float, line: int) -> tuple:
        """Code tiles (BitmapRow.keep) turned with their block; at a slant they are lost: inside an inverted box the
        codes print white on black (Q115)."""
        turned = _turned_rects(keep, size, ang)
        if turned is None:
            self.n.add("Q115", f"a code turned rotate={ang:g} inside an inverted box prints white on black: it may not "
                       "scan", line, "rotate=90, 180 or 270, or the code outside the inverted box")  # fmt: skip
            return ()
        return turned

    def code_tile(self, code: Image.Image, kind: str, align: str, line: int, mod: int, side: int, ends: int = 4,
                  core: int = 0) -> BitmapRow:  # fmt: skip
        """A code laid out in an inverted box (self.dark): on a white tile with its quiet zone, `side` modules left and
        right of its `core` (a barcode's bars: its text may be wider; all of it otherwise) and `ends` above and below,
        the tile kept black on white when the box turns the rest white on black (BitmapRow.keep). Wider than the room:
        the margin left is said (Q115) with the modules it has; in turned columns the tile cannot be kept (Q115)."""
        name = {"qr": "QR code", "datamatrix": "Data Matrix", "pdf417": "PDF417"}.get(kind, "barcode")
        core = core or code.width
        want = max(code.width, core + 2 * side * mod)
        w = min(self.W, want)
        if self.dark_lost:  # turned with its label: the margin stays, but the box turns it white on black
            self.n.add("Q115", f"a {name} in turned columns inside an inverted box prints white on black: it may not "
                       "scan", line, "put the code outside the inverted box")  # fmt: skip
        elif w < want and side:
            self.n.add("Q115", f"a {name} in an inverted box: {max(0, (w - core) // 2) // mod} modules of white beside "
                       f"it, {side} wanted ({want} dots, the room has {self.W})", line,
                       "a smaller module= or width=, or the code outside the box")  # fmt: skip
        tile = Image.new("1", (w, code.height + 2 * ends * mod), 1)
        tile.paste(code, ((w - code.width) // 2, ends * mod))
        x = max(0, {"left": 0, "right": self.W - w}.get(align, (self.W - w) // 2))
        keep = () if self.dark_lost else ((x, 0, x + w, tile.height),)
        return BitmapRow(imaging.place(tile, self.W, align), line, kind, keep=keep)

    def _fixed_native_qr(self, f: Fence, data: str, ecc: str, versions, target, fixed, align: str) -> QRRow | None:
        """The printer's own code on a fixed-module firmware (profile.FixedQR), for content that needs versions
        (segno's mode choice, the worst case in byte mode). None when it must be an image instead: content that may
        need more than the firmware prints (Q113), module= other than its own (Q113), or a readable width= (silent: the
        image is exactly that wide). With render=native the code stays and Q113 says module=/width= do nothing."""
        kv = f.attrs.kv
        needed, worst = versions
        explicit = kv.get("render") == "native"
        code = fixed.code(needed, worst)
        if code is None:
            bytes_ = f", {worst} if the printer encodes it as bytes" if worst > needed else ""
            self.n.add(
                "Q113",
                ("render=native ignored: " if explicit else "")
                + f"QR version {needed}{bytes_} ({len(data)} characters at ECC {ecc}); this printer's own QR stops at "
                f"version {fixed.content_max_version}: printed as an image",
                f.line,
                "nothing to fix: the image prints exactly; less data gives the printer's own code",
            )
            return None
        module = "module" in kv and int(kv["module"]) != fixed.dots  # module=5 (or 05): what it gives anyway
        width = target is not None  # an unreadable width= (M101) asks for nothing
        asked = [f"{k}={kv[k]}" for k, on in (("module", module), ("width", width)) if on]
        names = " and ".join(a.split("=")[0] + "=" for a in asked)
        if asked and explicit:
            self.n.add(
                "Q113",
                f"render=native: {' '.join(asked)} has no effect, this printer's own QR always has {fixed.dots}-dot "
                "modules",
                f.line,
                f"remove {names}, or remove render=native to print that size as an image",
            )
        elif module:
            self.n.add(
                "Q113",
                f"this printer's own QR always has {fixed.dots}-dot modules: module={kv['module']} printed as an image",
                f.line,
                f"remove module= for the printer's own code ({fixed.dots}-dot modules), or keep it: the image prints "
                "exactly",
            )
            return None
        elif width:
            return None
        param, printed = code
        return QRRow(data, fixed.dots, ecc, align, f.line, version=printed, param=param)

    def barcode(self, f: Fence) -> list:
        from . import codes

        data = self.text(f.content.strip())
        kind = f.attrs.kv.get("type", "code128").lower()
        if kind not in codes.TYPES:
            self.n.add(
                "Q109",
                f"unknown barcode type '{kind}'",
                f.line,
                ", ".join(sorted({k for k in codes.TYPES if "-" not in k})),
            )
            return []
        kind = codes.TYPES[kind][1] or kind.replace("-", "")
        if not data:
            self.n.add("Q109", f"empty {kind} barcode: nothing printed", f.line, "write its content between the fences")
            return []
        kept = "".join(ch for ch in data if 32 <= ord(ch) < 127)
        if kept and kept != data:  # a barcode holds printable ASCII only: what else was written is said, not dropped
            left = "".join(dict.fromkeys(ch for ch in data if not 32 <= ord(ch) < 127))
            self.n.add("Q109", f"{kind} holds printable ASCII only: {left[:8]!r} left out of "
                       f"'{codes.shown(kept)}'", f.line, "a QR code holds any text")  # fmt: skip
        data = kept
        if not data or len(data) > 250:
            self.n.add(
                "Q109",
                f"{kind}: {len(data)} printable ASCII characters (1–250 allowed)",
                f.line,
                "use a QR code for long or non-ASCII content",
            )
            return []
        if kind in self.p.get("barcode.unsupported", []):
            self.n.add("Q106", f"{kind} does not print on {self.p.id}", f.line, "use ean13/ean8/upca or code128")
            return []
        if kind in self.p.get("barcode.weak", []):
            self.n.add(
                "Q107", f"{kind}: phones detect but often cannot read it", f.line, "use code128, or module=3 height=120"
            )
        mod = int(f.attrs.kv.get("module", self.p.get("barcode.default_module", 2)))
        if mod < int(self.p.get("barcode.min_module", 2)):
            self.n.add("Q108", f"module {mod}", f.line, f"use module={self.p.get('barcode.min_module', 2)}")
        height = int(f.attrs.kv.get("height", self.p.get("barcode.default_height", 80)))
        text = f.attrs.kv.get("text", "below")
        align = self.object_align(f.attrs)
        orientation = f.attrs.kv.get("orientation", "auto")
        target = self.object_width(f.attrs.kv.get("width"), f.line)
        try:
            written, (data, right) = data, codes.checked(kind, data)
        except codes.ContentError as e:
            self.n.add("Q109", str(e), f.line, e.hint)
            return []
        if kind == "code39" and data != written:  # the printer's Code 39 has capitals only (the preview drew them)
            self.n.add("Q109", f"code39 holds capitals only: printed '{codes.shown(data)}'", f.line,
                       "write it in capitals, or code128 for lower case")  # fmt: skip
        if kind == "itf" and data != written:  # the printer rejects an odd count; the preview padded it
            self.n.add("Q109", f"itf takes an even number of digits: printed '{codes.shown(data)}'", f.line,
                       "write the 0 in front yourself, or add a digit")  # fmt: skip
        if right:  # printed with the right digit (the firmware would put its own): the code is what the preview shows
            self.n.add("Q116", f"{kind} {written}: check digit is {right}, not {written[-1]}: printed {data}", f.line,
                       f"correct the last digit, or write the first {len(data) - 1} and bobina adds it")  # fmt: skip
        pattern = None
        try:
            pattern, _ = codes.bars(kind, data, self.p.code39_wide())  # the firmware's GS k width
        except ValueError as e:
            if "no preview encoder" in str(e):
                self.n.add("Q105", f"{kind}: preview shows a placeholder", f.line)
            else:
                self.n.add("Q109", f"{kind} cannot hold '{codes.shown(data)}'", f.line, "code128 holds any ASCII text")
                return []
        except Exception:  # noqa: BLE001 - python-barcode raises various errors for bad input: never its words
            self.n.add("Q109", f"{kind} cannot hold '{codes.shown(data)}'", f.line, "code128 holds any ASCII text")
            return []
        units = len(pattern) if pattern else 0
        if units and target and orientation != "vertical":
            fitted = self.fit_module(target, units, mod, 6)  # GS w accepts 1..6
            lo = int(self.p.get("barcode.min_module", 2))
            if fitted < lo:
                self.n.add("Q108", f"width={f.attrs.kv['width']} would give module {fitted}: too thin to scan", f.line,
                           f"module {lo} is kept; a larger width or less data")  # fmt: skip
            mod = max(lo, fitted)
        if self.tall_max is not None and pattern and orientation != "vertical":  # in a turned label
            mod = self.feed_module(kind, units, mod, f.line)
            quiet = int(self.p.get("barcode.quiet_modules", 10)) * mod
            im = codes.image(kind, data, mod, height, text, self.em, wide=3)  # drawn by bobina, as a vertical one
            over = im.height + (2 * 2 * mod if self.dark else 0) - self.tall_max  # an inverted box's tile: 2 modules
            if over > 0:  # shorter bars to fit the label's height, their widths untouched
                im = codes.image(kind, data, mod, max(1, height - over), text, self.em, wide=3)
                if height - over < BAR_MIN_DOTS:
                    self.n.add("Q108", f"bars {max(1, height - over)} dots tall, to fit the turned label's height: "
                               "too short to scan reliably", f.line, "text=none, or take the barcode out of the turned "
                               "columns")  # fmt: skip
            if self.dark:
                drawn = len(codes.bars(kind, data, 3)[0]) * mod  # the bars as drawn here, 3:1 (units: the firmware's)
                return [self.code_tile(im, "barcode", align, f.line, mod, quiet // mod, 2, drawn)]
            padded = Image.new("1", (im.width + 2 * quiet, im.height), 1)
            padded.paste(im, (quiet, 0))
            return [BitmapRow(imaging.place(padded, self.W, align), f.line, "barcode")]
        too_wide = bool(units) and units * mod > self.W
        if orientation == "vertical" or (orientation == "auto" and too_wide):
            if not pattern:
                self.n.add("Q104", f"{kind} cannot be drawn vertically (no encoder)", f.line, "use code128")
                return []
            lo_feed = int(self.p.get("barcode.min_module_feed", 3))
            wide_dots = units * mod  # what made it too wide: the firmware's horizontal code
            if mod < lo_feed:
                if "module" in f.attrs.kv:
                    self.n.add(
                        "Q108",
                        f"module {mod} along the paper (vertical barcode) did not scan",
                        f.line,
                        f"use module={lo_feed}",
                        "05/11 codes ticket",
                    )
                else:
                    mod = lo_feed  # feed direction blurs more than the head direction
            bar_len = max(16, min(self.W, target) - 8) if target else height
            # drawn by bobina, not by the firmware: the readable 3:1 Code39, whatever the printer's GS k does
            im = codes.image(kind, data, mod, bar_len, text, self.em, wide=3).rotate(-90, expand=True)
            quiet = int(self.p.get("barcode.quiet_modules", 10)) * mod
            if self.dark:  # its quiet zones at its ends, above and below
                out = self.code_tile(im, "barcode", align, f.line, mod, 0, quiet // mod)
            else:
                padded = Image.new("1", (im.width, im.height + 2 * quiet), 1)
                padded.paste(im, (0, quiet))
                out = BitmapRow(imaging.place(padded, self.W, align), f.line, "barcode")
            if orientation == "auto":  # the length of the image just drawn, quiet zones included
                self.n.add(
                    "Q110",
                    f"{kind} '{data[:24]}' is {wide_dots} dots wide (paper {self.W}): "
                    f"it will print VERTICALLY, about {out.image.height / (self.p.dpi / 25.4):.0f} mm along the paper",
                    f.line,
                    "keep it (fine), set orientation=vertical to silence this, "
                    "or orientation=horizontal (it would be cut) — or use a QR code",
                )
            return [out]
        quiet = int(self.p.get("barcode.quiet_modules", 10))
        if self.dark and pattern:  # bars as the preview draws them, the thinnest that scan if the tile needs it
            asked, lo = mod, int(self.p.get("barcode.min_module", 2))
            while mod > lo and (units + 2 * quiet) * mod > self.W:
                mod -= 1
            too_wide = units * mod > self.W
            if mod < asked:
                self.n.add("Q104", f"{kind}: module {asked} made {mod} so that its white margin fits the inverted box",
                           f.line, "a wider box, or less data")  # fmt: skip
        if too_wide:
            self.n.add(
                "Q104",
                f"{units * mod} dots wide (paper {self.W}): it will be cut",
                f.line,
                "orientation=auto prints it vertically",
            )
        if self.dark:  # the bars (or the preview's placeholder) on their tile
            row = BarcodeRow(kind, data, mod, height, text, align, f.line)
            im = preview.barcode_image(row, self.em)
            return [self.code_tile(im, "barcode", align, f.line, mod, quiet, 2, units * mod if pattern else 0)]
        return [BarcodeRow(kind, data, mod, height, text, align, f.line)]

    def feed_module(self, kind: str, units: int, mod: int, line: int) -> int:
        """The module of a code whose bars run along the paper once its turned label turns (a barcode, PDF417), as a
        vertical barcode's do, so the same rule measured on paper: at least barcode.min_module_feed (05/11: modules 2
        and 3 did not scan, 4 did; 18/11: an EAN-13 at module 2 in a turned label did not), and
        barcode.quiet_modules of white each side, within its column. A column too narrow for that is said (Q108) with
        the width the code needs; it then gets the largest module that fits."""
        lo, quiet = int(self.p.get("barcode.min_module_feed", 4)), int(self.p.get("barcode.quiet_modules", 10))
        mod = max(mod, lo)
        fits = self.W // (units + 2 * quiet)
        if fits < mod:
            per = self.p.dpi / 25.4
            self.n.add("Q108", f"{kind} in a turned label: its bars run along the paper, so it needs module {lo} and "
                       f"{quiet} modules of white each side, {(units + 2 * quiet) * lo / per:.0f} mm across its "
                       f"column, which has {self.W / per:.0f} mm: it may not scan", line,
                       "a wider column, a longer length=, or the code in a label of its own",
                       "05/11 codes ticket; 18/11 shelf label")  # fmt: skip
            mod = max(1, fits)
        return mod

    def matrix_code(self, f: Fence, kind: str) -> list:
        """2D codes the printer cannot draw natively: always raster (R5: module >= 4 for square codes)."""
        data = self.text(f.content.strip("\n"))
        name = {"datamatrix": "Data Matrix", "pdf417": "PDF417"}[kind]
        if not data.strip():
            self.n.add("Q109", f"empty {name}: nothing printed", f.line, "write its content between the fences")
            return []
        default = 4 if kind == "datamatrix" else 2
        mod = int(f.attrs.kv.get("module", default))
        if kind == "datamatrix" and mod < int(self.p.get("qr.min_module_raster", 4)):
            self.n.add("Q101", f"datamatrix module {mod} in raster", f.line, "use module=4")
        align = self.object_align(f.attrs)
        target = self.object_width(f.attrs.kv.get("width"), f.line)
        ratio, cols = (self.whole(f.attrs, k, n, lo, f.line) for k, n, lo in (("ratio", 3, 2), ("columns", 4, 1)))

        def draw(m):  # in an inverted box without a margin of its own: code_tile gives it one
            if kind == "datamatrix":
                return imaging.datamatrix_image(data, m, 0 if self.dark else 2)
            return imaging.pdf417_image(data, m, ratio, cols, 0 if self.dark else 4)

        side = 4  # modules of white beside it in an inverted box (code_tile)
        try:
            im = draw(mod)
            if target:  # the largest integer module whose code fits the asked width
                fitted = self.fit_module(target, max(1, im.width // mod), mod, 64)
                if fitted != mod:
                    mod, im = fitted, draw(fitted)
                lo = int(self.p.get("qr.min_module_raster", 4))
                if kind == "datamatrix" and mod < lo:
                    self.n.add("Q101", f"width={f.attrs.kv['width']} gives datamatrix module {mod}", f.line,
                               f"a larger width or less data (module ≥ {lo})")  # fmt: skip
            stepped, ends = False, 4 if self.dark else 0  # an inverted box's tile: 4 modules above and below
            while self.tall_max and im.height + 2 * ends * mod > self.tall_max and mod > 1:  # a turned label: whole
                mod, stepped = mod - 1, True  # modules
                im = draw(mod)
            if stepped and kind == "datamatrix" and mod < int(self.p.get("qr.min_module_raster", 4)):
                self.n.add("Q101", f"datamatrix module {mod}, to fit the turned label's height", f.line,
                           "less data, or take it out of the turned columns")  # fmt: skip
            if self.tall_max is not None and kind == "pdf417":  # its rows of bars run along the paper once turned
                units = max(1, im.width // mod)
                turned = self.feed_module(kind, units, mod, f.line)
                if turned != mod:
                    mod, im = turned, draw(turned)
                side = int(self.p.get("barcode.quiet_modules", 10))  # beside its bars (the tile's, in an inverted box)
                if not self.dark:
                    padded = Image.new("1", (im.width + 2 * side * mod, im.height), 1)
                    padded.paste(im, (side * mod, 0))
                    im = padded
            asked, lo = mod, min(mod, 4 if kind == "datamatrix" else 2)
            while self.dark and mod > lo and im.width + 2 * side * mod > self.W:  # its tile beside it
                mod -= 1
                im = draw(mod)
            if mod < asked:
                self.n.add("Q104", f"{kind}: module {asked} made {mod} so that its white margin fits the inverted box",
                           f.line, "a wider box, a smaller width= or less data")  # fmt: skip
        except Exception:  # noqa: BLE001 - too much content (each library words it its own way)
            if kind == "datamatrix":
                self.too_much(name, data, lambda t: _encodes(imaging.datamatrix_image, t, 1), f.line)
            else:
                self.too_much(name, data, lambda t: _encodes(imaging.pdf417_image, t, 1, ratio, cols), f.line,
                              f"columns={cols}", "more columns= (wider)")  # fmt: skip
            return []
        if im.width > self.W:  # a smaller module, down to 2; never cut: a cut code does not scan
            wide, was = im.width, mod
            padded = self.tall_max is not None and kind == "pdf417"  # its module already fits its turned column
            while not padded and mod > 2 and im.width > self.W:
                mod -= 1
                im = draw(mod)
            if im.width > self.W:
                fewer = "fewer columns= (it grows longer), or less data" if kind == "pdf417" else "less data"
                least = f", {im.width} at module {mod}" if mod < was else ""
                self.n.add("Q104", f"{name} {wide} dots wide at module {was}{least} (room {self.W}): not printed, a "
                           "cut code does not scan", f.line, fewer)  # fmt: skip
                return []
            weak = kind == "datamatrix" and mod < int(self.p.get("qr.min_module_raster", 4))
            self.n.add("Q104", f"{name} {wide} dots wide at module {was} (room {self.W}): module {mod} to fit"
                       + (": it may not scan" if weak else ""), f.line, f"less data keeps module {was}")  # fmt: skip
        if self.dark:
            return [self.code_tile(im, kind, align, f.line, mod, side)]
        return [BitmapRow(imaging.place(im, self.W, align), f.line, kind)]

    def pay(self, f: Fence) -> list:
        """A payment QR code (```pay {scheme=…}): the payload from pay.py, a QR, and a caption line."""
        from babel import numbers as bnumbers

        from . import pay
        from .locales import choose
        from .model import Attrs
        from .templating import ambiguity_message, is_negative, parse_number, two_readings

        kv = {k: self.text(v) for k, v in f.attrs.kv.items()}
        name = (kv.get("scheme") or "").strip().lower()
        s = pay.SCHEMES.get(name)
        if s is None:
            near = pay.closest(name) if name else ""
            what = f"unknown scheme '{name}'" if name else "pay needs scheme="
            hint = (f"did you mean scheme={near}? " if near else "") + "schemes: " + ", ".join(pay.SCHEMES)
            self.n.add("Q111", f"pay: {what}", f.line, hint)
            return []
        label = f"pay scheme={s.name}"
        example = s.block.replace("\n", " ")
        carries = "amount" in s.attrs
        for k in kv:
            if k not in s.attrs and k not in pay.QR_ATTRS | SAID_BY_OBJECT and k != "amount" and str(kv[k]).strip():
                hint = f"write {pay.OLD_NAMES[k]}= (the old Pix name)" if k in pay.OLD_NAMES else ""
                takes = f"it takes {', '.join(s.attrs)} (bobina help pay {s.name})"
                self.n.add("M101", f"{label} does not use '{k}='", f.line, hint or takes)
        body = self.text(f.content.strip())
        if s.name == "other":
            kv["payload"] = body
        elif body:
            self.n.add(
                "M101",
                f"{label}: the block body is ignored",
                f.line,
                "attributes only; a pasted payload needs scheme=other",
            )
        loc = (self.locale or choose(self.doc.meta)).locale  # the job's one locale, as in its dates and prices
        amount = None
        if str(kv.get("amount") or "").strip() and not carries:
            self.n.add("M156", f"{label} cannot carry an amount: the payer types it", f.line, "show the price as text")
        elif str(kv.get("amount") or "").strip():
            raw = kv["amount"]
            negative = is_negative(raw)  # its own error below (also -R$ 10,00 and −10), not "reads two ways"
            both = None if negative else two_readings(raw, s.decimals)
            if both:  # 1.890: R$ 1,89 or R$ 1.890? a payment never guesses, whatever the locale
                msg, hint = ambiguity_message(raw, *both)
                self.n.add("Q111", f"{label}: {msg}", f.line, hint)
                return []
            n = parse_number(raw, bnumbers.get_decimal_symbol(loc))  # read as the caption writes it
            problem = (
                f"amount '{raw}' is not a number" if n is None
                else f"amount {raw} cannot be negative" if n < 0
                else f"amount {raw} has more than {s.decimals} decimals" if round(n, s.decimals) != n
                else ""
            )  # fmt: skip
            if problem:
                hint = f"use {round(n, s.decimals)}" if n and n > 0 else "digits, like 10.00 or 10,00"
                self.n.add("Q111", f"{label}: {problem}", f.line, hint)
                return []
            amount = float(n) if n else None  # 0: an open amount (the payer types it), as Pix always took it
        try:
            payload = s.build(kv, amount)
        except ValueError as e:
            hint = getattr(e, "hint", "") or f"example: {example}"
            self.n.add("Q111", f"{label}: {e}", f.line, f"{hint} · fields and limits: bobina help pay {s.name}")
            return []
        if not s.tested:
            why = "bobina reprints the pasted payload without checking it" if s.name == "other" else (
                f"nobody has scanned this code with {s.app or f'the {s.title} app'} yet")  # fmt: skip
            self.n.add(
                "P302", f"{label}: {why} ({pay.MARK})", f.line, "scan a printed code with the app before using it"
            )
        keep = {k: v for k, v in f.attrs.kv.items() if k in pay.QR_ATTRS - {"caption", "scheme"}}
        rows = self._qr_code(Fence(line=f.line, attrs=Attrs(set(f.attrs.classes), keep), kind="qr", content=payload),
                             resolved=True)  # fmt: skip
        return rows + self.caption_for(f.attrs, f.line, rows, auto=pay.caption(s, amount, kv, loc))

    def contact(self, f: Fence) -> list:
        """A contact or profile QR code (```contact NETWORK, the value in the body): the link from contact.py, a QR
        and a caption line. A value that makes no link: Q112, and the code is left out (the rest prints)."""
        from . import contact
        from .model import Attrs

        name = self.text(f.arg).strip().lower()
        n = contact.find(name) if name else None
        if n is None:
            near = contact.closest(name) if name else ""
            what = f"unknown network '{name}'" if name else "contact needs a network: ```contact whatsapp"
            hint = (f"did you mean {near}? " if near else "") + "networks: " + ", ".join(contact.NETWORKS)
            self.n.add("Q112", f"contact: {what}", f.line, hint)
            return []
        label = f"contact {n.name}"
        kv = {k: self.text(v) for k, v in f.attrs.kv.items()}
        for k in kv:
            if k not in contact.QR_ATTRS | SAID_BY_OBJECT and k not in (n.attrs or {}):
                takes = ", ".join([*(n.attrs or {}), "caption", "width", "module", "ecc"])
                self.n.add("M101", f"{label} does not use '{k}='", f.line, f"it takes {takes} (bobina help contact "
                           f"{n.name})")  # fmt: skip
        body = self.text(f.content).strip()
        value = body if n.group == "card" else body.split("\n")[0].strip()
        if n.group != "card" and "\n" in body:
            self.n.add("M101", f"{label}: only the first line of the block is used", f.line,
                       "one value per block: another network, another block")  # fmt: skip
        try:
            if not value:
                raise contact.ContactError(f"{label} needs a value in the block body", f"for example: {n.example}")
            payload, detail, *more = n.build(value, kv)
            for msg, hint in more[0] if more else []:  # a card line it cannot use, text= on a group link
                self.n.add("M101", msg, f.line, hint)
        except contact.ContactError as e:
            hint = e.hint or f"for example: {n.example}"
            msg = str(e) if str(e).startswith("contact ") else f"contact {e}"  # "contact whatsapp: '11 …' has …"
            self.n.add("Q112", msg, f.line, f"{hint} · bobina help contact {n.name}")
            return []
        if not n.tested:
            why = f"nobody has scanned this code with {n.app or f'the {n.title} app'} yet"
            if n.proprietary:
                why += f"; {n.proprietary}"
            self.n.add("P303", f"{label}: {why} ({contact.MARK})", f.line,
                       "scan a printed code with the app before handing it out")  # fmt: skip
        keep = {k: v for k, v in f.attrs.kv.items() if k in contact.QR_ATTRS - {"caption"}}
        rows = self._qr_code(Fence(line=f.line, attrs=Attrs(set(f.attrs.classes), keep), kind="qr", content=payload),
                             resolved=True)  # fmt: skip
        return rows + self.caption_for(f.attrs, f.line, rows, auto=contact.caption(n, detail))

    def image_width(self, width, line: int) -> int | None:
        """width= of an image (object_width: full, half, third, 50%, 30mm, dots), at most the paper's; None when
        absent: a photo then prints at its own size (a pixel is a dot), at most the paper's width."""
        w = self.object_width(width, line)
        if w is None:
            return None
        if w > self.W:
            self.n.add("I102", f"image width {w} reduced to {self.W}", line)
            w = self.W
        return w

    def image(self, src: str, attrs, line: int, alt: str = "") -> list:
        if self.r is not None and self.r.tainted_in(src):
            raise SecurityError("M312", "an image path cannot come from --data/--set values", line)
        src = self.text(src)
        self.object_words(attrs, line)
        rows = self._image(src, attrs, line)
        return rows + self.caption_for(attrs, line, rows, alt=alt or "")

    def _image(self, src: str, attrs, line: int) -> list:
        asked = self.image_width(attrs.kv.get("width"), line)
        w = asked or self.W  # until the image is open: then its own size, without width=
        try:
            page = int(attrs.kv.get("page", 1))
        except ValueError:
            page = 1
        settings = tuple(self.p.get(k) for k in ("image.dither", "image.gamma", "image.gamma_atkinson"))
        extra = (w, page, self.W, self.net, self.image_dirs, repr(self.img), settings)  # --sandbox: its own entry
        key = _image_key(src, self.doc.base_dir, attrs, extra)
        if key is not None and key in _IMAGES:  # a batch of 1000 labels with the same logo decodes it once
            host, row_im, notes, marks = _IMAGES[key]
            if host:
                self.n.add("I104", f"fetched {host}", line, "that server can see when you print")
            for code, msg, hint in notes:
                self.n.add(code, msg, line, hint)
            return [BitmapRow(row_im, line, "image", untested=marks)]
        mark = len(self.n)  # the notes of this image, said again when its cached dots are reused
        ang = self.angle(attrs, line, image=True) % 360
        cos, sin = _turn(ang)
        crop = self.crop_spec(attrs, line)
        shape = self.mask_shape(attrs, line)
        vbox = None  # a vector's crop=, in dots of the drawing as rendered

        def opened(width: int):
            return imaging.open_image(src, self.doc.base_dir, width=width, page=page, allow_net=self.net,
                                      confine=self.image_dirs, draft=crop is None)  # fmt: skip

        try:
            im = opened(max(8, w))
            vector = im.info.get("bobina.kind") == "vector"
            part = self.vector_crop(crop, attrs, line) if crop and vector else None  # fractions of the drawing
            if vector and (ang or part):  # drawn again so that what prints (the part kept, turned) is w dots wide
                fw, fh = (part[2] - part[0], part[3] - part[1]) if part else (1.0, 1.0)
                aspect = im.height * fh / max(1, im.width * fw)
                wide = min(4096, max(8, round(w / (cos + sin * aspect) / fw)))
                if wide != im.width:
                    im = opened(wide)
            if part:
                vbox = tuple(round(f * n) for f, n in zip(part, (*im.size, *im.size), strict=True))
        except sources.ImageError as e:
            self.n.add(e.code, f"image '{src[:60]}': {e}", line, e.hint or "check the path (relative to the document)")
            return []
        except Exception as e:  # noqa: BLE001
            self.n.add("I101", f"image '{src[:60]}': {e.__class__.__name__}", line, "check the path")
            return []
        if im.info.get("bobina.host"):
            self.n.add("I104", f"fetched {im.info['bobina.host']}", line, "that server can see when you print")
        vector, host = im.info.get("bobina.kind") == "vector", im.info.get("bobina.host")
        im = imaging.flatten(im)  # as an image viewer shows it (EXIF turn): the pixels crop= counts
        if crop and vector:
            im = im.crop(vbox) if vbox else im
        elif crop:
            box = self.raster_crop(crop, attrs, im.size, line)
            im = im.crop(tuple(round(v) for v in box)) if box else im
        if attrs.has("invert"):  # black and white swapped, before the turn (its corners stay paper) and the mask
            im = ImageOps.invert(im)
        across = im.width * cos + im.height * sin  # how wide the turned image is: what is fitted to the paper
        if asked is None and not vector:  # never enlarged unasked: a 1-pixel image is a dot, not a black square
            w = max(1, min(w, round(across)))
        if ang % 90:
            right = im.width if cos >= sin else im.height  # the nearest right angle would fit this side
            kept = right / max(1.0, across)
            if kept < 0.9:
                said = attrs.kv.get("rotate")
                self.n.add("I110", f"rotate={said}: the image prints at {kept:.0%} of its size so its corners stay"
                           " on the paper", line, "a right angle (90, 180, 270) keeps it bigger")  # fmt: skip
        if across > 2 * w and min(im.size) > 1:  # a 40 MP photo: turned and sampled small, never at full size
            f = max(1, int(across // (2 * w)))
            im = im.reduce(f) if f > 1 else im
        kind, level = self.treatment(im, attrs, vector, line, src)  # on the source: a slant's soft edges never decide
        im = self.turn(im, ang, attrs, line)
        default_gamma = (
            self.p.get("image.gamma_atkinson", 1.5) if kind == "atkinson" else self.p.get("image.gamma", 1.8)
        )
        gamma = float(attrs.kv.get("gamma", self.img.get("gamma", default_gamma)))
        align = self.object_align(attrs)
        bw = imaging.photo(im, w if asked is None else max(8, w), gamma, kind, level=level, flat=True)
        if shape:  # at the printed size: a clean edge, paper outside
            bw = imaging.masked(bw, shape, self.mask_radius(attrs, bw.size, line) if shape == "rounded" else 0)
        self.image_said(bw, src, asked, line)
        placed = imaging.place(bw, self.W, align)
        notes = tuple((n.code, n.message, n.suggestion) for n in list(self.n)[mark:] if n.code != "I104")
        marks = ("drawing-grey",) if isinstance(level, tuple) else ()
        if key is not None:
            _remember(key, (host, placed, notes, marks))
        return [BitmapRow(placed, line, "image", untested=marks)]

    def image_said(self, bw: Image.Image, src: str, asked, line: int) -> None:
        """What would surprise on paper, from the dots about to print: no ink at all (I113), a line a dot thin
        (B101), longer than a metre (I112)."""
        name, per = _image_name(src), self.p.dpi / 25.4
        if ImageOps.invert(bw.convert("L")).getbbox() is None:
            self.n.add("I113", f"{name} has no ink: it prints {bw.height / per:.0f} mm of blank paper", line,
                       "the file is blank, or white on a transparent background (paper is white): save its drawing in "
                       "a dark colour")  # fmt: skip
        elif min(bw.size) < 2:
            grows = bw.width < 2 or (asked is None and bw.width < self.W)
            self.n.add("B101", f"{name} prints {bw.width}x{bw.height} dots: a line 1 dot thin prints broken",
                       line, "width= enlarges it (a pixel prints as a dot)" if grows else
                       "a taller image, or a divider (---) for a line")  # fmt: skip
        mm = bw.height / per
        if mm > IMAGE_LONG_MM:
            long = f"{mm / 1000:.0f} m" if mm >= 10_000 else f"{mm / 1000:.1f} m"
            self.n.add("I112", f"{name} prints {long} long ({bw.height} dots)", line,
                       "a smaller width=, or crop= (crop=0,0,100%,10% keeps the top tenth)")  # fmt: skip

    def crop_spec(self, attrs, line: int):
        """crop=x,y,w,h parsed (imaging.parse_crop), or None: absent, or not four numbers (M101)."""
        given = attrs.kv.get("crop")
        if given is None:
            return None
        spec = imaging.parse_crop(given)
        if spec is None:
            self.n.add("M101", not_a_value("crop", given, "the image prints whole"), line, CROP_HINT)
        return spec

    def raster_crop(self, spec, attrs, size: tuple[int, int], line: int):
        """The box crop= keeps of a photo `size` pixels big (as a viewer shows it); None: none of it is in the image,
        printed whole. Partly outside: kept to the image. Both said (I111), with the image's size."""
        box, clamped = imaging.crop_box(spec, size)
        given, (W, H) = attrs.kv["crop"], size
        if box is None:
            self.n.add("I111", f"crop={given} is outside the {W}x{H} px image or has no size: printed uncropped", line,
                       CROP_HINT)  # fmt: skip
        elif clamped:
            x0, y0, x1, y1 = (round(v) for v in box)
            self.n.add("I111", f"crop={given} goes past the {W}x{H} px image: cut to {x0},{y0},{x1 - x0},{y1 - y0}",
                       line, "x + width and y + height within the image's size")  # fmt: skip
        return box

    def vector_crop(self, spec, attrs, line: int):
        """crop= of an SVG or PDF page, in percentages of the drawing (it has no pixels: it is drawn at the size it
        prints), as fractions (left, top, right, bottom); None: printed whole (M101 for pixels, I111 outside)."""
        given = attrs.kv["crop"]
        if any(v and not pct for v, pct in spec):  # 0 is 0 in any unit
            self.n.add("M101", f"crop={given}: an SVG or PDF is cropped in percentages: printed uncropped", line,
                       "crop=0,0,50%,50% (the top-left quarter)")  # fmt: skip
            return None
        box, clamped = imaging.crop_box(spec, (100, 100))
        if box is None:
            self.n.add("I111", f"crop={given} is outside the drawing or has no size: printed uncropped", line,
                       CROP_HINT)  # fmt: skip
            return None
        if clamped:
            x0, y0, x1, y1 = box
            self.n.add("I111", f"crop={given} goes past the drawing: cut to {x0:g}%,{y0:g}%,{x1 - x0:g}%,"
                       f"{y1 - y0:g}%", line, "x + width and y + height within 100%")  # fmt: skip
        return tuple(v / 100 for v in box)

    def mask_shape(self, attrs, line: int) -> str | None:
        """mask=circle|ellipse|rounded, or None (absent, or unknown: M101 with the shapes). radius= goes with
        mask=rounded only (M101 otherwise)."""
        given = attrs.kv.get("mask")
        shape = None if given is None else str(given).strip().lower()
        if shape is not None and shape not in imaging.MASKS:
            self.n.add("M101", not_a_value("mask", given, "the image prints whole"), line,
                       "mask=circle, mask=ellipse or mask=rounded radius=3mm")  # fmt: skip
            shape = None
        if "radius" in attrs.kv and shape != "rounded":
            self.n.add("M101", "radius= does nothing without mask=rounded", line, "mask=rounded radius=3mm")
        return shape

    def mask_radius(self, attrs, size: tuple[int, int], line: int) -> int:
        """radius= of mask=rounded in dots: 12 (dots), 12px, 3mm, or 10% of the shorter side (the default)."""
        short = min(size)
        given = attrs.kv.get("radius")
        text = str(MASK_RADIUS if given is None else given).strip().lower().replace(",", ".")
        n, unit = _length(text) or (None, "")
        if n is None:
            self.n.add(
                "M101",
                not_a_value("radius", given, "10% of the shorter side, the default"),
                line,
                "3mm, 12 (dots) or 10% (of the shorter side)",
            )
            n, unit = float(MASK_RADIUS.removesuffix("%")), "%"
        return round(short * n / 100) if unit == "%" else self.p.mm_to_dots(n) if unit == "mm" else round(n)

    def turn(self, im, ang: float, attrs, line: int = 0) -> Image.Image:
        """The source turned clockwise by `ang` (rotate=, .flip), then mirrored (mirror=x|y|xy, .mirror = x), before
        it is fitted to the paper: a tall photo turned sideways still fills the width, and a slanted one fits whole,
        its corners white."""
        if ang:
            exact = ang % 90 == 0
            im = im.rotate(-ang, expand=True, fillcolor=(255, 255, 255),
                           resample=Image.NEAREST if exact else Image.BICUBIC)  # fmt: skip
        across, down = self.mirror_axes(attrs, line)
        if across:
            im = ImageOps.mirror(im)
        return ImageOps.flip(im) if down else im

    def mirror_axes(self, attrs, line: int) -> tuple[bool, bool]:
        """(left-right, top-bottom) from mirror=x|y|xy, or .mirror (left-right)."""
        value = attrs.kv.get("mirror")
        if value is None:
            return attrs.has("mirror"), False
        axes = str(value).strip().lower()
        if axes in MIRRORS:
            return MIRRORS[axes]
        self.n.add(
            "M101", not_a_value("mirror", value, "not mirrored"), line, "x (left-right), y (top-bottom) or xy (both)"
        )
        return False, False

    def treatment(self, im, attrs, vector: bool, line: int, src: str) -> tuple[str, int | tuple[int, int] | None]:
        """(dither kind, threshold level; None: the level between ink and paper, from the image). Written wins:
        threshold=N%, .threshold (level from the image), .dither (always a photo dither), dither=KIND; then the
        document's image: dither; vectors are line art; otherwise bobina looks (imaging.line_art): a logo prints
        sharp (in two inks: a pair of levels, imaging.ink_levels), a photo is dithered. dither=threshold written
        anywhere keeps its fixed cut at 128."""
        default = imaging.DITHERS.get(str(self.img.get("dither", self.p.get("image.dither", "fs"))), "fs")
        given = attrs.kv.get("threshold")
        if given is not None:
            try:
                pct = float(str(given).strip().removesuffix("%"))
                if not 0 < pct < 100:
                    raise ValueError
            except ValueError:
                self.n.add(
                    "M101",
                    not_a_value("threshold", given, "the default cut"),
                    line,
                    "a percentage from 1% to 99% (higher: more black)",
                )
                return "threshold", None
            return "threshold", round(255 * pct / 100)
        if attrs.has("threshold"):
            return "threshold", None
        if attrs.has("dither"):  # the photo look, even when the default is a threshold
            return (default if default != "threshold" else "fs"), None
        if "dither" in attrs.kv:
            name = str(attrs.kv["dither"])
            if name not in imaging.DITHERS:
                self.n.add(
                    "M101",
                    not_a_value("dither", name, "floyd-steinberg, the default"),
                    line,
                    "floyd-steinberg, atkinson, bayer or threshold",
                )
            kind = imaging.DITHERS.get(name, "fs")
            return kind, 128 if kind == "threshold" else None
        if vector:
            return "threshold", 128  # rendered at the paper width: crisp edges already
        if "dither" in self.img or default == "threshold":  # the document or the profile chose for every image
            return default, 128 if default == "threshold" else None
        name = _image_name(src, phrase=False)
        if imaging.line_art(im):  # what bobina saw, what it did, and how to get the other look
            inks = imaging.ink_levels(im)
            if inks:  # one cut would merge the light ink into the dark one (text on it vanishes) or into the paper
                self.n.add("I109", f"{name} looks like a drawing in two inks: the dark one printed black, the light "
                           "one grey", line, "{.dither} to dither it; {threshold=60%} for black and white")  # fmt: skip
                return "threshold", inks
            self.n.add("I109", f"{name} looks like a drawing: printed in black and white", line,
                       "{.dither} to dither it; {threshold=60%} moves the cut")  # fmt: skip
            return "threshold", None
        self.n.add("I109", f"{name} looks like a photo: dithered", line, "{.threshold} for black and white")
        return default, None

    def table(self, t: Table, indent: int) -> list:
        """Monospace grid: columns line up exactly in the native font. orientation=vertical turns it along the
        paper (table_turned); auto (the default) does so only at the top level, when the columns cannot keep
        TABLE_MIN characters each and the turned print is not much longer than the standing one. A header of
        empty cells is no header (Pandoc's headerless pipe table): no header line, no rule under it. style= draws it
        (table_pieces); font=/size= draw it as an image in that font, its columns as wide as the font's "0"."""
        self.table_attrs(t)
        style = self.table_style(t)
        face = self.table_font(t)
        ncol = len(t.header)
        given = self.table_columns(t, ncol)
        whole = Attrs({c for c in TABLE_TEXT if t.attrs.has(c)})  # .bold under the table: every row, titles too
        head = [
            _styled(self.table_cell(c, t.line, bold=style != "receipt"), _at(t.heads, i, Attrs()), t.head_row, whole)
            for i, c in enumerate(t.header)
        ]
        rows_at = [*t.row_lines, *[t.line] * (len(t.rows) - len(t.row_lines))]
        body = [
            [_styled(self.affixed(self.table_cell(c, at), *given[i][1:]), _cell(t, k, i), _row(t, k), whole)
             for i, c in enumerate([*r[:ncol], *[[]] * (ncol - len(r))])]
            for k, (r, at) in enumerate(zip(t.rows, rows_at, strict=True))
        ]  # fmt: skip
        if any(c.shade for r in [head, *body] for cell in r for c in cell):  # [words]{.shade} in a cell
            self.grey_said(face[1] if face else self.p.cell[1], t.line)
        spans = [self.table_spans(t, k, body[k], rows_at[k]) for k in range(len(body))]
        if not any(head):
            head = None
            if not body:
                return []
        stretched = None if face else self.stretch(t.attrs.kv.get("size"))
        head, body = self.table_white(t, head, body, style, face, stretched or (1, 1))
        marked = any(c.heavy for r in ([head] if head else []) + body for cell in r for c in cell)
        every = [c for r in ([head] if head else []) + body for c in r]
        leading = self.attr_dots(t.attrs, "leading", self.said_at(t, "leading="), 200)
        leading = self.leading if leading is None else leading  # the front matter's spacing: {leading: …}
        tall = (stretched or (1, 1))[1]
        if not face and leading is not None and self.p.cell[1] * tall + leading > 255:
            self.leading_too_large(leading, tall, self.said_at(t, "leading="), own="leading" in t.attrs.kv)
        if face:
            ink = _FontInk(self, *face, self.said_at(t, "font=" if "font" in t.attrs.kv else "size="), every, leading)
        else:
            ink = _NativeInk(self, stretched or (1, 1), leading)
            if stretched:
                self.jagged(stretched, self.said_at(t, "size="))
        if marked and (face is None or "bold" not in ink.fonts.get(True, "").lower()):  # native, or no bold file:
            self.untested.add("inverted-bold")  # drawn heavy (P301); a bold face is R2-12's
        if face and style == "header-invert" and head and ink.px < int(self.p.get("raster.invert_min_px", 20)):
            self.n.add("F204", f"inverted titles at {ink.px}px close up", self.said_at(t, "style="),
                       "use size=20px or more, or style=receipt", "R2-12")  # fmt: skip
        self.table_title_marks(t, head, style)
        titles = head and style != "header-invert" and _any_class([t.head_row, *t.heads], "invert")
        inverted = [t.line] if titles else []
        shown = [[_cell(t, k, i) for i in range(ncol) if spans[k][i]] for k in range(len(body))]  # covered: none
        inverted += [at for k, at in enumerate(rows_at) if _any_class([_row(t, k), *shown[k]], "invert")]
        if face and inverted and ink.px < int(self.p.get("raster.invert_min_px", 20)):
            self.n.add("F204", f"inverted cells at {ink.px}px close up", inverted[0],
                       "use size=20px or more, or leave out .invert", "R2-12")  # fmt: skip
        # a cell spanning columns counts in none of them: its text wraps in their widths and the spaces between them
        cols = [[*([head[i]] if head else []), *(r[i] for r, s in zip(body, spans, strict=True) if s[i] == 1)]
                for i in range(ncol)]  # fmt: skip
        natural = [max([0, *(ink.units(c) for c in col)]) for col in cols]
        longest = [_longest(col, ink.units) for col in cols]
        in_body = [_longest(col[1:] if head else col, ink.units) for col in cols]  # a header word gives way first
        # what a column needs for its body cells whole and its title wrapped, never cut: a title wraps first
        titled = [min(n, max([_longest(col[:1], ink.units), *(ink.units(c) for c in col[1:])])) if head else n
                  for n, col in zip(natural, cols, strict=True)]  # fmt: skip
        for k, i, sink in self.table_sinks(t, body, spans, rows_at, ink):  # a cell with size=: as wide as it prints
            whole_units = self.ink_units(ink, sink, sink.units(body[k][i]))
            word = self.ink_units(ink, sink, _longest([body[k][i]], sink.units))
            natural[i] = max(natural[i], whole_units)
            longest[i], in_body[i] = max(longest[i], word), max(in_body[i], word)
            titled[i] = min(natural[i], max(titled[i], whole_units))
        # a column is never narrower than its title's longest word (Qtd, never Q/t/d): a data word is cut first
        words = [min(n, _longest(col[:1], ink.units)) if head else 0 for n, col in zip(natural, cols, strict=True)]
        if ink.native:  # the printer font's columns, fewer when stretched wider (2x1)
            room = self.cols // ink.wh[0] - ink.lead(indent)
        else:
            room = (self.W - indent * self.p.cell[0]) * 64 // ink.scale
        cap = room - (ncol - 1) - (1 if style == "grid" else 0)  # grid: half a column each side for the border
        words = [w if w <= cap else 0 for w in words]  # a title word wider than the paper is cut whatever happens
        fixed = self.column_shares([self.column_units(w, ink, t.line) for w, _, _ in given], cap)
        # L108: every table of 2 columns or more, and one with settings or a size
        say = ncol > 1 or face is not None or stretched is not None or any(c.kv for c in t.columns)
        wide = [max([0, *(ink.units([c]) for cell in col for c in cell if c.wide)]) for col in cols]
        hard = [max(w, 1 if n or f else 0) for w, n, f in zip(wide, natural, fixed, strict=True)]
        lay = _Lay(fixed, [max(h, min(2, n)) for h, n in zip(hard, natural, strict=True)], hard, room, say)
        lay.doc_font = face is not None and "font" not in t.attrs.kv and "size" not in t.attrs.kv
        lay.head_slots = self.table_slots(t, t.heads, [1] * ncol, t.head_row, ncol)
        lay.slots = [self.table_slots(t, _at(t.cells, k, []), spans[k], _row(t, k), ncol) for k in range(len(body))]
        orientation = t.attrs.kv.get("orientation", "auto")
        if orientation not in ("auto", "horizontal", "vertical"):
            self.n.add(
                "M101",
                not_a_value("orientation", orientation, "auto, the default"),
                self.said_at(t, "orientation="),
                "auto, horizontal or vertical",
            )
            orientation = "auto"
        if indent and orientation == "vertical":  # a quote's bar or a list's indent cannot follow a turned table
            self.n.add("M101", "orientation=vertical: only a table outside quotes and lists turns",
                       self.said_at(t, "orientation="), "move the table out of the quote or list")  # fmt: skip
        if orientation == "vertical" and not indent:
            return self.table_turned(t, head, body, natural, style, ink, lay)
        # each way of printing it says its own problems; only the one that prints is heard
        floors = (longest, in_body, titled, words)
        standing, said = self.trial(
            lambda: self.table_standing(t, head, body, natural, floors, indent, cap, style, ink, lay)
        )
        # a table with column widths turns only when it cannot stand even with them shrunk to 1 column and the auto
        # ones at 2 (then it must: never past the paper's edge); otherwise L107 scales the widths down
        free = all(w is None for w in fixed)
        must = _fit_fixed(lay, cap)[2] in ("squeezed", "cut")  # standing, it would not fit at all
        # cramped: columns of fewer than TABLE_MIN letters, or titles whose words cannot stand whole (Q/t/d)
        cramped = free and (
            sum(min(w, TABLE_MIN) for w in natural) > cap
            or sum(max(w, h) for w, h in zip(words, lay.hard, strict=True)) > cap
        )
        if orientation == "auto" and not indent and (must or cramped) and not _pairs(t, head, style, lay):
            turned, said_turned = self.trial(lambda: self.table_turned(t, head, body, natural, style, ink, lay))
            along = self.rows_height(turned)
            # never metres of paper where a few wrapped lines do: up to twice the standing length, or TURN_FREE_MM;
            # but columns of fewer than TABLE_MIN / 2 characters on average cannot be read standing: always turned
            if (
                must
                or cap < ncol * TABLE_MIN / 2
                or along <= max(2 * self.rows_height(standing), self.p.mm_to_dots(TURN_FREE_MM))
            ):
                self.hear(said_turned)
                self.n.add(
                    "L106",
                    f"a table of {ncol} columns does not fit across the paper: it prints VERTICALLY, about "
                    f"{along / (self.p.dpi / 25.4):.0f} mm along the paper",
                    t.line,
                    "read it with the header on the right; orientation=vertical silences this, "
                    "orientation=horizontal keeps it standing (narrow wrapped columns)",
                )
                return turned
        self.hear(said)
        if "width" in t.attrs.kv:
            self.n.add("M101", f"width={t.attrs.kv['width']}: a standing table always fills its width",
                       self.said_at(t, "width="),
                       "width= places a turned table (orientation=vertical); .compact keeps one narrow")  # fmt: skip
        return standing

    def trial(self, build) -> tuple:
        """What build() returns and the problems it found, kept apart from the job's (hear() adds them)."""
        outer, self.n = self.n, Nudges()
        try:
            return build(), self.n
        finally:
            self.n = outer

    def hear(self, said: Nudges) -> None:
        for x in [*said, *said.check_only]:
            self.n.add(x.code, x.message, x.line, x.suggestion, x.evidence)

    @staticmethod
    def said_at(t: Table, name: str) -> int:
        """The line a table's attribute (".compact", "width=") was written on: its problems are said there."""
        return t.attr_lines.get(name, t.line)

    def table_attrs(self, t: Table) -> None:
        """M101 for the attributes a table does not take (the parser already named the unknown ones, block() the
        image ones), one per line they were written on."""
        from .parser import KNOWN_CLASSES, KNOWN_KEYS

        a = t.attrs
        idle = [f".{c}" for c in sorted((a.classes & KNOWN_CLASSES) - TABLE_CLASSES - set(IMAGE_ONLY))]
        idle += [f"{k}=" for k in sorted(a.kv) if k in KNOWN_KEYS and k not in TABLE_KEYS and k not in IMAGE_ONLY]
        by_line: dict[int, list[str]] = {}
        for name in idle:
            by_line.setdefault(self.said_at(t, name), []).append(name)
        for line, names in sorted(by_line.items()):
            hint = TABLE_HINT
            kind = str(a.kv.get("type", "")).lower().rstrip("s")
            if "type=" in names and kind in ("line", "bar", "area", "sparkline"):  # a chart meant: chart= names it
                hint = f"chart={kind} draws the table as a chart (bobina help chart)"
            self.n.add("M101", f"{', '.join(names)} {'does' if len(names) == 1 else 'do'} nothing on a table", line,
                       hint)  # fmt: skip

    def table_style(self, t: Table) -> str:
        """style= on the table's {…} line; anything else is said (M101) and the table prints plain."""
        given = t.attrs.kv.get("style")
        if given is None or given in TABLE_STYLES:
            return given or "plain"
        at = self.said_at(t, "style=")
        if given.lower() in TABLE_STYLES:
            self.n.add("M101", f"style={given}: values are lowercase", at, f"write style={given.lower()} (printed "
                       "plain)")  # fmt: skip
        else:
            self.n.add("M101", f"style={given}: unknown style; {', '.join(TABLE_STYLES)}", at, "printed plain")
        return "plain"

    def table_font(self, t: Table) -> tuple[str, int] | None:
        """(family, px) when the table's {…} line gives font= or size=: it is drawn in that font at that size, as
        a raster paragraph is (rasterfont.px_for). size= alone keeps the body font; with the printer font it is
        Terminus (made for small sizes), or the printer font's own look (Spleen, cut for its height) at a whole
        multiple of that height. Neither: the document's body font and size when the front matter sets a raster body
        font or a size in px or mm (table_doc_font), as {font=body size=…} under it. None: the printer font,
        natively."""
        kv = t.attrs.kv
        own = "font" in kv or "size" in kv
        if not own and not self.table_doc_font():
            return None
        fam = self.family(kv.get("font") or self.fonts.get("body", "native"))
        size = str(kv.get("size") or ("" if own else self.size))
        if fam.lower() == "native" and (not size or self.stretch(size)):
            return None  # 1x2, 2x1: the printer font's own cells, stretched (_NativeInk)
        doc_px = rasterfont.px_for(self.size, self.p, 20)  # an unreadable size= falls back to the document's
        px = rasterfont.px_for(size or self.size, self.p, doc_px, self.n, self.said_at(t, "size=" if size else "font="))
        if fam.lower() == "native":
            fam = "Spleen" if px % self.p.cell[1] == 0 else "Terminus"
        return fam, px

    def table_doc_font(self) -> bool:
        """Whether a table without font= or size= of its own is drawn in the document's body font and size: the
        front matter sets a raster body font (fonts: {body: …}) or a size in px or mm (size: 12px)."""
        return self.family(self.fonts.get("body", "native")).lower() != "native" or bool(UNIT_RE.match(self.size))

    def table_columns(self, t: Table, ncol: int) -> list[tuple[str | None, str, str]]:
        """Each column's settings from the end of its title cell: (width, prefix, suffix), width None for auto. A
        width in capitals is said (M101) and the column is auto."""
        out = []
        for i in range(ncol):
            kv = t.columns[i].kv if i < len(t.columns) else {}
            width = kv.get("width")
            if width == "auto":
                width = None
            elif width is not None and width != width.lower():
                self.n.add("M101", f"width={width}: values are lowercase", t.line,
                           f"write width={width.lower()} (the column shares what is left until then)")  # fmt: skip
                width = None
            out.append((width, kv.get("prefix", ""), kv.get("suffix", "")))
        return out

    def column_units(self, width: str | None, ink, line: int) -> int | float | None:
        """A column's width= in the ink's columns (the printer font's, or the "0" of a table's font): 7ch as it is;
        anything else as object_width reads it (one set of units and hints), 20mm and dots as many whole columns as
        fit in them; 30% (and half, third): the share of the table's text room, a float (column_shares). None:
        auto, or unreadable (M101)."""
        if width is None:
            return None
        m = COLUMN_CH_RE.fullmatch(width.replace(",", "."))
        if m:
            n = math.floor(float(m.group(1)))
            if n < 1:
                self.n.add("M101", not_a_value("width", width, "auto, the default"), line, COLUMN_WIDTH_HINT)
                return None
            return n
        dots = self.object_width(width, line, COLUMN_WIDTH_HINT, "auto, the default")
        if dots is None:
            return None
        if width in FRACTIONS:
            return FRACTIONS[width]
        if width.endswith("%"):  # object_width read it already
            return float(width[:-1].replace(",", ".")) / 100
        return max(1, ink.from_dots(dots))

    @staticmethod
    def column_shares(given: list, cap: int) -> list[int | None]:
        """The columns given a share of the text room (a float from column_units) in whole columns, at least 1:
        the floors of their shares, the largest remainders taking the rest, so shares adding up to 100% fill the
        text room exactly."""
        shares = [i for i, g in enumerate(given) if isinstance(g, float)]
        out = list(given)
        exact = {i: cap * given[i] for i in shares}
        for i in shares:
            out[i] = max(1, math.floor(exact[i]))
        left = math.floor(round(sum(exact.values()), 6)) - sum(out[i] for i in shares)
        for i in sorted(shares, key=lambda i: exact[i] - math.floor(exact[i]), reverse=True)[: max(0, left)]:
            out[i] += 1
        return out

    def affixed(self, cells: list[Cell], prefix: str, suffix: str) -> list[Cell]:
        """A body cell with its column's prefix= and suffix= (the author's text, in the style of the value's first
        and last letter); an empty cell gets neither. The value itself is never read again: data stays literal."""
        if not cells or not (prefix or suffix):
            return cells

        def made(text: str, like: Cell) -> list[Cell]:
            return [replace(like, ch=ch, wide=is_wide(ch)) for ch in self.text(text) if ch != "\n"]

        return [*made(prefix, cells[0]), *cells, *made(suffix, cells[-1])]

    def table_note(self, t: Table, head, widths: list[int], ink, lay: _Lay, style: str, turned: bool) -> None:
        """L108 (said only by bobina check): the width each column got and the spaces between them, in the ink's
        columns, for a table of 2 columns or more, or with column settings or a font: each named by its title (a
        <br> in it as a space), else by its place (col 2). A table in the document's font says so."""
        if not lay.say:
            return
        names = []
        for i, w in enumerate(widths):
            title = "".join(icons.shown(c.ch) for c in head[i]) if head and i < len(head) else ""
            names.append(f"{' '.join(title.replace(BREAK, ' ').split()) or f'col {i + 1}'}: {w}")
        gaps = len(widths) - 1
        border = 1 if style == "grid" else 0
        used = sum(widths) + gaps + border
        extra = f"+{gaps} gap{'s' if gaps != 1 else ''}" + (" +1 border" if border else "")
        if ink.native:
            unit = "" if ink.wh == (1, 1) else f" in printer-font {ink.wh[0]}x{ink.wh[1]} columns"
        else:
            unit = f" in {ink.fam} {ink.px}px columns" + (" (the document's font and size)" if lay.doc_font else "")
        total = f"{used} along the paper" if turned else f"{used} of {lay.room}"
        if not turned and _pairs(t, head, style, lay):
            self.n.add("L108", f"a table of pairs{unit or ' in printer-font columns'}: each row splits its {used} "
                       "columns by its own text, the right cell at the right edge (else on the left's last line, "
                       "or below)", t.line,
                       "a width= keeps one set of columns for every row: | | {width=9ch} |")  # fmt: skip
            return
        what = "turned table, column widths" if turned else "column widths"
        self.n.add("L108", f"{what}{unit}: {' · '.join(names)} ({extra} = {total})", t.line,
                   'width= at the end of a title cell sets a column: | Price {width=9ch} |')  # fmt: skip

    def table_white(self, t: Table, head, body, style: str, face, wh: tuple[int, int]) -> tuple:
        """A table's cells through whiten: on a black box the titles of style=header-invert or of a title row with
        .invert, each body row with .invert after it, each cell with its own .invert; elsewhere a span's inverted
        words. In an inverted box the other way round: what is not on a black box is white. P301: Layout.table,
        once it knows the font."""
        size = (lambda c: (face[1], f"{face[1]}px")) if face else self.printer_size(wh)

        def white(cells, attrs):
            return self.whiten(cells, _any_class(attrs, "invert") != self.dark, t.line, size, table=True,
                               untested=False)  # fmt: skip

        if head:
            whole = Attrs({"invert"} if style == "header-invert" else set())
            head = [white(c, [_at(t.heads, i, Attrs()), t.head_row, whole]) for i, c in enumerate(head)]
        return head, [[white(c, [_row(t, k), _cell(t, k, i)]) for i, c in enumerate(r)] for k, r in enumerate(body)]

    def table_cell(self, runs, line: int, bold: bool = False) -> list[Cell]:
        """A cell's text as styled cells (**bold**, *italic*, ~~strike~~ as in a paragraph), on one line, without
        the spaces around it (any kind: a header of no-break spaces is empty). A span's size= or font= does nothing
        in a cell: M101."""
        idle = [k for k, on in (("size=", any(r.size for r in runs)), ("font=", any(r.font for r in runs))) if on]
        if idle:
            self.n.add("M101", f"{' and '.join(idle)} on a span in a table cell {'does' if len(idle) == 1 else 'do'} "
                       "nothing", line, CELL_HINT)  # fmt: skip
        lines: list[list[Cell]] = [[]]
        for r in runs:  # a <br> (the parser's CELL_BREAK run) starts a line; a value's own newline is a space
            if r.text == CELL_BREAK:
                lines.append([])
            else:
                lines[-1] += [c or Cell(" ") for c in self.cells_from_runs([r], {"bold": bold})]
        for ln in lines:
            while ln and ln[0].ch.isspace():
                ln.pop(0)
            while ln and ln[-1].ch.isspace():
                ln.pop()
        while len(lines) > 1 and not lines[-1]:  # a <br> at the end of a cell adds no line (as in HTML)
            lines.pop()
        return [c for k, ln in enumerate(lines) for c in [*([Cell(BREAK)] if k else []), *ln]]

    def table_title_marks(self, t: Table, head, style: str) -> None:
        """What the title row's {…} or its cells' .invert and .shade cannot do, said (M101): a table whose titles
        are empty prints no title row to style (nor does style=receipt or header-invert); style=header-invert titles
        are white on black already."""
        if not head and style in ("receipt", "header-invert"):  # styles of the title row alone
            self.n.add("M101", f"style={style} does nothing here: the titles are empty, no title row prints",
                       self.said_at(t, "style="), "write the titles (| Item | Price |), or a style for the rows: "
                       "lines, zebra or grid")  # fmt: skip
        names = sorted({f".{c}" for a in [t.head_row, *t.heads] for c in a.classes})
        if not head and names:
            self.n.add("M101", f"{' '.join(names)} on the title row: its titles are empty, no title row prints",
                       t.line, "style the rows instead: | TOTAL | 9,00 | {.bold}")  # fmt: skip
            return
        dark = [n for n in names if n in (".invert", ".shade")]
        if head and style == "header-invert" and dark:
            self.n.add("M101", f"{' '.join(dark)} on the titles does nothing with style=header-invert: they are "
                       "white on black already", t.line, "leave it out, or use another style=")  # fmt: skip

    def table_spans(self, t: Table, k: int, row: list[list[Cell]], at: int) -> list[int]:
        """How many columns each cell of body row k takes (span= at the end of a cell; 0: covered by the one
        before). It starts where it is written and goes to the end (all) or over N columns; past the end of the
        row it stops there, and before a covered cell with text (nothing disappears): both said (M101)."""
        ncol = len(row)
        styles = _at(t.cells, k, [])
        out = [1] * ncol
        i = 0
        while i < ncol:
            given = _at(styles, i, Attrs()).kv.get("span")
            n = 1 if given is None else self.span_value(given, ncol - i, at)
            left = ncol - i
            if n > left:
                self.n.add("M101", f"span={given}: {left} column{'s' if left != 1 else ''} from here to the end of the "
                           "row", at, "it spans to the end of the row (span=all says so)")  # fmt: skip
                n = left
            for j in range(i + 1, i + n):
                if row[j]:
                    shown = "".join(icons.shown(c.ch) for c in row[j]).replace(BREAK, " ")[:20]
                    self.n.add(
                        "M101", f"span={given} stops before '{shown}': that cell has text", at,
                        "leave the cells it covers empty, or out: a row may have fewer cells than the title",
                    )  # fmt: skip
                    n = j - i
                    break
            for j in range(i + 1, i + n):  # an empty covered cell's own {…} has no cell left to style: said
                own = _at(styles, j, Attrs())
                names = [f".{c}" for c in sorted(own.classes)] + [f"{k}=" for k in sorted(own.kv)]
                if names:
                    self.n.add("M101", f"{' '.join(names)} on a cell covered by span={given} does nothing", at,
                               f"put it at the end of the spanning cell, in its {{span={given} …}}")  # fmt: skip
            out[i : i + n] = [n] + [0] * (n - 1)
            i += n
        return out

    def span_value(self, given: str, left: int, at: int) -> int:
        """span=all (the columns left) or a whole number from 1; anything else is said (M101) and the cell keeps
        its own column."""
        if given == "all":
            return left
        if re.fullmatch(r"\d+", given) and int(given) >= 1:
            return int(given)
        if given.lower() == "all":
            self.n.add("M101", f"span={given}: values are lowercase: span=all", at, "the cell prints in its own column")
        else:
            self.n.add("M101", f"span={given}: a whole number from 1, or all", at, "the cell prints in its own column")
        return 1

    @staticmethod
    def table_slots(t: Table, styles: list[Attrs], spans: list[int], row: Attrs, ncol: int) -> list[_Slot]:
        """A row's cells on the columns: where each starts and ends (a span covers several), its alignment (its
        own .left/.center/.right, else its row's, else its column's) and whether it is inverted or shaded."""
        out, i = [], 0
        while i < ncol:
            own = _at(styles, i, Attrs())
            n = max(1, spans[i])
            align = next((a for a in ("left", "center", "right") if own.has(a)), None)
            align = align or next((a for a in ("left", "center", "right") if row.has(a)), None)
            out.append(_Slot(i, i + n - 1, align or _at(t.aligns, i, "left"), own.has("invert"), own.has("shade")))
            i += n
        return out

    def rows_height(self, rows: list) -> int:
        from . import preview

        return preview.heights(rows, self.p, self.em)

    def table_standing(self, t, head, body, natural, longest, indent: int, cap: int, style: str, ink, lay) -> list:
        """Columns as wide as their text; when the paper is narrower, a title wider than its column's body wraps
        first (the widest first, down to its body cells whole: `longest[2]`), then the widest gives way, down to its
        longest word (`longest`: with the header's, else the body's only, else the body's with its longest words
        cut), so a header word gives way before any data word: a cut word is said (L101). A column given a width
        keeps it and the others share the rest; widths wider than the paper shrink in proportion, the others keeping
        2 (L107)."""
        auto = [i for i, f in enumerate(lay.fixed) if f is None]
        widths, most, why = _fit_fixed(lay, cap)
        if why:
            self.table_squeezed(t, why, lay, style, ink)
        auto_natural = [natural[i] for i in auto]
        sub = self.share(auto_natural, [[ws[i] for i in auto] for ws in longest], max(0, cap - sum(widths)), most,
                         [lay.hard[i] for i in auto])  # fmt: skip
        for i, w in zip(auto, sub, strict=True):
            widths[i] = w
        keep = [max(h, min(n, w)) for h, n, w in zip(lay.hard, natural, longest[0], strict=True)]
        # the column that takes the spare room: the widest auto column of text (ties: the first; none: the widest
        # auto column with any text of its own, an empty one needing nothing): an item's description, a total's
        # label. Text: left-aligned, with a letter in a body cell of its own (a column of codes or numbers is not
        # text, even left-aligned; a span's text is no column's own). A span that needs room widens it too, when
        # it covers it: a span never moves the spare room elsewhere
        own = [{s.first for s in slots if s.alone} for slots in lay.slots]
        text = [i for i in auto if _at(t.aligns, i, "left") == "left"
                and any(c.ch.isalpha() for k, r in enumerate(body) if i in own[k] for c in r[i])]  # fmt: skip
        stretch = max(text or [i for i in auto if natural[i]] or auto, key=lambda i: natural[i]) if auto else None
        self.widen_for_spans(widths, body, lay, ink, max(0, cap - sum(widths)), keep, stretch)
        if stretch is not None and not t.attrs.has("compact") and sum(widths) < cap:  # to the paper's edge
            widths[stretch] += cap - sum(widths)
        free = max(0, cap - sum(widths))  # a .compact table is narrower than the paper: .center and .right place
        place = next((a for a in ("right", "center") if t.attrs.has(a)), t.attrs.kv.get("align"))  # a cut one: none
        shift = {"center": free // 2, "right": free}.get(place, 0) if t.attrs.has("compact") or not auto else 0
        self.table_note(t, head, widths, ink, lay, style, turned=False)
        geo = _Geo.of(t, style, ink, widths, self.W, ink.lead_dots(indent) + ink.dots(shift))
        if shift and not ink.native:  # placed by the dot: .right ends at the paper's edge, .center in its middle
            free_dots = self.W - ink.lead_dots(indent) - geo.inner - 2 * geo.pad
            geo.x0 = ink.lead_dots(indent) + (free_dots if place == "right" else free_dots // 2)
        if lay.fixed[-1] is None and not ink.native and style != "grid" and not t.attrs.has("compact"):
            geo.inner, geo.fill = max(geo.inner, self.W - geo.x0), True  # a raster font's whole columns leave dots
        room = geo.inner * 64 if geo.fill else (sum(widths) + len(widths) - 1) * ink.scale  # the ink's measure
        hush = replace(lay, quiet=why in ("squeezed", "cut"), pair_room=room if _pairs(t, head, style, lay) else 0)
        heads, rows = self.table_rows(t, head, body, widths, ink, hush)
        every = [*heads, *(ln for g in rows for ln in g)]
        # the terminal views: a table in a raster font is a map of the paper when every line of it fits there
        # with every letter (the same or a larger font), else on its own grid (a smaller font: a wider frame)
        maps = {} if ink.native or any(indent + ln.need > self.cols for ln in every) else {
            id(ln): self.paper_map(ln, geo, indent) for ln in every}  # fmt: skip
        maps = maps if maps and None not in maps.values() else None
        top, groups, between, bottom = self.table_pieces(heads, rows, geo)
        pieces = [*top, *(p for k, g in enumerate(groups) for p in [*(between if k else []), *g]), *bottom]
        return [self.table_row(p, geo, indent, shift, maps) for p in pieces]

    @staticmethod
    def widen_for_spans(widths: list[int], body, lay: _Lay, ink, free: int | None, keep=None,
                        prefer: int | None = None) -> None:  # fmt: skip
        """After the columns are sized: a spanning cell that does not fit the columns it covers widens `prefer` (the
        column that takes the spare room) when it covers it, else the last of them not given a width (all given
        one: it wraps in them, as asked). Standing, it needs its longest word: the
        free room first, then what the other auto columns have beyond `keep` (their longest word, or what an earlier
        span widened them to), never past the paper. When even that cannot keep the word whole, nothing changes and
        the word is cut (L101). Turned (free None) it needs its whole text: the length is free. A span that fits
        changes nothing."""
        keep = list(keep) if keep else [0] * len(widths)
        for row, slots in zip(body, lay.slots, strict=True):
            for s in slots:
                autos = [i for i in s.cols if lay.fixed[i] is None]
                if s.alone or not autos or not row[s.first]:
                    continue
                cells = row[s.first]
                need = (ink.units(cells) if free is None else _longest([cells], ink.units)) - _span(widths, s)
                if need <= 0:
                    continue
                if free is not None:
                    others = [i for i in range(len(widths)) if i not in s.cols and lay.fixed[i] is None]
                    take = min(need, free)
                    if take + sum(max(0, widths[i] - keep[i]) for i in others) < need:
                        continue  # it cannot be whole: the widths stay
                    free -= take
                    left = need - take
                    for j in sorted(others, key=lambda i: widths[i] - keep[i], reverse=True):  # most room first
                        give = min(left, max(0, widths[j] - keep[j]))
                        widths[j] -= give
                        left -= give
                widths[prefer if prefer in autos else autos[-1]] += need
                for i in s.cols:  # a later span never takes back what this one needs
                    keep[i] = max(keep[i], widths[i])

    def table_squeezed(self, t: Table, why: str, lay: _Lay, style: str, ink) -> None:
        """L107: the columns did not fit across the paper as given. scaled: the widths given shrank in proportion
        (the auto columns keeping 2); squeezed: even so it did not fit (too many columns), every column narrowed;
        cut: not even 1 column each fits, the table is cut at the paper's edge."""
        ncol = len(lay.fixed)
        gaps = ncol - 1 + (1 if style == "grid" else 0)
        font = ", or a smaller font: {font=Terminus size=16px}" if ink.native else ", or a smaller size="
        if why == "scaled":
            asked = sum(f or lo for f, lo in zip(lay.fixed, lay.lo, strict=True)) + gaps
            auto = ", counting up to 2 for each auto column" if None in lay.fixed else ""
            hint = f"give the columns smaller width= (bobina check shows what each got){auto}{font}"
            self.n.add("L107", f"column widths add up to {asked} columns, the paper has {lay.room}: scaled down",
                       t.line, hint)  # fmt: skip
            return
        least = gaps + (
            sum(lay.hard)
            if why == "cut"
            else sum(h if f else lo for f, lo, h in zip(lay.fixed, lay.lo, lay.hard, strict=True))
        )
        said = "narrowed to fit" if why == "squeezed" else "cut at the paper's edge, even at its narrowest"
        self.n.add("L107", f"a table of {ncol} columns needs at least {least} columns standing, the paper has "
                   f"{lay.room}: {said}", t.line,
                   f"turn it (orientation=vertical), or leave out a column{font}")  # fmt: skip

    @staticmethod
    def share(natural: list[int], longest, cap: int, most: list[int] | None = None, hard=None) -> list[int]:
        """The widths of the auto columns in `cap`: as wide as their text; a title wider than its body wraps first
        (down to the body: longest[2]), then the widest gives way (see table_standing), never below its title's
        longest word (longest[3]: Qtd stays whole, a long code is cut), then down to 2, then to their hard minimum
        (1; 2 with a wide character) when the paper has no more room. most: what each may take at most (a squeezed
        table)."""
        widths = [min(n, m) for n, m in zip(natural, most, strict=True)] if most else list(natural)
        whole, data, titled, words = ([min(n, w) for n, w in zip(natural, ws, strict=True)] for ws in longest)
        least = [max(2, w) for w in words]  # what a column gives way to: its title's longest word, 2 at least
        kept = next((f for f in (whole, data) if sum(f) <= cap), None)
        if kept is None:  # not even the data's words fit: only the longest of them give way, the rest stay whole
            kept = [max(d, w) for d, w in zip(data, words, strict=True)]
            while sum(kept) > cap:
                wider = [i for i, k in enumerate(kept) if k > least[i]]
                if not wider:
                    break
                kept[max(wider, key=lambda i: kept[i])] -= 1
        for floor in (titled, kept, least, [2] * len(widths), hard or [1] * len(widths)):
            while sum(widths) > cap:  # 2: a wide character always fits its column; then: nothing else fits
                wider = [i for i, w in enumerate(widths) if w > floor[i]]
                if not wider:
                    break
                widths[max(wider, key=lambda i: widths[i])] -= 1
        return widths

    def table_wrap(self, t: Table, cells_row: list[list[Cell]], widths: list[int], ink, lay=None, slots=None,
                   row: Attrs | None = None) -> list[_TLine]:  # fmt: skip
        """One table row as printed lines: each cell wrapped at its spaces to its width (in the ink's measure; a
        span's: the widths it covers and the spaces between them) and aligned (:-- --: :-:, or its class). A word
        longer than its column is cut and said (L101), but not in columns given a width: that is what was asked;
        unless the word has no more letters than the width asks (Código in bold, wider than 6 of the font's "0":
        the width did not count on letters that wide)."""

        def split_in(cell: list[Cell]):
            around = "".join(c.ch for c in cell).replace(BREAK, " ")

            def split(word, at, mid=True):
                self.said_cut("".join(c.ch for c in word), f"{at // ink.scale} columns in a table", t.line,
                              "shorten it, leave out a column, or turn the table: orientation=vertical",
                              around, mid)  # fmt: skip

            return split

        def fixed_in(cols: int):
            def split(word, at, mid=True):
                if len(word) <= cols:  # as many letters as asked for, wider (bold, a W): the width falls short
                    bold = " (bold)" if any(c.bold for c in word) else ""
                    hint = f"its letters are wider than the font's 0{bold}: width={ink.units(word)}ch"
                    self.said_cut("".join(c.ch for c in word), f"{cols} columns in a table", t.line, hint, mid=mid)

            return split

        def quiet(word, at, mid=True):
            pass

        def say(s: _Slot):
            if not lay:
                return split_in(_at(cells_row, s.first, []))
            if lay.quiet:
                return quiet
            if all(lay.fixed[i] is not None for i in s.cols):
                return fixed_in(_span(widths, s))
            return split_in(_at(cells_row, s.first, []))

        slots = slots or [_Slot(i, i, _at(t.aligns, i, "left")) for i in range(len(widths))]
        wrapped = [
            [
                out
                for ln in _cell_lines(_at(cells_row, s.first, []))
                for out in wrap_words(  # each line of a <br>
                    word_tokens(ln, pieces=True),
                    _span(widths, s) * ink.scale,
                    0,
                    say(s),
                    ink.measure,
                )
            ]  # fmt: skip
            for s in slots
        ]
        return [_TLine([], [w[k] if k < len(w) else [] for w in wrapped], slots, row or Attrs())
                for k in range(max(len(p) for p in wrapped))]  # fmt: skip

    def pair_wrap(self, t: Table, cells_row: list[list[Cell]], widths: list[int], ink, lay=None, slots=None,
                  row: Attrs | None = None) -> list[_TLine]:  # fmt: skip
        """A row of a table of pairs (_pairs): the left and the right cell on one line when both fit with a column
        of space between them, the right one as wide as its text and the left taking the rest; else each on lines
        of their own across the table, the left first, then the right (aligned as its column), the right on the
        left's last line when it fits there (a <br> in either: the right's first line on the left's last). A span is
        one cell across both columns, as in any table."""
        slots = slots or [_Slot(i, i, _at(t.aligns, i, "left")) for i in range(len(widths))]
        if len(slots) != 2:
            return self.table_wrap(t, cells_row, widths, ink, lay, slots, row)
        left, right = (_at(cells_row, i, []) for i in range(2))
        total = sum(widths) + 1
        broken = any(c.ch == BREAK for c in [*left, *right])  # a <br>: lines of their own
        one = ink.measure(left) + ink.measure([Cell(" ")]) + ink.measure(right) <= lay.pair_room
        if left and right and not broken and one:
            mine = [total - 1 - ink.units(right), ink.units(right)]  # the right cell ends at the table's edge
            return [_TLine([], [left, right], slots, row or Attrs(), widths=mine, hug=True)]  # measured: no wrapping
        out, wrapped = [], []
        for cells, s in zip((left, right), slots, strict=True):
            lines = self.table_wrap(t, [cells], widths, ink, lay, [replace(s, first=0, last=1)], row) if cells else []
            for ln in lines if len(lines) == 1 else []:  # on a line of its own: its box around its text
                ln.hug = True
            wrapped.append(lines)
        (lefts, rights), space = wrapped, ink.measure([Cell(" ")])
        # the left wraps (or a <br> breaks either): the right's first line on the left's last when it fits there
        if lefts and rights and (len(lefts) > 1 and len(rights) == 1 or broken):
            last, first = lefts[-1].segs[0], rights[0].segs[0]
            if ink.measure(last) + space + ink.measure(first) <= lay.pair_room:
                mine = [total - 1 - ink.units(first), ink.units(first)]
                lefts[-1:] = [_TLine([], [last, first], slots, row or Attrs(), widths=mine, hug=True)]
                rights = rights[1:]
        out = lefts + rights
        if not out:  # no text in either cell: a blank line, its marks around nothing
            out = self.table_wrap(t, cells_row, widths, ink, lay, slots, row)
            for ln in out:
                ln.hug = True
        return out

    def table_rows(self, t: Table, head, body, widths: list[int], ink, lay=None):
        """The title's lines and each body row's lines (table_wrap), each also on a grid of character columns: the
        printer font's columns (what prints natively), or, for a table in a raster font, columns as wide as they
        print or as the widest text in them, whichever is more (a proportional font's letters; a span's text
        widening the last column it covers), so the terminal views show every cell whole, lined up. A standing
        table whose grid fits the paper's columns is shown as a map of the paper instead (paper_map)."""
        heads = self.table_wrap(t, head, widths, ink, lay, lay and lay.head_slots, t.head_row) if head else []
        wrap = self.pair_wrap if lay and lay.pair_room else self.table_wrap
        groups = [wrap(t, r, widths, ink, lay, lay and _at(lay.slots, k), _row(t, k)) for k, r in enumerate(body)]
        for k, r in enumerate(body):  # size= on a row or a cell: the row drawn with that text at that size
            slots = (lay and _at(lay.slots, k)) or [_Slot(i, i, _at(t.aligns, i, "left")) for i in range(len(widths))]
            sizes = [_cell(t, k, s.first).kv.get("size") or _row(t, k).kv.get("size") for s in slots]
            if any(sizes):
                if lay and lay.pair_room:  # a row of a table of pairs: the table's columns, every cell on them
                    groups[k] = self.table_wrap(t, r, widths, ink, lay, slots, _row(t, k))
                at = _at(t.row_lines, k, t.line)
                groups[k][0].sized = (sizes, [_at(r, s.first, []) for s in slots], at, bool(lay and lay.quiet))
        every = [*heads, *(ln for g in groups for ln in g)]
        grid = list(widths)
        if not ink.native:
            alone = [(s.first, seg) for ln in every if ln.widths is None
                     for s, seg in zip(ln.slots, ln.segs, strict=True) if s.alone]  # fmt: skip
            grid = [max([w, *(columns(seg) for i, seg in alone if i == c)]) for c, w in enumerate(widths)]
            for ln in every:
                if ln.widths is None:
                    for s, seg in zip(ln.slots, ln.segs, strict=True):
                        grid[s.last] += max(0, columns(seg) - _span(grid, s))
        own = {}  # a row of a table of pairs: its own grid, every letter of it shown
        for ln in every:
            if ln.widths is not None:
                own[id(ln)] = list(ln.widths)
                if not ink.native:
                    for s, seg in zip(ln.slots, ln.segs, strict=True):
                        own[id(ln)][s.last] += max(0, columns(seg) - _span(own[id(ln)], s))
        edge = max([sum(grid) + len(grid) - 1, *(sum(g) + len(g) - 1 for g in own.values())])
        for g in [*own.values(), *([grid] if own else [])]:  # every line's last cell ends at the same column
            g[-1 if g is grid else 0] += edge - (sum(g) + len(g) - 1)
        for ln in every:
            mine = own.get(id(ln), grid)
            ln.cells, ln.view = _padded(ln.slots, ln.segs, mine, ln.row.has("invert"))
            ln.need = sum(mine) + len(mine) - 1
        return heads, groups

    def table_pieces(self, head: list[_TLine], body: list[list[_TLine]], geo: _Geo) -> tuple[list, list, list, list]:
        """What a style= draws: (the pieces before the body, the pieces of each body row, the pieces between two
        rows of the same block, the pieces after the body). A piece is ("line", line): a line of text, native when
        the ink is the printer font; ("rule", style, pad): a divider across the canvas; ("image", image, lines,
        kind): a drawn piece, the lines it shows, and its kind: "drawn", "band" (white on black across the row),
        "zebra" (grey dots, not tested on paper), or both. A row with an inverted or shaded cell, or a {.invert} or
        {.shade} after it, is drawn. A table without titles gets no title band or rule."""
        style = geo.style

        def lines(ls):
            return [("line", ln) for ln in ls]

        def row(ls, zebra: bool = False):
            if zebra or _marked(ls) or (ls and ls[0].sized):
                return [("image", self.table_marked(ls, geo, zebra), ls, _kind(ls, zebra))]
            return lines(ls)

        if style == "grid":
            top = [("image", self.grid_piece([], geo), [], "drawn")]
            top += [("image", self.grid_piece(head, geo), head, _kind(head))] if head else []
            return top, [[("image", self.grid_piece(g, geo), g, _kind(g))] for g in body], [], []
        top: list = []
        if head and style == "receipt":
            top = [("rule", "dashed", 3), *row(head), ("rule", "dashed", 3)]
        elif head and style == "header-invert":
            top = [("image", self.table_band(head, geo), head, "band")]
        elif head:  # bare: the bold titles alone
            top = [*row(head), *([] if style == "bare" else [("rule", "solid", 3)])]
        groups = [row(g, style == "zebra" and k % 2 == 1) for k, g in enumerate(body)]
        return top, groups, [("rule", "dotted", 2)] if style == "lines" else [], []

    def table_canvas(self, lines: list[_TLine], geo: _Geo, top: int = 0, extra: int = 0) -> Image.Image:
        """The lines drawn one under the other on a white canvas as wide as the paper (or the turned table), `top`
        dots down and `extra` dots taller (mode L); a row with size= as sized_row draws it."""
        if lines and lines[0].sized:
            pic = self.sized_row(lines[0], geo)
            im = Image.new("L", (geo.width, top + pic.height + extra), 255)
            im.paste(pic, (geo.x0 + geo.pad, top))
            return im
        im = Image.new("L", (geo.width, top + sum(geo.ink.line_h for _ in lines) + extra), 255)
        y = top
        for ln in lines:
            im.paste(geo.strip(ln), (geo.x0 + geo.pad, y))
            y += geo.ink.line_h
        return im

    def table_band(self, head: list[_TLine], geo: _Geo) -> Image.Image:
        """style=header-invert: the titles white on one continuous black band, as wide as the table."""
        m = int(self.p.get("raster.invert_margin_dots", 4))
        im = self.table_canvas(head, geo, m, m)
        self.off_edges(im, head, geo, m, every=True)
        box = (max(0, geo.x0 - m), 0, min(geo.width, geo.x0 + geo.inner + m), im.height)
        im.paste(ImageOps.invert(im.crop(box)), box[:2])
        return _bw(im)

    def table_marked(self, lines: list[_TLine], geo: _Geo, zebra: bool = False) -> Image.Image:
        """A row drawn with its marks: an inverted row or cell white on one continuous black box (a little paper
        above and below the row, as a title band has), then the grey dots of zebra and .shade behind the text."""
        m = int(self.p.get("raster.invert_margin_dots", 4)) if any(b[0] for b in self.line_boxes(lines, geo)) else 0
        im = self.table_canvas(lines, geo, m, m)
        self.off_edges(im, lines, geo, m)
        boxes = self.line_boxes(lines, geo, m, im.height)
        _invert_boxes(im, boxes, im.height)
        im = _bw(im)
        if zebra:  # the style's row: as wide as the table's text
            im = imaging.shade(im, (geo.x0, 0, geo.x0 + geo.inner, im.height))
        return _shade_boxes(im, boxes, im.height)

    def off_edges(self, im: Image.Image, lines: list[_TLine], geo: _Geo, top: int, every: bool = False) -> None:
        """Inverted text at the paper's edge moved in (on the canvas, before it is inverted; moved_in), so that its
        black box, which cannot grow past the paper, keeps a margin there as on its other side: each inverted cell
        and each cell of an inverted row (`every`: each cell, a title band). The lines of a cell in its box move
        alike, every one of them: as little as the one that may move least, so that they keep their alignment."""
        moves = []
        for i, ln in enumerate(lines):
            whole = every or _marks_of(ln).row_invert
            moves += [(i, s, seg, self.moved_in(ln, s, geo, whole), not (whole or ln.hug))
                      for s, seg in zip(ln.slots, ln.segs, strict=False)
                      if (whole or s.invert) and "".join(c.ch for c in seg).strip()]  # fmt: skip
        common: dict[int, int] = {}  # a boxed cell's lines (moved_in: centred in its box), by its first column
        for _, s, _, d, boxed in moves:
            if boxed and d and abs(d) <= abs(common.get(s.first, d)):
                common[s.first] = d
        for i, s, seg, d, boxed in moves:
            d = common.get(s.first, 0) if boxed else d
            if not d:
                continue
            lo, hi = self.drawn_at(lines[i], s, seg, geo)
            y0 = top + i * geo.ink.line_h
            piece = im.crop((lo, y0, hi, y0 + geo.ink.line_h))
            im.paste(255, (lo, y0, hi, y0 + geo.ink.line_h))
            im.paste(piece, (lo + d, y0))

    def moved_in(self, ln: _TLine, s: _Slot, geo: _Geo, whole: bool = False) -> int:
        """How far an inverted cell's text moves away from the paper's edge (dots, + to the right; 0: it does not) to
        have raster.invert_margin_dots of black there: a pair's box hugs its text and moves with it; a cell's box
        stays on its columns, the text centred in the room it has (as much black on both sides); in a row's band
        (`whole`) no further than half the space between two columns. A grid's room and border are its margin."""
        seg = ln.segs[ln.slots.index(s)]
        if geo.style == "grid" or not "".join(c.ch for c in seg).strip():
            return 0
        lo, hi = self.drawn_at(ln, s, seg, geo)
        d = _off_edge(lo, hi, geo.width, int(self.p.get("raster.invert_margin_dots", 4)))
        if not d or (ln.hug and not whole):
            return d
        if whole:
            most = geo.ink.dots(1) // 2
            return max(-most, min(most, d))
        b0, b1 = self.cell_box(ln, s, geo)
        inner, outer = (lo - b0, geo.width - hi) if d < 0 else (b1 - hi, lo)
        step = min(abs(d), max(0, (inner - outer) // 2))
        return -step if d < 0 else step

    def cell_box(self, ln: _TLine, s: _Slot, geo: _Geo) -> tuple[int, int]:
        """A marked cell's box on its columns (mark_boxes): from the middle of the space before it to the middle of
        the space after it; at the table's sides a little past them, in a grid to its border (not cut to the
        canvas)."""
        ink, widths = geo.ink, ln.widths or geo.widths
        x, edge = geo.x0 + geo.pad, geo.pad if geo.style == "grid" else int(self.p.get("raster.invert_margin_dots", 4))

        def side(at: int, inside: bool, outer: int) -> int:  # at: a column boundary in units, past the gap or not
            if not inside:
                return outer
            return x + ink.dots(at - 1) + (ink.dots(at) - ink.dots(at - 1)) // 2

        start = sum(widths[: s.first]) + s.first
        end = sum(widths[: s.last + 1]) + s.last + 1
        return side(start, s.first > 0, x - edge), side(end, s.last < len(widths) - 1, x + geo.inner + edge)

    def line_boxes(self, lines: list[_TLine], geo: _Geo, m: int = 0, height: int = 0) -> list[tuple]:
        """mark_boxes for each line of a row, over the dots of that line (the first from the top, the last to
        `height`): a row of a table of pairs whose right cell drops has its cells' marks on their own lines; any
        other row's lines share their marks, and their boxes join into one."""
        h = geo.ink.line_h
        if lines and lines[0].sized:  # drawn as one picture: its marks are as tall as it
            lines = lines[:1]
        return [(inverted, xs, 0 if i == 0 else m + i * h, height if i == len(lines) - 1 else m + (i + 1) * h)
                for i, ln in enumerate(lines) for inverted, xs in self.mark_boxes([ln], geo)]  # fmt: skip

    def mark_boxes(self, lines: list[_TLine], geo: _Geo) -> list[tuple[bool, tuple[int, int]]]:
        """(inverted, (left, right)) for each box a row marks: the whole row for a {.invert} or {.shade} after it,
        else each such cell, from the middle of the space before it to the middle of the space after it (at the
        table's sides, a little past them; in a grid, to its border). An inverted row inverts every cell once."""
        if not lines:
            return []
        x, edge = geo.x0 + geo.pad, geo.pad if geo.style == "grid" else int(self.p.get("raster.invert_margin_dots", 4))
        mk = _marks_of(lines[0])

        def box(s: _Slot) -> tuple[int, int]:
            lo, hi = self.cell_box(lines[0], s, geo)
            return max(0, lo), min(geo.width, hi)

        def hugged(s: _Slot) -> tuple[int, int] | None:  # a row of a table of pairs: around the text, none if blank
            seg = lines[0].segs[lines[0].slots.index(s)]
            if not "".join(c.ch for c in seg).strip():
                return None
            lo, hi = self.drawn_at(lines[0], s, seg, geo)
            d = self.moved_in(lines[0], s, geo, mk.row_invert) if s.invert or mk.row_invert else 0  # off_edges
            return max(0, lo + d - edge), min(geo.width, hi + d + edge)

        place = hugged if lines[0].hug else box
        whole = (max(0, x - edge), min(geo.width, x + geo.inner + edge))
        cells = [(True, place(s)) for s in mk.inverted] + [(False, place(s)) for s in mk.shaded]
        return [*([(True, whole)] if mk.row_invert else []), *([(False, whole)] if mk.row_shade else []),
                *((k, b) for k, b in cells if b)]  # fmt: skip

    @staticmethod
    def drawn_at(ln: _TLine, s: _Slot, seg: list[Cell], geo: _Geo) -> tuple[int, int]:
        """Where a cell's text prints on its line, in dots across the table's canvas: as strip() places it."""
        ink, widths, x = geo.ink, ln.widths or geo.widths, geo.x0 + geo.pad
        if ink.native:
            col = sum(widths[: s.first]) + s.first + _offset(s.align, _span(widths, s) - columns(seg))
            return x + col * ink.unit, x + (col + columns(seg)) * ink.unit
        x64 = (sum(widths[: s.first]) + s.first) * ink.scale
        room = geo.inner * 64 - x64 if geo.fill and s.last == len(widths) - 1 else _span(widths, s) * ink.scale
        at = x64 + max(0, _offset(s.align, room - ink.measure(seg)))
        return x + at // 64, x + -(-(at + ink.measure(seg)) // 64)

    def sized_row(self, ln: _TLine, geo: _Geo) -> Image.Image:
        """A body row with size= (after its closing pipe, or on a cell): each cell's text at its size (its own
        size=, else its row's, else the table's) wrapped in its columns, which stay as they are; the row is as tall
        as its tallest cell, the first lines of its cells on one baseline. Mode L, as wide as the table's text."""
        sizes, whole, at, quiet = ln.sized
        t, ink = geo.t, geo.ink
        widths = ln.widths or geo.widths
        parts = []  # (x, the cell's lines drawn, the dots from its top to its first line's foot)
        for s, size, cells in zip(ln.slots, sizes, whole, strict=True):
            x = ink.dots(sum(widths[: s.first]) + s.first)
            room = geo.inner - x if geo.fill and s.last == len(widths) - 1 else ink.dots(_span(widths, s))
            sink, lines = self.sized_fit(t, ink, size, cells, room, at, quiet) if size else (ink, None)
            if lines is None:
                lines = self.sized_wrap(t, cells, sink, room, at, quiet)
            if sink.native:  # drawn cell by cell: a letter no font has prints as a box (as table_row says it)
                for ch in dict.fromkeys(c.ch for seg in lines if not sink.whole(seg) for c in seg):
                    if ch != " " and ch not in CHECKBOX and not icons.is_icon(ch) and self.missing(ch):
                        self.n.add("F302", f"glyph {ch} is missing in every font: printed as a box", at)
            pics = [self.sized_line(t, sink, seg, s.align, room) for seg in lines]
            foot = sink.asc if not sink.native else self.em.baseline * sink.wh[1]
            parts.append((x, pics, foot))
        top = max(f for _x, _p, f in parts)
        height = max([ink.line_h, *(top - f + sum(p.height for p in pics) for _x, pics, f in parts)])
        im = Image.new("L", (geo.inner, height), 255)
        for x, pics, foot in parts:
            y = top - foot
            for p in pics:
                box = (x, y, min(im.width, x + p.width), min(im.height, y + p.height))
                if box[2] > box[0] and box[3] > box[1]:
                    im.paste(ImageChops.darker(im.crop(box), p.crop((0, 0, box[2] - x, box[3] - y))), box[:2])
                y += p.height
        return im

    def table_sinks(self, t: Table, body, spans: list[list[int]], rows_at: list[int], ink):
        """(row, column, its ink) of each body cell of one column with size= (its own, else its row's): what sizes
        its column (Layout.table)."""
        for k, row in enumerate(body):
            for i, cells in enumerate(row):
                size = _cell(t, k, i).kv.get("size") or _row(t, k).kv.get("size")
                if size and spans[k][i] == 1 and cells:
                    yield k, i, self.sized_ink(ink, size, rows_at[k], cells)

    @staticmethod
    def ink_units(ink, sink, n: int) -> int:
        """n units of a sized cell's ink (sink) in the table's ink's units, rounded up."""
        dots = sink.dots(n)
        return -(-dots // ink.unit) if ink.native else -(-dots * 64 // ink.scale)

    def sized_fit(self, t: Table, ink, size: str, cells: list[Cell], room: int, line: int, quiet: bool) -> tuple:
        """A sized cell's ink and its lines in `room` dots. A number is never cut: when one is wider than the room
        at the size asked, a smaller one (down to the table's own) is used, said once (L118); when even that cuts
        it, the size asked stays and the cut is said (L101)."""
        sink = self.sized_ink(ink, size, line, cells)
        mark = len(self.cut_numbers)
        lines, said = self.trial(lambda: self.sized_wrap(t, cells, sink, room, line, quiet))
        if len(self.cut_numbers) == mark:
            self.hear(said)
            return sink, lines
        cut = self.cut_numbers[mark]
        for name, smaller in self.smaller_inks(ink, sink, line, cells):
            mark = len(self.cut_numbers)
            again, heard = self.trial(lambda smaller=smaller: self.sized_wrap(t, cells, smaller, room, line, quiet))
            if len(self.cut_numbers) == mark:
                self.hear(heard)
                self.n.add("L119", f"number '{cut[:24]}' is wider than its cell at size={size}: printed at {name}, "
                           "never cut", line, "a smaller size=, or a wider column: width= on its title")  # fmt: skip
                return smaller, again
        self.hear(said)
        return sink, lines

    def smaller_inks(self, ink, sink, line: int, cells: list[Cell]) -> list[tuple[str, object]]:
        """The inks a sized cell tries for a number wider than its room, largest first, the table's own last."""
        out: list[tuple[str, object]] = []
        if sink.native:
            w, h = sink.wh
            for k in range(w - 1, 1, -1):
                kh = max(1, round(h * k / w))
                out.append((f"{k}x" if k == kh else f"{k}x{kh}", _NativeInk(self, (k, kh), ink.gap)))
        else:
            low = ink.px if not ink.native else self.p.cell[1]
            for px in sorted({round(sink.px * f / 10) for f in range(9, 0, -1)}, reverse=True):
                if low < px < sink.px:
                    out.append((f"{px}px", _FontInk(self, sink.fam, px, line, [cells])))
        return [*out, ("the table's size", ink)]

    def sized_ink(self, ink, size: str, line: int, cells: list[Cell]):
        """The ink of a cell with size=: in a printer-font table a multiplier (2x, 1x2) is the printer font at that
        size, drawn as the table's other drawn rows are, and px or mm the printer font's look at that size (Spleen at
        a whole multiple of its height, else Terminus); in a table in a raster font, its font at that size (2x: twice
        the table's)."""
        size = str(size)
        if ink.native:
            if UNIT_RE.match(size):
                px = rasterfont.px_for(size, self.p, self.p.cell[1], self.n, line)
                fam = "Spleen" if px % self.p.cell[1] == 0 else "Terminus"
                return _FontInk(self, fam, px, line, [cells])
            return _NativeInk(self, self.scale_for(size, line), ink.gap)
        m = MULTIPLIER_RE.match(size)
        px = ink.px * int(m.group(2) or m.group(1)) if m else rasterfont.px_for(size, self.p, ink.px, self.n, line)
        if m and m.group(2) and m.group(1) != m.group(2):
            self.n.add("F303", f"size {size}: a raster font scales evenly, so the height was used ({m.group(2)}x)",
                       line, f"write {m.group(2)}x or {px}px")  # fmt: skip
        return _FontInk(self, ink.fam, max(6, min(400, px)), line, [cells])

    def sized_wrap(self, t: Table, cells: list[Cell], sink, room: int, line: int,
                   quiet: bool = False) -> list[list[Cell]]:  # fmt: skip
        """A cell's text wrapped in `room` dots in its own ink (sized_row), as table_wrap wraps it: at its spaces, a
        word wider than its room cut and said (L101; quiet: a squeezed table, L107 says it)."""
        cap = sink.from_dots(room) if sink.native else room * 64
        around = "".join(c.ch for c in cells).replace(BREAK, " ")

        def split(word, at, mid=True):
            if quiet:
                self.cut_words += 1
                return
            self.said_cut("".join(c.ch for c in word), f"{at // sink.scale} columns in a table", line,
                          "a smaller size=, shorten it, or leave out a column", around, mid)  # fmt: skip

        return [out for ln in _cell_lines(cells) for out in wrap_words(word_tokens(ln, pieces=True), cap, 0, split,
                                                                        sink.measure)]  # fmt: skip

    @staticmethod
    def sized_line(t: Table, sink, seg: list[Cell], align: str, room: int) -> Image.Image:
        """One line of a sized cell drawn in its ink, aligned in its room (`room` dots): mode L."""
        units = max(1, sink.from_dots(room))
        slot = _Slot(0, 0, align)
        line = _TLine(_padded([slot], [seg], [units])[0], [seg], [slot])
        return sink.strip(t, line, [units], room, fill=not sink.native)

    def grid_piece(self, lines: list[_TLine], geo: _Geo) -> Image.Image:
        """style=grid: one row of the table in its cells, the rule under it, the borders and the lines between the
        cells (none inside a span), each in the middle of the column of space between two columns; inverted and
        shaded cells inside the lines; no lines: the top border."""
        s = max(2, int(self.p.get("raster.min_stroke_dots", 2)))  # B101: thinner prints broken
        lift = max(2, (geo.ink.line_h - geo.ink.text_h) // 2) if lines else 0  # air above the text
        im = self.table_canvas(lines, geo, lift, s)
        boxes = self.mark_boxes(lines, geo)
        _invert_boxes(im, boxes, im.height - s)
        d = ImageDraw.Draw(im)
        left, right = geo.x0, geo.x0 + geo.inner + 2 * geo.pad - 1
        d.rectangle((left, im.height - s, right, im.height - 1), fill=0)
        xs = [left, right - s + 1]
        ends = {sl.last for sl in lines[0].slots} if lines else set(range(len(geo.widths)))
        at = 0
        for i, w in enumerate(geo.widths[:-1]):
            at += w
            gap = geo.x0 + geo.pad + geo.ink.dots(at)  # the column of space after this column
            if i in ends:
                xs.append(gap + (geo.ink.dots(at + 1) - geo.ink.dots(at) - s) // 2)
            at += 1
        for x in xs:
            d.rectangle((x, 0, x + s - 1, im.height - 1), fill=0)
        return _shade_boxes(_bw(im), boxes, im.height - s)

    def table_row(self, piece, geo: _Geo, indent: int, shift: int, maps: dict | None = None):
        """A piece of a standing table as the row that prints it: a native line, a divider across the paper, or a
        drawn piece (with the quote bars it is inside of, and its lines as text for the terminal views: `maps`,
        each line as a map of the paper, or None: the table's own grid)."""
        kind, t = piece[0], geo.t
        if kind == "rule":
            return BitmapRow(imaging.divider(self.W, piece[1], 2, pad=piece[2]), t.line, "divider")
        ink = geo.ink
        if kind == "line" and ink.native and not ink.shaped(piece[1]):
            lead = self.table_lead(ink, indent)
            cells = _cut(lead + [Cell(" ")] * shift + piece[1].cells, self.cols // ink.wh[0])
            reason = self.native_ok(cells)
            if reason:  # drawn cell by cell: a letter no font has prints as a box (as text_block says it)
                for ch in dict.fromkeys(c.ch for c in cells):
                    if ch != " " and ch not in CHECKBOX and not icons.is_icon(ch) and self.missing(ch):
                        self.n.add("F302", f"glyph {ch} is missing in every font: printed as a box", t.line)
            row = TextRow(cells, ink.wh, "left", t.line, native=not reason, reason=reason, gap=ink.gap)
            if ink.wh[0] == 1 or not self.bars_in(indent):
                return row
            # a stretched line cannot hold a 1x │: the quote bars are drawn into it, as text_block does
            return BitmapRow(self.draw_bars(self.em.render_row(row, self.W, drawn=True), indent, 0), t.line, "text",
                             [self.native_view(ink, indent, shift, piece[1].view, t.line)])  # fmt: skip
        lines = [piece[1]] if kind == "line" else piece[2]
        im = _bw(self.table_canvas(lines, geo)) if kind == "line" else piece[1]
        wide = not ink.native and maps is None
        if ink.native:
            view = [self.native_view(ink, indent, shift, ln.view, t.line) for ln in lines]
        elif wide:  # a smaller font (more character columns than the paper's) or letters the map has no room for:
            view = [TextRow([*self.lead(indent), *ln.view], (1, 1), "left", t.line) for ln in lines]  # its own grid
        else:  # the same or a larger font: a map of the paper, every letter in it
            view = [TextRow(maps[id(ln)], (1, 1), "left", t.line) for ln in lines]
        band = kind == "image" and "band" in piece[3].split()
        if band and lines and not lines[0].row.has("invert"):  # style=header-invert: its titles as on paper
            view = [_as_paper(v) for v in view]
        elif band and lines:  # an inverted row: its cells reversed already (_padded, paper_map), and before them
            if ink.native:  # the quote bars and indent, white on black from the paper's edge, as on paper
                k = len(self.lead(indent) if ink.wh[0] > 1 and self.bars_in(indent) else self.table_lead(ink, indent))
                k += shift
            else:
                k = len(self.lead(indent))
            view = [replace(v, cells=[replace(c, invert=True) if i < k else c for i, c in enumerate(v.cells)])
                    for v in view]  # fmt: skip
        return BitmapRow(self.draw_bars(im, indent, 0), t.line, "band" if band else "text", view,
                         untested=_marks([piece]), wide_view=wide)  # fmt: skip

    def native_view(self, ink, indent: int, shift: int, cells: list[Cell], line: int) -> TextRow:
        """A line of a printer-font table as the terminal views show it: at its scale, or, stretched wider (2x1) in
        a quote, every line at 1x after the quote's bars (a 1x │ cannot sit in a 2x row), drawn or not."""
        pad = [Cell(" ")] * shift
        if ink.wh[0] > 1 and self.bars_in(indent):
            return TextRow(_cut([*self.lead(indent), *pad, *cells], self.cols), (1, 1), "left", line)
        return TextRow(_cut([*self.table_lead(ink, indent), *pad, *cells], self.cols // ink.wh[0]), ink.wh, "left",
                       line)  # fmt: skip

    def table_lead(self, ink, indent: int) -> list[Cell]:
        """What comes before a native table line: the quote bars at 1x; stretched wider (2x1), blank cells as wide
        as the indent (the bars are drawn: table_row)."""
        return self.lead(indent) if ink.wh[0] == 1 else [Cell(" ")] * ink.lead(indent)

    def paper_map(self, ln: _TLine, geo: _Geo, indent: int) -> list[Cell] | None:
        """A line of a standing table drawn in a raster font (the same or a larger font than the printer's), as the
        terminal views show it: a map of the paper in printer-font columns. Each cell's text starts at the printer
        column nearest to where its column prints; a right-aligned one ends where it ends on paper, a centred one
        is centred there. None when a cell's text has more letters than its room has printer columns (a
        proportional font): the view then uses the table's own grid, which loses no letter."""
        cw, ink = self.p.cell[0], geo.ink
        out, col = list(self.lead(indent)), indent
        band = ln.row.has("invert")
        widths = ln.widths or geo.widths
        for s, seg in zip(ln.slots, ln.segs, strict=True):
            left = geo.x0 + geo.pad + (sum(widths[: s.first]) + s.first) * ink.scale / 64
            last = geo.fill and s.last == len(widths) - 1  # the last column runs on to the table's edge
            right = geo.x0 + geo.inner if last else left + _span(widths, s) * ink.scale / 64
            lo = max(col, round(left / cw))
            hi = round(right / cw)
            if columns(seg) > hi - lo or hi > self.cols:
                return None
            at = _offset(s.align, hi - lo - columns(seg))
            part = [Cell(" ")] * at + seg + [Cell(" ")] * (hi - lo - at - columns(seg))
            gap = [Cell(" ", invert=band and col > indent)] * (lo - col)  # a band runs on between its cells
            out += gap + ([replace(c, invert=not c.invert) for c in part] if s.invert or band else part)
            col = hi
        while out and out[-1] == Cell(" "):
            out.pop()
        return out

    def table_turned(self, t: Table, head, body, natural: list[int], style: str, ink, lay) -> list:
        """The table drawn as an image and turned 90 degrees clockwise, like a book's spine: the header on the
        right, the text read from top to bottom, the paper's length as the table's width. Cells never wrap (the
        length is free) but in a column given a width, which keeps it along the paper; when the rows do not fit
        across the paper they go on in more turned blocks, the header repeated (a table without a header has none),
        each in the table's style. The rows are kept as text for the terminal views."""
        align = self.object_align(t.attrs)
        widths = [f or max(1, w) for w, f in zip(natural, lay.fixed, strict=True)]
        self.widen_for_spans(widths, body, lay, ink, None)  # the length is free: a span keeps its text on one line
        self.table_note(t, head, widths, ink, lay, style, turned=True)
        geo = _Geo.of(t, style, ink, widths, None, 0)
        heads, rows = self.table_rows(t, head, body, widths, ink, lay)
        top, groups, between, bottom = self.table_pieces(heads, rows, geo)
        top_im, sep_im, end_im = ([self.piece_image(p, geo) for p in ps] for ps in (top, between, bottom))
        sep_h = sum(p.height for p in sep_im)
        drawn = [[self.piece_image(p, geo) for p in g] for g in groups]
        top_h = sum(p.height for p in top_im + end_im)
        row_h = sum(p.height for p in drawn[0]) if drawn else ink.line_h
        avail = min(self.object_width(t.attrs.kv.get("width"), self.said_at(t, "width=")) or self.W, self.W)
        if avail < top_h + row_h:  # not even the header and one row across: the paper's width instead
            self.n.add("L118", f"width={t.attrs.kv.get('width')}: too narrow for a turned table",
                       self.said_at(t, "width="), "the paper's width is used")  # fmt: skip
            avail = self.W
        chunks: list[list[int]] = [[]]
        used = top_h
        for k, g in enumerate(drawn):  # the rules between rows only between two rows of the same block
            h = sum(p.height for p in g)
            if chunks[-1] and used + sep_h + h > avail:
                chunks.append([])
                used = top_h
            used += h + (sep_h if chunks[-1] else 0)
            chunks[-1].append(k)
        out = []
        for n, chunk in enumerate(chunks):
            parts = top_im + [p for j, k in enumerate(chunk) for p in [*(sep_im if j else []), *drawn[k]]] + end_im
            im = imaging.vstack(parts, geo.width)
            turned = im.rotate(-90, expand=True)  # clockwise: the header (the top) goes to the right
            if turned.width > self.W:  # wider than the paper even so (a huge font): never past its edge
                self.n.add("L104", f"turned table is {turned.width} dots across: cropped to {self.W}", t.line,
                           "fewer rows per table, or orientation=horizontal")  # fmt: skip
                turned = turned.crop((turned.width - self.W, 0, turned.width, turned.height))
            if n:
                out.append(FeedRow(int(self.p.get("native.line_gap_dots", 6)) * 4))
            view = [
                TextRow(ln.view, (1, 1), "left", t.line)
                for ln in heads + [ln for k in chunk for ln in _body_lines(groups[k])]
            ]
            marks = _marks([p for k in chunk for p in groups[k]])
            out.append(BitmapRow(imaging.place(turned, self.W, align), t.line, "table", view, untested=marks))
        return out

    def piece_image(self, piece, geo: _Geo) -> Image.Image:
        """A piece of a turned table drawn on its canvas (mode '1')."""
        if piece[0] == "rule":
            return imaging.divider(geo.width, piece[1], 2, pad=piece[2])
        if piece[0] == "line":
            return _bw(self.table_canvas([piece[1]], geo))
        return piece[1]


def _cut(cells: list[Cell], cols: int) -> list[Cell]:
    """A table line cut at the paper's edge, `cols` columns (a cut table says L107): never past it."""
    while columns(cells) > cols:
        cells = cells[:-1]
    return cells


def _body_lines(pieces: list) -> list[_TLine]:
    """The lines of text in a body row's pieces (for the terminal views)."""
    return [ln for p in pieces for ln in ([p[1]] if p[0] == "line" else p[2])]


UNTESTED_PIECES = {"zebra": "zebra"}  # a word of a drawn piece's kind -> the feature not tested on paper (P301)


def _marks(pieces: list) -> tuple[str, ...]:
    """The features not tested on paper these pieces draw (BitmapRow.untested)."""
    return tuple(sorted({UNTESTED_PIECES[w] for p in pieces if p[0] == "image" for w in p[3].split()
                         if w in UNTESTED_PIECES}))  # fmt: skip


def _bw(im: Image.Image) -> Image.Image:
    return im.point(lambda v: 0 if v < 128 else 255).convert("1", dither=Image.NONE)


def _box_side(t: int, style: str, cw: int) -> int:
    """Dots a box's frame (t dots; double: two lines, one line apart) and the room beside it take on each side: whole
    letters, at least BOX_MIN_SIDE dots of room."""
    stroke = 3 * t if style == "double" else t
    return cw * -(-(stroke + BOX_MIN_SIDE) // cw)


def _length(text: str) -> tuple[float, str] | None:
    """A radius as written (lower case, a dot for the decimals): (the number, its unit: "%", "mm", "px", "dots" or ""
    for dots), or None when it is not a number at least 0."""
    unit = next((u for u in ("%", "mm", "px", "dots") if text.endswith(u)), "")
    try:
        n = float(text.removesuffix(unit))
    except ValueError:
        return None
    return (n, unit) if math.isfinite(n) and n >= 0 else None


def _tall(body) -> int:
    """The height of what a box holds (0: nothing)."""
    return 0 if body is None else body.height


def _qr_inks(rows: list, pics: list) -> list:
    """The ink of each raster QR these rows draw, stacked as stacked() stacks them: (x0, y0, x1, y1, module). Its
    picture carries 2 modules of white above and below (imaging.qr_image border=2): the module is a quarter of them.
    An inverted box's QR tile is white to its edges: module 0, kept CORNER_ROOM clear as text is."""
    out, y = [], 0
    for r, im in zip(rows, pics, strict=True):
        if im is None:
            continue
        box = ImageOps.invert(im.convert("L")).getbbox() if isinstance(r, BitmapRow) and r.kind == "qr" else None
        if box:
            out.append((box[0], y + box[1], box[2], y + box[3], (im.height - (box[3] - box[1])) // 4))
        y += im.height
    return out


def _corner_area(width: int, height: int, top: int, corner: str, reach: int, inset: int = 0) -> Image.Image:
    """Where a box `width` x `height` with corner= keeps its ink (mode 'L', 255): its shape from `top` down, `inset`
    dots in from its edge; all of it above `top` (a border title's letters) and all of it without corners."""
    area = Image.new("L", (width, height), 255)
    if corner:
        area.paste(0, (0, top, width, height))
        area.paste(imaging.corner_mask(width, height - top, corner, reach, inset), (0, top))
    return area


def _box_least(cw: int) -> int:
    """Dots of the narrowest box: its thinnest frame and room on each side, and 4 letters inside."""
    return 2 * _box_side(2, "solid", cw) + 4 * cw


def _code_spans(rows: list, pics: list) -> tuple:
    """The codes these rows draw, stacked as compose() stacks them: (top, bottom, kind) in dots of the stack. A turned
    label never resamples them nor cuts through them (fit_label)."""
    out, y = [], 0
    for r, im in zip(rows, pics, strict=True):
        if im is None:
            continue
        if isinstance(r, BitmapRow) and r.code_spans:
            out += [(y + a, y + b, k) for a, b, k in r.code_spans]
        elif isinstance(r, (QRRow, BarcodeRow)) or (isinstance(r, BitmapRow) and r.kind in CODE_KINDS):
            out.append((y, y + im.height, "qr" if isinstance(r, QRRow) else r.kind if r.kind in CODE_KINDS
                        else "barcode"))  # fmt: skip
        y += im.height
    return tuple(out)


def _turned_spans(spans, height: int, ang: float) -> tuple:
    """The codes of a picture `height` dots tall after it was turned `ang` degrees: where they were (0), mirrored
    (180), or, turned any other way, over its whole height (a code then runs across where it was)."""
    ang %= 360
    if not spans or ang == 0:
        return tuple(spans)
    if ang == 180:
        return tuple((height - b, height - a, k) for a, b, k in spans)
    return ((0, height, spans[0][2]),)


def _tops(pics: list, y: int) -> list[int]:
    """Where rows stacked from `y` start, one under the other (a row that draws nothing takes no room)."""
    out = []
    for im in pics:
        out.append(y)
        y += im.height if im is not None else 0
    return out


def _white_row(im: Image.Image, y: int, sides: int = 0) -> bool:
    """Whether row y of an image (mode L) has no ink between `sides` dots from each edge (a box's side lines): a
    place to cut it between lines."""
    return im.crop((sides, y, max(sides + 1, im.width - sides), y + 1)).getextrema()[0] >= 128


def _stacked_rects(rows: list, pics: list, name: str) -> tuple:
    """The rectangles (BitmapRow.keep or .dark) of rows stacked as compose() stacks them, in dots of the stack."""
    out, y = [], 0
    for r, im in zip(rows, pics, strict=True):
        if im is None:
            continue
        out += [(x0, y0 + y, x1, y1 + y) for x0, y0, x1, y1 in getattr(r, name, ())]
        y += im.height
    return tuple(out)


def _moved(rects, dx: int, dy: int) -> tuple:
    return tuple((x0 + dx, y0 + dy, x1 + dx, y1 + dy) for x0, y0, x1, y1 in rects)


def _turned_rects(rects, size: tuple[int, int], ang: float) -> tuple | None:
    """Rectangles of a picture `size` big after it is turned `ang` degrees clockwise (expanded); None: not a right
    angle, they no longer are rectangles."""
    w, h = size
    ang %= 360
    if ang % 90:
        return None if rects else ()
    turn = {0: lambda x0, y0, x1, y1: (x0, y0, x1, y1), 90: lambda x0, y0, x1, y1: (h - y1, x0, h - y0, x1),
            180: lambda x0, y0, x1, y1: (w - x1, h - y1, w - x0, h - y0),
            270: lambda x0, y0, x1, y1: (y0, w - x1, y1, w - x0)}[int(ang)]  # fmt: skip
    return tuple(turn(*r) for r in rects)


def _blank_row(im: Image.Image, y: int, sides: int, darks=()) -> bool:
    """_white_row, where an inverted box (darks: its rectangles) counts as blank when it is all black on that row."""
    lo, hi = sides, max(sides + 1, im.width - sides)
    over = [(max(lo, x0), min(hi, x1)) for x0, y0, x1, y1 in darks if y0 <= y < y1 and x0 < hi and x1 > lo]
    if not over:
        return _white_row(im, y, sides)
    cuts = sorted({lo, hi, *(x for pair in over for x in pair)})
    for a, b in zip(cuts, cuts[1:], strict=False):
        if b > a:
            least, most = im.crop((a, y, b, y + 1)).getextrema()
            if (most > 127) if any(x0 <= a and b <= x1 for x0, x1 in over) else (least < 128):
                return False
    return True


def _blank_edges(im: Image.Image) -> tuple[int, int]:
    """The white rows above and below the ink of an image (all of them above when it has none)."""
    box = ImageOps.invert(im.convert("L")).getbbox()
    return (box[1], im.height - box[3]) if box else (im.height, 0)


def _at(items: list, i: int, default=None):
    """items[i], or default past its end (a short row, a table built without cell settings)."""
    return items[i] if i is not None and 0 <= i < len(items) else default


def _cell(t: Table, k: int, i: int) -> Attrs:
    """The classes and span= of cell i of body row k, from the {…} at its end."""
    return _at(_at(t.cells, k, []), i, Attrs())


def _row(t: Table, k: int) -> Attrs:
    """The classes of body row k, from the {…} after its closing pipe."""
    return _at(t.row_attrs, k, Attrs())


def _styled(cells: list[Cell], *attrs: Attrs) -> list[Cell]:
    """A cell's text with the styles its own {…} and its row's give it (they add up)."""
    on = {k: any(a.has(k) for a in attrs) for k in ("bold", "italic", "underline", "strike")}
    if not any(on.values()):
        return cells
    return [replace(c, **{k: getattr(c, k) or v for k, v in on.items()}) for c in cells]


def _span(widths: list[int], s: _Slot) -> int:
    """The columns a cell takes: the widths it covers and the spaces between them."""
    return sum(widths[s.first : s.last + 1]) + s.last - s.first


@dataclass
class _RowMarks:
    """What a row marks: the whole row inverted or shaded ({.invert} {.shade} after it), and the cells inverted or
    shaded on their own (not again inside an inverted or shaded row)."""

    row_invert: bool = False
    row_shade: bool = False
    inverted: tuple = ()
    shaded: tuple = ()

    def __bool__(self) -> bool:
        return bool(self.row_invert or self.row_shade or self.inverted or self.shaded)


def _marks_of(ln: _TLine | None) -> _RowMarks:
    """The one place that reads a row's marks (drawn or not, its kind, its boxes)."""
    if ln is None:
        return _RowMarks()
    inv, shade = ln.row.has("invert"), ln.row.has("shade")
    return _RowMarks(inv, shade, tuple(s for s in ln.slots if s.invert and not inv),
                     tuple(s for s in ln.slots if s.shade and not shade))  # fmt: skip


def _marked(lines: list[_TLine]) -> bool:
    """Whether a row has an inverted or shaded cell, or an {.invert} or {.shade} after it: then it is drawn (a row of
    a table of pairs that drops its right cell: on any of its lines)."""
    return any(_marks_of(ln) for ln in lines)


def _kind(lines: list[_TLine], zebra: bool = False) -> str:
    """A drawn row's kind (table_pieces): band when the whole row is white on black, zebra when it has grey dots."""
    mk = _marks_of(lines[0] if lines else None)
    words = ["band"] if mk.row_invert else []
    if zebra or mk.row_shade or any(_marks_of(ln).shaded for ln in lines):
        words.append("zebra")
    return " ".join(words) or "drawn"


def _off_edge(lo: int, hi: int, width: int, edge: int) -> int:
    """How far text from `lo` to `hi` moves (dots, + to the right) to stay `edge` dots inside a canvas `width` wide:
    0 when it already does, or is too wide to."""
    if hi - lo > width - 2 * edge:
        return 0
    return max(0, edge - lo) or min(0, width - edge - hi)


def _invert_boxes(im: Image.Image, boxes: list, bottom: int) -> None:
    """A row's inverted boxes (mark_boxes) turned white on black, down to `bottom`, or over the lines given with
    them (line_boxes) (mode L, in place)."""
    for inverted, (lo, hi), *ys in boxes:
        top, end = ys or (0, bottom)
        if inverted and hi > lo:
            box = (lo, top, hi, end)
            im.paste(ImageOps.invert(im.crop(box)), box[:2])


def _shade_boxes(im: Image.Image, boxes: list, bottom: int) -> Image.Image:
    """The grey dots of a row's shaded boxes (imaging.shade: kept off the letters and off black)."""
    for inverted, (lo, hi), *ys in boxes:
        top, end = ys or (0, bottom)
        if not inverted and hi > lo:
            im = imaging.shade(im, (lo, top, hi, end))
    return im


def _any_class(attrs: list[Attrs], cls: str) -> bool:
    return any(a.has(cls) for a in attrs)


def _offset(align: str, free: int) -> int:
    """How far into its room a cell's text starts, `free` being the room it leaves (:-- --: :-:, or its class)."""
    return {"right": free, "center": free // 2}.get(align, 0)


def _padded(
    slots: list[_Slot], segs: list[list[Cell]], grid: list[int], band: bool = False
) -> tuple[list[Cell], list[Cell]]:
    """A table line on the column grid: each cell's text aligned in its width (a span's: the widths it covers and
    the spaces between them), one column of space between cells. And the same for the terminal views, an inverted
    cell's columns inverted, and every column of an inverted row (band)."""
    line: list[Cell] = []
    view: list[Cell] = []
    last = len(grid) - 1
    for s, seg in zip(slots, segs, strict=True):
        free = _span(grid, s) - columns(seg)
        left = _offset(s.align, free)
        part = [Cell(" ")] * left + seg + [Cell(" ")] * max(0, free - left)
        gap = [Cell(" ")] if s.last < last else []
        line += part + gap
        view += [replace(c, invert=not c.invert) for c in part + gap] if band else (
            ([replace(c, invert=not c.invert) for c in part] if s.invert else part) + gap)  # fmt: skip
    while line and line[-1] == Cell(" "):
        line.pop()
    while view and view[-1] == Cell(" "):
        view.pop()
    return line, view


@dataclass
class _Slot:
    """A cell of a row on the table's columns: the first and last column it takes (more than one: a span), how
    its text aligns, and whether it is inverted or shaded."""

    first: int
    last: int
    align: str = "left"
    invert: bool = False
    shade: bool = False

    @property
    def cols(self) -> range:
        return range(self.first, self.last + 1)

    @property
    def alone(self) -> bool:
        return self.first == self.last


def _pairs(t: Table, head, style: str, lay: _Lay) -> bool:
    """A table of pairs: two columns, no titles, the second right-aligned (`--:`), no width= and no grid (its
    lines between the columns need one set of them): a total's label and value, a card slip's "left … right"
    lines. Each row splits the line by its own text (Layout.pair_wrap)."""
    return (
        len(lay.fixed) == 2
        and head is None
        and _at(t.aligns, 1, "left") == "right"
        and style != "grid"
        and all(f is None for f in lay.fixed)
        and not t.attrs.has("compact")
    )


@dataclass
class _Lay:
    """A table's column settings in the ink's columns: each column's width= (None: auto), what an auto column
    needs at least, the room the table has (its columns and the spaces between them) and whether bobina check says
    the widths it got (L108)."""

    fixed: list[int | None]
    lo: list[int]  # what each auto column asks at least: its text, up to 2 columns (a wide character)
    hard: list[int]  # what each column can never go below: its widest wide character, else 1; empty: 0
    room: int
    say: bool
    head_slots: list[_Slot] | None = None  # the title row's cells on the columns (table_slots)
    slots: list[list[_Slot]] = field(default_factory=list)  # each body row's
    quiet: bool = False  # a squeezed or cut table: L107 says it, its cut words are not said one by one (L101)
    pair_room: int = 0  # a table of pairs (_pairs): its width in the ink's measure; each row splits it by its text
    doc_font: bool = False  # drawn in the document's body font and size (Layout.table_font), not its own


def _shrink(widths: list[int], cap: int, floors: list[int] | None = None) -> list[int]:
    """Widths scaled down in proportion to add up to at most cap, never below their floors (1 each by default):
    floors of their shares, the columns furthest over theirs giving back first, the largest remainders taking
    what is left. The sum never passes cap: when even the floors do not fit, the last columns give way below them
    (the caller says so: a cut table)."""
    n, total = len(widths), sum(widths)
    floors = [min(f, w) for f, w in zip(floors or [1] * n, widths, strict=True)]
    if total <= cap:
        return list(widths)
    exact = [w * cap / total for w in widths]
    out = [max(f, math.floor(x)) for f, x in zip(floors, exact, strict=True)]
    while sum(out) > cap:
        over = [i for i in range(n) if out[i] > floors[i]]
        if over:  # the floors given to tiny shares: taken back from the column most over its share
            out[max(over, key=lambda i: out[i] - exact[i])] -= 1
        else:  # not even the floors fit
            out[max(i for i in range(n) if out[i] > 0)] -= 1
    for i in sorted(range(n), key=lambda i: exact[i] - out[i], reverse=True):
        if sum(out) >= cap:
            break
        if out[i] < widths[i]:
            out[i] += 1
    return out


def _fit_fixed(lay: _Lay, cap: int) -> tuple[list[int], list[int] | None, str]:
    """How a table's columns fit in cap: (each column's width, 0 for the auto ones, which share the rest; at most
    what each auto column may take, None: no limit; why it changed). Each column keeps its hard minimum (a wide
    character always fits its column; an empty one costs nothing); an auto one asks lo (its text, up to 2). why:
    "" as given; "scaled": the widths given shrank in proportion; "squeezed": not even that fits, every column
    narrowed; "cut": not even every column at its minimum fits, the table is cut at the paper's edge."""
    fixed, lo, hard = lay.fixed, lay.lo, lay.hard
    mine = [i for i, f in enumerate(fixed) if f is not None]
    widths = [max(f, hard[i]) if f is not None else 0 for i, f in enumerate(fixed)]
    need = sum(lo[i] for i, f in enumerate(fixed) if f is None)
    if sum(widths) + need <= cap:
        return widths, None, ""
    if mine and sum(hard[i] for i in mine) + need <= cap:
        got = _shrink([widths[i] for i in mine], cap - need, [hard[i] for i in mine])
        for i, w in zip(mine, got, strict=True):
            widths[i] = w
        return widths, None, "scaled"
    if sum(hard) > cap:
        return (
            [hard[i] if f is not None else 0 for i, f in enumerate(fixed)],
            [hard[i] for i, f in enumerate(fixed) if f is None],
            "cut",
        )
    squeezed = _shrink([widths[i] if f is not None else lo[i] for i, f in enumerate(fixed)], cap, hard)
    most = [w for w, f in zip(squeezed, fixed, strict=True) if f is None]
    return [w if f is not None else 0 for w, f in zip(squeezed, fixed, strict=True)], most, "squeezed"


@dataclass
class _TLine:
    """A printed line of a table: on the column grid (native text, and what the terminal views show) and as each
    cell's text, for a table drawn in a raster font."""

    cells: list[Cell]
    segs: list[list[Cell]]  # each cell's text on this line, one per slot
    slots: list[_Slot] = field(default_factory=list)  # the row's cells on the columns
    row: Attrs = field(default_factory=Attrs)  # the classes after the row's closing pipe
    view: list[Cell] = field(default_factory=list)  # cells, with the inverted cells' columns inverted
    need: int = 0  # the character columns the table's view grid needs (wider than the paper: its own grid)
    widths: list[int] | None = None  # this line's own column widths (a row of a table of pairs), else the table's
    hug: bool = False  # a row of a table of pairs: a marked cell's box is around its text (mark_boxes)
    sized: tuple | None = None  # a row with size=: (each cell's size or None, each cell's text, its line); sized_row


@dataclass
class _Geo:
    """Where a table is drawn: on a canvas `width` dots wide (the paper standing, the table turned), its first
    column `x0` dots in, its columns and the spaces between them `inner` dots wide, `pad` dots of border room on
    each side (style=grid)."""

    t: Table
    style: str
    ink: _NativeInk | _FontInk
    widths: list[int]
    width: int
    x0: int
    inner: int
    pad: int
    fill: bool = False  # the last column runs on to `inner`: a standing table to the paper's edge, to the dot

    @classmethod
    def of(cls, t: Table, style: str, ink: _NativeInk | _FontInk, widths: list[int], width: int | None, x0: int):
        """width None: the table's own width (turned)."""
        pad = ink.unit // 2 if style == "grid" else 0
        inner = ink.dots(sum(widths) + len(widths) - 1)
        return cls(t, style, ink, widths, inner + 2 * pad if width is None else width, x0, inner, pad)

    def strip(self, ln: _TLine) -> Image.Image:
        return self.ink.strip(self.t, ln, ln.widths or self.widths, self.inner, self.fill)


class _NativeInk:
    """A table in the printer font: a column is one character, `wh` times as wide and tall as at 1x (size=1x2
    keeps the columns, each line twice as tall; 2x1 has half the columns)."""

    native = True
    scale = 1  # measure units per column

    def __init__(self, lay: Layout, wh: tuple[int, int] = (1, 1), leading: int | None = None):
        self.lay = lay
        self.em = lay.em
        self.wh = wh
        self.gap = leading  # leading=: the dots under each line (None: the profile's native.line_gap_dots)
        self.unit = lay.p.cell[0] * wh[0]
        self.line_h = lay.em.row_height(TextRow([Cell(" ")], wh, gap=leading))
        self.text_h = lay.p.cell[1] * wh[1]

    measure = staticmethod(columns)

    def units(self, cells: list[Cell]) -> int:
        """A cell's width: its longest line's (a <br> breaks it)."""
        return max(columns(ln) for ln in _cell_lines(cells))

    def dots(self, n: int) -> int:
        return n * self.unit

    def from_dots(self, d: int) -> int:
        """The whole columns that fit in d dots."""
        return d // self.unit

    def lead(self, indent: int) -> int:
        """The columns an indent of `indent` 1x columns (a quote, a list) takes: as many, or fewer wider ones."""
        return -(-indent // self.wh[0])

    def lead_dots(self, indent: int) -> int:
        return self.lead(indent) * self.unit

    def whole(self, seg: list[Cell]) -> bool:
        """A cell's line the printer font cannot print cell by cell (Arabic, Hebrew, Thai; Chinese a script font
        draws): drawn whole (Layout.shaped_line), as a paragraph is."""
        return bool(seg) and bool(self.lay.drawn_whole([Run("".join(c.ch for c in seg))]))

    def shaped(self, ln: _TLine) -> bool:
        return any(self.whole(seg) for seg in ln.segs)

    def strip(self, t: Table, ln: _TLine, widths: list[int], width: int, fill: bool = False) -> Image.Image:
        if not self.shaped(ln):
            return self.em.render_row(TextRow(ln.cells, self.wh, "left", t.line), width, drawn=True).convert("L")
        cells = list(ln.cells)  # the other cells as the printer draws them; these drawn whole in their room
        whole = [(s, seg) for s, seg in zip(ln.slots, ln.segs, strict=True) if self.whole(seg)]
        for s, _seg in whole:
            start = sum(widths[: s.first]) + s.first
            cells[start : start + _span(widths, s)] = [Cell(" ")] * min(_span(widths, s), len(cells[start:]))
        im = self.em.render_row(TextRow(cells, self.wh, "left", t.line), width, drawn=True).convert("L")
        px = self.lay.p.cell[1] * self.wh[1]
        foot = self.em.baseline * self.wh[1]
        for s, seg in whole:
            pic, asc = self.lay.shaped_line(seg, self.lay.font_path("Spleen", any(c.bold for c in seg), px, t.line),
                                            px, t.line)  # fmt: skip
            room = self.dots(_span(widths, s))
            x = self.dots(sum(widths[: s.first]) + s.first) + max(0, _offset(s.align, room - pic.width))
            pic = pic.crop((0, 0, min(pic.width, room), pic.height))
            y = max(0, foot - asc)
            box = (x, y, min(im.width, x + pic.width), min(im.height, y + pic.height))
            if box[2] > box[0] and box[3] > box[1]:
                part = pic.crop((0, 0, box[2] - box[0], box[3] - box[1]))
                im.paste(ImageChops.darker(im.crop(box), part), box[:2])
        return im


@functools.lru_cache(maxsize=4096)
def _advance64(path: str, px: int, ch: str) -> int:
    return round(rasterfont.load(path, px).getlength(ch) * 64)


class _FontInk:
    """A table drawn in a raster font (font=, size= on its {…} line): cells measured in 1/64 dot, so a line's width
    is the sum of its letters' and wraps exactly; a column is as wide as the font's "0", and a proportional font's
    columns line up by the dot. The fonts are judged (F201, F202, F203) and every letter's font found once, here,
    so a table laid out twice (standing, turned) says its problems in either."""

    native = False

    def __init__(self, lay: Layout, fam: str, px: int, line: int, cells: list[list[Cell]], leading: int | None = None):
        self.lay, self.fam, self.px, self.line = lay, fam, px, line
        self.context = "".join(c.ch for cs in cells for c in cs)  # Han next to kana is Japanese
        self.fallback = rasterfont.resolve("DejaVu Sans").path
        self.fonts = {False: lay.font_path(fam, False, px, line)}
        if any(c.bold for cs in cells for c in cs):
            self.fonts[True] = lay.font_path(fam, True, px, line)
        self._paths: dict = {}
        base = rasterfont.load(self.fonts[False], px)
        self.scale = max(64, _advance64(self.fonts[False], px, "0"))
        self.unit = round(self.scale / 64)
        asc, desc = base.getmetrics()
        self.asc, self.text_h = asc, asc + desc
        self.line_h = self.text_h + (max(2, round(px * 0.25)) if leading is None else leading)  # as a paragraph
        for cs in cells:
            for c in cs:
                if not icons.is_icon(c.ch):
                    lay.glyphs_of(self.path(c), px, c.bold, c.ch)

    def path(self, c: Cell) -> str:
        key = (c.ch, c.bold)
        if key not in self._paths:
            base = self.fonts.get(c.bold) or self.fonts[False]
            cm = rasterfont.cmap(base)
            if c.ch.isspace() or icons.is_icon(c.ch) or not cm or ord(c.ch) in cm:
                self._paths[key] = base
            else:  # the bundled fallback, else the font for that script (F302 when none has it)
                self._paths[key] = self.lay.script_parts(c.ch, base, self.fallback, self.line, self.context)[0][1]
        return self._paths[key]

    def tok(self, c: Cell) -> rasterfont.Tok:
        return rasterfont.Tok(c.ch, self.path(c), self.px, bold=c.bold, italic=c.italic, heavy=c.heavy,
                              icon=icons.name_of(c.ch) or "" if icons.is_icon(c.ch) else "")  # fmt: skip

    def adv(self, c: Cell) -> int:
        if icons.is_icon(c.ch):
            return self.tok(c).width() * 64
        return _advance64(self.path(c), self.px, c.ch)

    def measure(self, cells: list[Cell]) -> int:
        return sum(self.adv(c) for c in cells)

    def units(self, cells: list[Cell]) -> int:
        """A cell's width in columns of the font's "0": its longest line's (a <br> breaks it)."""
        return max(-(-self.measure(ln) // self.scale) for ln in _cell_lines(cells))

    def dots(self, n: int) -> int:
        return round(n * self.scale / 64)

    def from_dots(self, d: int) -> int:
        """The whole columns (each as wide as the font's "0") that fit in d dots."""
        return d * 64 // self.scale

    def lead_dots(self, indent: int) -> int:
        """Dots an indent of `indent` printer-font columns (a quote, a list) takes."""
        return indent * self.lay.p.cell[0]

    def strip(self, t: Table, ln: _TLine, widths: list[int], width: int, fill: bool = False) -> Image.Image:
        """One line of the table in the font: each cell's text aligned in its columns (mode L); fill: the last
        column runs on to `width` (the dots whole columns of the font leave at the paper's edge)."""
        im = Image.new("L", (width, self.line_h), 255)
        for s, seg in zip(ln.slots, ln.segs, strict=True):
            x64 = (sum(widths[: s.first]) + s.first) * self.scale
            room = width * 64 - x64 if fill and s.last == len(widths) - 1 else _span(widths, s) * self.scale
            if seg and scriptfonts.shaped("".join(c.ch for c in seg)):  # Arabic, Hebrew, Thai…: drawn whole, shaped
                pic, asc = self.lay.shaped_line(seg, self.fonts.get(any(c.bold for c in seg)) or self.fonts[False],
                                                self.px, self.line)  # fmt: skip
                x = round(x64 / 64) + max(0, _offset(s.align, room // 64 - pic.width))
                pic = pic.crop((0, 0, min(pic.width, max(1, room // 64)), pic.height))
                y = max(0, self.asc - asc)
                box = (x, y, min(im.width, x + pic.width), min(im.height, y + pic.height))
                if box[2] > box[0] and box[3] > box[1]:
                    im.paste(ImageChops.darker(im.crop(box), pic.crop((0, 0, box[2] - x, box[3] - y))), box[:2])
                continue
            self.draw(im, x64 + max(0, _offset(s.align, room - self.measure(seg))), seg)
        return im

    def draw(self, im: Image.Image, x64: int, cells: list[Cell]) -> None:
        """Cells drawn letter by letter where measure() put them; underline, strike and inverted words as one
        stroke or band per run of the same style; grey words (.shade) on one chessboard, their lines too."""
        runs: list[tuple[tuple, list[Cell]]] = []
        for c in cells:
            key = (c.italic, c.underline, c.strike, c.invert, c.shade)
            if runs and runs[-1][0] == key:
                runs[-1][1].append(c)
            else:
                runs.append((key, [c]))
        for (italic, underline, strike, invert, shade), run in runs:
            x, w = round(x64 / 64), max(1, round((x64 + self.measure(run)) / 64) - round(x64 / 64))
            x64 += self.measure(run)
            ri = Image.new("L", (w + (round(self.px * 0.2) if italic else 0), self.text_h), 255)
            at = 0
            for c in run:
                if not c.ch.isspace():
                    g = rasterfont.draw_tok(self.tok(c), self.asc, self.text_h, self.px)
                    gx = round(at / 64)
                    box = (gx, 0, min(ri.width, gx + g.width), self.text_h)
                    if box[2] > box[0]:
                        ri.paste(ImageChops.darker(ri.crop(box), g.crop((0, 0, box[2] - gx, self.text_h))), box[:2])
                at += self.adv(c)
            ink = 0
            if invert:
                ri, ink = ImageOps.invert(ri), 255
            th = max(2, self.px // 12)
            d = ImageDraw.Draw(ri)
            if underline:
                d.rectangle((0, self.asc + 2, w - 1, self.asc + 1 + th), fill=ink)
            if strike:
                y = self.asc - int(self.px * 0.3)
                d.rectangle((0, y, w - 1, y + th - 1), fill=ink)
            if shade:
                ri = imaging.grey_ink(ri, x)
            box = (x, 0, min(im.width, x + ri.width), self.text_h)
            if box[2] <= box[0]:
                continue
            part = ri.crop((0, 0, box[2] - x, self.text_h))
            im.paste(part if invert else ImageChops.darker(im.crop(box), part), box[:2])


def _along(col: Div) -> float:
    """90 or 270 when everything a column holds is text turned that way (paragraphs, headings, ```text blocks with
    rotate=90 or rotate=270): the column lays it out along its height (Layout.along_column); else 0."""
    angs = set()
    for b in col.children:
        text = isinstance(b, (Paragraph, Heading)) or (isinstance(b, Fence) and _greyed(b))
        try:
            ang = float(b.attrs.kv.get("rotate", "0")) % 360 if text else 0.0
        except ValueError:
            ang = 0.0
        angs.add(ang if ang in (90, 270) else 0.0)
    return angs.pop() if len(angs) == 1 else 0.0


def _greyed(b) -> bool:
    """Whether .shade on this block does something (or the block says itself that it does not): text greys, a box's
    inside, a table's cells and rows (its own {…} line: Layout.table_attrs), columns (Layout.idle)."""
    if isinstance(b, Fence):
        return b.kind not in (*OBJECTS, "image", "raw", "pix")
    return isinstance(b, (Paragraph, Heading, Div, Table))


def _as_paper(row: TextRow) -> TextRow:
    """A line of a black band as the terminal views show it: every cell inverted, but a word inverted on its own,
    black on paper, not."""
    return replace(row, cells=[replace(c, invert=not c.invert) for c in row.cells])


def whiten(cells: list, whole: bool | list[bool], small=lambda c: True) -> tuple[list, list]:
    """The one place that decides which glyphs print white on black: on a black band or in an inverted box (whole:
    for every cell, or one each) the cells not inverted on their own, elsewhere the inverted ones (a cell inverted
    twice is black on paper: left as it is). Those small(cell) enough (the caller: Profile.invert_bold) are made bold
    and heavy (Cell.heavy: drawn a dot taller where bobina draws them; a space too, so a native run of them is one
    ESC E). And the letters of them that were not bold (F206)."""
    out, thin = [], []
    wholes = whole if isinstance(whole, list) else [whole] * len(cells)
    for c, w in zip(cells, wholes, strict=True):
        if c is not None and w != c.invert and small(c):
            if not c.bold and not c.ch.isspace():
                thin.append(c)
            c = replace(c, bold=True, heavy=True)
        out.append(c)
    return out, thin


def _justify(cells: list[Cell], cap: int, measure=columns, unit: int = 1) -> list[Cell]:
    """Spaces of the line's size added between words until the line is `cap` wide (in the unit of measure: columns,
    or dots for a line whose spans have their own size, `unit` dots to a space)."""
    gaps = [i for i, c in enumerate(cells) if c.ch == " "]
    extra = (cap - measure(cells)) // unit
    if not gaps or extra <= 0:
        return cells
    add = {g: extra // len(gaps) + (1 if k < extra % len(gaps) else 0) for k, g in enumerate(gaps)}
    out = []
    for i, c in enumerate(cells):
        out.append(c)
        if i in add:
            out += [c] * add[i]  # as the space it widens: an inverted, bold run stays one ESC E and one GS B
    return out
