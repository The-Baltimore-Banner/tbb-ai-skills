# tbb-ai-skills

Skills for The Baltimore Banner's AI assistants. A skill is a packaged routine
that someone with no technical background can use from the AI tool they already
work in.

We run two platforms, and each calls these routines by a different name:

| Platform | What it is called | What it is |
|---|---|---|
| Claude (claude.ai) | skill | A folder with a `SKILL.md` instructions file, plus the scripts and reference files it needs. |
| ChatGPT Enterprise | skill, in a plugin | The same skill folder, with a plugin manifest. It is uploaded on the Plugins page. OpenAI is retiring custom GPTs, so we do not make them. |

This repo uses "skill" for both.

## Layout

Each skill gets one folder under `skills/`. Anything that decides how a skill
behaves or what it produces is **shared** by both platforms: the instructions,
the reference material, and the scripts. Each platform gets only a thin
packaging layer on top, so the two versions cannot drift apart.

```
skills/
  <skill-name>/
    SKILL.md        shared instructions: the conversation, the inputs, the review rules
    reference/      shared specs and rules the instructions point to
    scripts/        shared code, run in the platform's sandbox (both run Python)
    assets/         shared files the scripts need, such as fonts (optional)
    claude/         how it is packaged and shared on claude.ai
    chatgpt/        how it is packaged as a plugin and shared on ChatGPT
tests/              checks on the shared scripts
```

Each platform folder has a build script that makes the upload zip from the
shared files. That way, a published version can always be rebuilt from this
repo.

## Skills

| Skill | Status | For | Ticket |
|---|---|---|---|
| [Ad Builder](skills/ad-builder/) | 1.3.1 published on ChatGPT; 1.3.0 on claude.ai | Sales | BBA1-4629 |

## Run the tests

The tests need Python 3 with Pillow and pytest. Run these commands from the
root of the repo:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest tests
```
