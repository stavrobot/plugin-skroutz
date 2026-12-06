"""Helpers shared by every tool of the skroutz plugin."""

import json
import re
from html.parser import HTMLParser
from urllib.parse import urlsplit

from curl_cffi import requests

BASE_URL = "https://www.skroutz.gr"
# A tool may make two requests and each may be retried once, so four attempts must fit in the
# 30-second tool limit. Skroutz normally answers in one or two seconds.
REQUEST_TIMEOUT_SECONDS = 7

# Cloudflare sits in front of Skroutz and answers a client it does not recognise with 403, and
# a client that asks too often with 429. A browser fingerprint usually passes, and a different
# fingerprint sometimes passes when the first one was just throttled, so a blocked request is
# retried exactly once as Safari. Any other outcome is reported instead of retried, because the
# tool has 30 seconds in total and more retries would not fit in it.
BLOCKED_STATUSES = (403, 429)


def fetch(url: str, accept: str | None = None) -> requests.Response:
    """GET a Skroutz page as a Chrome look-alike and return the successful response."""
    headers = {"Accept": accept} if accept else {}
    response = requests.get(url, impersonate="chrome", headers=headers, timeout=REQUEST_TIMEOUT_SECONDS)
    if response.status_code in BLOCKED_STATUSES:
        response = requests.get(url, impersonate="safari", headers=headers, timeout=REQUEST_TIMEOUT_SECONDS)
    if not 200 <= response.status_code < 300:
        raise RuntimeError(f"Skroutz returned HTTP {response.status_code} for {url}.")
    return response


# Product URLs look like https://www.skroutz.gr/s/35590240/LEGO-Icons-Orchid-....html. The slug is
# only decoration and changes when a product is renamed, so the id is the part worth keeping.
PRODUCT_ID_PATTERN = re.compile(r"/s/(\d+)/")


def parse_product_id(value: str) -> int:
    """Return the product id in a numeric id or in a skroutz.gr product URL."""
    if value.isdigit():
        return int(value)

    hostname = urlsplit(value).hostname or ""
    if hostname != "skroutz.gr" and not hostname.endswith(".skroutz.gr"):
        raise ValueError(f"{value!r} is not a product id or a skroutz.gr URL.")

    # Only the path is searched, so that a product id in a query string, such as a tracking
    # parameter, cannot make a non-product page of Skroutz pass as a product.
    match = PRODUCT_ID_PATTERN.search(urlsplit(value).path)
    if match is None:
        raise ValueError(f"{value!r} is a skroutz.gr URL without a product id.")
    return int(match.group(1))


# The slug of a product URL is ignored by Skroutz, so a single letter works for every product and
# saves a request that would only find the real slug. The product page redirects to the full URL.
def product_url(product_id: int) -> str:
    """Return the page URL of a product known only by its id."""
    return f"{BASE_URL}/s/{product_id}/x.html"


def fetch_product_page(product_id: int) -> str:
    """Return the HTML of a product page, to be parsed with parse_product_page."""
    return fetch(product_url(product_id)).text


# The schema.org description of the product is the only place on the page that carries the name and
# the aggregate rating as data. The visible star widget has them too, but spread over several
# elements that are styled rather than labelled.
PRODUCT_JSON_LD_PATTERN = re.compile(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', re.S)

# A page can hold more than one JSON-LD script, such as a breadcrumb list next to the product, so
# the scripts are told apart by their type instead of by their position on the page.
PRODUCT_JSON_LD_TYPE = "Product"


def product_json_ld(html: str) -> dict:
    """Return the schema.org description of the product on a product page."""
    for match in PRODUCT_JSON_LD_PATTERN.finditer(html):
        data = json.loads(match.group(1))
        # JSON-LD lets one script hold a list of descriptions instead of a single one.
        descriptions = data if isinstance(data, list) else [data]
        for description in descriptions:
            if description.get("@type") == PRODUCT_JSON_LD_TYPE:
                return description
    raise RuntimeError("The product page has no schema.org Product data. The page layout may have changed.")


def parse_product_name(html: str) -> str:
    """Return the name of the product on a product page."""
    return product_json_ld(html)["name"]


# The summary is rendered twice on the page, once for each layout the page can switch to, with the
# same text. Its only stable neighbours are these classes; the 'Περίληψη δημιουργημένη από AI' label
# sits in a sibling span and marks the heading, not the text.
AI_SUMMARY_PATTERN = re.compile(r'<p class="reviews-ai-summary-text">(.*?)</p>', re.S)


def parse_review_summary(html: str) -> dict:
    """Return the rating, review count and AI review summary of a product page.

    rating is None and review_count is 0 for a product without reviews. ai_summary is None when
    Skroutz has not written a summary for the product, which is the case for products with few
    reviews.
    """
    aggregate_rating = product_json_ld(html).get("aggregateRating")
    summary_match = AI_SUMMARY_PATTERN.search(html)
    return {
        "rating": float(aggregate_rating["ratingValue"]) if aggregate_rating else None,
        "review_count": aggregate_rating["reviewCount"] if aggregate_rating else 0,
        "ai_summary": html_to_text(summary_match.group(1)) if summary_match else None,
    }


# Amounts are written the Greek way, with a dot between the thousands and a comma before the two
# digits of the cents, followed by a euro sign. Anything else, such as a price that is split over
# several elements or that is written without its thousands separated, is refused rather than
# guessed at, because a wrong price is worse than no price for a tool that compares prices.
AMOUNT_PATTERN = re.compile(r"^(\d{1,3}(?:\.\d{3})*),(\d{2}) €$")


def parse_amount(text: str) -> float:
    """Return a Greek formatted amount such as '1.139,00 €' as a number."""
    match = AMOUNT_PATTERN.fullmatch(text)
    if match is None:
        raise ValueError(f"{text!r} is not an amount in the form '1.139,00 €'. The page layout may have changed.")
    return float(f"{match.group(1).replace('.', '')}.{match.group(2)}")


class PlainTextParser(HTMLParser):
    """Collect the text of an HTML fragment, with a line break for each block element."""

    BLOCK_TAGS = frozenset({"br", "p", "div", "li"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lines: list[str] = []
        self.current_line: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.BLOCK_TAGS:
            self.end_line()

    def handle_endtag(self, tag: str) -> None:
        if tag in self.BLOCK_TAGS:
            self.end_line()

    def handle_data(self, data: str) -> None:
        self.current_line.append(data)

    def text(self) -> str:
        """Return the text collected so far, without empty lines or trailing whitespace."""
        self.end_line()
        return "\n".join(self.lines)

    def end_line(self) -> None:
        line = "".join(self.current_line)
        # Review texts are typed with line breaks and runs of spaces inside them, so each line is
        # squeezed instead of the whole text, to keep the paragraph structure.
        line = " ".join(line.split())
        if line:
            self.lines.append(line)
        self.current_line = []


def html_to_text(html: str) -> str:
    """Turn the HTML of a review or a summary into plain text with one paragraph per line."""
    parser = PlainTextParser()
    parser.feed(html)
    return parser.text()
