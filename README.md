# Skroutz

Search for products on Skroutz.gr, the Greek price-comparison site, and compare the prices that shops offer. It reads the public website. The price of a product in its search results is the lowest price any shop asks for it.

## Requirements

Nothing. You do not need a Skroutz account or an API key.

## Installation

Tell Stavrobot to install `https://github.com/stavrobot/plugin-skroutz`.

## Configuration

This plugin has no configuration.

## Tools

- `search_products`: Search Skroutz.gr for a product and return up to 20 matches, each with its lowest price, rating, number of reviews, category and a link. Results are ordered by relevance, or from the cheapest upwards when asked. A search with no matches returns an empty list.
- `get_offers`: Return the shops that sell one Skroutz.gr product: the 15 cheapest offers, each with the price of that shop, its shipping cost, delivery estimate, shop rating and location, and the lowest price recorded over the last 3 months, 6 months and all time. Takes a product id from `search_products` or a Skroutz.gr product link.
- `get_reviews`: Return the customer reviews of a Skroutz.gr product, given its id or its URL, together with the product's overall rating, its number of reviews and Skroutz's AI summary of the reviews when there is one. At most 30 reviews are available; they are the most recent ones, and reviews without text are left out.
- `get_specs`: Return the specifications of a Skroutz.gr product, given its id or its URL, as label and value pairs grouped under their headings, together with the product's name and a link.
