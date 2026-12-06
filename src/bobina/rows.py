"""Print rows: the single intermediate between layout and output.

Both the ESC/POS encoder and the preview consume the same rows, so the preview shows exactly
what is sent ("what you check is what you print")."""

from __future__ import annotations

from dataclasses import dataclass, field

from PIL import Image


@dataclass
class Cell:
    ch: str
    bold: bool = False
    underline: bool = False
    invert: bool = False
    italic: bool = False
    strike: bool = False
    wide: bool = False  # occupies two columns (CJK, drawn checkbox)
    scale: tuple[int, int] | None = None  # its own size, a printer multiplier (a span's size=); None: the row's
    heavy: bool = False  # printed white on black below the size the paper holds (layout.whiten): bold, and drawn a
    # dot taller where bobina draws it (Emulator.line_image); a native one gets the printer's bold, ESC E
    shade: bool = False  # grey text (.shade): its dots on a chessboard (imaging.grey_ink), so never native


def columns(cells: list[Cell]) -> int:
    """The columns these cells take on the character grid (a wide character takes 2)."""
    return sum(2 if c.wide else 1 for c in cells)


@dataclass
class TextRow:
    cells: list[Cell]
    scale: tuple[int, int] = (1, 1)
    align: str = "left"
    line: int = 0
    native: bool = True  # False: printed as an image through the font emulator
    reason: str = ""  # why it is not native
    upside_down: bool = False  # ESC { 1 (the block's rows are sent in reverse order)
    tracking: int = 0  # extra dots after each character (ESC SP n; how it scales with the width: Profile.tracking_gap)
    gap: int | None = None  # dots between this line and the next (None: profile native.line_gap_dots)

    def columns(self) -> int:
        return columns(self.cells)

    def scale_of(self, c: Cell) -> tuple[int, int]:
        return c.scale or self.scale

    def mixed(self) -> bool:
        """A span on it has its own size (Um [BRS]{size=2x} dois): the sizes change along the line."""
        return any(c.scale and c.scale != self.scale for c in self.cells)

    def width(self) -> int:
        """Columns at 1x the row takes on the paper: each cell's columns times its own width."""
        return sum((2 if c.wide else 1) * self.scale_of(c)[0] for c in self.cells)

    def height(self) -> int:
        """Lines at 1x the row takes: its tallest cell's height (the others stand on its baseline)."""
        return max([self.scale[1], *(c.scale[1] for c in self.cells if c.scale)])

    def runs(self) -> list[tuple[tuple[int, int], list[Cell]]]:
        """The cells in runs of one size, left to right: each is drawn at its own size (such a row is never native)."""
        out: list[tuple[tuple[int, int], list[Cell]]] = []
        for c in self.cells:
            s = self.scale_of(c)
            if out and out[-1][0] == s:
                out[-1][1].append(c)
            else:
                out.append((s, [c]))
        return out


@dataclass
class Boxed:
    """What the terminal views need to draw a ::: box: its frame on the paper's columns and the rows inside it."""

    rows: list  # the content, laid out at the box's inner width (a band title comes first, as its own row)
    inner: int  # dots: the width the content was laid out at
    left: int  # columns from the paper's edge to the frame (quote bars and list indents included in `lead`)
    cols: int  # columns the box takes, its frame included
    title: str = ""  # a title on the border, as printed (cut with … when it did not fit)
    style: str = "solid"  # solid, dashed, dotted, double: the frame's line
    lead: str = ""  # what the view shows before the box: the bars of the quotes it is in
    turned: float = 0  # degrees it was turned (rotate=, .flip): the view shows it standing, under a mark
    row_tops: tuple = ()  # dots from the top of the box's picture to each of its rows (a box cut across labels)
    open_top: bool = False  # a piece of a box cut across turned labels: no frame line on that side (┄ instead)
    open_bottom: bool = False
    invert: bool = False  # ::: {.box .invert}: white on black on paper (the views reverse it, as a band)
    corner: str = ""  # corner=chamfer|round|pill ("": square): the views draw ╱╲ or ╭╮ at its corners


@dataclass
class Column:
    """One column of a :::: {.columns} row, as the terminal views draw it."""

    rows: list  # its content, laid out at its width
    inner: int  # dots: the width it was laid out at
    left: int  # columns from the paper's edge to the column (quote bars and list indents included)
    top: int = 0  # dots from the top of the row to the top of the column's content (valign=)
    valign: str = ""  # top, middle, bottom: the views place it so among the others' lines ("": by `top`)


@dataclass
class Columned:
    """A row of :::: {.columns} side by side: what the terminal views need to draw it as a map of the paper."""

    columns: list  # Column, left to right
    lead: str = ""  # what the view shows before the columns: the bars of the quotes they are in
    turned: bool = False  # a label of turned columns (orientation=vertical): the view shows it standing, under a mark
    lines: int = 0  # a turned label's height in the views' lines (valign= places a column in it); 0: the tallest's
    rule: str = ""  # rule= on the columns (solid, dashed, dotted): the views draw │ ╎ ┊ in each gap


@dataclass
class BitmapRow:
    image: Image.Image  # mode "1", full paper width
    line: int = 0
    kind: str = "image"
    text_rows: list | None = None  # for text drawn as an image (inverted bands): shown as text in views
    untested: tuple[str, ...] = ()  # features not tested on paper it draws (features.py, "zebra"): note P301
    wide_view: bool = False  # a table or text in a smaller font whose text rows need more columns than the paper:
    # the terminal views widen their frame to hold them (view.width)
    box: Boxed | None = None  # a ::: box: the views draw its frame and its content (view.box_lines)
    columns: Columned | None = None  # a row of :::: {.columns}: the views draw them side by side (view.columns_lines)
    code_spans: tuple = ()  # (top, bottom, kind) of each code drawn in it: a turned label never resamples or cuts them
    keep: tuple = ()  # (x0, y0, x1, y1) of each code's white tile in it: an inverted box leaves them black on white
    dark: tuple = ()  # (x0, y0, x1, y1) of each inverted box in it: a turned label cuts across their black rows too
    view: list[str] | None = None  # what the terminal views show instead of braille (a chart: its labels as text)
    grid: int = 0  # text drawn in a font smaller than the printer's: how many of its letters fit across the paper,
    # the views' columns for the paper (view.lines: its lines centred on them, the rules as wide)


@dataclass
class QRRow:
    data: str
    module: int
    ecc: str
    align: str = "center"
    line: int = 0
    native: bool = True
    version: int = 0  # the version the printer draws (a firmware that takes the module as minimum version, profile
    # qr.native_module_param); 0: the smallest one the content fits
    param: int = 0  # the module parameter sent (GS ( k fn 167) when it is not the module in dots; 0: module)


@dataclass
class BarcodeRow:
    kind: str
    data: str
    module: int
    height: int
    text: str = "below"
    align: str = "center"
    line: int = 0


@dataclass
class FeedRow:
    dots: int
    mark: str = field(default="", compare=False)  # "tear": the feed to the tear bar (drawn ⟶ in terminal views);
    # "cut": the space between --compact labels when no cut line is printed (drawn ✂ in terminal views)
    tear_at: int | None = field(default=None, compare=False)  # --marks tear: the printed line, this many dots in


@dataclass
class RawRow:
    data: bytes
    line: int = 0


Row = TextRow | BitmapRow | QRRow | BarcodeRow | FeedRow | RawRow


@dataclass
class Job:
    rows: list = field(default_factory=list)
    width: int = 384
