"""Letters and sizes count in the text's own font: in a document set in a raster font (fonts: body: Terminus, size:
12px), indent=13 is 13 of its letters, width=18ch 18 of them, size=2x twice its size; a document in the printer
font keeps the printer's columns and multipliers."""

from PIL import ImageOps

from bobina.engine import build
from bobina.rows import BitmapRow

TERMINUS_12 = "---\nfonts: {body: Terminus}\nsize: 12px\n---\n\n"  # a letter of 6 dots: 64 across 58 mm
PLEX_16 = '---\nfonts: {body: "IBM Plex Mono"}\nsize: 16px\n---\n\n'


def bitmaps(res, kind: str = "text") -> list[BitmapRow]:
    return [r for r in res.rows if isinstance(r, BitmapRow) and r.kind == kind]


def ink(im) -> tuple[int, int, int, int]:
    return ImageOps.invert(im.convert("L")).getbbox()


def said(res, code: str) -> list[str]:
    return [n.message for n in res.nudges if n.code == code]


def test_indent_counts_the_letters_of_the_body_font():
    res = build(TERMINUS_12 + "0 {indent=13}\n\n0\n")
    moved, plain = bitmaps(res)
    assert ink(moved.image)[0] - ink(plain.image)[0] == 13 * 6  # 13 letters of Terminus 12px, not of the printer


def test_indent_counts_the_letters_of_a_blocks_own_font():
    res = build('0 {font="IBM Plex Mono" size=16px indent=4}\n\n0 {font="IBM Plex Mono" size=16px}\n')
    moved, plain = bitmaps(res)
    from bobina import rasterfont

    letter = rasterfont.Tok("0", rasterfont.resolve("IBM Plex Mono").path, 16).width()
    assert ink(moved.image)[0] - ink(plain.image)[0] == 4 * letter


def test_indent_in_the_printer_font_counts_its_columns():
    res = build("0 {indent=4}\n\n0 {indent=4 render=raster}\n")
    assert [c.ch for c in res.rows[1].cells[:5]] == [" "] * 4 + ["0"]  # natively: 4 columns
    (drawn,) = bitmaps(res)
    assert ink(drawn.image)[0] >= 4 * 12  # the printer font's look: its 12-dot columns


def test_a_multiplier_doubles_the_body_size():
    res = build(PLEX_16 + "TOTAL {size=2x}\n\nTOTAL\n")
    big, small = bitmaps(res)
    assert abs(ink(big.image)[3] - ink(big.image)[1] - 2 * (ink(small.image)[3] - ink(small.image)[1])) <= 2
    assert ink(big.image)[3] - ink(big.image)[1] < 30  # 32px, not 48px (twice the printer font)


def test_a_multiplier_on_a_span_doubles_its_blocks_size():
    res = build(PLEX_16 + "a [B]{size=2x} c\n")
    assert not said(res, "F205") and not said(res, "M101")
    (row,) = bitmaps(res)
    assert ink(row.image)[3] - ink(row.image)[1] < 34


def test_a_multiplier_in_a_printer_font_document_stays_the_printers():
    res = build('TOTAL {font="IBM Plex Mono" size=2x}\n')
    (row,) = bitmaps(res)
    assert ink(row.image)[3] - ink(row.image)[1] > 30  # 48px: twice the printer font, as before


def test_an_uneven_multiplier_in_a_raster_body_says_the_height_was_used():
    res = build(TERMINUS_12 + "TOTAL {size=1x2}\n")
    assert any("height was used" in m for m in said(res, "F303"))


def test_ch_in_columns_counts_the_letters_of_the_body():
    res = build(TERMINUS_12 + ":::: {.columns}\n::: {.column width=18ch}\nA\n:::\n::: {.column}\nB\n:::\n::::\n")
    (row,) = bitmaps(res, "columns")
    first = row.columns.columns[0]
    assert first.inner == 9 * 12  # 18 letters of 6 dots: 9 printer columns


def test_ch_rounds_up_to_whole_printer_columns():
    res = build(PLEX_16 + ":::: {.columns}\n::: {.column width=5ch}\nA\n:::\n::: {.column}\nB\n:::\n::::\n")
    (row,) = bitmaps(res, "columns")
    from bobina import rasterfont

    letter = rasterfont.Tok("0", rasterfont.resolve("IBM Plex Mono").path, 16).width()
    assert row.columns.columns[0].inner >= 5 * letter  # never fewer letters than asked


def test_ch_on_a_box_counts_the_letters_of_the_body():
    res = build(TERMINUS_12 + "::: {.box width=20ch}\nA\n:::\n")
    (box,) = bitmaps(res, "box")
    assert box.box.cols * 12 == 20 * 6


def test_the_letters_in_messages_are_the_bodys():
    res = build(TERMINUS_12 + ":::: {.columns}\n::: {.column width=40ch}\nA\n:::\n::: {.column width=40ch}\nB\n"
                ":::\n::::\n")  # fmt: skip
    (msg,) = [m for m in said(res, "M101") if "widths ask for" in m]
    assert "ask for 82 of the 64 letters" in msg  # 40 + 40 and a gap of one printer column (2 letters)


def test_a_squeezed_qr_says_the_letters_of_the_body_it_needs():
    qr = "```qr\nhttps://exemplo.com/consulta/276712/" + "x" * 60 + "\n```\n"
    doc = ":::: {.columns}\n::: {.column width=10%}\n" + qr + ":::\n::: {.column}\nB\n:::\n::::\n"
    native = [m for m in [n.suggestion for n in build(doc).nudges if n.code == "Q103"]]
    body = [m for m in [n.suggestion for n in build(TERMINUS_12 + doc).nudges if n.code == "Q103"]]
    need = int(native[0].split("needs ")[1].split()[0])
    assert f"needs {need * 2} letters" in body[0]  # Terminus 12px: two letters to a printer column


def test_a_letter_count_in_a_message_is_never_zero():
    res = build('---\nfonts: {body: "Atkinson Hyperlegible"}\nsize: 40px\n---\n\n' + ":::: {.columns}\n"
                + "".join(f"::: {{.column}}\n{k}\n:::\n" for k in range(40)) + "::::\n")  # fmt: skip
    assert not [m for n in res.nudges for m in (n.message,) if " 0 letters" in m]
