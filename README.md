# tbb-ai-skills

AI assistant skills from [The Baltimore Banner](https://www.thebanner.com/), a
nonprofit local newsroom. A skill is a packaged routine that a person with no
technical background can use from the AI assistant they already work in. Each
skill here runs on **Claude (claude.ai)** and on **ChatGPT**, from one set of
files.

We built these skills for our own staff. We publish them so that other
newsrooms and publishers can use them, change them, and learn from them.

## Skills

| Skill | What it does | Version |
|---|---|---|
| [Ad Builder](skills/ad-builder/) | Makes a set of display ads from a logo and copy, and changes dates or times in a finished ad. | 1.5.0 |

## Ad Builder

Ad Builder is for ad sales teams. A seller tells the assistant the advertiser,
the message, and the call to action, and uploads a logo. The assistant asks for
anything that is missing, drafts or tightens the copy, gets the seller's
approval, and then returns a set of ready-to-send image ads in a zip.

It does two jobs:

- **Make new ads.** It makes one ad in each of five sizes:

  | Size | Name |
  |---|---|
  | 728x90 | Leaderboard |
  | 300x250 | Medium rectangle |
  | 300x600 | Half page |
  | 320x50 | Mobile banner |
  | 975x250 | Newsletter |

  Each file is 50,000 bytes or smaller. Text shrinks to fit and is never cut.
  Text colors meet a 4.5:1 contrast ratio. A seller can add one photo, pick one
  of four built-in font styles (sans, serif, slab, condensed), or upload the
  advertiser's own font.
- **Change text in a finished ad.** A seller uploads a finished PNG ad and asks
  for a change, for example new dates for this year's event. The script copies
  letters from the same ad, so that the new text matches the old text. It then
  proves that no pixel outside the changed text has changed. The seller approves
  a zoomed before-and-after image.

Why it is built this way:

- **A script makes every image, not the AI model.** The assistant collects the
  content and runs the script. The model never draws, edits, or resizes an ad,
  so the layout, the byte limit, and the contrast checks are the same every
  time.
- **It tells the seller where each input came from**, for example "you gave me
  this logo" or "I found this photo on the advertiser's website". A
  `manifest.json` in each zip records the inputs and their sources.
- **It is all or nothing.** If one size fails, it returns no files and says
  why in plain words.
- **It needs no network and no credentials.** The script runs in the
  assistant's code sandbox and uses only Python and Pillow.

The [Ad Builder README](skills/ad-builder/README.md) has the full
specification, the design decisions, and the test results.

## What you need

- **Claude:** a claude.ai account with **Skills** and **Code execution and file
  creation** turned on. On a Team or Enterprise plan, an Owner controls these
  settings in **Organization settings** > **Plugins & skills**.
- **ChatGPT:** a ChatGPT workspace where you can upload plugins. We have run
  the plugin only in a ChatGPT Enterprise workspace.
- **To build the upload files:** a copy of this repo and Python 3. The build
  scripts use only the Python standard library.

The skill needs Python 3.9 or newer and Pillow 8.2 or newer in the assistant's
sandbox. The claude.ai and ChatGPT sandboxes had both when we last checked, in
November 2026. If Pillow is missing, the skill says so in plain words.

## Install on Claude

1. Clone this repo.
2. From the root of the repo, run `python3 skills/ad-builder/claude/build_zip.py`.
3. Find the zip at `out/ad-builder.zip`.
4. In claude.ai, open **Customize** > **Skills**.
5. Click **+** > **Create skill** > **Upload a skill**.
6. Select `out/ad-builder.zip`.
7. Make sure that the skill is on.

To update the skill later, open it, click **Replace**, and upload the new zip.

## Install on ChatGPT

1. Clone this repo.
2. From the root of the repo, run `python3 skills/ad-builder/chatgpt/build_plugin.py`.
3. Find the zip at `out/banner-ad-builder-<version>.zip`.
4. In ChatGPT, open **Customize** > **Plugins**.
5. Upload the zip as a new plugin.
6. Make sure that the plugin page shows the name **Ad Builder**.

Each platform needs its own zip. claude.ai refuses the ChatGPT zip.

ChatGPT keeps the internal plugin name from the first upload, and it refuses a
new version with a different name. Before your first upload, you can set your
own name in `PLUGIN_NAME` in `skills/ad-builder/chatgpt/build_plugin.py`. After
the first upload, do not change it. Users see only the display name, **Ad
Builder**.

## Try it

1. Open a new chat.
2. Upload a logo (PNG, JPG, or SVG).
3. Type: "Use Ad Builder to make display ads for <advertiser> about <offer>."
4. Answer the assistant's questions, and approve the copy.
5. Download the zip.
6. Check each ad before you send it to a client.

To change text in a finished ad, upload the ad and type, for example: "Change
the dates in this ad to December 5, 12, and 19."

## Use it for your own publication

The skill uses our name and our ad specification. Before you give it to your
team, change these files:

- **Our name.** Search `skills/ad-builder/` for "Banner", and replace "The
  Baltimore Banner" and "The Banner" with your name. The name is in the
  instructions (`SKILL.md`, `reference/edit-text.md`,
  `reference/request-format.md`) and in messages that sellers see
  (`scripts/build_ads.py`, `scripts/edit_ad_text.py`). The font license value
  `banner` ("we hold a license for this font") is a code, not a display name.
  If you rename it, change it in the scripts, the reference files, and the
  tests together.
- `skills/ad-builder/reference/sizes.json`: the ad sizes, the byte limit, and
  the layout of each size. The script reads all of its sizes and limits from
  this file.
- `skills/ad-builder/chatgpt/build_plugin.py`: the plugin name, description,
  developer name, and brand color that ChatGPT shows. If you change
  `PLUGIN_NAME`, also change the expected name in
  `tests/test_chatgpt_package.py`.
- `skills/ad-builder/chatgpt/assets/`: the plugin icons.

Then run the tests (see "Run the tests" below). Some tests check our sizes and
our wording, so update them to match your changes.

The skill can also search articles in SharePoint through the Microsoft 365
connector, to help write copy. This is optional. Without the connector, the
skill writes copy from what the seller and the advertiser's website give it.

## Known limits

- The ads are static images. Animated and HTML5 ads are not in scope.
- Logos must be PNG, JPG, or SVG. PDF and Illustrator files do not work. The
  script refuses some SVG features, such as text stored as letters, gradients,
  masks, filters, and embedded pictures, and it says which one.
- The sandbox usually cannot download from an advertiser's website. The
  assistant then gives the seller the address of the image, and the seller
  saves the image and uploads it.
- Text edits work only on PNG ads with plain text on a plain background. Very
  small text (5 to 7 pixels high) cannot be edited. A character that the ad
  does not contain comes from a bundled font, and it can look slightly
  different.
- The seller approves every result. The checks catch many mistakes, but not
  all of them.

The [Ad Builder README](skills/ad-builder/README.md#known-limits) has the full
list.

## Repo layout

```
skills/
  <skill-name>/
    SKILL.md        shared instructions: the conversation, the inputs, the review rules
    reference/      shared specs and rules that the instructions point to
    scripts/        shared Python code, run in the assistant's sandbox
    assets/         shared files that the scripts need, such as fonts
    claude/         packaging for claude.ai
    chatgpt/        packaging as a ChatGPT plugin
tests/              tests for the shared scripts
prototypes/         design evidence; not part of any skill
```

Everything that decides what a skill does is shared by both platforms. The
`claude/` and `chatgpt/` folders hold only packaging, so the two versions
cannot drift apart. Both build scripts are reproducible: the same files give
the same zip, byte for byte.

## Run the tests

The tests need Python 3 with Pillow and pytest. From the root of the repo, run:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest tests
```

## Contributing

Issues and pull requests are welcome. We plan our work internally, so we may
be slow to answer. `AGENTS.md` and `CLAUDE.md` are instructions for the AI
coding agents that we use on this repo. They mention internal tools that you
do not need.

## License

The code and documentation are under the [Apache License 2.0](LICENSE).
[NOTICE](NOTICE) lists two exceptions:

- The bundled fonts in `skills/ad-builder/assets/fonts/` are under the SIL Open
  Font License 1.1. Each license file is next to its font.
- The Santa's Streetcar ad images in `tests/fixtures/` and `prototypes/` belong
  to the Baltimore Streetcar Museum. They are test fixtures only, and they are
  not licensed for any other use.

The license does not cover The Baltimore Banner's name or logo.
