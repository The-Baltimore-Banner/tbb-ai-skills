"""A generated test set for edit_ad_text.py that its defaults were not tuned on (BBA1-5055).

Each case is an ad drawn here with one bundled font, at one size, in one color
scheme. Because the test draws every character itself, it knows where each one
is. The cases measure:

- whether the script cuts each line into the right characters;
- whether it picks the same font for a character that the ad lacks (the "5");
- that every edit it delivers changed no pixel outside its boxes, and that
  everything else is a refusal in plain words, never an unexpected error.

Run `python tests/test_edit_ad_text_generated.py` to print the table that
README.md quotes.
"""

import importlib.util
import json
import os
import sys
import tempfile

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "ad-builder", "scripts")
FONTS = os.path.join(ROOT, "skills", "ad-builder", "assets", "fonts")

spec = importlib.util.spec_from_file_location("edit_ad_text", os.path.join(SCRIPTS, "edit_ad_text.py"))
edit_ad_text = importlib.util.module_from_spec(spec)
spec.loader.exec_module(edit_ad_text)

FONT_FILES = sorted(n for n in os.listdir(FONTS) if n.endswith(".ttf"))
SIZES = (16, 26)
SCHEMES = {
    "light-on-dark": ((24, 44, 92), (250, 248, 236)),
    "dark-on-light": ((246, 238, 220), (28, 28, 28)),
}
LINES = ("SAT. DEC", "6, 13, 20.", "SUN. DEC", "7, 14, 21.", "NOON - 7 PM")
NEW = {2: "5, 12, 19.", 4: "6, 13, 20.", 5: "10 AM - 7 PM"}


def draw_ad(font_name, px, scheme, mode):
    """Draw the ad character by character. Returns (image, truth) where truth[line] is a list of
    (char, first ink column, last ink column)."""
    background, ink = SCHEMES[scheme]
    font = ImageFont.truetype(os.path.join(FONTS, font_name), px)
    width, height = 40 + int(max(font.getlength(t) for t in LINES)) + 40, 30 + int(px * 1.7) * len(LINES) + 20
    image = Image.new("RGB", (width, height), background)
    draw = ImageDraw.Draw(image)
    truth = []
    y = 30
    for text in LINES:
        x0 = (width - font.getlength(text)) / 2
        chars = []
        for i, ch in enumerate(text):
            x = x0 + font.getlength(text[:i])
            draw.text((round(x), y), ch, font=font, fill=ink)
            if ch != " ":
                mask = Image.new("L", image.size, 0)
                ImageDraw.Draw(mask).text((round(x), y), ch, font=font, fill=255)
                box = mask.point(lambda v: 255 if v > 15 else 0).getbbox()
                chars.append((ch, box[0], box[2] - 1))
        truth.append(chars)
        y += int(px * 1.7)
    if mode == "RGBA":
        image = image.convert("RGBA")
    return image, truth


def run_case(font_name, px, scheme, mode, workdir):
    image, truth = draw_ad(font_name, px, scheme, mode)
    path = os.path.join(workdir, "ad.png")
    image.save(path)
    ad = edit_ad_text.Ad(image)
    _, boxes = edit_ad_text.find_lines(ad, (0, 0, image.width - 1, image.height - 1))
    case = {"font": font_name, "px": px, "scheme": scheme, "mode": mode}
    if len(boxes) != len(LINES):
        return {**case, "outcome": "lines not found", "cuts": None}
    spec = {"requested_by": "generated test", "lines": []}
    for n, (box, text) in enumerate(zip(boxes, LINES), 1):
        line = {"box": list(box), "text": text}
        if n in NEW:
            line["new"] = NEW[n]
        spec["lines"].append(line)
    edits = os.path.join(workdir, "edits.json")
    with open(edits, "w") as handle:
        json.dump(spec, handle)

    # The cuts, compared with where the characters really are.
    cuts = None
    try:
        editor = edit_ad_text.Editor(ad, spec)
        good = total = 0
        for line, chars in zip(editor.lines, truth):
            for (c, s, e), (tc, ts, te) in zip(line.runs, chars):
                total += 1
                good += c == tc and abs(s - ts) <= 1 and abs(e - te) <= 1
        cuts = (good, total)
    except edit_ad_text.AdProblem:
        pass

    try:
        result = edit_ad_text.edit(path, edits, os.path.join(workdir, "out"))
    except edit_ad_text.AdProblem as problem:
        return {**case, "outcome": f"refused ({problem.kind})", "problem": str(problem), "cuts": cuts}
    with open(result["manifest"], encoding="utf-8") as handle:
        manifest = json.load(handle)
    fives = [g.get("font") for g in manifest["glyphs"] if g["char"] == "5"]
    edited = Image.open(result["edited"])
    outside = independent_outside_count(image, edited, manifest["changed_boxes"])
    return {**case, "outcome": "made", "cuts": cuts, "five_font": fives[0] if fives else None,
            "outside": outside, "mode_kept": edited.mode == image.mode and edited.size == image.size}


def independent_outside_count(a, b, boxes):
    pa, pb = a.load(), b.load()
    return sum(1 for y in range(a.height) for x in range(a.width)
               if pa[x, y] != pb[x, y] and not any(x0 <= x <= x1 and y0 <= y <= y1 for x0, y0, x1, y1 in boxes))


def all_cases():
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        n = 0
        for font_name in FONT_FILES:
            for px in SIZES:
                for scheme in SCHEMES:
                    mode = "RGBA" if n % 2 else "RGB"
                    n += 1
                    workdir = os.path.join(tmp, str(n))
                    os.makedirs(workdir)
                    results.append(run_case(font_name, px, scheme, mode, workdir))
    return results


_RESULTS = None


def results():
    global _RESULTS
    if _RESULTS is None:
        _RESULTS = all_cases()
    return _RESULTS


def summary(rows):
    made = [r for r in rows if r["outcome"] == "made"]
    cut_good = sum(r["cuts"][0] for r in rows if r["cuts"])
    cut_total = sum(r["cuts"][1] for r in rows if r["cuts"])
    five_right = sum(1 for r in made if r["five_font"] == r["font"])
    return {
        "cases": len(rows),
        "made": len(made),
        "refused": {o: sum(1 for r in rows if r["outcome"] == o) for o in sorted({r["outcome"] for r in rows}) if o != "made"},
        "characters cut correctly": f"{cut_good}/{cut_total}",
        "missing 5 drawn in the ad's own font": f"{five_right}/{len(made)}",
    }


# ---------------------------------------------------------------- tests

def test_every_case_is_made_or_refused_in_plain_words():
    for r in results():
        assert r["outcome"] == "made" or r["outcome"].startswith("refused") or r["outcome"] == "lines not found", r


def test_every_delivered_edit_changed_nothing_outside_its_boxes():
    made = [r for r in results() if r["outcome"] == "made"]
    assert made
    for r in made:
        assert r["outside"] == 0 and r["mode_kept"], r


def test_the_cuts_match_the_drawn_characters():
    """Measured, not tuned: the defaults were set on the Santa ads before this set existed."""
    good = sum(r["cuts"][0] for r in results() if r["cuts"])
    total = sum(r["cuts"][1] for r in results() if r["cuts"])
    assert total and good / total >= 0.95, summary(results())


def test_most_cases_are_made():
    s = summary(results())
    assert s["made"] >= 0.75 * s["cases"], s


def test_the_missing_5_usually_comes_from_the_ads_own_font():
    made = [r for r in results() if r["outcome"] == "made"]
    right = sum(1 for r in made if r["five_font"] == r["font"])
    assert right >= 0.5 * len(made), summary(results())


if __name__ == "__main__":
    rows = all_cases()
    for r in rows:
        print(f"{r['font']:28s} {r['px']:3d}px {r['scheme']:14s} {r['mode']:4s} {r['outcome']:22s} "
              f"cuts={r['cuts']} five={r.get('five_font')} {r.get('problem', '')[:90]}")
    print(json.dumps(summary(rows), indent=2))
    sys.exit(0)
