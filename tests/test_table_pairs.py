"""A table of pairs: two columns, no titles (totals, a card slip's "left … right" lines). Each row splits the line
by its own text: when both fit with a space between them, one line, the left at the left and the right at the right
edge; when not, the right drops to the line below, still at the right, and the left takes the whole line. A table
with titles, more columns, a width= or a grid keeps one set of columns for every row."""

from bobina.engine import build
from bobina.rows import BitmapRow, TextRow

PAIRS = "| | |\n|---|--:|\n"


def lines(res) -> list[str]:
    """Every printed line of text, the drawn ones as the terminal views show them."""
    out = []
    for r in res.rows:
        if isinstance(r, TextRow):
            out.append("".join(c.ch for c in r.cells).rstrip())
        elif isinstance(r, BitmapRow) and r.text_rows:
            out += ["".join(c.ch for c in v.cells).rstrip() for v in r.text_rows]
    return out


def codes(res) -> list[str]:
    return [n.code for n in res.nudges]


def test_each_row_fits_on_its_own_line_where_one_set_of_columns_would_wrap():
    # one set of columns needs 19 + 1 + 22 = 42 of 32: today both rows wrap
    res = build(PAIRS + "| STONEID: 1234567890 | ATC: 0A1B |\n| VISA | SN PB0000X000000 \\| 7.1 |\n")
    assert lines(res) == ["STONEID: 1234567890    ATC: 0A1B", "VISA      SN PB0000X000000 | 7.1"]
    assert not codes(res)


def test_a_row_that_does_not_fit_drops_its_right_cell_to_the_line_below():
    res = build(PAIRS + "| VISA CREDITO PARCELADO EM 3X SEM JUROS | RRN 12345678901234567890123 |\n| ATC: | 0A1B |\n")
    assert lines(res) == [
        "VISA CREDITO PARCELADO EM 3X SEM",
        "JUROS",
        "     RRN 12345678901234567890123",
        "ATC:                        0A1B",
    ]


def test_exactly_one_space_between_them_still_fits():
    res = build(PAIRS + "| " + "A" * 20 + " | " + "B" * 11 + " |\n")
    assert lines(res) == ["A" * 20 + " " + "B" * 11]


def test_a_right_cell_longer_than_the_line_wraps_at_the_right():
    res = build(PAIRS + "| AID | RRN 123456789012345 SN PB0000X000000 |\n")
    assert lines(res) == ["AID", "          RRN 123456789012345 SN", "                   PB0000X000000"]


def test_totals_print_as_before():
    res = build(PAIRS + "| SUBTOTAL | 88,00 |\n| TOTAL | 96,80 | {.bold}\n")
    assert lines(res) == ["SUBTOTAL                   88,00", "TOTAL                      96,80"]


def test_an_empty_right_cell_leaves_the_left_the_whole_line():
    res = build(PAIRS + "| Aprovado sem senha, compra por aproximação | |\n")
    assert lines(res) == ["Aprovado sem senha, compra por", "aproximação"]


def test_a_span_row_is_one_cell_across_both_columns():
    res = build(PAIRS + "| FARMACIA EXEMPLO CENTRO {span=all .center} |\n| CNPJ: 12.345.678/0001 | 01/12/26 |\n")
    assert lines(res) == ["    FARMACIA EXEMPLO CENTRO", "CNPJ: 12.345.678/0001   01/12/26"]


def test_in_a_raster_font_each_row_is_measured_in_dots():
    doc = "---\nfonts: {body: Atkinson Hyperlegible}\n---\n" + PAIRS
    doc += "| CNPJ: 12.345.678/0001-90 | 01/12/2026 · 23:24 |\n| STONEID: 12345678901234 | ATC: 0A1B |\n{size=18px}\n"
    res = build(doc)
    drawn = [r for r in res.rows if isinstance(r, BitmapRow)]
    assert sum(len(r.text_rows) for r in drawn) == 2  # one line each, as a paragraph would print them
    im = drawn[0].image.convert("1")
    w = im.width
    ink_cols = [x for x in range(w) if any(im.getpixel((x, y)) == 0 for y in range(im.height))]
    assert ink_cols[-1] >= w - 3  # the right cell ends at the paper's edge
    assert not codes(res)


def test_an_inverted_right_cell_is_boxed_where_it_prints():
    res = build(PAIRS + "| TOTAL A PAGAR | 96,80 {.invert} |\n{font=Terminus size=16px}\n")
    im = next(r for r in res.rows if isinstance(r, BitmapRow)).image.convert("1")
    black = [x for x in range(im.width) if im.getpixel((x, 1)) == 0]  # above the letters: only the box
    assert black[0] > im.width // 2  # the box is around the value at the right, not half the paper


# --- what keeps one set of columns ------------------------------------------------------------------------------


def test_a_table_with_titles_keeps_its_columns():
    res = build("| Item | Code |\n|---|--:|\n| STONEID: 1234567890 | SN PB0000X000000 |\n")
    assert len(lines(res)) > 2  # titles, then a wrapped row: the columns are shared by every row


def test_a_column_given_a_width_keeps_its_columns():
    res = build("| | {width=10ch} |\n|---|--:|\n| STONEID: 1234567890 | ATC: 0A1B |\n| VISA | SN PB0000X000000 |\n")
    assert lines(res)[1:] == ["VISA                          SN", "                      PB0000X000", " " * 29 + "000"]


def test_three_columns_keep_their_columns():
    res = build("| | | |\n|---|---|--:|\n| VALOR: | R$ | 65,72 |\n")
    assert lines(res) == ["VALOR:                  R$ 65,72"]


def test_a_grid_keeps_its_columns():
    res = build(PAIRS + "| STONEID: 1234567890 | ATC: 0A1B |\n| VISA | SN PB0000X000000 \\| 7.1 |\n{style=grid}\n")
    assert "STONEID: 1234567890    ATC: 0A1B" not in lines(res)


# --- a raster font's columns leave dots at the paper's edge: the last column takes them -------------------------


def _last_ink(res) -> int:
    im = next(r for r in res.rows if isinstance(r, BitmapRow)).image.convert("1")
    return max(x for x in range(im.width) for y in range(im.height) if im.getpixel((x, y)) == 0)


def test_a_right_aligned_last_column_ends_at_the_papers_edge():
    # Terminus 22px: 384 dots are 34 columns of 11 and 10 dots more
    for doc in (PAIRS + "| a | 31,21 |\n{font=Terminus size=22px}\n",
                "| Item | Price |\n|---|--:|\n| a | 31,21 |\n{font=Terminus size=22px}\n"):  # fmt: skip
        assert _last_ink(build(doc)) >= 380


def test_a_compact_table_keeps_its_width():
    res = build(PAIRS + "| a | 31,21 |\n{font=Terminus size=22px .compact}\n")
    assert _last_ink(res) < 200


# --- marks: an inverted cell keeps its box where it prints (from the review) ----------------------------------------


def _rows_with_black(im, x0: int, x1: int) -> list[int]:
    return [y for y in range(im.height) if any(im.getpixel((x, y)) == 0 for x in range(x0, x1))]


def test_an_inverted_right_cell_that_drops_is_boxed_on_its_own_line():
    for font in ("", "{font=Terminus size=16px}\n"):
        res = build(PAIRS + "| VISA CREDITO PARCELADO EM 3X SEM JUROS | SN PB0000X000000 {.invert} |\n" + font)
        im = next(r for r in res.rows if isinstance(r, BitmapRow)).image.convert("1")
        box = [y for y in range(im.height) if sum(im.getpixel((x, y)) == 0 for x in range(200, im.width)) > 100]
        assert box and box[0] >= im.height // 2  # the box is on the value's line, not over the left text
        top = _rows_with_black(im, 0, 30)
        assert top and top[0] < im.height // 3  # the left text above it is drawn, black on white


def test_an_inverted_left_cell_that_drops_does_not_invert_the_right_one():
    res = build(PAIRS + "| VISA CREDITO PARCELADO EM 3X SEM JUROS {.invert} | RRN 12345678901234567890123 |\n")
    im = next(r for r in res.rows if isinstance(r, BitmapRow)).image.convert("1")
    bottom = im.height - 3  # under the right value's letters: paper, not a black box
    assert all(im.getpixel((x, bottom)) == 255 for x in range(im.width))


def test_an_inverted_cell_in_a_proportional_font_is_boxed_around_its_whole_text():
    doc = "---\nfonts: {body: Atkinson Hyperlegible}\n---\n" + PAIRS

    def image(cls):
        res = build(doc + f"| WWWWWWWWWWWWWWWWWWW {cls}| 1111111111 |\n{{size=18px}}\n")
        return next(r for r in res.rows if isinstance(r, BitmapRow)).image.convert("1")

    plain = image("")
    ws_end = max(
        x for x in range(plain.width // 2 + 100) if any(plain.getpixel((x, y)) == 0 for y in range(plain.height))
    )
    boxed = image("{.invert} ")
    box = [x for x in range(boxed.width) if boxed.getpixel((x, 1)) == 0]  # above the letters: only the box
    assert box[0] < 5 and box[-1] >= ws_end  # every W inside it, white on black


def test_a_last_column_given_a_width_is_not_widened_to_the_edge():
    res = build("| A | B {width=6ch} |\n|---|--:|\n| x | 12 |\n{font=Terminus size=22px}\n")
    assert _last_ink(res) < 380


# --- from break-ui: marks hug their text, and the same text fits the same way ---------------------------------------


def _drawn(res):
    return next(r for r in res.rows if isinstance(r, BitmapRow)).image.convert("1")


def _box(im, y: int = 1) -> list[int]:
    return [x for x in range(im.width) if im.getpixel((x, y)) == 0]  # above the letters: only boxes


def test_a_mark_does_not_change_whether_a_row_fits():
    doc = "---\nfonts: {body: Atkinson Hyperlegible}\n---\n" + PAIRS
    rows = "| WWWWWWWWWWWWWWWWW | 111 |\n| WWWWWWWWWWWWWWWWW | 111 {.invert} |\n{size=22px}\n"
    drawn = [r for r in build(doc + rows).rows if isinstance(r, BitmapRow)]
    assert sum(len(r.text_rows) for r in drawn) == 2  # one line each


def test_an_inverted_value_that_drops_is_boxed_around_its_text_not_the_line():
    for font in ("", "{font=Terminus size=16px}\n"):
        im = _drawn(build(PAIRS + "| VISA CREDITO PARCELADO EM 3X SEM JUROS | 111 {.invert} |\n" + font))
        box = _box(im, im.height - 2)
        assert box and box[0] > im.width * 3 // 4  # around "111" at the right edge


def test_an_inverted_left_label_is_boxed_around_its_text():
    im = _drawn(build(PAIRS + "| SUBTOTAL {.invert} | 88,00 |\n"))
    box = _box(im)
    assert box and box[-1] < im.width // 2  # around "SUBTOTAL", not up to the value


def test_an_empty_inverted_cell_prints_no_bar():
    im = _drawn(build(PAIRS + "| A | 1 |\n| {.invert} | {.invert} |\n| B | 2 |\n"))
    assert not any(all(im.getpixel((x, y)) == 0 for x in range(40, 340)) for y in range(im.height))


def test_a_table_of_pairs_in_a_narrow_column_stands():
    doc = ":::: {.columns}\n::: {.column width=30%}\n" + PAIRS + "| SUBTOTAL | 88,00 |\n| TOTAL | 1.234.567,89 |\n"
    res = build(doc + ":::\n::: {.column}\ntexto\n:::\n::::\n")
    assert "L106" not in [n.code for n in res.nudges]  # a value can always go on the line below: never turned


# --- a left cell that wraps takes the right one on its last line when it fits there ----------------------------------


def test_a_value_goes_on_the_last_line_of_a_wrapped_label_when_it_fits():
    res = build(PAIRS + "| Pão de queijo recheado com catupiry e bacon | 18,50 |\n")
    assert lines(res) == ["Pão de queijo recheado com", "catupiry e bacon           18,50"]


def test_a_value_that_does_not_fit_the_last_line_still_drops():
    res = build(PAIRS + "| VISA CREDITO PARCELADO EM TRES VEZES SEM JUROS | RRN 12345678901234567890123 |\n")
    assert lines(res) == ["VISA CREDITO PARCELADO EM TRES", "VEZES SEM JUROS", "     RRN 12345678901234567890123"]


def test_the_old_drop_now_shares_the_last_line():
    res = build(PAIRS + "| VISA CREDITO PARCELADO EM 3X SEM JUROS | SN PB0000X000000 |\n")
    assert lines(res) == ["VISA CREDITO PARCELADO EM 3X SEM", "JUROS           SN PB0000X000000"]


def test_a_label_on_one_line_with_no_room_still_drops_its_value():
    res = build(PAIRS + "| Suco de laranja natural 500 ml | 12,00 |\n")
    assert lines(res) == ["Suco de laranja natural 500 ml", "                           12,00"]
