"""Report what a code sandbox provides. Not part of the skill.

Upload this file into a claude.ai chat or a ChatGPT chat that has code execution,
and ask the assistant to run it and show the output. The answers decide whether
the Ad Builder script can run there. Record the result in
skills/ad-builder/README.md.

It tries a few network requests, to learn whether the sandbox network is on and
whether an advertiser's website is reachable from the sandbox. To try other
addresses, put them on the command line, or set PROBE_URL. Otherwise it tries
two Gaylord Hotels images. The skill itself never uses the network.

It also reports which image formats Pillow can read (WebP, AVIF, HEIC), and
which SVG converters are present (BBA1-4923, BBA1-4932, BBA1-4933).
"""

import glob
import io
import json
import os
import platform
import shutil
import sys
import sysconfig
import urllib.error
import urllib.request

report = {
    "python": sys.version.split()[0],
    "platform": platform.platform(),
    "machine": platform.machine(),
    "python_abi": sysconfig.get_config_var("SOABI"),
    "cwd": os.getcwd(),
}

try:
    import PIL
    from PIL import Image, ImageDraw, ImageFont

    report["pillow"] = PIL.__version__
    formats = {}
    for fmt in ("PNG", "JPEG", "WEBP"):
        try:
            Image.new("RGB", (8, 8)).save(io.BytesIO(), fmt)
            formats[fmt] = "ok"
        except Exception as exc:
            formats[fmt] = f"fails: {exc}"
    report["save_formats"] = formats
    draw = ImageDraw.Draw(Image.new("RGB", (100, 30)))
    report["rounded_rectangle"] = hasattr(draw, "rounded_rectangle")
    report["freetype"] = bool(getattr(ImageFont, "core", None) and hasattr(ImageFont.core, "getfont"))
    try:
        from PIL import features

        report["pillow_features"] = {k: features.check(k) for k in ("webp", "avif", "jpg", "zlib", "libtiff")}
    except Exception as exc:
        report["pillow_features"] = f"fails: {exc}"
    # Read back a tiny image in each format that Pillow can write, to prove decoding.
    decode = {}
    for fmt in ("WEBP", "AVIF"):
        try:
            buf = io.BytesIO()
            Image.new("RGB", (8, 8), (200, 30, 30)).save(buf, fmt)
            buf.seek(0)
            Image.open(buf).load()
            decode[fmt] = "ok"
        except Exception as exc:
            decode[fmt] = f"fails: {type(exc).__name__}: {exc}"
    report["write_then_read"] = decode
except ImportError:
    report["pillow"] = "NOT INSTALLED"

modules = {}
for name in ("pillow_heif", "pillow_avif", "cairosvg", "cairocffi", "resvg_py", "svglib", "reportlab", "fitz"):
    try:
        module = __import__(name)
        modules[name] = getattr(module, "__version__", "present")
    except Exception as exc:
        modules[name] = f"missing: {type(exc).__name__}"
report["python_modules"] = modules
report["programs"] = {p: shutil.which(p) for p in ("rsvg-convert", "resvg", "inkscape", "magick", "convert", "heif-convert", "gs")}
report["libraries"] = sorted({os.path.basename(f) for pat in ("libcairo.so*", "librsvg-2.so*", "libheif.so*", "libde265.so*", "libavif.so*")
                              for f in glob.glob(f"/usr/lib/**/{pat}", recursive=True)})

report["font_files"] = len(glob.glob("/usr/share/fonts/**/*.[ot]tf", recursive=True))
# Each root (examples, public, user, ...) with whether it is writable, then the
# installed user skills in full. The example list is long, so it is only counted.
report["skill_roots"] = {
    d: {"entries": len(os.listdir(d)), "writable": os.access(d, os.W_OK)}
    for d in sorted(glob.glob("/mnt/skills/*")) if os.path.isdir(d)
}
report["user_skills"] = sorted(os.listdir("/mnt/skills/user")) if os.path.isdir("/mnt/skills/user") else "no /mnt/skills/user"
report["tmp_writable"] = os.access("/tmp", os.W_OK)
report["user_data"] = {d: sorted(os.listdir(d))[:20] for d in glob.glob("/mnt/user-data/*") if os.path.isdir(d)}
report["mnt_data"] = sorted(os.listdir("/mnt/data"))[:20] if os.path.isdir("/mnt/data") else "no /mnt/data"

# The images of the 2026-11-11 sales request (BBA1-4923), used when no address is given.
DEFAULT_TARGETS = [
    "https://www.gaylordhotels.com/resourcefiles/svg-icons/gaylord-hotel-logo.svg",
    "https://www.gaylordhotels.com/resourcefiles/hero-image/seating-area-in-gaylord-hotel-kissimmee-florida.jpg",
]


def try_url(url, attempts=2):
    """One request, tried twice, so that one dropped connection does not read as blocked."""
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (sandbox probe)"})
    result = None
    for _ in range(attempts):
        try:
            with urllib.request.urlopen(request, timeout=8) as response:
                return f"reachable: HTTP {response.status}, {response.headers.get('Content-Type')}"
        except urllib.error.HTTPError as exc:
            return f"reached, but HTTP {exc.code}"
        except Exception as exc:
            result = f"blocked: {type(exc).__name__}: {exc}"
    return result


report["network"] = {
    "pypi": try_url("https://pypi.org/simple/pillow/"),
    "example.com": try_url("https://example.com/"),
}
targets = sys.argv[1:] or ([os.environ["PROBE_URL"]] if os.environ.get("PROBE_URL") else DEFAULT_TARGETS)
report["network"]["targets"] = {url: try_url(url) for url in targets}

print(json.dumps(report, indent=2))
