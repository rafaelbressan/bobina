"""```text keeps its lines as they are and takes font=, size=, .center/.right (the block placed whole) and indent=;
a non-breaking space at the start of a paragraph's line is kept (a card slip's own indents)."""

from PIL import ImageOps

from bobina import rasterfont, view
from bobina.engine import build
from bobina.rows import BitmapRow, TextRow

SLIP = "                        REDE\nVISA CREDITO A VISTA\n  VALOR APROVADO: R$ 40,82\n"  # 38 columns: REDE at 25


def fence(info: str, body: str = SLIP) -> str:
    return f"```text {info}\n{body}```\n"


def said(res, code: str) -> list[str]:
    return [n.message for n in res.nudges if n.code == code]


def bitmaps(res) -> list[BitmapRow]:
    return [r for r in res.rows if isinstance(r, BitmapRow)]


def ink(im, box=None):
    g = im.convert("L")
    return ImageOps.invert(g.crop(box) if box else g).getbbox()


def letter(fam: str, px: int) -> int:
    return rasterfont.Tok("0", rasterfont.resolve(fam).path, px).width()


def test_font_and_size_draw_the_lines_in_that_font_whole():
    res = build(fence("{font=Terminus size=12px}"))
    assert not said(res, "L103") and not said(res, "M101")  # 38 letters of 6 dots fit the 64 there are
    (row,) = bitmaps(res)
    shown = ["".join(c.ch for c in tr.cells).rstrip() for tr in row.text_rows]
    assert shown == SLIP.rstrip("\n").split("\n")  # every space kept, the leading ones too


def test_the_spaces_before_a_line_move_it_on_paper():
    res = build(fence("{font=Terminus size=12px}"))
    (row,) = bitmaps(res)
    six = letter("Terminus", 12)
    first, second = row.image.crop((0, 0, 384, 15)), row.image.crop((0, 15, 384, 30))
    assert ink(first)[0] - ink(second)[0] == 24 * six  # REDE 24 letters in from VISA


def test_center_places_the_block_whole_its_lines_keeping_their_places():
    left = bitmaps(build(fence("{font=Terminus size=12px}")))[0]
    mid = bitmaps(build(fence("{font=Terminus size=12px .center}")))[0]
    shift = ink(mid.image)[0] - ink(left.image)[0]
    widest = max(rasterfont.Tok(t, rasterfont.resolve("Terminus").path, 12).width() for t in SLIP.split("\n"))
    assert shift == (384 - widest) // 2  # the widest line centred, the others moved as much
    assert ImageOps.invert(mid.image.convert("L")).crop((shift, 0, 384, mid.image.height)).getbbox()


def test_right_puts_the_widest_line_at_the_edge():
    row = bitmaps(build(fence("{font=Terminus size=12px .right}")))[0]
    assert 384 - ink(row.image)[2] < letter("Terminus", 12)


def test_indent_moves_the_block_by_letters_of_its_font():
    left = bitmaps(build(fence("{font=Terminus size=12px}")))[0]
    moved = bitmaps(build(fence("{font=Terminus size=12px indent=3}")))[0]
    assert ink(moved.image)[0] - ink(left.image)[0] == 3 * letter("Terminus", 12)


def test_size_alone_is_terminus_at_that_size():
    res = build(fence("{size=12px}"))
    (row,) = bitmaps(res)
    assert not said(res, "L103") and len(row.text_rows) == 3


def test_a_multiplier_alone_is_the_printer_font_at_that_size():
    res = build(fence("{size=2x}", "TOTAL 40,82\n"))
    (row,) = [r for r in res.rows if isinstance(r, TextRow)]
    assert row.scale == (2, 2) and row.native


def test_the_printer_font_centres_the_block_too():
    res = build(fence("{.center}", "AB\nABCDEF\n"))
    a, b = [r for r in res.rows if isinstance(r, TextRow)]
    lead = (32 - 6) // 2
    assert "".join(c.ch for c in a.cells) == " " * lead + "AB"
    assert "".join(c.ch for c in b.cells) == " " * lead + "ABCDEF"


def test_the_printer_font_takes_indent_in_its_columns():
    res = build(fence("{indent=3}", "AB\n"))
    (a,) = [r for r in res.rows if isinstance(r, TextRow)]
    assert "".join(c.ch for c in a.cells) == "   AB"


def test_a_long_line_in_the_font_wraps_with_l103_in_its_letters():
    res = build(fence("{font=Terminus size=16px}", "X" * 60 + "\n"))
    (msg,) = said(res, "L103")
    assert "48 letters of Terminus 16px" in msg and not said(res, "L101")


def test_what_text_does_not_take_says_so():
    res = build(fence("{font=Terminus size=12px .bold leading=4 .invert}", "A\n"))
    (msg,) = said(res, "M101")
    assert ".bold" in msg and ".invert" in msg and "leading=" in msg and "```text" in msg


def test_a_bad_align_says_what_prints():
    res = build(fence("{align=justify}", "A\n"))
    assert any("align=justify is not a value it takes" in m for m in said(res, "M101"))


def test_text_without_attributes_is_as_before():
    res = build(fence("", "  a  b\n"))
    (a,) = [r for r in res.rows if isinstance(r, TextRow)]
    assert "".join(c.ch for c in a.cells) == "  a  b" and a.native


def test_the_view_shows_the_block_where_the_paper_has_it():
    res = build(fence("{font=Terminus size=12px .center}"))
    lines = view.lines(res.rows, res.profile)
    rede = next(ln for ln in lines if "REDE" in ln)
    visa = next(ln for ln in lines if "VISA" in ln)
    assert len(rede) == 64 and rede.index("REDE") - visa.index("VISA") == 24
    assert visa.index("VISA") == (64 - 28) // 2  # the widest line, 28 letters, in the middle of the 64


# --- non-breaking spaces at the start of a line -----------------------------------------------------------------


def test_leading_non_breaking_spaces_are_kept():
    for nb in ("&nbsp;", " ", " ", " "):
        res = build(f"{nb * 3}REDE\n")
        (row,) = [r for r in res.rows if isinstance(r, TextRow)]
        assert "".join(c.ch for c in row.cells) == "   REDE" and row.native, nb


def test_on_every_line_of_a_paragraph():
    res = build("&nbsp;&nbsp;REDE\nVISA\n&nbsp;CIELO\n")
    assert ["".join(c.ch for c in r.cells) for r in res.rows if isinstance(r, TextRow)] == ["  REDE", "VISA",
                                                                                             " CIELO"]  # fmt: skip


def test_ordinary_leading_spaces_keep_markdowns_meaning():
    res = build("   REDE\n")
    (row,) = [r for r in res.rows if isinstance(r, TextRow)]
    assert "".join(c.ch for c in row.cells) == "REDE"


def test_non_breaking_spaces_in_the_middle_stay_spaces():
    res = build("R$ 40,82\n")
    (row,) = [r for r in res.rows if isinstance(r, TextRow)]
    assert "".join(c.ch for c in row.cells) == "R$ 40,82" and row.native


def test_leading_non_breaking_spaces_in_a_raster_font():
    plain = bitmaps(build("REDE {font=Terminus size=12px}\n"))[0]
    moved = bitmaps(build("&nbsp;&nbsp;&nbsp;REDE {font=Terminus size=12px}\n"))[0]
    assert ink(moved.image)[0] - ink(plain.image)[0] == 3 * letter("Terminus", 12)


def test_a_blank_first_line_keeps_the_views_grid_and_an_indent_past_the_paper_stays_in_it():
    res = build(fence("{font=Terminus size=12px .right}", "\n   x\n") + "\nx {font=Terminus size=12px indent=999}\n")
    lines = view.lines(res.rows, res.profile)
    assert len(lines[0]) == 64 and next(ln for ln in lines if "x" in ln).rstrip().endswith("x")


# --- review fixes ------------------------------------------------------------------------------------------------


def test_a_wide_letter_on_a_line_of_one_column_goes_alone_and_never_hangs():
    for info in ("{indent=40}", "{size=4x indent=7}"):
        res = build(fence(info, "日本\n"))
        assert len([r for r in res.rows if isinstance(r, TextRow)]) == 2, info  # one letter a line, none lost


def test_another_language_says_m102_only():
    res = build("```chart {width=half}\na\n```\n")
    assert said(res, "M102") and not said(res, "M101")
