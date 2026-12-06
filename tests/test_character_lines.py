"""Lines made of characters, as receipts draw them: a long line of = or - under text is a title in Markdown (M108
says so), divider lines with {…} are each a divider, a line of four or more asterisks prints as written, and
--- {char="="} fills the line with a character in the block's font. Blank space: lines of only \\ or &nbsp;."""

from pathlib import Path

import pytest
from PIL import ImageOps

from bobina.engine import build
from bobina.model import Heading, Paragraph
from bobina.nudges import Nudges
from bobina.parser import parse
from bobina.rows import BitmapRow, TextRow


def parsed(src: str, **kw):
    n = Nudges()
    return parse(src, n, **kw), list(n)


def kinds(doc) -> list[str]:
    return [type(b).__name__ for b in doc.blocks]


def text_of(b) -> str:
    return "".join(r.text for r in b.runs)


def lines(res) -> list[str]:
    return ["".join(c.ch for c in r.cells).rstrip() for r in res.rows if isinstance(r, TextRow)]


def said(res, code: str) -> list:
    return [n for n in res.nudges if n.code == code]


# ---------------------------------------------------------------- a line of = or - under text (setext)


def test_a_long_line_of_equals_under_text_keeps_the_title_and_says_how_to_print_the_line():
    doc, notes = parsed("CUPOM: 00000\n================================\nItem\n")
    assert isinstance(doc.blocks[0], Heading) and doc.blocks[0].level == 1
    (n,) = notes
    assert n.code == "M108" and n.line == 2
    assert n.message == 'a line of "=" under "CUPOM: 00000" made it a title'
    assert n.suggestion == 'leave a blank line before it for a line of "=" (or --- {char="="})'


def test_a_long_line_of_dashes_under_text_says_so_too():
    doc, notes = parsed("TOTAL R$ 12,00\n--------------------------------\n")
    assert isinstance(doc.blocks[0], Heading) and doc.blocks[0].level == 2
    (n,) = notes
    assert n.code == "M108" and n.message == 'a line of "-" under "TOTAL R$ 12,00" made it a title'
    assert n.suggestion == 'leave a blank line before it for a drawn divider (or --- {char="-"})'


@pytest.mark.parametrize("src", ["Title\n=====\n", "Title\n===\n", "Menu\n----\n", "# Title\n", "Shop\n\n" + "=" * 32])
def test_a_title_underlined_as_long_as_it_or_shorter_and_a_blank_line_say_nothing(src):
    assert not [n for n in parsed(src)[1] if n.code == "M108"]


@pytest.mark.parametrize("src", ["Hi\n====\n", "Shopping list\n========\n", "> CUPOM\n> ==========\n"])
def test_longer_than_the_text_or_eight_or_more_says_it(src):
    assert [n.code for n in parsed(src)[1]] == ["M108"]


def test_the_lines_above_it_are_counted_in_the_title():
    doc, notes = parsed("SHOP {.center}\nCUPOM: 00000\n================================\n")
    assert isinstance(doc.blocks[0], Heading)
    (n,) = notes
    assert n.line == 3 and n.message == 'a line of "=" under "CUPOM: 00000" made a title of it and the 1 line above'


def test_with_a_blank_line_the_equals_print_as_written():
    res = build("CUPOM: 00000\n\n================================\n")
    assert lines(res) == ["CUPOM: 00000", "=" * 32] and not said(res, "M108")


# ---------------------------------------------------------------- divider lines with {…}


def test_divider_lines_one_under_the_other_are_each_a_divider():
    doc, notes = parsed("--- {.double}\n--- {.double}\n")
    assert kinds(doc) == ["Divider", "Divider"] and not notes
    assert all(b.attrs.has("double") for b in doc.blocks)
    rows = build("--- {.double}\n--- {.double}\n").rows
    assert [r.kind for r in rows if isinstance(r, BitmapRow)] == ["divider", "divider"]


def test_a_divider_line_right_under_text_and_over_text_is_a_divider():
    doc, _ = parsed("Item 1\n--- {.dashed}\nItem 2\n*** {.dotted}\n___ {.double}\n")
    assert kinds(doc) == ["Paragraph", "Divider", "Paragraph", "Divider", "Divider"]
    assert [text_of(b) for b in doc.blocks if isinstance(b, Paragraph)] == ["Item 1", "Item 2"]


def test_a_divider_line_in_a_list_a_quote_and_code_stays_where_it_is():
    doc, _ = parsed("- a\n--- {.dashed}\n\n> b\n> --- {.dotted}\n\n    --- {.double}\n")
    assert kinds(doc) == ["ListBlock", "Divider", "Quote", "Fence"]
    assert [type(b).__name__ for b in doc.blocks[2].children] == ["Paragraph", "Divider"]
    assert doc.blocks[3].content == "--- {.double}\n"


def test_braces_that_are_not_attributes_stay_text():
    doc, _ = parsed("--- {not attributes!}\n")
    assert kinds(doc) == ["Paragraph"]


# ---------------------------------------------------------------- a line of asterisks


def test_a_line_of_forty_asterisks_prints_as_written_with_m106():
    res = build("*" * 40 + "\n")
    assert "".join(lines(res)) == "*" * 40
    (n,) = said(res, "M106")
    assert n.message == "*" * 40 + " printed as asterisks, not bold" and n.line == 1
    assert n.suggestion.startswith('a line of asterisks across the paper: --- {char="*"}')


@pytest.mark.parametrize("src", ["****\n", "TOTAL\n********\n", "**** ****\n"])
def test_four_or_more_in_a_row_on_a_line_are_text(src):
    doc, notes = parsed(src)
    assert kinds(doc) == ["Paragraph"] and [n.code for n in notes] == ["M106"]


@pytest.mark.parametrize("src", ["***\n", "* * * *\n", "** ** **\n", "***** {.dashed}\n"])
def test_three_spaced_or_with_braces_stay_a_divider(src):
    doc, notes = parsed(src)
    assert kinds(doc) == ["Divider"] and not notes


def test_asterisks_with_braces_are_a_divider_only_when_the_braces_say_divider():
    doc, notes = parsed("**** {.center}\n")
    assert kinds(doc) == ["Paragraph"] and doc.blocks[0].attrs.has("center")
    assert text_of(doc.blocks[0]) == "****" and [n.code for n in notes] == ["M106"]
    for src in ("***** {.dashed}\n", "**** {thickness=3}\n", '**** {char="*"}\n'):
        assert kinds(parsed(src)[0]) == ["Divider"], src


def test_a_star_then_a_run_is_still_a_divider_not_a_list():
    assert kinds(parsed("* ****\n")[0]) == ["Divider"]


def test_m108_quotes_the_title_without_its_list_marker():
    (n,) = parsed("1. x\n   --------\n")[1]
    assert n.message == 'a line of "-" under "x" made it a title'


def test_a_thickness_that_is_not_a_number_says_so():
    (n,) = said(build("--- {thickness=x}\n"), "M101")
    assert n.message == "thickness=x is not a value it takes: 2 dots, the default"


def test_with_literal_asterisks_off_a_line_of_them_is_a_divider():
    doc, notes = parsed("*" * 40 + "\n", literal_asterisks=False)
    assert kinds(doc) == ["Divider"] and not notes


@pytest.mark.parametrize("src", ["\\" + "*" * 32, "x \\*****y", "\\****TOTAL"])
def test_escaped_asterisks_print_all_of_them_and_say_nothing(src):
    doc, notes = parsed(src + "\n")
    assert "*" * (src.count("*")) in text_of(doc.blocks[0]) and not notes


def test_m106_quotes_the_whole_run():
    (n,) = parsed("x *****y\n")[1]
    assert n.message == "***** printed as asterisks, not bold"


# ---------------------------------------------------------------- --- {char="="}


@pytest.mark.parametrize("profile, n", [(None, 32), ("epson-tm-t20iii", 48)])
@pytest.mark.parametrize("ch", ["=", "-", "*", "#"])
def test_char_fills_the_line_in_the_printer_font(profile, n, ch):
    res = build(f'Total\n\n--- {{char="{ch}"}}\n', profile_name=profile)
    assert lines(res) == ["Total", ch * n]
    assert all(r.native for r in res.rows if isinstance(r, TextRow)) and not [x for x in res.nudges if x.code != "P301"]


def test_char_unquoted_and_at_2x():
    assert lines(build("--- {char==}\n"))[0] == "=" * 32
    res = build('--- {char="=" size=2x}\n')
    (row,) = [r for r in res.rows if isinstance(r, TextRow)]
    assert row.scale == (2, 2) and "".join(c.ch for c in row.cells) == "=" * 16


def ink_width(res) -> tuple[int, int]:
    (row,) = [r for r in res.rows if isinstance(r, BitmapRow)]
    box = ImageOps.invert(row.image.convert("L")).getbbox()
    return box[2] - box[0], row.image.width


@pytest.mark.parametrize("profile", [None, "epson-tm-t20iii"])
@pytest.mark.parametrize(
    "src",
    [
        '--- {char="=" font=Terminus size=16px}\n',
        '---\nfonts: {body: Atkinson Hyperlegible}\n---\n--- {char="="}\n',
        '---\nfonts: {body: IBM Plex Mono}\nsize: 16px\n---\n--- {char="-"}\n',
    ],
)
def test_char_fills_the_line_in_a_raster_font(profile, src):
    res = build(src, profile_name=profile)
    ink, width = ink_width(res)
    assert width - 16 <= ink <= width and not said(res, "L101")  # one more would not fit


def test_char_fills_a_box_and_a_quote():
    res = build('::: {.box}\n--- {char="="}\n:::\n')
    (row,) = [r for r in res.rows if isinstance(r, BitmapRow)]
    assert ["".join(c.ch for c in r.cells) for r in row.box.rows] == ["=" * 30]
    quoted = lines(build('> --- {char="="}\n'))
    assert quoted == ["│ " + "=" * 30]


def test_char_from_a_value():
    res = build('--- {char="{{ c }}"}\n', fields={"c": "="})
    assert lines(res) == ["=" * 32] and not said(res, "M101")


def test_char_any_unicode():
    assert lines(build('--- {char="·"}\n')) == ["·" * 32]
    res = build('--- {char="─"}\n')
    assert not said(res, "M101")


@pytest.mark.parametrize(
    "given, then",
    [("-=", '"-" repeated'), ("==", '"=" repeated'), (" ", "a drawn line"), ("", "a drawn line")],
)
def test_char_takes_one_character(given, then):
    res = build(f'--- {{char="{given}"}}\n')
    (n,) = said(res, "M101")
    assert n.message == f'char="{given}" is not a value it takes: {then}'


@pytest.mark.parametrize("given", ["é", "❤️", "👍🏽"])
def test_a_character_with_its_accent_or_selector_is_one(given):
    assert not said(build(f'--- {{char="{given}"}}\n'), "M101")


def test_char_with_a_line_style_or_thickness_says_choose_one():
    res = build('--- {.dashed char="="}\n')
    (n,) = said(res, "M101")
    assert n.message == ".dashed and char= on one divider: char= repeats the character, .dashed does nothing"
    assert lines(res) == ["=" * 32]
    (n,) = said(build('--- {char="=" .double thickness=3}\n'), "M101")
    assert n.message.startswith(".double and thickness= and char= on one divider")


def test_font_on_a_drawn_divider_says_char_does_it():
    res = build("--- {.dashed font=Terminus size=12px}\n")
    (n,) = said(res, "M101")
    assert n.message == 'font= and size= do nothing on a drawn divider: --- {char="-" font=…} repeats a character'
    (n,) = said(build("--- {.bold .center}\n"), "M101")
    assert n.message == ".bold, .center do nothing on a drawn divider"


def test_char_on_an_attribute_line_under_a_divider_and_nowhere_else():
    assert lines(build('---\n{char="="}\n')) == ["=" * 32]
    assert "unknown key 'char='" in said(build('Text {char="="}\n'), "M101")[0].message


# ---------------------------------------------------------------- blank space


def test_lines_of_a_backslash_and_of_nbsp_keep_blank_lines():
    res = build("TOTAL\n\\\n\\\n\\\nSiTef\n")
    assert lines(res) == ["TOTAL", "", "", "", "SiTef"]
    res = build("TOTAL\n&nbsp;\n&nbsp;\n&nbsp;\nSiTef\n")
    assert [line.strip("\xa0 ") for line in lines(res)] == ["TOTAL", "", "", "", "SiTef"]
    assert not res.nudges


def test_empty_lines_alone_are_one_gap():
    assert lines(build("A\n\n\n\n\nB\n")) == ["A", "B"]


def test_the_guides_examples_print_without_a_warning():
    guide = (Path(__file__).resolve().parents[1] / "docs" / "guides" / "dividers.md").read_text(encoding="utf-8")
    blocks = guide.split("```markdown\n")[1:]
    assert len(blocks) == 2
    for block in blocks:
        res = build(block.split("```", 1)[0])
        assert not [n.code for n in res.nudges if n.severity in ("warning", "error")], block
