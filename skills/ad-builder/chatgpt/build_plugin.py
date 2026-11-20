#!/usr/bin/env python3
"""Build the upload zip for ChatGPT.

Usage:
    python skills/ad-builder/chatgpt/build_plugin.py [--out DIR]

ChatGPT takes the skill as a plugin. The plugin root is the root of the zip:

    plugin.json                 plugin manifest (agent-plugins schema 1.0.0)
    .codex-plugin/plugin.json   the same fields, in the Codex plugin format
    assets/icon.png, logo.png   icons (the ChatGPT web upload does not show them yet)
    skills/ad-builder/...       the shared skill files, the same set as the claude.ai zip

Both manifests come from one set of fields, and the version comes from
RENDERER_VERSION in scripts/build_ads.py, so they cannot drift. The plugin
name in the manifests must be the stored name of the plugin that sellers use,
"ad-builder-chatgpt-test". ChatGPT keeps the name from a plugin's first upload,
and "Upload new version" refuses any other name. Sellers see only the display
name, "Ad Builder". The zip file name does not matter to ChatGPT, so it stays
"banner-ad-builder-<version>.zip". The zip is reproducible: the same files give
the same bytes.
"""

import argparse
import importlib.util
import json
import os
import re
import sys
import zipfile

CHATGPT_DIR = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(CHATGPT_DIR)
REPO_ROOT = os.path.dirname(os.path.dirname(SKILL_DIR))
ICONS = ("icon.png", "logo.png")

# The stored name of the ChatGPT plugin that sellers use. It cannot change
# (see chatgpt/PUBLISH.md, step 2). The operator decided on 2026-11-18 to keep
# this plugin, because people already use it.
PLUGIN_NAME = "ad-builder-chatgpt-test"
ZIP_STEM = "banner-ad-builder"
DESCRIPTION = (
    "Makes a set of display ads in The Baltimore Banner's five standard sizes "
    "from an advertiser's logo, copy, and photo, and changes dates or times in a finished ad."
)
AUTHOR = {"name": "The Baltimore Banner"}
INTERFACE = {
    "displayName": "Ad Builder",
    "shortDescription": "Display ads in The Banner's five standard sizes",
    "longDescription": DESCRIPTION,
    "developerName": "The Baltimore Banner",
    "category": "Productivity",
    "defaultPrompt": ["Use Ad Builder to make display ads for an advertiser."],
    "brandColor": "#FF5C21",
    "composerIcon": "./assets/icon.png",
    "logo": "./assets/logo.png",
}


def _claude_build_zip():
    """The claude.ai builder, for its file list and frontmatter check."""
    path = os.path.join(SKILL_DIR, "claude", "build_zip.py")
    spec = importlib.util.spec_from_file_location("build_zip", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def renderer_version():
    with open(os.path.join(SKILL_DIR, "scripts", "build_ads.py"), encoding="utf-8") as handle:
        match = re.search(r'^RENDERER_VERSION = "([0-9]+\.[0-9]+\.[0-9]+)"$', handle.read(), re.M)
    if not match:
        raise SystemExit("RENDERER_VERSION not found in scripts/build_ads.py.")
    return match.group(1)


def manifests(version):
    """The two manifest files, by their path in the zip."""
    plugin = {
        "$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
        "name": PLUGIN_NAME,
        "version": version,
        "description": DESCRIPTION,
        "author": AUTHOR,
        "extensions": {"com.openai": {"interface": INTERFACE}},
    }
    codex = {
        "name": PLUGIN_NAME,
        "version": version,
        "description": DESCRIPTION,
        "author": AUTHOR,
        "skills": "./skills/",
        "interface": INTERFACE,
    }
    return {
        "plugin.json": json.dumps(plugin, indent=2) + "\n",
        ".codex-plugin/plugin.json": json.dumps(codex, indent=2) + "\n",
    }


def _add(archive, name, data):
    info = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    archive.writestr(info, data)


def build(out_dir):
    claude = _claude_build_zip()
    folder = os.path.basename(SKILL_DIR)
    problems = claude.check_frontmatter(claude.frontmatter(os.path.join(SKILL_DIR, "SKILL.md")), folder)
    if problems:
        raise SystemExit("SKILL.md frontmatter problems:\n- " + "\n- ".join(problems))
    version = renderer_version()
    os.makedirs(out_dir, exist_ok=True)
    zip_path = os.path.join(out_dir, f"{ZIP_STEM}-{version}.zip")
    entries = {name: text.encode("utf-8") for name, text in manifests(version).items()}
    for icon in ICONS:
        with open(os.path.join(CHATGPT_DIR, "assets", icon), "rb") as handle:
            entries[f"assets/{icon}"] = handle.read()
    for rel in claude.package_files():
        with open(os.path.join(SKILL_DIR, rel), "rb") as handle:
            entries[f"skills/{folder}/{rel}"] = handle.read()
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(entries):
            _add(archive, name, entries[name])
    return zip_path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default=os.path.join(REPO_ROOT, "out"), help="folder for the zip (default: out/ at the repo root)")
    args = parser.parse_args(argv)
    path = build(args.out)
    print(f"{path} ({os.path.getsize(path):,} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
