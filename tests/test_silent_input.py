"""Input that used to vanish without a word, each now said (a nudge, never a block): a {…} value with spaces and no
quotes, cells past a table's title row, a counter's unknown style or step 0, :+1:, a title-row style on a table
without titles, and an empty box."""

import pytest

from bobina import icons
from bobina.engine import build
from bobina.nudges import Nudges
from bobina.parser import parse
from bobina.rows import BitmapRow, TextRow


def said(res, code: str) -> list[str]:
    return [n.message for n in res.nudges if n.code == code]


def text(res) -> str:
    return "\n".join("".join(c.ch for c in r.cells).rstrip() for r in res.rows if isinstance(r, TextRow))


# --- a value with spaces and no quotes ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "src",
    [
        "Hello {font=Atkinson Hyperlegible}\n",
        "# Hello {font=Atkinson Hyperlegible}\n",
        "Hello\n{font=Atkinson Hyperlegible}\n",
        "Hello\n\n{font=Atkinson Hyperlegible}\n",
    ],
)
def test_a_value_with_spaces_and_no_quotes_is_read_and_said(src):
    doc = parse(src, n := Nudges())
    (block,) = doc.blocks
    assert block.attrs.kv["font"] == "Atkinson Hyperlegible"
    assert "{" not in "".join(r.text for r in block.runs)  # the braces never reach the paper
    assert [x.message for x in n if x.code == "M101"] == [
        "font=Atkinson Hyperlegible: a value with spaces goes in quotes"
    ]
    assert [x.suggestion for x in n if x.code == "M101"] == ['font="Atkinson Hyperlegible"']


def test_the_words_after_an_unquoted_value_stop_at_the_next_setting():
    doc = parse("# Hi {font=Atkinson Hyperlegible size=20px .center}\n", Nudges())
    assert doc.blocks[0].attrs.kv == {"font": "Atkinson Hyperlegible", "size": "20px"}
    assert doc.blocks[0].attrs.classes == {"center"}


def test_a_table_line_with_an_unquoted_value_is_read_and_said():
    res = build("| a | b |\n|---|---|\n| 1 | 2 |\n{font=IBM Plex Mono size=20px}\n")
    assert res.doc.blocks[0].attrs.kv["font"] == "IBM Plex Mono"
    assert said(res, "M101") == ["font=IBM Plex Mono: a value with spaces goes in quotes"]


@pytest.mark.parametrize("src", ["Sets {a b}\n", "x {=y}\n", "Look {at this}\n", "So {it=is} {really}\n"])
def test_braces_that_are_no_settings_stay_text(src):
    res = build(src)
    assert "{" in text(res) and not said(res, "M101")


def test_quoted_values_are_not_said():
    assert not build('Hello {font="Atkinson Hyperlegible"}\n').nudges.filtered(set())


# --- cells past the title row ---------------------------------------------------------------------------------------


def test_cells_past_the_title_row_are_said_with_how_many():
    res = build("| A | B |\n|---|---|\n| 1 | 2 | 3 |\n| 4 | 5 | 6 | 7 |\n| 8 | 9 |\n")
    assert said(res, "M109") == [
        "this row has 3 cells, the title row 2: 1 cell left out: 3",
        "this row has 4 cells, the title row 2: 2 cells left out: 6, 7",
    ]
    assert [n.line for n in res.nudges if n.code == "M109"] == [3, 4]


def test_empty_cells_past_the_title_row_and_a_rows_braces_are_not_said():
    res = build("| A | B |\n|---|---|\n| 1 | 2 | |\n| 4 | 5 | {.bold} |\n")
    assert not said(res, "M109")


def test_cells_past_a_headerless_table_are_said_too():
    res = build("| | |\n|---|---|\n| a | 1 | x |\n")
    assert said(res, "M109") == ["this row has 3 cells, the title row 2: 1 cell left out: x"]


# --- counters -----------------------------------------------------------------------------------------------------


def test_an_unknown_counter_style_is_said_and_prints_digits():
    res = build("---\ncounters:\n  n: { start: 4, style: roman }\n---\n{{ seq.n }}\n")
    assert text(res) == "4"
    assert said(res, "M101") == ["counter 'n': style=roman is not a value it takes: digits, the default"]
    assert [n.suggestion for n in res.nudges if n.code == "M101"] == ["style: letters (A, B …) or hex (FF)"]


def test_a_counter_step_of_zero_is_said_and_counts_by_one():
    res = build("---\ncounters:\n  n: { start: 4, step: 0 }\n---\n{% for x in seq.n.take(2) %}{{ x }} {% endfor %}\n")
    assert text(res) == "4 5"
    assert said(res, "M101") == ["counter 'n': step=0 is not a value it takes: 1, the default"]


@pytest.mark.parametrize("bad", ["step: two", "start: x", "stop: high"])
def test_a_counter_number_that_is_not_one_is_said(bad):
    res = build(f"---\ncounters:\n  n: {{ {bad} }}\n---\n{{{{ seq.n }}}}\n")
    key, value = bad.split(": ")
    assert any(m.startswith(f"counter 'n': {key}={value} is not a value it takes") for m in said(res, "M101"))


def test_an_unknown_counter_key_is_said():
    res = build("---\ncounters:\n  n: { start: 1, styel: letters }\n---\n{{ seq.n }}\n")
    assert said(res, "M101") == ["counter 'n': unknown key 'styel' (ignored)"]
    assert [n.suggestion for n in res.nudges if n.code == "M101"] == ["did you mean style?"]


def test_a_counter_that_is_only_a_number_is_said_with_its_start():
    res = build("---\ncounters:\n  n: 5\n---\n{{ seq.n }}\n")
    assert text(res) == "1"
    assert said(res, "M101") == ["counter 'n': 5 is not its settings (ignored)"]
    assert [n.suggestion for n in res.nudges if n.code == "M101"] == ["n: { start: 5 }"]


def test_a_good_counter_says_nothing():
    res = build("---\ncounters:\n  n: { start: 1, step: 2, stop: 9, wrap: true, style: hex }\n---\n{{ seq.n }}\n")
    assert not res.nudges


# --- :+1: --------------------------------------------------------------------------------------------------------


def test_plus_one_is_the_thumbs_up_icon():
    doc = parse("Good :+1:\n", n := Nudges())
    assert "".join(r.text for r in doc.blocks[0].runs) == "Good " + icons.char_for("thumbs-up")
    assert not n


def test_minus_one_has_no_icon_and_is_said():
    doc = parse("Bad :-1:\n", n := Nudges())
    assert "".join(r.text for r in doc.blocks[0].runs) == "Bad :-1:"
    assert [x.code for x in n] == ["M161"]


@pytest.mark.parametrize("src", ["1:+1:2", "a :+12: b", "x:-1:", "score +1: y"])
def test_numbers_with_colons_stay_text(src):
    doc = parse(src + "\n", n := Nudges())
    assert "".join(r.text for r in doc.blocks[0].runs) == src and not n


# --- a title-row style on a table without titles ------------------------------------------------------------------


@pytest.mark.parametrize("style", ["receipt", "header-invert"])
def test_a_title_row_style_on_a_table_without_titles_is_said(style):
    res = build(f"| | |\n|---|---|\n| a | 1 |\n{{style={style}}}\n")
    assert said(res, "M101") == [f"style={style} does nothing here: the titles are empty, no title row prints"]


def test_a_row_style_on_a_table_without_titles_is_not_said():
    for style in ("lines", "zebra", "grid", "bare", "plain"):
        assert not said(build(f"| | |\n|---|---|\n| a | 1 |\n| b | 2 |\n{{style={style}}}\n"), "M101")


# --- an empty box ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("src", ["::: {.box}\n:::\n", '::: {.box title="Notes"}\n:::\n', "::: {.box}\n\n\n:::\n"])
def test_an_empty_box_prints_its_frame_and_is_noted(src):
    res = build(src)
    assert [r for r in res.rows if isinstance(r, BitmapRow)]  # the frame still prints
    assert said(res, "L115") == ["an empty box: only its frame prints"]


def test_a_box_with_something_in_it_is_not_noted():
    assert not said(build("::: {.box}\nx\n:::\n"), "L115")


# --- review: what must not change or crash ---------------------------------------------------------------------------


@pytest.mark.parametrize("src", ["# Title {#top size=big extra}\n", "# Title {#top font=Atkinson Hyperlegible}\n"])
def test_an_id_beside_an_unquoted_value_does_not_crash(src):
    build(src)


def test_an_id_and_words_in_a_box_do_not_crash():
    build("::: {.box #top title=Mesa grande}\nx\n:::\n")


def test_prose_with_an_unknown_key_and_spaces_stays_text():
    res = build("Call {name=John Smith}\n")
    assert text(res) == "Call {name=John Smith}" and not said(res, "M101")


def test_a_counter_with_nothing_under_it_counts_with_the_defaults():
    res = build("---\ncounters:\n  ticket:\n---\n{{ seq.ticket }}\n")
    assert text(res) == "1" and not res.nudges


def test_a_counter_style_that_is_a_list_is_said_not_a_crash():
    res = build("---\ncounters:\n  b: { style: [letters] }\n---\n{{ seq.b }}\n")
    assert text(res) == "1" and said(res, "M101")
