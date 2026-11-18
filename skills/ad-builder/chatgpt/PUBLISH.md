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
2. Open the **Ad Builder** plugin, and use **Upload new version** to upload
   `out/banner-ad-builder-<version>.zip`.
3. Open the plugin page, and make sure that it shows the name **Ad Builder**
   and the new version.

The plugin name in both manifests is `ad-builder-chatgpt-test`. That is the
stored name of the plugin that sellers use. ChatGPT keeps the name that a plugin
had on its first upload, and **Upload new version** refuses a zip with a
different name: "Plugin upload name must match the existing plugin". Sellers do
not see this name. They see the display name, **Ad Builder**. The name of the
zip file does not matter. `build_plugin.py` and its tests keep the name fixed.

History of the name:

- The plugin got the stored name `ad-builder-chatgpt-test` on its first upload,
  by 2026-10-28. That is the file name of a test zip with no plugin manifest.
- On 2026-11-04, 1.3.1 had the manifest name `banner-ad-builder`. The plugin
  refused it, so 1.3.1 was uploaded as a new plugin. Whether that second plugin
  still exists, and who used it, is not recorded.
- On 2026-11-18, **Upload new version** refused 1.4.0 for the same reason.
  ChatGPT Plugin Creator changed the name in both manifests to
  `ad-builder-chatgpt-test`, and the update of the plugin in use worked. The
  operator decided to keep this plugin, because people already use it. So the
  build now writes the stored name.

If you must make the plugin again, remove the old plugin first, upload the zip
as a new plugin, and share it again. Sharing does not carry over to a new
plugin. Remove test plugins when you no longer need them, so that sellers do not
pick the wrong one.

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
| by 2026-10-28 | Peter Rasmussen | Skill files from `d697f17` (1.3.0), built before this guide existed. On 2026-11-04, ChatGPT reported that the plugin in use had the stored name `ad-builder-chatgpt-test` (see step 2). | `banner-ad-builder-plugin-1.3.0-test.zip`, sha256 `75ac3868ab699b137c4d300958b696166467c9a629152df82d675ba28ddf94c4` | Shared by link. The operator shared it with a designer and with the CTO (the operator confirmed on 2026-10-29). | The plugin page shows the manifest fields above. `build_plugin.py` rebuilds the same 20 files, byte for byte. A set in the serif font style was made on ChatGPT; which package made it is not recorded. The operator made a real ad set with this 1.3.0 plugin, and sales gave it to a client (the operator reported on 2026-10-29). |
| 2026-11-04 | Peter Rasmussen | `cddcb75` (1.3.1) | `banner-ad-builder-1.3.1.zip`, 1,114,752 bytes, sha256 `5925f1e3d0c5f9cb1b34c00eca47d1494a483d58dfb033d5c3b12c894ffdac11` | To confirm | Uploaded as a new plugin, because the 1.3.0 plugin had a different stored name (see step 2). The upload worked. Check set: to confirm. |
| 2026-11-18 | Peter Rasmussen | `c33953e` (1.4.0; BBA1-4923 and BBA1-4932) | Built from `c33953e` as `banner-ad-builder-1.4.0.zip` (1,130,501 bytes, sha256 `8de5e22f99ce6c14a4adbffb648e95c73ee9023ad84491c35f55e55c4ffc2b56`). ChatGPT Plugin Creator changed the name in both manifests to `ad-builder-chatgpt-test` before the upload, so the uploaded file is not that file; its size and sha256 are not recorded. From the next commit, `build_plugin.py` writes that name itself. | Uploaded with **Upload new version** to the plugin in use (stored name `ad-builder-chatgpt-test`), so its sharing is unchanged. | The operator reported that the plugin works. |
