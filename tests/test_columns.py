"""Columns side by side (:::: {.columns}, docs/guides/layout-columns.md): which ::: blocks are columns, their widths,
valign=, wrap=, what they print and what the terminal views show."""

import random

import pytest
from PIL import ImageOps

from bobina import view
from bobina.engine import build
from bobina.model import Div, Fence, Paragraph
from bobina.rows import BitmapRow
from bobina.templating import Tainted

W = 384  # mtp-ii-58: 32 letters of 12 dots
CW = 12
QR = "```qr\nhttps://exemplo.com/consulta/276712\n```\n"
NFCE = (
    ":::: {.columns valign=middle}\n::: {.column width=40%}\n" + QR + ":::\n::: {.column width=60%}\n"
    "CONSUMIDOR NÃO IDENTIFICADO\nNFC-e nº 276712 · Série 4\n15/11/2026 11:33\n:::\n::::\n"
)


def codes(res) -> list[str]:
    return [n.code for n in res.nudges]


def said(res, code: str) -> list[str]:
    return [n.message for n in res.nudges if n.code == code]


def rows_of_columns(res) -> list[BitmapRow]:
    return [r for r in res.rows if isinstance(r, BitmapRow) and r.kind == "columns"]


def spans(row: BitmapRow) -> list[tuple[int, int]]:
    """Each column's (first letter, letters) on the paper."""
    return [(c.left, c.inner // CW) for c in row.columns.columns]


def ink(im, box=None):
    g = im.convert("L")
    return ImageOps.invert(g.crop(box) if box else g).getbbox()


def cols(*bodies: str, opts: str = "", each: tuple = ()) -> str:
    out = f":::: {{.columns {opts}}}\n"
    for k, body in enumerate(bodies):
        out += f"::: {{.column {each[k] if k < len(each) else ''}}}\n{body}\n:::\n"
    return out + "::::\n"


# --- which blocks are columns ------------------------------------------------------------------------------------


def test_each_block_inside_columns_is_one_column_left_to_right():
    res = build(cols("left", "middle", "right"))
    (d,) = res.doc.blocks
    assert d.attrs.has("columns") and len(d.children) == 3 and all(isinstance(c, Div) for c in d.children)
    (row,) = rows_of_columns(res)
    assert [x for x, _ in spans(row)] == [0, 11, 22]  # 10 letters each, a letter between them
    assert [c for c in codes(res) if c != "P301"] == []


def test_any_braces_open_a_column_even_empty_ones():
    res = build(":::: {.columns}\n::: {}\nA\n:::\n::: {width=40%}\nB\n:::\n::::\n")
    (d,) = res.doc.blocks
    assert len(d.children) == 2 and [c for c in codes(res) if c != "P301"] == []


def test_text_outside_a_column_becomes_a_column_of_its_own_and_is_said():
    res = build(":::: {.columns}\nstray text\n\n::: {.column}\nB\n:::\n::::\n")
    (d,) = res.doc.blocks
    first, second = d.children
    assert isinstance(first.children[0], Paragraph) and second.children[0].runs[0].text == "B"
    assert any("outside any column" in m for m in said(res, "M101"))
    assert len(rows_of_columns(res)[0].columns.columns) == 2


SHORT_HINT = (
    "to close the columns write :::: (as many colons as the opening); to open another column write ::: {.column}"
)


def short_closers(res) -> list:
    return [n for n in res.nudges if n.code == "M101" and "closes the :::: {.columns}" in n.message]


def test_a_bare_line_of_colons_after_a_column_closes_the_columns_and_says_how_to_open_one():
    src = ":::: {.columns}\n::: {width=40%}\n" + QR + ":::\n:::\nCUSTOMER\n:::\n::::\n"  # the study's mistake
    res = build(src)
    (said_once,) = short_closers(res)
    assert said_once.line == 7 and said_once.message == "this ::: closes the :::: {.columns} of line 1"
    assert said_once.suggestion == SHORT_HINT
    strays = [n for n in res.nudges if n.code == "M101" and "no ::: block open" in n.message]
    assert len(strays) == 2 and all("column" not in n.suggestion for n in strays)  # generic, no column hint
    d, text = res.doc.blocks[:2]
    assert len(d.children) == 1 and isinstance(text, Paragraph)  # one column; the text prints under it


@pytest.mark.parametrize(
    "src",
    [
        "::: {.columns}\n::: {}\nA\n:::\n::: {}\nB\n:::\n:::\n",  # three colons opened them, three close them
        ":::: {.columns}\n::: {}\nA\n:::\n::: {}\nB\n:::\n::::\n\nafter\n",
        ":::: {.columns}\n::: {}\nA\n:::\n::::::\n",  # more colons close too
    ],
)
def test_columns_closed_by_as_many_colons_or_more_are_never_said(src):
    res = build(src)
    assert [c for c in codes(res) if c != "P301"] == []


@pytest.mark.parametrize(
    "src, line",
    [
        (":::: {.columns}\n::: {}\nA\n:::\n::: {}\nB\n:::\n:::\n", 8),  # after the last column: still said
        (":::: {.columns}\n:::\nRua Exemplo\n:::\n::::\n", 2),  # before any column
        (":::: {.columns}\n::: {}\nA\n:::\n:::\n::: {.column}\nB\n:::\n::::\n", 5),  # one line too many, a column
        ("::::: {.box}\n:::: {.columns}\n::: {}\nA\n:::\n:::\nB\n:::::\n", 6),  # inside a box
    ],
)
def test_a_shorter_line_of_colons_closing_columns_is_said_once_at_that_line(src, line):
    res = build(src)
    (said_once,) = short_closers(res)
    assert said_once.line == line and said_once.suggestion == SHORT_HINT


def test_text_right_inside_columns_closed_short_is_said_twice_each_with_its_fix():
    res = build(":::: {.columns}\ntext\n:::\n")
    (short,) = short_closers(res)
    (loose,) = [n for n in res.nudges if "outside any column" in n.message]
    assert short.suggestion == SHORT_HINT and "open each column with ::: {.column}" in loose.suggestion


def test_a_box_right_inside_columns_is_a_column_drawn_as_a_box():
    res = build(':::: {.columns}\n::: {.box title="PAID" width=40%}\nok\n:::\n::: {}\nnote\n:::\n::::\n')
    (d,) = res.doc.blocks
    box_col = d.children[0]
    assert box_col.attrs.kv == {"width": "40%"} and box_col.children[0].attrs.has("box")
    assert "width" not in box_col.children[0].attrs.kv  # the box fills its column
    (row,) = rows_of_columns(res)
    assert spans(row)[0] == (0, 12)


def test_a_column_outside_columns_prints_its_blocks_and_is_said():
    res = build("::: {.column width=40%}\nA\n:::\n")
    assert any("outside :::: {.columns}" in m for m in said(res, "M101"))
    assert not rows_of_columns(res) and any("A" in ln for ln in view.lines(res.rows, res.profile))


def test_unknown_settings_on_columns_are_said():
    res = build(":::: {.columns wrap=sometimes valign=up gap=wide .box}\n::: {.column .bold}\nA\n:::\n::::\n")
    msgs = " | ".join(said(res, "M101"))
    for part in ("wrap=sometimes", "valign=up", "gap=wide", ".box does nothing on :::: {.columns}", ".bold"):
        assert part in msgs, part


# --- widths -------------------------------------------------------------------------------------------------------


def test_percent_widths_are_of_the_text_room_and_fill_it_exactly():
    (row,) = rows_of_columns(build(cols("A", "B", each=("width=40%", "width=60%"))))
    (x0, w0), (x1, w1) = spans(row)
    assert (w0, w1) == (12, 19) and w0 + 1 + w1 == 32 and x1 == 13  # 31 letters of text room: 12.4 and 18.6


def test_letters_mm_and_dots_and_auto_share_what_is_left():
    (row,) = rows_of_columns(build(cols("A", "B", "C", "D", each=("width=6ch", "width=10mm", "width=48", ""))))
    widths = [w for _, w in spans(row)]
    assert widths[:3] == [6, 6, 4] and sum(widths) + 3 == 32  # 10 mm = 80 dots: 6 letters; 48 dots: 4


def test_gap_sets_the_letters_between_columns():
    for gap, second in (("gap=0", 16), ("gap=3ch", 18), ("gap=2", 16)):  # 2 dots: no whole letter
        (row,) = rows_of_columns(build(cols("A", "B", opts=gap)))
        assert spans(row)[1][0] == second, gap


def test_widths_asking_for_more_than_the_paper_are_narrowed_and_said():
    res = build(cols("A", "B", each=("width=20ch", "width=20ch")))
    (row,) = rows_of_columns(res)
    assert sum(w for _, w in spans(row)) + 1 <= 32
    assert any("ask for 41 of the 32 letters" in m for m in said(res, "L118")) and "M101" not in codes(res)


def test_widths_in_capitals_are_said():
    res = build(cols("A", "B", each=("width=40PCT",)))
    assert any("lowercase" in m for m in said(res, "M101"))


def test_never_wider_than_the_paper_whatever_the_columns():
    rnd = random.Random(643)
    widths = ["", "width=40%", "width=60%", "width=12ch", "width=30mm", "width=200", "width=half", "width=1ch"]
    bodies = ["word", "a longer line of words to wrap", QR.strip(), "# Big", "- a\n- b", "Supercalifragilistic"]
    for _ in range(25):
        n = rnd.randint(1, 6)
        opts = " ".join([rnd.choice(["", "wrap=wrap", "wrap=wrap-reverse"]), rnd.choice(["", "gap=0", "gap=2ch"])])
        src = cols(*(rnd.choice(bodies) for _ in range(n)), opts=opts, each=tuple(rnd.choice(widths) for _ in range(n)))
        res = build(src)
        for r in rows_of_columns(res):
            assert r.image.width == W
            right = [x + w for x, w in spans(r)]
            assert all(w >= 1 for _, w in spans(r)) and max(right) <= 32, src
            assert [x for x, _ in spans(r)] == sorted(x for x, _ in spans(r))  # side by side, never on each other


# --- valign ---------------------------------------------------------------------------------------------------------


def _tops(src: str) -> list[int]:
    (row,) = rows_of_columns(build(src))
    out = []
    for c in row.columns.columns:
        x0 = c.left * CW
        out.append(ink(row.image, (x0, 0, x0 + c.inner, row.image.height))[1])
    return out


def test_valign_top_is_the_default_and_middle_and_bottom_move_the_shorter_column():
    tall = "one\ntwo\nthree\nfour\nfive"
    top = _tops(cols(tall, "short"))
    middle = _tops(cols(tall, "short", opts="valign=middle"))
    bottom = _tops(cols(tall, "short", opts="valign=bottom"))
    assert top[0] == top[1] and top[0] < middle[1] < bottom[1] and middle[0] == top[0]


def test_valign_center_is_middle_without_a_word():
    res = build(cols("a\nb\nc", "x", opts="valign=center"))
    assert _tops(cols("a\nb\nc", "x", opts="valign=center")) == _tops(cols("a\nb\nc", "x", opts="valign=middle"))
    assert [c for c in codes(res) if c != "P301"] == []


def test_a_columns_valign_wins_over_the_columns():
    tops = _tops(cols("a\nb\nc\nd", "x", "y", opts="valign=bottom", each=("", "valign=top", "")))
    assert tops[1] == tops[0] < tops[2]


# --- wrap -----------------------------------------------------------------------------------------------------------

HEADER = cols("Rua Exemplo, 190\nBotafogo", "Seg a Sáb 7h–22h", opts="wrap=wrap", each=("width=20ch", "width=20ch"))


def test_nowrap_squeezes_text_into_its_column():
    res = build(cols("Rua Exemplo, 190 · Botafogo · Rio de Janeiro", "Seg a Sáb 7h–22h"))
    (row,) = rows_of_columns(res)
    assert len(row.columns.columns) == 2 and "L110" not in codes(res)


def test_nowrap_shrinks_a_qr_and_says_when_it_may_not_scan():
    res = build(cols(QR.strip(), "text", each=("width=6ch",)))
    (row,) = rows_of_columns(res)
    assert any("may not scan" in m for m in said(res, "Q101"))
    qr_ink = ink(row.image, (0, 0, 6 * CW, row.image.height))
    assert qr_ink and qr_ink[2] <= 6 * CW  # never past its column


def test_wrap_moves_a_column_whose_widths_do_not_fit_to_a_new_row_under():
    res = build(HEADER)
    first, second = rows_of_columns(res)
    assert len(first.columns.columns) == len(second.columns.columns) == 1
    assert "Seg" in "".join(view.lines([second], res.profile))
    (note,) = said(res, "L110")
    assert "column 2 does not fit beside column 1" in note and "41 of the 32 letters" in note and "under" in note


def test_wrap_reverse_puts_the_new_row_above():
    res = build(HEADER.replace("wrap=wrap", "wrap=wrap-reverse"))
    first, second = rows_of_columns(res)
    assert "Seg" in "".join(view.lines([first], res.profile)) and "above" in said(res, "L110")[0]


def test_wrap_keeps_columns_side_by_side_on_wider_paper():
    res = build("---\nprofile: epson-tm-t20ii\n---\n" + HEADER)
    (row,) = rows_of_columns(res)
    assert len(row.columns.columns) == 2 and "L110" not in codes(res)


def test_wrap_moves_a_column_whose_longest_word_does_not_fit():
    res = build(cols("short", "Pneumoultramicroscopico", opts="wrap=wrap", each=("width=60%",)))
    assert len(rows_of_columns(res)) == 2 and "content does not fit" in said(res, "L110")[0]
    assert "L101" not in codes(res)  # on its own row the word fits: nothing cut


def test_wrap_moves_a_qr_that_would_go_below_the_module_that_scans():
    res = build(cols("text", QR.strip(), opts="wrap=wrap", each=("width=80%",)))
    assert len(rows_of_columns(res)) == 2 and "Q101" not in codes(res)


def test_wrap_leaves_columns_that_fit_alone():
    res = build(cols("a", "b", "c", opts="wrap=wrap"))
    assert len(rows_of_columns(res)) == 1 and "L110" not in codes(res)


# --- what they hold -------------------------------------------------------------------------------------------------


def test_the_nfce_footer_a_qr_beside_three_lines_in_the_middle():
    res = build(NFCE)
    (row,) = rows_of_columns(res)
    assert spans(row) == [(0, 12), (13, 19)] and [c for c in codes(res) if c != "P301"] == []
    qr = ink(row.image, (0, 0, 12 * CW, row.image.height))
    text = ink(row.image, (13 * CW, 0, W, row.image.height))
    assert abs((qr[1] + qr[3]) / 2 - (text[1] + text[3]) / 2) <= 2  # their middles meet
    assert "P301" not in codes(res)  # tested on paper 18/11: as the preview, the QR scanned (docs/TESTED.md)


def test_a_box_inside_a_column():
    res = build(cols("Text beside a box, long enough to wrap.", '::: {.box title="PAID"}\nR$ 9\n:::'))
    (row,) = rows_of_columns(res)
    lines = view.lines(res.rows, res.profile)
    assert any("┌" in ln and "PAID" in ln and ln.index("┌") > 15 for ln in lines)
    assert spans(row) == [(0, 16), (17, 15)]


def test_columns_inside_columns():
    inner = ":::: {.columns gap=0}\n::: {}\nx\n:::\n::: {}\ny\n:::\n::::"
    res = build(":::::: {.columns}\n::: {}\nleft\n:::\n::::: {.column}\n" + inner + "\n:::::\n::::::\n")
    (row,) = rows_of_columns(res)
    inside = row.columns.columns[1].rows
    assert any(isinstance(r, BitmapRow) and r.kind == "columns" for r in inside)
    assert [c for c in codes(res) if c != "P301"] == []


def test_a_raw_block_in_a_column_is_sent_after_the_columns():
    res = build(cols("```raw\n1b 40\n```", "x"))
    assert any("cannot go inside a column" in m for m in said(res, "M101"))


def test_columns_in_a_quote_keep_its_bar():
    res = build("> " + cols("left", "right").replace("\n", "\n> "))
    (row,) = rows_of_columns(res)
    assert row.columns.columns[0].left == 2
    assert any(ln.startswith("│") and "left" in ln and "right" in ln for ln in view.lines(res.rows, res.profile))


# --- the terminal view -------------------------------------------------------------------------------------------


def test_the_view_draws_the_columns_side_by_side_at_their_paper_columns():
    res = build(cols("left", "right", each=("width=40%",)))
    lines = view.lines(res.rows, res.profile)
    ln = next(ln for ln in lines if "left" in ln)
    assert ln.index("left") == 0 and ln.index("right") == 13 and len(ln) == 32


def test_the_view_widens_for_a_column_in_a_smaller_font_rather_than_cut():
    table = "| a | b | c |\n|---|---|---|\n| 1234567 | 2345678 | 3456789 |\n{font=Terminus size=16px}"
    res = build(cols(table, "x", each=("width=60%",)))
    frame = view.width(res.rows, res.profile)
    lines = view.lines(res.rows, res.profile, frame=frame)
    assert all(len(ln) == frame for ln in lines) and any("3456789" in ln for ln in lines)


def test_the_view_of_the_nfce_footer():
    res = build(NFCE)
    lines = view.lines(res.rows, res.profile)
    text = [ln for ln in lines if "CONSUMIDOR" in ln or "15/11/2026" in ln]
    assert len(text) == 2 and all(len(ln) == 32 for ln in text)
    assert [ln.find("CONSUMIDOR") for ln in text][0] == 13 and text[1].find("15/11/2026") == 13
    assert all(any(0x2800 < ord(ch) <= 0x28FF for ch in ln[:12]) for ln in text)  # the QR beside them, in braille


# --- data ---------------------------------------------------------------------------------------------------------


def test_colons_from_data_never_open_or_close_columns():
    src = ":::: {.columns}\n::: {.column}\n{{ d }}\n:::\n::: {.column}\nB\n:::\n::::\nend\n"
    res = build(src, fields={"d": Tainted(":::\n:::: {.columns}\n::: {.column}")})
    d, end = res.doc.blocks
    assert len(d.children) == 2 and d.closed and isinstance(end, Paragraph)
    assert "M105" not in codes(res) and any(":::" in ln for ln in view.lines(res.rows, res.profile))


def test_colons_from_data_as_markdown_never_close_the_documents_columns():
    src = ":::: {.columns}\n::: {.column}\n{{ d | markdown }}\n:::\n::: {.column}\nB\n:::\n::::\n"
    res = build(src, fields={"d": Tainted("hello\n:::\n::::\n::: {.column}\nX")})
    (d,) = res.doc.blocks
    assert len(d.children) == 2 and "M123" in codes(res)


@pytest.mark.parametrize("value", ["wrap=wrap", "{width=1ch}", ".columns"])
def test_settings_from_data_stay_text(value):
    res = build(":::: {.columns}\n::: {.column}\n{{ d }}\n:::\n::::\n", fields={"d": Tainted(value)})
    (d,) = res.doc.blocks
    (col,) = d.children
    assert isinstance(col.children[0], Paragraph) and not isinstance(col.children[0], Fence)


@pytest.mark.parametrize(
    "src",
    [
        "::: {.columns}\n::: {}\nA\n:::\n:::\nB\n:::\n",  # the columns closed by as many colons as opened them
        ":::: {.columns}\n::: {}\nA\n:::\n::::\n::::\n",  # a stray ::::
        ":::: {.columns}\n::: {}\nA\n:::\n::::\n\n# Far away\n\ntext\n\n:::\n",  # a stray ::: far from them
    ],
)
def test_a_stray_line_of_colons_gets_the_plain_hint(src):
    res = build(src)
    (stray,) = [n for n in res.nudges if n.code == "M101"]
    assert "no ::: block open" in stray.message and "column" not in stray.suggestion


def test_more_columns_than_letters_never_stand_past_the_paper():
    res = build(cols(*"abcdefghijklmnopqrst"))
    first, second = rows_of_columns(res)
    assert len(first.columns.columns) == 16 and len(second.columns.columns) == 4 and said(res, "L110")


def test_a_bare_line_of_colons_right_after_the_columns_open_says_how_to_open_a_column():
    res = build(":::: {.columns wrap=wrap}\n:::\nRua Exemplo\n:::\n::::\n")  # the study's other mistake
    (said_once,) = short_closers(res)
    assert said_once.line == 2 and said_once.suggestion == SHORT_HINT


def test_widths_too_wide_with_wrap_do_not_suggest_wrap():
    res = build(cols("A", opts="wrap=wrap", each=("width=40ch",)))
    (n,) = [n for n in res.nudges if "widths ask for" in n.message]
    assert "wrap=wrap" not in n.suggestion
    assert "wrap=wrap" in [n for n in build(cols("A", "B", each=("width=20ch", "width=20ch"))).nudges
                           if "widths ask for" in n.message][0].suggestion  # fmt: skip


def test_each_problem_page_links_its_category():
    from pathlib import Path

    page = (Path(__file__).resolve().parents[1] / "docs" / "problems" / "L110.md").read_text(encoding="utf-8")
    assert "[layout](layout.md)" in page and "[index](README.md)" in page


def test_a_column_written_as_a_box_says_nothing_about_column():
    res = build(':::: {.columns}\n::: {.column .box title="PAID" width=40%}\nok\n:::\n::: {}\nnote\n:::\n::::\n')
    (d,) = res.doc.blocks
    assert "column" not in d.children[0].children[0].attrs.classes
    assert [c for c in codes(res) if c != "P301"] == []


def test_a_fixed_column_squeezed_even_alone_does_not_move():
    res = build(cols("short", "Pneumoultramicroscopico", opts="wrap=wrap", each=("", "width=8ch")))
    assert len(rows_of_columns(res)) == 1 and "L110" not in codes(res) and "L101" in codes(res)


def test_a_qr_squeezed_with_wrap_does_not_suggest_wrap():
    hint = lambda res: next(n.suggestion for n in res.nudges if n.code == "Q101")  # noqa: E731
    wrapped = build(cols(QR.strip(), "text", opts="wrap=wrap", each=("width=6ch",)))
    assert len(rows_of_columns(wrapped)) == 1 and "wrap=wrap" not in hint(wrapped) and "a wider column" in hint(wrapped)
    assert "wrap=wrap" in hint(build(cols(QR.strip(), "text", each=("width=6ch",))))


def test_wrap_moves_a_column_whose_turned_block_would_be_cropped():
    res = build(cols("left words", "A line of text that turns {rotate=30}", opts="wrap=wrap", each=("width=70%",)))
    assert len(rows_of_columns(res)) == 2 and "L104" not in codes(res)


def test_no_room_for_columns_is_said():
    inner = "> :::: {.columns}\n> ::: {}\n> deep\n> :::\n> ::::"
    res = build(cols(inner, "right", each=("width=1ch",)))
    assert any("no room for columns here" in m for m in said(res, "L111"))


def test_the_fix_for_a_moved_column_covers_too_many_columns():
    from bobina.problem_help import explain

    fix = explain("L110")["fix"]
    assert "wrap=nowrap" in fix and "fewer columns" in fix and "gap=0" in fix


# --- rule= between columns ------------------------------------------------------------------------------------


def rule_column(im, x: int) -> int:
    """How many dots of the column of dots at x are ink."""
    g = im.convert("L")
    return sum(1 for y in range(g.height) if g.getpixel((x, y)) < 128)


def rule_span(im, x: int) -> tuple[int, int]:
    """The first and last+1 rows of dots at x that are ink."""
    g = im.convert("L")
    ys = [y for y in range(g.height) if g.getpixel((x, y)) < 128]
    return (ys[0], ys[-1] + 1) if ys else (0, 0)


LINE, GAP = 24, 6  # a line of the printer font: 24 dots from ascender to descender, 6 dots of leading after it


def test_rule_solid_draws_a_line_in_the_middle_of_each_gap_the_rows_height():
    res = build(cols("Getnet", "Via Cliente\n06/12/2026", "VISA\n****0141", opts="rule=solid"))
    (row,) = rows_of_columns(res)
    a, b, c = row.columns.columns
    for left, right in ((a, b), (b, c)):
        mid = (left.left * CW + left.inner + right.left * CW) // 2
        # solid, from the top of the first line to the foot (descender) of the last, not only the letters' ink
        assert rule_span(row.image, mid) == (0, 3 * (LINE + GAP) - GAP)
        assert rule_column(row.image, mid) == 3 * (LINE + GAP) - GAP
        assert rule_column(row.image, mid - 1) == 3 * (LINE + GAP) - GAP  # 2 dots thick
        assert rule_column(row.image, mid + 1) == 0
    assert "P301" not in codes(res) and "column-rules" in row.untested  # tested on paper (MTP-II, 07/12)


def test_a_rule_marked_untested_again_still_says_p301(monkeypatch):
    from bobina import features

    monkeypatch.setitem(features.FEATURES["column-rules"], "tested_on_paper", False)
    note = next(n for n in build(cols("A", "B", opts="rule=solid")).nudges if n.code == "P301")
    assert features.FEATURES["column-rules"]["title"] in note.message
    assert "P301" not in codes(build(cols("A", "B")))


def test_no_rule_draws_nothing_between_columns():
    (row,) = rows_of_columns(build(cols("A", "B")))
    a, b = row.columns.columns
    assert rule_column(row.image, (a.left * CW + a.inner + b.left * CW) // 2) == 0


def rule_dots(im, x: int) -> int:
    """How many separate strokes (dots, dashes) the column of dots at x has."""
    g = im.convert("L")
    inked = [g.getpixel((x, y)) < 128 for y in range(g.height)]
    return sum(1 for y, on in enumerate(inked) if on and (y == 0 or not inked[y - 1]))


@pytest.mark.parametrize("style, last", [("solid", 0), ("dashed", 4), ("dotted", 6)])
def test_a_rule_beside_one_line_is_as_tall_as_the_line_not_its_ink(style, last):
    """A dotted rule as tall as the ink of "dotted, 3 dots" was two dots and read as ":" on paper (MTP-II, 07/12).
    `last`: the white a dash or dot pattern may leave at an end of the line."""
    for text in ("dotted, 3 dots", "B", "a", "-"):
        (row,) = rows_of_columns(build(cols(text, "B", opts=f"rule={style} thickness=3")))
        a, b = row.columns.columns
        top, foot = rule_span(row.image, (a.left * CW + a.inner + b.left * CW) // 2)
        assert top <= last and LINE - last <= foot <= LINE and foot - top >= LINE - last, (style, text)
    for t, least in ((3, 3), (2, 4)):  # dots every 9 dots (thickness 3), every 6 (2)
        (row,) = rows_of_columns(build(cols("dotted, 3 dots", "B", opts=f"rule=dotted thickness={t}")))
        a, b = row.columns.columns
        assert rule_dots(row.image, (a.left * CW + a.inner + b.left * CW) // 2) >= least


def test_a_rule_beside_a_picture_is_as_tall_as_the_picture():
    (row,) = rows_of_columns(build(cols(QR, "B", opts="rule=solid")))
    a, b = row.columns.columns
    top, foot = rule_span(row.image, (a.left * CW + a.inner + b.left * CW) // 2)
    assert foot - top >= ink(row.image)[3] - ink(row.image)[1]


def test_dashed_and_dotted_rules_are_broken_lines_and_thickness_widens_them():
    for style in ("dashed", "dotted"):
        (row,) = rows_of_columns(build(cols("A\nA\nA", "B", opts=f"rule={style} thickness=3")))
        a, b = row.columns.columns
        mid = (a.left * CW + a.inner + b.left * CW) // 2
        assert 0 < rule_column(row.image, mid) < row.image.height, style
        assert rule_column(row.image, mid - 1) and rule_column(row.image, mid + 1), style  # 3 dots wide


def test_each_row_of_wrapped_columns_gets_its_own_rule():
    res = build(cols("A", "B", "C" * 30, opts="rule=solid wrap=wrap"))
    first, second = rows_of_columns(res)
    a, b = first.columns.columns
    assert rule_column(first.image, (a.left * CW + a.inner + b.left * CW) // 2) == LINE
    assert len(second.columns.columns) == 1 and "column-rules" not in second.untested  # alone: no gap, no line


def test_turned_columns_get_a_line_across_the_paper():
    res = build(cols("A", "B", opts="rule=solid orientation=vertical length=40mm"))
    (row,) = rows_of_columns(res)
    widths = [sum(1 for x in range(row.image.width) if row.image.convert("L").getpixel((x, y)) < 128)
              for y in range(row.image.height)]  # fmt: skip
    assert max(widths) == W  # a row of dots across the whole paper


def test_the_view_draws_the_rule_in_each_gap():
    res = build(cols("A", "B\nC", opts="rule=solid"))
    lines = view.lines(res.rows, res.profile)
    assert [ln[16] for ln in lines if ln.strip() and "⟶" not in ln] == ["│", "│"]


@pytest.mark.parametrize(
    "opts, word",
    [
        (".divided", ".divided is not a class columns take: no line between them"),
        ("rule=thick", "rule=thick is not a value it takes: no line between the columns"),
        ("thickness=3", "thickness= does nothing without rule=: no line between the columns"),
    ],
)
def test_a_rule_that_cannot_be_drawn_says_so_and_draws_none(opts, word):
    res = build(cols("A", "B", opts=opts))
    assert word in said(res, "M101") and len(said(res, "M101")) == 1
    (row,) = rows_of_columns(res)
    a, b = row.columns.columns
    assert rule_column(row.image, (a.left * CW + a.inner + b.left * CW) // 2) == 0


def test_a_thin_rule_prints_broken():
    res = build(cols("A", "B", opts="rule=solid thickness=1"))
    assert [m for m in said(res, "B101") if "column rule thickness 1" in m]


def test_divided_on_a_box_does_nothing():
    res = build("::: {.box .divided}\nA\n:::\n")
    assert any(".divided does nothing on a box" in m for m in said(res, "M101"))


def test_the_rule_paper_strip_builds_with_no_note():
    from pathlib import Path

    strip = Path(__file__).resolve().parents[1] / "docs" / "printers" / "strips" / "column-rules.bob.md"
    res = build(strip.read_text(encoding="utf-8"))
    assert codes(res) == [] and len(rows_of_columns(res)) == 4  # column rules tested on paper (MTP-II, 07/12)


def test_a_rule_with_no_gap_is_not_drawn_over_the_letters():
    res = build(cols("A" * 16, "B" * 16, opts="rule=solid gap=0"))
    assert any("no gap between the columns, so no line" in m for m in said(res, "M101"))
    (row,) = rows_of_columns(res)
    assert "column-rules" not in row.untested and row.columns.rule == ""


def test_the_default_gap_is_one_letter_of_the_body():
    doc = '---\nfonts: {body: "Atkinson Hyperlegible"}\nsize: 28px\n---\n\n'
    plain, one = build(doc + cols("A", "B")), build(doc + cols("A", "B", opts="gap=1ch"))
    assert spans(rows_of_columns(plain)[0]) == spans(rows_of_columns(one)[0])


def test_widths_and_gaps_that_do_not_fit_are_a_layout_problem_not_an_unknown_attribute():
    from bobina.nudges import CATALOG

    assert CATALOG["L118"][0] == "warning"
    for src in (cols("A", "B", each=("width=20ch", "width=20ch")), cols("A", "B", opts="orientation=vertical length=400mm"),
                "::: {.box width=100mm}\nx\n:::\n", "::: {.box width=2ch}\nx\n:::\n"):  # fmt: skip
        res = build(src)
        assert "L118" in codes(res) and "M101" not in codes(res), src


def test_a_chart_or_turned_table_width_that_does_not_fit_is_said_with_the_same_layout_code():
    chart = "| d | v |\n|---|--:|\n| a | 1 |\n| b | 2 |\n{chart=bar width=100mm}\n"
    table = "| a | b |\n|---|---|\n| x | y |\n{orientation=vertical width=2mm}\n"
    assert said(build(chart), "L118") == ["width=100mm: wider than the room here, 384 dots used"]
    assert said(build(table), "L118") == ["width=2mm: too narrow for a turned table"]
