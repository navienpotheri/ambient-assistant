"""General product price search via SerpApi's Google Shopping engine - the closest thing
to a real "cheapest on the web" tool that isn't scoped to one retailer or product category.

Self-serve signup at serpapi.com is just GitHub/Google sign-in, no country/business gate
(unlike Duffel). Free tier: 250 searches/month. See https://serpapi.com/google-shopping-api.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import httpx

from app.config import settings

log = logging.getLogger(__name__)

_BASE_URL = "https://serpapi.com/search"


class ShoppingSearchNotConfigured(Exception):
    pass


class ShoppingSearchFailed(Exception):
    pass


@dataclass
class ProductOffer:
    title: str
    source: str
    price: str
    extracted_price: float | None
    link: str
    rating: float | None
    reviews: int | None


def search_products(
    query: str,
    max_results: int = 5,
    country: str = "in",
) -> list[ProductOffer]:
    """Google Shopping results for `query`, cheapest first. `country` is a Google 2-letter
    country code (gl param) controlling which market's listings/currency come back.
    Raises on API errors."""
    if not settings.serpapi_api_key:
        raise ShoppingSearchNotConfigured(
            "Shopping search isn't set up yet - sign up at serpapi.com (free tier, "
            "GitHub/Google sign-in) and set SERPAPI_API_KEY to the key from your dashboard."
        )

    resp = httpx.get(
        _BASE_URL,
        params={
            "engine": "google_shopping",
            "q": query,
            "gl": country,
            "api_key": settings.serpapi_api_key,
        },
        timeout=30.0,
    )
    if resp.status_code >= 400:
        log.error("SerpApi shopping search failed (%s): %s", resp.status_code, resp.text[:500])
        raise ShoppingSearchFailed(f"SerpApi returned {resp.status_code}")

    results = resp.json().get("shopping_results", [])
    results.sort(
        key=lambda r: r["extracted_price"] if r.get("extracted_price") is not None else float("inf")
    )
    results = results[:max_results]

    return [
        ProductOffer(
            title=r.get("title", "Unknown product"),
            source=r.get("source", "Unknown seller"),
            price=r.get("price", "?"),
            extracted_price=r.get("extracted_price"),
            link=r.get("product_link", ""),
            rating=r.get("rating"),
            reviews=r.get("reviews"),
        )
        for r in results
    ]
