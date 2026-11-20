"""Tests for the ChatGPT package (plugin layout) of the Ad Builder skill."""

import importlib.util
import json
import os
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL = os.path.join(ROOT, "skills", "ad-builder")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build_plugin = _load("build_plugin", os.path.join(SKILL, "chatgpt", "build_plugin.py"))
build_zip = _load("build_zip", os.path.join(SKILL, "claude", "build_zip.py"))
build_ads = _load("build_ads", os.path.join(SKILL, "scripts", "build_ads.py"))


def _read(path):
    with zipfile.ZipFile(path) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def test_zip_layout(tmp_path):
    names = set(_read(build_plugin.build(str(tmp_path))))
    for required in (
        "plugin.json",
        ".codex-plugin/plugin.json",
        "assets/icon.png",
        "assets/logo.png",
        "skills/ad-builder/SKILL.md",
        "skills/ad-builder/reference/sizes.json",
        "skills/ad-builder/scripts/build_ads.py",
        "skills/ad-builder/assets/fonts/SourceSerif4-Regular.ttf",
        "skills/ad-builder/scripts/edit_ad_text.py",
        "skills/ad-builder/reference/edit-text.md",
        "skills/ad-builder/assets/fonts/Copse-Regular.ttf",
    ):
        assert required in names
    assert all(n in ("plugin.json", ".codex-plugin/plugin.json") or n.startswith(("assets/", "skills/ad-builder/")) for n in names)
    assert not any("__pycache__" in n or n.endswith(".pyc") for n in names)
    assert not any(n.startswith(("skills/ad-builder/claude/", "skills/ad-builder/chatgpt/", "skills/ad-builder/README")) for n in names)


def test_zip_is_reproducible(tmp_path):
    a = build_plugin.build(str(tmp_path / "a"))
    b = build_plugin.build(str(tmp_path / "b"))
    assert open(a, "rb").read() == open(b, "rb").read()


def test_skill_files_match_the_claude_zip(tmp_path):
    """Both platforms get the same skill files, byte for byte."""
    chatgpt = _read(build_plugin.build(str(tmp_path / "chatgpt")))
    claude = _read(build_zip.build(str(tmp_path / "claude")))
    from_chatgpt = {n[len("skills/"):]: data for n, data in chatgpt.items() if n.startswith("skills/")}
    assert from_chatgpt == claude


def test_manifests_agree_and_carry_the_renderer_version(tmp_path):
    files = _read(build_plugin.build(str(tmp_path)))
    plugin = json.loads(files["plugin.json"])
    codex = json.loads(files[".codex-plugin/plugin.json"])
    assert plugin["version"] == codex["version"] == build_ads.RENDERER_VERSION
    # "Upload new version" refuses a name other than the stored name of the plugin in use.
    assert plugin["name"] == codex["name"] == "ad-builder-chatgpt-test"
    assert plugin["description"] == codex["description"]
    assert plugin["extensions"]["com.openai"]["interface"] == codex["interface"]
    assert codex["skills"] == "./skills/"
    for key in ("composerIcon", "logo"):
        assert codex["interface"][key].removeprefix("./") in files


def test_unzipped_skill_runs(tmp_path):
    """The script works from the unzipped plugin, not only from the repo."""
    import subprocess
    import sys

    with zipfile.ZipFile(build_plugin.build(str(tmp_path))) as archive:
        archive.extractall(tmp_path / "unzipped")
    req = tmp_path / "req.json"
    req.write_text(json.dumps({
        "advertiser": "Acme",
        "logo": None,
        "copy": {"headline": {"text": "Hello Baltimore", "source": "supplied"}, "cta": {"text": "Visit", "source": "supplied"}},
    }))
    script = tmp_path / "unzipped" / "skills" / "ad-builder" / "scripts" / "build_ads.py"
    proc = subprocess.run([sys.executable, "-I", str(script), str(req), "--out", str(tmp_path / "out")], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    assert len(json.loads(proc.stdout)["files"]) == 5
