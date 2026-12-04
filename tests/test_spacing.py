"""Space between lines and between blocks, for a dense document (a card slip prints about 20 dots a line): leading=
on a table's {…} line, as a paragraph takes it, and the front matter's spacing: {block: …, leading: …} for the whole
document. A table's or paragraph's own leading= wins over the front matter's."""

from bobina.engine import build
from bobina.rows import BitmapRow, FeedRow, TextRow

TABLE = "| | |\n|---|--:|\n| a | 1 |\n| b | 2 |\n| c | 3 |\n"


def codes(res) -> list[str]:
    return [n.code for n in res.nudges]


def said(res, code: str) -> list[str]:
    return [n.message for n in res.nudges if n.code == code]


def drawn_height(res) -> int:
    """A table in a raster font prints one picture a line: their heights add up."""
    return sum(r.image.height for r in res.rows if isinstance(r, BitmapRow))


def feeds(res) -> list[int]:
    return [r.dots for r in res.rows if isinstance(r, FeedRow)][1:-1]  # between blocks: not the margins


# --- leading= on a table ------------------------------------------------------------------------------------------


def test_a_raster_table_takes_leading():
    loose = drawn_height(build(TABLE + "{font=Terminus size=16px}\n"))
    tight = drawn_height(build(TABLE + "{font=Terminus size=16px leading=0}\n"))
    assert loose - tight == 3 * 4  # three lines, 4 dots each (a quarter of 16px) taken out
    assert "M101" not in codes(build(TABLE + "{font=Terminus size=16px leading=0}\n"))


def test_leading_in_mm_or_px():
    a = drawn_height(build(TABLE + "{font=Terminus size=16px leading=1mm}\n"))
    b = drawn_height(build(TABLE + "{font=Terminus size=16px leading=8px}\n"))
    assert a == b  # 1 mm is 8 dots at 203 dpi


def test_a_printer_font_table_takes_leading():
    res = build(TABLE + "{leading=0}\n")
    lines = [r for r in res.rows if isinstance(r, TextRow)]
    assert len(lines) == 3 and all(r.gap == 0 for r in lines)
    assert not codes(res)


def test_a_bad_leading_on_a_table_is_said():
    res = build(TABLE + "{leading=tight}\n")
    assert said(res, "M101") and "leading=tight" in said(res, "M101")[0]


# --- spacing: in the front matter ---------------------------------------------------------------------------------


def test_spacing_block_sets_the_space_between_blocks():
    doc = "---\nspacing: {block: 2}\n---\nOne\n\nTwo\n\n" + TABLE
    assert set(feeds(build(doc))) == {2}
    assert set(feeds(build("One\n\nTwo\n\n" + TABLE))) == {12}  # the profile's, as before


def test_spacing_block_in_mm():
    assert set(feeds(build("---\nspacing: {block: 1mm}\n---\nOne\n\nTwo\n"))) == {8}


def test_spacing_leading_is_every_table_and_paragraphs_default():
    doc = "---\nspacing: {leading: 0}\n---\n" + TABLE + "{font=Terminus size=16px}\n"
    assert drawn_height(build(doc)) == drawn_height(build(TABLE + "{font=Terminus size=16px leading=0}\n"))
    native = build("---\nspacing: {leading: 0}\n---\nOne line\nanother line\n")
    assert all(r.gap == 0 for r in native.rows if isinstance(r, TextRow))


def test_a_tables_own_leading_wins_over_the_front_matter():
    doc = "---\nspacing: {leading: 0}\n---\n" + TABLE + "{font=Terminus size=16px leading=4}\n"
    assert drawn_height(build(doc)) == drawn_height(build(TABLE + "{font=Terminus size=16px}\n"))


def test_a_bad_spacing_value_is_said_and_the_default_kept():
    res = build("---\nspacing: {block: lots}\n---\nOne\n\nTwo\n")
    assert set(feeds(res)) == {12}
    assert any("spacing" in m and "lots" in m for m in said(res, "M101"))


def test_an_unknown_spacing_key_is_said():
    res = build("---\nspacing: {lines: 2}\n---\nOne\n")
    assert any("spacing" in m and "lines" in m for m in said(res, "M101"))


def test_spacing_that_is_not_a_mapping_is_said():
    res = build("---\nspacing: 2\n---\nOne\n")
    assert any("spacing" in m for m in said(res, "M101"))


def test_spacing_keys_of_any_kind_are_said_never_a_crash():
    res = build("---\nspacing: {1: 2, lines: 3}\n---\nOne\n")
    assert sum("spacing" in m for m in said(res, "M101")) == 2


def test_the_front_matters_leading_is_every_lines():
    res = build("---\nspacing: {leading: 0}\n---\n# Title\n\n- item one\n- item two\n")
    assert all(r.gap == 0 for r in res.rows if isinstance(r, TextRow))


def test_a_leading_too_large_for_a_tall_printer_font_table_is_said():
    res = build(TABLE + "{size=1x3 leading=200}\n")  # the printer font stretched: 72 + 200 > 255
    assert any("leading=200" in m and "too large" in m for m in said(res, "M101"))


def test_a_front_matter_leading_too_large_is_said_once_where_it_was_written():
    res = build("---\nspacing: {leading: 200}\n---\nOne {size=3x3}\n\nTwo {size=3x3}\n")
    big = [n for n in res.nudges if n.code == "M101" and "too large" in n.message]
    assert len(big) == 1 and big[0].line == 2 and "spacing" in big[0].message


def test_spacing_is_not_a_template_field():
    from bobina import templating

    assert "spacing" in templating.RESERVED
