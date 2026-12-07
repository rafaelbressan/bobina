"""Text up a margin and grey text: text turned 90 or 270 in a column is laid out along the column's height (the
content beside it), and .shade on a paragraph, a ```text block or a span prints the text grey (a chessboard of
2-dot squares, tested on paper 07/12: no P301; below 20px: F207). docs/guides/grey-text.md, docs/guides/layout-columns.md."""

from PIL import ImageOps

from bobina import imaging, view
from bobina.engine import build
from bobina.rows import BitmapRow, TextRow

CW = 12
MARGIN = "Exija o documento fiscal de nº indicado"
SLIP = "\n\n".join(f"Line {n} of the slip" for n in range(1, 14))  # 13 lines: 500 dots, the text 468


def codes(res) -> list[str]:
    return [n.code for n in res.nudges]


def said(res, code: str) -> list[str]:
    return [n.message for n in res.nudges if n.code == code]


def margin(text: str, width: str = "", body: str = SLIP, fence: bool = True, attrs: str = "rotate=270") -> str:
    turned = f"```text {{{attrs}}}\n{text}\n```" if fence else f"{text} {{{attrs}}}"
    return (f":::: {{.columns valign=top gap=1ch}}\n::: {{.column {width}}}\n{turned}\n:::\n"
            f"::: {{.column}}\n{body}\n:::\n::::\n")  # fmt: skip


def columns_row(res) -> BitmapRow:
    (row,) = [r for r in res.rows if isinstance(r, BitmapRow) and r.kind == "columns"]
    return row


def ink(im, box=None):
    g = im.convert("L")
    return ImageOps.invert(g.crop(box) if box else g).getbbox()


def column_box(row: BitmapRow, k: int, height: int | None = None) -> tuple:
    c = row.columns.columns[k]
    return c.left * CW, 0, c.left * CW + c.inner, height or row.image.height


def text_rows(res) -> list[TextRow]:
    return [r for r in res.rows if isinstance(r, TextRow)]


def dark(im) -> int:
    return sum(im.convert("L").histogram()[:128])


# --- text turned along a column ----------------------------------------------------------------------------------


def test_the_margin_text_of_a_card_slip_runs_whole_up_the_side_of_the_slip():
    res = build(margin(MARGIN, "width=3ch"))
    assert not {"L103", "L104", "M101"} & set(codes(res))  # wrapped at 3 letters and cropped to 36 dots, before
    row = columns_row(res)
    turned, slip = (ink(row.image, column_box(row, k)) for k in (0, 1))
    assert turned[3] - turned[1] > 300  # one line along the column: all 39 letters (468 dots wide unturned)
    assert turned[3] - turned[1] <= slip[3] - slip[1]  # never longer than the slip beside it
    assert turned[2] - turned[0] <= 3 * CW  # one line of the printer font: in its 3 letters


def test_rotate_270_reads_bottom_to_top_from_the_foot_of_the_content_beside_it():
    res = build(margin("Exija", attrs="rotate=270"))
    row = columns_row(res)
    turned, slip = (ink(row.image, column_box(row, k)) for k in (0, 1))
    assert abs(turned[3] - slip[3]) <= 2  # its first letter at the foot: read upwards, like the slip's margin
    assert turned[1] > slip[1] + 100  # a short text stays at its start, not stretched or centred


def test_rotate_90_reads_top_to_bottom_from_the_top():
    res = build(margin("Exija", attrs="rotate=90"))
    row = columns_row(res)
    turned, slip = (ink(row.image, column_box(row, k)) for k in (0, 1))
    assert abs(turned[1] - slip[1]) <= 2 and turned[3] < slip[3] - 100


def test_centred_turned_text_is_centred_along_the_column():
    res = build(margin("Exija", attrs="rotate=270 .center", fence=False))
    row = columns_row(res)
    turned, slip = (ink(row.image, column_box(row, k)) for k in (0, 1))
    assert abs((turned[1] + turned[3]) - (slip[1] + slip[3])) <= 12


def test_text_longer_than_the_column_wraps_into_more_turned_lines_and_the_auto_column_grows():
    short = "\n\n".join(SLIP.split("\n\n")[:5])  # five lines: 150 dots
    res = build(margin(MARGIN, body=short, fence=False))
    assert not {"L101", "L103", "L104"} & set(codes(res))  # every word whole on its turned line, nothing cropped
    row = columns_row(res)
    turned, slip = (ink(row.image, column_box(row, k)) for k in (0, 1))
    assert turned[3] - turned[1] <= slip[3] - slip[1]
    lines = (turned[2] - turned[0]) // 24
    assert lines >= 3 and row.columns.columns[0].inner >= turned[2] - turned[0]  # the column holds every line


def test_a_fixed_width_too_narrow_for_the_wrapped_lines_is_said_not_silently_cut():
    short = "Line one\n\nLine two"
    res = build(margin(MARGIN, "width=2ch", body=short))
    (msg,) = said(res, "L104")
    assert msg.startswith("turned text is ") and msg.endswith("dots wide, its column 24: cropped")


def test_a_paragraph_turned_in_a_column_is_laid_out_along_it_too():
    res = build(margin(MARGIN, "width=3ch", fence=False))
    assert not {"L101", "L104"} & set(codes(res))
    row = columns_row(res)
    turned = ink(row.image, column_box(row, 0))
    assert turned[3] - turned[1] > 300 and turned[2] - turned[0] <= 3 * CW


def test_turned_columns_alone_run_as_long_as_the_paper_is_wide():
    res = build(":::: {.columns}\n::: {.column}\n```text {rotate=270}\n" + MARGIN + "\n```\n:::\n::::\n")
    assert "L104" not in codes(res) and "L103" not in codes(res)
    row = columns_row(res)
    box = ink(row.image)
    assert 300 < box[3] - box[1] <= 384  # its lines as long as the paper is wide, turned


def test_a_column_holding_more_than_turned_text_keeps_turning_each_block_as_before():
    doc = (":::: {.columns}\n::: {.column width=3ch}\nTop\n\n```text {rotate=270}\nabcdef\n```\n:::\n"
           "::: {.column}\n" + SLIP + "\n:::\n::::\n")  # fmt: skip
    res = build(doc)
    assert "L103" in codes(res)  # laid out at the column's width, then turned: as before


def test_turned_text_outside_columns_is_unchanged():
    res = build("```text {rotate=270}\n" + MARGIN + "\n```\n")
    (row,) = [r for r in res.rows if isinstance(r, BitmapRow)]
    box = ink(row.image)
    assert box[2] - box[0] <= 4 * 24 and box[3] - box[1] > 300  # wrapped at the paper, turned, as always


# --- grey text -------------------------------------------------------------------------------------------------


def test_shade_on_a_paragraph_prints_its_letters_grey_about_half_their_dots():
    plain, grey = build("Exija o documento\n"), build("Exija o documento {.shade}\n")
    assert "M101" not in codes(grey)
    (p,), (g,) = (text_rows(r) for r in (plain, grey))
    assert isinstance(p, TextRow) and p.native and isinstance(g, TextRow) and not g.native and g.reason == "grey"
    a, b = preview_of(plain), preview_of(grey)
    assert 0.3 * dark(a) < dark(b) < 0.7 * dark(a)


def test_a_grey_span_greys_only_its_words():
    res = build("Black [grey]{.shade} black\n")
    (row,) = text_rows(res)
    assert [c.shade for c in row.cells if c.ch.strip()] == [False] * 5 + [True] * 4 + [False] * 5
    assert row.reason == "grey" and "P301" not in codes(res)


def test_shade_on_a_text_block_and_in_a_raster_font():
    for doc in ("```text {.shade}\nExija\n```\n", 'Exija {font="Atkinson Hyperlegible" size=24px .shade}\n'):
        plain = build(doc.replace(".shade", ""))
        res = build(doc)
        assert "M101" not in codes(res) and "P301" not in codes(res), doc
        a = preview_of(plain)
        b = preview_of(res)
        assert 0.3 * dark(a) < dark(b) < 0.7 * dark(a), doc


def preview_of(res):
    from bobina import preview

    return preview.render(res.rows, res.profile)


def test_grey_text_below_20px_is_said_to_fade():
    res = build('small {font="Atkinson Hyperlegible" size=14px .shade}\n')
    assert said(res, "F207") == ["grey text at 14px may fade on paper: half its dots are left out"]
    res = build('faint {font="Atkinson Hyperlegible" size=16px .shade}\n')  # paper, 07/12: 16px faint
    assert said(res, "F207") == ["grey text at 16px may fade on paper: half its dots are left out"]
    assert "F207" not in codes(build('big {font="Atkinson Hyperlegible" size=20px .shade}\n'))
    assert "F207" not in codes(build("printer font {.shade}\n"))  # 24 dots tall


def test_grey_text_is_tested_on_paper_and_plain_text_says_nothing():
    assert "P301" not in codes(build("a [b]{.shade}\n"))
    assert "P301" not in codes(build("a b\n"))


def test_grey_text_marked_untested_again_says_p301(monkeypatch):
    from bobina import features

    monkeypatch.setitem(features.FEATURES["grey-text"], "tested_on_paper", False)
    title = features.FEATURES["grey-text"]["title"]
    for doc in (
        "a [b]{.shade}\n",
        "```text {.shade}\nExija\n```\n",
        'Exija {font="Atkinson Hyperlegible" size=24px .shade}\n',
        margin(MARGIN, "width=3ch", attrs="rotate=270 .shade"),
        '| a | b |\n|---|---|\n| [grey]{.shade} | 2 |\n{font="Atkinson Hyperlegible" size=12px}\n',
    ):
        assert any(title in m for m in said(build(doc), "P301")), doc
    assert "P301" not in codes(build("a b\n"))


def test_shade_where_it_greys_nothing_is_said():
    res = build("```qr {.shade}\nhttps://exemplo.com\n```\n")
    assert said(res, "M101") == ["'.shade' does nothing here: it greys text, a box's inside and table cells"]


def test_grey_scaled_text_keeps_two_dot_squares():
    res = build("# Grey {.shade}\n")
    im = preview_of(res).convert("L")
    w, h = im.size
    px = im.load()
    runs = []  # lengths of runs of black along each row of the ink
    for y in range(h):
        n = 0
        for x in range(w):
            if px[x, y] < 128:
                n += 1
            elif n:
                runs.append(n)
                n = 0
    assert runs and max(runs) <= imaging.GREY_DOT


def test_the_terminal_view_shows_grey_words_dim():
    res = build("Black [grey]{.shade}\n")
    colour = "\n".join(view.lines(res.rows, res.profile, color=True))
    assert "\x1b[2mg" in colour and "\x1b[2mB" not in colour


def test_grey_turned_margin_text_beside_a_slip():
    res = build(margin(MARGIN, "width=3ch", attrs="rotate=270 .shade"))
    assert not {"L103", "L104", "M101", "P301"} & set(codes(res))
    row = columns_row(res)
    turned = ink(row.image, column_box(row, 0))
    assert turned[3] - turned[1] > 300


def test_short_turned_columns_alone_are_only_as_long_as_their_text():
    res = build(":::: {.columns}\n::: {.column}\nHi {rotate=270}\n:::\n::: {.column}\nYo {rotate=270}\n:::\n::::\n")
    assert columns_row(res).image.height < 60  # not the paper's width of blank roll


def test_rotate_90_too_wide_for_its_column_keeps_its_first_lines():
    def turned(width: str) -> BitmapRow:
        res = build(margin("AAAA AAAA BBBB BBBB CCCC CCCC", width, body="\n\n".join("x" * 6), fence=False,
                           attrs="rotate=90"))  # fmt: skip
        (r,) = [r for r in columns_row(res).columns.columns[0].rows if isinstance(r, BitmapRow)]
        return r, res

    cropped, res = turned("width=3ch")
    whole, _ = turned("")
    assert "L104" in codes(res) and whole.image.width > cropped.image.width == 36
    right = whole.image.crop((whole.image.width - 36, 0, whole.image.width, whole.image.height))
    assert right.tobytes() == cropped.image.tobytes()  # turned clockwise: the first line is on the right


def test_grey_words_in_a_table_cell_are_said_too():
    res = build('| a | b |\n|---|---|\n| [grey]{.shade} | 2 |\n{font="Atkinson Hyperlegible" size=12px}\n')
    assert "P301" not in codes(res) and "F207" in codes(res)


def test_a_grey_line_still_says_a_letter_the_printer_lacks():
    assert "F301" in codes(build("Price [☃ ł]{.shade}\n"))
