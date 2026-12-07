"""corner= on a box (docs/guides/layout.md): its corners cut (chamfer), rounded (round, radius=) or its ends half
circles (pill); the frame follows them, nothing prints outside them, and what the box holds keeps clear of them."""

from pathlib import Path

import pytest

from bobina import features, imaging, preview, view
from bobina.engine import build
from bobina.rows import BitmapRow

ROOT = Path(__file__).resolve().parents[1]
W = 384  # mtp-ii-58: 8 dots a mm


def box(src: str) -> BitmapRow:
    (b,) = [r for r in build(src).rows if isinstance(r, BitmapRow) and r.kind == "box"]
    return b


def black(im, x: int, y: int) -> bool:
    return im.convert("L").getpixel((x, y)) < 128


def first_ink(im, y: int) -> int:
    """The first black dot of row y, from the left."""
    return next(x for x in range(im.width) if black(im, x, y))


def said(res, code: str = "M101") -> list[str]:
    return [n.message for n in res.nudges if n.code == code]


def one(settings: str, text: str = "hello") -> BitmapRow:
    return box(f"::: {{.box {settings}}}\n{text}\n:::\n")


# --- the shapes --------------------------------------------------------------------------------------------------


def test_square_corners_stay_the_default():
    im = one("").image
    assert black(im, 0, 0) and black(im, W - 1, im.height - 1)
    assert one("").image.tobytes() == one("corner=chamfer radius=0").image.tobytes()  # radius=0: square, as asked


@pytest.mark.parametrize("corner", ["chamfer", "round", "pill"])
def test_a_corner_leaves_the_corner_of_the_paper_white(corner):
    im = one(f"corner={corner}").image
    for x, y in ((0, 0), (1, 1), (W - 1, 0), (0, im.height - 1), (W - 1, im.height - 1)):
        assert not black(im, x, y), (corner, x, y)
    assert black(im, W // 2, 0) and black(im, W // 2, im.height - 1)  # the top and bottom lines are there


def test_a_chamfer_is_a_diagonal_line_from_side_to_top():
    im = one("corner=chamfer radius=large").image  # 3 mm: 24 dots
    assert first_ink(im, 0) == 24  # the top line starts where the cut ends
    assert black(im, 0, 24)  # … and the side line where it starts
    assert all(abs(first_ink(im, y) - (24 - y)) <= 1 for y in range(1, 24))  # the diagonal between them


@pytest.mark.parametrize("radius, dots", [("small", 8), ("medium", 16), ("large", 24), ("2mm", 16), ("16px", 16),
                                          ("16", 16), ("1,5mm", 12)])  # fmt: skip
def test_radius_is_named_or_a_measure(radius, dots):
    assert first_ink(one(f"corner=chamfer radius={radius}").image, 0) == dots


def test_no_radius_is_medium():
    assert first_ink(one("corner=chamfer").image, 0) == 16
    round_ = one("corner=round").image
    assert 12 <= first_ink(round_, 0) <= 16 and black(round_, 0, round_.height // 2)


def test_a_pill_has_ends_as_round_as_it_is_tall():
    im = one("corner=pill").image
    h = im.height
    assert black(im, 0, h // 2) and not black(im, 0, h // 4)  # the leftmost dot of the end: at its middle
    assert h // 2 - 7 <= first_ink(im, 0) <= h // 2  # the top line starts where the half circle ends


def test_thickness_follows_the_corner():
    im = one("corner=chamfer radius=large thickness=3").image
    assert [black(im, W // 2, y) for y in range(4)] == [True, True, True, False]
    across = [black(im, x, 12) for x in range(8, 20)]  # the diagonal, 12 dots down: 3 dots across, ~4 wide
    assert 3 <= sum(across) <= 6


def test_dashes_and_dots_reach_both_ends_of_a_corner():
    for style in ("dashed", "dotted"):
        im = one(f".{style} corner=chamfer radius=large").image
        assert not black(im, 0, 0)
        assert black(im, 24, 0) or black(im, 25, 0)  # where the top line starts, inked
        assert black(im, 0, 24) or black(im, 1, 24)  # where the side starts, inked
        top = [black(im, x, 0) for x in range(24, W - 24)]
        assert 0 < sum(top) < len(top)  # dashed or dotted, not solid


def test_double_draws_two_lines_round_the_corner():
    im = one(".double corner=round radius=large").image
    assert [black(im, W // 2, y) for y in range(8)] == [True, True, False, False, True, True, False, False]
    assert not black(im, 0, 0) and not black(im, 4, 4)


# --- what the box holds ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("settings", ["corner=chamfer radius=large thickness=3", "corner=round radius=large",
                                      "corner=pill", ".invert corner=chamfer radius=large"])  # fmt: skip
def test_text_keeps_clear_of_the_corners(settings):
    text = "WWWWWWWWWWWWWWWWWWWWWWWWWWWW WW\n\nWWWWWWWWWWWWWWWWWWWWWWWWWWWWWW"  # their ends reach the corners
    im = box(f"::: {{.box {settings}}}\n{text}\n:::\n").image
    corner = next(c for c in imaging.CORNERS if f"corner={c}" in settings)
    t, h = (3 if "thickness=3" in settings else 2), im.height
    reach = h // 2 if corner == "pill" else 24
    letter = (lambda x, y: not black(im, x, y)) if ".invert" in settings else (lambda x, y: black(im, x, y))
    for x in range(W):  # between the line and 3 dots in from it, all along the shape: no letter
        for y in range(h):
            near = imaging.corner_inside(W, h, corner, reach, x, y, t + 1)
            if near and not imaging.corner_inside(W, h, corner, reach, x, y, t + 3):
                assert not letter(x, y), (settings, x, y)


def test_a_large_corner_makes_room_above_and_below():
    plain, cut = one("", "W" * 30).image, one("corner=chamfer radius=large", "W" * 30).image
    assert cut.height > plain.height


def test_a_pill_moves_its_text_in():
    b = one("corner=pill", "PAID")
    assert b.box.inner < one("", "PAID").box.inner  # a letter more of room on each side


# --- with the rest of a box --------------------------------------------------------------------------------------


def test_an_inverted_box_is_black_inside_its_shape_and_paper_outside():
    im = one(".invert corner=round radius=large").image
    assert not black(im, 0, 0) and not black(im, W - 1, im.height - 1)
    assert black(im, 0, im.height // 2) and black(im, W // 2, 0) and black(im, W - 30, 24)


def test_an_inverted_box_with_a_border_title_is_cut_from_its_top():
    im = box('::: {.box .invert corner=chamfer title="TOTAL"}\nx\n:::\n').image
    assert not black(im, 0, 0) and black(im, W // 2 - 60, 0)


def test_a_band_title_is_cut_with_the_corners():
    im = box('::: {.box corner=chamfer radius=large title="SERVED BY" title-style=band}\n- Ana\n:::\n').image
    assert not black(im, 3, 3) and black(im, 30, 4)  # the band's corner cut away, its middle black


def test_a_border_title_keeps_clear_of_the_corners():
    b = box('::: {.box corner=pill title="A TITLE FAR LONGER THAN THE BORDER HOLDS"}\na\n\nb\n\nc\n:::\n')
    reach = (b.image.height - 11) // 2  # a pill's ends, from its top line (11 dots down, under the title's top)
    assert reach > 36 and len(b.box.title) == (W - 2 * (reach + 12)) // 12  # shorter than on a square box (26)


def test_shade_stays_inside_the_corners():
    im = one(".shade corner=chamfer radius=large").image
    for y in range(0, 20):
        for x in range(0, 20 - y):  # the corner cut off, and the line itself
            assert not black(im, x, y) or x + y >= 24 - 1, (x, y)


@pytest.mark.parametrize("where", ["> ::: {.box corner=round}\n> quoted\n> :::\n",
                                   "- item\n\n  ::: {.box corner=round}\n  listed\n  :::\n"])  # fmt: skip
def test_a_corner_in_a_quote_or_a_list(where):
    (b,) = [r for r in build(where).rows if isinstance(r, BitmapRow) and r.kind == "box"]
    im = b.image
    assert not black(im, 12, 0) and black(im, W // 2, 0)  # the box starts a letter in: its corner is paper


def test_a_turned_box_turns_its_corners():
    im = one("corner=chamfer rotate=90 width=half").image
    x0 = next(x for x in range(im.width) if any(black(im, x, y) for y in range(im.height)))
    assert not black(im, x0, 0)


def test_columns_take_no_corner():
    res = build(":::: {.columns corner=round}\n::: {.column}\na\n:::\n::: {.column}\nb\n:::\n::::\n")
    assert said(res) == ["corner= does nothing on :::: {.columns}"]


# --- what is said -----------------------------------------------------------------------------------------------


def test_an_unknown_corner_is_said_and_the_corners_stay_square():
    res = build("::: {.box corner=hexagon}\nx\n:::\n")
    assert said(res) == ["corner=hexagon is not a value it takes: square corners, the default"]
    assert [n.suggestion for n in res.nudges if n.code == "M101"] == ["chamfer, round or pill"]
    (b,) = [r for r in res.rows if isinstance(r, BitmapRow)]
    assert black(b.image, 0, 0) and "P301" not in [n.code for n in res.nudges]


def test_radius_without_corner_does_nothing():
    res = build("::: {.box radius=2mm}\nx\n:::\n")
    assert said(res) == ["radius= does nothing without corner="]


def test_radius_on_a_pill_does_nothing():
    res = build("::: {.box corner=pill radius=small}\nx\n:::\n")
    assert said(res) == ["radius= does nothing on corner=pill: its ends are half circles as tall as the box"]


def test_a_wrong_radius_is_medium():
    res = build("::: {.box corner=chamfer radius=huge}\nx\n:::\n")
    assert said(res) == ["radius=huge is not a value it takes: medium, the default"]
    (b,) = [r for r in res.rows if isinstance(r, BitmapRow)]
    assert first_ink(b.image, 0) == 16


def test_a_radius_too_large_for_the_box_is_said():
    res = build("::: {.box corner=round radius=10mm}\nx\n:::\n")
    (msg,) = said(res)
    assert msg.startswith("radius=10mm is more than half the box's height:") and msg.endswith("dots used")
    assert not said(build("::: {.box corner=round radius=large}\nx\n:::\n"))  # a one-line box grows a little


def test_corners_are_tested_on_paper():
    res = build("::: {.box corner=round}\nx\n:::\n")
    assert "P301" not in [n.code for n in res.nudges]  # tested on paper (MTP-II, 07/12)
    (b,) = [r for r in res.rows if isinstance(r, BitmapRow)]
    assert "box-corners" in b.untested  # the row still records what it draws: P301 filters by features.untested()
    assert "box-corners" not in features.untested()
    assert "P301" not in [n.code for n in build("::: {.box}\nx\n:::\n").nudges]


def test_corners_marked_untested_again_still_say_p301(monkeypatch):
    monkeypatch.setitem(features.FEATURES["box-corners"], "tested_on_paper", False)
    res = build("::: {.box corner=round}\nx\n:::\n")
    assert "P301" in [n.code for n in res.nudges]
    (b,) = [r for r in res.rows if isinstance(r, BitmapRow)]
    assert "box-corners" in b.untested and "box-corners" in features.untested()
    assert "P301" not in [n.code for n in build("::: {.box}\nx\n:::\n").nudges]


# --- the views ---------------------------------------------------------------------------------------------------


def lines(src: str) -> list[str]:
    res = build(src)
    return [ln for ln in view.lines(res.rows, res.profile) if ln.strip()]


def test_the_view_draws_the_corners():
    first, *_, last, _ = lines("::: {.box corner=round}\nx\n:::\n")  # (the last line: the end of the paper)
    assert first[0] + first[-1] + last[0] + last[-1] == "╭╮╰╯"
    first, *_, last, _ = lines("::: {.box corner=chamfer}\nx\n:::\n")
    assert first[0] + first[-1] + last[0] + last[-1] == "╱╲╲╱"
    assert lines("::: {.box .double corner=round}\nx\n:::\n")[0].startswith("╔")  # two lines: no rounded one


# --- the frame alone ---------------------------------------------------------------------------------------------


def test_the_inside_test_matches_the_shape():
    for corner in imaging.CORNERS:
        k = 30 if corner == "pill" else 16
        mask = imaging.corner_mask(120, 60, corner, k, 6)
        for x in range(0, 120, 3):
            for y in range(0, 60, 3):
                inside = imaging.corner_inside(120, 60, corner, k, x, y, 6)
                assert not inside or mask.getpixel((x, y)) == 255, (corner, x, y)


# --- the paper strip ---------------------------------------------------------------------------------------------


def test_the_paper_strip_builds_with_no_note():
    res = build((ROOT / "docs" / "printers" / "strips" / "box-corners.bob.md").read_text(encoding="utf-8"))
    assert [n.code for n in res.nudges] == []  # corners and inverted bold tested on paper (MTP-II, 07/12): no P301
    assert len([r for r in res.rows if isinstance(r, BitmapRow) and r.kind == "box"]) >= 5
    assert 50 <= preview.render(res.rows, res.profile).height * 25.4 / 203 <= 80  # mm: "about 7 cm"


# --- review fixes ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("corner", ["chamfer", "round"])
def test_the_default_radius_is_never_said(corner):
    for src in (f"::: {{.box corner={corner}}}\n:::\n", f"::: {{.box corner={corner}}}\n\n:::\n"):
        res = build(src)
        assert said(res) == [], src  # the writer never wrote radius=: the corner is made to fit, silently


def test_a_radius_too_large_names_the_side_that_limits_it():
    (msg,) = said(build("::: {.box corner=chamfer radius=25mm}\nx\n:::\n"))
    assert "half the box's height" in msg  # one line: the height limits it, not the 32-letter width
    (msg,) = said(build("::: {.box corner=chamfer radius=25mm width=6ch}\n" + "line\n\n" * 12 + ":::\n"))
    assert "half the box's width" in msg  # 12 lines in 6 letters: the width does


def test_radius_with_a_wrong_corner_is_said_too():
    res = build("::: {.box corner=hexagon radius=2mm}\nx\n:::\n")
    assert said(res) == ["corner=hexagon is not a value it takes: square corners, the default",
                         "radius= does nothing without corner=chamfer or round"]  # fmt: skip


def turned_qr(settings: str, length: str) -> tuple[int, list[str]]:
    data = "https://example.com/" + "x" * 65
    src = (f":::: {{.columns orientation=vertical length={length}}}\n::: {{.column}}\n::: {{.box {settings}}}\n"
           f"```qr {{width=full}}\n{data}\n```\n:::\n:::\n::::\n")  # fmt: skip
    res = build(src)
    labels = [r for r in res.rows if isinstance(r, BitmapRow) and r.kind == "columns"]
    return len(labels), [n.code for n in res.nudges]


@pytest.mark.parametrize("settings, length", [("corner=chamfer radius=8mm", "50mm"), ("corner=pill", "60mm")])
def test_a_qr_in_a_turned_label_leaves_room_for_the_corners(settings, length):
    assert turned_qr("", length) == (1, [])  # without corners: one label
    n, said_ = turned_qr(settings, length)
    assert n == 1 and "L112" not in said_  # the QR is laid out smaller, the box still fits the label


@pytest.mark.parametrize("settings, title", [
    ("corner=chamfer radius=large", "ABCDEFGHIJKLMNOPQRSTUVWXYZABCD"),  # 30 letters: the whole line inside
    ("corner=pill width=half", "SERVED BY ANA AND BRUNO TODAY AT TABLE FOUR"),  # a pill as tall as its band
])  # fmt: skip
def test_a_band_title_keeps_clear_of_the_corners(settings, title):
    b = box(f'::: {{.box {settings} title="{title}" title-style=band}}\nx\n:::\n')
    im, h = b.image, b.image.height
    corner = "pill" if "pill" in settings else "chamfer"
    w = next(x for x in range(W - 1, 0, -1) if any(black(im, x, y) for y in range(h))) + 1  # the box's width
    reach = min(w, h) // 2 if corner == "pill" else 24
    end = next(y for y in range(3, h) if all(not black(im, x, y) for x in range(w // 4, 3 * w // 4)))  # the band's
    for x in range(w):  # end: the first row of white room under it
        for y in range(end):
            near = imaging.corner_inside(w, h, corner, reach, x, y, 3)
            if near and not imaging.corner_inside(w, h, corner, reach, x, y, 5):
                assert black(im, x, y), (x, y)  # the band is black there: no white letter by the line


def test_an_inverted_box_with_corners_is_not_dark_in_its_corners():
    b = one(".invert corner=round radius=large", "a\n\nb\n\nc")
    assert b.dark and all(not (x0 <= 0 < x1 and y0 <= 0 < y1) for x0, y0, x1, y1 in b.dark)
    h = b.image.height
    assert any(x0 <= W // 2 < x1 and y0 <= 0 < y1 for x0, y0, x1, y1 in b.dark)  # its middle is still dark
    assert any(x0 <= 0 < x1 and y0 <= h // 2 < y1 for x0, y0, x1, y1 in b.dark)


def test_a_corner_too_large_to_clear_is_said_and_the_room_has_a_limit():
    res = build("::: {.box corner=round radius=50mm}\n" + "line\n\n" * 30 + ":::\n")  # 192 dots round
    assert said(res) == ["radius=50mm is more than half the box's width: 192 dots used",
                         "corner=round: what the box holds is too tall to keep clear of its corners"]  # fmt: skip
    plain = one("", "\n\n".join(["line"] * 30)).image
    assert one("corner=round radius=50mm", "\n\n".join(["line"] * 30)).image.height <= plain.height + 2 * 96


# --- break-ui fixes ----------------------------------------------------------------------------------------------


def body_lines(b: BitmapRow) -> int:
    """The lines of text a box's view holds (its band title's left out)."""
    return sum(1 for r in b.box.rows if getattr(r, "kind", "") != "band" and r.__class__.__name__ != "FeedRow")


def test_a_tall_pill_keeps_its_text_room_and_clears_its_ends_by_height():
    b = box(
        "::: {.box corner=pill width=half}\nbartholomew.fitzgerald@northwind-industries-holdings.example.com\n:::\n"
    )
    assert b.box.inner >= 192 - 2 * 24  # no more than the letter a one-line pill takes off each side
    plain = box("::: {.box width=half}\nbartholomew.fitzgerald@northwind-industries-holdings.example.com\n:::\n")
    assert body_lines(b) <= body_lines(plain) + 1


def test_a_short_value_in_a_pill_stays_on_one_line():
    cells = ["1", "OK", "ab", "::: {.box corner=pill .invert}\nR$ 9,90 {size=2x}\n:::"]
    src = (
        ":::: {.columns}\n"
        + "".join(
            f"::: {{.column{w}}}\n{c}\n:::\n"
            for w, c in zip([" width=10%", " width=15%", " width=20%", ""], cells, strict=True)
        )
        + "::::\n"
    )  # the last column 16 letters wide: 7 letters at 2x fit one line, not with a letter off each side
    (cols,) = [r for r in build(src).rows if isinstance(r, BitmapRow) and r.kind == "columns"]
    (pill,) = [r for r in cols.columns.columns[3].rows if isinstance(r, BitmapRow) and r.kind == "box"]
    assert body_lines(pill) == 1


def test_a_pill_that_cannot_keep_its_text_clear_says_so():
    res = build("::: {.box corner=pill}\n" + ("W" * 28 + "\n\n") * 5 + ":::\n")  # 5 full lines
    assert "corner=pill around 5 lines: its ends come too close to the text" in said(res)


def test_a_qr_in_a_pill_keeps_4_modules_clear_and_says_its_size():
    res = build("::: {.box corner=pill}\n```qr {width=full}\nhttps://example.com/r/1\n```\n:::\n")
    (msg,) = [n.message for n in res.nudges if n.code == "Q103"]
    assert msg.startswith("QR in a box with corner=pill: module reduced to ")
    mod = int(msg.split("module reduced to ")[1].split(",")[0])
    (b,) = [r for r in res.rows if isinstance(r, BitmapRow) and r.kind == "box"]
    im, h = b.image, b.image.height
    ink = [
        (x, y)
        for x in range(W)
        for y in range(h)
        if black(im, x, y) and imaging.corner_inside(W, h, "pill", h // 2, x, y, 6)
    ]  # the QR's, not the line's
    xs, ys = [x for x, _ in ink], [y for _, y in ink]
    for x in (min(xs), max(xs)):
        for y in (min(ys), max(ys)):
            assert imaging.corner_inside(W, h, "pill", h // 2, x, y, 2 + 4 * mod, sides=False), (x, y, mod)


def test_radius_0_says_the_corners_are_square():
    res = build("::: {.box corner=round radius=0}\nx\n:::\n")
    assert said(res) == ["radius=0: square corners; leave out corner="]


def test_shade_follows_a_round_corner():
    im = one("corner=round radius=large thickness=3 .shade", "sombreada com borda grossa").image
    grey = 0
    for y in range(8, 15):  # beside the arc, above the letters: the frame's run of ink, then the grey
        x = next(x for x in range(W) if black(im, x, y))
        while black(im, x, y):
            x += 1
        grey += any(black(im, xx, y) for xx in range(x + 2, 19))
    assert grey  # the grey reaches the arc (2 dots clear of it), as on the straight sides
