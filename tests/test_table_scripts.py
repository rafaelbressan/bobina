"""Other scripts in table cells: Arabic and Hebrew are drawn as a paragraph draws them (joined, right to left), in a
printer-font table and in one in a raster font; a letter no font has is said (F302); a letter the printer has in its
own font that only a downloaded font draws (Chinese) is drawn with it in the preview."""

import pytest
from PIL import Image

from bobina import emulator, rasterfont, scriptfonts
from bobina.engine import build
from bobina.rows import BitmapRow

ARABIC = "نور الهدى"
HEBREW = "שלום עולם"


def table(cell: str, attrs: str = "") -> str:
    return f"| Nome | Valor |\n|---|--:|\n| {cell} | 12,50 |\n" + (f"{{{attrs}}}\n" if attrs else "")


def drawn_cell(res) -> Image.Image:
    (row,) = [r for r in res.rows if isinstance(r, BitmapRow) and r.text_rows]
    return row.image.convert("L")


def shaped(text: str) -> Image.Image:
    """The text drawn as a paragraph draws it (joined, in visual order), cropped to its ink."""
    res = build(f"{text}\n")
    (row,) = [r for r in res.rows if isinstance(r, BitmapRow)]
    im = row.image.convert("L")
    return im.crop(_ink(im))


def _ink(im: Image.Image) -> tuple:
    from PIL import ImageOps

    return ImageOps.invert(im).getbbox()


@pytest.mark.parametrize("text", [ARABIC, HEBREW])
def test_a_cell_of_arabic_or_hebrew_is_drawn_as_its_paragraph(text):
    res = build(table(text))
    cell = drawn_cell(res)
    para = shaped(text)
    box = _ink(cell.crop((0, 0, cell.width // 2 + 40, cell.height)))
    got = cell.crop(box)
    assert got.size == para.size  # the same letters, joined and in the same order: the same picture
    assert got.tobytes() == para.tobytes()
    assert not [n for n in res.nudges if n.code in ("F302", "L101")]


def test_a_cell_in_a_raster_font_is_shaped_too():
    res = build(table(ARABIC, "font=Terminus size=16px"))
    row = [r for r in res.rows if isinstance(r, BitmapRow) and r.text_rows][-1]
    seen = "".join(c.ch for v in row.text_rows for c in v.cells)
    assert ARABIC in seen  # the views keep the letters in reading order
    assert not [n for n in res.nudges if n.code in ("F302", "L101")]


def test_an_emoji_in_a_cell_is_said_as_in_a_paragraph():
    res = build(table("🦊 Fox"))
    assert [n.message for n in res.nudges if n.code == "F302"] == [
        "glyph 🦊 is missing in every font: printed as a box"
    ]


def test_the_emulator_draws_a_letter_the_printer_has_with_the_downloaded_font(monkeypatch):
    from bobina import profile

    ch = "咖"
    em = emulator.Emulator(profile.load("mtp-ii-58"))
    assert not emulator.script_font(ch)  # nothing downloaded in tests: a box
    box = em.glyph(ch, True)
    font = rasterfont.resolve("Atkinson Hyperlegible").path  # stands for the downloaded Chinese font
    monkeypatch.setattr(emulator, "_script_font", lambda folder, seen, c: font if c == ch else "")
    em = emulator.Emulator(profile.load("mtp-ii-58"))
    assert em.glyph(ch, True).tobytes() != box.tobytes()
    assert not em.has_glyph(ch)  # what goes raster whole (drawn_whole) never depends on a download
    assert scriptfonts.script_of(ch) == "Hani"
