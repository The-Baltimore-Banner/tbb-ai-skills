# Prototype: edit text in an existing ad (BBA1-5054)

This folder is evidence for the BBA1-5054 decision. It is not part of the skill,
and the plugin packages do not include it. BBA1-5055 builds the real feature.

**Not licensed.** The two PNG files in this folder are made from the Baltimore
Streetcar Museum's ads in `tests/fixtures/ad-edits/santas-streetcar-2025/`.
Like those ads, they are not covered by the Apache License 2.0 or by any other
license, and no rights in them are granted. See [`/NOTICE`](../../NOTICE).
The script `prototype_970_december.py` is under the Apache License.

## Files

- `prototype_970_december.py` makes the December edit on the 970x250 fixture.
  Run it from the repo root:

  ```
  python prototypes/edit-ad-text/prototype_970_december.py OUT_DIR Copse-Regular.ttf
  ```

  Copse is an SIL OFL font from Google Fonts. It draws only the "5", which is
  not in the ad. The script needs Pillow and numpy.
- `970x250-december-approved.png` is the output that the operator approved on
  2026-11-19. A rerun with Pillow 13.0.0 gives a byte-identical file.
- `970x250-december-before-after-5x.png` is the date area at 5x: before on the
  left, after on the right.

## What it does

1. It measures the coverage of the text color over the background color for
   each pixel. The background is solid (9, 61, 63) and the text is white.
2. It splits each labeled line of the ad into glyphs, at empty columns. It
   splits touching glyphs at the weakest column.
3. It rebuilds each changed word from glyphs of the same ad, with the spacing
   of that line. Punctuation and words that do not change stay in place.
4. It turns the ad's "6" by 180 degrees to make a "9". It draws the "5" with
   Copse, at the height of the ad's digits.
5. It checks that no pixel outside the edited boxes changed (result: 0).

## Findings

- The date text is "6, 13, 20." and "7, 14, 21.": commas, then a period.
- 23 open-license slab fonts were fitted to the original lines. None matched
  (mean coverage error about 0.09 or more). Glyph reuse is the main method for
  this ad, and a font is only a fallback.
- The digits in "10 AM" are slightly shorter than the capitals, because the
  font draws them that way.
