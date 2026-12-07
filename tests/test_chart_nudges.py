"""What a chart drops or cannot tell apart is said, never silent: one point, values too large for K, M, B, more
series than the chart has looks, an X label that does not fit; and C101 reads as a sentence."""

import pytest

from bobina import charts
from bobina.engine import build
from bobina.rows import BitmapRow


def said(res, code: str) -> list[str]:
    return [n.message for n in [*res.nudges, *res.nudges.check_only] if n.code == code]


def chart(res):
    (row,) = [r for r in res.rows if isinstance(r, BitmapRow) and r.kind == "chart"]
    return row.image


def ink(im) -> int:
    return im.convert("L").histogram()[0]


ONE_POINT = "| day | sales |\n|---|--:|\n| Mon | 12 |\n{chart=KIND .no-axes}\n"


@pytest.mark.parametrize("kind", ["line", "area", "sparkline"])
def test_a_line_with_one_point_is_a_mark_you_can_see_and_said(kind):
    res = build(ONE_POINT.replace("KIND", kind))
    assert ink(chart(res)) >= 25  # a 5x5 mark at least, not a 3x3 speck
    (msg,) = said(res, "C111")
    assert msg.startswith(f"chart={kind} with one point")


def test_a_bar_chart_with_one_point_is_not_said():
    assert not said(build(ONE_POINT.replace("KIND", "bar")), "C111")


def test_a_lone_point_between_gaps_is_a_mark_too():
    src = "| d | v |\n|---|--:|\n| a | 1 |\n| b | 2 |\n| c | |\n| d | 3 |\n| e | |\n| f | 1 |\n| g | 2 |\n"
    res = build(src + "{chart=line .no-axes}\n")
    assert not said(res, "C111")  # a line was drawn: only its lone point is a mark
    im = chart(res).convert("L")
    px = im.load()
    cols = [x for x in range(im.width) if any(px[x, y] == 0 for y in range(im.height))]
    runs = [1]  # widths of the runs of inked columns: a line, the mark of d alone between two gaps, a line
    for a, b in zip(cols, cols[1:], strict=False):
        runs[-1:] = [runs[-1] + 1] if b == a + 1 else [runs[-1], 1]
    assert len(runs) == 3 and min(runs) >= 5


@pytest.mark.parametrize(
    "value, text",
    [
        (8e13, "80T"),
        (1.2e14, "120T"),
        (2.5e12, "2.5T"),
        (999e9, "999B"),
        (1.2e15, "1.2e15"),
        (-3e16, "-3e16"),
        (0.005, "0.005"),
        (0.00025, "2.5e-4"),
        (0.25, "0.25"),
    ],
)
def test_tick_values_never_take_a_wrong_suffix(value, text):
    assert charts.short(value) == text


def test_a_huge_axis_reads_in_trillions():
    res = build("| d | v |\n|---|--:|\n| a | 40000000000000 |\n| b | 120000000000000 |\n{chart=bar}\n")
    (summary,) = said(res, "C101")
    assert "T" in summary.split("y ticks ")[1].split(";")[0] and "000B" not in summary


FIVE = "| d | a | b | c | e | f |\n|---|--:|--:|--:|--:|--:|\n| x | 1 | 2 | 3 | 4 | 5 |\n| y | 2 | 3 | 4 | 5 | 6 |\n"


def test_more_line_series_than_line_styles_is_said():
    (msg,) = said(build(FIVE + "{chart=line}\n"), "C112")
    assert msg == "5 line series, 4 line styles: f drawn like a"


def test_more_bar_series_than_bar_styles_is_said():
    (msg,) = said(build(FIVE + "{chart=bar}\n"), "C112")
    assert msg == "5 bar series, 3 bar styles: e drawn like a, f like b"


def test_many_series_alike_are_listed_in_short():
    head = "| d | " + " | ".join(f"s{i}" for i in range(12)) + " |\n|---|" + "--:|" * 12 + "\n"
    rows = "| x | " + " | ".join("1" * 12) + " |\n"
    (msg,) = said(build(head + rows + "{chart=line}\n"), "C112")
    assert msg == "12 line series, 4 line styles: s4 drawn like s0, s5 like s1, s6 like s2, s7 like s3, 4 more"


def test_four_line_series_are_each_their_own():
    src = "| d | a | b | c | e |\n|---|--:|--:|--:|--:|\n| x | 1 | 2 | 3 | 4 |\n| y | 2 | 3 | 4 | 5 |\n"
    assert not said(build(src + "{chart=line}\n"), "C112")


def test_the_last_x_label_left_out_is_said():
    src = (
        "| d | v |\n|---|--:|\n| Jan | 1 |\n| The second month of a year, written long | 2 |\n{chart=line width=half}\n"
    )
    res = build(src)
    msgs = [m for m in said(res, "C105") if "X label" in m]
    assert msgs and "left out" in msgs[0]


def test_x_labels_thinned_in_the_middle_are_not_said():
    rows = "".join(f"| 2026-11-{d:02} | {d} |\n" for d in range(1, 29))
    res = build("| d | v |\n|---|--:|\n" + rows + "{chart=line}\n")
    assert not [m for m in said(res, "C105") if "X label" in m]


def test_c101_says_one_point_and_rounds_the_values_read():
    (msg,) = said(build("| d | v |\n|---|--:|\n| a | 12 |\n{chart=bar}\n"), "C101")
    assert "1 point," in msg
    src = "| d | v |\n|---|--:|\n| a | 82 |\n| a | 0 |\n| a | 0 |\n| b | 1 |\n{chart=bar aggregate=mean}\n"
    (msg,) = said(build(src), "C101")
    assert "values read: 27.3333 · 1" in msg
