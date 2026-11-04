# Publish Ad Builder on ChatGPT

A merge to `main` publishes nothing. A person with the right access publishes
the plugin by hand, with the steps below. Agents never publish.

ChatGPT gets Ad Builder as a **plugin** that holds one skill. The skill files are
the same as in the claude.ai zip, byte for byte. Only the packaging is different.
We do not make a custom GPT, because OpenAI is retiring custom GPTs.

## What you need

- Access to upload plugins in the ChatGPT Enterprise workspace.
- A checkout of this repo at the commit that you publish.
- Python 3.

## 1. Build the zip

Run these commands from the root of the repo:

```bash
git checkout <commit to publish>
python skills/ad-builder/chatgpt/build_plugin.py
```

The script writes `out/banner-ad-builder-<version>.zip` and prints its size. The
version comes from `RENDERER_VERSION` in `scripts/build_ads.py`. The script
refuses to build if the `SKILL.md` frontmatter breaks a claude.ai limit, so that
both platforms get the same `SKILL.md`.

Record the sha256 of the zip (`sha256sum out/banner-ad-builder-<version>.zip`).

## 2. Upload the plugin

1. In ChatGPT, open **Customize** > **Plugins**.
2. Upload `out/banner-ad-builder-<version>.zip`.
3. Open the plugin page, and make sure that it shows the name **Ad Builder**
   and the new version.

Do not change the plugin name, `banner-ad-builder`. The build and its tests keep
it fixed. We have not tested what ChatGPT does with a new name, and it can
install a second plugin next to the first.

How ChatGPT updates a plugin that is already installed is not recorded yet.
Write down what you did in the publish log below. Remove test plugins (for
example, "Ad Builder Test") when you no longer need them, so that sellers do
not pick the wrong one.

## 3. Check it

1. Open a new chat.
2. Upload a logo, and type: "Use Ad Builder to make display ads for
   <advertiser> about <offer>."
3. Make sure that ChatGPT uses the Ad Builder skill and gives you five images
   and a zip.
4. Make sure that each file is 50,000 bytes or smaller. Measure the downloaded
   file, not the number in the chat.
5. Record the result in the publish log below.

## What ChatGPT reads from the manifest

The zip has two manifests with the same fields: `plugin.json` and
`.codex-plugin/plugin.json`. We do not know which one ChatGPT reads. On the 1.3.0
upload, the plugin page showed:

| Field | Shown | What ChatGPT shows |
|---|---|---|
| `displayName` | Yes | "Ad Builder" |
| `shortDescription` | Yes | Under the name |
| `longDescription` | Yes | On the plugin page |
| `defaultPrompt` | Yes | The suggested prompt |
| `category` | Yes | "Productivity" |
| `version` | Yes | "1.3.0" |
| `brandColor` | Probably | The plugin name in the suggested prompt is in the brand color |
| `developerName` | No | The person who uploaded the plugin |
| `composerIcon`, `logo` | No | A default icon |
| (no website field) | No | "Website: Unavailable" |

The skill folder also accepts `agents/openai.yaml`, but OpenAI documents it only
for the ChatGPT desktop app. A test zip with it showed no icon.

## Publish log

Add one row for each publish.

| Date | Who | Commit | Zip | Where (workspace or one account) | Check result |
|---|---|---|---|---|---|
| by 2026-10-28 | Peter Rasmussen | Skill files from `d697f17` (1.3.0), built before this guide existed | `banner-ad-builder-plugin-1.3.0-test.zip`, sha256 `75ac3868ab699b137c4d300958b696166467c9a629152df82d675ba28ddf94c4` | Shared by link. The operator shared it with a designer and with the CTO (the operator confirmed on 2026-10-29). | The plugin page shows the manifest fields above. `build_plugin.py` rebuilds the same 20 files, byte for byte. A set in the serif font style was made on ChatGPT; which package made it is not recorded. The operator made a real ad set with this 1.3.0 plugin, and sales gave it to a client (the operator reported on 2026-10-29). |
