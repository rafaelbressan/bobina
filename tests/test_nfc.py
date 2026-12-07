"""An accent written as a combining mark (NFD: e + U+0301) is read as its letter (é): one column, no dotted circle,
in the text, a table cell, a data value and a front matter string."""

import unicodedata

import pytest

from bobina.engine import build
from bobina.rows import TextRow

NFD = unicodedata.normalize("NFD", "Café São João")
NFC = "Café São João"


def printed(res) -> str:
    return "\n".join("".join(c.ch for c in r.cells).rstrip() for r in res.rows if isinstance(r, TextRow))


@pytest.mark.parametrize(
    ("src", "fields"),
    [
        (f"{NFD}\n", None),
        (f"| Nome | Valor |\n|---|--:|\n| {NFD} | 1,00 |\n", None),
        ("{{ name }}\n", {"name": NFD}),
        (f"---\nshop: {NFD}\n---\n{{{{ shop }}}}\n", None),
        (f"- [ ] ~~{NFD}~~\n", None),
    ],
)
def test_a_combining_accent_prints_as_its_letter(src, fields):
    res = build(src, fields=fields)
    text = printed(res) or "".join(c.ch for r in res.rows for v in getattr(r, "view", []) for c in v.cells)
    assert NFC in text and "́" not in text and "̃" not in text
    assert not [n for n in res.nudges if n.code in ("F301", "L101")]


def test_a_long_nfd_word_counts_its_letters_not_its_marks():
    word = unicodedata.normalize("NFD", "é" * 30)  # 60 code points, 30 letters: fits the 32 columns
    res = build(word + "\n")
    assert printed(res) == "é" * 30 and not [n for n in res.nudges if n.code == "L101"]
