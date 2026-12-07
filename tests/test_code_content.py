"""What a code holds is what was written, or it is said: a wrong EAN/UPC check digit is named and the right one
printed (Q116); an empty code prints nothing and says so; a Data Matrix or PDF417 wider than the paper gets a smaller
module, and is left out when even module 2 is too wide (a cut code does not scan); content a code cannot hold is
said in bobina's words: the limit, how much was given, what to do (Q109)."""

import pytest

from bobina.engine import build
from bobina.rows import BarcodeRow, BitmapRow, QRRow


def said(res, code):
    return [n for n in res.nudges if n.code == code]


def bars(res):
    return [r for r in res.rows if isinstance(r, BarcodeRow)]


def pictures(res, kind):
    return [r for r in res.rows if isinstance(r, BitmapRow) and r.kind == kind]


def fence(kind, body, attrs=""):
    return f"```{kind}{' {' + attrs + '}' if attrs else ''}\n{body}\n```\n"


@pytest.mark.parametrize(
    "kind, written, right",
    [("ean13", "7891234567890", "7891234567895"), ("ean8", "12345678", "12345670"), ("upca", "012345678901",
                                                                                         "012345678905")],
)  # fmt: skip
def test_a_wrong_check_digit_is_named_and_the_right_one_printed(kind, written, right):
    res = build(fence("barcode", written, f"type={kind}"))
    (n,) = said(res, "Q116")
    assert n.severity == "warning"
    assert f"check digit is {right[-1]}, not {written[-1]}: printed {right}" in n.message
    (row,) = bars(res)
    assert row.data == right  # the printer gets the code the preview shows, not its own correction
    assert not said(res, "Q109")


@pytest.mark.parametrize("kind, digits", [("ean13", "789123456789"), ("ean13", "7891234567895"), ("ean8", "1234567"),
                                          ("upca", "01234567890")])  # fmt: skip
def test_a_right_or_absent_check_digit_says_nothing(kind, digits):
    res = build(fence("barcode", digits, f"type={kind}"))
    assert not said(res, "Q116") and not said(res, "Q109")
    assert bars(res)


@pytest.mark.parametrize(
    "kind, data, words",
    [
        ("ean13", "78912345", "ean13 takes 12 digits (13 with its check digit): '78912345' has 8"),
        ("ean13", "78912345678901", "ean13 takes 12 digits (13 with its check digit): '78912345678901' has 14"),
        ("ean13", "ABC", "ean13 takes digits only"),
        ("ean8", "123", "ean8 takes 7 digits (8 with its check digit): '123' has 3"),
        ("upca", "12", "upca takes 11 digits (12 with its check digit): '12' has 2"),
        ("itf", "12A4", "itf takes digits only"),
        ("code39", "AB~", "code39 cannot hold '~'"),
        ("codabar", "ABC", "codabar cannot hold"),
    ],
)
def test_content_a_barcode_cannot_hold_is_said_in_bobinas_words(kind, data, words):
    res = build(fence("barcode", data, f"type={kind}"))
    (n,) = said(res, "Q109")
    assert words in n.message
    assert n.suggestion
    for raw in ("Error", "received", "must have", "KeyError", "only contain"):
        assert raw not in n.message
    assert not bars(res)


@pytest.mark.parametrize("kind", ["qr", "datamatrix", "pdf417"])
def test_an_empty_code_prints_nothing_and_says_so(kind):
    res = build(fence(kind, "").replace("\n\n", "\n"))
    (n,) = said(res, "Q109")
    assert "empty" in n.message and "nothing printed" in n.message
    assert not pictures(res, kind) and not [r for r in res.rows if isinstance(r, QRRow)]


def test_an_empty_barcode_says_empty():
    res = build("```barcode {type=ean13}\n```\n")
    (n,) = said(res, "Q109")
    assert "empty" in n.message and not bars(res)


def test_a_data_matrix_too_wide_gets_a_smaller_module_and_is_never_cut():
    res = build(fence("datamatrix", "A" * 1000))  # 400 dots at module 4
    (row,) = pictures(res, "datamatrix")
    im = row.image.convert("L")
    box = im.point(lambda v: 255 - v).getbbox()
    assert box[0] > 0 and box[2] < 384  # whole, its margin on the paper
    (n,) = said(res, "Q104")
    assert "400 dots wide at module 4" in n.message and "module 3 to fit" in n.message


def test_a_data_matrix_too_wide_even_at_module_2_is_left_out():
    narrow = ":::: {.columns}\n::: {.column width=30%}\n" + fence("datamatrix", "A" * 1000) + ":::\n"
    res = build(narrow + "::: {.column}\nbeside\n:::\n::::\n")
    assert not [r for r in res.rows if getattr(r, "kind", "") == "datamatrix"]
    (n,) = said(res, "Q104")
    assert "not printed" in n.message and "at module 2" in n.message
    assert "less data" in n.suggestion


def test_a_pdf417_too_wide_is_left_out_not_cut():
    res = build(fence("pdf417", "A" * 200, "columns=12"))
    assert not pictures(res, "pdf417")
    (n,) = said(res, "Q104")
    assert "not printed" in n.message and "columns=" in n.suggestion


@pytest.mark.parametrize(
    "kind, data, attrs",
    [("pdf417", "A" * 2000, "columns=30"), ("pdf417", "A" * 900, ""), ("datamatrix", "A" * 3000, ""),
     ("qr", "A" * 5000, "")],
)  # fmt: skip
def test_too_much_content_says_the_limit_how_much_and_what_to_do(kind, data, attrs):
    res = build(fence(kind, data, attrs))
    (n,) = said(res, "Q109")
    assert f"this has {len(data)}" in n.message
    assert "holds about" in n.message
    for raw in ("length descriptor", "Maximum is", "Message is too long", "rows", "Overflow", "Error"):
        assert raw not in n.message, n.message
    assert n.suggestion


def test_characters_a_barcode_cannot_hold_are_said_not_dropped_silently():
    res = build(fence("barcode", "789123456789\U0001f600", "type=ean13"))
    (n,) = said(res, "Q109")
    assert "\U0001f600" in n.message and "left out" in n.message and "QR" in n.suggestion
    (row,) = bars(res)
    assert row.data == "789123456789"


def test_long_content_is_quoted_short():
    (n,) = said(build(fence("barcode", "1" * 40, "type=ean13")), "Q109")
    assert "has 40" in n.message and "1" * 30 not in n.message


@pytest.mark.parametrize("attrs", ["columns=abc", "ratio=x", "columns=0"])
def test_a_pdf417_setting_that_is_not_a_number_is_said_and_the_code_prints(attrs):
    res = build(fence("pdf417", "hello", attrs))
    (n,) = [n for n in said(res, "M101") if attrs.split("=")[0] in n.message]
    assert "is not a value it takes" in n.message
    assert pictures(res, "pdf417") and not said(res, "Q109")


def test_lower_case_code39_prints_in_capitals_and_says_so():
    res = build(fence("barcode", "abc-1", "type=code39"))
    (n,) = said(res, "Q109")
    assert "capitals" in n.message and "ABC-1" in n.message
    (row,) = bars(res)
    assert row.data == "ABC-1"  # the printer's Code 39 has no lower case: the bytes say what the preview shows


def test_itf_with_an_odd_count_of_digits_gets_a_0_in_front_and_says_so():
    res = build(fence("barcode", "12345", "type=itf"))
    (n,) = said(res, "Q109")
    assert "even number" in n.message and "012345" in n.message
    (row,) = bars(res)
    assert row.data == "012345"
