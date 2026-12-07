"""An inverted cell, row or title band at the paper's edge: its white text keeps the box's inner margin on that side
too (the text moves in), as it has on the side away from the edge; nothing else of the table moves."""

import pytest

from bobina.engine import build
from bobina.rows import BitmapRow

W, EDGE = 384, 4  # mtp-ii-58; raster.invert_margin_dots
PAIRS = "| | |\n|---|--:|\n"


def boxes(im) -> list[tuple[int, int, int, int]]:
    """Each black box of a drawn row (found on its first row of dots, above the letters): (left, right, its first
    white column of text, its last), the right ones past the box."""
    g = im.convert("1")
    runs, x = [], 0
    while x < g.width:
        if g.getpixel((x, 1)) == 0:
            start = x
            while x < g.width and g.getpixel((x, 1)) == 0:
                x += 1
            runs.append((start, x))
        x += 1
    out = []
    for lo, hi in runs:
        tall = [y for y in range(g.height) if g.getpixel((lo, y)) == 0]
        white = [x for x in range(lo, hi) for y in tall if g.getpixel((x, y)) != 0]
        out.append((lo, hi, min(white), max(white) + 1))
    return out


def drawn(res, nth: int = 0) -> BitmapRow:
    """The nth drawn row with a black box."""
    return [r for r in res.rows if isinstance(r, BitmapRow) and boxes(r.image)][nth]


def margins(box) -> tuple[int, int]:
    lo, hi, a, b = box
    return a - lo, hi - b


@pytest.mark.parametrize("font", ["", "{font=Terminus size=16px}\n", "{size=2x}\n"])
def test_an_inverted_value_at_the_right_edge_keeps_a_margin_on_the_right(font):
    res = build(PAIRS + "| TOTAL | 96,80 {.invert} |\n" + font)
    ((lo, hi, a, b),) = boxes(drawn(res).image)
    left, right = margins((lo, hi, a, b))
    assert hi == W  # the box runs to the edge
    assert right >= EDGE and abs(left - right) <= 2, (left, right)  # as on its left


@pytest.mark.parametrize("font", ["", "{font=Terminus size=16px}\n", "{size=20px}\n"])
def test_an_inverted_cell_of_a_table_with_titles_has_as_much_black_on_both_sides(font):
    """Its box stays on its columns (the next column's text close by): the text centred in it, not at the edge."""
    res = build("| Item | Qty | Price |\n|---|--:|--:|\n| Espresso | 1 | 96,80 {.invert} |\n" + font)
    ((lo, hi, a, b),) = boxes(drawn(res).image)
    left, right = margins((lo, hi, a, b))
    assert hi == W and right >= 2 and abs(left - right) <= 2, (left, right)


def test_an_inverted_row_keeps_a_margin_at_both_edges():
    res = build("| | |\n|---|--:|\n| TOTAL | 61,00 | {.invert}\n")
    ((lo, hi, a, b),) = boxes(drawn(res).image)
    assert (lo, hi) == (0, W) and a - lo >= EDGE and hi - b >= EDGE


def test_the_title_band_keeps_a_margin_at_both_edges():
    res = build("| Item | Price |\n|---|--:|\n| Espresso | 9,00 |\n{style=header-invert}\n")
    ((lo, hi, a, b),) = boxes(drawn(res).image)
    assert (lo, hi) == (0, W) and a - lo >= EDGE and hi - b >= EDGE


def test_an_inverted_left_cell_keeps_a_margin_at_the_left_edge():
    res = build("| A | B |\n|---|--:|\n| TOTAL {.invert} | 9,00 |\n")
    ((lo, hi, a, b),) = boxes(drawn(res).image)
    assert lo == 0 and a - lo >= EDGE


def test_only_the_inverted_text_moves_in():
    im = drawn(build(PAIRS + "| TOTAL | 96,80 {.invert} |\n")).image.convert("1")
    box = im.crop((0, 0, W // 2, im.height)).point(lambda v: 255 - v).getbbox()
    assert box and box[0] <= 2  # the label stays at the paper's left edge


def test_the_lines_of_an_inverted_cell_move_alike():
    res = build("| Item | Qty | Price |\n|---|--:|--:|\n| VERYLONGUNBROKENITEMNAMEXXXXXXXXX {.invert} | 1 | 1,00 |\n")
    im = drawn(res).image.convert("1")
    ((lo, hi, _, _),) = boxes(im)
    half = im.height // 2
    starts = [min(x for x in range(lo, hi) for y in range(y0, y1) if im.getpixel((x, y)) != 0)
              for y0, y1 in ((2, half), (half, im.height - 2))]  # fmt: skip
    assert starts[0] == starts[1] and starts[0] - lo >= 2  # the two lines start at one place, in from the edge


def test_the_lines_of_a_centred_inverted_cell_keep_one_centre():
    """Only the long line reaches the edge; the short one moves with it (from the review)."""
    res = build(
        "| Item | Qty | Price |\n|:-:|--:|--:|\n| 12345678901234 ab {.invert} | 1 | Espresso long item name here |\n"
    )
    im = drawn(res).image.convert("1")
    ((lo, hi, _, _),) = boxes(im)
    half = im.height // 2
    mids = []
    for y0, y1 in ((2, half), (half, im.height - 2)):
        xs = [x for x in range(lo, hi) for y in range(y0, y1) if im.getpixel((x, y)) != 0]
        mids.append((min(xs) + max(xs)) / 2)
    assert abs(mids[0] - mids[1]) <= 1.5, mids
