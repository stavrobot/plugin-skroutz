#!/usr/bin/env -S uv run
# /// script
# dependencies = ["beautifulsoup4", "curl_cffi"]
# ///

import json
import re
import sys
from pathlib import Path

from bs4 import BeautifulSoup
from bs4.element import Tag

# Tools run with their own subdirectory as the working directory, so the shared module at the
# plugin root is not importable unless the plugin root is put on the path first.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import skroutz

MAX_OFFERS = 15
FREE_SHIPPING_TEXT = "Δωρεάν"
# The price graph is two years of one point per day, cut into consecutive parts instead of
# overlapping ones: the part named 1_months holds the most recent month, 3_months the two months
# before that, 6_months the three months before those, and all the oldest year and a half. A period
# is therefore the part named after it plus every shorter part. The lowest price of the part named
# 3_months alone would be the lowest of the two months before the last one.
PRICE_HISTORY_PERIODS = {
    "lowest_3_months": ("1_months", "3_months"),
    "lowest_6_months": ("1_months", "3_months", "6_months"),
    "lowest_all_time": ("1_months", "3_months", "6_months", "all"),
}
# Every card carries the tracking data of its offer as JSON in an attribute, so the product name
# is read from the first card instead of the product page, which would need another request.
GTAG_ATTRIBUTE = "data-sku-page--shops-list--card-gtag-sku-value"
# Most shops show their number of reviews as '(38)'. A shop that sells through Skroutz's hub shows
# it shortened as '(3,1K Skroutz HUB αξιολογήσεις)', with a comma as the decimal mark.
REVIEWS_PATTERN = re.compile(r"\((\d+(?:,\d+)?)(K?)")


def parse_shipping(text: str) -> float:
    """Return a shipping fee as a number, with free shipping as 0."""
    # Only a fee can be free. A price of 'Δωρεάν' would not be a price, so the shared amount
    # parser refuses it and the exception is made here, for fees alone.
    return 0.0 if text == FREE_SHIPPING_TEXT else skroutz.parse_amount(text)


def text_of(element: Tag | None) -> str | None:
    """Return the text of an element, or None when the element is missing."""
    return None if element is None else element.get_text(strip=True)


def parse_review_count(text: str | None) -> int | None:
    """Return the number of reviews in a text such as '(38)' or '(3,1K Skroutz HUB ...)'.

    Shops without reviews have no such text at all, which gives None.
    """
    if text is None:
        return None
    reviews = REVIEWS_PATTERN.match(text)
    count = float(reviews.group(1).replace(",", "."))
    # A shop with thousands of reviews has its count shortened with a K, as in '3,1K'.
    return round(count * 1000) if reviews.group(2) else int(count)


def parse_shop(card: Tag) -> dict:
    """Return the shop details that every offer of a card shares."""
    rating = text_of(card.select_one(".merchant-box .rating"))
    # A shop without a logo is named in a text span instead of in the alternative text of the logo.
    logo = card.select_one(".merchant-logo img")
    name = card.select_one(".merchant-box .name")
    reviews = text_of(card.select_one(".merchant-box .reviews"))
    return {
        "shop": logo["alt"] if logo is not None else name.get_text(strip=True),
        "shop_rating": float(rating.replace(",", ".")) if rating else None,
        "shop_reviews": parse_review_count(reviews),
        "location": text_of(card.select_one(".merchant-box .location span")),
    }


def parse_card(card: Tag) -> list[dict]:
    """Return the one or two offers of a product card, the Skroutz checkout one first."""
    shop = parse_shop(card)
    price = float(card["data-raw-price"])
    delivery = text_of(card.select_one(".delivery-estimation-date"))
    fees = card.select(".product-card-fee-value")
    shipping_costs = [parse_shipping(fee.get_text(strip=True)) for fee in fees]

    purchase_options = []
    # A card sells through Skroutz's own checkout when it has the add-to-cart button, and through
    # the shop's site when it has the button that leads there. A card can offer one or both.
    has_checkout = card.select_one(".add-to-cart-btn") is not None
    has_redirection = card.select_one(".cta-box-section.redirection") is not None
    if not has_checkout and not has_redirection:
        # Skipping such a card would silently hide a shop, so it is reported instead. Its fee
        # boxes also cannot be assigned to a purchase option without one of the two buttons.
        raise RuntimeError(
            f"The product card {card.get('id')} has neither an add-to-cart button nor a button to the "
            "shop's site. The page layout may have changed."
        )
    if has_checkout:
        purchase_options.append({
            "via": "skroutz",
            "shipping": shipping_costs[0],
            "delivery": delivery,
        })
    if has_redirection:
        purchase_options.append({
            "via": "shop",
            # The fee boxes of a card come in the same order as the buttons, so the shop's fee is
            # the second one when the card also has Skroutz checkout.
            "shipping": shipping_costs[1] if has_checkout else shipping_costs[0],
            # Only the Skroutz checkout half of such a card has a delivery estimate. A card that
            # sells through the shop alone shows the estimate above the button.
            "delivery": None if has_checkout else delivery,
        })

    return [
        {
            **shop,
            "via": option["via"],
            "price": price,
            "shipping": option["shipping"],
            "total": round(price + option["shipping"], 2),
            "delivery": option["delivery"],
        }
        for option in purchase_options
    ]


def parse_price_history(graph: dict) -> dict:
    """Return the lowest price of the last 3 months, of the last 6 months and of all time.

    A period without a recorded price gets None. All time is as far back as Skroutz keeps prices,
    which is two years.
    """
    graph_data = graph["min_price"]["graphData"]
    history = {}
    for key, parts in PRICE_HISTORY_PERIODS.items():
        values = (point["value"] for part in parts for point in graph_data[part]["values"])
        # The days before Skroutz started recording the price are placeholders with a value of 0
        # and no shop. A product is never given away, so zero is never a real price.
        history[key] = min((value for value in values if value > 0), default=None)
    return history


def main() -> None:
    """List the shops that sell a product, cheapest first, with the lowest prices of the past."""
    params = json.load(sys.stdin)
    product_id = skroutz.parse_product_id(params["product"])

    listing_url = f"{skroutz.BASE_URL}/s/{product_id}/shops_list?order_by=final_price"
    graph_url = f"{skroutz.BASE_URL}/s/{product_id}/x/price_graph.json"
    listing = skroutz.fetch(listing_url, accept="text/html")
    graph = skroutz.fetch(graph_url, accept="application/json").json()

    cards = BeautifulSoup(listing.text, "html.parser").select("li.product-card-redesigned")
    if not cards:
        raise RuntimeError(
            f"The shops list at {listing_url} has no product cards. "
            "The page layout may have changed, or the product may have no offers."
        )

    offers = []
    seen_card_ids = set()
    for card in cards:
        # A paid placement repeats, at the top of the list and with the same details, a card that
        # also appears in price order, so a card that was already read is not counted twice.
        card_id = card["data-card-id"]
        if card_id in seen_card_ids:
            continue
        seen_card_ids.add(card_id)
        offers.extend(parse_card(card))

    # Skroutz sorts the list by price plus shipping, but a card with two offers is placed once,
    # so the offers are sorted again after the cards are split.
    offers.sort(key=lambda offer: offer["total"])

    json.dump(
        {
            "name": json.loads(cards[0][GTAG_ATTRIBUTE])["name"],
            "url": skroutz.product_url(product_id),
            "price_history": parse_price_history(graph),
            "offer_count": len(offers),
            "offers": offers[:MAX_OFFERS],
        },
        sys.stdout,
        ensure_ascii=False,
    )


main()
