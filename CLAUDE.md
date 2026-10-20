# CLAUDE.md

**`AGENTS.md` is the operating contract for this repo. Read it first.** This
file adds only notes for Claude Code. It does not restate the rules of
`AGENTS.md`, so that the two files cannot disagree.

For the repo layout and the platform terms, see [`README.md`](README.md).

## Notes for Claude Code

- **The skills in this repo are not Claude Code skills.** Claude Code loads
  skills from `.claude/skills/`. The `SKILL.md` files under `skills/` are for
  claude.ai and ChatGPT Enterprise users. Do not move them into `.claude/`, and
  do not expect Claude Code to load them.
- **Cut branches in a worktree.** Do not create or switch to a ticket branch
  in the primary checkout. Use this command:

  ```bash
  git worktree add "$WT_ROOT_DIR/tbb-ai-skills/<branch>" -b <branch> origin/main
  ```

- **Check the agent contract after you edit `AGENTS.md`.** Run this command
  from `news-detector-meta`:

  ```bash
  python scripts/check_agents_contract.py --gh-root <directory that holds this checkout> tbb-ai-skills
  ```

- **Do not publish.** A merge to `main` deploys nothing, and the operator
  publishes skills by hand. See `AGENTS.md` → "Operating Rules".
