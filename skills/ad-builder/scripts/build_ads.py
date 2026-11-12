#!/usr/bin/env python3
"""Render one Ad Builder ad set: five display ad sizes, each at or under the byte limit.

Usage:
    python build_ads.py REQUEST.json --out OUTPUT_DIR

The request format is in reference/request-format.md. The sizes, layouts, and the
byte limit are in reference/sizes.json. This script makes every layout decision;
the assistant only supplies content. An optional seller photo uses each size's
photo_layout from sizes.json. An optional font is a built-in style or a font file
that the seller uploads.

The set is all or nothing. The images are built in a temporary folder and moved
to OUTPUT_DIR only after all five pass their checks. On any problem, nothing is
published, a plain-words message goes to stderr, and stdout gets a JSON result
with "ok": false.

Exit codes: 0 done, 1 unexpected error, 2 input problem, 3 copy does not fit,
4 a size cannot get under the byte limit, 5 this workspace cannot run the script.
"""

import argparse
import colorsys
import hashlib
import io
import json
import os
import platform
import re
import shutil
import struct
import sys
import tempfile
import traceback
import unicodedata
import warnings
import zipfile
from collections import Counter

try:
    import PIL
    from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps, ImageStat
except ImportError:  # reported in plain words by check_environment()
    PIL = None

RENDERER_VERSION = "1.3.1"
MIN_PILLOW = (8, 2)

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC_PATH = os.path.join(SKILL_DIR, "reference", "sizes.json")
FONT_DIR = os.path.join(SKILL_DIR, "assets", "fonts")
FONT_FILES = {
    "regular": os.path.join(FONT_DIR, "LiberationSans-Regular.ttf"),
    "bold": os.path.join(FONT_DIR, "LiberationSans-Bold.ttf"),
}
# One open-license font per style. "sans" is the default and uses FONT_FILES.
FONT_STYLES = {
    "sans": {"family": "Liberation Sans", "regular": "LiberationSans-Regular.ttf", "bold": "LiberationSans-Bold.ttf", "license_file": "OFL-LiberationSans.txt"},
    "serif": {"family": "Source Serif 4", "regular": "SourceSerif4-Regular.ttf", "bold": "SourceSerif4-Bold.ttf", "license_file": "OFL-SourceSerif4.txt"},
    "slab": {"family": "Zilla Slab", "regular": "ZillaSlab-Regular.ttf", "bold": "ZillaSlab-Bold.ttf", "license_file": "OFL-ZillaSlab.txt"},
    "condensed": {"family": "Oswald", "regular": "Oswald-Regular.ttf", "bold": "Oswald-Bold.ttf", "license_file": "OFL-Oswald.txt"},
}
DEFAULT_STYLE = "sans"
# The seller's answer when asked about the right to use an image that the assistant
# got from the web (BBA1-4923). The operator decided on 2026-11-12 that the assistant
# may use a logo or a photo from the advertiser's own website when the seller confirms.
IMAGE_RIGHTS = {
    "advertiser_site": "the seller confirmed that the image is from the advertiser's own website",
    "advertiser_approved": "the seller confirmed that the advertiser approved its use",
}

# The seller's answer when asked about the license of an uploaded font.
FONT_LICENSES = {
    "client": "the client supplied the font",
    "banner": "The Banner holds a license for the font",
}
MAX_FONT_UPLOADS = 20
MAX_FONT_FILE_BYTES = 25_000_000
MAX_FONT_ZIP_ENTRIES = 500
MAX_FONT_ZIP_BYTES = 100_000_000
SFNT_MAGIC = (b"\x00\x01\x00\x00", b"true", b"OTTO")

MAX_LOGO_FILE_BYTES = 25_000_000
MAX_LOGO_PIXELS = 40_000_000
# The photo gets the same file checks as the logo, so it shares these limits.

# Two colors this close (per channel, 0-255) count as the same backdrop.
BACKDROP_TOLERANCE = 24
# A logo framed by its own backdrop keeps this share of the mark's longer side on each edge.
LOGO_MARGIN = 0.15

FOCUS_POINTS = {
    "center": (0.5, 0.5),
    "left": (0.0, 0.5),
    "right": (1.0, 0.5),
    "top": (0.5, 0.0),
    "bottom": (0.5, 1.0),
    "top-left": (0.0, 0.0),
    "top-right": (1.0, 0.0),
    "bottom-left": (0.0, 1.0),
    "bottom-right": (1.0, 1.0),
}
MAX_TEXT_CHARS = 300
LINE_SPACING = 1.18
SOURCES = ("supplied", "found", "drafted")

EXIT_UNEXPECTED = 1


class AdProblem(Exception):
    """A problem the seller can act on. The message is shown to them as is."""

    exit_code = 2
    kind = "input"


class InputProblem(AdProblem):
    pass


class FitProblem(AdProblem):
    exit_code = 3
    kind = "fit"


class SizeProblem(AdProblem):
    exit_code = 4
    kind = "size"


class EnvironmentProblem(AdProblem):
    exit_code = 5
    kind = "environment"


# ---------------------------------------------------------------- environment


def open_bundled_font(path, px):
    """Open a font file from the skill package, or raise EnvironmentProblem in plain words.

    truetype() does not fail on a missing path. It loads a system font with the
    same file name if it finds one, so the file must be checked first.
    """
    try:
        if not os.path.isfile(path):
            raise OSError(path)
        return ImageFont.truetype(path, px)
    except Exception:  # OSError for a missing or bad file, ImportError when Pillow lacks FreeType
        raise EnvironmentProblem(
            f"The ad builder could not load its font file ({os.path.basename(path)}). "
            "The skill package may be incomplete. No ads were made."
        )


def check_environment():
    """Return Pillow's version, or raise EnvironmentProblem in plain words."""
    if PIL is None:
        raise EnvironmentProblem(
            "This workspace does not have the image library (Pillow) that the ad "
            "builder needs, so I cannot make the ads. No ads were made."
        )
    version = getattr(PIL, "__version__", "0")
    parts = tuple(int(p) for p in re.findall(r"\d+", version)[:2])
    if parts < MIN_PILLOW:
        raise EnvironmentProblem(
            f"This workspace has an old image library (Pillow {version}). The ad "
            f"builder needs version {MIN_PILLOW[0]}.{MIN_PILLOW[1]} or newer. No ads were made."
        )
    for path in FONT_FILES.values():
        open_bundled_font(path, 12)
    try:
        for fmt in ("PNG", "JPEG"):
            Image.new("RGB", (8, 8), (255, 255, 255)).save(io.BytesIO(), fmt)
    except Exception:
        raise EnvironmentProblem(
            "The image library in this workspace cannot save PNG and JPEG files. "
            "No ads were made."
        )
    return version


def load_spec(path=SPEC_PATH):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


# ---------------------------------------------------------------- request


def _clean_text(value, field):
    if not isinstance(value, str):
        raise InputProblem(f"The {field} must be text.")
    text = " ".join(value.split())
    for char in text:
        if unicodedata.category(char) in ("Cc", "Cf", "Co", "Cs"):
            raise InputProblem(f"The {field} contains a hidden or control character. Retype it and try again.")
    if not text:
        raise InputProblem(f"The {field} is empty.")
    if len(text) > MAX_TEXT_CHARS:
        raise InputProblem(f"The {field} is longer than {MAX_TEXT_CHARS} characters. Shorten it.")
    return text


def _check_keys(obj, allowed, where):
    if not isinstance(obj, dict):
        raise InputProblem(f"The request's {where} section has the wrong shape.")
    extra = sorted(set(obj) - set(allowed))
    if extra:
        raise InputProblem(f"The request's {where} section has fields the ad builder does not know: {', '.join(extra)}.")


def _source(obj, field, allowed=SOURCES, detail_for_found=True):
    source = obj.get("source")
    if source not in allowed:
        raise InputProblem(f"Say where the {field} came from: one of {', '.join(allowed)}.")
    detail = obj.get("detail", "")
    if not isinstance(detail, str):
        raise InputProblem(f"The note on where the {field} came from must be text.")
    if detail_for_found and source == "found" and not detail.strip():
        raise InputProblem(f"The {field} was found, so say where (for example, the web address).")
    return source, " ".join(detail.split())


def _image_rights(obj, field, source):
    """The seller's answer on the right to use an image. Required when the assistant found it."""
    rights = obj.get("rights")
    if rights is None:
        if source == "found":
            raise InputProblem(
                f"The {field} came from the web, so the seller must confirm that it is from the "
                f"advertiser's own website, or that the advertiser approved it. Set rights to one of: "
                f"{', '.join(IMAGE_RIGHTS)}."
            )
        return None
    if rights not in IMAGE_RIGHTS:
        raise InputProblem(f"The {field} rights must be one of: {', '.join(IMAGE_RIGHTS)}.")
    return rights


def _image_url(obj, field, source):
    """The web address an image came from. Required when the assistant found the image."""
    url = obj.get("url")
    if url is None:
        if source == "found":
            raise InputProblem(f"The {field} was found on the web, so give the address of the image file in url.")
        return None
    if not isinstance(url, str) or not re.fullmatch(r"https?://[^\s/]+\S*", url.strip()) or len(url.strip()) > 2000:
        raise InputProblem(f"The {field} url must be a web address that starts with http:// or https://.")
    return url.strip()


def parse_hex(value, field):
    if not isinstance(value, str) or not re.fullmatch(r"#?([0-9a-fA-F]{3}|[0-9a-fA-F]{6})", value.strip()):
        raise InputProblem(f"The {field} color must be a hex code such as #1F3A5F.")
    digits = value.strip().lstrip("#")
    if len(digits) == 3:
        digits = "".join(c * 2 for c in digits)
    return tuple(int(digits[i:i + 2], 16) for i in (0, 2, 4))


def to_hex(rgb):
    return "#{:02X}{:02X}{:02X}".format(*rgb)


def load_request(path):
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except FileNotFoundError:
        raise InputProblem(f"The request file {path} does not exist.")
    except (ValueError, UnicodeDecodeError):
        raise InputProblem("The request file is not valid JSON.")
    return normalize_request(raw)


def normalize_request(raw):
    _check_keys(raw, ("advertiser", "logo", "photo", "font", "copy", "colors"), "top-level")
    request = {"advertiser": _clean_text(raw.get("advertiser"), "advertiser name")}

    copy = raw.get("copy")
    _check_keys(copy, ("headline", "short_headline", "body", "cta"), "copy")
    request["copy"] = {}
    for field in ("headline", "short_headline", "body", "cta"):
        item = copy.get(field)
        if item is None:
            if field in ("headline", "cta"):
                raise InputProblem(f"The ad needs a {'call to action' if field == 'cta' else field}.")
            continue
        _check_keys(item, ("text", "source", "detail"), f"copy.{field}")
        label = field.replace("_", " ")
        source, detail = _source(item, label)
        request["copy"][field] = {"text": _clean_text(item.get("text"), label), "source": source, "detail": detail}

    logo = raw.get("logo")
    if logo is None:
        request["logo"] = None
    else:
        _check_keys(logo, ("path", "source", "detail", "url", "rights"), "logo")
        if not isinstance(logo.get("path"), str) or not logo["path"].strip():
            raise InputProblem("The logo needs a file path.")
        source, detail = _source(logo, "logo", ("supplied", "found"), detail_for_found=False)
        url = _image_url(logo, "logo", source)
        rights = _image_rights(logo, "logo", source)
        request["logo"] = {"path": logo["path"], "source": source, "detail": detail, "url": url, "rights": rights}

    photo = raw.get("photo")
    if photo is None:
        request["photo"] = None
    else:
        _check_keys(photo, ("path", "source", "detail", "focus", "url", "rights"), "photo")
        if not isinstance(photo.get("path"), str) or not photo["path"].strip():
            raise InputProblem("The photo needs a file path.")
        if photo.get("source") not in ("supplied", "found"):
            raise InputProblem(
                "The ad builder uses only a photo that the seller uploads, or a photo from the "
                "advertiser's own website. It does not use photos made by AI."
            )
        source, detail = _source(photo, "photo", ("supplied", "found"), detail_for_found=False)
        focus = photo.get("focus", "center")
        if focus not in FOCUS_POINTS:
            raise InputProblem(f"The photo focus must be one of: {', '.join(FOCUS_POINTS)}.")
        url = _image_url(photo, "photo", source)
        rights = _image_rights(photo, "photo", source)
        request["photo"] = {"path": photo["path"], "source": source, "detail": detail, "focus": focus, "url": url, "rights": rights}

    request["font"] = normalize_font(raw.get("font"))

    colors = raw.get("colors")
    if colors is None:
        request["colors"] = None
    else:
        _check_keys(colors, ("background", "accent", "source", "detail"), "colors")
        source, detail = _source(colors, "colors", ("supplied", "found"))
        request["colors"] = {
            "background": to_hex(parse_hex(colors.get("background", "#FFFFFF"), "background")),
            "accent": to_hex(parse_hex(colors.get("accent"), "accent")),
            "source": source,
            "detail": detail,
        }
    return request


def normalize_font(font):
    """A built-in style ({"style": ...}), an uploaded font ({"paths": [...], ...}), or None."""
    if font is None:
        return None
    _check_keys(font, ("style", "path", "paths", "source", "license", "detail"), "font")
    if "style" in font:
        if len(font) > 1:
            raise InputProblem("Give either a font style or an uploaded font, not both.")
        if font["style"] not in FONT_STYLES:
            raise InputProblem(f"The font style must be one of: {', '.join(FONT_STYLES)}.")
        return {"style": font["style"]}
    if ("path" in font) == ("paths" in font):
        raise InputProblem("The uploaded font needs a file path.")
    paths = [font["path"]] if "path" in font else font["paths"]
    if not isinstance(paths, list) or not paths or not all(isinstance(p, str) and p.strip() for p in paths):
        raise InputProblem("The uploaded font needs a file path.")
    if len(paths) > MAX_FONT_UPLOADS:
        raise InputProblem(f"Send at most {MAX_FONT_UPLOADS} font files. A zip of the font family also works.")
    if font.get("source") != "supplied":
        raise InputProblem("The ad builder uses only a font file that the seller uploads. It does not download fonts.")
    if font.get("license") not in FONT_LICENSES:
        raise InputProblem(
            "Before I use an uploaded font, confirm that the client supplied the font or that "
            "The Banner holds a license for it. Some font licenses do not allow upload to a cloud service."
        )
    _, detail = _source(font, "font", ("supplied",))
    return {"paths": paths, "source": "supplied", "license": font["license"], "detail": detail}


def slugify(name):
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")[:40].strip("-")
    return slug or "advertiser"


# ---------------------------------------------------------------- color


def luminance(rgb):
    def channel(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def text_color_on(background, colors):
    """The house dark or light text color, or pure black/white if neither reaches the minimum."""
    dark, light = parse_hex(colors["dark_text"], "dark"), parse_hex(colors["light_text"], "light")
    best = max((dark, light), key=lambda c: contrast(c, background))
    if contrast(best, background) >= colors["min_text_contrast"]:
        return best
    return max(((0, 0, 0), (255, 255, 255)), key=lambda c: contrast(c, background))


def rgba_pixels(image):
    """(r, g, b, a) tuples. Uses tobytes, which every Pillow version has."""
    data = image.convert("RGBA").tobytes()
    return zip(data[0::4], data[1::4], data[2::4], data[3::4])


def accent_from_logo(logo):
    """The most common clearly colored pixel group in the logo, or None. Deterministic."""
    small = logo.copy()
    small.thumbnail((64, 64))
    buckets = Counter()
    sums = {}
    for r, g, b, a in rgba_pixels(small):
        if a < 128:
            continue
        _, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        if s < 0.25 or v < 0.15:
            continue
        key = (r >> 4, g >> 4, b >> 4)
        buckets[key] += 1
        total = sums.setdefault(key, [0, 0, 0])
        total[0] += r
        total[1] += g
        total[2] += b
    if not buckets:
        return None
    key = sorted(buckets.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
    count = buckets[key]
    return tuple(round(c / count) for c in sums[key])


# ---------------------------------------------------------------- logo


def isobmff_brands(head):
    """The major and compatible brands of an ISO media file (AVIF, HEIC), or None."""
    if len(head) < 16 or head[4:8] != b"ftyp":
        return None
    box_size = struct.unpack(">I", head[:4])[0]
    end = min(max(box_size, 16), len(head))
    brands = [head[8:12]] + [head[i:i + 4] for i in range(16, end - 3, 4)]
    return [b.decode("latin-1") for b in brands]


def is_avif(head):
    """True for an AVIF file. HEIC shares the container, so check the brands, not the name."""
    brands = isobmff_brands(head)
    if not brands:
        return False
    if brands[0] in ("avif", "avis"):
        return True
    heic = {"heic", "heix", "heim", "heis", "hevc", "hevx"}
    return brands[0] in ("mif1", "msf1") and any(b in ("avif", "avis") for b in brands[1:]) and not heic & set(brands)


def open_image(path, label, found=False):
    """Open and check an image (the logo or the photo).

    found is True when the assistant got the file from the web, not from the
    seller. The messages then tell the seller how to supply the file instead.
    Returns (RGBA image, facts about the file). Raises InputProblem in plain words.
    """
    if found:
        where = f"The {label} from the website"
        fix = f"To use it, save the {label} as a PNG or JPG and upload it here."
    else:
        where = f"The {label}"
        fix = "Send it as a PNG or JPG."
    if not os.path.isfile(path):
        if found:
            raise InputProblem(f"I could not find the {label} file that I got from the website. {fix}")
        raise InputProblem(f"I could not find the {label} file. Upload it again.")
    size = os.path.getsize(path)
    if size > MAX_LOGO_FILE_BYTES:
        raise InputProblem(f"{where} is too large. Send a PNG or JPG under 25 MB.")
    with open(path, "rb") as handle:
        head = handle.read(512)
    sniff = head.lstrip().lower()
    if path.lower().endswith((".svg", ".svgz")) or sniff.startswith((b"<svg", b"<?xml", b"<!doctype svg")):
        raise InputProblem(f"{where} is an SVG file, which the ad builder cannot read. {fix}")
    if head.startswith(b"%PDF"):
        raise InputProblem(f"{where} is a PDF. {fix}")
    if head.startswith(b"%!PS") or path.lower().endswith((".ai", ".eps")):
        raise InputProblem(f"{where} is an Illustrator or EPS file. {fix}")

    Image.MAX_IMAGE_PIXELS = MAX_LOGO_PIXELS
    with open(path, "rb") as handle:
        digest = hashlib.sha256(handle.read()).hexdigest()
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        try:
            image = Image.open(path)
            image.load()
        except (Image.DecompressionBombError, Image.DecompressionBombWarning):
            size_fix = f"Upload a smaller PNG or JPG of the {label}." if found else "Send a smaller PNG or JPG."
            raise InputProblem(f"The {label} image{' from the website' if found else ''} is far too large in pixels. {size_fix}")
        except Exception:
            if is_avif(head):
                raise InputProblem(f"{where} is an AVIF image, and this workspace cannot read AVIF. {fix}")
            if found:
                raise InputProblem(f"I could not open the {label} file from the website. It may be damaged, or in a format I cannot read. {fix}")
            raise InputProblem(f"I could not open the {label} file. It may be damaged, or in a format I cannot read. Send it as a PNG or JPG.")
    fmt = image.format or "unknown"
    if getattr(image, "n_frames", 1) > 1:
        raise InputProblem(f"{where} is animated. Send a still PNG or JPG.")
    original_size = image.size
    try:
        image = ImageOps.exif_transpose(image)
    except Exception:
        pass
    if image.mode == "CMYK":
        image = image.convert("RGB")
    if image.mode == "P" and "transparency" in image.info:
        image = image.convert("RGBA")
    image = image.convert("RGBA")
    return image, {"format": fmt, "pixels": list(original_size), "sha256": digest}


def load_logo(path, found=False):
    """Open, check, and trim the logo.

    Returns (RGBA image trimmed to the mark, facts about it, framed). An opaque logo
    whose four corners share one color sits on a solid backdrop; framed is then the
    mark with a margin of that backdrop, for an ad whose background is different.
    Otherwise framed is None.
    """
    image, opened = open_image(path, "logo", found)

    alpha = image.getchannel("A")
    if alpha.getextrema()[1] < 16:
        raise InputProblem("The logo file is empty (fully transparent). Send another file." if not found
                           else "The logo file from the website is empty (fully transparent). Upload the logo as a PNG or JPG.")
    backdrop = None
    if alpha.getextrema()[0] < 250:
        bbox = alpha.point(lambda a: 255 if a >= 16 else 0).getbbox()
    else:
        rgb = image.convert("RGB")
        corner = Image.new("RGB", rgb.size, rgb.getpixel((0, 0)))
        diff = ImageChops.difference(rgb, corner).convert("L")
        bbox = diff.point(lambda v: 255 if v > BACKDROP_TOLERANCE else 0).getbbox()
        if bbox is None:
            raise InputProblem("The logo file is one solid color. Send the real logo." if not found
                               else "The logo file from the website is one solid color. Upload the logo as a PNG or JPG.")
        corners = [rgb.getpixel(xy) for xy in ((0, 0), (rgb.width - 1, 0), (0, rgb.height - 1), (rgb.width - 1, rgb.height - 1))]
        if all(same_color(c, corners[0]) for c in corners):
            backdrop = corners[0]
    framed = None
    if backdrop is not None:
        left, top, right, bottom = bbox
        pad = round(LOGO_MARGIN * max(right - left, bottom - top))
        framed = Image.new("RGBA", (right - left + 2 * pad, bottom - top + 2 * pad), backdrop + (255,))
        # Keep the file's own backdrop pixels; fill only what lies outside the file.
        box = (max(0, left - pad), max(0, top - pad), min(image.width, right + pad), min(image.height, bottom + pad))
        framed.paste(image.crop(box), (box[0] - (left - pad), box[1] - (top - pad)))
    image = image.crop(bbox)
    facts = {
        "format": opened["format"],
        "pixels": opened["pixels"],
        "trimmed_pixels": list(image.size),
        "sha256": opened["sha256"],
        "has_transparency": alpha.getextrema()[0] < 250,
        "backdrop": to_hex(backdrop) if backdrop is not None else None,
        "framed": False,
    }
    return image, facts, framed


def same_color(a, b):
    """True when no channel differs by more than the backdrop tolerance."""
    return max(abs(x - y) for x, y in zip(a, b)) <= BACKDROP_TOLERANCE


# ---------------------------------------------------------------- photo


def load_photo(path, found=False):
    """Open and check the photo. Returns (RGBA image, facts about it)."""
    image, facts = open_image(path, "photo", found)
    if image.getchannel("A").getextrema()[1] < 16:
        raise InputProblem("The photo file is empty (fully transparent). Send another file.")
    return image, facts


def photo_layout(size):
    """The size's layout with the photo area, or None when the size never shows a photo."""
    layout = size.get("photo_layout")
    if layout is None:
        return None
    merged = {k: v for k, v in size.items() if k != "photo_layout"}
    merged.update(layout)
    merged["with_photo"] = True
    return merged


def place_photo(canvas, photo, box, focus, scale_note):
    """Crop the photo to fill the box without distortion, keeping the focus point in view."""
    x, y, width, height = box
    scale = max(width / photo.width, height / photo.height)
    if scale > 1.0:
        scale_note.append(scale)
    fitted = ImageOps.fit(photo, (width, height), Image.LANCZOS, centering=FOCUS_POINTS[focus])
    canvas.paste(fitted, (x, y), fitted)


def logo_tone(logo):
    """Average color of the visible logo pixels."""
    small = logo.copy()
    small.thumbnail((64, 64))
    total, n = [0, 0, 0], 0
    for r, g, b, a in rgba_pixels(small):
        if a >= 128:
            total[0] += r
            total[1] += g
            total[2] += b
            n += 1
    return tuple(round(c / n) for c in total) if n else (0, 0, 0)


# ---------------------------------------------------------------- font


def _clean_name(text):
    """A font's own name, made safe to show: printable characters only, 64 at most."""
    text = "".join(c for c in text if unicodedata.category(c)[0] not in ("C", "Z") or c == " ")
    return " ".join(text.split())[:64]


def _name_table(data, offset):
    """Family and style names (IDs 1, 2, 16, 17) from an sfnt name table. English Windows names first."""
    count, strings = struct.unpack(">HH", data[offset + 2:offset + 6])
    found = {}
    for i in range(count):
        platform, encoding, language, name_id, length, at = struct.unpack(
            ">6H", data[offset + 6 + 12 * i:offset + 18 + 12 * i]
        )
        if name_id not in (1, 2, 16, 17):
            continue
        raw = data[offset + strings + at:offset + strings + at + length]
        if platform == 3 and encoding in (0, 1, 10):
            text, rank = raw.decode("utf-16-be", "replace"), 0 if language == 0x409 else 1
        elif platform == 1 and encoding == 0:
            text, rank = raw.decode("latin-1"), 2
        else:
            continue
        if name_id not in found or rank < found[name_id][0]:
            found[name_id] = (rank, _clean_name(text))
    return {k: v[1] for k, v in found.items()}


def font_facts(data):
    """Family, style, weight, width, italic, and variable from a TrueType or OpenType font.

    None if the font's tables are missing or damaged.
    """
    try:
        tables = {}
        for i in range(struct.unpack(">H", data[4:6])[0]):
            tag, _, offset, _ = struct.unpack(">4sIII", data[12 + 16 * i:28 + 16 * i])
            tables[tag] = offset
        os2 = tables[b"OS/2"]
        weight, width = struct.unpack(">HH", data[os2 + 4:os2 + 8])
        selection = struct.unpack(">H", data[os2 + 62:os2 + 64])[0]
        names = _name_table(data, tables[b"name"])
    except (KeyError, struct.error):
        return None
    family = names.get(16) or names.get(1)
    if not family:
        return None
    return {
        "family": family,
        "style": names.get(17) or names.get(2) or "",
        "weight": weight,
        "width": width,
        "italic": bool(selection & 1),
        "variable": b"fvar" in tables,
    }


def font_kind(name, data):
    """'sfnt' for a TrueType or OpenType font, 'web' for WOFF/WOFF2, 'collection' for TTC, else None."""
    lower = name.lower()
    if data[:4] in (b"wOFF", b"wOF2") or lower.endswith((".woff", ".woff2")):
        return "web"
    if data[:4] == b"ttcf" or lower.endswith((".ttc", ".otc")):
        return "collection"
    if data[:4] in SFNT_MAGIC:
        return "sfnt"
    return None


def _fonts_from_zip(data):
    """(name, bytes) for each TrueType or OpenType file in a zip. Reads in memory; writes nothing."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
        infos = archive.infolist()
    except (zipfile.BadZipFile, OSError, ValueError):
        raise InputProblem("I could not open the font zip. It may be damaged. Download the font again and upload it.")
    if len(infos) > MAX_FONT_ZIP_ENTRIES:
        raise InputProblem("The font zip has too many files. Send only the font family's TTF or OTF files.")
    found, web, total = [], 0, 0
    for info in infos:
        base = info.filename.rsplit("/", 1)[-1]
        if info.filename.endswith("/"):
            continue
        kind = font_kind(base, b"")
        if kind == "web":
            web += 1
            continue
        if not base.lower().endswith((".ttf", ".otf")) or info.file_size > MAX_FONT_FILE_BYTES:
            continue
        if info.flag_bits & 0x1:
            raise InputProblem("The font zip is password-protected. Send it without a password.")
        total += info.file_size
        if total > MAX_FONT_ZIP_BYTES:
            raise InputProblem("The font zip is too large. Send only the font family's TTF or OTF files.")
        try:
            body = archive.read(info)
        except Exception:  # a damaged entry is skipped, like any other unusable file
            continue
        if font_kind(base, body) == "sfnt":  # Mac "._" resource files fail this test
            found.append((info.filename, body))
    if not found and web:
        raise InputProblem(
            "The font zip has only web fonts (WOFF or WOFF2), which the ad builder cannot use. "
            "Send the TTF or OTF files of the font."
        )
    if not found:
        raise InputProblem("The font zip has no TTF or OTF font that the ad builder can use.")
    return found


def read_font_upload(path):
    """(name, bytes) for each font in one uploaded file: a TTF, an OTF, or a zip of them."""
    if not os.path.isfile(path):
        raise InputProblem("I could not find the font file. Upload it again.")
    if os.path.getsize(path) > MAX_FONT_FILE_BYTES:
        raise InputProblem("The font file is too large. Send the TTF or OTF files of the font.")
    with open(path, "rb") as handle:
        data = handle.read()
    name = os.path.basename(path)
    if data[:4] == b"PK\x03\x04":
        return _fonts_from_zip(data)
    kind = font_kind(name, data)
    if kind == "web":
        raise InputProblem(
            "The font is a web font (WOFF or WOFF2), which the ad builder cannot use. "
            "Send the TTF or OTF file of the font, or a zip of those files."
        )
    if kind == "collection":
        raise InputProblem("The font file is a font collection (TTC), which the ad builder cannot use. Send TTF or OTF files.")
    if kind is None:
        raise InputProblem(
            "I could not read the font file. It may be damaged, or it is not a font. "
            "Send a TTF or OTF file, or a zip of those files."
        )
    return [(name, data)]


def _loads(data):
    try:
        font = ImageFont.truetype(io.BytesIO(data), 24)
        font.getbbox("Ag")
        return True
    except Exception:
        return False


def choose_faces(files):
    """Pick the regular and bold faces from uploaded font files.

    Italic faces are skipped. Among the families, the order is: normal width, then
    a family with both a regular and a bold face, then the shortest name ("Roboto"
    before "Roboto Condensed", which can also declare a normal width), then the most
    faces. Regular is the face nearest weight 400. Bold is the face nearest weight
    700 among faces of weight 600 or more; when there is none, the regular face does
    both. A static face wins over a variable one of the same weight.
    """
    faces = []
    for name, data in files:
        facts = font_facts(data)
        if facts is not None and _loads(data):
            faces.append({"file": name, "data": data, **facts})
    if not faces:
        raise InputProblem(
            "I could not use the uploaded font. The file may be damaged. "
            "Send a TTF or OTF file, or a zip of those files."
        )
    upright = [f for f in faces if not f["italic"]] or faces
    groups = {}
    for face in upright:
        groups.setdefault((face["family"], face["width"]), []).append(face)
    def rank(item):
        (family, width), group = item
        complete = any(f["weight"] < 600 for f in group) and any(f["weight"] >= 600 for f in group)
        return (abs(width - 5), not complete, len(family), -len(group), family)

    (family, width), group = min(groups.items(), key=rank)
    regular = min(group, key=lambda f: (abs(f["weight"] - 400), f["variable"], f["file"]))
    bolds = [f for f in group if f["weight"] >= 600 and f is not regular]
    bold = min(bolds, key=lambda f: (abs(f["weight"] - 700), f["variable"], f["file"])) if bolds else regular
    return family, regular, bold


def resolve_fonts(request):
    """The fonts for this build: {"regular": ..., "bold": ..., "facts": ..., "warnings": [...]}.

    Each weight is (cache key, path or bytes). Raises InputProblem in plain words.
    """
    font = request.get("font")
    if font is None or "style" in font:
        style = font["style"] if font else DEFAULT_STYLE
        entry = FONT_STYLES[style]
        paths = {w: os.path.join(FONT_DIR, entry[w]) for w in ("regular", "bold")}
        for path in paths.values():
            open_bundled_font(path, 12)
        facts = {
            "style": style,
            "family": entry["family"],
            "source": "built-in",
            "files": {w: entry[w] for w in ("regular", "bold")},
            "license": f"SIL Open Font License 1.1 ({entry['license_file']})",
        }
        return {"regular": (paths["regular"], paths["regular"]), "bold": (paths["bold"], paths["bold"]), "facts": facts, "warnings": []}

    files = []
    for path in font["paths"]:
        files.extend(read_font_upload(path))
    family, regular, bold = choose_faces(files)
    warnings_out = []
    if regular is bold:
        warnings_out.append(
            f"The uploaded {family} font has one weight, so all text in the ads uses it. "
            "The headline and the button are not bold."
        )
    if regular["italic"]:
        warnings_out.append(f"The uploaded {family} font has only italic faces, so all text in the ads is italic.")
    if regular["variable"]:
        warnings_out.append(f"The uploaded {family} font is a variable font. The ads use its default weight.")
    picked = {}
    for weight, face in (("regular", regular), ("bold", bold)):
        digest = hashlib.sha256(face["data"]).hexdigest()
        picked[weight] = {
            "file": face["file"],
            "style": face["style"],
            "weight": face["weight"],
            "variable": face["variable"],
            "sha256": digest,
        }
    facts = {
        "style": "uploaded",
        "family": family,
        "source": "supplied",
        "files": picked,
        "license": FONT_LICENSES[font["license"]],
    }
    return {
        "regular": ("upload:" + picked["regular"]["sha256"], regular["data"]),
        "bold": ("upload:" + picked["bold"]["sha256"], bold["data"]),
        "facts": facts,
        "warnings": warnings_out,
    }


# ---------------------------------------------------------------- text


_font_cache = {}
_glyph_cache = {}
# The fonts in use: weight -> (cache key, path or bytes). build() sets them for each set.
_active_fonts = {weight: (path, path) for weight, path in FONT_FILES.items()}


def use_fonts(fonts):
    """Draw all text with these fonts (from resolve_fonts) until the next call."""
    _active_fonts.update(regular=fonts["regular"], bold=fonts["bold"])


def get_font(weight, px):
    key, source = _active_fonts[weight]
    if (key, px) not in _font_cache:
        # A font in memory needs a new stream for each size.
        if isinstance(source, bytes):
            _font_cache[key, px] = ImageFont.truetype(io.BytesIO(source), px)
        else:
            _font_cache[key, px] = open_bundled_font(source, px)
    return _font_cache[key, px]


def _glyph_bitmap(font, char):
    left, top, right, bottom = font.getbbox(char)
    canvas = Image.new("L", (max(right - left, 1) + 4, max(bottom - top, 1) + 4), 0)
    ImageDraw.Draw(canvas).text((2 - left, 2 - top), char, font=font, fill=255)
    return canvas.tobytes(), canvas.size


def missing_glyphs(text, weight="bold"):
    """Characters the font in use cannot draw (they would print as empty boxes)."""
    font = get_font(weight, 32)
    notdef = _glyph_bitmap(font, "\U0010FFFD")
    missing = []
    for char in sorted(set(text)):
        if char.isspace():
            continue
        key = (_active_fonts[weight][0], char)
        if key not in _glyph_cache:
            _glyph_cache[key] = _glyph_bitmap(font, char) == notdef
        if _glyph_cache[key]:
            missing.append(char)
    return missing


def wrap(text, font, width, max_lines):
    """Greedy word wrap. None if a word is too wide or more than max_lines are needed."""
    lines, current = [], ""
    for word in text.split(" "):
        trial = f"{current} {word}" if current else word
        if font.getlength(trial) <= width:
            current = trial
            continue
        if not current or font.getlength(word) > width:
            return None
        lines.append(current)
        current = word
        if len(lines) >= max_lines:
            return None
    lines.append(current)
    return lines


def block_height(font, px, n_lines):
    ascent, descent = font.getmetrics()
    return round(px * LINE_SPACING) * (n_lines - 1) + ascent + descent


def fit_text(text, box, max_lines, max_px, min_px, weight):
    """The largest font size at which text fits the box. None if it never fits."""
    _, _, width, height = box
    for px in range(max_px, min_px - 1, -1):
        font = get_font(weight, px)
        lines = wrap(text, font, width, max_lines)
        if lines and block_height(font, px, len(lines)) <= height:
            return {"px": px, "lines": lines, "weight": weight}
    return None


def fitting_length(budget, text, box, max_lines, max_px, min_px, weight):
    """A target length for text that does not fit: the longest start of it, at a word
    boundary, that fits in the font in use. Never more than the budget. The budgets in
    sizes.json are measured for the built-in fonts; an uploaded font can be wider."""
    words = text.split(" ")
    for n in range(len(words) - 1, 0, -1):
        start = " ".join(words[:n])
        if fit_text(start, box, max_lines, max_px, min_px, weight):
            return min(budget, len(start))
    return budget


def draw_text_block(draw, fit, box, align, fill):
    x, y, width, height = box
    font = get_font(fit["weight"], fit["px"])
    step = round(fit["px"] * LINE_SPACING)
    top = y + (height - block_height(font, fit["px"], len(fit["lines"]))) / 2
    for i, line in enumerate(fit["lines"]):
        if align == "center":
            draw.text((x + width / 2, top + i * step), line, font=font, fill=fill, anchor="ma")
        else:
            draw.text((x, top + i * step), line, font=font, fill=fill, anchor="la")


def union(a, b):
    x0, y0 = min(a[0], b[0]), min(a[1], b[1])
    x1, y1 = max(a[0] + a[2], b[0] + b[2]), max(a[1] + a[3], b[1] + b[3])
    return [x0, y0, x1 - x0, y1 - y0]


# ---------------------------------------------------------------- render


def plan_size(size, request):
    """Decide the text and font sizes for one ad size. Raises FitProblem in plain words."""
    copy = request["copy"]
    name = f"{size['name']} ({size['id']})"
    if size.get("with_photo"):
        name += " with the photo"
    plan = {"dropped": [], "notes": []}
    uploaded_font = bool(request.get("font") and "paths" in request["font"])

    def target(budget, text, box, max_lines, spec, weight):
        if not uploaded_font:
            return budget
        return fitting_length(budget, text, box, max_lines, spec["max_px"], spec["min_px"], weight)

    headline_spec = size["headline"]
    headline_box = headline_spec["box"]
    body_spec = size.get("body")
    if body_spec and "body" not in copy:
        headline_box = union(headline_box, body_spec["box"])
    if body_spec is None and "body" in copy:
        plan["dropped"].append("body")

    mode = headline_spec.get("short_headline")
    has_short = "short_headline" in copy
    variants = ["headline"]
    if mode == "prefer" and has_short:
        variants = ["short_headline"]
    elif mode == "fallback" and has_short:
        variants = ["headline", "short_headline"]
    fit = None
    for variant in variants:
        fit = fit_text(copy[variant]["text"], headline_box, headline_spec["max_lines"], headline_spec["max_px"], headline_spec["min_px"], "bold")
        if fit is not None:
            break
    if fit is None:
        if mode and not has_short:
            raise FitProblem(
                f"The headline is too long for the {name} ad. Add a short headline of about "
                f"{size['budget']['short_headline']} characters for the small sizes, or shorten the headline."
            )
        label = variant.replace("_", " ")
        budget = size["budget"].get(variant, size["budget"]["headline"])
        budget = target(budget, copy[variant]["text"], headline_box, headline_spec["max_lines"], headline_spec, "bold")
        raise FitProblem(f"The {label} is too long for the {name} ad. Shorten it to about {budget} characters.")
    plan["headline"] = {"variant": variant, "box": headline_box, **fit}

    if body_spec and "body" in copy:
        fit = fit_text(copy["body"]["text"], body_spec["box"], body_spec["max_lines"], body_spec["max_px"], body_spec["min_px"], "regular")
        if fit is None:
            budget = target(size["budget"]["body"], copy["body"]["text"], body_spec["box"], body_spec["max_lines"], body_spec, "regular")
            raise FitProblem(f"The body copy is too long for the {name} ad. Shorten it to about {budget} characters.")
        plan["body"] = {"box": body_spec["box"], **fit}

    cta_spec = size["cta"]
    x, y, width, height = cta_spec["box"]
    pad = round(height * 0.32)
    fit = fit_text(copy["cta"]["text"], [x, y, width - 2 * pad, height - 4], 1, cta_spec["max_px"], cta_spec["min_px"], "bold")
    if fit is None:
        budget = target(size["budget"]["cta"], copy["cta"]["text"], [x, y, width - 2 * pad, height - 4], 1, cta_spec, "bold")
        raise FitProblem(f"The call to action is too long for the {name} ad. Shorten it to about {budget} characters.")
    text_width = get_font("bold", fit["px"]).getlength(fit["lines"][0])
    button_width = min(width, max(round(text_width) + 2 * pad, round(height * 2.4)))
    plan["cta"] = {"box": [x + (width - button_width) // 2, y, button_width, height], **fit}

    if request["logo"] is None:
        fit = fit_text(request["advertiser"], size["logo"], 2, min(48, size["logo"][3]), 9, "bold")
        if fit is None:
            raise FitProblem(
                f"The advertiser name is too long to use in place of a logo in the {name} ad. Upload the logo."
            )
        plan["wordmark"] = fit
    return plan


def plan_with_photo(size, request):
    """Plan one size, with the photo when the request has one and the size has room.

    Returns (layout, plan). plan["photo"] is "shown", "no room" or "tight", or is absent
    when the request has no photo. A size marked drop_if_tight falls back to its layout
    without the photo when the copy does not fit beside the photo.
    """
    if request.get("photo") is None:
        return size, plan_size(size, request)
    layout = photo_layout(size)
    if layout is None:
        plan = plan_size(size, request)
        plan["dropped"].append("photo")
        plan["photo"] = "no room"
        return size, plan
    try:
        plan = plan_size(layout, request)
    except FitProblem:
        if not layout.get("drop_if_tight"):
            raise
        plan = plan_size(size, request)
        plan["dropped"].append("photo")
        plan["photo"] = "tight"
        return size, plan
    plan["photo"] = "shown"
    return layout, plan


def place_logo(canvas, logo, box, tile, scale_note):
    x, y, width, height = box
    if tile is not None:
        pad = max(4, round(min(width, height) * 0.1))
        inner_w, inner_h = width - 2 * pad, height - 2 * pad
    else:
        pad, inner_w, inner_h = 0, width, height
    scale = min(inner_w / logo.width, inner_h / logo.height)
    if scale > 1.0:
        scale_note.append(scale)
    new_size = (max(1, round(logo.width * scale)), max(1, round(logo.height * scale)))
    resized = logo.resize(new_size, Image.LANCZOS)
    px = x + (width - new_size[0]) // 2
    py = y + (height - new_size[1]) // 2
    if tile is not None:
        ImageDraw.Draw(canvas).rounded_rectangle(
            [px - pad, py - pad, px + new_size[0] + pad - 1, py + new_size[1] + pad - 1],
            radius=pad, fill=tile,
        )
    canvas.paste(resized, (px, py), resized)


def render_size(size, plan, request, style, logo, photo=None):
    background, accent = style["background"], style["accent"]
    canvas = Image.new("RGB", (size["width"], size["height"]), background)
    draw = ImageDraw.Draw(canvas)

    if plan.get("photo") == "shown":
        place_photo(canvas, photo, size["photo"], request["photo"]["focus"], style["photo_upscales"])

    bar = size.get("accent_bar")
    if bar == "left":
        draw.rectangle([0, 0, 5, size["height"] - 1], fill=accent)
    elif bar == "top":
        draw.rectangle([0, 0, size["width"] - 1, 5], fill=accent)

    if logo is not None:
        place_logo(canvas, logo, size["logo"], style["logo_tile"], style["upscales"])
    else:
        draw_text_block(draw, plan["wordmark"], size["logo"], "center", style["wordmark"])

    headline = plan["headline"]
    draw_text_block(draw, headline, headline["box"], size["align"], style["headline"])
    if "body" in plan:
        draw_text_block(draw, plan["body"], plan["body"]["box"], size["align"], style["text"])

    cta = plan["cta"]
    x, y, width, height = cta["box"]
    draw.rounded_rectangle([x, y, x + width - 1, y + height - 1], radius=max(3, height // 4), fill=accent)
    draw.text((x + width / 2, y + height / 2), cta["lines"][0], font=get_font("bold", cta["px"]), fill=style["cta_text"], anchor="mm")

    if style["border"] is not None:
        draw.rectangle([0, 0, size["width"] - 1, size["height"] - 1], outline=style["border"])
    return canvas


def within_limit(n_bytes, limit):
    return n_bytes <= limit


def _candidates(image, encoding):
    for colors in encoding["png_colors"]:
        yield {"format": "PNG", "colors": colors}, ".png", lambda buf, c=colors: image.quantize(colors=c, method=0).save(buf, "PNG", optimize=True)
    for quality in encoding["jpeg_qualities"]:
        yield {"format": "JPEG", "quality": quality}, ".jpg", lambda buf, q=quality: image.save(
            buf, "JPEG", quality=q, optimize=True, subsampling=0 if q >= 70 else 2
        )


def _error(original, data):
    """Root-mean-square pixel difference between the original and the decoded candidate."""
    with Image.open(io.BytesIO(data)) as decoded:
        diff = ImageChops.difference(original, decoded.convert("RGB"))
    rms = ImageStat.Stat(diff).rms
    return sum(rms) / len(rms)


def encode_within_limit(image, base_path, limit, encoding, hint=None):
    """Save the candidate closest to the original among those at or under limit bytes.

    Every PNG and JPEG setting in the spec is tried. A flat design usually wins as a
    PNG; a photo-like logo usually wins as a JPEG. The written file is measured on disk.
    """
    image = image.convert("RGB")
    best, tried = None, []
    for order, (settings, ext, save) in enumerate(_candidates(image, encoding)):
        buf = io.BytesIO()
        save(buf)
        data = buf.getvalue()
        label = f"{settings['format']} {settings.get('colors', settings.get('quality'))}: {len(data)} bytes"
        tried.append(label)
        if not within_limit(len(data), limit):
            continue
        error = _error(image, data)
        if best is None or (error, order) < (best[0], best[1]):
            best = (error, order, settings, ext, data)
    if best is None:
        raise SizeProblem(
            f"I could not get the {os.path.basename(base_path)} ad under {limit:,} bytes without "
            "ruining how it looks. "
            + (hint or "A simpler logo (fewer colors, no photo) usually fixes this. ")
            + "No ads were made.\nTried: " + "; ".join(tried)
        )
    error, _, settings, ext, data = best
    path = base_path + ext
    with open(path, "wb") as handle:
        handle.write(data)
    n_bytes = os.path.getsize(path)
    if not within_limit(n_bytes, limit):
        raise SizeProblem(f"The {os.path.basename(base_path)} file came out at {n_bytes:,} bytes on disk. No ads were made.")
    return path, {**settings, "bytes": n_bytes, "rms_error": round(error, 3)}


def verify_file(path, size, limit):
    n_bytes = os.path.getsize(path)
    if n_bytes > limit:
        raise SizeProblem(f"The {size['id']} file is {n_bytes:,} bytes, over the {limit:,}-byte limit. No ads were made.")
    with Image.open(path) as check:
        check.load()
        if check.size != (size["width"], size["height"]):
            raise SizeProblem(f"The {size['id']} file came out {check.size[0]}x{check.size[1]}. No ads were made.")


def build_style(request, spec, logo, logo_facts=None):
    colors = spec["colors"]
    if request["colors"]:
        background = parse_hex(request["colors"]["background"], "background")
        accent = parse_hex(request["colors"]["accent"], "accent")
        source = request["colors"]["source"]
        detail = request["colors"]["detail"]
    else:
        background = parse_hex(colors["default_background"], "background")
        found = accent_from_logo(logo) if logo is not None else None
        accent = found or parse_hex(colors["default_accent"], "accent")
        source = "logo" if found else "default"
        detail = "accent color taken from the logo" if found else "house default colors"
    text = text_color_on(background, colors)
    headline = accent if contrast(accent, background) >= colors["min_text_contrast"] else text
    # The name stands in for a logo; keep it apart from an accent-colored headline.
    wordmark = text if headline == accent else (accent if contrast(accent, background) >= 3.0 else text)
    logo_tile = None
    # Only a transparent logo can vanish into the background. An opaque logo brings its own.
    if logo is not None and logo_facts and logo_facts["has_transparency"] and contrast(logo_tone(logo), background) < 1.5:
        logo_tile = text_color_on(background, colors)
    return {
        "background": background,
        "accent": accent,
        "text": text,
        "headline": headline,
        "wordmark": wordmark,
        "cta_text": text_color_on(accent, colors),
        "border": parse_hex(colors["border"], "border") if luminance(background) > 0.8 else None,
        "logo_tile": logo_tile,
        "upscales": [],
        "photo_upscales": [],
        "source": source,
        "detail": detail,
    }


def check_glyphs(request, font_facts=None):
    """Check each text against the weight that draws it: the body in regular, the rest in bold."""
    bold = [request["advertiser"]] + [item["text"] for field, item in request["copy"].items() if field != "body"]
    regular = [request["copy"]["body"]["text"]] if "body" in request["copy"] else []
    missing = sorted(
        {c for t in bold for c in missing_glyphs(t, "bold")} | {c for t in regular for c in missing_glyphs(t, "regular")}
    )
    if missing:
        shown = " ".join(missing)
        if request.get("font") is None:
            raise InputProblem(
                f"The ad font cannot draw these characters: {shown}. Remove them (emoji are a common cause) and try again."
            )
        raise InputProblem(
            f"The {font_facts['family']} font cannot draw these characters: {shown}. "
            "Remove them (emoji are a common cause), or use another font."
        )


def build(request, out_dir, spec=None):
    """Build and publish one ad set. Returns the result dict. Publishes nothing on failure."""
    pillow_version = check_environment()
    spec = spec or load_spec()
    limit = spec["max_bytes"]
    fonts = resolve_fonts(request)
    use_fonts(fonts)
    check_glyphs(request, fonts["facts"])

    logo, logo_facts, framed = (None, None, None)
    if request["logo"] is not None:
        logo, logo_facts, framed = load_logo(request["logo"]["path"], request["logo"].get("source") == "found")
    photo, photo_facts = (None, None)
    if request.get("photo") is not None:
        photo, photo_facts = load_photo(request["photo"]["path"], request["photo"].get("source") == "found")
    # The accent comes from the trimmed mark, before any frame is added.
    style = build_style(request, spec, logo, logo_facts)
    # A logo on a backdrop that differs from the ad keeps a margin of that backdrop,
    # so it reads as a badge and is not cut close to the mark.
    if framed is not None and not same_color(parse_hex(logo_facts["backdrop"], "backdrop"), style["background"]):
        logo = framed
        logo_facts["framed"] = True

    plans = [plan_with_photo(size, request) for size in spec["sizes"]]

    os.makedirs(out_dir, exist_ok=True)
    slug = slugify(request["advertiser"])
    final = os.path.join(out_dir, f"{slug}-ads")
    n = 2
    while os.path.exists(final):
        final = os.path.join(out_dir, f"{slug}-ads-{n}")
        n += 1
    work = tempfile.mkdtemp(prefix=".ad-builder-", dir=out_dir)
    try:
        files = []
        for size, plan in plans:
            image = render_size(size, plan, request, style, logo, photo)
            hint = None
            if plan.get("photo") == "shown":
                hint = "A photo with less fine detail usually fixes this, or the ads can be made without the photo. "
            path, encoded = encode_within_limit(image, os.path.join(work, f"{slug}-{size['id']}"), limit, spec["encoding"], hint)
            verify_file(path, size, limit)
            entry = {
                "size": size["id"],
                "name": size["name"],
                "file": os.path.basename(path),
                **encoded,
                "headline_used": plan["headline"]["variant"],
                "font_px": {k: plan[k]["px"] for k in ("headline", "body", "cta") if k in plan},
                "dropped": plan["dropped"],
            }
            if "photo" in plan:
                entry["photo"] = plan["photo"]
            files.append(entry)

        warnings_out = []
        if style["upscales"]:
            warnings_out.append("The logo file is small, so it was enlarged and may look soft. A larger logo file would look sharper.")
        if style["logo_tile"] is not None:
            warnings_out.append("The logo is close to the background color, so it was placed on a contrasting tile.")
        if logo_facts and logo_facts["framed"]:
            warnings_out.append(
                "The logo has its own background color, which is different from the ad background. "
                "The ads show a border of the logo's background color around the logo."
            )
        if logo is None:
            warnings_out.append("No logo was used. The advertiser name is shown in its place.")
        warnings_out.extend(fonts["warnings"])
        if style["photo_upscales"]:
            warnings_out.append("The photo file is small, so it was enlarged and may look soft. A larger photo file would look sharper.")
        for item in files:
            if item.get("photo") == "no room":
                warnings_out.append(f"The {item['name']} ({item['size']}) ad has no photo. The size is too small for one.")
            elif item.get("photo") == "tight":
                warnings_out.append(
                    f"The {item['name']} ({item['size']}) ad has no photo. The logo, headline, and button needed the room."
                )

        provenance = {}
        for field, item in request["copy"].items():
            provenance[field] = {"source": item["source"], "detail": item["detail"]}
        if request["logo"]:
            logo_detail = request["logo"]["detail"]
            if not logo_detail and request["logo"]["source"] == "found":
                logo_detail = "from the web"
            provenance["logo"] = {"source": request["logo"]["source"], "detail": logo_detail}
            if request["logo"].get("url"):
                provenance["logo"]["url"] = request["logo"]["url"]
            if request["logo"].get("rights"):
                provenance["logo"]["rights"] = IMAGE_RIGHTS[request["logo"]["rights"]]
        else:
            provenance["logo"] = {"source": "none", "detail": "advertiser name shown in place of a logo"}
        provenance["colors"] = {"source": style["source"], "detail": style["detail"]}
        if request.get("photo") is not None:
            photo_req = request["photo"]
            photo_source = photo_req.get("source", "supplied")
            photo_detail = photo_req["detail"] or ("from the web" if photo_source == "found" else "uploaded by the seller")
            provenance["photo"] = {"source": photo_source, "detail": photo_detail}
            if photo_req.get("url"):
                provenance["photo"]["url"] = photo_req["url"]
            if photo_req.get("rights"):
                provenance["photo"]["rights"] = IMAGE_RIGHTS[photo_req["rights"]]
        if request.get("font") is not None:
            facts = fonts["facts"]
            if facts["source"] == "built-in":
                provenance["font"] = {"source": "built-in", "family": facts["family"], "detail": f"{facts['style']} style"}
            else:
                provenance["font"] = {
                    "source": "supplied",
                    "family": facts["family"],
                    "detail": request["font"]["detail"] or "uploaded by the seller",
                    "license": facts["license"],
                }

        zip_name = f"{os.path.basename(final)}.zip"
        with zipfile.ZipFile(os.path.join(work, zip_name), "w", zipfile.ZIP_STORED) as archive:
            for item in files:
                info = zipfile.ZipInfo(item["file"], date_time=(2020, 1, 1, 0, 0, 0))
                with open(os.path.join(work, item["file"]), "rb") as handle:
                    archive.writestr(info, handle.read())

        manifest = {
            "renderer_version": RENDERER_VERSION,
            "spec_version": spec["spec_version"],
            "pillow_version": pillow_version,
            "python_version": platform.python_version(),
            "max_bytes": limit,
            "advertiser": request["advertiser"],
            "copy": {k: v["text"] for k, v in request["copy"].items()},
            "colors": {"background": to_hex(style["background"]), "accent": to_hex(style["accent"])},
            "logo": logo_facts,
            "photo": {**photo_facts, "focus": request["photo"]["focus"]} if photo_facts else None,
            "font": fonts["facts"],
            "provenance": provenance,
            "files": files,
            "zip": zip_name,
            "warnings": warnings_out,
        }
        with open(os.path.join(work, "manifest.json"), "w", encoding="utf-8") as handle:
            json.dump(manifest, handle, indent=2, ensure_ascii=False)
            handle.write("\n")

        os.rename(work, final)
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise

    return {
        "ok": True,
        "folder": final,
        "zip": os.path.join(final, zip_name),
        "files": [
            {"size": f["size"], "path": os.path.join(final, f["file"]), "bytes": f["bytes"], **({"photo": f["photo"]} if "photo" in f else {})}
            for f in files
        ],
        "max_bytes": limit,
        "provenance": provenance,
        "warnings": warnings_out,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Render one Ad Builder ad set.")
    parser.add_argument("request", help="path to the request JSON file")
    parser.add_argument("--out", required=True, help="folder to put the finished ad set in")
    args = parser.parse_args(argv)
    try:
        result = build(load_request(args.request), args.out)
    except AdProblem as problem:
        print(json.dumps({"ok": False, "kind": problem.kind, "problem": str(problem)}, indent=2))
        print(f"PROBLEM: {problem}", file=sys.stderr)
        return problem.exit_code
    except Exception:
        message = "Something went wrong inside the ad builder. No ads were made."
        print(json.dumps({"ok": False, "kind": "unexpected", "problem": message}, indent=2))
        print(f"PROBLEM: {message}", file=sys.stderr)
        traceback.print_exc()
        return EXIT_UNEXPECTED
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
