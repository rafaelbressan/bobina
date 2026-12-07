"""Raster fonts as they print: a line measured as it is drawn (the advances summed, not each word rounded), bold that
always prints bold, a variable font at the weight asked for, and strokes a small size loses said, not dropped."""

import re

import pytest

from bobina import rasterfont, view
from bobina.engine import build


def view_lines(res) -> list[str]:
    out = []
    for ln in view.lines(res.rows, res.profile):
        ln = re.sub(r"[│┌┐└┘─]", "", ln).strip()
        if ln and not set(ln) <= set("┄⟶ "):
            out.append(ln)
    return out


# ------------------------------------------------------------------ a line measured as drawn


@pytest.mark.parametrize(
    "text, font",
    [
        ("aaaaaaaaaa a aaaaaa a aaaaaa aaaaaaaaaaa", "IBM Plex Mono"),  # 40 × 9.59 = 383.75 of 384
        ("a" * 40, "IBM Plex Mono"),
        ("aaaaaaaaaa a aaaaaa a aaaaaa aaaaaaaaaaa aaaaaaa", "Terminus"),  # 48 × 8 = 384
    ],
)
def test_a_line_as_wide_as_the_paper_fits_on_one_line(text, font):
    res = build(f'{text} {{font="{font}" size=16px}}\n')
    assert view_lines(res) == [text]
    assert not [n for n in res.nudges if n.code == "L101"]


def test_one_letter_more_wraps():
    text = "aaaaaaaaaa a aaaaaa a aaaaaa aaaaaaaaaaaa"  # 41
    res = build(f'{text} {{font="IBM Plex Mono" size=16px}}\n')
    assert view_lines(res) == ["aaaaaaaaaa a aaaaaa a aaaaaa", "aaaaaaaaaaaa"]


def test_the_last_letter_of_a_full_line_is_drawn_on_the_paper():
    text = "aaaaaaaaaa a aaaaaa a aaaaaa aaaaaaaaaaa"
    res = build(f'{text} {{font="IBM Plex Mono" size=16px}}\n')
    im = next(r for r in res.rows if hasattr(r, "image")).image.convert("L")
    assert im.width == 384
    cols = [x for x in range(im.width) if any(im.getpixel((x, y)) < 128 for y in range(im.height))]
    assert cols[-1] >= 376  # the last 'a' ends at the paper's edge, whole (not cut by rounding each word up)


def test_words_are_placed_by_their_summed_advances():
    path = rasterfont.resolve("IBM Plex Mono").path
    toks = [rasterfont.Tok(w, path, 16, space=w == " ") for w in ["a", " ", "a", " ", "a"]]
    assert rasterfont.advance(toks) == pytest.approx(5 * rasterfont.load(toks[0].path, 16).getlength("a"))


# ------------------------------------------------------------------ a variable font at the weight asked for

UBUNTU = rasterfont.resolve("Ubuntu")
needs_ubuntu = pytest.mark.skipif(
    UBUNTU is None or rasterfont.INSTANCE not in UBUNTU.path, reason="the variable font Ubuntu is not installed"
)


@needs_ubuntu
@pytest.mark.parametrize(
    "family, bold, style",
    [("Ubuntu", False, "Regular"), ("Ubuntu", True, "Bold"), ("Ubuntu Light", False, "Light"),
     ("Ubuntu Condensed Bold", False, "Condensed Bold")],
)  # fmt: skip
def test_a_variable_font_is_drawn_at_the_instance_asked_for(family, bold, style):
    ref = rasterfont.resolve(family, bold)
    assert ref is not None
    assert rasterfont.load(ref.path, 16).getname()[1] == style


@needs_ubuntu
def test_a_family_name_ending_in_a_style_is_found():
    res = build('Ubuntu light {font="Ubuntu Light"}\n')
    assert not [n for n in res.nudges if n.code == "F203"]


@needs_ubuntu
def test_the_light_instance_prints_lighter_than_the_regular_one():
    def ink(fam):
        im = build(f'Ubuntu {{font="{fam}" size=24px}}\n').image.convert("L")
        return sum(1 for v in im.get_flattened_data() if v < 128)

    assert ink("Ubuntu Light") < ink("Ubuntu") < ink("Ubuntu Medium")


def test_a_font_name_that_is_no_family_and_no_style_is_not_found():
    assert rasterfont.resolve("Ubuntu Nonexistentstyle") is None


@needs_ubuntu
def test_a_pillow_that_cannot_choose_an_instance_says_so(monkeypatch):
    from PIL import ImageFont

    def refuse(self, name):
        raise OSError("FreeType 2.9.1 or greater is required")

    monkeypatch.setattr(ImageFont.FreeTypeFont, "set_variation_by_name", refuse)
    rasterfont.resolve.cache_clear()
    rasterfont.load.cache_clear()
    try:
        res = build('Ubuntu {font="Ubuntu Light"}\n')
    finally:
        rasterfont.resolve.cache_clear()
        rasterfont.load.cache_clear()
    (n,) = [n for n in res.nudges if n.code == "F211"]
    assert "Light" in n.message and "Ubuntu Light" in n.message


# ------------------------------------------------------------------ bold always prints bold


def ink_of(src: str) -> int:
    im = build(src).image.convert("L")
    return sum(1 for v in im.get_flattened_data() if v < 128)


@pytest.mark.parametrize(
    "bold",
    [
        "**Detalhe da Venda** {font=Terminus size=12px}",
        "Detalhe da Venda {font=Terminus size=12px .bold}",
        "[Detalhe da Venda]{.bold} {font=Terminus size=12px}",
    ],
)
def test_bold_in_terminus_12px_prints_bolder_and_is_said_once(bold):
    plain = ink_of("Detalhe da Venda {font=Terminus size=12px}\n")
    res = build(bold + "\n")
    assert ink_of(bold + "\n") > 1.2 * plain
    (n,) = [n for n in res.nudges if n.code == "F210"]
    assert n.message == 'font "Terminus" has no bold at 12px: bold drawn a dot wider'
    assert n.suggestion == "its own bold from 14px"


def test_bold_in_a_terminus_12px_table_cell_prints_bolder():
    table = "| Item | Qtd |\n|---|---|\n| {cell} | 1 |\n{{font=Terminus size=12px}}\n"
    plain, bold = ink_of(table.format(cell="Detalhe")), ink_of(table.format(cell="**Detalhe**"))
    assert bold > plain + 20


def test_a_bold_face_that_is_bold_says_nothing():
    for src in ("**Detalhe** {font=Terminus size=14px}\n", "**Detalhe** {font=Terminus size=16px}\n"):
        assert not [n for n in build(src).nudges if n.code == "F210"]


def test_the_bold_note_is_said_once_for_a_document():
    src = "**Um** {font=Terminus size=12px}\n\n**Dois** {font=Terminus size=12px}\n"
    assert len([n for n in build(src).nudges if n.code == "F210"]) == 1


def test_a_bold_title_wider_than_its_column_in_ch_is_said():
    src = '| **Código** {width=6ch} | Item |\n|---|---|\n| 1 | x |\n{font="Liberation Serif" size=16px}\n'
    (n,) = [n for n in build(src).nudges if n.code == "L101"]
    assert n.message == "word 'Código…' split at 6 columns in a table"
    assert n.suggestion == "its letters are wider than the font's 0 (bold): width=7ch"


def test_a_word_longer_than_its_column_in_ch_is_what_was_asked():
    src = "| Código {width=4ch} | Item |\n|---|---|\n| 1 | x |\n{font=Terminus size=16px}\n"
    assert not [n for n in build(src).nudges if n.code == "L101"]


def test_wide_letters_in_a_column_in_ch_are_said_without_bold():
    src = '| Name {width=4ch} | Item |\n|---|---|\n| WWMM | x |\n{font="DejaVu Sans" size=16px}\n'
    (n,) = [n for n in build(src).nudges if n.code == "L101" and "WWMM" in n.message]
    assert n.suggestion.startswith("its letters are wider than the font's 0: width=")


def test_bold_drawn_a_dot_wider_is_tested_on_paper():
    assert "P301" not in [n.code for n in build("**Detalhe** {font=Terminus size=12px}\n").nudges]  # MTP-II, 07/12
    assert "P301" not in [n.code for n in build("**Detalhe** {font=Terminus size=14px}\n").nudges]


def test_bold_drawn_a_dot_wider_marked_untested_again_says_p301(monkeypatch):
    from bobina import features

    monkeypatch.setitem(features.FEATURES["drawn-bold"], "tested_on_paper", False)
    title = features.FEATURES["drawn-bold"]["title"]
    assert any(title in n.message for n in build("**Detalhe** {font=Terminus size=12px}\n").nudges if n.code == "P301")
    assert "P301" not in [n.code for n in build("**Detalhe** {font=Terminus size=14px}\n").nudges]  # its own bold


# ------------------------------------------------------------------ strokes a small size loses, said

SERIF = rasterfont.resolve("Liberation Serif")
NIMBUS = rasterfont.resolve("Nimbus Roman")
needs_serif = pytest.mark.skipif(SERIF is None, reason="Liberation Serif is not installed")


def said(src: str, code: str) -> list:
    return [n for n in build(src).nudges if n.code == code]


@needs_serif
def test_the_dollar_bar_lost_in_liberation_serif_16px_is_said_with_the_size_that_keeps_it():
    (n,) = said('R$ 639,00 {font="Liberation Serif" size=16px}\n', "F208")
    assert n.message == '"$" loses strokes in Liberation Serif 16px: it prints as "S"'
    assert n.suggestion.startswith("use 17px (keeps it)")
    assert not rasterfont.lost(SERIF.path, 17, "$")


@needs_serif
def test_a_comma_that_prints_as_a_period_is_said():
    (n,) = said('EXEMPLO,BAIRRO {font="Liberation Serif" size=15px}\n', "F208")
    assert n.message == '"," loses strokes in Liberation Serif 15px: it prints as "."'


@pytest.mark.skipif(NIMBUS is None, reason="Nimbus Roman is not installed")
def test_nimbus_roman_20px_no_longer_loses_the_dollar_in_silence():
    (n,) = said('R$ 639,00 {font="Nimbus Roman" size=20px}\n', "F208")
    assert n.message == '"$" and "," lose strokes in Nimbus Roman 20px: they print as "S" and "."'


def test_a_glyph_that_keeps_its_strokes_says_nothing():
    for src in ("R$ 639,00 {font=Terminus size=16px}\n", 'R$ 639,00 {font="IBM Plex Mono" size=16px}\n',
                "R$ 639,00 {font=\"DejaVu Sans\" size=20px}\n"):  # fmt: skip
        assert not said(src, "F208"), src


def test_strokes_are_judged_once_per_font_and_size():
    src = 'R$ 1,00 {font="DejaVu Sans" size=16px}\n\nR$ 2,00 {font="DejaVu Sans" size=16px}\n'
    assert len(said(src, "F208")) == 1


def test_only_the_characters_the_job_prints_are_judged():
    assert said('R$ 1 {font="DejaVu Sans" size=16px}\n', "F208")  # its $ loses the bar at 16px
    assert not said('R 1 {font="DejaVu Sans" size=16px}\n', "F208")


def test_a_dollar_in_a_table_is_judged_in_the_face_it_prints_in():
    src = '| Item | Valor |\n|---|--:|\n| A | R$ 1,00 |\n{font="DejaVu Sans" size=16px}\n'
    (n,) = said(src, "F208")
    assert n.message == '"$" loses strokes in DejaVu Sans 16px: it prints as "S"'
    assert n.suggestion == "use 17px (keeps it) or bold"
    bold = '| Item | Valor |\n|---|--:|\n| A | **R$ 1,00** |\n{font="DejaVu Sans" size=16px}\n'
    assert not said(bold, "F208")  # DejaVu Sans Bold keeps the bar at 16px


def test_a_lost_accent_reads_as_the_letter_without_it():
    assert rasterfont.reads_as("ã") == "a" and rasterfont.reads_as("$") == "S" and rasterfont.reads_as("%") == ""
    assert rasterfont.meaningful("ç") and rasterfont.meaningful("$") and rasterfont.meaningful("7")
    assert not rasterfont.meaningful("a") and not rasterfont.meaningful(")")


@needs_serif
def test_uneven_digits_are_said():
    (n,) = said('4444 1235 {font="Liberation Serif" size=14px}\n', "F209")
    assert n.message == 'digits print uneven in Liberation Serif 14px: "4" heavier than the others'


def test_even_digits_say_nothing():
    assert not said("0123456789 {font=Terminus size=16px}\n", "F209")


@needs_serif
@pytest.mark.parametrize("px", [12, 14, 15, 16])
def test_thin_strokes_are_said_at_every_small_size_with_the_family_to_test(px):
    (n,) = said(f'Detalhe da Venda 639,00 {{font="Liberation Serif" size={px}px}}\n', "F202")
    assert n.message == f'untested font "Liberation Serif" at {px}px: most strokes 1 dot thick print broken'
    assert n.suggestion.endswith('bobina fonts test "Liberation Serif"')


@needs_serif
def test_a_size_whose_strokes_hold_says_nothing():
    assert not said('Detalhe da Venda 639,00 {font="Liberation Serif" size=24px}\n', "F202")


def test_judging_a_receipt_is_fast():
    import time

    text = "Detalhe da Venda R$ 639,00 ÁÉÍÓÚ ãõç 0123456789 ABCDEFGHIJKLMNOPQRSTUVWXYZ abcdefghijklmnopqrstuvwxyz"
    t = time.perf_counter()
    build(f'{text} {{font="DejaVu Serif" size=17px}}\n')
    assert time.perf_counter() - t < 2


@needs_ubuntu
def test_bold_in_a_family_named_with_its_style_is_the_family_bold():
    ref = rasterfont.resolve("Ubuntu Light", True)
    assert rasterfont.load(ref.path, 16).getname()[1] == "Bold"


def test_the_bold_note_is_said_even_when_a_trial_layout_met_it_first():
    src = "::: {.box corner=pill}\n**Total** {font=Terminus size=12px}\n:::\n"
    assert len(said(src, "F210")) == 1


@needs_ubuntu
def test_a_pillow_without_variations_says_so_once(monkeypatch):
    from PIL import ImageFont

    def missing(self):
        raise AttributeError("getvarnames")

    monkeypatch.setattr(ImageFont.FreeTypeFont, "get_variation_names", missing)
    rasterfont.resolve.cache_clear()
    try:
        res = build('one {font="Ubuntu Light"}\n\ntwo {font="Ubuntu Light"}\n')
    finally:
        rasterfont.resolve.cache_clear()
        rasterfont.load.cache_clear()
    assert len([n for n in res.nudges if n.code == "F211"]) == 1


def test_an_inverted_word_after_a_plain_one_keeps_its_last_column():
    plain = build('word next {font="DejaVu Sans"}\n').image.convert("L")
    mixed = build('word [next]{.invert} {font="DejaVu Sans"}\n').image.convert("L")
    w = rasterfont.load(rasterfont.resolve("DejaVu Sans").path, 20).getlength("word")
    box = (0, 0, int(w), plain.height)
    assert list(plain.crop(box).get_flattened_data()) == list(mixed.crop(box).get_flattened_data())
