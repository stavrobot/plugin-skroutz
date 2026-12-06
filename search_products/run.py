#!/usr/bin/env -S uv run
# /// script
# dependencies = ["curl_cffi"]
# ///

import base64
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlencode, urlsplit

# Tools run with their own subdirectory as the working directory, so the shared module at the
# plugin root is not importable unless the plugin root is put on the path first.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import skroutz

SORT_ORDERS = {
    "relevance": "",
    # Skroutz redirects a search to a category listing and keeps these two parameters on the
    # way, so they sort the results without a second request.
    "price_ascending": "&order_by=pricevat&order_dir=asc",
}
MAX_PRODUCTS = 20

# The listing is rendered on the server and its data is embedded for the client-side app to
# re-use. The JSON is base64-encoded and wrapped in an HTML comment so that browsers do not
# mistake it for markup.
LISTING_SCRIPT_PATTERN = re.compile(
    r"<script type=(['\"])application/json\1 data-hypernova-key=(['\"])SSRListing\2[^>]*>(.*?)</script>",
    re.S,
)
COMMENT_PATTERN = re.compile(r"<!--(.*?)-->", re.S)
# A search without matches shows a heading that starts with this text and goes on with the query,
# so only the start of the heading is matched.
NO_RESULTS_PATTERN = re.compile(r"<h1>\s*Δε βρέθηκαν αποτελέσματα αναζήτησης με τον όρο")


def load_listing_data(html: str, final_url: str) -> dict | None:
    """Return the embedded data of a listing page, or None when the search had no results."""
    match = LISTING_SCRIPT_PATTERN.search(html)
    if match is None:
        # A search without matches is not redirected: it stays on /search and shows a message
        # instead of a listing. Only that message tells an empty search from a listing whose
        # embedded data has moved, which must not pass as an empty search.
        if NO_RESULTS_PATTERN.search(html):
            return None
        raise RuntimeError(f"Skroutz did not embed listing data in {final_url}. The page layout may have changed.")

    comment = COMMENT_PATTERN.search(match.group(3))
    if comment is None:
        raise RuntimeError(f"The listing data in {final_url} is not wrapped in an HTML comment. The page layout may have changed.")
    return json.loads(base64.b64decode(comment.group(1).strip()))["initialData"]["data"]


def is_sponsored(sku: dict) -> bool:
    """Tell whether a listing entry is a paid placement instead of an organic result."""
    # Brand ads carry cpc_sponsored_product_id and shop ads carry sponsored_product_id. Both also
    # set advertising_badge and mark sku_url, so a placement is recognised by any of the three.
    return (
        bool(sku.get("cpc_sponsored_product_id"))
        or bool(sku.get("sponsored_product_id"))
        or bool(sku.get("advertising_badge"))
        or "sponsored=" in sku["sku_url"]
    )




def parse_rating(sku: dict) -> float | None:
    """Return the review score as a number, or None when the product has no reviews."""
    # A product without reviews has nulls in both fields on some listings and no fields at all
    # on others.
    if not sku.get("reviews_count"):
        return None
    return float(sku["review_score"].replace(",", "."))


def main() -> None:
    """Search Skroutz and print the first page of matching products."""
    params = json.load(sys.stdin)
    query = params["query"]
    if not query.strip():
        raise ValueError("The query must not be empty.")

    sort = params.get("sort", "relevance")
    if sort not in SORT_ORDERS:
        raise ValueError(f"The sort must be one of {', '.join(SORT_ORDERS)}, not {sort!r}.")

    url = f"{skroutz.BASE_URL}/search?{urlencode({'keyphrase': query})}{SORT_ORDERS[sort]}"
    response = skroutz.fetch(url)
    data = load_listing_data(response.text, response.url)

    if data is None:
        products: list[dict] = []
        category_name = None
        total = 0
    else:
        # Paid placements repeat products that also appear further down at their real lowest
        # price, but with the price of the one shop that paid, so they are dropped and the
        # organic entry is kept. Deduplicating by id afterwards keeps the first entry seen.
        unique_skus: dict[int, dict] = {}
        for sku in data["skus"]:
            if not is_sponsored(sku):
                unique_skus.setdefault(sku["id"], sku)

        category_name = data["category"]["name"]
        total = data["page"].get("results")
        products = [
            {
                "id": sku["id"],
                "name": sku["name"],
                "price": skroutz.parse_amount(sku["price"]),
                "rating": parse_rating(sku),
                "reviews": sku.get("reviews_count"),
                # The listing of a parent category names the subcategory of each product. Brand
                # and filter listings only carry a category id, so the landing category is used.
                "category": sku.get("category_name") or category_name,
                "url": skroutz.BASE_URL + urlsplit(sku["sku_url"]).path,
            }
            for sku in list(unique_skus.values())[:MAX_PRODUCTS]
        ]

    json.dump(
        {"query": query, "sort": sort, "category": category_name, "total": total, "products": products},
        sys.stdout,
        ensure_ascii=False,
    )


main()
