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

Network access for code execution can stay off. The script does not use it.

From 1.4.0 (BBA1-4923), the skill can use an image from the advertiser's
website. On claude.ai the assistant cannot save that image into the sandbox
unless the advertiser's domain is on the network allowlist. We do not add
advertiser domains. So on claude.ai the assistant gives the seller the address
of the image, and the seller uploads it. Claude still gets 1.4.0, because SVG
logos (BBA1-4932), the AVIF message, and the rights answer work with uploads.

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

To update an earlier version, open the skill and use **Replace**, and then
upload the new zip. This worked for 1.3.1 on 2026-11-04, and the skill kept its
place.

Upload the claude.ai zip, `ad-builder*.zip`. Do not upload the ChatGPT plugin
zip, `banner-ad-builder-*.zip`. Its `SKILL.md` is one folder deeper, and
claude.ai refuses it: "SKILL.md file must be in the top-level folder, not nested
deeper".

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
| 2026-10-27 | Peter Rasmussen | `dc1f603` (1.2.0; `ad-builder.zip`, 1,007,455 bytes, sha256 `aa327023b81a70cedd163e7eb6896773d5f89fd6d8fd7656a0f8b2afc4059f1a`) | To confirm | The operator confirmed this publish when closing BBA1-4637 and BBA1-4638. Check result not recorded. |
| 2026-10-27 | Peter Rasmussen | `d697f17` (1.3.0; `ad-builder-1.3.0.zip`, 1,008,237 bytes, sha256 `50433f51d4aaa16367738cc77095338eb128b20aa21deb2ffc4255807540ac0b`) | Org-wide: shared with the whole claude.ai organization (the operator confirmed on 2026-10-29) | A person made a set with the square logomark and checked that the logo shows with a margin of its black background, in all five sizes. This check closed BBA1-4713. Byte sizes of the downloaded files not recorded. |
| 2026-11-04 | Peter Rasmussen | `cddcb75` (1.3.1; the skill files are unchanged through `86ce17e`; `ad-builder-1.3.1.zip`, 1,008,332 bytes, sha256 `ea3ed6579e388a0ccd105f27765dff248bc655db1b7a035d1e1ce247c09ec8a3`) | Replaced the 1.3.0 skill in place, which was shared with the whole organization | The upload worked. The operator waived the check-set images on 2026-11-04. |
| 2026-11-18 | Peter Rasmussen | `c33953e` (1.4.0, BBA1-4923 and BBA1-4932; `ad-builder.zip`, 1,024,081 bytes, sha256 `6cdc9f2f6e065cbe265d0bbc506be938e34dd3e7bd3a83db1188aa620fff1540`; the skill files are unchanged through `198c43a`) | Replaced the 1.3.1 skill in place, which was shared with the whole organization | The operator ran the sandbox probe in claude.ai on 2026-11-18 (see README.md, "Where it has run"). Check set: to confirm. |

ChatGPT also runs 1.4.0, from the same skill files (see `chatgpt/PUBLISH.md`). Before that, it ran 1.3.0 and 1.3.1. Its 1.3.0 package, `banner-ad-builder-plugin-1.3.0-test.zip` (sha256 `75ac3868ab699b137c4d300958b696166467c9a629152df82d675ba28ddf94c4`), holds the same 16 skill files as the claude.ai zip, byte for byte. It adds a plugin manifest and icons that are not in this repo yet. The ChatGPT package layout and its publish guide are BBA1-4631.
