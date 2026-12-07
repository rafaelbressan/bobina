"""Barcodes (native GS k + exact preview) and Pix (BR Code) payloads."""

from __future__ import annotations

import re
import unicodedata

from PIL import Image, ImageDraw

GS = b"\x1d"

# type -> (GS k system, python-barcode name, firmware adds a check char the HRI does not show)
TYPES = {
    "upca": (65, "upca"),
    "upc-a": (65, "upca"),
    "upce": (66, None),
    "upc-e": (66, None),
    "ean13": (67, "ean13"),
    "ean-13": (67, "ean13"),
    "ean8": (68, "ean8"),
    "ean-8": (68, "ean8"),
    "code39": (69, "code39"),
    "code-39": (69, "code39"),
    "itf": (70, "itf"),
    "codabar": (71, "codabar"),
    "code93": (72, None),
    "code-93": (72, None),
    "code128": (73, "code128"),
    "code-128": (73, "code128"),
}
HRI = {"none": 0, "above": 1, "below": 2, "both": 3}

CHECKED = {"ean13": "789123456789", "ean8": "1234567", "upca": "01234567890"}  # digits before the check digit
DIGITS = frozenset("0123456789")
CODE39 = frozenset("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ -.$/+%")
CODABAR = frozenset("0123456789-$:/.+")


class ContentError(ValueError):
    """Content a barcode type cannot hold, in bobina's words; `hint` says what to write instead."""

    def __init__(self, message: str, hint: str):
        super().__init__(message)
        self.hint = hint


def shown(data: str, n: int = 24) -> str:
    """Content as a message quotes it: its first `n` characters, then …."""
    return data if len(data) <= n else data[: n - 1] + "…"


def check_digit(digits: str) -> str:
    """GS1's mod-10 check digit (EAN-13, EAN-8, UPC-A): weights 3 and 1 from the right."""
    return str(-sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(digits))) % 10)


def checked(kind: str, data: str) -> tuple[str, str | None]:
    """(the content to print, the right check digit when the one written is wrong: then the content carries the
    right one, so the printer and the preview print the same code). Raises ContentError for content the type cannot
    hold, before an encoder words it its own way."""
    if kind in CHECKED or kind == "itf":
        bad = next((c for c in data if c not in DIGITS), None)
        if bad is not None:
            hint = "code128 holds letters" if kind == "itf" else f"its digits, as {CHECKED[kind]}"
            raise ContentError(f"{kind} takes digits only: '{shown(data)}' has '{bad}'", hint)
    example = CHECKED.get(kind)
    if example:
        n = len(example)
        if len(data) not in (n, n + 1):
            said = f"{kind} takes {n} digits ({n + 1} with its check digit): '{shown(data)}' has {len(data)}"
            raise ContentError(said, f"the {n} digits of the code, as {example}: bobina adds the check digit")
        right = check_digit(data[:n])
        if len(data) == n + 1 and data[-1] != right:
            return data[:n] + right, right
    elif kind == "itf" and len(data) % 2:  # digits go in pairs: a 0 in front, as the preview's encoder draws it
        return "0" + data, None
    elif kind == "code39":
        bad = next((c for c in data if c.upper() not in CODE39), None)
        if bad is not None:
            raise ContentError(f"code39 cannot hold '{bad}': it takes A-Z, 0-9, space and - . $ / + %",
                               "code128 holds any ASCII text")  # fmt: skip
        return data.upper(), None
    elif kind == "codabar":
        inner = data[1:-1] if len(data) > 1 and data[0] in "ABCD" and data[-1] in "ABCD" else data
        bad = next((c for c in inner if c not in CODABAR), None)
        if bad is not None:
            raise ContentError(f"codabar cannot hold '{bad}': it takes digits and - $ : / . + (A-D only at both "
                               "ends)", "as A40156B; code128 holds any ASCII text")  # fmt: skip
    return data, None


def holds(fits, data: str) -> int:
    """How many of the first characters of `data` a code holds: the longest start for which fits(text) is true
    (fits(data) is not). Counted on this content: digits pack tighter than letters."""
    lo, hi = 0, len(data)
    while hi - lo > 1:
        mid = (lo + hi) // 2
        lo, hi = (mid, hi) if fits(data[:mid]) else (lo, mid)
    return lo


def native(kind: str, data: str, module: int, height: int, text: str) -> bytes:
    system, _ = TYPES[kind]
    payload = data
    if system == 73:  # CODE128 needs a code set: {B, and '{' escaped
        payload = "{B" + data.replace("{", "{{")
    d = payload.encode("ascii", "replace")
    return (
        GS
        + b"h"
        + bytes([max(1, min(255, height))])
        + GS
        + b"w"
        + bytes([module])
        + GS
        + b"H"
        + bytes([HRI.get(text, 2)])
        + GS
        + b"f\x00"
        + GS
        + b"k"
        + bytes([system, len(d)])
        + d
    )


def bars(kind: str, data: str, wide: int = 3) -> tuple[str, str]:
    """-> (pattern of '1'/'0' modules, human readable text as the firmware prints it). wide: modules of a wide
    Code39 element (python-barcode draws 3:1; the MTP-II prints 2:1, paper 09/11)."""
    import barcode

    _, name = TYPES[kind]
    if name is None:
        raise ValueError(f"no preview encoder for {kind}")
    opts = {}
    if name == "code39":
        opts["add_checksum"] = True  # N6: the firmware appends a mod-43 check char
    cls = barcode.get_barcode_class(name)
    try:
        b = cls(data, **opts)
    except TypeError:
        b = cls(data)
    pattern = b.build()[0]
    if name == "code39" and wide != 3:  # every element is 1 (narrow) or 3 (wide) modules: redraw the wide ones
        pattern = re.sub(r"(0{3}|1{3})", lambda m: m.group(0)[0] * wide, pattern)
    hri = data if name == "code39" else b.get_fullcode()  # HRI shows the data without the mod-43 char
    return pattern, hri


def image(kind: str, data: str, module: int, height: int, text: str, emulator, wide: int | None = None) -> Image.Image:
    """The barcode as an image. wide: Code39 wide-bar modules; default the printer's GS k (preview of a native
    code), 3 for a code bobina draws itself."""
    pattern, hri = bars(kind, data, emulator.p.code39_wide() if wide is None else wide)
    w = len(pattern) * module
    bar = Image.new("1", (w, height), 1)
    d = ImageDraw.Draw(bar)
    for i, b in enumerate(pattern):
        if b == "1":
            d.rectangle((i * module, 0, (i + 1) * module - 1, height - 1), fill=0)
    if text == "none":
        return bar
    from .rows import Cell

    t = emulator.line_image([Cell(ch) for ch in hri]).convert("1", dither=Image.NONE)
    parts = ([t] if text in ("above", "both") else []) + [bar] + ([t] if text in ("below", "both") else [])
    W = max(p.width for p in parts)
    out = Image.new("1", (W, sum(p.height for p in parts)), 1)
    y = 0
    for p in parts:
        out.paste(p, ((W - p.width) // 2, y))
        y += p.height
    return out


# ---------------------------------------------------------------- Pix (BR Code, EMV QRCPS)


def _tlv(tag: str, value: str) -> str:
    if len(value) > 99:
        raise ValueError(f"field {tag} longer than 99 characters")
    return f"{tag}{len(value):02d}{value}"


def _ascii(s: str, n: int) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return s[:n]


def crc16(s: str) -> str:
    crc = 0xFFFF
    for b in s.encode():
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else crc << 1
            crc &= 0xFFFF
    return f"{crc:04X}"


def pix_payload(
    key: str, name: str, city: str, amount: str | float | None = None, txid: str = "***", description: str = ""
) -> str:
    key = key.strip()
    if not key or len(key) > 77 or any(ord(c) < 32 for c in key):
        raise ValueError(f"key must have 1–77 printable characters (got {len(key)})")
    if amount not in (None, "", 0, "0"):
        try:
            a = float(str(amount).replace(",", "."))
        except ValueError:
            raise ValueError(f"amount '{amount}' is not a number") from None
        if not 0 < a < 10_000_000:
            raise ValueError(f"amount {a} out of range")
    txid = "".join(c for c in _ascii(txid, 25) if c.isalnum()) or "***"
    mai = _tlv("00", "br.gov.bcb.pix") + _tlv("01", key)
    if description:
        description = _ascii(description, 999)
        room = 99 - len(mai) - 4
        if len(description) > room:  # never cut: the caller learns the real room
            raise ValueError(f"description has {len(description)} characters; with this key Pix allows {max(room, 0)}")
        mai += _tlv("02", description)
    p = _tlv("00", "01") + _tlv("26", mai) + _tlv("52", "0000") + _tlv("53", "986")
    if amount not in (None, "", 0, "0"):
        p += _tlv("54", f"{float(str(amount).replace(',', '.')):.2f}")
    p += _tlv("58", "BR") + _tlv("59", _ascii(name, 25) or "N") + _tlv("60", _ascii(city, 15) or "BRASIL")
    p += _tlv("62", _tlv("05", txid))
    p += "6304"
    return p + crc16(p)
