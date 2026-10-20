# tbb-ai-skills

Skills for The Baltimore Banner's AI assistants. A skill is a packaged routine
that someone with no technical background can use from the AI tool they already
work in.

We run two platforms, and each calls these routines by a different name:

| Platform | What it is called | What it is |
|---|---|---|
| Claude (claude.ai) | skill | A folder with a `SKILL.md` instructions file, plus the scripts and reference files it needs. |
| ChatGPT Enterprise | custom GPT | Instructions, knowledge files, and capabilities such as code interpreter, configured in the GPT builder. |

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
    claude/         how it is packaged and shared on claude.ai
    chatgpt/        the exact GPT configuration, and a short guide to publishing it
tests/              checks on the shared scripts
```

A custom GPT exists only in the GPT builder's web form, so `chatgpt/` keeps its
exact configuration. That way, the deployed GPT can always be rebuilt from this
repo.

## Skills

| Skill | Status | For | Ticket |
|---|---|---|---|
| [Ad Builder](skills/ad-builder/) | Planned | Sales | BBA1-4629 |
