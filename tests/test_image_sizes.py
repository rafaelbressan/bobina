"""An image without width= prints at its own size (a pixel is a dot), at most the paper's width: never enlarged
by surprise. width= still enlarges on purpose. What would surprise on paper is said: an image longer than a metre
(I112), an image with no ink (I113), an image a dot thin (B101). A drawing in two inks keeps both: the dark one
black, the lighter one grey, so dark text on a light fill stays readable."""

from PIL import Image, ImageDraw

from bobina.engine import build


def image_row(res):
    return next(r for r in res.rows if getattr(r, "kind", "") == "image")


def inked(res) -> tuple[int, int]:
    """(width, height) of the ink of the image row."""
    im = image_row(res).image.convert("L")
    box = Image.eval(im, lambda v: 255 - v).getbbox()
    return (box[2] - box[0], box[3] - box[1]) if box else (0, 0)


def said(res, code):
    return [n for n in res.nudges if n.code == code]


def test_an_image_without_width_prints_at_its_own_size(tmp_path):
    Image.new("L", (200, 120), 0).save(tmp_path / "small.png")
    res = build("![](small.png)\n", base_dir=str(tmp_path))
    assert inked(res) == (200, 120)
    assert image_row(res).image.width == 384  # placed on the paper, centred


def test_width_still_enlarges_on_purpose(tmp_path):
    Image.new("L", (200, 120), 0).save(tmp_path / "small.png")
    res = build("![](small.png){width=full}\n", base_dir=str(tmp_path))
    assert inked(res) == (384, round(120 * 384 / 200))


def test_a_large_image_without_width_still_fits_the_paper(tmp_path):
    Image.new("L", (2000, 1000), 0).save(tmp_path / "big.png")
    res = build("![](big.png)\n", base_dir=str(tmp_path))
    assert inked(res) == (384, 192)
    assert not said(res, "I102")  # nothing asked: nothing to say


def test_one_pixel_is_one_dot_and_is_said_thin(tmp_path):
    Image.new("L", (1, 1), 0).save(tmp_path / "dot.png")
    res = build("![](dot.png)\n", base_dir=str(tmp_path))
    assert inked(res) == (1, 1)  # not a 48 mm black square
    (b,) = said(res, "B101")
    assert b.severity == "warning" and "1 dot" in b.message


def test_a_wide_strip_becomes_a_line_one_dot_thin_and_is_said(tmp_path):
    Image.new("L", (1000, 1), 0).save(tmp_path / "wide.png")
    res = build("![](wide.png)\n", base_dir=str(tmp_path))
    assert inked(res) == (384, 1)
    (b,) = said(res, "B101")
    assert "1 dot" in b.message and b.suggestion


def test_a_tall_strip_is_not_enlarged_into_metres_of_paper(tmp_path):
    Image.new("L", (1, 1000), 0).save(tmp_path / "tall.png")
    res = build("![](tall.png)\n", base_dir=str(tmp_path))
    assert inked(res) == (1, 1000)
    assert not said(res, "I112")


def test_an_image_longer_than_a_metre_is_a_warning_with_its_length(tmp_path):
    Image.new("L", (1, 1000), 0).save(tmp_path / "tall.png")
    res = build("![](tall.png){width=full}\n", base_dir=str(tmp_path))
    (n,) = said(res, "I112")
    assert n.severity == "warning"
    assert "48 m" in n.message
    assert "width=" in n.suggestion and "crop=" in n.suggestion


def test_an_image_with_no_ink_is_said(tmp_path):
    Image.new("RGBA", (300, 200), (0, 0, 0, 0)).save(tmp_path / "clear.png")
    Image.new("RGB", (300, 200), (255, 255, 255)).save(tmp_path / "white.png")
    for name in ("clear.png", "white.png"):
        res = build(f"![]({name})\n", base_dir=str(tmp_path))
        (n,) = said(res, "I113")
        assert n.severity == "warning" and name in n.message and "blank" in n.message


def test_an_image_with_ink_is_not_said_blank(tmp_path):
    im = Image.new("RGB", (100, 60), (255, 255, 255))
    ImageDraw.Draw(im).rectangle((10, 10, 50, 50), fill=(0, 0, 0))
    im.save(tmp_path / "logo.png")
    assert not said(build("![](logo.png)\n", base_dir=str(tmp_path)), "I113")


def _two_inks(path):
    """A pink fill (red at 50% over a transparent background) with a black bar on it, as a logo with text."""
    im = Image.new("RGBA", (300, 200), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rectangle((20, 20, 280, 180), fill=(255, 0, 0, 128))
    d.rectangle((60, 90, 240, 110), fill=(0, 0, 0, 255))
    im.save(path)
    return path


def test_dark_ink_on_a_light_ink_keeps_both(tmp_path):
    _two_inks(tmp_path / "pink.png")
    res = build("![](pink.png){width=300px}\n", base_dir=str(tmp_path))
    im = image_row(res).image.convert("L")
    x0 = (384 - 300) // 2
    bar = im.crop((x0 + 70, 95, x0 + 230, 105))
    assert bar.getextrema() == (0, 0)  # the black text stays black
    fill = im.crop((x0 + 40, 30, x0 + 260, 80))
    black = fill.histogram()[0] / (fill.width * fill.height)
    assert 0.3 < black < 0.7  # the pink fill prints grey, not black (the text would vanish in it)
    assert "P301" in [n.code for n in res.nudges]  # drawn as a grey that was not printed yet
    (n,) = said(res, "I109")
    assert "grey" in n.message


def test_a_drawing_in_one_ink_prints_black_and_white_as_before(tmp_path):
    im = Image.new("RGB", (120, 60), (255, 255, 255))
    ImageDraw.Draw(im).rectangle((5, 5, 50, 55), fill=(200, 30, 30))
    im.save(tmp_path / "red.png")
    res = build("![](red.png)\n", base_dir=str(tmp_path))
    fill = image_row(res).image.convert("L").crop(((384 - 120) // 2 + 10, 10, (384 - 120) // 2 + 45, 50))
    assert fill.getextrema() == (0, 0)
    assert "P301" not in [n.code for n in res.nudges]
