"""Tests for skills/ad-builder/scripts/build_ads.py.

Every test logo is generated here. The repo holds no client assets.
"""

import importlib.util
import io
import json
import os
import random
import subprocess
import sys

import pytest
from PIL import Image, ImageDraw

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


def request(logo_path=None, **copy_overrides):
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
    import zipfile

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
    image, _ = build_ads.load_logo(flat_logo(str(tmp_path / "l.png")))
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
