"""The front matter's size: in px or mm with no body font: the whole document is drawn in Terminus at that size
(the printer font has no 12px), paragraphs, titles and tables alike, and a note says so. And a multiplier on a heading in a
raster-font document doubles the heading's own size."""

from bobina.engine import build
from bobina.rows import BitmapRow, TextRow

DOC = "---\nsize: 12px\n---\nMERCADO EXEMPLO\n\n| ITEM | VALOR |\n|---|--:|\n| 001 | 15,98 |\n"


def notes(res, code):
    return [n.message for n in [*res.nudges, *res.notes] if n.code == code]


def test_a_px_size_with_no_body_font_draws_paragraphs_and_tables_in_terminus():
    res = build(DOC)
    assert not any(isinstance(r, TextRow) for r in res.rows)  # nothing in the printer font
    text_rows = [r for r in res.rows if isinstance(r, BitmapRow)]
    heights = {r.image.height for r in text_rows}
    assert max(heights) < 24  # 12px lines, not the printer font's 24
    assert any("Terminus 12px" in m for m in notes(res, "F303"))


def test_the_same_as_choosing_terminus():
    a = build(DOC)
    b = build(DOC.replace("size: 12px", "fonts: {body: Terminus, title: Terminus}\nsize: 12px"))
    assert [r.image.tobytes() for r in a.rows if isinstance(r, BitmapRow)] == [
        r.image.tobytes() for r in b.rows if isinstance(r, BitmapRow)
    ]


def test_a_chosen_body_font_is_kept():
    res = build(DOC.replace("size: 12px", "fonts: {body: Atkinson Hyperlegible}\nsize: 16px"))
    assert not any("Terminus" in m for m in notes(res, "F303"))


def test_a_named_size_keeps_the_printer_font():
    res = build(DOC.replace("size: 12px", "size: normal"))
    assert any(isinstance(r, TextRow) for r in res.rows)


def test_2x_on_a_heading_doubles_the_heading():
    head = "---\nfonts: {body: Atkinson Hyperlegible, title: Atkinson Hyperlegible}\nsize: 16px\n---\n"
    plain = next(r for r in build(head + "# Title\n").rows if isinstance(r, BitmapRow)).image.height
    double = next(r for r in build(head + "# Title {size=2x}\n").rows if isinstance(r, BitmapRow)).image.height
    assert double > 1.8 * plain  # twice the heading, not twice the body (smaller than the heading)
    para = next(r for r in build(head + "Text {size=2x}\n").rows if isinstance(r, BitmapRow)).image.height
    body = next(r for r in build(head + "Text\n").rows if isinstance(r, BitmapRow)).image.height
    assert 1.8 * body < para < 2.4 * body  # a paragraph: twice the body, as before


# --- the review's cases --------------------------------------------------------------------------------------------


def test_a_size_the_printer_font_has_stays_in_the_printer_font():
    for size in ("24px", "48px"):
        res = build(DOC.replace("12px", size))
        assert any(isinstance(r, TextRow) for r in res.rows), size
        assert not any("Terminus" in m for m in notes(res, "F303")), size


def test_an_explicit_native_body_is_kept():
    res = build(DOC.replace("size: 12px", "fonts: {body: native}\nsize: 12px"))
    assert any(isinstance(r, TextRow) for r in res.rows)
    assert not any("drawn in Terminus" in m for m in notes(res, "F303"))


def test_titles_follow_the_document_unless_a_title_font_is_chosen():
    res = build("---\nsize: 12px\n---\n# Heading\n\nText\n")
    assert not any(isinstance(r, TextRow) for r in res.rows)  # the heading too
    kept = build("---\nsize: 12px\nfonts: {title: native}\n---\n# Heading\n\nText\n")
    assert isinstance(next(r for r in kept.rows if isinstance(r, (TextRow, BitmapRow))), TextRow)


def test_a_stretched_size_is_as_in_a_terminus_document():
    a = build("---\nsize: 12px\n---\nText {size=1x2}\n")
    b = build("---\nfonts: {body: Terminus, title: Terminus}\nsize: 12px\n---\nText {size=1x2}\n")
    assert [r.image.tobytes() for r in a.rows if isinstance(r, BitmapRow)] == [
        r.image.tobytes() for r in b.rows if isinstance(r, BitmapRow)
    ]
