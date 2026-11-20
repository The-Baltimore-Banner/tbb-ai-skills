"""Tests for the claude.ai package of the Ad Builder skill."""

import importlib.util
import os
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "skills", "ad-builder", "claude", "build_zip.py")

spec = importlib.util.spec_from_file_location("build_zip", SCRIPT)
build_zip = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_zip)


def test_frontmatter_meets_claude_ai_limits():
    fields = build_zip.frontmatter(os.path.join(build_zip.SKILL_DIR, "SKILL.md"))
    assert build_zip.check_frontmatter(fields, "ad-builder") == []


def test_frontmatter_check_catches_problems():
    assert build_zip.check_frontmatter({"name": "ad-builder", "description": "x" * 201}, "ad-builder")
    assert build_zip.check_frontmatter({"name": "Ad Builder", "description": "ok"}, "Ad Builder")
    assert build_zip.check_frontmatter({"name": "claude-ads", "description": "ok"}, "claude-ads")
    assert build_zip.check_frontmatter({"name": "ad-builder", "description": "ok"}, "other-folder")


def test_zip_layout(tmp_path):
    path = build_zip.build(str(tmp_path))
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
    assert all(n.startswith("ad-builder/") for n in names)
    for required in (
        "ad-builder/SKILL.md",
        "ad-builder/reference/sizes.json",
        "ad-builder/reference/request-format.md",
        "ad-builder/scripts/build_ads.py",
        "ad-builder/assets/fonts/LiberationSans-Regular.ttf",
        "ad-builder/assets/fonts/LiberationSans-Bold.ttf",
        "ad-builder/assets/fonts/OFL-LiberationSans.txt",
        "ad-builder/assets/fonts/SourceSerif4-Regular.ttf",
        "ad-builder/assets/fonts/SourceSerif4-Bold.ttf",
        "ad-builder/assets/fonts/OFL-SourceSerif4.txt",
        "ad-builder/assets/fonts/ZillaSlab-Regular.ttf",
        "ad-builder/assets/fonts/ZillaSlab-Bold.ttf",
        "ad-builder/assets/fonts/OFL-ZillaSlab.txt",
        "ad-builder/assets/fonts/Oswald-Regular.ttf",
        "ad-builder/assets/fonts/Oswald-Bold.ttf",
        "ad-builder/assets/fonts/OFL-Oswald.txt",
        "ad-builder/assets/fonts/Copse-Regular.ttf",
        "ad-builder/assets/fonts/OFL-Copse.txt",
        "ad-builder/scripts/edit_ad_text.py",
        "ad-builder/reference/edit-text.md",
    ):
        assert required in names
    assert not any("__pycache__" in n or n.endswith(".pyc") for n in names)
    assert not any(n.startswith(("ad-builder/claude/", "ad-builder/README")) for n in names)


def test_zip_is_reproducible(tmp_path):
    a = build_zip.build(str(tmp_path / "a"))
    b = build_zip.build(str(tmp_path / "b"))
    assert open(a, "rb").read() == open(b, "rb").read()


def test_unzipped_skill_runs(tmp_path):
    """The script works from the unzipped package, not only from the repo."""
    import json
    import subprocess
    import sys

    with zipfile.ZipFile(build_zip.build(str(tmp_path))) as archive:
        archive.extractall(tmp_path / "unzipped")
    req = tmp_path / "req.json"
    req.write_text(json.dumps({
        "advertiser": "Acme",
        "logo": None,
        "copy": {"headline": {"text": "Hello Baltimore", "source": "supplied"}, "cta": {"text": "Visit", "source": "supplied"}},
    }))
    script = tmp_path / "unzipped" / "ad-builder" / "scripts" / "build_ads.py"
    proc = subprocess.run([sys.executable, "-I", str(script), str(req), "--out", str(tmp_path / "out")], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    assert len(json.loads(proc.stdout)["files"]) == 5
