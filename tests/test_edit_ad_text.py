"""Tests for edit_ad_text.py on the Santa's Streetcar 2025 fixtures (BBA1-5055).

The generated test set, which the defaults were not tuned on, is in
test_edit_ad_text_generated.py.
"""

import hashlib
import importlib.util
import json
import os
import re
import shutil

import pytest
from PIL import Image, ImageChops, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "ad-builder", "scripts")
FIXTURES = os.path.join(ROOT, "tests", "fixtures", "ad-edits", "santas-streetcar-2025")

spec = importlib.util.spec_from_file_location("edit_ad_text", os.path.join(SCRIPTS, "edit_ad_text.py"))
edit_ad_text = importlib.util.module_from_spec(spec)
spec.loader.exec_module(edit_ad_text)

SIZES = ("970x250", "300x600", "728x90", "300x250", "320x50")
MADE = ("970x250", "300x600", "728x90")


def ad_path(size):
    return os.path.join(FIXTURES, f"santas-streetcar-2025-{size}.png")


def edits_path(which, size):
    return os.path.join(FIXTURES, f"edits-{which}", f"{size}.json")


def write_edits(tmp_path, data, name="edits.json"):
    path = tmp_path / name
    path.write_text(json.dumps(data))
    return str(path)


def load(which, size):
    with open(edits_path(which, size), encoding="utf-8") as handle:
        return json.load(handle)


def files_in(folder):
    return sorted(os.listdir(folder)) if os.path.isdir(folder) else []


def outside_count(original_path, edited_path, boxes):
    """An independent count of changed pixels outside the boxes (not the script's own function)."""
    a = Image.open(original_path)
    b = Image.open(edited_path)
    assert a.size == b.size and a.mode == b.mode
    pa, pb = a.load(), b.load()
    count = 0
    for y in range(a.height):
        for x in range(a.width):
            if pa[x, y] != pb[x, y] and not any(x0 <= x <= x1 and y0 <= y <= y1 for x0, y0, x1, y1 in boxes):
                count += 1
    return count


# ---------------------------------------------------------------- fixtures

def test_fixture_files_match_source_md():
    with open(os.path.join(FIXTURES, "SOURCE.md"), encoding="utf-8") as handle:
        table = dict(re.findall(r"\| (santas-streetcar-2025-\S+\.png) \|.*\| ([0-9a-f]{64}) \|", handle.read()))
    assert len(table) == 5
    for name, digest in table.items():
        with open(os.path.join(FIXTURES, name), "rb") as handle:
            assert hashlib.sha256(handle.read()).hexdigest() == digest, name


@pytest.mark.parametrize("which", ["december", "november"])
@pytest.mark.parametrize("size", SIZES)
def test_edit_files_use_the_boxes_that_the_lines_command_finds(which, size):
    """The assistant writes edits files from the boxes of the lines command, not from boxes measured by hand."""
    image, _ = edit_ad_text.load_ad(ad_path(size))
    ad = edit_ad_text.Ad(image)
    boxes = [tuple(line["box"]) for line in load(which, size)["lines"]]
    x0 = min(b[0] for b in boxes) - 3
    y0 = min(b[1] for b in boxes) - 3
    x1 = max(b[2] for b in boxes) + 3
    y1 = max(b[3] for b in boxes) + 3
    _, found = edit_ad_text.find_lines(ad, (x0, y0, x1, y1))
    for box in boxes:
        assert box in found, (size, box, found)


# ---------------------------------------------------------------- the sizes that are made

@pytest.mark.parametrize("which", ["december", "november"])
@pytest.mark.parametrize("size", MADE)
def test_edit_changes_nothing_outside_the_boxes(tmp_path, which, size):
    result = edit_ad_text.edit(ad_path(size), edits_path(which, size), str(tmp_path))
    assert result["ok"] and result["pixels_changed_outside_boxes"] == 0
    with open(result["manifest"], encoding="utf-8") as handle:
        manifest = json.load(handle)
    # Checked again here, without the script's own function.
    assert outside_count(ad_path(size), result["edited"], manifest["changed_boxes"]) == 0
    original = Image.open(ad_path(size))
    edited = Image.open(result["edited"])
    assert edited.size == original.size and edited.mode == original.mode
    assert edited.format == "PNG"
    assert manifest["pixels_changed_inside_boxes"] > 0
    assert os.path.isfile(result["before_after"])


@pytest.mark.parametrize("which", ["december", "november"])
@pytest.mark.parametrize("size", MADE)
def test_manifest_records_each_edit_and_the_original(tmp_path, which, size):
    result = edit_ad_text.edit(ad_path(size), edits_path(which, size), str(tmp_path))
    with open(result["manifest"], encoding="utf-8") as handle:
        manifest = json.load(handle)
    with open(ad_path(size), "rb") as handle:
        assert manifest["original"]["sha256"] == hashlib.sha256(handle.read()).hexdigest()
    with open(result["edited"], "rb") as handle:
        assert manifest["edited"]["sha256"] == hashlib.sha256(handle.read()).hexdigest()
    edits = load(which, size)
    assert manifest["requested_by"] == edits["requested_by"]
    wanted = {i + 1: line.get("new") for i, line in enumerate(edits["lines"])}
    assert {line["line"]: line["new"] for line in manifest["lines"]} == wanted
    assert {item["line"] for item in manifest["read_back"]} == {n for n, new in wanted.items() if new}
    assert manifest["glyphs"] and all(g["method"] in ("ad", "turned", "font") for g in manifest["glyphs"])
    assert manifest["edited"]["over_limit"] == (manifest["edited"]["bytes"] > 50_000)


def test_december_970x250_uses_the_ads_own_glyphs_a_turned_6_and_one_font_glyph(tmp_path):
    result = edit_ad_text.edit(ad_path("970x250"), edits_path("december", "970x250"), str(tmp_path))
    with open(result["manifest"], encoding="utf-8") as handle:
        glyphs = json.load(handle)["glyphs"]
    methods = {(g["char"], g["method"]) for g in glyphs}
    assert ("9", "turned") in methods
    assert ("5", "font") in methods
    assert sum(1 for g in glyphs if g["method"] == "font") == 1


def test_the_same_edit_gives_the_same_file(tmp_path):
    a = edit_ad_text.edit(ad_path("728x90"), edits_path("december", "728x90"), str(tmp_path / "a"))
    b = edit_ad_text.edit(ad_path("728x90"), edits_path("december", "728x90"), str(tmp_path / "b"))
    with open(a["edited"], "rb") as fa, open(b["edited"], "rb") as fb:
        assert fa.read() == fb.read()


def test_byte_limit_is_reported_not_enforced(tmp_path):
    result = edit_ad_text.edit(ad_path("970x250"), edits_path("december", "970x250"), str(tmp_path / "a"))
    assert result["over_limit"] and any("over the 50,000-byte limit" in w for w in result["warnings"])
    roomy = edit_ad_text.edit(ad_path("970x250"), edits_path("december", "970x250"), str(tmp_path / "b"), limit=10_000_000)
    assert not roomy["over_limit"]


# ---------------------------------------------------------------- known limits on the fixtures

@pytest.mark.parametrize("which", ["december", "november"])
def test_300x250_is_refused_by_the_self_check(tmp_path, which):
    """At 7 pixels the script cannot confirm that a 2 is not a 3, so it refuses (README "Known limits")."""
    with pytest.raises(edit_ad_text.EditRefused, match="looks more like"):
        edit_ad_text.edit(ad_path("300x250"), edits_path(which, "300x250"), str(tmp_path))
    assert not os.listdir(tmp_path) if os.path.isdir(tmp_path) else True


@pytest.mark.parametrize("which", ["december", "november"])
def test_320x50_is_refused_because_its_letters_run_together(tmp_path, which):
    with pytest.raises(edit_ad_text.InputProblem, match="separate shapes"):
        edit_ad_text.edit(ad_path("320x50"), edits_path(which, "320x50"), str(tmp_path))


# ---------------------------------------------------------------- refusals

def test_refuses_a_box_on_the_photo(tmp_path):
    data = {"requested_by": "test", "lines": [{"box": [60, 120, 140, 140], "text": "PHOTO", "new": "OTHER"}]}
    with pytest.raises(edit_ad_text.EditRefused):
        edit_ad_text.edit(ad_path("970x250"), write_edits(tmp_path, data), str(tmp_path / "out"))
    assert not (tmp_path / "out").exists() or not os.listdir(tmp_path / "out")


def test_refuses_a_box_that_reaches_the_candy_cane(tmp_path):
    """Negative control: the same line with its own box is accepted (test_edit_changes_nothing_outside_the_boxes)."""
    data = load("december", "300x600")
    data["lines"][1]["box"] = [109, 469, 240, 479]  # "SAT., DEC." stretched into the candy cane on its right
    with pytest.raises(edit_ad_text.EditRefused):
        edit_ad_text.edit(ad_path("300x600"), write_edits(tmp_path, data), str(tmp_path / "out"))


def test_refuses_new_text_that_would_cover_the_candy_canes(tmp_path):
    data = load("december", "300x600")
    data["lines"][2]["new"] = "5, 12, 19, 26, 27, 28."
    with pytest.raises(edit_ad_text.FitProblem):
        edit_ad_text.edit(ad_path("300x600"), write_edits(tmp_path, data), str(tmp_path / "out"))


def test_missing_punctuation_is_refused_by_name(tmp_path):
    data = load("december", "970x250")
    data["lines"][2]["new"] = "5, 12, 19!"
    with pytest.raises(edit_ad_text.EditRefused, match="'!'"):
        edit_ad_text.edit(ad_path("970x250"), write_edits(tmp_path, data), str(tmp_path / "out"))


@pytest.mark.parametrize("fmt,extension", [("WEBP", "webp"), ("GIF", "gif"), ("BMP", "bmp")])
def test_refuses_files_that_are_not_png(tmp_path, fmt, extension):
    path = tmp_path / f"ad.{extension}"
    Image.open(ad_path("970x250")).convert("RGB").save(path, fmt)
    with pytest.raises(edit_ad_text.EditRefused, match="not a PNG"):
        edit_ad_text.edit(str(path), edits_path("december", "970x250"), str(tmp_path / "out"))


def test_refuses_a_16_bit_png(tmp_path):
    path = tmp_path / "ad.png"
    Image.new("I;16", (970, 250), 1000).save(path)
    with pytest.raises(edit_ad_text.EditRefused, match="color format"):
        edit_ad_text.edit(str(path), edits_path("december", "970x250"), str(tmp_path / "out"))


def test_refuses_text_at_the_top_edge(tmp_path):
    image = Image.new("RGB", (200, 60), (9, 61, 63))
    ImageDraw.Draw(image).rectangle((40, 0, 80, 8), fill=(255, 255, 255))
    path = tmp_path / "ad.png"
    image.save(path)
    data = {"requested_by": "test", "lines": [{"box": [40, 0, 80, 8], "text": "I", "new": "1"}]}
    with pytest.raises(edit_ad_text.EditRefused, match="edge"):
        edit_ad_text.edit(str(path), write_edits(tmp_path, data), str(tmp_path / "out"))


def test_a_font_without_the_character_cannot_draw_it():
    """A font draws its "missing character" box for a character it lacks; that is not a glyph."""
    fonts = os.path.join(ROOT, "skills", "ad-builder", "assets", "fonts")
    for name in sorted(os.listdir(fonts)):
        if name.endswith(".ttf"):
            path = os.path.join(fonts, name)
            assert edit_ad_text.render_char(path, "\ue123", 12) is None, name
            assert edit_ad_text.render_char(path, "5", 12) is not None, name


def test_refuses_a_jpeg(tmp_path):
    path = tmp_path / "ad.jpg"
    Image.open(ad_path("970x250")).convert("RGB").save(path, quality=95)
    with pytest.raises(edit_ad_text.EditRefused, match="JPEG.*not a PNG"):
        edit_ad_text.edit(str(path), edits_path("december", "970x250"), str(tmp_path / "out"))


def test_asks_when_the_style_is_unclear(tmp_path):
    """Without the operator's style answer, 300x600 asks instead of guessing."""
    data = load("december", "300x600")
    for line in data["lines"]:
        line.pop("style")
    with pytest.raises(edit_ad_text.InputProblem, match="same font"):
        edit_ad_text.edit(ad_path("300x600"), write_edits(tmp_path, data), str(tmp_path / "out"))


def test_read_back_refuses_letters_that_touch(tmp_path):
    """Negative control for the letter_spacing setting: without it, the 1 and 0 of 10 AM touch."""
    data = load("december", "300x600")
    data["lines"][0].pop("letter_spacing")
    with pytest.raises(edit_ad_text.EditRefused, match="read the new text back"):
        edit_ad_text.edit(ad_path("300x600"), write_edits(tmp_path, data), str(tmp_path / "out"))
    assert files_in(tmp_path / "out") == []


def test_a_refused_rerun_leaves_no_file(tmp_path):
    """A good run, then a refused run into the same folder: nothing may look delivered."""
    out = str(tmp_path / "out")
    edit_ad_text.edit(ad_path("300x600"), edits_path("december", "300x600"), out)
    assert len(files_in(out)) == 3
    data = load("december", "300x600")
    data["lines"][0].pop("letter_spacing")
    with pytest.raises(edit_ad_text.EditRefused):
        edit_ad_text.edit(ad_path("300x600"), write_edits(tmp_path, data), out)
    assert files_in(out) == []


def test_read_back_catches_a_wrong_shape(tmp_path, monkeypatch):
    """Negative control for the read-back: draw a solid block where a 2 belongs."""
    real_stamp = edit_ad_text.Editor.stamp

    def blocky(self, line, out, g, x):
        if g.char == "2" and g.method == "ad":
            g = edit_ad_text.Glyph("2", [[1.0] * g.width for _ in g.cov], None, g.width, g.height,
                                   g.descent, "font", {})
        real_stamp(self, line, out, g, x)
    monkeypatch.setattr(edit_ad_text.Editor, "stamp", blocky)
    with pytest.raises(edit_ad_text.CheckFailed, match="did not look like"):
        edit_ad_text.edit(ad_path("970x250"), edits_path("december", "970x250"), str(tmp_path / "out"))
    assert files_in(tmp_path / "out") == []


def test_self_check_refuses_a_clear_mislabel(tmp_path):
    """The text says SAT. DCE where the ad shows SAT. DEC. The correct labels pass (the tests above).

    Known limit (README "Known limits"): the check does not catch every swap of small
    digits. On these ads, "7, 41, 21." for "7, 14, 21." measures like a correct label,
    so the seller's zoomed approval is the guard for that case.
    """
    data = load("december", "970x250")
    data["lines"][1]["text"] = "SAT. DCE"
    with pytest.raises(edit_ad_text.EditRefused, match="looks more like"):
        edit_ad_text.edit(ad_path("970x250"), write_edits(tmp_path, data), str(tmp_path / "out"))


def test_the_pixel_proof_catches_a_change_outside_the_boxes(tmp_path, monkeypatch):
    """Negative control for the guarantee: break drawing so that it also touches one pixel far away."""
    real_stamp = edit_ad_text.Editor.stamp

    def leaky(self, line, out, g, x):
        real_stamp(self, line, out, g, x)
        out.px[0, 0] = (0, 0, 0, 255)
    monkeypatch.setattr(edit_ad_text.Editor, "stamp", leaky)
    with pytest.raises(edit_ad_text.CheckFailed, match="outside the edited boxes"):
        edit_ad_text.edit(ad_path("970x250"), edits_path("december", "970x250"), str(tmp_path))
    assert files_in(tmp_path) == []


def test_pixels_changed_outside_counts_only_outside():
    a = Image.new("RGBA", (20, 10), (1, 2, 3, 255))
    b = a.copy()
    ImageDraw.Draw(b).rectangle((2, 2, 5, 5), fill=(9, 9, 9, 255))
    assert edit_ad_text.pixels_changed_outside(a, b, [(2, 2, 5, 5)]) == 0
    assert edit_ad_text.pixels_changed_outside(a, b, [(2, 2, 4, 5)]) == 4
    assert edit_ad_text.pixels_changed_outside(a, b.convert("RGB"), [(0, 0, 19, 9)]) is None


# ---------------------------------------------------------------- settings and input checks

def test_letter_spacing_moves_the_new_text(tmp_path):
    base = edit_ad_text.edit(ad_path("970x250"), edits_path("december", "970x250"), str(tmp_path / "a"))
    data = load("december", "970x250")
    data["lines"][0]["letter_spacing"] = 2
    wider = edit_ad_text.edit(ad_path("970x250"), write_edits(tmp_path, data), str(tmp_path / "b"))
    assert wider["pixels_changed_outside_boxes"] == 0
    assert edit_ad_text.pixels_changed(Image.open(base["edited"]), Image.open(wider["edited"])) > 0


def test_substitute_font_setting(tmp_path):
    data = load("december", "970x250")
    data["substitute_font"] = "Copse-Regular.ttf"
    result = edit_ad_text.edit(ad_path("970x250"), write_edits(tmp_path, data), str(tmp_path / "out"))
    with open(result["manifest"], encoding="utf-8") as handle:
        fonts = {g.get("font") for g in json.load(handle)["glyphs"] if g["method"] == "font"}
    assert fonts == {"Copse-Regular.ttf"}
    data["substitute_font"] = "Comic.ttf"
    with pytest.raises(edit_ad_text.InputProblem, match="not one I have"):
        edit_ad_text.edit(ad_path("970x250"), write_edits(tmp_path, data, "bad.json"), str(tmp_path / "bad"))


@pytest.mark.parametrize("change,message", [
    (lambda d: d["lines"][0].update(letter_spacing=99), "letter_spacing"),
    (lambda d: d["lines"][0].update(colour="red"), "fields I do not know"),
    (lambda d: d.pop("requested_by"), "who asked"),
    (lambda d: [line.pop("new", None) for line in d["lines"]], "changes nothing"),
    (lambda d: d["lines"][0].update(new="10 AM–7 PM"), "cannot draw"),
    (lambda d: d["lines"][0].update(box=[0, 0, 5000, 10]), "not inside the ad"),
    (lambda d: d["lines"][0].update(use={"1": 99}), "use must map"),
    (lambda d: d["lines"][0].update(box=[0, 0, 969, 249]), "larger than one line"),
    (lambda d: d["lines"][0].pop("box"), "has no box"),
    (lambda d: d["lines"][0].update(box=[1, 2, 3]), "four whole numbers"),
    (lambda d: d["lines"][1].pop("text"), "has no text"),
])
def test_edits_file_checks(tmp_path, change, message):
    data = load("december", "970x250")
    change(data)
    with pytest.raises(edit_ad_text.InputProblem, match=message):
        edit_ad_text.edit(ad_path("970x250"), write_edits(tmp_path, data), str(tmp_path / "out"))


def test_lines_command_writes_a_numbered_preview(tmp_path):
    result = edit_ad_text.lines_command(ad_path("970x250"), "195,105,345,232", str(tmp_path))
    assert [line["box"] for line in result["lines"]] == [line["box"] for line in load("december", "970x250")["lines"]]
    assert os.path.isfile(result["preview"])


def test_main_prints_json_and_exit_code(tmp_path, capsys):
    code = edit_ad_text.main(["apply", ad_path("320x50"), edits_path("december", "320x50"), "--out", str(tmp_path)])
    out = json.loads(capsys.readouterr().out)
    assert code == 2 and out["ok"] is False and out["kind"] == "input"
    code = edit_ad_text.main(["apply", ad_path("970x250"), edits_path("december", "970x250"), "--out", str(tmp_path)])
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["ok"] is True
