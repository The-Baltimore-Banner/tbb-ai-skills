"""Tests for skills/ad-builder/scripts/build_ads.py.

Every test logo and photo is generated here. The test font uploads are copies of
the bundled open-license fonts. The repo holds no client assets.
"""

import importlib.util
import io
import copy as copy_module
import json
import os
import random
import re
import subprocess
import struct
import sys
import zipfile

import pytest
from PIL import Image, ImageChops, ImageDraw, ImageOps, ImageStat

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL = os.path.join(ROOT, "skills", "ad-builder")
SCRIPT = os.path.join(SKILL, "scripts", "build_ads.py")

spec = importlib.util.spec_from_file_location("build_ads", SCRIPT)
build_ads = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_ads)

SPEC = build_ads.load_spec()
EXPECTED_SIZES = {"728x90": (728, 90), "300x250": (300, 250), "300x600": (300, 600), "320x50": (320, 50), "975x250": (975, 250)}


# ---------------------------------------------------------------- helpers


def flat_logo(path, mode="RGBA"):
    image = Image.new("RGBA", (600, 200), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse([10, 10, 190, 190], fill=(200, 30, 40, 255))
    draw.rectangle([220, 60, 580, 140], fill=(30, 30, 30, 255))
    if mode == "RGBA":
        image.save(path)
    else:
        flat = Image.new("RGB", image.size, (255, 255, 255))
        flat.paste(image, mask=image.getchannel("A"))
        flat.convert(mode).save(path)
    return path


def noise_logo(path, size=(1200, 900), seed=7):
    rng = random.Random(seed)
    data = bytes(rng.randrange(256) for _ in range(size[0] * size[1] * 3))
    Image.frombytes("RGB", size, data).save(path, "PNG")
    return path


def photo_like(path, size=(400, 300), seed=5):
    """A hard photo stand-in: sharp-edged shapes over a gradient, with color grain."""
    rng = random.Random(seed)
    width, height = size
    image = Image.new("RGB", size)
    draw = ImageDraw.Draw(image)
    for y in range(height):
        draw.line([0, y, width, y], fill=(40 + 150 * y // height, 90, 200 - 150 * y // height))
    for _ in range(300):
        x, y, r = rng.randrange(width), rng.randrange(height), rng.randrange(4, 60)
        shape = draw.ellipse if rng.random() < 0.5 else draw.rectangle
        shape([x - r, y - r // 2, x + r, y + r // 2], fill=tuple(rng.randrange(256) for _ in range(3)))
    grain = Image.frombytes("RGB", size, bytes(rng.randrange(256) for _ in range(width * height * 3)))
    Image.blend(image, grain, 0.15).save(path, "JPEG", quality=92)
    return path


def request(logo_path=None, photo=None, font=None, colors=None, **copy_overrides):
    copy = {
        "headline": {"text": "Fast, friendly plumbing help across Baltimore", "source": "drafted"},
        "short_headline": {"text": "Need a plumber today?", "source": "drafted"},
        "body": {"text": "Repairs, installs and 24/7 emergency service from licensed local pros.", "source": "supplied"},
        "cta": {"text": "Call now", "source": "drafted"},
    }
    for key, value in copy_overrides.items():
        if value is None:
            copy.pop(key, None)
        else:
            copy[key] = {"text": value, "source": "supplied"}
    raw = {"advertiser": "Chesapeake Plumbing", "copy": copy}
    raw["logo"] = {"path": logo_path, "source": "supplied", "detail": "uploaded"} if logo_path else None
    if isinstance(photo, str):
        photo = {"path": photo, "source": "supplied", "detail": "uploaded by the seller"}
    if photo is not None:
        raw["photo"] = photo
    if font is not None:
        raw["font"] = font
    if colors is not None:
        raw["colors"] = {"background": colors[0], "accent": colors[1], "source": "supplied", "detail": "test"}
    return build_ads.normalize_request(raw)


def published(out_dir):
    return sorted(os.listdir(out_dir)) if os.path.isdir(out_dir) else []


# ---------------------------------------------------------------- the hard limits


@pytest.mark.parametrize("mode", ["RGBA", "RGB", "CMYK"])
def test_all_five_sizes_exact_and_under_limit(tmp_path, mode):
    ext = "png" if mode == "RGBA" else "jpg"
    logo = flat_logo(str(tmp_path / f"logo.{ext}"), mode)
    result = build_ads.build(request(logo), str(tmp_path / "out"))
    assert result["ok"]
    assert {f["size"] for f in result["files"]} == set(EXPECTED_SIZES)
    for item in result["files"]:
        assert os.path.getsize(item["path"]) == item["bytes"]
        assert item["bytes"] <= 50_000
        with Image.open(item["path"]) as image:
            assert image.size == EXPECTED_SIZES[item["size"]]


def test_spec_limit_is_50000_bytes():
    assert SPEC["max_bytes"] == 50_000
    assert {s["id"]: (s["width"], s["height"]) for s in SPEC["sizes"]} == EXPECTED_SIZES


def test_within_limit_boundary():
    assert build_ads.within_limit(50_000, 50_000)
    assert not build_ads.within_limit(50_001, 50_000)


def test_encoder_boundary_on_real_file(tmp_path):
    """At limit == the chosen candidate's real size it is kept; one byte less forces another candidate."""
    # A gradient, so that the encoder settings give different byte counts in every Pillow version.
    image = Image.new("RGB", (300, 250))
    draw = ImageDraw.Draw(image)
    for x in range(300):
        draw.line([x, 0, x, 249], fill=(x * 255 // 299, 90, 255 - x * 255 // 299))
    draw.text((10, 10), "boundary", fill=(0, 0, 0))
    first, info = build_ads.encode_within_limit(image, str(tmp_path / "a"), 10**9, SPEC["encoding"])
    exact = info["bytes"]
    _, at_limit = build_ads.encode_within_limit(image, str(tmp_path / "b"), exact, SPEC["encoding"])
    assert at_limit == info
    _, below = build_ads.encode_within_limit(image, str(tmp_path / "c"), exact - 1, SPEC["encoding"])
    assert below != info
    assert below["bytes"] <= exact - 1
    assert below["rms_error"] >= info["rms_error"]


def test_noisy_logo_falls_back_or_fails_but_never_oversized(tmp_path):
    logo = noise_logo(str(tmp_path / "noise.png"))
    out = tmp_path / "out"
    try:
        result = build_ads.build(request(logo), str(out))
    except build_ads.SizeProblem:
        assert [n for n in published(out) if not n.startswith(".")] == []
        return
    for item in result["files"]:
        assert item["bytes"] <= 50_000


def test_nothing_published_when_a_size_cannot_fit_the_limit(tmp_path):
    logo = flat_logo(str(tmp_path / "logo.png"))
    out = tmp_path / "out"
    tight = dict(SPEC, max_bytes=500)
    with pytest.raises(build_ads.SizeProblem) as problem:
        build_ads.build(request(logo), str(out), spec=tight)
    assert "No ads were made" in str(problem.value)
    assert published(out) == []


# ---------------------------------------------------------------- layout and copy


def test_mobile_prefers_short_headline_and_leaderboard_uses_full_when_it_fits(tmp_path):
    result = build_ads.build(request(flat_logo(str(tmp_path / "l.png"))), str(tmp_path / "out"))
    manifest = json.load(open(os.path.join(result["folder"], "manifest.json")))
    used = {f["size"]: f["headline_used"] for f in manifest["files"]}
    assert used["320x50"] == "short_headline"
    assert used["728x90"] == "headline"
    dropped = {f["size"]: f["dropped"] for f in manifest["files"]}
    assert dropped["320x50"] == ["body"] and dropped["728x90"] == ["body"]
    assert dropped["300x600"] == []


def test_long_headline_without_short_fails_in_plain_words(tmp_path):
    req = request(None, headline="An extremely long headline that cannot possibly fit into the small mobile banner at all", short_headline=None)
    with pytest.raises(build_ads.FitProblem) as problem:
        build_ads.build(req, str(tmp_path / "out"))
    assert "short headline" in str(problem.value)
    assert published(tmp_path / "out") == []


@pytest.mark.parametrize("cta", ["Subscribe today", "Become a member", "Reserve a table", "Get tickets now"])
@pytest.mark.parametrize("with_photo", [False, True])
@pytest.mark.parametrize("style", sorted(build_ads.FONT_STYLES))
def test_common_15_character_calls_to_action_fit_every_size(tmp_path, cta, with_photo, style):
    """The 728x90 and 320x50 buttons are wide enough for a common 15-character call to action, in every style."""
    photo = photo_like(str(tmp_path / "photo.jpg")) if with_photo else None
    result = build_ads.build(request(None, photo, font={"style": style}, cta=cta), str(tmp_path / "out"))
    assert len(result["files"]) == 5


def test_long_cta_fails(tmp_path):
    with pytest.raises(build_ads.FitProblem) as problem:
        build_ads.build(request(None, cta="Call us today for a free in-home estimate"), str(tmp_path / "out"))
    assert "call to action" in str(problem.value)


def test_no_logo_uses_wordmark_and_says_so(tmp_path):
    result = build_ads.build(request(None), str(tmp_path / "out"))
    assert result["provenance"]["logo"]["source"] == "none"
    assert any("No logo" in w for w in result["warnings"])


def test_no_body_still_builds(tmp_path):
    result = build_ads.build(request(None, body=None), str(tmp_path / "out"))
    assert len(result["files"]) == 5


def test_emoji_rejected(tmp_path):
    with pytest.raises(build_ads.InputProblem) as problem:
        build_ads.build(request(None, headline="Summer sale \U0001F600"), str(tmp_path / "out"))
    assert "emoji" in str(problem.value)


def test_accented_and_typographic_characters_render(tmp_path):
    result = build_ads.build(request(None, headline="Café “Crêpe” week – 20% off"), str(tmp_path / "out"))
    assert len(result["files"]) == 5


def test_second_run_does_not_overwrite_first(tmp_path):
    out = str(tmp_path / "out")
    first = build_ads.build(request(None), out)
    second = build_ads.build(request(None), out)
    assert first["folder"] != second["folder"]
    assert os.path.isdir(first["folder"]) and os.path.isdir(second["folder"])


def test_same_request_same_pixels(tmp_path):
    out = str(tmp_path / "out")
    logo = flat_logo(str(tmp_path / "l.png"))
    a = build_ads.build(request(logo), out)
    b = build_ads.build(request(logo), out)
    for fa, fb in zip(a["files"], b["files"]):
        with Image.open(fa["path"]) as ia, Image.open(fb["path"]) as ib:
            assert ia.convert("RGB").tobytes() == ib.convert("RGB").tobytes()


def test_zip_holds_exactly_the_five_images(tmp_path):
    result = build_ads.build(request(None), str(tmp_path / "out"))
    with zipfile.ZipFile(result["zip"]) as archive:
        names = sorted(archive.namelist())
    assert names == sorted(os.path.basename(f["path"]) for f in result["files"])


# ---------------------------------------------------------------- colors


def test_text_contrast_meets_minimum_for_any_background():
    colors = SPEC["colors"]
    for value in range(0, 256, 5):
        background = (value, value, value)
        assert build_ads.contrast(build_ads.text_color_on(background, colors), background) >= colors["min_text_contrast"]
    for background in [(255, 0, 0), (0, 128, 0), (255, 200, 0), (31, 58, 95), (128, 128, 128)]:
        assert build_ads.contrast(build_ads.text_color_on(background, colors), background) >= colors["min_text_contrast"]


def test_accent_from_logo_is_the_red(tmp_path):
    image, _, _ = build_ads.load_logo(flat_logo(str(tmp_path / "l.png")))
    r, g, b = build_ads.accent_from_logo(image)
    assert r > 150 and g < 80 and b < 80


def test_white_logo_on_white_gets_a_tile(tmp_path):
    path = str(tmp_path / "white.png")
    image = Image.new("RGBA", (300, 100), (0, 0, 0, 0))
    ImageDraw.Draw(image).rectangle([10, 10, 290, 90], fill=(255, 255, 255, 255))
    image.save(path)
    result = build_ads.build(request(path), str(tmp_path / "out"))
    assert any("tile" in w for w in result["warnings"])


# ---------------------------------------------------------------- bad inputs


def _bad(tmp_path, name, data):
    path = tmp_path / name
    path.write_bytes(data)
    return str(path)


@pytest.mark.parametrize(
    "name,data,phrase",
    [
        ("logo.svg", b'<svg xmlns="http://www.w3.org/2000/svg"></svg>', "SVG"),
        ("logo.png", b'<?xml version="1.0"?><svg></svg>', "SVG"),
        ("logo.pdf", b"%PDF-1.4 ...", "PDF"),
        ("logo.eps", b"%!PS-Adobe-3.0 EPSF", "EPS"),
        ("logo.png", b"\x89PNG\r\n\x1a\n not really a png", "could not open"),
        ("logo.jpg", b"", "could not open"),
    ],
)
def test_bad_logo_files_fail_in_plain_words(tmp_path, name, data, phrase):
    with pytest.raises(build_ads.InputProblem) as problem:
        build_ads.build(request(_bad(tmp_path, name, data)), str(tmp_path / "out"))
    assert phrase in str(problem.value)
    assert published(tmp_path / "out") == []


def test_missing_logo_file(tmp_path):
    with pytest.raises(build_ads.InputProblem):
        build_ads.build(request(str(tmp_path / "nope.png")), str(tmp_path / "out"))


def test_transparent_logo_rejected(tmp_path):
    path = str(tmp_path / "empty.png")
    Image.new("RGBA", (100, 100), (0, 0, 0, 0)).save(path)
    with pytest.raises(build_ads.InputProblem):
        build_ads.load_logo(path)


def test_solid_logo_rejected(tmp_path):
    path = str(tmp_path / "solid.jpg")
    Image.new("RGB", (100, 100), (10, 120, 200)).save(path)
    with pytest.raises(build_ads.InputProblem):
        build_ads.load_logo(path)


def test_animated_logo_rejected(tmp_path):
    path = str(tmp_path / "anim.gif")
    frames = [Image.new("RGB", (50, 50), c) for c in ((255, 0, 0), (0, 0, 255))]
    frames[0].save(path, save_all=True, append_images=frames[1:])
    with pytest.raises(build_ads.InputProblem) as problem:
        build_ads.load_logo(path)
    assert "animated" in str(problem.value)


def test_decompression_bomb_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(build_ads, "MAX_LOGO_PIXELS", 10_000)
    path = str(tmp_path / "big.png")
    image = Image.new("RGB", (400, 400), (255, 255, 255))
    ImageDraw.Draw(image).rectangle([50, 50, 350, 350], fill=(0, 0, 0))
    image.save(path)
    with pytest.raises(build_ads.InputProblem) as problem:
        build_ads.load_logo(path)
    assert "too large" in str(problem.value)


def test_small_logo_warns_about_softness(tmp_path):
    path = str(tmp_path / "tiny.png")
    image = Image.new("RGBA", (34, 14), (0, 0, 0, 0))
    ImageDraw.Draw(image).rectangle([2, 2, 31, 11], fill=(200, 30, 40, 255))
    image.save(path)
    result = build_ads.build(request(path), str(tmp_path / "out"))
    assert any("enlarged" in w for w in result["warnings"])


@pytest.mark.parametrize(
    "raw,phrase",
    [
        ({"advertiser": "A", "copy": {"cta": {"text": "Go", "source": "drafted"}}}, "headline"),
        ({"advertiser": "A", "copy": {"headline": {"text": "Hi", "source": "made up"}, "cta": {"text": "Go", "source": "drafted"}}}, "came from"),
        ({"advertiser": "A", "copy": {"headline": {"text": "Hi", "source": "found"}, "cta": {"text": "Go", "source": "drafted"}}}, "say where"),
        ({"advertiser": "A", "extra": 1, "copy": {}}, "does not know"),
        ({"advertiser": "A", "copy": {"headline": {"text": "Hi​", "source": "supplied"}, "cta": {"text": "Go", "source": "drafted"}}}, "hidden"),
        ({"advertiser": "A", "copy": {"headline": {"text": "Hi", "source": "supplied"}, "cta": {"text": "Go", "source": "drafted"}}, "colors": {"accent": "red", "source": "supplied"}}, "hex"),
        ({"advertiser": "", "copy": {}}, "empty"),
    ],
)
def test_bad_requests(raw, phrase):
    with pytest.raises(build_ads.InputProblem) as problem:
        build_ads.normalize_request(raw)
    assert phrase.lower() in str(problem.value).lower()


# ---------------------------------------------------------------- command line


def run_cli(tmp_path, raw):
    req = tmp_path / "req.json"
    req.write_text(json.dumps(raw))
    return subprocess.run([sys.executable, SCRIPT, str(req), "--out", str(tmp_path / "out")], capture_output=True, text=True)


def test_cli_success_prints_json(tmp_path):
    raw = {"advertiser": "Acme", "copy": {"headline": {"text": "Hello Baltimore", "source": "supplied"}, "cta": {"text": "Visit", "source": "supplied"}}}
    proc = run_cli(tmp_path, raw)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["ok"] is True


def test_cli_problem_exit_code_and_message(tmp_path):
    raw = {"advertiser": "Acme", "copy": {"headline": {"text": "Hello", "source": "supplied"}}}
    proc = run_cli(tmp_path, raw)
    assert proc.returncode == 2
    assert json.loads(proc.stdout)["ok"] is False
    assert proc.stderr.startswith("PROBLEM:")


def test_missing_pillow_is_reported_plainly(monkeypatch):
    monkeypatch.setattr(build_ads, "PIL", None)
    with pytest.raises(build_ads.EnvironmentProblem) as problem:
        build_ads.check_environment()
    assert "Pillow" in str(problem.value)


def test_photo_like_image_falls_back_to_jpeg_under_limit(tmp_path):
    """A photo-like image looks closer to the original as JPEG than as a few-color PNG."""
    rng = random.Random(3)
    width, height = 975, 250
    pixels = bytearray()
    for y in range(height):
        for x in range(width):
            pixels += bytes(max(0, min(255, base + rng.randint(-12, 12))) for base in (x * 255 // width, y * 255 // height, 128))
    image = Image.frombytes("RGB", (width, height), bytes(pixels))
    path, info = build_ads.encode_within_limit(image, str(tmp_path / "photo"), 50_000, SPEC["encoding"])
    assert info["format"] == "JPEG"
    assert path.endswith(".jpg")
    assert os.path.getsize(path) == info["bytes"] <= 50_000
    assert not os.path.exists(str(tmp_path / "photo.png"))


def test_opaque_logo_with_thin_dark_text_gets_no_tile(tmp_path):
    """The common upload: a JPG of thin black lettering on white, placed on a white ad."""
    path = str(tmp_path / "thin.jpg")
    image = Image.new("RGB", (600, 160), (255, 255, 255))
    draw = ImageDraw.Draw(image)
    for x in range(40, 560, 26):
        draw.line([x, 40, x + 12, 120], fill=(0, 0, 0), width=2)
    image.save(path, quality=92)
    result = build_ads.build(request(path), str(tmp_path / "out"))
    assert not any("tile" in w for w in result["warnings"])


# ---------------------------------------------------------------- logo backdrop

NAVY, ORANGE = (27, 42, 65), (255, 92, 33)


def badge_logo(path, backdrop, mark, size=(400, 400), box=(100, 120, 300, 280)):
    """A mark on a solid backdrop, like a square logomark. The mark fills its own box."""
    image = Image.new("RGB", size, backdrop)
    ImageDraw.Draw(image).rectangle(box, fill=mark)
    image.save(path)
    return path


def away_from(image, color, tolerance=40):
    """Mask of the pixels whose largest channel difference from color is over the tolerance."""
    r, g, b = ImageChops.difference(image, Image.new("RGB", image.size, color)).split()
    return ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda v: 255 if v > tolerance else 0)


def logo_ring(path, size_id, ad_background, backdrop):
    """Share of the pixels just inside the drawn logo's edge that are the logo backdrop color.

    A logo with a margin of its backdrop scores near 1. A logo trimmed to its mark
    scores near 0, because the mark itself reaches the edge.
    """
    size = next(s for s in SPEC["sizes"] if s["id"] == size_id)
    x, y, w, h = size["logo"]
    with Image.open(path) as image:
        region = image.convert("RGB").crop((x, y, x + w, y + h))
    left, top, right, bottom = away_from(region, ad_background).getbbox()
    badge = region.crop((left + 1, top + 1, right - 1, bottom - 1))
    band = max(1, round(0.05 * min(badge.size)))
    mask = away_from(badge, backdrop)
    strips = [(0, 0, badge.width, band), (0, badge.height - band, badge.width, badge.height),
              (0, 0, band, badge.height), (badge.width - band, 0, badge.width, badge.height)]
    total = off = 0
    for strip in strips:
        histogram = mask.crop(strip).histogram()
        total += sum(histogram)
        off += histogram[255]
    assert mask.histogram()[255] > 0, "the mark is not drawn"
    return 1 - off / total


@pytest.mark.parametrize(
    "backdrop,mark,colors",
    [
        ((15, 15, 15), (200, 30, 40), None),                     # dark square logo on the default white ad
        ((255, 255, 255), (200, 30, 40), ("#1B2A41", "#F2A900")),  # white-backed logo on a dark ad
        ((255, 255, 255), (20, 20, 20), ("#FF5C21", "#1B2A41")),   # white-backed logo on a colored ad
    ],
    ids=["dark-on-white", "white-on-navy", "white-on-orange"],
)
def test_logo_on_a_different_backdrop_keeps_a_margin_in_all_five_sizes(tmp_path, backdrop, mark, colors):
    logo = badge_logo(str(tmp_path / "badge.png"), backdrop, mark)
    result = build_ads.build(request(logo, colors=colors), str(tmp_path / "out"))
    ad_background = build_ads.parse_hex(colors[0], "bg") if colors else (255, 255, 255)
    assert {f["size"] for f in result["files"]} == set(EXPECTED_SIZES)
    for item in result["files"]:
        assert item["bytes"] <= 50_000
        assert logo_ring(item["path"], item["size"], ad_background, backdrop) > 0.95, item["size"]
    manifest = json.load(open(os.path.join(result["folder"], "manifest.json")))
    assert manifest["logo"]["backdrop"] == build_ads.to_hex(backdrop) and manifest["logo"]["framed"] is True
    assert any("border of the logo's background color" in w for w in result["warnings"])


def test_margin_check_fails_without_a_margin(tmp_path, monkeypatch):
    """Control: with no margin, the same check sees the mark at the edge, so it can fail."""
    monkeypatch.setattr(build_ads, "LOGO_MARGIN", 0)
    logo = badge_logo(str(tmp_path / "badge.png"), (15, 15, 15), (200, 30, 40))
    result = build_ads.build(request(logo), str(tmp_path / "out"))
    for item in result["files"]:
        assert logo_ring(item["path"], item["size"], (255, 255, 255), (15, 15, 15)) < 0.5, item["size"]


def test_logo_on_the_ad_background_is_trimmed_to_the_mark(tmp_path):
    """A white-backed logo on the default white ad trims as before: no frame, no warning."""
    logo = badge_logo(str(tmp_path / "badge.png"), (255, 255, 255), (200, 30, 40))
    result = build_ads.build(request(logo), str(tmp_path / "out"))
    manifest = json.load(open(os.path.join(result["folder"], "manifest.json")))
    assert manifest["logo"]["backdrop"] == "#FFFFFF" and manifest["logo"]["framed"] is False
    assert manifest["logo"]["trimmed_pixels"] == [201, 161]
    assert not any("border" in w for w in result["warnings"])


@pytest.mark.parametrize("gray,framed", [(232, False), (230, True)], ids=["within-tolerance", "past-tolerance"])
def test_near_white_backdrop_uses_the_tolerance(tmp_path, gray, framed):
    """An off-white backdrop up to 24 levels from the ad counts as the same color."""
    logo = badge_logo(str(tmp_path / "badge.png"), (gray,) * 3, (20, 20, 20))
    result = build_ads.build(request(logo), str(tmp_path / "out"))
    manifest = json.load(open(os.path.join(result["folder"], "manifest.json")))
    assert manifest["logo"]["framed"] is framed


def test_frame_is_filled_past_the_edge_of_a_tightly_cropped_file(tmp_path):
    """A file cropped close to the mark still gets the full margin, in the backdrop color."""
    path = badge_logo(str(tmp_path / "tight.png"), (255, 255, 255), (20, 20, 20), size=(210, 170), box=(5, 5, 204, 164))
    trimmed, facts, framed = build_ads.load_logo(path)
    pad = round(build_ads.LOGO_MARGIN * max(trimmed.size))
    assert framed.size == (trimmed.width + 2 * pad, trimmed.height + 2 * pad)
    for corner in ((0, 0), (framed.width - 1, framed.height - 1)):
        assert framed.getpixel(corner) == (255, 255, 255, 255)
    assert framed.crop((pad, pad, pad + trimmed.width, pad + trimmed.height)).tobytes() == trimmed.tobytes()


def test_transparent_and_photo_like_logos_get_no_frame(tmp_path):
    """Only an opaque logo whose four corners agree has a backdrop to keep."""
    _, clear_facts, clear_framed = build_ads.load_logo(flat_logo(str(tmp_path / "clear.png")))
    assert clear_facts["backdrop"] is None and clear_framed is None
    _, noise_facts, noise_framed = build_ads.load_logo(noise_logo(str(tmp_path / "noise.png"), size=(300, 200)))
    assert noise_facts["backdrop"] is None and noise_framed is None
    result = build_ads.build(request(flat_logo(str(tmp_path / "clear2.png")), colors=("#1B2A41", "#F2A900")), str(tmp_path / "out"))
    manifest = json.load(open(os.path.join(result["folder"], "manifest.json")))
    assert manifest["logo"]["framed"] is False


def test_accent_comes_from_the_mark_not_the_frame(tmp_path):
    """The default accent is sampled before the frame is added.

    The mark is a red ring around blue: 22,044 red pixels to 17,956 blue. The frame
    would add 27,600 more blue, enough to make blue the accent.
    """
    path = str(tmp_path / "ring.png")
    image = Image.new("RGB", (400, 400), (30, 90, 200))
    draw = ImageDraw.Draw(image)
    draw.rectangle((100, 100, 299, 299), fill=(200, 30, 40))
    draw.rectangle((133, 133, 266, 266), fill=(30, 90, 200))
    image.save(path)
    result = build_ads.build(request(path), str(tmp_path / "out"))
    manifest = json.load(open(os.path.join(result["folder"], "manifest.json")))
    assert manifest["logo"]["framed"] is True
    r, g, b = build_ads.parse_hex(manifest["colors"]["accent"], "accent")
    assert r > 150 and b < 100

# ---------------------------------------------------------------- photo


PHOTO_SIZES = {s["id"] for s in SPEC["sizes"] if s.get("photo_layout")}


def pixels(path):
    with Image.open(path) as image:
        return image.convert("RGB").tobytes()


def rms(a, b):
    values = ImageStat.Stat(ImageChops.difference(a, b)).rms
    return sum(values) / len(values)


def overlaps(a, b):
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def test_photo_sizes_match_the_ticket():
    assert PHOTO_SIZES == {"728x90", "300x250", "300x600", "975x250"}
    assert [s["id"] for s in SPEC["sizes"] if s["photo_layout"] and s["photo_layout"].get("drop_if_tight")] == ["728x90"]


@pytest.mark.parametrize("size", [s for s in SPEC["sizes"] if s.get("photo_layout")], ids=lambda s: s["id"])
def test_photo_area_is_inside_the_ad_and_clear_of_everything_else(size):
    layout = build_ads.photo_layout(size)
    x, y, w, h = layout["photo"]
    assert x >= 0 and y >= 0 and x + w <= size["width"] and y + h <= size["height"]
    for field in ("logo", "headline", "body", "cta"):
        box = layout[field] if field == "logo" else (layout[field] or {}).get("box")
        if box is not None:
            assert not overlaps(layout["photo"], box), field
            assert box[0] + box[2] <= size["width"] and box[1] + box[3] <= size["height"], field


def test_photo_all_five_sizes_under_limit_and_show_or_drop_per_spec(tmp_path):
    logo = flat_logo(str(tmp_path / "logo.png"))
    photo = photo_like(str(tmp_path / "photo.jpg"))
    result = build_ads.build(request(logo, photo), str(tmp_path / "out"))
    assert {f["size"] for f in result["files"]} == set(EXPECTED_SIZES)
    for item in result["files"]:
        assert os.path.getsize(item["path"]) == item["bytes"] <= 50_000
        with Image.open(item["path"]) as image:
            assert image.size == EXPECTED_SIZES[item["size"]]
        assert item["photo"] == ("shown" if item["size"] in PHOTO_SIZES else "no room")
    assert result["provenance"]["photo"]["source"] == "supplied"
    assert any("320x50" in w and "no photo" in w for w in result["warnings"])

    manifest = json.load(open(os.path.join(result["folder"], "manifest.json")))
    assert manifest["photo"]["focus"] == "center" and manifest["photo"]["pixels"] == [400, 300]
    assert manifest["provenance"]["photo"]["source"] == "supplied"
    assert [f["photo"] for f in manifest["files"]] == [f["photo"] for f in result["files"]]


def test_photo_is_drawn_in_its_area(tmp_path):
    """The photo area holds the center crop of the photo (within encoding loss), not the background."""
    photo = photo_like(str(tmp_path / "photo.jpg"))
    result = build_ads.build(request(None, photo), str(tmp_path / "out"))
    with Image.open(photo) as source:
        source = source.convert("RGB")
    for item in result["files"]:
        if item["photo"] != "shown":
            continue
        size = next(s for s in SPEC["sizes"] if s["id"] == item["size"])
        x, y, w, h = size["photo_layout"]["photo"]
        inner = (2, 2, w - 2, h - 2)
        expected = ImageOps.fit(source, (w, h), Image.LANCZOS).crop(inner)
        with Image.open(item["path"]) as image:
            area = image.convert("RGB").crop((x + 2, y + 2, x + w - 2, y + h - 2))
        blank = Image.new("RGB", area.size, (255, 255, 255))
        assert rms(area, expected) < 20 < rms(blank, expected), item["size"]


def test_dropped_photo_sizes_match_the_no_photo_build(tmp_path):
    logo = flat_logo(str(tmp_path / "logo.png"))
    photo = photo_like(str(tmp_path / "photo.jpg"))
    plain = build_ads.build(request(logo), str(tmp_path / "plain"))
    with_photo = build_ads.build(request(logo, photo), str(tmp_path / "photo"))
    plain_by_size = {f["size"]: f["path"] for f in plain["files"]}
    for item in with_photo["files"]:
        same = pixels(item["path"]) == pixels(plain_by_size[item["size"]])
        assert same == (item["photo"] != "shown"), item["size"]


def test_no_photo_build_reports_no_photo(tmp_path):
    result = build_ads.build(request(flat_logo(str(tmp_path / "l.png"))), str(tmp_path / "out"))
    assert all("photo" not in f for f in result["files"])
    assert "photo" not in result["provenance"]
    assert not any("photo" in w for w in result["warnings"])
    manifest = json.load(open(os.path.join(result["folder"], "manifest.json")))
    assert manifest["photo"] is None


@pytest.mark.parametrize("style", sorted(build_ads.FONT_STYLES))
def test_photo_with_copy_at_the_drafting_budgets(tmp_path, style):
    """Copy drafted to the smallest budgets in sizes.json fits beside the photo in every size and style."""
    headline = "Fast, friendly plumbing help across Baltimore"
    short = "Need a plumber in Baltimore?"
    body = "Repairs, installs, and 24/7 emergency service from licensed local plumbing pros."
    cta = "Book a visit"
    assert (len(headline), len(short), len(body), len(cta)) == (45, 28, 80, 12)
    photo = photo_like(str(tmp_path / "photo.jpg"))
    req = request(None, photo, font={"style": style}, headline=headline, short_headline=short, body=body, cta=cta)
    result = build_ads.build(req, str(tmp_path / "out"))
    assert {f["size"] for f in result["files"] if f["photo"] == "shown"} == PHOTO_SIZES


def test_copy_too_long_beside_the_photo_says_so(tmp_path):
    """Body copy too long for the space beside the photo fails, and the message says why."""
    body = (
        "Repairs, installs, and 24/7 emergency service from licensed local plumbing pros "
        "who answer the phone at any hour, in every Baltimore neighborhood."
    )
    assert len(body) == 146
    photo = photo_like(str(tmp_path / "photo.jpg"))
    with pytest.raises(build_ads.FitProblem) as problem:
        build_ads.build(request(None, photo, body=body), str(tmp_path / "out"))
    assert "body copy" in str(problem.value) and "with the photo" in str(problem.value)
    assert published(tmp_path / "out") == []


def _tight_leaderboard(**changes):
    spec = copy_module.deepcopy(SPEC)
    leaderboard = next(s for s in spec["sizes"] if s["id"] == "728x90")
    leaderboard["photo_layout"].update(changes)
    return spec


def test_leaderboard_drops_the_photo_when_the_headline_needs_the_room(tmp_path):
    photo = photo_like(str(tmp_path / "photo.jpg"))
    spec = _tight_leaderboard(headline={"box": [292, 8, 40, 74], "max_lines": 2, "max_px": 26, "min_px": 14})
    plain = build_ads.build(request(None), str(tmp_path / "plain"), spec=spec)
    result = build_ads.build(request(None, photo), str(tmp_path / "out"), spec=spec)
    state = {f["size"]: f.get("photo") for f in result["files"]}
    assert state["728x90"] == "tight"
    assert any("728x90" in w and "needed the room" in w for w in result["warnings"])
    assert pixels(result["files"][0]["path"]) == pixels(plain["files"][0]["path"])


def test_leaderboard_drops_the_photo_when_the_name_needs_the_room(tmp_path):
    """With no logo, the advertiser name is fitted while planning, so it can also drop the photo."""
    photo = photo_like(str(tmp_path / "photo.jpg"))
    spec = _tight_leaderboard(logo=[156, 12, 12, 66])
    result = build_ads.build(request(None, photo), str(tmp_path / "out"), spec=spec)
    assert result["files"][0]["photo"] == "tight"


def test_other_sizes_never_drop_the_photo_for_fit(tmp_path):
    photo = photo_like(str(tmp_path / "photo.jpg"))
    spec = copy_module.deepcopy(SPEC)
    rectangle = next(s for s in spec["sizes"] if s["id"] == "300x250")
    rectangle["photo_layout"]["headline"] = {"box": [16, 150, 40, 52], "max_lines": 2, "max_px": 22, "min_px": 14}
    with pytest.raises(build_ads.FitProblem) as problem:
        build_ads.build(request(None, photo), str(tmp_path / "out"), spec=spec)
    assert "300x250" in str(problem.value) and "with the photo" in str(problem.value)


def test_photo_over_the_byte_limit_makes_no_ads_and_names_the_size(tmp_path):
    photo = photo_like(str(tmp_path / "photo.jpg"))
    plain = build_ads.build(request(None), str(tmp_path / "plain"))
    limit = max(f["bytes"] for f in plain["files"]) + 500  # every size fits without the photo
    tight = dict(SPEC, max_bytes=limit)
    out = tmp_path / "out"
    with pytest.raises(build_ads.SizeProblem) as problem:
        build_ads.build(request(None, photo), str(out), spec=tight)
    message = str(problem.value)
    assert any(size in message for size in PHOTO_SIZES)
    assert "photo" in message and "No ads were made" in message
    assert published(out) == []


def _place(photo, box, focus):
    canvas = Image.new("RGB", (box[2], box[3]), (255, 255, 255))
    notes = []
    build_ads.place_photo(canvas, photo.convert("RGBA"), [0, 0, box[2], box[3]], focus, notes)
    return canvas, notes


def _halves(size, first, second, vertical):
    image = Image.new("RGB", size, second)
    w, h = size
    ImageDraw.Draw(image).rectangle([0, 0, w // 2 - 1, h - 1] if vertical else [0, 0, w - 1, h // 2 - 1], fill=first)
    return image


RED, BLUE = (220, 20, 20), (20, 20, 220)


@pytest.mark.parametrize(
    "focus,expected",
    [("left", RED), ("right", BLUE), ("top-left", RED), ("bottom-right", BLUE)],
)
def test_crop_follows_a_side_focus_on_a_wide_photo(focus, expected):
    """A 4:1 photo in the 300x250 area: only a slice of the width is kept."""
    canvas, _ = _place(_halves((1600, 400), RED, BLUE, vertical=True), [0, 0, 300, 250], focus)
    assert canvas.getpixel((10, 125)) == expected and canvas.getpixel((290, 125)) == expected


@pytest.mark.parametrize("focus,expected", [("top", RED), ("bottom", BLUE)])
def test_crop_follows_a_top_or_bottom_focus_on_a_tall_photo(focus, expected):
    """A 1:4 photo in the 975x250 area (360x250): only a slice of the height is kept."""
    canvas, _ = _place(_halves((400, 1600), RED, BLUE, vertical=False), [0, 0, 360, 250], focus)
    assert canvas.getpixel((180, 5)) == expected and canvas.getpixel((180, 245)) == expected


def test_crop_defaults_to_the_center():
    canvas, _ = _place(_halves((1600, 400), RED, BLUE, vertical=True), [0, 0, 300, 250], "center")
    assert canvas.getpixel((10, 125)) == RED and canvas.getpixel((290, 125)) == BLUE
    assert request(None, "p.jpg")["photo"]["focus"] == "center"


@pytest.mark.parametrize("box", [[0, 0, 300, 250], [0, 0, 360, 250], [0, 0, 136, 90], [0, 0, 300, 104]])
def test_photo_is_not_distorted(box):
    """A circle stays a circle: the crop scales width and height by the same amount.

    The photo is square and no box is, so a stretch to the box would make an oval.
    """
    photo = Image.new("RGB", (1200, 1200), (255, 255, 255))
    ImageDraw.Draw(photo).ellipse([540, 540, 660, 660], fill=(0, 0, 0))
    canvas, _ = _place(photo, box, "center")
    left, top, right, bottom = canvas.convert("L").point(lambda v: 255 if v < 128 else 0).getbbox()
    assert abs((right - left) - (bottom - top)) <= 2


def test_small_photo_is_enlarged_with_a_warning(tmp_path):
    photo = photo_like(str(tmp_path / "small.jpg"), size=(120, 90))
    result = build_ads.build(request(None, photo), str(tmp_path / "out"))
    assert any("photo file is small" in w for w in result["warnings"])


@pytest.mark.parametrize(
    "name,data,phrase",
    [
        ("photo.svg", b'<svg xmlns="http://www.w3.org/2000/svg"></svg>', "SVG"),
        ("photo.pdf", b"%PDF-1.4 ...", "PDF"),
        ("photo.eps", b"%!PS-Adobe-3.0 EPSF", "EPS"),
        ("photo.jpg", b"\xff\xd8\xff\xe0 not really a jpeg", "could not open"),
        ("photo.png", b"", "could not open"),
    ],
)
def test_bad_photo_files_fail_in_plain_words(tmp_path, name, data, phrase):
    with pytest.raises(build_ads.InputProblem) as problem:
        build_ads.build(request(None, _bad(tmp_path, name, data)), str(tmp_path / "out"))
    assert phrase in str(problem.value) and "photo" in str(problem.value)
    assert published(tmp_path / "out") == []


def test_animated_photo_rejected(tmp_path):
    path = str(tmp_path / "anim.gif")
    frames = [Image.new("RGB", (50, 50), c) for c in ((255, 0, 0), (0, 0, 255))]
    frames[0].save(path, save_all=True, append_images=frames[1:])
    with pytest.raises(build_ads.InputProblem) as problem:
        build_ads.build(request(None, path), str(tmp_path / "out"))
    assert "photo is animated" in str(problem.value)
    assert published(tmp_path / "out") == []


def test_photo_with_too_many_pixels_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(build_ads, "MAX_LOGO_PIXELS", 10_000)
    photo = photo_like(str(tmp_path / "big.jpg"))
    with pytest.raises(build_ads.InputProblem) as problem:
        build_ads.build(request(None, photo), str(tmp_path / "out"))
    assert "photo image is far too large" in str(problem.value)
    assert published(tmp_path / "out") == []


def test_missing_photo_file(tmp_path):
    with pytest.raises(build_ads.InputProblem) as problem:
        build_ads.build(request(None, str(tmp_path / "nope.jpg")), str(tmp_path / "out"))
    assert "photo file" in str(problem.value)


@pytest.mark.parametrize(
    "photo,phrase",
    [
        ({"path": "p.jpg", "source": "found", "detail": "https://example.com/p.jpg"}, "address of the image file"),
        ({"path": "p.jpg", "source": "found", "url": "https://example.com/p.jpg"}, "must confirm"),
        ({"path": "p.jpg", "source": "found", "url": "https://example.com/p.jpg", "rights": "yes"}, "rights must be one of"),
        ({"path": "p.jpg", "source": "drafted"}, "only a photo that the seller uploads"),
        ({"path": "p.jpg"}, "only a photo that the seller uploads"),
        ({"path": "", "source": "supplied"}, "file path"),
        ({"path": "p.jpg", "source": "supplied", "focus": "middle"}, "focus must be one of"),
        ({"path": "p.jpg", "source": "supplied", "url": "x"}, "must be a web address"),
        ({"path": "p.jpg", "source": "supplied", "link": "x"}, "does not know"),
    ],
)
def test_bad_photo_requests(photo, phrase):
    with pytest.raises(build_ads.InputProblem) as problem:
        request(None, photo)
    assert phrase in str(problem.value)


def test_cli_with_photo_prints_photo_state_and_source(tmp_path):
    photo = photo_like(str(tmp_path / "photo.jpg"))
    raw = {
        "advertiser": "Acme",
        "photo": {"path": photo, "source": "supplied", "focus": "left"},
        "copy": {"headline": {"text": "Hello Baltimore", "source": "supplied"}, "cta": {"text": "Visit", "source": "supplied"}},
    }
    proc = run_cli(tmp_path, raw)
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout)
    assert result["provenance"]["photo"]["source"] == "supplied"
    assert {f["size"]: f["photo"] for f in result["files"]}["320x50"] == "no room"


# ---------------------------------------------------------------- fonts

FONTS = os.path.join(SKILL, "assets", "fonts")


def font_file(name):
    with open(os.path.join(FONTS, name), "rb") as handle:
        return handle.read()


def upload(tmp_path, name, data=None, **extra):
    """An uploaded-font request section. data defaults to the bundled file of that name."""
    path = tmp_path / name
    path.write_bytes(font_file(name) if data is None else data)
    return {"path": str(path), "source": "supplied", "license": "client", **extra}


def font_zip(tmp_path, entries, name="font.zip"):
    path = tmp_path / name
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for entry, data in entries.items():
            archive.writestr(entry, data)
    return {"path": str(path), "source": "supplied", "license": "banner"}


def manifest_of(result):
    with open(os.path.join(result["folder"], "manifest.json"), encoding="utf-8") as handle:
        return json.load(handle)


def set_pixels(result):
    return {f["size"]: Image.open(f["path"]).convert("RGB").tobytes() for f in result["files"]}


def test_every_built_in_style_has_its_fonts_and_an_open_license():
    for style, entry in build_ads.FONT_STYLES.items():
        for weight in ("regular", "bold"):
            assert os.path.isfile(os.path.join(FONTS, entry[weight])), (style, weight)
        with open(os.path.join(FONTS, entry["license_file"]), encoding="utf-8") as handle:
            assert "SIL Open Font License" in handle.read()
    for name, license_file in build_ads.SUBSTITUTE_FONTS.items():
        assert os.path.isfile(os.path.join(FONTS, name)), name
        with open(os.path.join(FONTS, license_file), encoding="utf-8") as handle:
            assert "SIL Open Font License" in handle.read()
    assert build_ads.FONT_STYLES["sans"]["regular"] == os.path.basename(build_ads.FONT_FILES["regular"])
    assert build_ads.FONT_STYLES["sans"]["bold"] == os.path.basename(build_ads.FONT_FILES["bold"])


def test_no_font_files_except_the_bundled_ones():
    """No client font is in the repo: every font file in the skill is a built-in style."""
    bundled = {entry[w] for entry in build_ads.FONT_STYLES.values() for w in ("regular", "bold")}
    bundled |= set(build_ads.SUBSTITUTE_FONTS)
    found = set()
    for root, _, names in os.walk(ROOT):
        if ".git" in root.split(os.sep):
            continue
        found |= {n for n in names if n.lower().endswith((".ttf", ".otf", ".woff", ".woff2", ".ttc"))}
    assert found == bundled


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the decoy font folder uses Pillow's Linux search path")
@pytest.mark.parametrize("style,weight", [(s, w) for s in sorted(build_ads.FONT_STYLES) for w in ("regular", "bold")])
def test_missing_bundled_font_stops_instead_of_using_a_system_font(tmp_path, monkeypatch, style, weight):
    """truetype() loads a system font with the same file name when the path is missing.

    The test puts a decoy with that name in the only font folder Pillow searches,
    so a build that skips the check would succeed with the decoy.
    """
    import shutil
    from PIL import ImageFont

    skill = tmp_path / "ad-builder"
    shutil.copytree(SKILL, skill, ignore=shutil.ignore_patterns("claude", "chatgpt", "__pycache__"))
    name = build_ads.FONT_STYLES[style][weight]
    missing = skill / "assets" / "fonts" / name
    missing.unlink()
    decoy = tmp_path / "xdg" / "fonts" / name
    decoy.parent.mkdir(parents=True)
    shutil.copy(os.path.join(FONTS, name), decoy)
    env = dict(os.environ, XDG_DATA_HOME=str(tmp_path / "xdg"), XDG_DATA_DIRS=str(tmp_path / "xdg"))

    # Control: with this environment, Pillow finds the decoy for the missing path.
    for key in ("XDG_DATA_HOME", "XDG_DATA_DIRS"):
        monkeypatch.setenv(key, env[key])
    assert ImageFont.truetype(str(missing), 12).path == str(decoy)

    req = tmp_path / "req.json"
    req.write_text(json.dumps({
        "advertiser": "Acme",
        "logo": None,
        "font": {"style": style},
        "copy": {"headline": {"text": "Hello Baltimore", "source": "supplied"}, "cta": {"text": "Visit", "source": "supplied"}},
    }))
    out = tmp_path / "out"
    script = skill / "scripts" / "build_ads.py"
    proc = subprocess.run([sys.executable, "-I", str(script), str(req), "--out", str(out)], capture_output=True, text=True, env=env)
    assert proc.returncode == 5, proc.stdout + proc.stderr
    result = json.loads(proc.stdout)
    assert result["kind"] == "environment"
    assert name in result["problem"]
    assert "may be incomplete" in result["problem"]
    assert not out.exists() or not any(out.rglob("*.*"))


@pytest.mark.parametrize("style", sorted(build_ads.FONT_STYLES))
@pytest.mark.parametrize("with_photo", [False, True])
def test_each_built_in_style_builds_all_five_sizes_under_the_limit(tmp_path, style, with_photo):
    logo = flat_logo(str(tmp_path / "logo.png"))
    photo = photo_like(str(tmp_path / "photo.jpg"), size=(1600, 1000)) if with_photo else None
    result = build_ads.build(request(logo, photo, font={"style": style}, cta="Subscribe today"), str(tmp_path / "out"))
    assert {f["size"] for f in result["files"]} == set(EXPECTED_SIZES)
    for item in result["files"]:
        assert item["bytes"] <= 50_000
        with Image.open(item["path"]) as image:
            assert image.size == EXPECTED_SIZES[item["size"]]
    font = manifest_of(result)["font"]
    assert font["style"] == style and font["family"] == build_ads.FONT_STYLES[style]["family"]
    assert result["provenance"]["font"] == {"source": "built-in", "family": font["family"], "detail": f"{style} style"}


@pytest.mark.parametrize("style", ["serif", "slab", "condensed"])
def test_a_built_in_style_changes_every_size(tmp_path, style):
    default = set_pixels(build_ads.build(request(), str(tmp_path / "a")))
    styled = set_pixels(build_ads.build(request(font={"style": style}), str(tmp_path / "b")))
    assert all(default[size] != styled[size] for size in EXPECTED_SIZES)


@pytest.mark.parametrize("style", sorted(build_ads.FONT_STYLES))
def test_each_style_fits_copy_at_the_drafting_budgets(tmp_path, style):
    """The budgets in sizes.json are measured with Liberation Sans. Every style must meet them."""
    sizes = SPEC["sizes"]
    smallest = lambda field: min(s["budget"][field] for s in sizes if field in s["budget"])
    headline = min(s["budget"]["headline"] for s in sizes if s["headline"].get("short_headline") != "prefer")
    words = "Fresh bread baked daily at our family bakery in Hampden since nineteen fifty".split()

    def text(n):
        out = ""
        for word in words * 4:
            if len(f"{out} {word}".strip()) > n:
                break
            out = f"{out} {word}".strip()
        return out

    req = request(
        font={"style": style},
        headline=text(headline), short_headline=text(smallest("short_headline")),
        body=text(smallest("body")), cta=text(smallest("cta")),
    )
    result = build_ads.build(req, str(tmp_path / "out"))
    assert len(result["files"]) == 5


def test_default_font_is_recorded_but_not_in_provenance(tmp_path):
    result = build_ads.build(request(), str(tmp_path / "out"))
    assert manifest_of(result)["font"]["family"] == "Liberation Sans"
    assert manifest_of(result)["font"]["source"] == "built-in"
    assert "font" not in result["provenance"]


def test_sans_style_matches_the_default(tmp_path):
    default = set_pixels(build_ads.build(request(), str(tmp_path / "a")))
    sans = set_pixels(build_ads.build(request(font={"style": "sans"}), str(tmp_path / "b")))
    assert default == sans


def test_fonts_reset_between_builds(tmp_path):
    """A set made with an uploaded font must not leak that font into the next set."""
    first = set_pixels(build_ads.build(request(), str(tmp_path / "a")))
    build_ads.build(request(font=upload(tmp_path, "Oswald-Bold.ttf")), str(tmp_path / "b"))
    assert set_pixels(build_ads.build(request(), str(tmp_path / "c"))) == first


def test_uploaded_ttf_is_used_for_all_text_when_it_is_the_only_file(tmp_path):
    result = build_ads.build(request(font=upload(tmp_path, "ZillaSlab-Regular.ttf")), str(tmp_path / "out"))
    font = manifest_of(result)["font"]
    assert font["family"] == "Zilla Slab" and font["source"] == "supplied"
    assert font["files"]["regular"] == font["files"]["bold"]
    assert font["files"]["regular"]["sha256"] == __import__("hashlib").sha256(font_file("ZillaSlab-Regular.ttf")).hexdigest()
    assert any("has one weight" in w for w in result["warnings"])
    assert result["provenance"]["font"]["license"] == "the client supplied the font"
    styled = set_pixels(build_ads.build(request(font={"style": "slab"}), str(tmp_path / "slab")))
    assert set_pixels(result) != styled  # the bold text is drawn in the regular weight


def test_uploaded_regular_and_bold_files_match_the_built_in_style(tmp_path):
    """Two uploaded files give the same pixels as the built-in style made from the same fonts."""
    reg, bold = upload(tmp_path, "Oswald-Regular.ttf"), upload(tmp_path, "Oswald-Bold.ttf")
    font = {"paths": [reg["path"], bold["path"]], "source": "supplied", "license": "banner", "detail": "client brand kit"}
    result = build_ads.build(request(font=font), str(tmp_path / "out"))
    built_in = build_ads.build(request(font={"style": "condensed"}), str(tmp_path / "builtin"))
    assert set_pixels(result) == set_pixels(built_in)
    facts = manifest_of(result)["font"]
    assert facts["files"]["regular"]["weight"] == 400 and facts["files"]["bold"]["weight"] == 700
    assert facts["license"] == "The Banner holds a license for the font"
    assert result["provenance"]["font"]["detail"] == "client brand kit"
    assert not any("one weight" in w for w in result["warnings"])


def test_uploaded_zip_like_a_font_download(tmp_path):
    """A zip shaped like a Google Fonts download: a license, a static/ folder, Mac junk, and a second family."""
    font = font_zip(tmp_path, {
        "OFL.txt": font_file("OFL-ZillaSlab.txt"),
        "README.txt": b"hello",
        "static/ZillaSlab-Bold.ttf": font_file("ZillaSlab-Bold.ttf"),
        "static/ZillaSlab-Regular.ttf": font_file("ZillaSlab-Regular.ttf"),
        "other/SourceSerif4-Regular.ttf": font_file("SourceSerif4-Regular.ttf"),
        "__MACOSX/static/._ZillaSlab-Bold.ttf": b"\x00\x05\x16\x07junk",
        "static/._ZillaSlab-Regular.ttf": b"junk",
    })
    result = build_ads.build(request(font=font), str(tmp_path / "out"))
    facts = manifest_of(result)["font"]
    assert facts["family"] == "Zilla Slab"
    assert facts["files"]["regular"]["file"] == "static/ZillaSlab-Regular.ttf"
    assert facts["files"]["bold"]["file"] == "static/ZillaSlab-Bold.ttf"
    assert set_pixels(result) == set_pixels(build_ads.build(request(font={"style": "slab"}), str(tmp_path / "slab")))
    assert sorted(os.listdir(result["folder"])) == sorted([f["file"] for f in manifest_of(result)["files"]] + ["manifest.json", manifest_of(result)["zip"]])


def test_uploaded_font_bytes_never_land_in_the_output(tmp_path):
    result = build_ads.build(request(font=upload(tmp_path, "Oswald-Bold.ttf")), str(tmp_path / "out"))
    for name in os.listdir(tmp_path / "out"):
        assert not name.startswith(".ad-builder-")
    for root, _, names in os.walk(result["folder"]):
        assert not any(n.lower().endswith((".ttf", ".otf")) for n in names)


def _face(file, family="Brand", weight=400, width=5, italic=False, variable=False):
    return (file, json.dumps(dict(family=family, style="", weight=weight, width=width, italic=italic, variable=variable)).encode())


@pytest.mark.parametrize(
    "faces,regular,bold",
    [
        ([_face("r", weight=400), _face("b", weight=700), _face("l", weight=300), _face("bl", weight=900)], "r", "b"),
        ([_face("r", weight=400), _face("i", weight=400, italic=True), _face("bi", weight=700, italic=True)], "r", "r"),
        ([_face("v", weight=400, variable=True), _face("r", weight=400), _face("b", weight=700)], "r", "b"),
        ([_face("v", weight=400, variable=True)], "v", "v"),
        ([_face("m", weight=500), _face("sb", weight=600)], "m", "sb"),
        ([_face("b", weight=700)], "b", "b"),
        ([_face("i", weight=400, italic=True)], "i", "i"),
        ([_face("cr", family="Brand Cond", width=3), _face("cb", family="Brand Cond", width=3, weight=700),
          _face("nr", width=5)], "nr", "nr"),
        ([_face("a1", family="A"), _face("b1", family="B"), _face("b2", family="B", weight=700)], "b1", "b2"),
        # A condensed family can declare a normal width. The shorter name wins a tie.
        ([_face("cr", family="Brand Condensed"), _face("cb", family="Brand Condensed", weight=700),
          _face("cl", family="Brand Condensed", weight=300), _face("r", family="Brand"), _face("b", family="Brand", weight=700)], "r", "b"),
        # A complete family wins over a longer list of light weights.
        ([_face("t", family="Brand", weight=100), _face("l", family="Brand", weight=300), _face("x", family="Brand", weight=200),
          _face("r", family="Brand Text"), _face("b", family="Brand Text", weight=700)], "r", "b"),
    ],
)
def test_choose_faces(monkeypatch, faces, regular, bold):
    monkeypatch.setattr(build_ads, "font_facts", lambda data: json.loads(data))
    monkeypatch.setattr(build_ads, "_loads", lambda data: True)
    _, got_regular, got_bold = build_ads.choose_faces(faces)
    assert (got_regular["file"], got_bold["file"]) == (regular, bold)


def test_font_facts_reads_the_bundled_fonts():
    facts = build_ads.font_facts(font_file("SourceSerif4-Bold.ttf"))
    assert facts["family"] == "Source Serif 4" and facts["weight"] == 700 and not facts["italic"] and not facts["variable"]
    assert build_ads.font_facts(font_file("Oswald-Regular.ttf"))["weight"] == 400


@pytest.mark.parametrize(
    "name,data,phrase",
    [
        ("brand.woff", b"wOFF\x00\x01\x00\x00" + b"\x00" * 64, "web font (WOFF or WOFF2)"),
        ("brand.woff2", b"wOF2\x00\x01\x00\x00" + b"\x00" * 64, "web font (WOFF or WOFF2)"),
        ("brand.ttf", b"wOF2\x00\x01\x00\x00" + b"\x00" * 64, "web font (WOFF or WOFF2)"),
        ("brand.ttc", b"ttcf\x00\x01\x00\x00" + b"\x00" * 64, "font collection"),
        ("brand.ttf", b"this is not a font", "could not read the font file"),
        ("brand.ttf", b"", "could not read the font file"),
        ("brand.ttf", None, "could not use the uploaded font"),
        ("brand.zip", b"PK\x03\x04 not really a zip", "could not open the font zip"),
    ],
)
def test_bad_font_files_fail_in_plain_words(tmp_path, name, data, phrase):
    if data is None:  # a real font cut short: the header is right, the tables are gone
        data = font_file("Oswald-Regular.ttf")[:300]
    with pytest.raises(build_ads.InputProblem) as problem:
        build_ads.build(request(font=upload(tmp_path, name, data)), str(tmp_path / "out"))
    assert phrase in str(problem.value)
    assert published(tmp_path / "out") == []


@pytest.mark.parametrize(
    "entries,phrase",
    [
        ({"OFL.txt": b"license", "README.md": b"hi"}, "no TTF or OTF font"),
        ({"web/Brand.woff2": b"wOF2....", "web/Brand.woff": b"wOFF...."}, "only web fonts"),
        ({"Brand-Regular.ttf": b"not a font at all"}, "no TTF or OTF font"),
        ({"Brand-Regular.ttf": b"\x00\x01\x00\x00" + b"\x00" * 40}, "could not use the uploaded font"),
    ],
)
def test_zip_with_no_usable_font_fails(tmp_path, entries, phrase):
    with pytest.raises(build_ads.InputProblem) as problem:
        build_ads.build(request(font=font_zip(tmp_path, entries)), str(tmp_path / "out"))
    assert phrase in str(problem.value)
    assert published(tmp_path / "out") == []


def test_zip_with_too_many_files_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(build_ads, "MAX_FONT_ZIP_ENTRIES", 3)
    font = font_zip(tmp_path, {f"f{i}.txt": b"x" for i in range(4)})
    with pytest.raises(build_ads.InputProblem) as problem:
        build_ads.build(request(font=font), str(tmp_path / "out"))
    assert "too many files" in str(problem.value)


def test_missing_font_file(tmp_path):
    font = {"path": str(tmp_path / "nope.ttf"), "source": "supplied", "license": "client"}
    with pytest.raises(build_ads.InputProblem) as problem:
        build_ads.build(request(font=font), str(tmp_path / "out"))
    assert "could not find the font file" in str(problem.value)


def test_uploaded_font_that_cannot_draw_the_copy_fails(tmp_path):
    """Oswald has Latin, Cyrillic, and Vietnamese, but no Greek."""
    font = upload(tmp_path, "Oswald-Regular.ttf")
    with pytest.raises(build_ads.InputProblem) as problem:
        build_ads.build(request(font=font, cta="Καλώς"), str(tmp_path / "out"))
    assert "The Oswald font cannot draw these characters" in str(problem.value)
    assert published(tmp_path / "out") == []
    # The same copy works in the default font, so the check is about the uploaded font.
    assert build_ads.build(request(cta="Καλώς"), str(tmp_path / "ok"))["ok"]


def test_glyph_check_uses_the_weight_that_draws_the_text(tmp_path, monkeypatch):
    """The body is drawn in the regular weight, so a character missing only there is caught."""
    real = build_ads.missing_glyphs
    monkeypatch.setattr(build_ads, "missing_glyphs", lambda text, weight="bold": ["Ж"] if weight == "regular" and "Ж" in text else real(text, weight))
    with pytest.raises(build_ads.InputProblem):
        build_ads.check_glyphs(request(body="Ж body copy"))
    build_ads.check_glyphs(request(cta="Ж"))


def test_uploaded_font_fit_message_gives_a_length_that_fits(tmp_path):
    """The budgets fit the built-in fonts, but an uploaded font can be wider.

    A spec with an inflated call-to-action budget stands in for a wide font: the
    budget no longer fits, so the message must give a length measured in the font.
    """
    spec = copy_module.deepcopy(SPEC)
    for size in spec["sizes"]:
        size["budget"]["cta"] = 99
    cta = "Subscribe to The Baltimore Banner today"
    with pytest.raises(build_ads.FitProblem) as problem:
        build_ads.build(request(font=upload(tmp_path, "SourceSerif4-Bold.ttf"), cta=cta), str(tmp_path / "out"), spec)
    message = str(problem.value)
    n = int(re.search(r"about (\d+) characters", message).group(1))
    assert "call to action" in message and n < len(cta)
    size = next(s for s in spec["sizes"] if f"({s['id']})" in message)
    x, y, width, height = size["cta"]["box"]
    pad = round(height * 0.32)
    assert build_ads.fit_text(cta[:n], [x, y, width - 2 * pad, height - 4], 1, size["cta"]["max_px"], size["cta"]["min_px"], "bold")
    # The default font keeps the sizes.json budget in its messages.
    with pytest.raises(build_ads.FitProblem) as problem:
        build_ads.build(request(cta=cta), str(tmp_path / "default"), spec)
    assert "about 99 characters" in str(problem.value)


def test_fitting_length_never_exceeds_the_budget():
    box = [0, 0, 1000, 100]
    assert build_ads.fitting_length(5, "a b c d e f g h", box, 1, 20, 10, "bold") == 5
    assert build_ads.fitting_length(40, "Supercalifragilistic", [0, 0, 10, 10], 1, 20, 10, "bold") == 40


@pytest.mark.parametrize(
    "font,phrase",
    [
        ({"style": "script"}, "font style must be one of"),
        ({"style": "serif", "path": "f.ttf"}, "either a font style or an uploaded font"),
        ({"path": "f.ttf", "source": "supplied"}, "confirm that the client supplied the font"),
        ({"path": "f.ttf", "source": "supplied", "license": "yes"}, "confirm that the client supplied the font"),
        ({"path": "f.ttf", "source": "found", "license": "client"}, "only a font file that the seller uploads"),
        ({"path": "f.ttf", "license": "client"}, "only a font file that the seller uploads"),
        ({"path": "", "source": "supplied", "license": "client"}, "file path"),
        ({"paths": [], "source": "supplied", "license": "client"}, "file path"),
        ({"path": "a.ttf", "paths": ["b.ttf"], "source": "supplied", "license": "client"}, "file path"),
        ({"paths": ["f.ttf"] * 21, "source": "supplied", "license": "client"}, "at most 20"),
        ({"url": "https://fonts.example/brand.ttf"}, "does not know"),
    ],
)
def test_bad_font_requests(font, phrase):
    with pytest.raises(build_ads.InputProblem) as problem:
        request(font=font)
    assert phrase in str(problem.value)


def test_cli_with_uploaded_zip(tmp_path):
    font = font_zip(tmp_path, {
        "Oswald-Regular.ttf": font_file("Oswald-Regular.ttf"),
        "Oswald-Bold.ttf": font_file("Oswald-Bold.ttf"),
    })
    raw = {
        "advertiser": "Acme",
        "font": {**font, "detail": "client brand kit"},
        "copy": {"headline": {"text": "Hello Baltimore", "source": "supplied"}, "cta": {"text": "Visit", "source": "supplied"}},
    }
    proc = run_cli(tmp_path, raw)
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout)
    assert result["provenance"]["font"] == {
        "source": "supplied", "family": "Oswald", "detail": "client brand kit",
        "license": "The Banner holds a license for the font",
    }


def test_cli_woff_exit_code_and_message(tmp_path):
    raw = {
        "advertiser": "Acme",
        "font": upload(tmp_path, "brand.woff2", b"wOF2" + b"\x00" * 40),
        "copy": {"headline": {"text": "Hello Baltimore", "source": "supplied"}, "cta": {"text": "Visit", "source": "supplied"}},
    }
    proc = run_cli(tmp_path, raw)
    assert proc.returncode == 2
    assert json.loads(proc.stdout)["kind"] == "input"
    assert "web font" in proc.stderr


def test_italic_only_font_warns(tmp_path, monkeypatch):
    real = build_ads.font_facts
    monkeypatch.setattr(build_ads, "font_facts", lambda data: {**real(data), "italic": True})
    result = build_ads.build(request(font=upload(tmp_path, "ZillaSlab-Regular.ttf")), str(tmp_path / "out"))
    assert any("only italic faces" in w for w in result["warnings"])


# ---------------------------------------------------------------- images from the advertiser's website (BBA1-4923)


def raw_found(path, **logo):
    """A raw request whose logo the assistant got from the web, with the seller's rights answer."""
    logo.setdefault("rights", "advertiser_site")
    raw = {
        "advertiser": "Chesapeake Plumbing",
        "copy": {"headline": {"text": "Fast plumbing help", "source": "drafted"}, "cta": {"text": "Call now", "source": "drafted"}},
        "logo": {"path": path, "source": "found", **logo},
    }
    return raw


def test_found_logo_needs_its_url(tmp_path):
    logo = flat_logo(str(tmp_path / "logo.png"))
    with pytest.raises(build_ads.InputProblem) as problem:
        build_ads.normalize_request(raw_found(logo, detail="the advertiser's website"))
    assert "address of the image file" in str(problem.value)


@pytest.mark.parametrize("url", ["ftp://example.com/logo.png", "javascript:alert(1)", "https://", "https://exa mple.com/l.png", 42, "www.example.com/logo.png"])
def test_found_logo_url_must_be_a_web_address(tmp_path, url):
    logo = flat_logo(str(tmp_path / "logo.png"))
    with pytest.raises(build_ads.InputProblem) as problem:
        build_ads.normalize_request(raw_found(logo, url=url))
    assert "must be a web address" in str(problem.value)


def test_found_logo_url_goes_into_provenance_and_manifest(tmp_path):
    logo = flat_logo(str(tmp_path / "logo.png"))
    url = "https://www.example.com/resourcefiles/logo.png?version=2"
    req = build_ads.normalize_request(raw_found(logo, url=url))
    result = build_ads.build(req, str(tmp_path / "out"))
    assert result["provenance"]["logo"] == {
        "source": "found",
        "detail": "from the web",
        "url": url,
        "rights": "the seller confirmed that the image is from the advertiser's own website",
    }
    manifest = json.load(open(os.path.join(result["folder"], "manifest.json")))
    assert manifest["provenance"]["logo"]["url"] == url


def test_supplied_photo_can_name_its_url(tmp_path):
    logo = flat_logo(str(tmp_path / "logo.png"))
    url = "https://www.example.com/hero.jpg"
    photo = {"path": photo_like(str(tmp_path / "p.jpg")), "source": "supplied", "detail": "saved by the seller", "url": url}
    result = build_ads.build(request(logo, photo), str(tmp_path / "out"))
    assert result["provenance"]["photo"]["url"] == url


def test_supplied_logo_has_no_url_by_default(tmp_path):
    result = build_ads.build(request(flat_logo(str(tmp_path / "logo.png"))), str(tmp_path / "out"))
    assert "url" not in result["provenance"]["logo"]


def test_found_webp_logo_works(tmp_path):
    path = str(tmp_path / "logo")  # a web download often has no extension
    Image.open(flat_logo(str(tmp_path / "l.png"))).save(path, "WEBP", lossless=True)
    req = build_ads.normalize_request(raw_found(path, url="https://www.example.com/logo.webp"))
    result = build_ads.build(req, str(tmp_path / "out"))
    manifest = json.load(open(os.path.join(result["folder"], "manifest.json")))
    assert manifest["logo"]["format"] == "WEBP"


def _avif_supported():
    try:
        from PIL import features
        return bool(features.check("avif"))
    except Exception:
        return False


@pytest.mark.skipif(not _avif_supported(), reason="this Pillow cannot read AVIF")
def test_found_avif_logo_works_when_pillow_reads_avif(tmp_path):
    path = str(tmp_path / "logo.avif")
    Image.open(flat_logo(str(tmp_path / "l.png"))).save(path, "AVIF", quality=100)
    req = build_ads.normalize_request(raw_found(path, url="https://www.example.com/logo.avif"))
    result = build_ads.build(req, str(tmp_path / "out"))
    manifest = json.load(open(os.path.join(result["folder"], "manifest.json")))
    assert manifest["logo"]["format"] == "AVIF"


def _ftyp(major, *compatible):
    body = major + b"\x00\x00\x00\x00" + b"".join(compatible)
    return struct.pack(">I", 8 + len(body)) + b"ftyp" + body + b"\x00" * 64


def test_avif_that_pillow_cannot_read_gets_a_named_message(tmp_path, monkeypatch):
    """The workspace has no AVIF reader: Image.open fails as it does on Pillow 8.2."""
    path = _bad(tmp_path, "logo.avif", _ftyp(b"avif", b"mif1", b"avif", b"miaf"))
    real_open = build_ads.Image.open

    def no_avif(fp, *args, **kwargs):
        with open(fp, "rb") as handle:
            if handle.read(12)[4:8] == b"ftyp":
                raise build_ads.Image.UnidentifiedImageError("no AVIF plugin")
        return real_open(fp, *args, **kwargs)

    monkeypatch.setattr(build_ads.Image, "open", no_avif)
    with pytest.raises(build_ads.InputProblem) as problem:
        build_ads.build(request(path), str(tmp_path / "out"))
    assert "AVIF image" in str(problem.value)
    assert "Send it as a PNG or JPG" in str(problem.value)


@pytest.mark.parametrize(
    "head,is_avif",
    [
        (_ftyp(b"avif", b"mif1", b"miaf"), True),
        (_ftyp(b"avis", b"msf1", b"avis"), True),
        (_ftyp(b"mif1", b"mif1", b"avif", b"miaf"), True),
        (_ftyp(b"heic", b"mif1", b"heic"), False),
        (_ftyp(b"mif1", b"mif1", b"heic"), False),
        (_ftyp(b"mif1", b"mif1", b"heix", b"avif"), False),
        (_ftyp(b"isom", b"isom", b"mp41"), False),
        (b"\x89PNG\r\n\x1a\n" + b"\x00" * 64, False),
    ],
)
def test_avif_is_told_apart_from_heic_by_its_brands(head, is_avif):
    assert build_ads.is_avif(head) is is_avif


def test_damaged_avif_gets_a_named_message(tmp_path):
    path = _bad(tmp_path, "logo", _ftyp(b"avif", b"mif1", b"avif") + b"not really an image")
    with pytest.raises(build_ads.InputProblem) as problem:
        build_ads.build(request(path), str(tmp_path / "out"))
    assert "AVIF" in str(problem.value)


@pytest.mark.parametrize(
    "name,data,phrase",
    [
        ("gaylord-hotel-logo.svg", b'<svg width="328" height="42" xmlns="http://www.w3.org/2000/svg"></svg>', "logo from the website is an SVG file"),
        ("logo", b'<svg xmlns="http://www.w3.org/2000/svg"></svg>', "logo from the website is an SVG file"),
        ("logo.pdf", b"%PDF-1.4 ...", "logo from the website is a PDF"),
        ("logo.png", b"\x89PNG\r\n\x1a\n not really a png", "could not open the logo file from the website"),
    ],
)
def test_found_logo_problems_tell_the_seller_to_upload(tmp_path, name, data, phrase):
    req = build_ads.normalize_request(raw_found(_bad(tmp_path, name, data), url="https://www.example.com/logo"))
    with pytest.raises(build_ads.InputProblem) as problem:
        build_ads.build(req, str(tmp_path / "out"))
    message = str(problem.value)
    assert phrase in message
    assert "upload it here" in message
    assert "Send it as" not in message
    assert published(tmp_path / "out") == []


def test_supplied_svg_without_a_size_says_so(tmp_path):
    with pytest.raises(build_ads.InputProblem) as problem:
        build_ads.build(request(_bad(tmp_path, "logo.svg", b"<svg></svg>")), str(tmp_path / "out"))
    assert str(problem.value) == "The logo is an SVG file with no size (no viewBox, width, or height). Send it as a PNG or JPG."


def test_found_logo_needs_the_sellers_rights_answer(tmp_path):
    raw = raw_found(flat_logo(str(tmp_path / "logo.png")), url="https://www.example.com/logo.png")
    del raw["logo"]["rights"]
    with pytest.raises(build_ads.InputProblem) as problem:
        build_ads.normalize_request(raw)
    assert "advertiser's own website" in str(problem.value)
    assert "advertiser_site" in str(problem.value)


def test_found_photo_from_the_advertisers_website_works(tmp_path):
    logo = flat_logo(str(tmp_path / "logo.png"))
    url = "https://www.example.com/resourcefiles/hero-image/lobby.jpg"
    photo = {"path": photo_like(str(tmp_path / "lobby")), "source": "found", "url": url, "rights": "advertiser_approved"}
    result = build_ads.build(request(logo, photo), str(tmp_path / "out"))
    assert result["provenance"]["photo"] == {
        "source": "found",
        "detail": "from the web",
        "url": url,
        "rights": "the seller confirmed that the advertiser approved its use",
    }
    assert any(f.get("photo") == "shown" for f in result["files"])
    manifest = json.load(open(os.path.join(result["folder"], "manifest.json")))
    assert manifest["provenance"]["photo"]["url"] == url


def test_found_photo_problem_tells_the_seller_to_upload(tmp_path):
    photo = {"path": _bad(tmp_path, "hero.svg", b"<svg></svg>"), "source": "found", "url": "https://www.example.com/hero.svg", "rights": "advertiser_site"}
    with pytest.raises(build_ads.InputProblem) as problem:
        build_ads.build(request(flat_logo(str(tmp_path / "logo.png")), photo), str(tmp_path / "out"))
    assert "photo from the website" in str(problem.value)
    assert "upload it here" in str(problem.value)


def test_supplied_image_rights_are_optional_but_checked(tmp_path):
    logo = flat_logo(str(tmp_path / "logo.png"))
    raw = {"advertiser": "A", "copy": {"headline": {"text": "Hi", "source": "drafted"}, "cta": {"text": "Go", "source": "drafted"}},
           "logo": {"path": logo, "source": "supplied", "rights": "maybe"}}
    with pytest.raises(build_ads.InputProblem) as problem:
        build_ads.normalize_request(raw)
    assert "rights must be one of" in str(problem.value)
    raw["logo"]["rights"] = "advertiser_approved"
    assert build_ads.normalize_request(raw)["logo"]["rights"] == "advertiser_approved"


# ---------------------------------------------------------------- SVG logos (BBA1-4932)

SVG_HEAD = '<svg xmlns="http://www.w3.org/2000/svg" '

# Shapes that a Pillow drawing can repeat exactly: (SVG markup, Pillow drawing in viewBox units).
SVG_SCENE = (
    SVG_HEAD + 'viewBox="0 0 300 100" width="300" height="100">'
    '<rect x="10" y="10" width="80" height="80" fill="#C8102E"/>'
    '<circle cx="150" cy="50" r="40" fill="#1F3A5F"/>'
    '<g transform="translate(200 10)"><polygon points="0,80 45,0 90,80" fill="#E8AA54"/></g>'
    '</svg>'
)


def draw_scene(width):
    """The SVG_SCENE shapes, drawn by Pillow at 4x and reduced, `width` pixels wide."""
    k = width / 300 * 4
    big = Image.new("RGBA", (round(300 * k), round(100 * k)), (0, 0, 0, 0))
    draw = ImageDraw.Draw(big)
    draw.rectangle([10 * k, 10 * k, 90 * k, 90 * k], fill=(0xC8, 0x10, 0x2E, 255))
    draw.ellipse([110 * k, 10 * k, 190 * k, 90 * k], fill=(0x1F, 0x3A, 0x5F, 255))
    draw.polygon([(200 * k, 90 * k), (245 * k, 10 * k), (290 * k, 90 * k)], fill=(0xE8, 0xAA, 0x54, 255))
    return big.resize((width, round(width / 3)), Image.BOX)


def mean_difference(a, b):
    """Mean per-channel difference (0-255) of two RGBA images over white."""
    def flat(im):
        bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
        bg.alpha_composite(im.convert("RGBA"))
        return bg.convert("RGB")
    stat = ImageStat.Stat(ImageChops.difference(flat(a), flat(b)))
    return sum(stat.mean) / 3


def svg_file(tmp_path, markup, name="logo.svg"):
    path = tmp_path / name
    path.write_bytes(markup.encode("utf-8") if isinstance(markup, str) else markup)
    return str(path)


def svg_problem(tmp_path, markup, name="logo.svg", found=False):
    path = svg_file(tmp_path, markup, name)
    req = build_ads.normalize_request(raw_found(path, url="https://www.example.com/logo.svg")) if found else request(path)
    with pytest.raises(build_ads.InputProblem) as problem:
        build_ads.build(req, str(tmp_path / "out"))
    assert published(tmp_path / "out") == []
    return str(problem.value)


def test_svg_logo_matches_a_pillow_drawing_of_the_same_shapes(tmp_path):
    image, facts = build_ads.open_image(svg_file(tmp_path, SVG_SCENE), "logo")
    assert image.size == (1200, 400)
    assert facts["format"] == "SVG"
    # Tolerance: the edges are smoothed in slightly different ways.
    assert mean_difference(image, draw_scene(1200)) < 1.0


def test_svg_ad_set_matches_the_ad_set_from_a_png_of_the_logo(tmp_path):
    png = str(tmp_path / "logo.png")
    draw_scene(1200).save(png)
    from_png = build_ads.build(request(png), str(tmp_path / "png"))
    from_svg = build_ads.build(request(svg_file(tmp_path, SVG_SCENE)), str(tmp_path / "svg"))
    for a, b in zip(from_png["files"], from_svg["files"]):
        assert a["size"] == b["size"]
        # Tolerance: the two logos differ only at the smoothed edges, and each ad is
        # then saved at or under the byte limit.
        assert mean_difference(Image.open(a["path"]), Image.open(b["path"])) < 2.0, a["size"]


def test_svg_logo_records_svg_and_the_drawn_size(tmp_path):
    url = "https://www.example.com/brand/logo.svg"
    req = build_ads.normalize_request(raw_found(svg_file(tmp_path, SVG_SCENE), url=url))
    result = build_ads.build(req, str(tmp_path / "out"))
    assert result["provenance"]["logo"] == {
        "source": "found", "detail": "from the web", "url": url, "format": "SVG", "rasterized_pixels": [1200, 400],
        "rights": "the seller confirmed that the image is from the advertiser's own website",
    }
    manifest = json.load(open(os.path.join(result["folder"], "manifest.json")))
    assert manifest["logo"]["format"] == "SVG"
    assert manifest["logo"]["rasterized_pixels"] == [1200, 400]


# The features of the Gaylord Hotels logo (the BBA1-4923 request): fill="none" on the
# root, width and height with a viewBox, and filled paths of absolute M, L, H, V, C,
# and Z commands, with letter holes made by outlines that run the other way.
GAYLORD_LIKE = (
    '<svg width="328" height="42" viewBox="0 0 328 42" fill="none" xmlns="http://www.w3.org/2000/svg">'
    '<path d="M20 2C31 2 40 11 40 21C40 31 31 40 20 40C9 40 0 31 0 21C0 11 9 2 20 2Z'
    'M20 10C14 10 9 15 9 21C9 27 14 32 20 32C26 32 31 27 31 21C31 15 26 10 20 10Z" fill="#E8AA54"/>'
    '<path d="M60 2H80V10H68V17H78V25H68V40H60V2Z" fill="#E8AA54"/>'
    '<path d="M100 2L120 40H110L100 20L90 40H80L100 2Z" fill="#E8AA54"/>'
    '</svg>'
)


def test_gaylord_like_svg_draws_its_letter_holes(tmp_path):
    image, _ = build_ads.open_image(svg_file(tmp_path, GAYLORD_LIKE), "logo")
    k = image.width / 328
    assert image.size == (1200, round(42 * k))
    assert image.getpixel((round(20 * k), round(21 * k)))[3] == 0  # the hole of the "O"
    ring = image.getpixel((round(4 * k), round(21 * k)))
    assert ring[3] == 255 and ring[:3] == (0xE8, 0xAA, 0x54)
    assert image.getpixel((round(64 * k), round(30 * k)))[:3] == (0xE8, 0xAA, 0x54)  # the stem of the "F"
    assert image.getpixel((round(74 * k), round(30 * k)))[3] == 0  # beside the stem
    result = build_ads.build(request(svg_file(tmp_path, GAYLORD_LIKE)), str(tmp_path / "out"))
    assert len(result["files"]) == 5


@pytest.mark.skipif(not os.environ.get("AD_BUILDER_GAYLORD_SVG"), reason="set AD_BUILDER_GAYLORD_SVG to a saved copy of the Gaylord Hotels logo")
def test_real_gaylord_logo(tmp_path):
    """The Gaylord Hotels logo is not in the repo (the brand's terms are not clear), so this test needs a local copy."""
    path = os.environ["AD_BUILDER_GAYLORD_SVG"]
    image, facts = build_ads.open_image(path, "logo")
    assert facts["format"] == "SVG" and image.size == (1200, 154)
    alpha = image.getchannel("A")
    coverage = sum(alpha.histogram()[128:]) / (image.width * image.height)
    # cairosvg covers 0.143 of this image (measured 2026-11-12). Pillow fills edge samples, so ours is a little bolder.
    assert 0.135 < coverage < 0.155, coverage
    result = build_ads.build(request(path), str(tmp_path / "out"))
    assert build_ads.parse_hex(json.load(open(os.path.join(result["folder"], "manifest.json")))["colors"]["accent"], "a") \
        == pytest.approx((0xE8, 0xAA, 0x54), abs=12)


@pytest.mark.parametrize(
    "markup",
    [
        # Illustrator: a comment first, the SVG 1.1 DOCTYPE, plain-text entities, and a class rule.
        '<?xml version="1.0" encoding="utf-8"?>\n<!-- Generator: Adobe Illustrator 24.0.0 -->\n'
        '<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" "http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd" [\n'
        '\t<!ENTITY ns_extend "http://ns.adobe.com/Extensibility/1.0/">\n\t<!ENTITY ns_ai "http://ns.adobe.com/AdobeIllustrator/10.0/">\n]>\n'
        '<svg version="1.1" xmlns:x="&ns_extend;" xmlns:i="&ns_ai;" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" '
        'style="enable-background:new 0 0 100 100;"><style type="text/css">.st0{fill:#1F3A5F;}</style>'
        '<polygon class="st0" points="50,5 95,95 5,95 "/></svg>',
        # Figma: a clip path that covers the whole drawing.
        SVG_HEAD + 'width="100" height="100" viewBox="0 0 100 100" fill="none"><g clip-path="url(#clip0)">'
        '<path d="M10 10h80v80H10z" fill="#C8102E"/></g><defs><clipPath id="clip0"><rect width="100" height="100" fill="white"/>'
        '</clipPath></defs></svg>',
        # Strokes, arcs with compact flags, quadratic curves, and opacity.
        SVG_HEAD + 'viewBox="0 0 100 100"><path d="M10 50a20 20 0 1140 0" stroke="#000" stroke-width="4" fill="none"/>'
        '<path d="M50 90q20-40 40 0z" fill="red" opacity="0.5"/><line x1="0" y1="0" x2="100" y2="100" stroke="blue"/></svg>',
        # Editor data in other name spaces, and an unused gradient in defs.
        SVG_HEAD + 'xmlns:sodipodi="http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd" viewBox="0 0 10 10">'
        '<sodipodi:namedview pagecolor="#fff"/><defs><linearGradient id="g"><stop offset="0"/></linearGradient></defs>'
        '<rect width="10" height="5" fill="#000"/></svg>',
    ],
)
def test_common_svg_exports_work(tmp_path, markup):
    result = build_ads.build(request(svg_file(tmp_path, markup)), str(tmp_path / "out"))
    assert len(result["files"]) == 5


def test_svg_in_utf16_and_without_an_svg_name(tmp_path):
    path = svg_file(tmp_path, "﻿".encode("utf-16-le") + SVG_SCENE.encode("utf-16-le"), name="logo")
    image, facts = build_ads.open_image(path, "logo")
    assert facts["format"] == "SVG" and mean_difference(image, draw_scene(1200)) < 1.0


def test_svgz_works_with_or_without_its_name(tmp_path):
    import gzip

    for name in ("logo.svgz", "download"):
        image, facts = build_ads.open_image(svg_file(tmp_path, gzip.compress(SVG_SCENE.encode()), name), "logo")
        assert facts["format"] == "SVG" and mean_difference(image, draw_scene(1200)) < 1.0


def test_svgz_bomb_is_refused(tmp_path):
    import gzip

    bomb = gzip.compress(SVG_HEAD.encode() + b'viewBox="0 0 1 1">' + b" " * 6_000_000 + b"</svg>")
    assert len(bomb) < 20_000
    message = svg_problem(tmp_path, bomb, "logo.svgz")
    assert "too large when unpacked" in message


def test_damaged_svgz_is_named(tmp_path):
    assert "could not read" in svg_problem(tmp_path, b"\x1f\x8b\x08\x00 not really gzip", "logo.svgz")


@pytest.mark.parametrize(
    "markup,phrase",
    [
        # External references: refused, never fetched.
        (SVG_HEAD + 'viewBox="0 0 10 10"><image href="https://example.com/x.png" width="10" height="10"/></svg>', "embedded picture"),
        (SVG_HEAD + 'xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 10 10"><use xlink:href="https://example.com/a.svg#b"/></svg>', "reused shape"),
        (SVG_HEAD + 'viewBox="0 0 10 10"><style>@import url(https://example.com/a.css);</style><rect width="9" height="9"/></svg>', "style sheet rule"),
        (SVG_HEAD + 'viewBox="0 0 10 10"><rect width="9" height="9" fill="url(https://example.com/a.svg#g)"/></svg>', "gradient or a pattern"),
        (SVG_HEAD + 'viewBox="0 0 10 10"><rect width="9" height="9" clip-path="url(https://example.com/a.svg#c)"/></svg>', "clip path it cannot read"),
        # XML entities and document types.
        ('<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">]>'
         + SVG_HEAD + 'viewBox="0 0 10 10"><desc>&b;</desc><rect width="9" height="9"/></svg>', "entity declarations"),
        ('<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
         + SVG_HEAD + 'viewBox="0 0 10 10"><desc>&xxe;</desc><rect width="9" height="9"/></svg>', "entity declarations"),
        ('<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY % p SYSTEM "https://example.com/x.dtd"> %p;]>'
         + SVG_HEAD + 'viewBox="0 0 10 10"><rect width="9" height="9"/></svg>', "entity declarations"),
        # Sizes.
        (SVG_HEAD + 'viewBox="0 0 1e12 1e12"><rect width="9" height="9"/></svg>', "viewBox it cannot read"),
        (SVG_HEAD + 'viewBox="0 0 100000 1"><rect width="9" height="1"/></svg>', "long and thin"),
        (SVG_HEAD + 'width="100%" height="100%"><rect width="9" height="9"/></svg>', "no size"),
        (SVG_HEAD + 'viewBox="0 0 10 10">' + "<g>" * 70 + '<rect width="9" height="9"/>' + "</g>" * 70 + "</svg>", "nested too deeply"),
        (SVG_HEAD + 'viewBox="0 0 10 10">' + "<g/>" * 10_001 + "</svg>", "too many parts"),
        # Features the renderer does not draw.
        (SVG_HEAD + 'viewBox="0 0 10 10"><text x="0" y="9">Acme</text></svg>', "font may be missing"),
        (SVG_HEAD + 'viewBox="0 0 10 10"><defs><linearGradient id="g"/></defs><rect width="9" height="9" fill="url(#g)"/></svg>', "gradient"),
        (SVG_HEAD + 'viewBox="0 0 10 10"><rect width="9" height="9" filter="url(#f)"/></svg>', "filter effect"),
        (SVG_HEAD + 'viewBox="0 0 10 10"><rect width="9" height="9" style="mask:url(#m)"/></svg>', "a mask"),
        (SVG_HEAD + 'viewBox="0 0 10 10"><path d="M0 5H10" stroke="#000" stroke-dasharray="2 1"/></svg>', "dashed lines"),
        (SVG_HEAD + 'viewBox="0 0 10 10"><blink/></svg>', "a part it does not know"),
        (SVG_HEAD + 'viewBox="0 0 10 10"><style>g rect{fill:red}</style><rect width="9" height="9"/></svg>', "selector"),
        (SVG_HEAD + 'viewBox="0 0 10 10"><path d="M0 0 L 5 Q"/></svg>', "path it cannot read"),
        (SVG_HEAD + 'viewBox="0 0 10 10"><rect width="9" height="9" fill="#nothex"/></svg>', "color it cannot read"),
        # Nothing to draw, and not SVG at all.
        (SVG_HEAD + 'viewBox="0 0 10 10" fill="none"><rect width="9" height="9"/></svg>', "nothing to draw"),
        ('<?xml version="1.0"?><html><body/></html>', "not an SVG image"),
        (SVG_HEAD + 'viewBox="0 0 10 10"><rect width="9" height="9"></svg>', "could not read"),
    ],
)
def test_svg_that_cannot_be_drawn_safely_is_refused_in_plain_words(tmp_path, monkeypatch, markup, phrase):
    import socket

    def no_network(*args, **kwargs):
        raise AssertionError("the SVG renderer tried to use the network")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket, "getaddrinfo", no_network)
    message = svg_problem(tmp_path, markup)
    assert phrase in message
    assert message.startswith("The logo is") or message.startswith("I could not")
    assert message.endswith("Send it as a PNG or JPG.")


def test_svg_detail_and_work_limits(tmp_path, monkeypatch):
    monkeypatch.setattr(build_ads, "MAX_SVG_POINTS", 100)
    assert "too much detail" in svg_problem(tmp_path, SVG_SCENE)
    monkeypatch.setattr(build_ads, "MAX_SVG_POINTS", 2_000_000)
    monkeypatch.setattr(build_ads, "MAX_SVG_WORK", 1_000_000)
    assert "reasonable time" in svg_problem(tmp_path, SVG_SCENE)


def test_huge_svg_width_and_height_still_draw_at_the_fixed_size(tmp_path):
    markup = SVG_HEAD + 'width="1000000000" height="500000000"><rect width="500000000" height="500000000" fill="#000"/></svg>'
    image, facts = build_ads.open_image(svg_file(tmp_path, markup), "logo")
    assert image.size == (1200, 600)


def test_found_svg_that_cannot_be_drawn_tells_the_seller_to_upload(tmp_path):
    markup = SVG_HEAD + 'viewBox="0 0 10 10"><text>Acme</text></svg>'
    message = svg_problem(tmp_path, markup, found=True)
    assert message.startswith("The logo from the website is an SVG file with text")
    assert message.endswith("save the logo as a PNG or JPG and upload it here.")


def test_svg_photo_is_still_refused(tmp_path):
    logo = flat_logo(str(tmp_path / "logo.png"))
    photo = {"path": svg_file(tmp_path, SVG_SCENE, "photo.svg"), "source": "supplied"}
    with pytest.raises(build_ads.InputProblem) as problem:
        build_ads.build(request(logo, photo), str(tmp_path / "out"))
    assert "drawing, not a photo" in str(problem.value)


# ---------------------------------------------------------------- SVG input limits (security review, 2026-11-18)


def _entity_bomb(external_id, value_len, refs):
    return (
        f'<!DOCTYPE svg{external_id} [\n<!ENTITY a "{"A" * value_len}">\n]>\n'
        + SVG_HEAD + 'viewBox="0 0 10 10"><desc>' + "&a;" * refs + '</desc><rect width="9" height="9"/></svg>'
    ).encode()


@pytest.mark.parametrize("external_id", ["", ' SYSTEM ">"', " PUBLIC \"-//x>y//EN\" 'z>w'"])
def test_svg_entity_expansion_is_limited(tmp_path, monkeypatch, external_id):
    """Plain-text entities used many times: the filled-in text is capped. A '>' in the
    external id must not hide the entity declarations from the check."""
    monkeypatch.setattr(build_ads, "MAX_SVG_BYTES", 200_000)
    message = svg_problem(tmp_path, _entity_bomb(external_id, 1000, 300))
    assert "too large to draw safely" in message


def test_svg_entities_are_filled_in_by_the_script(tmp_path):
    """The parser never sees the document type: a used entity still works."""
    markup = (
        '<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" "http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd" [\n'
        '<!ENTITY ns_svg "http://www.w3.org/2000/svg">\n<!ENTITY red "#C8102E">\n]>\n'
        '<svg xmlns="&ns_svg;" viewBox="0 0 10 10"><rect width="10" height="10" fill="&red;"/></svg>'
    )
    image, facts = build_ads.open_image(svg_file(tmp_path, markup), "logo")
    assert facts["format"] == "SVG"
    assert image.getpixel((image.width // 2, image.height // 2))[:3] == (0xC8, 0x10, 0x2E)


@pytest.mark.parametrize(
    "decl",
    [
        "<!ENTITY q 'say \"hi\"'>",  # a quote could close an attribute when filled in
        '<!ENTITY a "x"><!ELEMENT svg ANY>',  # another kind of declaration
        '<!ENTITY a "x"> <!-- unclosed',
    ],
)
def test_svg_document_type_other_than_plain_entities_is_refused(tmp_path, decl):
    markup = f"<!DOCTYPE svg [{decl}]>" + SVG_HEAD + 'viewBox="0 0 10 10"><rect width="9" height="9"/></svg>'
    message = svg_problem(tmp_path, markup.encode())
    assert "document type" in message or "entity declarations" in message


def test_svg_element_limit_stops_the_parser_early(tmp_path):
    """Too many elements is found while parsing: the malformed end of the file is never reached."""
    markup = SVG_HEAD + 'viewBox="0 0 10 10">' + "<g/>" * (build_ads.MAX_SVG_ELEMENTS + 5) + "<broken"
    assert "too many parts" in svg_problem(tmp_path, markup.encode())


def test_svg_depth_limit_stops_the_parser_early(tmp_path):
    markup = SVG_HEAD + 'viewBox="0 0 10 10">' + "<g>" * (build_ads.MAX_SVG_DEPTH + 5) + "<broken"
    assert "nested too deeply" in svg_problem(tmp_path, markup.encode())


def test_svgz_with_trailing_data_is_refused(tmp_path):
    import gzip
    data = gzip.compress(SVG_SCENE.encode()) + b"trailing bytes"
    assert "could not read" in svg_problem(tmp_path, data, "logo.svgz")


def test_svgz_cut_off_is_refused(tmp_path):
    import gzip
    data = gzip.compress(SVG_SCENE.encode())[:-8]  # no gzip trailer
    assert "could not read" in svg_problem(tmp_path, data, "logo.svgz")


@pytest.mark.parametrize("encoding", ["rot13", "utf-7", "utf-16"])
def test_svg_with_an_unusual_declared_encoding_is_refused(tmp_path, encoding):
    markup = f'<?xml version="1.0" encoding="{encoding}"?>' + SVG_SCENE
    assert "could not read" in svg_problem(tmp_path, markup.encode())


def test_svg_utf16_lone_surrogate_is_refused_cleanly(tmp_path):
    data = (b"\xff\xfe" + (SVG_HEAD + 'viewBox="0 0 10 10"><desc>').encode("utf-16-le") + b"\x00\xd8"
            + '</desc><rect width="9" height="9"/></svg>'.encode("utf-16-le"))
    assert "could not read" in svg_problem(tmp_path, data)


@pytest.mark.parametrize(
    "body",
    [
        "<![CDATA[&x;]><image href=\"https://example.invalid/x.png\" width=\"9\" height=\"9\"/><![CDATA[ignored]]>",
        "<?p &x;><image href=\"https://example.invalid/x.png\" width=\"9\" height=\"9\"/><?p ignored?>",
        "<!-- &x;-><image href=\"https://example.invalid/x.png\" width=\"9\" height=\"9\"/><!-- ignored -->",
    ],
)
def test_svg_entities_are_not_filled_in_where_the_parser_would_not(tmp_path, body):
    """An entity value must not close a CDATA section, a processing instruction, or a
    comment and turn the hidden text into markup."""
    for value in ("]", "?", "-"):
        markup = (f'<!DOCTYPE svg [<!ENTITY x "{value}">]>' + SVG_HEAD + 'viewBox="0 0 10 10">'
                  + body + '<rect width="9" height="9"/></svg>')
        try:
            image, _ = build_ads.open_image(svg_file(tmp_path, markup), "logo")
        except build_ads.InputProblem as problem:
            assert "embedded picture" not in str(problem)
            continue
        assert image.getchannel("A").getbbox() is not None


def test_svg_hidden_markup_stays_hidden_with_a_url_safe_value(tmp_path):
    """With the tokenizer, a reference inside CDATA is left as text even for an allowed value."""
    markup = ('<!DOCTYPE svg [<!ENTITY x "abc">]>' + SVG_HEAD + 'viewBox="0 0 10 10">'
              '<desc><![CDATA[&x; <image href="https://example.invalid/x.png"/>]]></desc><rect width="9" height="9" fill="#C8102E"/></svg>')
    image, facts = build_ads.open_image(svg_file(tmp_path, markup), "logo")
    assert facts["format"] == "SVG"


@pytest.mark.parametrize("name", ["amp", "lt", "quot"])
def test_svg_built_in_entities_cannot_be_redefined(tmp_path, name):
    markup = f'<!DOCTYPE svg [<!ENTITY {name} "x">]>' + SVG_HEAD + 'viewBox="0 0 10 10"><rect width="9" height="9"/></svg>'
    assert "entity declarations" in svg_problem(tmp_path, markup.encode())


def test_svg_element_limit_applies_before_the_element_is_built(monkeypatch):
    built = []
    real_start = build_ads.ElementTree.TreeBuilder.start

    class Counting(build_ads.ElementTree.TreeBuilder):
        def start(self, tag, attrs):
            built.append(tag)
            return real_start(self, tag, attrs)

    monkeypatch.setattr(build_ads.ElementTree, "TreeBuilder", Counting)
    text = SVG_HEAD + 'viewBox="0 0 10 10">' + "<g/>" * 50_000 + "</svg>"
    with pytest.raises(build_ads._SvgRefused):
        build_ads._parse_svg(text)
    assert len(built) == build_ads.MAX_SVG_ELEMENTS


@pytest.mark.parametrize("unit", ['<"', "<'a", '<a b="x"', "<!--x--><?p?>"])
def test_svg_entity_fill_in_time_grows_in_step_with_the_length(unit):
    """Unclosed tags and quotes must not make the fill-in scan the rest of the file again and again."""
    import time
    head = '<!DOCTYPE svg [<!ENTITY a "x">]>' + SVG_HEAD + 'viewBox="0 0 10 10">'
    text = (head + unit * 1_000_000)[:build_ads.MAX_SVG_BYTES]
    started = time.perf_counter()
    try:
        build_ads._resolve_doctype(text)
    except build_ads._SvgRefused:
        pass
    assert time.perf_counter() - started < 10


def test_svg_entity_fill_in_keeps_raw_parts_and_fills_values():
    fill = build_ads._fill_entities
    expand = lambda m: {"a": "X"}.get(m.group(1), m.group(0))
    assert fill('<p q="&a;>&a;" r=\'&a;\'>&a;</p>', expand) == '<p q="X>X" r=\'X\'>X</p>'
    assert fill("<!-- &a; --><![CDATA[&a;]]><?pi &a;?>&a;", expand) == "<!-- &a; --><![CDATA[&a;]]><?pi &a;?>X"
    assert fill('<p q="&a;', expand) == '<p q="&a;'
    assert fill("&amp;&a;", expand) == "&amp;X"


def test_svg_document_type_with_many_comments_is_checked_quickly():
    import time
    text = "<!DOCTYPE svg [" + "<!---->" * 600_000 + "]>" + SVG_HEAD + "/>"
    started = time.perf_counter()
    try:
        build_ads._resolve_doctype(text)
    except build_ads._SvgRefused:
        pass
    assert time.perf_counter() - started < 10
