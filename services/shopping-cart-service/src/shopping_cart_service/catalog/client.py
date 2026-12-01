from collections.abc import Collection
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
from uuid import UUID

import httpx2

from shopping_cart_service.core.config import get_settings

# The catalog's largest page; a cart never holds more distinct products than this.
MAX_IDS_PER_REQUEST = 100


@dataclass(frozen=True)
class CatalogProduct:
    id: UUID
    sku: str
    name: str
    price: Decimal
    image_url: str | None


class CatalogUnavailableError(Exception):
    """The catalog could not be asked (down, slow, or answering with an error)."""


class CatalogClient:
    """Reads products from the Product Catalog Service's public API."""

    def __init__(self, http: httpx2.Client):
        self.http = http

    def get_products(self, ids: Collection[UUID]) -> dict[UUID, CatalogProduct]:
        """The products that exist and are for sale, by id. Others are simply missing."""
        if not ids:
            return {}
        if len(ids) > MAX_IDS_PER_REQUEST:
            raise ValueError(f"at most {MAX_IDS_PER_REQUEST} ids per request")

        try:
            # One request for the whole cart rather than one per item.
            response = self.http.get(
                "/products",
                params={"ids": [str(product_id) for product_id in ids], "limit": len(ids)},
            )
            response.raise_for_status()
            items = response.json()["items"]
            products = [
                CatalogProduct(
                    id=UUID(item["id"]),
                    sku=item["sku"],
                    name=item["name"],
                    # Prices arrive as strings ("19.99"), so Decimal keeps them exact.
                    price=Decimal(item["price"]),
                    image_url=item["image_url"],
                )
                for item in items
            ]
        except (httpx2.HTTPError, ValueError, KeyError, TypeError) as error:
            # Network failures, timeouts, 4xx/5xx and malformed bodies all mean the same thing to
            # the cart: no product data right now.
            raise CatalogUnavailableError() from error

        # Keep only what was asked for, so a catalog that ignored the filter (an older version)
        # cannot slip unrelated products into a cart.
        wanted = set(ids)
        return {product.id: product for product in products if product.id in wanted}


@lru_cache
def get_catalog_client() -> CatalogClient:
    settings = get_settings()
    # One pooled client per process, so connections to the catalog are reused across requests.
    http = httpx2.Client(
        base_url=settings.catalog_url,
        timeout=httpx2.Timeout(settings.catalog_timeout_seconds),
    )
    return CatalogClient(http)
