# Change text in a finished ad

Use these steps when the seller gives you a finished ad and asks you to change
text in it, for example a date, a time, or a price. The script
`scripts/edit_ad_text.py` makes the change. It copies letters from the same ad,
so the new text looks like the old text. It proves that no other pixel of the
ad changed.

Do not change the ad in any other way. Do not use your own code, an image
generator, or an image editor. Do not crop, resize, or convert the ad.

## 1. Check the request

1. Get the ad file from the seller, and the exact old and new text.
2. Get the name of the person who asked for the change, for example "the
   seller, for the client". You write it in `requested_by`.
3. Check the file type:
   - The script edits a PNG of a digital ad.
   - It refuses a JPEG, a photo, or a scan. If the seller has only one of those,
     tell them why, and ask for a PNG or for the ad's source file.
4. If the seller has the ad's source file (Canva, Photoshop, or Illustrator),
   tell them once that a change in the source file is the best result.
   Continue if they still want this edit.

## 2. Find the lines of text

Run the `lines` command. Give a region around the text that changes, as
`X0,Y0,X1,Y1` in pixels. Leave out photos and other objects. If two blocks of
text are side by side, run the command once for each block.

```
python <skill folder>/scripts/edit_ad_text.py lines <ad file> --region X0,Y0,X1,Y1 --out <work folder>
```

The command prints a box for each line, and writes `<ad>-lines-preview.png`
with a number on each box. Look at the preview, and read the text of each
numbered line.

## 3. Write the edits file

Write a JSON file in your work folder:

```json
{
  "requested_by": "The seller, for the client",
  "lines": [
    {"box": [205, 113, 327, 126], "text": "NOON-7 PM", "new": "10 AM-7 PM"},
    {"box": [214, 137, 318, 150], "text": "SAT. DEC"},
    {"box": [233, 162, 299, 175], "text": "6, 13, 20.", "new": "5, 12, 19."}
  ]
}
```

- `box`: copy it exactly from the `lines` output. Do not measure a box yourself.
- `text`: the text of the line exactly as the ad shows it, with each comma,
  period, and space. Look closely: a comma and a period look alike in small
  text. A wrong `text` gives wrong letters.
- `new`: the new text. Leave it out for a line that does not change.
- Also list the lines next to the changed lines that do not change. The script
  copies letters from them.

## 4. Show the seller the plan

Show the seller the lines preview. Tell them which lines change and to what.
Get a yes before you continue.

## 5. Make the edit

```
python <skill folder>/scripts/edit_ad_text.py apply <ad file> <edits file> --out <output folder>
```

For the output folder, use the folder that your environment makes downloadable.
The script writes three files:

- `<ad>-edited.png`: the edited ad.
- `<ad>-before-after.png`: the ad before and after, and the changed area enlarged.
- `<ad>-edit-manifest.json`: the record of the change.

### If the script reports a problem

The script prints `"ok": false` and a `problem` message. It delivered nothing.

| The message says | Do this |
|---|---|
| "I cannot tell whether lines ... use the same font" | Show the seller the preview, and ask the question. Same font: give both lines the same `"style"` label, for example `"style": "A"`. Not the same, or not sure: give them different labels. Then run again. |
| "When I read the new text back ... not where I put it" | Add `"letter_spacing": 1` to that line, and run again. If it still fails, try 2. Then stop, and tell the seller. |
| "The background around it is not plain", or "not plain text on a plain background" | Check that the region left out photos and objects. If the text sits on a photo or a pattern, the script cannot change it. Tell the seller to ask for the source file. |
| "looks more like the ..." | Check the `text` of each line against the preview again, especially commas and periods. If the text is right, the letters are too small to change safely. Tell the seller. |
| "found N separate shapes, but the text has N words" | Check the `text`. If it is right, the letters run together. Tell the seller that this size cannot be changed. |
| "is wider than the old text, and it would cover something" | Offer shorter text, for example "10 AM" in place of "10:00 AM". |
| "The ad is a JPEG" | Ask for a PNG of the ad, or for its source file. |

Do not work around a problem. Do not edit the script, and do not change the ad
in another way.

## 6. Get the seller's approval

Show the seller `<ad>-before-after.png`. Ask them to look at the enlarged part,
and to check each changed character. Say the new text in words, for example
"Saturday December 5, 12, and 19, 10 AM to 7 PM".

Tell the seller:

- Which characters the script drew with a substitute font. These glyphs have
  `"method": "font"` in `glyphs` in the manifest. The ad did not have them. They
  can look a little different from the ad's own letters.
- Each item in `warnings`, in plain words. For example, the edited ad can be
  over the 50,000-byte limit. The script keeps the file lossless, so that no
  other pixel changes. Ask the seller whether the publisher accepts that size.

## 7. Change the result on the seller's feedback

If the seller wants a change, change a setting in the edits file, and run again.
Each line can have these settings:

| The seller says | Setting | Range |
|---|---|---|
| "The letters are too close" or "too far apart" | `letter_spacing` | -3 to 6 (pixels) |
| "The words are too close" or "too far apart" | `word_spacing` | -6 to 12 |
| "Move it left" or "right" | `nudge_x` | -20 to 20 (+ is right) |
| "Move it up" or "down" | `nudge_y` | -3 to 3 (+ is down) |
| "Line it up on the left" or "on the right" | `align` | `left`, `center`, `right` |
| "That 6 looks wrong, use the one from line 3" | `use` | for example `{"6": 3}` |

For all lines, `substitute_font` sets the font for characters that the ad does
not have, for example `"Copse-Regular.ttf"`. Use the name of a font file in
`assets/fonts/`. By default the script picks the bundled font that best matches
the ad's own letters.

The seller can upload the client's font. Ask: "Did the client supply this font,
or does The Banner hold a license for it?" Then add `--font <file>
--font-license client` (or `banner`) to the `apply` command.

## 8. Hand over

Give the seller the edited ad and the before-and-after image. Say:

- which lines changed, and who asked for the change (`requested_by`);
- which characters the script drew with a substitute font or by turning a glyph;
- that no other part of the ad changed (`pixels_changed_outside_boxes` is 0).

Remind the seller to check the ad again before they send it to the client.
