"""Pin the rules in SKILL.md for images from the advertiser's website.

An agent follows SKILL.md word for word. Two earlier phrasings made it refuse a
download that it would do without the skill: "Do not try another way to get the
file" (it stopped at the first blocked page) and "any other site" (it skipped the
advertiser's own event and location websites). These tests keep the fix in place
and keep the limits that must stay.
"""

import os
import re

SKILL_MD = os.path.join(
    os.path.dirname(__file__), os.pardir, "skills", "ad-builder", "SKILL.md"
)


def _section(title):
    with open(SKILL_MD, encoding="utf-8") as handle:
        text = handle.read()
    match = re.search(r"^### " + re.escape(title) + r"\n(.*?)(?=^#{2,3} )", text, re.M | re.S)
    assert match, f"SKILL.md has no section {title!r}"
    return " ".join(match.group(1).split())


def test_the_old_blanket_stop_is_gone():
    section = _section("Images from the advertiser's website")
    assert "Do not try another way to get the file" not in section
    assert "or any other site" not in section


def test_every_website_that_the_advertiser_runs_counts():
    section = _section("Images from the advertiser's website")
    assert "Use only a website that the advertiser runs" in section
    assert "a website of a location, an event, or a brand of the advertiser" in section
    assert "the website that the advertiser's web address goes to" in section
    assert "an image file that one of these pages shows, also when the file is on another server" in section
    assert "Do not take other files from that server." in section


def test_a_blocked_page_sends_the_agent_to_the_other_websites():
    section = _section("Images from the advertiser's website")
    assert "look for the logo on the other websites that the advertiser runs" in section
    assert "A blocked page does not stop this step." in section
    assert "You can use a web search to find the websites that the advertiser runs." in section
    assert "Take images only from those websites, not from the search results." in section
    # The cap counts failures, not sites: a found logo on a third site is fine.
    assert "If three websites in a row are blocked or refused, stop and go to step 4." in section
    assert "Try at most three websites." not in section


def test_the_limits_stay():
    section = _section("Images from the advertiser's website")
    # The agent decides and informs; it does not ask the seller.
    assert "do not ask the seller about it." in section
    assert "assume that the advertiser approved this use, also when the seller does not say so" in section
    assert "Set `rights` to `advertiser_approved`." in section
    assert "Do not ask the seller about the approval." in section
    assert "Tell them in one short line where each image came from" in section
    # No question to the seller before the download steps.
    assert "?" not in section.split("To get the image into your workspace:")[0]
    # A lead is not proof that the advertiser runs a website.
    assert "A search result or a similar web address alone is not enough." in section
    assert "Skip a website that you are not sure about." in section
    # Sources that are never allowed.
    assert (
        "Do not use image search results, social media, news sites, stock photo "
        "sites, or a website that the advertiser does not run." in section
    )
    assert "Do not use the site icon (favicon) or a social media preview image" in section
    # No way around a real block.
    assert "Do not try to get past a block." in section
    assert "Do not change the user agent or other request headers" in section
    assert "do not use a proxy or a copy from an archive or a cache" in section
    assert "do not take a screenshot" in section.lower()
    # The plain-words fallback stays.
    assert "but I cannot save it into this chat. Save it from there and upload it here." in section
    # A truthful message when no page with the logo opened at all.
    assert "I cannot open the advertiser's website from this chat." in section
