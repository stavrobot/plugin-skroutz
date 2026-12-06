#!/usr/bin/env -S uv run
# /// script
# dependencies = ["beautifulsoup4", "curl_cffi"]
# ///

import json
import sys
from pathlib import Path

from bs4 import BeautifulSoup

# Tools run with their own subdirectory as the working directory, so the shared module at the
# plugin root is not importable unless the plugin root is put on the path first.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import skroutz

# The page renders the specifications twice with the same content: once in the preview section of
# the page and once in the full-screen 'Περιγραφή & Χαρακτηριστικά' section. The full-screen copy
# is the one read, so that the result does not depend on which layout the page shows.
FULL_SPECS_SELECTOR = "#combined-specs-content"
# Every specification sits in its own <dl> inside a .spec-details block, and the heading of a
# group is the <h3> of the block. Selecting the <dl> as a direct child keeps out any definition
# list inside the explanation dialogs, which Skroutz nests in the same <dl> as the specification.
SPECIFICATION_PATTERN = ".spec-details > dl > dt"
# A few specifications, such as the product code, stand above the first heading without a group of
# their own. They need a key like any other group, and an English one makes clear that it is not
# a heading from the page.
UNGROUPED_SPECS = "ungrouped"


def parse_specs(html: str) -> dict[str, dict[str, str]]:
    """Return the specifications of a product page, each group under its heading."""
    soup = BeautifulSoup(html, "html.parser")
    section = soup.select_one(FULL_SPECS_SELECTOR)
    if section is None:
        raise RuntimeError("The product page has no specifications section. The page layout may have changed.")

    # A section without a single row means the rows are marked up differently from what the
    # selector above expects, so the specifications are reported as unreadable instead of absent.
    if not section.select(SPECIFICATION_PATTERN):
        raise RuntimeError("The specifications section has no specification rows. The page layout may have changed.")

    groups: dict[str, dict[str, str]] = {}
    group = UNGROUPED_SPECS
    for term in section.select(SPECIFICATION_PATTERN):
        block = term.find_parent(class_="spec-details")
        heading = block.find("h3", recursive=False)
        if heading is not None:
            group = heading.get_text(strip=True)

        # The definition that follows a term can be separated from it by the trigger of an
        # explanation dialog, so the next <dd> sibling is taken rather than the next element.
        definition = term.find_next_sibling("dd")
        groups.setdefault(group, {})[term.get_text(" ", strip=True)] = definition.get_text(" ", strip=True)
    return groups


def main() -> None:
    """Fetch the specifications of one product."""
    params = json.load(sys.stdin)
    product_id = skroutz.parse_product_id(params["product"])

    page = skroutz.fetch_product_page(product_id)
    json.dump(
        {
            "name": skroutz.parse_product_name(page),
            "url": skroutz.product_url(product_id),
            "specs": parse_specs(page),
        },
        sys.stdout,
        ensure_ascii=False,
    )


main()
