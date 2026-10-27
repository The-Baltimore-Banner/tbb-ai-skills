# Publish Ad Builder on claude.ai

A merge to `main` publishes nothing. A person with the right access publishes
the skill by hand, with the steps below. Agents never publish.

## What you need

- An Owner role in the claude.ai organization, to share the skill with the whole
  sales team. A member can upload it for their own account only.
- A checkout of this repo at the commit that you publish.
- Python 3.

## 1. Check the organization settings

1. In claude.ai, open **Organization settings** > **Plugins & skills** >
   **Policy**.
2. Make sure that **Skills** is on.
3. Make sure that **Code execution and file creation** is on. The skill cannot
   run its script without it.

Network access for code execution can stay off. The skill does not use it.

## 2. Probe the sandbox (first publish only)

Do this once, before the first publish, and again if the skill stops working.

1. Open a new chat in claude.ai.
2. Upload `skills/ad-builder/claude/sandbox_probe.py`.
3. Ask Claude: "Run this file and show me the full output."
4. Copy the output into the "Where it has run" section of
   `skills/ad-builder/README.md`, with the date.

The skill needs Pillow 8.2 or newer, and PNG and JPEG saving. If the probe
shows that Pillow is missing, stop. The skill cannot work there.

## 3. Build the zip

Run these commands from the root of the repo:

```bash
git checkout <commit to publish>
python skills/ad-builder/claude/build_zip.py
```

The script writes `out/ad-builder.zip` and prints its size. It refuses to build
if the `SKILL.md` frontmatter breaks a claude.ai limit.

## 4. Upload the skill

**For the whole organization (Owner).** The claude.ai help center says that
Owners of Team and Enterprise organizations can provision a skill for all
members. Another Anthropic document says that claude.ai has no org-wide
distribution. Check which is true on your admin page:

1. Open **Organization settings** > **Plugins & skills**.
2. Look for a way to add a skill for the organization.
3. If it is there, upload `out/ad-builder.zip` there.
4. If it is not there, use the steps for one account below, and tell each
   seller to do the same.

**For one account.**

1. Open **Customize** > **Skills**.
2. Click **+** > **+ Create skill** > **Upload a skill**.
3. Select `out/ad-builder.zip`.
4. Make sure that the skill is on.

To update an earlier version, remove the old skill first, and then upload the
new zip.

## 5. Check it

1. Open a new chat.
2. Upload a logo, and type: "Make display ads for <advertiser> about <offer>."
3. Make sure that Claude uses the Ad Builder skill and gives you five images and
   a zip.
4. Make sure that each file is 50,000 bytes or smaller. Measure the downloaded
   file, not the number in the chat.
5. Record the result in the publish log below.

## Publish log

Add one row for each publish.

| Date | Who | Commit | Where (org-wide or one account) | Check result |
|---|---|---|---|---|
| 2026-10-21 | Peter Rasmussen | `68d9a33` (v1; the skill files are unchanged through `481371e`) | To confirm | The operator ran requests in claude.ai and checked the 975x250 newsletter ad by eye. Byte sizes of the downloaded files not recorded. |
