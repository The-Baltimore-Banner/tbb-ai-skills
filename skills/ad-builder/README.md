# Ad Builder

Status: version 1.4.0 (BBA1-4923 and BBA1-4932: images from the advertiser's
website, SVG logos) is published on ChatGPT and on claude.ai (2026-11-18). Both
run the same skill files, from `c33953e`. ChatGPT gets them in a plugin, which
`chatgpt/build_plugin.py` builds. Version 1.5.0 (BBA1-5055: change text in a
finished ad) and 1.5.1 (the assistant gets images from all the websites that
the advertiser runs, and does not stop at a blocked page) are waiting to be
published.

Ad Builder lets a seller name an advertiser and a message, and get back a
downloadable set of display ads in our standard sizes.

Jira: Story BBA1-4629, under the AI Tooling for Sales epic (BBA1-4428).

- Claude version: BBA1-4630
- ChatGPT Enterprise version: BBA1-4631
- Font choice (built-in styles and uploaded fonts): BBA1-4637
- Optional seller-uploaded photo: BBA1-4638
- Logo border when the logo background differs from the ad: BBA1-4713
- Logo and photo from the advertiser's website: BBA1-4923
- Change text in a finished ad: BBA1-5054 (decision), BBA1-5055 (build)

## Inputs

- **Advertiser logo:** the seller uploads it, or the assistant gets it from the
  advertiser's own website (see "Images from the advertiser's website"). With
  no logo, the ads show the advertiser's name in its place. If the logo sits on a solid color that is
  different from the ad background, for example a white mark on a black square,
  the ads show the logo with a border of that color. The script does not remove
  or change a logo's background.
- **Photo (optional):** the seller uploads it, or the assistant gets it from the
  advertiser's own website.
- **Ad copy:** the seller supplies it, the client supplies it, or the skill
  drafts it. The seller approves drafted copy before the skill builds the ads.
- **Article context:** an indexed set of articles in SharePoint, through the
  Microsoft 365 connector, when it is set up.

## Images from the advertiser's website

Decision (BBA1-4923): the assistant may use a logo and a photo from the
advertiser's own website, when the seller confirms that the image is from that
website or that the advertiser approved its use. Decided by the operator,
Peter Rasmussen, on 2026-11-12, after a request from sales on 2026-11-11.

- The assistant uses only websites that the advertiser runs: its main
  website, the websites of its locations, events, and brands, the website that
  its web address goes to (for example a hotel's page on the website of its
  parent company), and an image file that one of those pages shows, also on
  another server. A search result or a similar web address alone does not
  show that the advertiser runs a site; when the assistant is not sure, it asks
  the seller. It does not use image search results, social media, news sites,
  stock photo sites, or other sites.
- When a page is blocked, the assistant looks for the logo on the advertiser's
  other websites. It stops after three blocked websites in a row. It does not try to get past a block, for example with a
  changed user agent, a proxy, an archive copy, or a screenshot. (1.5.1: an
  earlier text made the assistant stop at the first blocked page, and read
  "own website" so narrowly that it skipped the advertiser's event and location
  websites.)
- The request records the web address of each image (`url`) and the right to
  use it (`rights`). Since 1.5.1 the assistant assumes that the seller got the
  advertiser's approval before asking for ads. It sets `rights` to
  `advertiser_approved`, does not ask the seller, and tells the seller in one
  short line where each image came from. The operator decided this on
  2026-12-17. The script refuses a found image without them. Both go
  into `provenance` in the output and into `manifest.json`.
- The script never makes or edits an image. The assistant gives it the file as
  the website serves it.
- Whether the assistant can save a website image into its workspace depends on
  the platform and the workspace settings. See "Where it has run". When it
  cannot, the skill tells the seller to save the image and upload it.

## Changing text in an existing ad

Since 1.5.0 (BBA1-5055), Ad Builder changes text, such as dates and times, in a
finished ad that a seller supplies. `scripts/edit_ad_text.py` does it, and
`reference/edit-text.md` has the steps for the assistant.

Decisions (BBA1-5054 and BBA1-5055), by the operator, Peter Rasmussen, on
2026-11-19, after a request from sales on 2026-11-17:

- It is part of Ad Builder, not a separate plugin. A routing rule at the top of
  `SKILL.md` chooses between making new ads and editing an ad.
- The method is deterministic, and it copies letters from the same ad. A
  character that the ad does not have comes from a turned glyph (6 and 9) or
  from the bundled font that best re-draws the ad's own letters. Copse was
  added for this; it is not an ad style.
- The edited ad stays a lossless PNG, so that the pixel proof holds for the
  delivered file. The script reports the byte size and warns when the file is
  over the limit. It does not compress the file to the limit.
- Only PNG files are edited. JPEG files, photos, and scans are refused: their
  text is not plain text on a plain background. 16-bit PNG files are refused.
- The seller's feedback goes into named settings in the edits file, not into
  the code (the operator's proposal, BBA1-5055 comment 68818).

### How it works

1. `lines` finds the lines of text in a region and numbers them in a preview.
   The assistant reads the text of each line and writes the edits file.
2. Each line is checked: plain background around it, and only the background
   color and one text color inside it. Lines whose faint edges touch are
   changed together.
3. Each line is cut into characters. The widest gaps are the word gaps; inside
   a word, the cuts best fit the expected character widths.
4. Glyph heights give size classes (capitals, small capitals, digits). Lines
   that share a character of the same size and shape are one style group. A
   glyph is taken only from its own style group. When the script cannot tell
   whether two lines share a font, it asks; the answer is a `style` label.
5. Self-check: a glyph that looks clearly more like another character than like
   its own copies stops the edit.
6. Changed words are rebuilt with the line's own spacing. Unchanged words stay.
7. The PNG is saved under a temporary name and read back from disk. The script
   proves that no pixel outside the changed boxes differs and that the size is
   the same. The mode is the same too, except for a palette or grayscale PNG,
   which comes back as RGBA, with a warning. The read-back cuts the new text
   again: each glyph must be where it was put and have the shape that was
   placed. It does not prove that the labels in the edits file are right; the
   seller's zoomed approval checks that. Only then do the edited ad, the
   before-and-after image, and the manifest appear in the output folder. A
   refusal leaves no file, and removes the files of an earlier run for that ad.

### Defaults, and what they were tested on

The defaults were set on the five Santa's Streetcar 2025 ads (one campaign, one
font, one background). They are not general truths.

| Setting | Value | Why |
|---|---|---|
| `BACKGROUND_TOLERANCE` | 20 | The 320x50 ad was resized with sharpening: its background varies by up to 14, and a dark halo is up to 19 from the background. |
| `INK_THRESHOLD` | 40 | A pixel this far from the background is ink. |
| `MIX_TOLERANCE`, `MIX_OUTLIER_SHARE` | 40, 3% | A line with more off-mix pixels holds a picture or a second color. |
| `EMPTY_COLUMN` | 0.06 | A column with less coverage is a gap between glyphs. |
| `MISLABEL_MARGIN` | 0.8 | At 10 to 12 pixels, D and E measure almost as close as two copies of D, so the self-check needs clear evidence. |
| Size classes | 1 pixel | Anti-aliasing makes the same glyph 1 pixel taller in one line than in another. |
| Cut weights in `align_word` | 0.6, 0.15, 1.5 | Chosen by hand. |
| `READ_BACK_TOLERANCE` | 0.2 | Letters and digits: correct placements measure at most 0.08 on the fixtures and 0.039 on the generated set; a different shape measures 0.2 or more. Punctuation gets only the position check. This was changed after a run of the generated set, where periods with 3 to 7 pixels of ink measured up to 0.33; so for this one check, the generated set is no longer held out. |

`tests/test_edit_ad_text_generated.py` is a test set that these defaults were
not tuned on: an ad drawn with each of the 9 bundled fonts, at 16 and 26 pixels,
light on dark and dark on light (36 ads). Result on 2026-11-19, before any change
to the defaults:

- 32 of 36 ads were made, each with 0 pixels changed outside its boxes.
- 2 asked the style question (Source Serif Bold at 26 pixels), as designed.
- 2 were refused by the self-check, wrongly (Source Serif at 26 pixels: a C
  measured too close to an O).
- 1,240 of 1,292 characters were cut within 1 pixel of their true place (96%).
- The missing "5" was drawn in the ad's own font in 32 of 32 ads. This
  overstates real use: in these ads the font is always one of the bundled
  fonts. In a real ad it usually is not.
- These ads are clean. Real ads are often resized and sharpened.

The operator's orange concert poster (a JPEG photo of a printed poster) was a
second held-out test. The script refuses it. A diagnostic run with the checks
relaxed showed that 6 of 14 characters would come from bundled fonts, with a
poor font match and flat ink.

### Results on the fixtures

`tests/fixtures/ad-edits/santas-streetcar-2025/` has the five ads, `SOURCE.md`,
and the December and November edits files.

| Size | December | November |
|---|---|---|
| 970x250 | made | made |
| 300x600 | made (`style` label; letter spacing +1 on the time line) | made (`style` label) |
| 728x90 | made | made |
| 300x250 | refused by the self-check (7-pixel digits) | refused by the self-check |
| 320x50 | refused: the letters run together | refused |

The operator approved the December and November outputs on 2026-11-19 ("the
outputs look good"). For 300x600, the operator's answer to the style question
was "probably the same font, but hard to tell".

`prototypes/edit-ad-text/` has the BBA1-5054 prototype that proved the method.

## Output

One image per size, plus a zip of all five. Each file must be **50 KB or
smaller**, which the script reads as 50,000 bytes. The sizes, the limit, and the
layouts are in [`reference/sizes.json`](reference/sizes.json).

| Size | Name |
|---|---|
| 728x90 | Leaderboard |
| 300x250 | Medium rectangle |
| 300x600 | Half page |
| 320x50 | Mobile banner |
| 975x250 | Newsletter |

## How it works

- [`SKILL.md`](SKILL.md) tells the assistant how to talk to the seller, collect
  the inputs, write and approve copy, run the script, and hand over the ads.
- [`scripts/build_ads.py`](scripts/build_ads.py) makes every ad. The assistant
  supplies only content, in the format of
  [`reference/request-format.md`](reference/request-format.md).
  - Each size has its own layout. The small sizes drop the body copy, and the
    mobile banner uses the short headline.
  - Text shrinks to fit, down to a minimum size. If it still does not fit, the
    script stops and names the size, the field, and a target length. It never
    cuts copy.
  - Text colors are chosen for contrast (at least 4.5:1).
  - Each image is saved with every PNG and JPEG setting in the spec. The script
    keeps the setting closest to the original that is at or under the limit,
    measured on disk.
  - The set is all or nothing. If one size fails, the script publishes no files.
  - `manifest.json` in each set records the inputs, where each one came from,
    and the encoder setting and byte count of each file.
- **SVG logos.** `build_ads.py` draws an SVG logo itself, with the Python
  standard library and Pillow, and then treats it as a PNG logo. Why its own
  renderer: the converters are not the same on each platform, and neither
  sandbox has a Python SVG converter. On 2026-11-18, the ChatGPT sandbox had
  Inkscape, ImageMagick, and librsvg. The claude.ai sandbox had ImageMagick
  `convert` and the librsvg and cairo libraries, but no Inkscape or
  rsvg-convert. A ctypes binding to librsvg, or `pip install cairosvg` on
  claude.ai (PyPI is on this organization's allowlist), would work only where
  that library or that allowlist entry exists, and either can change without
  notice. The built-in renderer needs no system program and no network, and
  both platforms get the same files and the same result. It draws the shapes
  that logos use, and it refuses, with a reason, the features that it does not
  draw.
  - The XML parser never sees a document type. The script removes it, and puts
    the value of each plain-text entity in place of its references, in text and
    in attribute values only, up to the 5 MB text limit. A value can hold only
    letters, digits, spaces, and URL characters. The script refuses any other
    declaration. So entity expansion and external entities cannot run.
  - The parser stops at the element that goes past 10,000 elements or past 64
    levels, before it builds that element.
  - The script does not follow any link in the file.
  - Checked on 2026-11-12 against cairosvg 2.9.1 on 13 test drawings and the
    Gaylord Hotels logo: the mean color difference was under 1 of 255.
  - An independent review (Azure GPT, 2026-11-18) found the entity-expansion,
    tree-size, and CDATA-substitution gaps in the first versions. They are fixed
    and tested.
- [`assets/fonts/`](assets/fonts/) holds one font per built-in style, each
  under the SIL Open Font License 1.1, with its license file next to it. The
  ads look the same in every sandbox, whatever fonts the sandbox has.

  | Style | Font | License file | Source |
  |---|---|---|---|
  | sans (default) | Liberation Sans | `OFL-LiberationSans.txt` | unchanged since v1 |
  | serif | Source Serif 4 | `OFL-SourceSerif4.txt` | adobe-fonts/source-serif `TTF/` at 80d3f88 |
  | slab | Zilla Slab | `OFL-ZillaSlab.txt` | google/fonts `ofl/zillaslab/` at e7db6ca |
  | condensed | Oswald | `OFL-Oswald.txt` | googlefonts/OswaldFont `fonts/ttf/` at 8979526 |

  The font files are unmodified. Source Serif has a Reserved Font Name, so a
  subset or other change would need a new name. Zilla Slab replaces Roboto Slab
  from the ticket's candidate list, because Roboto Slab is under the Apache
  License, not the OFL.

  A seller can also upload the client's font. It stays in the chat and never
  goes into this repo.
- [`claude/`](claude/) holds the claude.ai packaging: `build_zip.py` makes the
  upload zip, `PUBLISH.md` is the publish guide, and `sandbox_probe.py` reports
  what a claude.ai sandbox provides.
- [`chatgpt/`](chatgpt/) holds the ChatGPT packaging: `build_plugin.py` makes the
  plugin zip, with the same skill files as the claude.ai zip, and `PUBLISH.md`
  is the publish guide.

## Requirements

- Python 3.9 or newer.
- Pillow 8.2 or newer, with PNG and JPEG support. The script checks this and
  tells the seller in plain words if it is missing.
- No network access and no credentials.

## Where it has run

| Platform | Date | Result |
|---|---|---|
| Local (Python 3.11, Pillow 13.0.0) | 2026-10-20 | Tests pass. |
| Local (Python 3.9, Pillow 8.2.0, the oldest supported) | 2026-10-20 | Tests pass. |
| Local (Python 3.12.3, Pillow 12.1.1, the claude.ai sandbox versions) | 2026-10-20 | Tests pass. |
| claude.ai sandbox probe | 2026-10-20 | Python 3.12.3, Pillow 12.1.1, PNG/JPEG/WebP saving, FreeType. Skill folders under `/mnt/skills` are read-only; `/tmp` and `/mnt/user-data/outputs` are writable. Uploads land in `/mnt/user-data/uploads`. |
| claude.ai (v1) | 2026-10-21 | Published. The operator ran requests in claude.ai; a person checked the 975x250 newsletter ad by eye. No seller has made a real set yet. |
| claude.ai (1.3.0) | 2026-10-27 | Published from `d697f17`. A person made a set with the square logomark and checked that the logo keeps a margin of its background in all five sizes. No seller has made a real set yet. |
| ChatGPT sandbox probe | 2026-10-27 | Python 3.12.14, Pillow 12.3.0, PNG and JPEG saving, FreeType. The working folder is writable. There is no `/mnt`, and the network is blocked. A search of the usual folders did not find the skill files, but the script ran and loaded the bundled fonts. |
| ChatGPT (1.3.0) | by 2026-10-28 | Published. The skill files are the same as in the claude.ai 1.3.0 zip, byte for byte. A set in the serif font style was made on ChatGPT; which package made it is not recorded. The serif fonts are in 1.3.0. |
| Local (Python 3.12.3, Pillow 13.0.0) at 1.3.1 | 2026-10-29 | Tests pass (218). |
| Local (Python 3.9.25, Pillow 8.2.0) at 1.3.1 | 2026-10-29 | Tests pass (218). |
| ChatGPT (1.3.1) | 2026-11-04 | Published from `cddcb75` as a new plugin (see `chatgpt/PUBLISH.md`, step 2). The upload worked. Check set: to confirm. |
| claude.ai (1.3.1) | 2026-11-04 | Published from `cddcb75`; the 1.3.0 skill was replaced in place. The upload worked. |
| ChatGPT, org workspace, website download (BBA1-4923) | 2026-11-18 | In a chat with the plugin off, ChatGPT tried to download a Gaylord Hotels JPG and the Gaylord SVG logo into its workspace. Its download tool refused both: "HTTP 403 Forbidden — Calls to this URL are not allowed". No file was saved. The same files return HTTP 200 to a normal request from outside, so the block is in the ChatGPT workspace, not on the website. |
| ChatGPT sandbox probe (BBA1-4923) | 2026-11-18 | `sandbox_probe.py` in the org workspace: Python 3.12.14, Pillow 13.0.0, x86_64, `cpython-312-x86_64-linux-gnu`. PNG, JPEG, and WebP saving; Pillow reads WebP and AVIF. Present: Inkscape, ImageMagick, Ghostscript, `heif-convert`, librsvg, libcairo, libheif, libavif, reportlab, PyMuPDF. Missing: cairosvg, pillow_heif. `/tmp` is not writable; the working folder is. Every network request got HTTP 403 from the workspace, including pypi.org and example.com. |
| Local (Python 3.12.3, Pillow 13.0.0) at 1.4.0 | 2026-11-18 | Tests pass (294, with the Gaylord logo file). |
| claude.ai sandbox probe (BBA1-4923, BBA1-4932) | 2026-11-18 | Python 3.12.3, Pillow 13.0.0, x86_64, `cpython-312-x86_64-linux-gnu`. PNG, JPEG, and WebP saving; Pillow reads WebP and AVIF. Present: ImageMagick `convert`, librsvg, libcairo, libheif, libavif, reportlab. Missing: cairosvg, rsvg-convert, Inkscape, pillow_heif. `/tmp` is writable; uploads land in `/mnt/user-data/uploads`. Skill roots: `/mnt/skills/examples` and `/mnt/skills/public` (read-only), `/mnt/skills/plugins` (writable); no `/mnt/skills/user`. Network: pypi.org is reachable; example.com and gaylordhotels.com do not resolve (the organization's allowlist). |
| ChatGPT (1.4.0) | 2026-11-18 | Published to the plugin in use (stored name `ad-builder-chatgpt-test`). The operator reported that it works. See `chatgpt/PUBLISH.md`. |
| claude.ai (1.4.0) | 2026-11-18 | Published from `c33953e` with Replace. See `claude/PUBLISH.md`. |

## Known limits

- **The script never writes into the skill folder.** On 2026-10-20 the claude.ai
  skill folders were read-only. On 2026-11-18 the probe found
  `/mnt/skills/plugins` writable, and `/mnt/skills/public` and
  `/mnt/skills/examples` read-only. We cannot change that. `SKILL.md` puts the
  request in `/tmp` (or the working folder) and the ads in the downloadable
  outputs folder, so a writable skill folder does not matter.
- **The probe's network result is not general.** The probe reached PyPI because
  this organization's allowlist includes it. Other organizations may block it.
  The skill does not use the network.

- **On ChatGPT, the seller must upload a website image.** In the org workspace,
  the ChatGPT download tool and the sandbox network refuse every web address
  (probe of 2026-11-18). So the assistant finds the image on the advertiser's
  website and gives the seller its address, and the seller saves it and uploads
  it. The `rights` value and the `url` still apply. Nothing in the OpenAI
  documentation that we found names an admin setting that allows downloads
  into the sandbox. If an admin setting turns this on later, the skill already
  tells the assistant how to use a downloaded file.
- **On claude.ai, the seller must upload a website image too.** The claude.ai
  sandbox reaches only the domains on the organization's network allowlist. The
  probe of 2026-11-18 reached pypi.org, but example.com and gaylordhotels.com
  did not resolve. An Owner of the claude.ai organization controls the
  allowlist. Adding each advertiser's domain does not scale, and a broad
  allowlist is not worth the risk.
- **AVIF works only where Pillow reads it.** Both sandboxes (Pillow 13.0.0,
  probes of 2026-11-18) and the Pillow 12 wheels from PyPI read AVIF. Pillow 8.2 does not, and the
  script then names the format in its message.
- **ChatGPT does not show the plugin icon.** The web upload ignores the icon
  fields of the manifest, and shows "Developer" as the person who uploaded.
  `chatgpt/PUBLISH.md` lists which fields it reads.
- **PDF and Illustrator logos do not work.** The seller must send a PNG, a JPG,
  or an SVG.
- **Some SVG logos do not work.** The script draws an SVG logo with its own
  small renderer (BBA1-4932). It refuses an SVG that has text stored as letters,
  a gradient, a pattern, a filter, a mask, dashed lines, an embedded picture, or
  a reused shape, and it says which one. Then the seller sends a PNG or JPG. One
  outline that crosses itself is filled by the even-odd rule, and stroke corners
  are drawn rounded. Edges can be up to about 1/8 pixel bolder than in a browser.
- **SharePoint is optional.** It works only when an Owner has added the
  Microsoft 365 connector and a Microsoft admin has granted consent. Without it,
  the skill writes copy from what the seller and the advertiser's website give.
- **The ads are static images.** Animated ads and HTML5 ads are not in scope.
- **Text edits need plain text on a plain background, in a PNG.** The script
  refuses text on a photo, a gradient, or a pattern, and refuses JPEG files,
  photos, and scans (operator decision, 2026-11-19). Then a person changes the
  ad's source file.
- **Very small text cannot be edited.** At 5 to 7 pixels, letters run together
  or cannot be told apart. The 320x50 and 300x250 Santa's Streetcar ads are
  refused for this reason.
- **The self-check does not catch every wrong label.** It catches a clear
  mislabel, such as a C labeled E. It does not reliably catch two small digits
  in the wrong order (for example "41" for "14"): on these ads such a swap
  measures like a correct label. The seller's zoomed approval is the guard.
- **A missing character comes from a substitute font.** It can look heavier or
  lighter than the ad's own letters. The manifest names each one, and the
  assistant tells the seller.
- **No generative editing.** 1.5.0 does not take shapes from an image edited by
  an image generator. The ChatGPT probe (BBA1-5055 comment 68817) showed that
  this is possible on ChatGPT only, as a source of letter shapes.

## Open questions

- Is the limit 50,000 bytes or 51,200 bytes? The script uses 50,000 until
  someone confirms.
- What is the SharePoint article set, and where is it?
- Who reviews copy that the skill drafts, and logos that it finds, before they
  go to a client? Today the seller approves them in the chat.
- Who owns each platform version?
