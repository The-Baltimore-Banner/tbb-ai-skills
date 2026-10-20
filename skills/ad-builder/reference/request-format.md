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
| `copy.headline` | yes | The main message. |
| `copy.short_headline` | no | A shorter headline for the small sizes. `sizes.json` says which sizes use it. |
| `copy.body` | no | One or two supporting sentences. The small sizes drop it. |
| `copy.cta` | yes | The call to action on the button, for example "Call now". |
| `colors` | no | When it is absent, the background is white and the accent color comes from the logo. |
| `colors.background` | no | Hex color. The default is white. |
| `colors.accent` | yes, with `colors` | Hex color for the button and the accent bar. |

The script picks the text colors itself, so that the text always has enough
contrast. Nobody sets the text colors.

## Where each input came from

Every copy item, the logo, and the colors carry a `source`:

| `source` | Meaning | `detail` |
|---|---|---|
| `supplied` | The seller or the client gave it. | Optional: who gave it, for example "from the client's brief". |
| `found` | The assistant found it, for example on the advertiser's website. | Required: where, for example the web address. |
| `drafted` | The assistant wrote it. | Optional: what it was based on, for example the title of an article. |

`logo` and `colors` accept only `supplied` and `found`.

## Length

`sizes.json` gives an approximate character budget for each text field in each
size (`budget`). These numbers are a guide for drafting. The real test is
whether the text fits, and the script makes that test. When the text does not
fit, the script names the size and the field, and gives a target length.
