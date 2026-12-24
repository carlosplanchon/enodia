"""Tests for the documents."""

import re
from pathlib import Path

ROOT = Path(__file__).parents[1]
HOME = "https://github.com/carlosplanchon/enodia/blob/main/"


def sections(page):
    """What GitHub calls each heading of a page, for a link to end in."""
    text = re.sub(r"^```.*?^```$", "", page.read_text(encoding="utf-8"), flags=re.M | re.S)
    titles = re.findall(r"^#+ (.+)$", text, flags=re.M)
    return {re.sub(r"[^\w\- ]", "", title.lower()).replace(" ", "-") for title in titles}


def test_the_links_of_the_readme_lead_somewhere_from_wherever_it_is_read():
    # It is the page of the project on PyPI too, and from there a path in the
    # repository leads nowhere, which on GitHub does not show.
    links = re.findall(r"\]\(([^)\s]+)\)", (ROOT / "README.md").read_text(encoding="utf-8"))
    assert [link for link in links if not re.match(r"https?://|#", link)] == []
    here = [link.removeprefix(HOME) for link in links if link.startswith(HOME)]
    assert here
    for link in here + [f"README.md{link}" for link in links if link.startswith("#")]:
        path, _, section = link.partition("#")
        assert (ROOT / path).is_file(), link
        assert not section or section in sections(ROOT / path), link
