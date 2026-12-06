#!/usr/bin/env -S uv run
# /// script
# dependencies = ["curl_cffi"]
# ///

import json
import sys
from datetime import datetime
from pathlib import Path

# Tools run with their own subdirectory as the working directory, so the shared module at the
# plugin root is not importable unless the plugin root is put on the path first.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import skroutz

DEFAULT_LIMIT = 10
# Skroutz never returns more than 30 reviews and ignores the page parameter, so a higher limit
# can only be a mistake.
MAX_LIMIT = 30
# A review of several paragraphs is longer than an assistant needs to judge a product, and thirty
# of them would fill the conversation.
MAX_REVIEW_CHARACTERS = 500

REVIEW_DATE_FORMAT = "%d/%m/%Y"


def cut_text(text: str) -> str:
    """Return the start of a review, ending at a word boundary near the length limit."""
    if len(text) <= MAX_REVIEW_CHARACTERS:
        return text
    cut = text.rfind(" ", 0, MAX_REVIEW_CHARACTERS)
    return text[:cut if cut != -1 else MAX_REVIEW_CHARACTERS] + " …"


def parse_review(review: dict) -> dict:
    """Keep the parts of a review that describe the product, and drop the author and the rest."""
    return {
        "rating": review["rating"],
        # Skroutz writes dates as day/month/year, which reads as month/day to a US reader.
        "date": datetime.strptime(review["review_time"], REVIEW_DATE_FORMAT).date().isoformat(),
        # Skroutz marks a review of a product bought elsewhere with a null instead of False.
        "verified": bool(review["purchased"]),
        "text": cut_text(skroutz.html_to_text(review["original_formatted_review"])),
    }


def main() -> None:
    """Fetch the reviews and the rating summary of one product."""
    params = json.load(sys.stdin)
    product_id = skroutz.parse_product_id(params["product"])

    limit = params.get("limit", DEFAULT_LIMIT)
    if not isinstance(limit, int) or not 1 <= limit <= MAX_LIMIT:
        raise ValueError(f"The limit must be an integer from 1 to {MAX_LIMIT}, not {limit!r}.")

    page = skroutz.fetch_product_page(product_id)
    # The reviews come from an endpoint that only answers a client asking for JSON; with the
    # default Accept header it answers 406.
    reviews_response = skroutz.fetch(f"{skroutz.BASE_URL}/s/{product_id}/x/reviews.json", accept="application/json")
    all_reviews = reviews_response.json()["reviews"]["reviews"]

    reviews = [parse_review(review) for review in all_reviews]
    # A rating without a text is a review to Skroutz, but it says nothing that could be passed on,
    # so such reviews are skipped and the limit counts only reviews with a text. Their text is
    # an empty paragraph rather than an empty string, which is why they are dropped after parsing.
    reviews = [review for review in reviews if review["text"]][:limit]

    json.dump({"name": skroutz.parse_product_name(page)} | skroutz.parse_review_summary(page) | {"reviews": reviews}, sys.stdout, ensure_ascii=False)


main()
