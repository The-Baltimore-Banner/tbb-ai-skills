# Ad Builder

Status: planned. Nothing is built yet.

Ad Builder lets a seller name an advertiser and a message, and get back a
downloadable set of display ads in our standard sizes.

Jira: Story BBA1-4629, under the AI Tooling for Sales epic (BBA1-4428).

- Claude version: BBA1-4630
- ChatGPT Enterprise version: BBA1-4631

## Inputs

- **Advertiser logo:** the seller uploads it, it is picked up from a known
  location, or the skill finds it on its own (for example, from the advertiser's
  website).
- **Ad copy:** the seller supplies it, the client supplies it, or the skill
  drafts it.
- **Article context:** an indexed set of articles in SharePoint.

## Output

One image per size, downloadable as a set. Each file must be **50 KB or
smaller**.

| Size | Name |
|---|---|
| 728x90 | Leaderboard |
| 300x250 | Medium rectangle |
| 300x600 | Half page |
| 320x50 | Mobile banner |
| 975x250 | Newsletter |

## The hard part

The five sizes have very different shapes, from a thin 320x50 strip to a tall
300x600 panel. So one design cannot just be scaled. Each size has to be laid out
again: what fits, what gets dropped, and how the logo, copy, and call to action
are arranged. It still has to look good and stay under 50 KB.
