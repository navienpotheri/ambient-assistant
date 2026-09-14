from __future__ import annotations

import pytest

from app.integrations import shopping


@pytest.fixture(autouse=True)
def _api_key(monkeypatch):
    monkeypatch.setattr(shopping.settings, "serpapi_api_key", "test-key")


def _result(title, source, extracted_price, **kw):
    return {
        "title": title, "source": source, "price": f"${extracted_price}",
        "extracted_price": extracted_price,
        "product_link": f"https://example.com/{title}",
        **kw,
    }


def test_raises_when_not_configured(monkeypatch):
    monkeypatch.setattr(shopping.settings, "serpapi_api_key", "")
    with pytest.raises(shopping.ShoppingSearchNotConfigured):
        shopping.search_products("headphones")


def test_search_parses_and_hits_google_shopping_engine(monkeypatch):
    captured = {}

    class FakeResp:
        status_code = 200

        def json(self):
            return {"shopping_results": [_result("Sony WH-1000XM5", "Amazon", 299, rating=4.7, reviews=5300)]}

    def fake_get(url, params, timeout):
        captured.update(url=url, params=params)
        return FakeResp()

    monkeypatch.setattr(shopping.httpx, "get", fake_get)

    offers = shopping.search_products("headphones")

    assert captured["url"] == "https://serpapi.com/search"
    assert captured["params"]["engine"] == "google_shopping"
    assert captured["params"]["q"] == "headphones"
    assert captured["params"]["gl"] == "in"
    assert captured["params"]["api_key"] == "test-key"
    assert len(offers) == 1
    assert offers[0].title == "Sony WH-1000XM5"
    assert offers[0].source == "Amazon"
    assert offers[0].extracted_price == 299
    assert offers[0].rating == 4.7


def test_search_sorts_cheapest_first(monkeypatch):
    class FakeResp:
        status_code = 200

        def json(self):
            return {"shopping_results": [
                _result("Pricey Buds", "Seller A", 9000),
                _result("Budget Buds", "Seller B", 1200),
                _result("Mid Buds", "Seller C", 3000),
            ]}

    monkeypatch.setattr(shopping.httpx, "get", lambda *a, **kw: FakeResp())
    offers = shopping.search_products("earbuds")

    assert [o.title for o in offers] == ["Budget Buds", "Mid Buds", "Pricey Buds"]


def test_search_handles_missing_price_gracefully(monkeypatch):
    class FakeResp:
        status_code = 200

        def json(self):
            return {"shopping_results": [
                {"title": "No Price Item", "source": "Seller X", "product_link": "https://x.example"},
                _result("Priced Item", "Seller Y", 500),
            ]}

    monkeypatch.setattr(shopping.httpx, "get", lambda *a, **kw: FakeResp())
    offers = shopping.search_products("gadget")

    # items with no extracted_price sort last, not crash
    assert offers[0].title == "Priced Item"
    assert offers[1].extracted_price is None


def test_search_raises_on_api_error(monkeypatch):
    class FakeResp:
        status_code = 401
        text = "unauthorized"

    monkeypatch.setattr(shopping.httpx, "get", lambda *a, **kw: FakeResp())
    with pytest.raises(shopping.ShoppingSearchFailed):
        shopping.search_products("headphones")
