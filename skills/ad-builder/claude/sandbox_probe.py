"""Report what a claude.ai code sandbox provides. Not part of the skill.

Paste this file into a claude.ai chat that has code execution, and ask Claude to
run it and show the output. The answers decide whether the Ad Builder script can
run there. Record the result in skills/ad-builder/README.md.

It tries one network request, to learn whether the sandbox network is on. The
skill itself never uses the network.
"""

import glob
import io
import json
import os
import platform
import sys
import urllib.request

report = {
    "python": sys.version.split()[0],
    "platform": platform.platform(),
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
except ImportError:
    report["pillow"] = "NOT INSTALLED"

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

try:
    urllib.request.urlopen("https://pypi.org/simple/pillow/", timeout=5)
    report["network_pypi"] = "reachable"
except Exception as exc:
    report["network_pypi"] = f"blocked: {type(exc).__name__}"

print(json.dumps(report, indent=2))
