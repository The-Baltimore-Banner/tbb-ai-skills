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
  "font": {"style": "serif"},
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
| `logo.path` | yes, with `logo` | The path to the file in the workspace. PNG, JPG, WebP, GIF (still), BMP, and TIFF work. AVIF works when the workspace's Pillow can read it; if it cannot, the script says so by name. SVG and SVGZ work for the logo (see "An SVG logo"). PDF and EPS do not work. |
| `logo.url` | yes, when `logo.source` is `found` | The web address of the image file that the assistant got, for example `https://www.example.com/images/logo.png`. It must start with `http://` or `https://`. It goes into the provenance and the manifest. It is optional for a `supplied` logo. |
| `logo.rights` | yes, when `logo.source` is `found` | The right to use the image, which the assistant sets: `advertiser_approved` (the advertiser approved its use; the seller gets this approval before asking for ads), or `advertiser_site` (it is from a website that the advertiser runs). The assistant sets `advertiser_approved`. It goes into the provenance. |
| `photo` | no | One photo, for example a product, a storefront, or an event. Omit it or use `null` when there is no photo. |
| `photo.path` | yes, with `photo` | The path to the file in the workspace. The same file types work as for the logo, except SVG. |
| `photo.source` | yes, with `photo` | `supplied` (the seller uploaded it) or `found` (the assistant got it from the advertiser's own website). The script does not accept a photo made by AI. |
| `photo.url` | yes, when `photo.source` is `found` | The web address of the image file. It goes into the provenance and the manifest. It is optional for a `supplied` photo. |
| `photo.rights` | yes, when `photo.source` is `found` | As for `logo.rights`. |
| `photo.focus` | no | The part of the photo to keep when the script crops it: `center` (the default), `left`, `right`, `top`, `bottom`, `top-left`, `top-right`, `bottom-left`, or `bottom-right`. |
| `font` | no | A built-in style or an uploaded font. Omit it or use `null` for the default, Liberation Sans. See "The font". |
| `copy.headline` | yes | The main message. |
| `copy.short_headline` | no | A shorter headline for the small sizes. `sizes.json` says which sizes use it. |
| `copy.body` | no | One or two supporting sentences. The small sizes drop it. |
| `copy.cta` | yes | The call to action on the button, for example "Call now". |
| `colors` | no | When it is absent, the background is white and the accent color comes from the logo. |
| `colors.background` | no | Hex color. The default is white. |
| `colors.accent` | yes, with `colors` | Hex color for the button and the accent bar. |

A logo or a photo that the assistant got from the advertiser's own website:

```json
"logo": {
  "path": "/path/to/the/saved/logo.png",
  "source": "found",
  "url": "https://www.example.com/images/logo.png",
  "rights": "advertiser_approved"
}
```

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

## An SVG logo

The script draws an SVG logo itself, 1200 pixels on its longer side, and then
uses it as it uses a PNG logo. It needs no other software. The output
`provenance.logo` and the manifest record `"format": "SVG"` and the drawn size
(`rasterized_pixels`).

The script draws paths, rectangles, circles, ellipses, lines, polylines, and
polygons, with solid fills and strokes, opacity, transforms, `<style>` rules
that use one class, id, or element name, and clip paths made of shapes.

The script refuses an SVG, with a message that names the reason, when it has
any of these:

- text stored as letters, not as shapes (the font can be missing)
- a color gradient, a pattern, a filter, a mask, dashed lines, or line markers
- an embedded picture, a reused shape (`use`), or a link to another file
- XML entities other than plain text, for safety
- too many parts, too much detail, or no size

The script never fetches anything that an SVG points to. An SVG photo is
refused, because an SVG is a drawing, not a photo.

## The font

Use one of two forms.

A built-in style:

```json
"font": {"style": "condensed"}
```

| `style` | Font |
|---|---|
| `sans` | Liberation Sans (the default) |
| `serif` | Source Serif 4 |
| `slab` | Zilla Slab |
| `condensed` | Oswald |

An uploaded font:

```json
"font": {
  "paths": ["/path/to/Brand-Regular.ttf", "/path/to/Brand-Bold.ttf"],
  "source": "supplied",
  "license": "client",
  "detail": "from the client's brand kit"
}
```

| Field | Required | What it is |
|---|---|---|
| `path` or `paths` | yes | One file (`path`) or a list of up to 20 files (`paths`). Each file is a TTF, an OTF, or a zip of them. Not both fields. |
| `source` | yes | Always `supplied`. The script accepts only a font file that the seller uploads. |
| `license` | yes | The seller's answer to the license question: `client` (the client supplied the font) or `banner` (The Banner holds a license for it). |
| `detail` | no | Where the font came from, for example "from the client's brand kit". |

The script picks the faces itself:

- It skips italic faces, and files in a zip that are not TTF or OTF.
- If the files hold more than one family, it prefers a family with a normal
  width, then one with both a regular and a bold face, then the shortest name
  (so "Roboto" before "Roboto Condensed"), then the most faces.
- Regular is the face nearest the normal weight (400). Bold is the face nearest
  the bold weight (700). If there is no bold face, all the text uses the regular
  face, and the output has a warning.

The script refuses WOFF and WOFF2 files, TTC collections, damaged files, a zip
with no usable font, and a font that cannot draw a character in the copy. Each
refusal is a plain-words message, and no ads are made.

The manifest records the font family, the files the script used, and their
SHA-256. The output `provenance.font` names the font and, for an uploaded font,
the license answer. The script never copies the font file into the output.

## Where each input came from

Every copy item, the logo, the photo, and the colors carry a `source`:

| `source` | Meaning | `detail` |
|---|---|---|
| `supplied` | The seller or the client gave it. | Optional: who gave it, for example "from the client's brief". |
| `found` | The assistant found it, for example on the advertiser's website. | Required for copy and colors: where, for example the web address. For a found logo or photo, `url` and `rights` are required and `detail` is optional. |
| `drafted` | The assistant wrote it. | Optional: what it was based on, for example the title of an article. |

`logo`, `photo`, and `colors` accept only `supplied` and `found`. An uploaded
`font` accepts only `supplied`.

## Length

`sizes.json` gives an approximate character budget for each text field in each
size (`budget`). When there is a photo, use the `budget` inside `photo_layout`
for each size that has one. These numbers are a guide for drafting, and they fit every built-in font style.
The real test is
whether the text fits, and the script makes that test. When the text does not
fit, the script names the size and the field, and gives a target length.
