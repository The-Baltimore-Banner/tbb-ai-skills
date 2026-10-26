"""Tests for skills/ad-builder/scripts/build_ads.py.

Every test logo and photo is generated here. The repo holds no client assets.
"""

import importlib.util
import io
import copy as copy_module
import json
import os
import random
import subprocess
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


def request(logo_path=None, photo=None, **copy_overrides):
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
def test_common_15_character_calls_to_action_fit_every_size(tmp_path, cta, with_photo):
    """The 728x90 and 320x50 buttons are wide enough for a common 15-character call to action."""
    photo = photo_like(str(tmp_path / "photo.jpg")) if with_photo else None
    result = build_ads.build(request(None, photo, cta=cta), str(tmp_path / "out"))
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


def test_photo_with_copy_at_the_drafting_budgets(tmp_path):
    """Copy drafted to the smallest budgets in sizes.json fits beside the photo in every size."""
    headline = "Fast, friendly plumbing help across Baltimore"
    short = "Need a plumber in Baltimore?"
    body = "Repairs, installs, and 24/7 emergency service from licensed local plumbing pros."
    cta = "Book a visit"
    assert (len(headline), len(short), len(body), len(cta)) == (45, 28, 80, 12)
    photo = photo_like(str(tmp_path / "photo.jpg"))
    req = request(None, photo, headline=headline, short_headline=short, body=body, cta=cta)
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
        ({"path": "p.jpg", "source": "found", "detail": "https://example.com/p.jpg"}, "only a photo that the seller uploads"),
        ({"path": "p.jpg", "source": "drafted"}, "only a photo that the seller uploads"),
        ({"path": "p.jpg"}, "only a photo that the seller uploads"),
        ({"path": "", "source": "supplied"}, "file path"),
        ({"path": "p.jpg", "source": "supplied", "focus": "middle"}, "focus must be one of"),
        ({"path": "p.jpg", "source": "supplied", "url": "x"}, "does not know"),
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
