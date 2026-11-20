#!/usr/bin/env python3
"""Change text, such as dates and times, in a finished ad, and prove that nothing else changed.

Usage:
    python edit_ad_text.py lines AD.png --region X0,Y0,X1,Y1 --out DIR
    python edit_ad_text.py apply AD.png EDITS.json --out DIR [--limit BYTES]
                           [--font FONT.ttf --font-license client|banner]

"lines" finds the lines of text inside a region and writes lines-preview.png with
a number on each line. The assistant reads the text of each numbered line and
writes the edits file (reference/edit-text.md). "apply" makes the edited ad.

How "apply" draws new text, in this order of preference:
1. glyphs cut from the same ad (each labeled line of the edits file is a source);
2. a glyph of the ad turned by 180 degrees (a 6 for a 9, a 9 for a 6);
3. a font: the bundled font, or a font file that the seller uploads, that best
   re-draws the ad's own glyphs (scored per ad).
The script refuses a line whose background is not plain, and new text that would
cover something else. It saves a lossless PNG, reads it back from disk, and
proves that no pixel outside the edited boxes changed. It writes before-after.png
for the seller's approval and edit-manifest.json.

Exit codes: 0 done, 1 unexpected error, 2 input problem, 3 new text does not
fit, 5 this workspace cannot run the script, 6 the edit is refused (not plain
text on a plain background, or a character cannot be drawn).
"""

import argparse
import hashlib
import json
import os
import sys
import traceback
import warnings
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_ads  # noqa: E402  (shared parts: version, problems, fonts, environment)
from build_ads import (  # noqa: E402
    AdProblem,
    EnvironmentProblem,
    FitProblem,
    InputProblem,
    FONT_DIR,
    FONT_LICENSES,
    MAX_FONT_FILE_BYTES,
    SFNT_MAGIC,
)

try:
    from PIL import Image, ImageChops, ImageDraw, ImageFont
except ImportError:  # check_environment() reports it in plain words
    Image = None

TOOL = "edit_ad_text"
DEFAULT_LIMIT = 50_000
MAX_AD_FILE_BYTES = 25_000_000
MAX_AD_PIXELS = 4_000_000
MAX_TEXT_CHARS = 80
MAX_LINES = 40
# A line of text is at most this big.
MAX_LINE_WIDTH = 1200
MAX_LINE_HEIGHT = 200

# A pixel this far (largest channel difference, 0-255) from the background is ink.
INK_THRESHOLD = 40
# The area around a line may differ from the background by this much and still be plain.
# Set from the fixtures: the 320x50 ad was resized with sharpening, so its background
# varies by up to 14 and a dark halo under its text is up to 19 from the background.
BACKGROUND_TOLERANCE = 20
# Inside a line, a pixel may lie this far from the mix of background and text color.
MIX_TOLERANCE = 40
# ... and this share of the line's pixels may exceed it (color fringes from resampling).
MIX_OUTLIER_SHARE = 0.03
# Rows of background kept above and below a line, and columns at each side.
PAD = 2
# A column whose strongest coverage is below this is empty (between glyphs).
EMPTY_COLUMN = 0.06
# Settings that the seller can change through the assistant (step 6), and their ranges.
SETTINGS = {
    "letter_spacing": (-3, 6),   # pixels added to the line's own gap between letters
    "word_spacing": (-6, 12),    # pixels added to the line's own gap between words
    "nudge_x": (-20, 20),        # pixels to move the new text right (negative: left)
    "nudge_y": (-3, 3),          # pixels to move the new text down (negative: up)
}
# The self-check refuses a glyph only when another character is clearly closer in shape
# than the glyph's own copies: closer by this factor. At 10-12 pixels, neighbor letters
# such as D and E measure almost as close as two copies of D, so a plain "closer" test
# refuses good ads. To be confirmed on the generated test set.
MISLABEL_MARGIN = 0.8
# The read-back: a letter or digit cut again from the saved ad may differ this much from
# the glyph that was placed. Correct placements measure at most 0.08 on the fixtures and
# 0.039 on the generated set; a different shape measures 0.2 or more.
READ_BACK_TOLERANCE = 0.2
# Glyphs that look the same when turned by 180 degrees into another character.
TURNED = {"9": "6", "6": "9"}
PUNCTUATION = set(".,:;'!-")
SAFE_TEXT = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 .,:;'!-&/$%+()")


class EditRefused(AdProblem):
    exit_code = 6
    kind = "refused"


class CheckFailed(AdProblem):
    """A check of the script's own output failed. This is a fault in the script, not bad input."""

    exit_code = 1
    kind = "check"


# ---------------------------------------------------------------- small helpers

def sha256_file(path):
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def distance(a, b):
    """The largest channel difference between two colors (RGB, or RGBA with alpha)."""
    return max(abs(x - y) for x, y in zip(a, b))


def most_common(colors):
    return Counter(colors).most_common(1)[0][0]


def to_hex(color):
    return "#" + "".join(f"{c:02x}" for c in color[:3])


def parse_box(text, size):
    try:
        parts = [int(p) for p in text.split(",")]
    except ValueError:
        raise InputProblem(f"The region {text!r} must be four whole numbers: X0,Y0,X1,Y1.")
    if len(parts) != 4:
        raise InputProblem(f"The region {text!r} must be four whole numbers: X0,Y0,X1,Y1.")
    return check_box(parts, size, "The region")


def check_box(box, size, where):
    if (not isinstance(box, list) or len(box) != 4
            or not all(isinstance(v, int) and not isinstance(v, bool) for v in box)):
        raise InputProblem(f"{where} must be a list of four whole numbers [x0, y0, x1, y1].")
    x0, y0, x1, y1 = box
    width, height = size
    if not (0 <= x0 <= x1 < width and 0 <= y0 <= y1 < height):
        raise InputProblem(f"{where} {box} is not inside the ad, which is {width}x{height} pixels.")
    return tuple(box)


# ---------------------------------------------------------------- the ad

def load_ad(path):
    """Open the ad without changing a pixel. Returns (image in RGB or RGBA, facts)."""
    if not os.path.isfile(path):
        raise InputProblem("I could not find the ad file. Upload it again.")
    size = os.path.getsize(path)
    if size > MAX_AD_FILE_BYTES:
        raise InputProblem("The ad file is too large. Send a PNG or JPG under 25 MB.")
    Image.MAX_IMAGE_PIXELS = MAX_AD_PIXELS
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        try:
            image = Image.open(path)
            image.load()
        except (Image.DecompressionBombError, Image.DecompressionBombWarning):
            raise InputProblem("The ad is far too large in pixels for a display ad.")
        except Exception:
            raise InputProblem("I could not open the ad file. It may be damaged, or in a format I cannot read. Send it as a PNG.")
    if getattr(image, "n_frames", 1) > 1:
        raise InputProblem("The ad is animated. I can edit only a still image.")
    if image.format != "PNG":
        # Decided by the operator on 2026-11-19: a JPEG, such as a photo of a printed poster,
        # is out of scope. Its text is not plain text on a plain background.
        raise EditRefused(
            f"The ad is a {image.format or 'file of an unknown type'}, not a PNG. I can change text only "
            "in a PNG of a digital ad. A JPEG, a photo, or a scan does not have plain text. Ask the "
            "advertiser for a PNG, or for the ad's source file.")
    if image.mode not in ("RGB", "RGBA", "P", "PA", "L", "LA"):
        raise EditRefused(f"The ad uses a color format that I cannot edit safely ({image.mode}). Ask for an 8-bit PNG.")
    facts = {
        "file": os.path.basename(path),
        "format": image.format or "unknown",
        "mode": image.mode,
        "pixels": list(image.size),
        "bytes": size,
        "sha256": sha256_file(path),
    }
    if image.mode not in ("RGB", "RGBA"):
        image = image.convert("RGBA")
        facts["converted_to"] = "RGBA"
    return image, facts


class Ad:
    """Pixel access to the ad, as plain tuples."""

    def __init__(self, image):
        self.image = image
        self.width, self.height = image.size
        self.px = image.load()

    def get(self, x, y):
        value = self.px[x, y]
        return value if isinstance(value, tuple) else (value,)

    def region(self, box):
        x0, y0, x1, y1 = box
        return [self.get(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)]

    def ring(self, box, pad):
        x0, y0, x1, y1 = box
        out = []
        for x in range(x0 - pad, x1 + pad + 1):
            for y in (y0 - pad, y1 + pad):
                if 0 <= x < self.width and 0 <= y < self.height:
                    out.append(self.get(x, y))
        for y in range(y0 - pad + 1, y1 + pad):
            for x in (x0 - pad, x1 + pad):
                if 0 <= x < self.width and 0 <= y < self.height:
                    out.append(self.get(x, y))
        return out


# ---------------------------------------------------------------- finding lines

def find_lines(ad, region):
    """Return the lines of ink inside region: rows of ink separated by rows of background."""
    x0, y0, x1, y1 = region
    background = most_common(ad.region(region))
    rows = []
    for y in range(y0, y1 + 1):
        ink_x = [x for x in range(x0, x1 + 1) if distance(ad.get(x, y), background) > INK_THRESHOLD]
        rows.append((y, ink_x))
    lines = []
    current = None
    for y, ink_x in rows:
        if ink_x:
            if current is None:
                current = [min(ink_x), y, max(ink_x), y]
            else:
                current = [min(current[0], min(ink_x)), current[1], max(current[2], max(ink_x)), y]
        elif current is not None:
            lines.append(current)
            current = None
    if current is not None:
        lines.append(current)
    return background, [tuple(box) for box in lines]


def preview_scale(width):
    return max(1, min(4, 1400 // max(width, 1)))


def write_lines_preview(ad, region, boxes, path):
    x0, y0, x1, y1 = region
    margin = 24
    crop = ad.image.convert("RGB").crop((max(0, x0 - margin), max(0, y0 - margin),
                                          min(ad.width, x1 + margin + 1), min(ad.height, y1 + margin + 1)))
    ox, oy = max(0, x0 - margin), max(0, y0 - margin)
    k = preview_scale(crop.width)
    big = crop.resize((crop.width * k, crop.height * k), Image.NEAREST)
    canvas = Image.new("RGB", (big.width + 60, big.height), (255, 255, 255))
    canvas.paste(big, (60, 0))
    draw = ImageDraw.Draw(canvas)
    for n, (bx0, by0, bx1, by1) in enumerate(boxes, 1):
        rect = (60 + (bx0 - ox) * k - 2, (by0 - oy) * k - 2, 60 + (bx1 - ox + 1) * k + 1, (by1 - oy + 1) * k + 1)
        draw.rectangle(rect, outline=(255, 0, 255), width=2)
        draw.text((4, (by0 - oy) * k), str(n), fill=(200, 0, 200))
        draw.line((24, (by0 - oy) * k + 6, rect[0], (by0 - oy) * k + 6), fill=(255, 0, 255))
    canvas.save(path, "PNG")


# ---------------------------------------------------------------- one line of text

class Glyph:
    """One character cut from the ad (or drawn), as coverage over its ink box."""

    def __init__(self, char, cov, pixels, width, height, descent, method, source):
        self.char = char
        self.cov = cov          # list of rows of floats 0..1
        self.pixels = pixels    # list of rows of color tuples, or None (drawn from coverage)
        self.width = width
        self.height = height
        self.descent = descent  # rows below the baseline (a comma)
        self.method = method
        self.source = source

    def ink_height(self):
        rows = [i for i, row in enumerate(self.cov) if max(row) > 0.3]
        return rows[-1] - rows[0] + 1 if rows else 0

    def turned(self, char):
        cov = [list(reversed(row)) for row in reversed(self.cov)]
        pixels = None if self.pixels is None else [list(reversed(row)) for row in reversed(self.pixels)]
        g = Glyph(char, cov, pixels, self.width, self.height, self.descent, "turned",
                  {"from": self.char, **self.source})
        for name in ("kind", "line", "size", "verified"):
            if hasattr(self, name):
                setattr(g, name, getattr(self, name))
        return g


# Relative widths of characters, from a plain sans font, for matching a word to its shapes.
_REFERENCE_WIDTHS = {}


def reference_width(char):
    if char not in _REFERENCE_WIDTHS:
        try:
            font = ImageFont.truetype(build_ads.FONT_FILES["regular"], 100)
            width = font.getlength(char)
        except Exception:
            width = 0
        _REFERENCE_WIDTHS[char] = max(width, 20.0)
    return _REFERENCE_WIDTHS[char]


def align_word(word, runs, mass):
    """Choose where each character of the word starts. Returns a list of start columns.

    Candidate starts are the first column of each run (free) and the inner columns of
    runs (cost: the ink in that column). The widths should follow the reference
    widths, scaled to the word. Leaving an empty gap inside one character costs extra.
    """
    n = len(word)
    first, last = runs[0][0], runs[-1][1]
    if n == 1:
        return [first]
    run_starts = {r[0] for r in runs}
    peak = max(mass[x] for x in range(first, last + 1)) or 1
    candidates = []
    for x in range(first + 1, last + 1):
        if x in run_starts:
            candidates.append((x, 0.0))
        elif any(r[0] < x <= r[1] for r in runs) and x - 1 >= first:
            candidates.append((x, 0.6 * mass[x] / peak + 0.15))
    refs = [reference_width(c) for c in word]
    scale = (last - first + 1) / sum(refs)
    expected = [r * scale for r in refs]
    widest = int(4 * max(expected)) + 4  # bounds the search: no character is wider than this
    starts = [first] + [x for x, _ in candidates]
    cost_at = {first: 0.0}
    cost_at.update({x: c for x, c in candidates})
    end = last + 1
    gap_starts = sorted(run_starts)

    def piece(s, e, k):
        width = e - s
        ratio = (width - expected[k]) / max(expected[k], 2.0)
        penalty = ratio * ratio
        hidden = sum(1 for g in gap_starts if s < g < e)
        return penalty + 1.5 * hidden
    inf = float("inf")
    best = [{} for _ in range(n)]
    best[0][first] = (0.0, None)
    for k in range(1, n):
        for x in starts:
            if x <= first:
                continue
            options = [(c + piece(p, x, k - 1) + cost_at[x], p) for p, (c, _) in best[k - 1].items()
                       if p < x and x - p <= widest]
            if options:
                best[k][x] = min(options)
    final = [(c + piece(p, end, n - 1), p) for p, (c, _) in best[n - 1].items() if p < end]
    if not final:
        return None
    total, p = min(final)
    if total == inf:
        return None
    cuts = [p]
    for k in range(n - 1, 0, -1):
        p = best[k][p][1]
        cuts.append(p)
    return list(reversed(cuts))


def segments_from_cuts(cuts, last, strength):
    """Turn start columns into (first, last) ink columns of each character."""
    out = []
    bounds = cuts + [last + 1]
    for s, e in zip(bounds, bounds[1:]):
        cols = [x for x in range(s, e) if strength[x] > EMPTY_COLUMN] or list(range(s, e))
        out.append((cols[0], cols[-1]))
    return out


class Line:
    def __init__(self, ad, index, spec):
        self.index = index
        self.number = index + 1
        self.text = spec["text"]
        self.new = spec.get("new")
        self.align = spec.get("align", "center")
        self.given_box = check_box(spec["box"], (ad.width, ad.height), f"Line {self.number}: the box")
        x0, y0, x1, y1 = self.given_box
        if x1 - x0 + 1 > MAX_LINE_WIDTH or y1 - y0 + 1 > MAX_LINE_HEIGHT:
            raise InputProblem(f"Line {self.number}: the box is larger than one line of text. Use a box from the lines command.")
        self.ad = ad
        self.where = f"Line {self.number} ({self.text!r})"

    def grow(self, other_boxes):
        """Grow the box to hold the line's faint edges: pixels joined to its ink.

        Pixels inside another line's box belong to that line, so growth stops there.
        """
        x0, y0, x1, y1 = self.given_box
        ring = self.ad.ring(self.given_box, PAD)
        background = most_common(ring)
        seen = set()
        stack = [(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)
                 if distance(self.ad.get(x, y), background) > INK_THRESHOLD]
        if not stack:
            raise InputProblem(f"{self.where}: I found no text inside the box {list(self.given_box)}.")
        seen.update(stack)
        sx, sy = [x for x, _ in stack], [y for _, y in stack]
        self.strong = (min(sx), min(sy), max(sx), max(sy))

        def taken(x, y):
            return any(bx0 <= x <= bx1 and by0 <= y <= by1 for bx0, by0, bx1, by1 in other_boxes)
        while stack:
            x, y = stack.pop()
            for nx in (x - 1, x, x + 1):
                for ny in (y - 1, y, y + 1):
                    if (nx, ny) in seen or not (x0 - PAD <= nx <= x1 + PAD and y0 - PAD <= ny <= y1 + PAD):
                        continue
                    if not (0 <= nx < self.ad.width and 0 <= ny < self.ad.height) or taken(nx, ny):
                        continue
                    if distance(self.ad.get(nx, ny), background) > BACKGROUND_TOLERANCE:
                        seen.add((nx, ny))
                        stack.append((nx, ny))
        xs = [x for x, _ in seen]
        ys = [y for _, y in seen]
        self.box = (min(xs), min(ys), max(xs), max(ys))

    def prepare(self, others):
        """Find the background and text colors, and check that the line is plain text on a plain background.

        Another labeled line next to this one is known text, not an obstacle. The
        margin around the line stops where another line begins, so an edit never
        paints into another line.
        """
        x0, y0, x1, y1 = self.box
        if x0 < 1 or y0 < 1 or x1 >= self.ad.width - 1 or y1 >= self.ad.height - 1:
            raise EditRefused(f"{self.where}: the text is too close to the edge of the ad to change safely.")
        blocked = set()
        self.touching = []
        for other in others:
            ox0, oy0, ox1, oy1 = other.box
            if ox1 < x0 - PAD or ox0 > x1 + PAD or oy1 < y0 - PAD or oy0 > y1 + PAD:
                continue
            sx0, sy0, sx1, sy1 = self.strong
            tx0, ty0, tx1, ty1 = other.strong
            if not (tx1 < sx0 or tx0 > sx1 or ty1 < sy0 or ty0 > sy1):
                raise EditRefused(f"{self.where}: this line runs into line {other.number}, so I cannot separate them.")
            if not (ox1 < x0 - 1 or ox0 > x1 + 1 or oy1 < y0 - 1 or oy0 > y1 + 1):
                self.touching.append(other)
            for y in range(max(oy0, y0 - PAD), min(oy1, y1 + PAD) + 1):
                for x in range(max(ox0, x0 - PAD), min(ox1, x1 + PAD) + 1):
                    blocked.add((x, y))

        background = most_common(self.ad.ring(self.box, 1))

        def plain(points):
            return all((x, y) in blocked or distance(self.ad.get(x, y), background) <= BACKGROUND_TOLERANCE
                       for x, y in points)

        def margin(side):
            """Plain rows (or columns) beside the line on one side, up to PAD; another line stops it."""
            n = 0
            for step in range(1, PAD + 1):
                if side == "top":
                    y = y0 - step
                    points = [(x, y) for x in range(x0 - 1, x1 + 2)]
                elif side == "bottom":
                    y = y1 + step
                    points = [(x, y) for x in range(x0 - 1, x1 + 2)]
                elif side == "left":
                    points = [(x0 - step, y) for y in range(y0, y1 + 1)]
                else:
                    points = [(x1 + step, y) for y in range(y0, y1 + 1)]
                inside = all(0 <= x < self.ad.width and 0 <= y < self.ad.height for x, y in points)
                if not inside or any(p in blocked for p in points):
                    return n, True
                if not plain(points):
                    return n, False
                n += 1
            return n, False
        sides = {side: margin(side) for side in ("top", "bottom", "left", "right")}
        for side, (n, stopped_by_line) in sides.items():
            if n == 0 and not stopped_by_line:
                raise EditRefused(
                    f"{self.where}: the background around it is not plain. Part of a photo, a "
                    "pattern, or another element is too close to the text, so I cannot change it "
                    "safely. Check the box, or ask for the ad's source file.")
        self.top = y0 - sides["top"][0]
        self.bottom = y1 + sides["bottom"][0]
        self.background = background
        inside = self.ad.region(self.box)
        far = max(distance(c, self.background) for c in inside)
        self.color = most_common([c for c in inside if distance(c, self.background) >= 0.85 * far])
        self.span = [t - b for t, b in zip(self.color, self.background)]
        self.norm = sum(s * s for s in self.span[:3]) or 1
        self._coverage()

    def coverage_of(self, color):
        t = sum((c - b) * s for c, b, s in zip(color[:3], self.background[:3], self.span[:3])) / self.norm
        return min(1.0, max(0.0, t))

    def mix_error(self, color, t):
        return max(abs(c - (b + t * s)) for c, b, s in zip(color, self.background, self.span))

    def _coverage(self):
        x0, _, x1, _ = self.box
        self.cov = {}
        outliers = 0
        total = 0
        for y in range(self.top, self.bottom + 1):
            for x in range(x0 - 1, x1 + 2):
                color = self.ad.get(x, y)
                t = self.coverage_of(color)
                self.cov[(x, y)] = t
                total += 1
                if self.mix_error(color, t) > MIX_TOLERANCE:
                    outliers += 1
        if outliers > MIX_OUTLIER_SHARE * total:
            raise EditRefused(
                f"{self.where}: the box holds more than one color of text, or a picture, so "
                "it is not plain text on a plain background. I cannot change it safely.")

    # glyphs
    def segment(self):
        """Cut the line into one glyph per character of its text.

        First the words: the line has as many word gaps as its text has spaces, and
        they are the widest gaps. Then, inside each word, the cuts that best fit the
        expected character widths, preferring empty columns and then the columns
        with the least ink (letters that touch).
        """
        x0, _, x1, _ = self.box
        columns = list(range(x0 - 1, x1 + 2))
        rows = range(self.strong[1], self.strong[3] + 1)
        strength = {x: max(self.cov[(x, y)] for y in rows) for x in columns}
        mass = {x: sum(self.cov[(x, y)] for y in rows) for x in columns}
        ink = [x for x in columns if strength[x] > EMPTY_COLUMN]
        runs = []
        for x in ink:
            if runs and x == runs[-1][1] + 1:
                runs[-1][1] = x
            else:
                runs.append([x, x])
        words = self.text.split(" ")
        if len(runs) < len(words):
            raise InputProblem(
                f"{self.where}: I found {len(runs)} separate shapes, but the text has {len(words)} "
                "words. Check the text of this line in the preview.")
        gaps = sorted(range(len(runs) - 1), key=lambda i: (-(runs[i + 1][0] - runs[i][1]), i))
        breaks = sorted(gaps[:len(words) - 1])
        groups, start = [], 0
        for i in breaks:
            groups.append(runs[start:i + 1])
            start = i + 1
        groups.append(runs[start:])
        self.notes = []
        self.runs = []
        for word, group in zip(words, groups):
            cuts = align_word(word, group, mass)
            if cuts is None:
                raise InputProblem(
                    f"{self.where}: I could not match the word {word!r} to its shapes. Check the "
                    "text of this line in the preview.")
            inner = sum(1 for s, e in zip(cuts, cuts[1:]) if not any(r[0] == s for r in group))
            if inner:
                self.notes.append(f"cut {inner} pair(s) of touching letters in {word!r}")
            for ch, (s, e) in zip(word, segments_from_cuts(cuts, group[-1][1], strength)):
                self.runs.append((ch, s, e))
        bottoms = []
        for c, s, e in self.runs:
            if c in PUNCTUATION:
                continue
            ink_rows = [y for y in range(self.top, self.bottom + 1) if max(self.cov[(x, y)] for x in range(s, e + 1)) > 0.3]
            if ink_rows:
                bottoms.append(ink_rows[-1])
        self.baseline = Counter(bottoms).most_common(1)[0][0] if bottoms else self.box[3]
        return self.runs

    def glyph(self, char, s, e):
        rows = range(self.top, self.bottom + 1)
        ink = [y for y in rows if max(self.cov[(x, y)] for x in range(s, e + 1)) > EMPTY_COLUMN]
        g0, g1 = ink[0], ink[-1]
        cov = [[self.cov[(x, y)] for x in range(s, e + 1)] for y in range(g0, g1 + 1)]
        pixels = [[self.ad.get(x, y) for x in range(s, e + 1)] for y in range(g0, g1 + 1)]
        return Glyph(char, cov, pixels, e - s + 1, g1 - g0 + 1, g1 - self.baseline, "ad",
                     {"line": self.number, "x": s})

    def gaps(self):
        letter, space, punct = [], [], []
        text = self.text
        positions = [i for i, c in enumerate(text) if c != " "]
        for n in range(len(self.runs) - 1):
            gap = self.runs[n + 1][1] - self.runs[n][2] - 1
            between = text[positions[n] + 1:positions[n + 1]]
            if " " in between:
                space.append(gap)
            elif self.runs[n + 1][0] in PUNCTUATION:
                punct.append(gap)
            else:
                letter.append(gap)

        def median(values, default):
            return sorted(values)[len(values) // 2] if values else default
        letter_gap = median(letter, 1)
        return letter_gap, median(space, max(3, 3 * letter_gap + 2)), median(punct, letter_gap)

    def same_colors(self, other):
        return distance(self.background, other.background) <= 2 and distance(self.color, other.color) <= 2


# ---------------------------------------------------------------- fonts

def font_files(upload=None):
    files = []
    for name in sorted(os.listdir(FONT_DIR)):
        if name.lower().endswith((".ttf", ".otf")):
            files.append(("bundled", name, os.path.join(FONT_DIR, name)))
    if upload:
        files.append(("uploaded", os.path.basename(upload), upload))
    return files


def check_font_upload(path, license_key):
    if license_key not in FONT_LICENSES:
        raise InputProblem("Before I use an uploaded font, tell me who supplied it: the client, or The Banner holds a license.")
    if not os.path.isfile(path):
        raise InputProblem("I could not find the font file. Upload it again.")
    if os.path.getsize(path) > MAX_FONT_FILE_BYTES:
        raise InputProblem("The font file is too large. Send a TTF or OTF under 25 MB.")
    with open(path, "rb") as handle:
        if handle.read(4) not in SFNT_MAGIC:
            raise InputProblem("The font file is not a TTF or OTF font.")


_MISSING = "\ue000"  # a private-use code point: a font draws its "missing character" box for it


def render_char(path, char, height, scale=4):
    """Draw one character so that its ink is `height` rows tall. Returns coverage rows, or None.

    None when the font cannot draw the character: a font without it draws its
    "missing character" box, which is the same as the box for a private-use code point.
    """
    try:
        probe = ImageFont.truetype(path, 64)
        drawn, missing = probe.getmask(char), probe.getmask(_MISSING)
        if drawn.size == missing.size and bytes(drawn) == bytes(missing):
            return None
    except Exception:
        return None
    best = None
    for px in range(max(4, height - 2), height * 3 + 6):
        try:
            font = ImageFont.truetype(path, px * scale)
        except Exception:
            return None
        size = px * scale * 3
        mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(mask).text((px * scale, px * scale), char, font=font, fill=255)
        small = mask.resize((size // scale, size // scale), Image.BOX)
        box = small.getbbox()
        if box is None:
            return None
        data = small.load()
        rows = [y for y in range(box[1], box[3]) if max(data[x, y] for x in range(box[0], box[2])) > 76]
        ink = rows[-1] - rows[0] + 1 if rows else 0
        if ink >= height:
            best = (small, box)
            break
    if best is None:
        return None
    small, box = best
    data = small.load()
    cov = [[data[x, y] / 255.0 for x in range(box[0], box[2])] for y in range(box[1], box[3])]
    return cov


def coverage_distance(a, b, shift=1):
    """How different two glyph shapes are: 0 for the same shape, 1 for no overlap at all.

    The shapes are bottom-aligned, and moved up to `shift` pixels across and up or
    down to find their best overlap. The difference is measured relative to the ink
    of both shapes, so it does not depend on the size of the box.
    """
    h = max(len(a), len(b)) + 2 * shift
    w = max(len(a[0]), len(b[0])) + 2 * shift

    def place(m, dx, dy):
        out = [[0.0] * w for _ in range(h)]
        top = h - shift - len(m) + dy
        left = (w - len(m[0])) // 2 + dx
        for y, row in enumerate(m):
            for x, v in enumerate(row):
                out[top + y][left + x] = v
        return out
    pa = place(a, 0, 0)
    ink = sum(map(sum, a)) + sum(map(sum, b)) or 1.0
    best = None
    for dy in range(-shift, shift + 1):
        for dx in range(-shift, shift + 1):
            pb = place(b, dx, dy)
            diff = sum(abs(pa[y][x] - pb[y][x]) for y in range(h) for x in range(w))
            if best is None or diff < best:
                best = diff
    return best / ink


def score_fonts(samples, upload=None):
    """Score each font by how well it re-draws glyphs of the ad. Lower is better."""
    scores = []
    for origin, name, path in font_files(upload):
        errors = []
        for g in samples:
            cov = render_char(path, g.char, g.ink_height() or g.height)
            if cov is None:
                errors = None
                break
            errors.append(coverage_distance(cov, g.cov))
        if errors:
            scores.append({"font": name, "origin": origin, "path": path, "error": round(sum(errors) / len(errors), 4)})
    scores.sort(key=lambda s: (s["error"], s["font"]))
    return scores


# ---------------------------------------------------------------- the edit

def kind_of(char):
    if char.isdigit():
        return "digit"
    if char.isalpha():
        return "letter"
    return "punct"


def size_classes(heights):
    """Group glyph heights that differ by at most one pixel (anti-aliasing). Maps height -> class height."""
    out = {}
    group = []
    for h in sorted(set(heights)):
        if group and h - group[-1] > 1:
            for g in group:
                out[g] = max(group)
            group = []
        group.append(h)
    for g in group:
        out[g] = max(group)
    return out


class Editor:
    """Plan and draw the edit, after checking that the script read the old text correctly."""

    def __init__(self, ad, spec, font_upload=None):
        self.ad = ad
        self.spec = spec
        self.lines = [Line(ad, i, item) for i, item in enumerate(spec["lines"])]
        for line in self.lines:
            line.settings = spec["lines"][line.index]
            line.grow([other.given_box for other in self.lines if other is not line])
        for line in self.lines:
            line.prepare([other for other in self.lines if other is not line])
        self.warnings = []
        for line in self.lines:
            line.segment()
            for note in line.notes:
                self.warnings.append(f"Line {line.number}: {note}. Check the result closely.")
            line.glyphs = []
            for c, s, e in line.runs:
                g = line.glyph(c, s, e)
                g.kind = kind_of(c)
                g.line = line
                line.glyphs.append(g)
        self._classify_sizes()
        self._group_styles()
        self._self_check()
        self.font_upload = font_upload
        self.substitute = spec.get("substitute_font")
        self._font_scores = {}
        self.used = []

    # ---- steps 2 and 3: sizes and styles
    def _classify_sizes(self):
        for line in self.lines:
            for kind in ("digit", "letter"):
                glyphs = [g for g in line.glyphs if g.kind == kind]
                classes = size_classes([g.ink_height() for g in glyphs])
                for g in glyphs:
                    g.size = classes[g.ink_height()]
            for g in line.glyphs:
                if g.kind == "punct":
                    g.size = 0
            # Small capitals: every word that starts with a letter starts with a taller letter.
            starts, rest = [], []
            i = 0
            for word in line.text.split(" "):
                glyphs = line.glyphs[i:i + len(word)]
                i += len(word)
                letters = [g for g in glyphs if g.kind == "letter"]
                if glyphs and glyphs[0].kind == "letter" and len(letters) > 1:
                    starts.append(glyphs[0].size)
                    rest += [g.size for g in letters[1:]]
            line.small_caps = bool(starts) and bool(rest) and min(starts) > max(rest)
            letters = [g.size for g in line.glyphs if g.kind == "letter"]
            line.letter_size = Counter(rest if line.small_caps else letters).most_common(1)[0][0] if letters else None
            line.cap_size = max(starts) if line.small_caps else line.letter_size
            digits = [g.size for g in line.glyphs if g.kind == "digit"]
            line.digit_size = Counter(digits).most_common(1)[0][0] if digits else None

    def _shape_match(self, a, b):
        """True when glyph a looks more like glyph b than like any glyph of another character."""
        same = coverage_distance(a.cov, b.cov)
        others = [coverage_distance(a.cov, g.cov) for ln in self.lines for g in ln.glyphs
                  if g.kind == a.kind and g.char != a.char and abs(g.size - a.size) <= 1]
        return not others or same < min(others)

    def _group_styles(self):
        """Lines are in one style group when they share a character of the same size and shape.

        A "style" label in the edits file overrides this: lines with the same label
        are one group, and lines with different labels are never grouped.
        """
        parent = {ln: ln for ln in self.lines}

        def root(ln):
            while parent[ln] is not ln:
                ln = parent[ln]
            return ln
        labels = {ln: ln.settings.get("style") for ln in self.lines}
        for i, a in enumerate(self.lines):
            for b in self.lines[i + 1:]:
                la, lb = labels[a], labels[b]
                if la is not None and lb is not None:
                    if la == lb:
                        parent[root(a)] = root(b)
                    continue
                linked = False
                for ga in a.glyphs:
                    for gb in b.glyphs:
                        if (ga.kind != "punct" and ga.char == gb.char and abs(ga.size - gb.size) <= 1
                                and self._shape_match(ga, gb) and self._shape_match(gb, ga)):
                            linked = True
                            break
                    if linked:
                        break
                if linked:
                    parent[root(a)] = root(b)
        groups = {}
        for ln in self.lines:
            groups.setdefault(root(ln), []).append(ln)
        self.style_groups = sorted((sorted(g, key=lambda ln: ln.number) for g in groups.values()), key=lambda g: g[0].number)
        for n, group in enumerate(self.style_groups, 1):
            for ln in group:
                ln.style = n

    # ---- step 4: did the script read the old text correctly?
    def _self_check(self):
        """Refuse when a glyph looks clearly closer to another character than to its own copies (MISLABEL_MARGIN)."""
        checked = 0
        for line in self.lines:
            for g in line.glyphs:
                g.verified = False
                if g.kind == "punct":
                    continue
                twins = [t for ln in self.lines if ln.style == line.style for t in ln.glyphs
                         if t is not g and t.char == g.char and abs(t.size - g.size) <= 1]
                if not twins:
                    continue
                same = min(coverage_distance(g.cov, t.cov) for t in twins)
                others = [(coverage_distance(g.cov, o.cov), o) for ln in self.lines if ln.style == line.style
                          for o in ln.glyphs if o.kind == g.kind and o.char != g.char and abs(o.size - g.size) <= 1]
                if others:
                    nearest, other = min(others, key=lambda item: item[0])
                    if nearest < MISLABEL_MARGIN * same:
                        raise EditRefused(
                            f"Line {line.number}: the {g.char!r} at x={g.source['x']} looks more like the "
                            f"{other.char!r} in line {other.line.number} than like the other {g.char!r}s. Check "
                            "the text of the lines in the preview; if it is right, the letters are too small "
                            "or too close for me to read safely.")
                g.verified = True
                checked += 1
        self.verified_glyphs = checked

    # ---- step 5: choose glyphs
    def target_size(self, line, char, position, word):
        kind = kind_of(char)
        if kind == "digit":
            return line.digit_size or self._group_size(line, "digit")
        if kind == "letter":
            if line.small_caps:
                first = position == 0 or not any(c.isalpha() for c in word[:position])
                return line.cap_size if first else line.letter_size
            return line.letter_size or self._group_size(line, "letter")
        return 0

    def _group_size(self, line, kind):
        sizes = [g.size for ln in self.lines if ln.style == line.style for g in ln.glyphs if g.kind == kind]
        return Counter(sizes).most_common(1)[0][0] if sizes else line.strong[3] - line.strong[1] + 1

    def pick(self, line, char, size):
        """The glyph for char: from the same style group and size, turned, or drawn with a font."""
        use = line.settings.get("use", {}).get(char)
        pool = [g for ln in self.lines for g in ln.glyphs
                if g.char == char and (ln.number == use if use else ln.style == line.style)]
        kind = kind_of(char)
        if kind == "punct":
            ranked = sorted(pool, key=lambda g: (g.line is not line, g.line.number, g.source["x"]))
            if ranked:
                return ranked[0]
        else:
            fitting = [g for g in pool if abs(g.size - size) <= 1]
            ranked = sorted(fitting, key=lambda g: (not g.verified, g.line is not line, abs(g.size - size), g.line.number, g.source["x"]))
            if ranked:
                return ranked[0]
            if use:
                raise InputProblem(f"Line {line.number}: line {use} has no {char!r} of the right size to use.")
        twin = TURNED.get(char)
        if twin:
            base = [g for ln in self.lines if ln.style == line.style for g in ln.glyphs
                    if g.char == twin and abs(g.size - size) <= 1]
            if base:
                return sorted(base, key=lambda g: (not g.verified, g.line is not line, g.line.number))[0].turned(char)
        elsewhere = [g for ln in self.lines if ln.style != line.style for g in ln.glyphs
                     if g.char == char and abs(g.size - size) <= 1]
        if elsewhere and line.settings.get("style") is None:
            other = elsewhere[0].line
            raise InputProblem(
                f"Line {line.number} needs {char!r}. I found one only in line {other.number}, and I cannot "
                f"tell whether lines {line.number} and {other.number} use the same font. Look at the lines "
                "preview. If they match, give both lines the same \"style\" label in the edits file; if not, "
                "give them different labels.")
        if kind == "punct":
            raise EditRefused(f"Line {line.number}: the ad has no {char!r} that I can copy.")
        return self.font_glyph(line, char, size)

    def font_scores(self, line, kind):
        """Fonts ranked by how well they re-draw this style group's own glyphs of one kind."""
        key = (line.style, kind)
        if key not in self._font_scores:
            seen, samples = set(), []
            for ln in self.lines:
                if ln.style != line.style:
                    continue
                for g in ln.glyphs:
                    if g.kind == kind and g.char not in seen:
                        seen.add(g.char)
                        samples.append(g)
            if not samples:
                samples = [g for ln in self.lines if ln.style == line.style for g in ln.glyphs if g.kind != "punct"]
            scores = score_fonts(samples[:12], self.font_upload)
            if not scores:
                raise EnvironmentProblem("I could not load any font to draw a missing character. The skill package may be incomplete.")
            self._font_scores[key] = scores
        return self._font_scores[key]

    def font_glyph(self, line, char, size):
        choices = self.font_scores(line, kind_of(char))
        if self.substitute:
            chosen = [c for c in choices if c["font"] == self.substitute]
            if not chosen:
                raise InputProblem(f"The substitute font {self.substitute!r} is not one I have. "
                                   f"I have: {', '.join(c['font'] for c in choices)}.")
            choices = chosen
        for choice in choices:
            cov = render_char(choice["path"], char, size)
            if cov is None:
                continue
            ink = [i for i, row in enumerate(cov) if max(row) > 0.3]
            if ink:
                cov = cov[:ink[-1] + 1]  # a date or a time sits on the baseline
            g = Glyph(char, cov, None, len(cov[0]), len(cov), 0, "font",
                      {"font": choice["font"], "origin": choice["origin"], "fit_error": choice["error"],
                       "chosen_by": "seller" if self.substitute else "best score"})
            g.kind, g.line, g.size, g.verified = kind_of(char), line, size, False
            return g
        raise EditRefused(f"Line {line.number}: no font that I have can draw the character {char!r}.")

    # ---- drawing
    def spacing(self, line):
        letter_gap, space_gap, punct_gap = line.gaps()
        letter_gap += line.settings.get("letter_spacing", 0)
        punct_gap += line.settings.get("letter_spacing", 0)
        space_gap += line.settings.get("word_spacing", 0)
        return max(0, letter_gap), max(1, space_gap), max(0, punct_gap)

    def layout(self, line, text, letter_gap, space_gap, punct_gap):
        glyphs, gaps = [], []
        pending_space = False
        word, position = "", 0
        for ch in text:
            if ch == " ":
                pending_space = True
                word, position = "", 0
                continue
            if glyphs:
                gaps.append(space_gap if pending_space else (punct_gap if ch in PUNCTUATION else letter_gap))
            pending_space = False
            word += ch
            glyphs.append(self.pick(line, ch, self.target_size(line, ch, position, word)))
            position += 1
        return glyphs, gaps

    def plan(self, line):
        """Where each glyph of the line's new text goes.

        Returns (placements, spans): placements is a list of (glyph, x, is_new) for the
        whole new line; spans are the column ranges that change. Words that do not
        change keep their glyphs in place. A changed word is rebuilt with the line's
        own spacing and centered where the old word was. When a changed word would
        run into its neighbor, or the number of words changes, the whole line is rebuilt.
        """
        letter_gap, space_gap, punct_gap = self.spacing(line)
        nudge = line.settings.get("nudge_x", 0)
        old_words = line.text.split(" ")
        new_words = line.new.split(" ")
        if len(old_words) == len(new_words) and line.settings.get("align") is None:
            placements, spans, i, taken = [], [], 0, []
            for ow, nw in zip(old_words, new_words):
                n = len(ow)
                runs = line.runs[i:i + n]
                kept = line.glyphs[i:i + n]
                i += n
                if ow == nw:
                    placements += [(g, s, False) for g, (_, s, _) in zip(kept, runs)]
                    taken.append((runs[0][1], runs[-1][2]))
                    continue
                glyphs, gaps = self.layout(line, nw, letter_gap, space_gap, punct_gap)
                width = sum(g.width for g in glyphs) + sum(gaps)
                start = int(round((runs[0][1] + runs[-1][2]) / 2 - (width - 1) / 2)) + nudge
                x = start
                for g, gap in zip(glyphs, gaps + [0]):
                    placements.append((g, x, True))
                    x += g.width + gap
                spans.append((min(runs[0][1], start) - 1, max(runs[-1][2], start + width - 1) + 1))
                taken.append((start, start + width - 1))
            taken.sort()
            if all(s2 - e1 - 1 >= max(1, letter_gap) for (_, e1), (s2, _) in zip(taken, taken[1:])):
                return placements, spans
        glyphs, gaps = self.layout(line, line.new, letter_gap, space_gap, punct_gap)
        first, last = line.runs[0][1], line.runs[-1][2]
        width = sum(g.width for g in glyphs) + sum(gaps)
        align = line.settings.get("align", "center")
        if align == "left":
            start = first
        elif align == "right":
            start = last - width + 1
        else:
            start = int(round((first + last) / 2 - (width - 1) / 2))
        start += nudge
        placements, x = [], start
        for g, gap in zip(glyphs, gaps + [0]):
            placements.append((g, x, True))
            x += g.width + gap
        return placements, [(min(first, start) - 1, max(last, start + width - 1) + 1)]

    def touching_groups(self):
        """Lines whose faint edges touch are changed together, as one block."""
        groups = []
        for line in self.lines:
            found = [g for g in groups if any(other in g for other in line.touching)]
            merged = [line]
            for g in found:
                merged += g
                groups.remove(g)
            groups.append(merged)
        return [sorted(g, key=lambda ln: ln.number) for g in groups]

    def apply(self, out):
        boxes = []
        self.placed = {}
        for group in self.touching_groups():
            if not any(ln.new is not None for ln in group):
                continue
            if len(group) == 1:
                boxes += self.draw_line(group[0], out)
            else:
                boxes.append(self.draw_block(group, out))
        return boxes

    def draw_line(self, line, out):
        placements, spans = self.plan(line)
        boxes = []
        for x0, x1 in spans:
            box = (x0, line.top, x1, line.bottom)
            self._check_clear(line, box)
            for y in range(line.top, line.bottom + 1):
                for x in range(x0, x1 + 1):
                    out.px[x, y] = line.background
            boxes.append(box)
        for g, x, is_new in placements:
            if is_new:
                self.stamp(line, out, g, x)
                self.used.append(self._record(line, g))
        self.placed[line] = placements
        return boxes

    def _record(self, line, g):
        item = {"line": line.number, "char": g.char, "method": g.method, **g.source}
        if g.method == "ad":
            item["checked_against_copies"] = g.verified
        return item

    def draw_block(self, group, out):
        """Clear the block of touching lines, then draw every glyph of every line again."""
        if len({ln.background for ln in group}) > 1:
            raise EditRefused(f"Lines {', '.join(str(ln.number) for ln in group)} touch and have different backgrounds.")
        plans = {}
        x0 = min(ln.box[0] for ln in group) - 1
        x1 = max(ln.box[2] for ln in group) + 1
        for ln in group:
            if ln.new is None:
                plans[ln] = [(g, s, False) for g, (_, s, _) in zip(ln.glyphs, ln.runs)]
            else:
                placements, spans = self.plan(ln)
                plans[ln] = placements
                x0 = min([x0] + [s for s, _ in spans])
                x1 = max([x1] + [e for _, e in spans])
        top = min(ln.top for ln in group)
        bottom = max(ln.bottom for ln in group)
        if x0 < 0 or x1 >= self.ad.width:
            raise FitProblem(f"Line {group[0].number}: the new text does not fit inside the ad.")
        for y in range(top, bottom + 1):
            for x in range(x0, x1 + 1):
                inside = any(ln.box[0] - 1 <= x <= ln.box[2] + 1 and ln.box[1] <= y <= ln.box[3] for ln in group)
                if not inside and distance(self.ad.get(x, y), group[0].background) > BACKGROUND_TOLERANCE:
                    raise FitProblem(
                        f"Line {group[0].number}: the new text is wider than the old text, and it "
                        "would cover something next to it. Shorten the text, or ask for the ad's source file.")
        for y in range(top, bottom + 1):
            for x in range(x0, x1 + 1):
                out.px[x, y] = group[0].background
        for ln in group:
            for g, x, is_new in plans[ln]:
                self.stamp(ln, out, g, x)
                if is_new:
                    self.used.append(self._record(ln, g))
            if ln.new is not None:
                self.placed[ln] = plans[ln]
        return (x0, top, x1, bottom)

    def _check_clear(self, line, box):
        """Refuse when the area to repaint holds anything but this line's text and background."""
        x0, y0, x1, y1 = box
        if x0 < 0 or x1 >= self.ad.width:
            raise FitProblem(f"Line {line.number}: the new text {line.new!r} does not fit inside the ad.")
        lx0, _, lx1, _ = line.box
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                if lx0 - 1 <= x <= lx1 + 1:
                    continue
                if distance(self.ad.get(x, y), line.background) > BACKGROUND_TOLERANCE:
                    raise FitProblem(
                        f"Line {line.number}: the new text {line.new!r} is wider than the old text, "
                        "and it would cover something next to it. Shorten the text, or ask for the "
                        "ad's source file.")

    def stamp(self, line, out, g, x):
        top = line.baseline + g.descent - g.height + 1 + line.settings.get("nudge_y", 0)
        for gy, row in enumerate(g.cov):
            for gx, c in enumerate(row):
                if c <= 0:
                    continue
                px, py = x + gx, top + gy
                if not (line.top <= py <= line.bottom):
                    raise FitProblem(f"Line {line.number}: a character of the new text does not fit in the line's height.")
                current = line.coverage_of(out.get(px, py))
                if c <= current:
                    continue
                if g.pixels is not None and g.method in ("ad", "turned") and g.line.same_colors(line):
                    out.px[px, py] = g.pixels[gy][gx]
                else:
                    out.px[px, py] = tuple(int(round(b + c * s)) for b, s in zip(line.background, line.span))

    # ---- step 7: read the new text back
    def read_back(self, edited):
        """Cut each edited line of the saved ad again, with its new text, and check every glyph.

        This proves that words are apart, that letters do not run together, and that
        each glyph cut again from the saved file is where it was put and has the shape
        of the glyph that was placed. It does not prove that the placed glyph is the
        right character: the labels come from the edits file, and the seller's zoomed
        approval checks them.
        """
        ad = Ad(edited)
        results = []
        for line, placements in sorted(self.placed.items(), key=lambda item: item[0].number):
            xs = [x for _, x, _ in placements] + [x + g.width - 1 for g, x, _ in placements]
            box = [min(min(xs), line.strong[0]), line.strong[1], max(max(xs), line.strong[2]), line.strong[3]]
            others = [ln.given_box for ln in self.lines if ln is not line]
            try:
                again = Line(ad, line.index, {"box": [max(0, box[0]), box[1], min(ad.width - 1, box[2]), box[3]], "text": line.new})
                again.settings = line.settings
                again.grow(others)
                again.prepare([ln for ln in self.lines if ln is not line])
                again.segment()
            except AdProblem as problem:
                raise EditRefused(f"Line {line.number}: I could not read the new text back ({problem}). Nothing was delivered.")
            for (g, x, _), (char, s, e) in zip(placements, again.runs):
                if abs(s - x) > 1 or abs(e - (x + g.width - 1)) > 1:
                    raise EditRefused(
                        f"Line {line.number}: when I read the new text back, the {g.char!r} was not where I put "
                        "it, so letters may run together. Try more letter spacing. Nothing was delivered.")
                # Punctuation is always a copy of the ad's own mark (a missing mark is refused, never
                # drawn), and a period has so little ink that one edge pixel of a neighbor dominates
                # the measure. So only letters and digits get the shape check.
                if char not in PUNCTUATION and coverage_distance(g.cov, again.glyph(char, s, e).cov) > READ_BACK_TOLERANCE:
                    raise CheckFailed(
                        f"Line {line.number}: when I read the new text back, the {g.char!r} did not look like "
                        "the glyph I placed. Nothing was delivered.")
            results.append({"line": line.number, "text": line.new, "glyphs_read_back": len(again.runs)})
        return results


# ---------------------------------------------------------------- checks and outputs

def changed_mask(original, edited):
    """A grayscale image that is not zero where any channel (alpha too) differs.

    Do not call getbbox() on an RGBA difference: for RGBA, Pillow looks only at the
    alpha channel, and two opaque images differ in alpha nowhere. So every band is
    merged into one grayscale mask first.
    """
    bands = ImageChops.difference(original, edited).split()
    mask = bands[0]
    for band in bands[1:]:
        mask = ImageChops.lighter(mask, band)
    return mask


def count_nonzero(mask):
    return mask.size[0] * mask.size[1] - mask.histogram()[0]


def pixels_changed_outside(original, edited, boxes):
    """Count pixels that differ between the two images outside the boxes (inclusive)."""
    if original.size != edited.size or original.mode != edited.mode:
        return None
    mask = changed_mask(original, edited)
    draw = ImageDraw.Draw(mask)
    for x0, y0, x1, y1 in boxes:
        draw.rectangle((x0, y0, x1, y1), fill=0)
    return count_nonzero(mask)


def pixels_changed(original, edited):
    return count_nonzero(changed_mask(original, edited))


def write_before_after(original, edited, boxes, path):
    before = original.convert("RGB")
    after = edited.convert("RGB")
    k = 1 if before.width >= 700 else 2
    full_w, full_h = before.width * k, before.height * k
    x0 = max(0, min(b[0] for b in boxes) - 12)
    y0 = max(0, min(b[1] for b in boxes) - 12)
    x1 = min(before.width, max(b[2] for b in boxes) + 13)
    y1 = min(before.height, max(b[3] for b in boxes) + 13)
    zk = max(2, min(8, 700 // max(1, x1 - x0)))
    zb = before.crop((x0, y0, x1, y1)).resize(((x1 - x0) * zk, (y1 - y0) * zk), Image.NEAREST)
    za = after.crop((x0, y0, x1, y1)).resize(((x1 - x0) * zk, (y1 - y0) * zk), Image.NEAREST)
    label = 22
    width = max(full_w * 2 + 30, zb.width * 2 + 30)
    height = label + max(full_h, 1) + 20 + label + zb.height + 10
    canvas = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    draw.text((4, 4), "BEFORE", fill=(0, 0, 0))
    draw.text((full_w + 34, 4), "AFTER", fill=(0, 0, 0))
    canvas.paste(before.resize((full_w, full_h), Image.NEAREST), (0, label))
    canvas.paste(after.resize((full_w, full_h), Image.NEAREST), (full_w + 30, label))
    zy = label + full_h + 20
    draw.text((4, zy + 4), f"BEFORE, {zk}x", fill=(0, 0, 0))
    draw.text((zb.width + 34, zy + 4), f"AFTER, {zk}x", fill=(0, 0, 0))
    canvas.paste(zb, (0, zy + label))
    canvas.paste(za, (zb.width + 30, zy + label))
    canvas.save(path, "PNG")


def load_edits(path):
    try:
        with open(path, encoding="utf-8") as handle:
            spec = json.load(handle)
    except FileNotFoundError:
        raise InputProblem("I could not find the edits file.")
    except ValueError:
        raise InputProblem("The edits file is not valid JSON.")
    if not isinstance(spec, dict):
        raise InputProblem("The edits file must be a JSON object.")
    allowed = {"requested_by", "lines", "note", "substitute_font"}
    extra = set(spec) - allowed
    if extra:
        raise InputProblem(f"The edits file has fields I do not know: {', '.join(sorted(extra))}.")
    if "substitute_font" in spec and (not isinstance(spec["substitute_font"], str) or not spec["substitute_font"].strip()):
        raise InputProblem("substitute_font must be the file name of a font, for example Copse-Regular.ttf.")
    if not isinstance(spec.get("requested_by"), str) or not spec["requested_by"].strip():
        raise InputProblem("The edits file must say who asked for the change (requested_by).")
    lines = spec.get("lines")
    if not isinstance(lines, list) or not lines or len(lines) > MAX_LINES:
        raise InputProblem(f"The edits file must have 1 to {MAX_LINES} lines.")
    changes = 0
    for n, line in enumerate(lines, 1):
        if not isinstance(line, dict):
            raise InputProblem(f"Line {n} of the edits file must be an object.")
        if "box" not in line:
            raise InputProblem(f"Line {n} of the edits file has no box. Copy it from the lines command.")
        box = line["box"]
        if (not isinstance(box, list) or len(box) != 4
                or not all(isinstance(v, int) and not isinstance(v, bool) for v in box)):
            raise InputProblem(f"Line {n}: the box must be a list of four whole numbers [x0, y0, x1, y1].")
        extra = set(line) - {"box", "text", "new", "align"} - set(SETTINGS) - {"style", "use"}
        if extra:
            raise InputProblem(f"Line {n} of the edits file has fields I do not know: {', '.join(sorted(extra))}.")
        for field in ("text", "new"):
            if field == "new" and field not in line:
                continue
            value = line.get(field)
            if field == "text" and "text" not in line:
                raise InputProblem(f"Line {n} of the edits file has no text.")
            if not isinstance(value, str) or not value.strip() or len(value) > MAX_TEXT_CHARS:
                raise InputProblem(f"Line {n}: {field} must be text of 1 to {MAX_TEXT_CHARS} characters.")
            if value != value.strip() or "  " in value:
                raise InputProblem(f"Line {n}: {field} must not start or end with a space, or have two spaces together.")
            bad = sorted(set(value) - SAFE_TEXT)
            if bad:
                raise InputProblem(f"Line {n}: {field} has characters I cannot draw: {''.join(bad)}")
        if line.get("align", "center") not in ("left", "center", "right"):
            raise InputProblem(f"Line {n}: align must be left, center, or right.")
        for name, (low, high) in SETTINGS.items():
            if name in line:
                value = line[name]
                if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
                    raise InputProblem(f"Line {n}: {name} must be a whole number from {low} to {high}.")
        if "style" in line and (not isinstance(line["style"], str) or not line["style"].strip() or len(line["style"]) > 20):
            raise InputProblem(f"Line {n}: style must be a short label, for example \"A\".")
        if "use" in line:
            use = line["use"]
            if (not isinstance(use, dict) or not all(isinstance(k, str) and len(k) == 1 for k in use)
                    or not all(isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= len(lines) for v in use.values())):
                raise InputProblem(f"Line {n}: use must map one character to a line number, for example {{\"6\": 3}}.")
        if "new" in line and line["new"] != line["text"]:
            changes += 1
        elif "new" in line:
            del line["new"]
    if not changes:
        raise InputProblem("The edits file changes nothing. Give at least one line a new text.")
    return spec


def output_paths(out_dir, ad_path):
    stem = os.path.splitext(os.path.basename(ad_path))[0]
    return stem, {
        "edited": os.path.join(out_dir, f"{stem}-edited.png"),
        "before_after": os.path.join(out_dir, f"{stem}-before-after.png"),
        "manifest": os.path.join(out_dir, f"{stem}-edit-manifest.json"),
    }


def edit(ad_path, edits_path, out_dir, limit=DEFAULT_LIMIT, font=None, font_license=None):
    """Make the edit. The three output files appear only when every check passed.

    The files are written under temporary names and moved into place at the end. A
    refusal or a failure removes the temporary files, and also removes the outputs of
    an earlier run for the same ad, so that a refused rerun cannot leave an old or a
    refused file that looks delivered.
    """
    build_ads.check_environment()
    stem, final = output_paths(out_dir, ad_path)
    for path in final.values():
        if os.path.isfile(path):
            os.remove(path)
    temp = {key: os.path.join(out_dir, f".{os.path.basename(path)}.tmp") for key, path in final.items()}
    try:
        result = _edit(ad_path, edits_path, out_dir, limit, font, font_license, stem, final, temp)
        for key in ("edited", "before_after", "manifest"):
            os.replace(temp[key], final[key])
        return result
    finally:
        for path in temp.values():
            if os.path.isfile(path):
                os.remove(path)


def _edit(ad_path, edits_path, out_dir, limit, font, font_license, stem, final, temp):
    spec = load_edits(edits_path)
    if font:
        check_font_upload(font, font_license)
    image, facts = load_ad(ad_path)
    ad = Ad(image)
    editor = Editor(ad, spec, font)
    out_image = image.copy()
    out = Ad(out_image)
    boxes = editor.apply(out)
    os.makedirs(out_dir, exist_ok=True)
    out_image.save(temp["edited"], "PNG", optimize=True)

    # Prove the properties on the file as saved, read back from disk.
    with Image.open(temp["edited"]) as saved:
        saved.load()
        saved_copy = saved.copy()
    if saved_copy.size != image.size:
        raise CheckFailed("The edited ad came out at a different size. Nothing was delivered.")
    if saved_copy.mode != image.mode:
        raise CheckFailed("The edited ad came out in a different color mode. Nothing was delivered.")
    outside = pixels_changed_outside(image, saved_copy, boxes)
    if outside != 0:
        raise CheckFailed(f"{outside} pixels outside the edited boxes changed. Nothing was delivered.")
    read_back = editor.read_back(saved_copy)
    inside = pixels_changed(image, saved_copy)
    size = os.path.getsize(temp["edited"])
    write_before_after(image, saved_copy, boxes, temp["before_after"])
    over = size > limit
    result_warnings = list(editor.warnings)
    if over:
        result_warnings.append(
            f"The edited ad is {size:,} bytes, over the {limit:,}-byte limit. It is lossless, "
            "so that no other pixel changes. Ask whether the publisher accepts this size.")
    if facts.get("converted_to"):
        result_warnings.append(f"The ad was in {facts['mode']} mode; the edited ad is in {facts['converted_to']} mode.")
    fonts = {f"style {style} {kind}": scores for (style, kind), scores in editor._font_scores.items()}
    manifest = {
        "tool": TOOL,
        "renderer_version": build_ads.RENDERER_VERSION,
        "requested_by": spec["requested_by"],
        "original": facts,
        "edited": {"file": os.path.basename(final["edited"]), "bytes": size, "sha256": sha256_file(temp["edited"]),
                   "pixels": list(saved_copy.size), "mode": saved_copy.mode, "byte_limit": limit, "over_limit": over},
        "lines": [
            {"line": ln.number, "box": list(ln.box), "text": ln.text, "new": ln.new, "style_group": ln.style,
             "small_caps": ln.small_caps, "background": to_hex(ln.background), "text_color": to_hex(ln.color),
             "settings": {k: v for k, v in ln.settings.items() if k in SETTINGS or k in ("align", "style", "use")}}
            for ln in editor.lines],
        "style_groups": [[ln.number for ln in group] for group in editor.style_groups],
        "glyphs_checked_against_copies": editor.verified_glyphs,
        "read_back": read_back,
        "substitute_font": spec.get("substitute_font"),
        "changed_boxes": [list(b) for b in boxes],
        "pixels_changed_inside_boxes": inside,
        "pixels_changed_outside_boxes": outside,
        "glyphs": editor.used,
        "fonts_scored": {kind: [{k: v for k, v in s.items() if k != "path"} for s in scores]
                         for kind, scores in sorted(fonts.items())},
        "warnings": result_warnings,
    }
    if font:
        manifest["uploaded_font"] = {"file": os.path.basename(font), "sha256": sha256_file(font),
                                     "license": FONT_LICENSES[font_license]}
    with open(temp["manifest"], "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2, ensure_ascii=False)
    return {
        "ok": True,
        "edited": final["edited"],
        "before_after": final["before_after"],
        "manifest": final["manifest"],
        "bytes": size,
        "over_limit": over,
        "pixels_changed_outside_boxes": outside,
        "glyph_methods": dict(Counter(g["method"] for g in editor.used)),
        "style_groups": [[ln.number for ln in group] for group in editor.style_groups],
        "read_back": read_back,
        "warnings": result_warnings,
    }


def lines_command(ad_path, region_text, out_dir):
    build_ads.check_environment()
    image, facts = load_ad(ad_path)
    ad = Ad(image)
    region = parse_box(region_text, image.size) if region_text else (0, 0, ad.width - 1, ad.height - 1)
    background, boxes = find_lines(ad, region)
    if not boxes:
        raise InputProblem("I found no text in that region of the ad.")
    os.makedirs(out_dir, exist_ok=True)
    stem = os.path.splitext(os.path.basename(ad_path))[0]
    preview = os.path.join(out_dir, f"{stem}-lines-preview.png")
    write_lines_preview(ad, region, boxes, preview)
    return {
        "ok": True,
        "ad": facts,
        "background": to_hex(background),
        "lines": [{"line": n, "box": list(b), "pixels": [b[2] - b[0] + 1, b[3] - b[1] + 1]} for n, b in enumerate(boxes, 1)],
        "preview": preview,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Change text in a finished ad.")
    sub = parser.add_subparsers(dest="command", required=True)
    p_lines = sub.add_parser("lines", help="find and number the lines of text in a region")
    p_lines.add_argument("ad")
    p_lines.add_argument("--region", help="X0,Y0,X1,Y1 (default: the whole ad)")
    p_lines.add_argument("--out", required=True)
    p_apply = sub.add_parser("apply", help="make the edited ad")
    p_apply.add_argument("ad")
    p_apply.add_argument("edits")
    p_apply.add_argument("--out", required=True)
    p_apply.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    p_apply.add_argument("--font")
    p_apply.add_argument("--font-license", choices=sorted(FONT_LICENSES))
    args = parser.parse_args(argv)
    try:
        if args.command == "lines":
            result = lines_command(args.ad, args.region, args.out)
        else:
            result = edit(args.ad, args.edits, args.out, args.limit, args.font, args.font_license)
    except AdProblem as problem:
        print(json.dumps({"ok": False, "kind": problem.kind, "problem": str(problem)}, indent=2))
        print(f"PROBLEM: {problem}", file=sys.stderr)
        return problem.exit_code
    except Exception:
        message = "Something went wrong inside the ad editor. Nothing was delivered."
        print(json.dumps({"ok": False, "kind": "unexpected", "problem": message}, indent=2))
        print(f"PROBLEM: {message}", file=sys.stderr)
        traceback.print_exc()
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
