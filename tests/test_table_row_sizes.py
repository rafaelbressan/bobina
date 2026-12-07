"""size= on a table row (after its closing pipe) or on a body cell (span=all too): that row's or cell's text at
that size, drawn; the row grows taller, its columns are the table's (a sized cell counts at its size when they are
sized); text that no longer fits wraps as any cell does, but a number is never cut (L118)."""

import pytest

from bobina.engine import build
from bobina.rows import BitmapRow, TextRow

NFCE = (
    "| Código | Descrição | Qtd | Vl Un | Vl Total |\n|---|---|--:|--:|--:|\n"
    "| 439805 | TYLENOL SINUS 50030.. | 1 | 26,05 | 26,05 |\n"
    "| | Desconto: 5,50 Sub: 20,55 {span=all .right .bold size=20px} |\n"
    "{style=plain font=Terminus size=16px}\n"
)
PAIRS = "| | |\n|---|--:|\n| VALOR TOTAL R$ | 96,93 |\n| Desconto R$ | 31,21 | {.bold size=24px}\n{font=Terminus size=16px}\n"
NATIVE = "| Item | Total |\n|---|--:|\n| Café | 4,50 |\n| TOTAL | 61,00 | {.bold size=2x}\n"


def codes(res) -> list[str]:
    return [n.code for n in res.nudges]


def drawn(res) -> list[BitmapRow]:
    return [r for r in res.rows if isinstance(r, BitmapRow) and r.kind in ("text", "band")]


def ink_rows(im) -> int:
    """The rows of dots with ink in a picture (mode 1: 0 is ink)."""
    bw = im.convert("L")
    return sum(1 for y in range(bw.height) if any(bw.getpixel((x, y)) < 128 for x in range(bw.width)))


@pytest.mark.parametrize("src", [NFCE, PAIRS, NATIVE])
def test_a_sized_row_is_taller_and_says_nothing(src):
    plain = build(src.replace(" size=20px}", "}").replace(" size=24px}", "}").replace(" size=2x}", "}"))
    res = build(src)
    assert not [c for c in codes(res) if c.startswith(("M", "L"))], res.nudges
    assert sum(r.image.height for r in drawn(res)) > sum(r.image.height for r in drawn(plain)) or (
        len(drawn(res)) > len(drawn(plain))
    )


def test_the_row_size_draws_every_cell_of_the_row_and_the_others_stay():
    res = build(NATIVE)
    (big,) = drawn(res)  # the TOTAL row, drawn; the others native
    assert big.image.height >= 48 and [v.cells[0].ch for v in big.text_rows] == ["T"]
    assert sum(isinstance(r, TextRow) for r in res.rows) == 2  # the titles and Café
    assert "61,00" in "".join(c.ch for c in big.text_rows[0].cells)


def test_a_sized_cell_widens_its_column_and_the_number_is_never_cut():
    res = build(NATIVE)
    assert "L101" not in codes(res) and "L118" not in codes(res)
    (big,) = drawn(res)
    bw = big.image.convert("L")  # 61,00 at 2x: 5 letters of 24 dots, ending at the paper's edge
    right = max(x for x in range(bw.width) for y in range(bw.height) if bw.getpixel((x, y)) < 128)
    left = min(x for x in range(bw.width // 2, bw.width) for y in range(bw.height) if bw.getpixel((x, y)) < 128)
    assert right >= 370 and right - left >= 100


def test_a_number_too_wide_for_its_columns_prints_smaller_and_says_so():
    src = "| Item | Qty | Total |\n|---|--:|--:|\n| Rice | 1 | 4,50 |\n| TOTAL | 1 | 1.234.567,89 {size=4x} |\n"
    res = build(src)
    said = [n.message for n in res.nudges if n.code == "L118"]
    assert said and "size=4x" in said[0] and "never cut" in said[0]
    assert "L101" not in codes(res)


def test_a_span_with_size_wraps_in_its_columns_at_a_space():
    src = NFCE.replace("Sub: 20,55", "Subtotal da compra: 20,55").replace("20px", "28px")
    res = build(src)
    assert "L101" not in codes(res)
    rows = [r for r in res.rows if isinstance(r, BitmapRow)]
    assert any(ink_rows(r.image) > 40 for r in rows)  # two lines of 28px


def test_size_on_a_row_of_a_table_of_pairs_keeps_its_right_cell_at_the_edge():
    res = build(PAIRS)
    big = [r for r in res.rows if isinstance(r, BitmapRow) and any("Desconto" in "".join(c.ch for c in v.cells)
                                                                    for v in r.text_rows)]  # fmt: skip
    assert big
    bw = big[0].image.convert("L")
    right = max(x for x in range(bw.width) for y in range(bw.height) if bw.getpixel((x, y)) < 128)
    assert right >= bw.width - 4


def test_an_inverted_sized_cell_is_one_black_box_as_tall_as_the_row():
    res = build("| Item | Total |\n|---|--:|\n| Troco | 3,20 {size=2x .invert} |\n")
    (row,) = [r for r in res.rows if isinstance(r, BitmapRow) and r.text_rows]
    bw = row.image.convert("L")
    x = bw.width - 2
    dark = [y for y in range(bw.height) if bw.getpixel((x - 60, y)) < 128]
    assert dark and max(dark) - min(dark) >= 48


@pytest.mark.parametrize(
    ("tail", "said"),
    [
        ("| a | 1 | {size=huge2}", "unknown size 'huge2'"),
        ("| a | 1 {size=0x} |", "size=0x: the printer font takes 1x to 8x"),
    ],
)
def test_a_wrong_size_is_said(tail, said):
    res = build("| Item | Total |\n|---|--:|\n" + tail + "\n")
    assert said in [n.message for n in res.nudges if n.code == "M101"]


def test_size_on_a_title_cell_still_does_nothing_and_says_so():
    res = build("| Item {size=2x} | Total |\n|---|--:|\n| a | 1 |\n")
    assert any("size= at the end of a title cell does nothing" in n.message for n in res.nudges)


def test_a_sized_row_in_a_grid_and_in_a_turned_table():
    for attrs in ("style=grid", "orientation=vertical", "style=zebra", "style=lines"):
        res = build(NATIVE + f"{{{attrs}}}\n")
        assert not [c for c in codes(res) if c in ("M101", "L101")], (attrs, res.nudges)


def test_a_sized_row_on_80mm():
    res = build(NFCE, profile_name="epson-tm-t20iii")
    assert "L101" not in codes(res)
    assert all(r.image.width <= 576 for r in res.rows if isinstance(r, BitmapRow))


def test_a_long_sized_row_of_a_table_of_pairs_prints():
    left = "Pagamento parcelado no cartao de credito em tres vezes sem juros nem taxas extras aaaaaaaaaaa"
    res = build(f"|  |  |\n|---|--:|\n| {left} | R$ 1.234,56 e mais umas coisas longas aqui | {{size=2x}}\n")
    assert not [n for n in res.nudges if n.severity == "error"] and drawn(res)


def test_a_sized_cell_in_a_squeezed_table_says_its_cuts_as_the_others_do():
    cols = 12
    head = "| " + " | ".join(f"C{i}" for i in range(cols)) + " |\n|" + "---|" * cols + "\n"
    row = "| " + " | ".join("abcdefgh" for _ in range(cols)) + " |"
    plain = build(head + row + "\n{orientation=horizontal}\n")
    sized = build(head + row + " {size=2x}\n{orientation=horizontal}\n")
    assert codes(sized).count("L101") == codes(plain).count("L101")


def test_a_number_that_cannot_fit_even_smaller_keeps_the_size_asked_and_says_the_cut():
    res = build("| x | y |\n|---|--:|\n| a | 1234567890123456789012345678901234567890 {size=3x} |\n")
    assert "L101" in codes(res) and "L118" not in codes(res)


def test_a_stretched_size_in_a_raster_table_says_its_height_was_used():
    res = build("| a | b |\n|---|--:|\n| x | 9,00 {size=1x2} |\n{font=Terminus size=16px}\n")
    assert any(n.code == "F303" and "1x2" in n.message for n in res.nudges)


def test_a_missing_letter_in_an_italic_table_line_is_said():
    res = build("| a | b |\n|---|---|\n| *x* | \U0001ffff |\n")
    assert "F302" in codes(res)
