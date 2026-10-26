# Ad Builder request format

`scripts/build_ads.py` reads one JSON file in this format. The script rejects
fields that are not listed here.

```json
{
  "advertiser": "Chesapeake Plumbing",
  "logo": {
    "path": "/path/to/the/uploaded/logo.png",
    "source": "supplied",
    "detail": "uploaded by the seller in this chat"
  },
  "photo": {
    "path": "/path/to/the/uploaded/storefront.jpg",
    "source": "supplied",
    "detail": "uploaded by the seller in this chat",
    "focus": "center"
  },
  "copy": {
    "headline":       {"text": "Fast, friendly plumbing help across Baltimore", "source": "drafted"},
    "short_headline": {"text": "Need a plumber today?", "source": "drafted"},
    "body":           {"text": "Repairs, installs and 24/7 emergency service.", "source": "supplied", "detail": "from the client's brief"},
    "cta":            {"text": "Call now", "source": "drafted"}
  },
  "colors": {
    "background": "#FFFFFF",
    "accent": "#C8102E",
    "source": "supplied",
    "detail": "brand colors the seller gave"
  }
}
```

## Fields

| Field | Required | What it is |
|---|---|---|
| `advertiser` | yes | The advertiser's name. When there is no logo, the ads show this name in its place. |
| `logo` | no | The logo file. Use `null` when there is no file. |
| `logo.path` | yes, with `logo` | The path to the file in the workspace. PNG, JPG, WebP, GIF (still), BMP, and TIFF work. SVG, PDF, and EPS do not. |
| `photo` | no | One photo, for example a product, a storefront, or an event. Omit it or use `null` when there is no photo. |
| `photo.path` | yes, with `photo` | The path to the file in the workspace. The same file types work as for the logo. |
| `photo.source` | yes, with `photo` | Always `supplied`. The script accepts only a photo that the seller uploads. |
| `photo.focus` | no | The part of the photo to keep when the script crops it: `center` (the default), `left`, `right`, `top`, `bottom`, `top-left`, `top-right`, `bottom-left`, or `bottom-right`. |
| `copy.headline` | yes | The main message. |
| `copy.short_headline` | no | A shorter headline for the small sizes. `sizes.json` says which sizes use it. |
| `copy.body` | no | One or two supporting sentences. The small sizes drop it. |
| `copy.cta` | yes | The call to action on the button, for example "Call now". |
| `colors` | no | When it is absent, the background is white and the accent color comes from the logo. |
| `colors.background` | no | Hex color. The default is white. |
| `colors.accent` | yes, with `colors` | Hex color for the button and the accent bar. |

The script picks the text colors itself, so that the text always has enough
contrast. Nobody sets the text colors.

## The photo

The photo fills its own area of the ad. Text never goes on top of it. The script
crops the photo to the shape of the area and does not stretch it. `focus` sets
which part of the photo stays in view.

`photo_layout` in `sizes.json` sets which sizes show the photo, and where:

- The large sizes (300x600 and 975x250) show a large photo.
- The 300x250 shows a smaller photo across the top, and drops the body copy.
- The 728x90 shows a small photo. If the logo, the headline, or the button does
  not fit beside it, this size is made without the photo.
- The 320x50 never shows a photo.

The script output tells you, for each size, whether the photo is in the ad
(`"photo"`: `shown`, `no room`, or `tight`).

## Where each input came from

Every copy item, the logo, the photo, and the colors carry a `source`:

| `source` | Meaning | `detail` |
|---|---|---|
| `supplied` | The seller or the client gave it. | Optional: who gave it, for example "from the client's brief". |
| `found` | The assistant found it, for example on the advertiser's website. | Required: where, for example the web address. |
| `drafted` | The assistant wrote it. | Optional: what it was based on, for example the title of an article. |

`logo` and `colors` accept only `supplied` and `found`. `photo` accepts only
`supplied`.

## Length

`sizes.json` gives an approximate character budget for each text field in each
size (`budget`). When there is a photo, use the `budget` inside `photo_layout`
for each size that has one. These numbers are a guide for drafting. The real test is
whether the text fits, and the script makes that test. When the text does not
fit, the script names the size and the field, and gives a target length.
