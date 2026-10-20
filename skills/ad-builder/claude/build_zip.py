#!/usr/bin/env python3
"""Build the upload zip for claude.ai.

Usage:
    python skills/ad-builder/claude/build_zip.py [--out DIR]

claude.ai wants the skill folder at the root of the zip, so the archive holds
ad-builder/SKILL.md, ad-builder/reference/..., and so on. Only the files the
skill needs at run time go in: SKILL.md, reference/, scripts/, and assets/.
The zip is reproducible: the same files give the same bytes.
"""

import argparse
import os
import re
import sys
import zipfile

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_ROOT = os.path.dirname(os.path.dirname(SKILL_DIR))
INCLUDE = ("SKILL.md", "reference", "scripts", "assets")
SKIP_DIRS = {"__pycache__"}
SKIP_SUFFIXES = (".pyc",)
NAME_MAX = 64
DESCRIPTION_MAX = 200  # claude.ai's limit; the API allows more


def frontmatter(path):
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    match = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not match:
        raise SystemExit("SKILL.md has no frontmatter.")
    fields = {}
    for line in match.group(1).splitlines():
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    return fields


def check_frontmatter(fields, folder_name):
    problems = []
    name = fields.get("name", "")
    description = fields.get("description", "")
    if name != folder_name:
        problems.append(f"name {name!r} must match the folder name {folder_name!r}")
    if not re.fullmatch(r"[a-z0-9-]{1,%d}" % NAME_MAX, name):
        problems.append(f"name must be 1-{NAME_MAX} lowercase letters, digits, or hyphens")
    if "anthropic" in name or "claude" in name:
        problems.append("name must not contain 'anthropic' or 'claude'")
    if not description:
        problems.append("description is empty")
    if len(description) > DESCRIPTION_MAX:
        problems.append(f"description is {len(description)} characters; claude.ai allows {DESCRIPTION_MAX}")
    if "<" in description or ">" in description:
        problems.append("description must not contain angle brackets")
    return problems


def package_files():
    files = []
    for entry in INCLUDE:
        path = os.path.join(SKILL_DIR, entry)
        if os.path.isfile(path):
            files.append(entry)
            continue
        for root, dirs, names in os.walk(path):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            for name in sorted(names):
                if name.endswith(SKIP_SUFFIXES):
                    continue
                files.append(os.path.relpath(os.path.join(root, name), SKILL_DIR))
    return sorted(f.replace(os.sep, "/") for f in files)


def build(out_dir):
    folder = os.path.basename(SKILL_DIR)
    problems = check_frontmatter(frontmatter(os.path.join(SKILL_DIR, "SKILL.md")), folder)
    if problems:
        raise SystemExit("SKILL.md frontmatter problems:\n- " + "\n- ".join(problems))
    os.makedirs(out_dir, exist_ok=True)
    zip_path = os.path.join(out_dir, f"{folder}.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for rel in package_files():
            info = zipfile.ZipInfo(f"{folder}/{rel}", date_time=(2020, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            with open(os.path.join(SKILL_DIR, rel), "rb") as handle:
                archive.writestr(info, handle.read())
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
