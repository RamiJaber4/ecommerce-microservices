# Shopping Cart Service

Each user's cart: which products, and how many of each (see
[ADR 001](../../docs/architecture/01-service-boundaries.md)). Built with FastAPI, SQLAlchemy and
PostgreSQL.

## Endpoints

All of them act on **the caller's own cart**: the user comes from the access token, never from
the URL, so no one can read or change someone else's cart.

| Method | Path | Description |
| ------ | ---- | ----------- |
| GET    | `/cart` | The cart, priced with the catalog's current data |
| PUT    | `/cart/items/{product_id}` | `{"quantity": 1-100}` - add the product or change its quantity (`422` not for sale, `409` cart full, `503` catalog down) |
| DELETE | `/cart/items/{product_id}` | Remove one product (`204`, also when it was not there) |
| DELETE | `/cart` | Empty the cart (`204`) |
| GET    | `/health` | Liveness check |

```json
{
  "items": [
    {
      "product_id": "…", "quantity": 2, "added_at": "…",
      "available": true,
      "product": {"sku": "LP-1", "name": "Laptop", "price": "999.90", "image_url": null},
      "line_total": "1999.80"
    }
  ],
  "total_quantity": 2,
  "subtotal": "1999.80",
  "pricing_complete": true
}
```

## Design

- **The cart stores no prices.** The catalog owns them, so every read asks the catalog for the
  current name, price and availability of everything in the cart, **in one request**
  (`GET /products?ids=…`). The subtotal is indicative: the order is priced again at checkout
  (ADR 001).
- **Writes are idempotent.** `PUT` sends the quantity the line should have, not "add one more",
  so a retried request (a timeout, a double click) changes nothing the second time. Removing
  something that is not there is also a `204`.
- **Graceful degradation when the catalog fails.** Reading does not depend on the catalog being
  up: if it is down, slow (`CATALOG_TIMEOUT_SECONDS`, default 2) or erroring, the cart is still
  returned with its lines, but `available` and the prices are `null` and `pricing_complete` is
  `false`. Adding a product does need the catalog, because the product must be checked, so that
  is a `503` instead.
- **Products that stop being sold stay in the cart**, flagged `available: false` and left out of
  the subtotal (`pricing_complete: false`), so the user sees what happened instead of an item
  silently disappearing.
- **Limits:** 1-100 of each product and at most 50 different products. The limit is checked
  under a lock on the user's cart, so concurrent adds cannot overshoot it; the quantity range is
  also a database CHECK constraint.
- Stock is **not** checked here: it is reserved at checkout, when it matters.

## Configuration

| Variable | Required | Default | Notes |
| -------- | -------- | ------- | ----- |
| `DATABASE_URL` | yes | | SQLAlchemy URL |
| `JWKS_URL` | yes | | The User Service's `/.well-known/jwks.json` |
| `CATALOG_URL` | yes | | Base URL of the Product Catalog Service |
| `CATALOG_TIMEOUT_SECONDS` | no | `2` | Per catalog request |
| `JWT_ISSUER` / `JWT_AUDIENCE` | no | `user-service` / `ecommerce` | |
| `JWKS_CACHE_SECONDS` | no | `300` | |

## Run with Docker (recommended)

```bash
docker compose -f infrastructure/docker-compose.yml up --build   # from the repository root
```

The API is at <http://localhost:8003/docs> and its PostgreSQL is exposed on `localhost:5435`.

## Run locally

```bash
cd services/shopping-cart-service
cp .env.example .env
uv sync
uv run alembic upgrade head
uv run uvicorn shopping_cart_service.main:app --app-dir src --reload --port 8003
```

## Tests

```bash
docker compose -f infrastructure/docker-compose.yml up -d cart-db   # from the repository root
cd services/shopping-cart-service
uv run pytest
```

Tests use a `shopping_cart_test` database (created automatically). They need neither the User
Service nor the catalog: tokens are signed with a per-run key, and catalog requests are answered
in memory by a fake that can also pretend to be down, slow or failing.
