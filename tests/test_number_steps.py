"""A number wider than its line in the printer font gets only as much smaller as it needs: Terminus sizes between
the printer font's multipliers (2x is 48 dots, 1x 24: 40, 32 and 28px between them) before the next multiplier."""

from bobina.engine import build


def l119(res) -> list[str]:
    return [n.message for n in res.nudges if n.code == "L119"]


def test_a_2x_number_tries_the_sizes_between_2x_and_1x():
    doc = ":::: {.columns}\n::: {.column width=35%}\nCafé Torrado\n:::\n::: {.column}\nR$ 1.234.567,89 {size=2x}\n:::\n::::\n"
    (msg,) = l119(build(doc))
    assert "printed at 40px" in msg or "printed at 32px" in msg or "printed at 28px" in msg, msg


def test_a_number_that_fits_at_the_next_multiplier_size_keeps_the_printer_font():
    (msg,) = l119(build("R$ 1.234.567.890,12 {size=3x}\n"))  # 19 letters: 2x (16 a line) too wide, 1x fits
    assert "printed at" in msg
