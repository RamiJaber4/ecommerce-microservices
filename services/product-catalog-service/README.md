# Product Catalog Service

Owns products, categories and inventory, including stock reservation for orders (see
[ADR 001](../../docs/architecture/01-service-boundaries.md)). Built with FastAPI, SQLAlchemy and
PostgreSQL.

> Status: categories, products, inventory and stock reservation for orders.

## Endpoints

Reads are public; writes need an admin token (`401` without a token, `403` for a customer).

| Method | Path                    | Who    | Description |
| ------ | ----------------------- | ------ | ----------- |
| GET    | `/health`               | anyone | Liveness check |
| GET    | `/categories`           | anyone | All categories, by name |
| GET    | `/categories/{id}`      | anyone | One category (`404`) |
| POST   | `/categories`           | admin  | Create (`201`, `409` slug taken, `422`) |
| PATCH  | `/categories/{id}`      | admin  | Partial update (`404`, `409`, `422`) |
| DELETE | `/categories/{id}`      | admin  | Delete (`204`, `404`, `409` while it has products) |
| GET    | `/products`             | anyone | Paged list, newest first: `category_id`, `ids` (repeatable, up to 100; for fetching a known set such as a cart), `q` (name search), `limit` (1-100, default 20), `offset`; `include_inactive=true` is admin only |
| GET    | `/products/{id}`        | anyone | One product; inactive ones are `404` except for admins |
| POST   | `/products`             | admin  | Create (`201`, `409` SKU taken, `422` incl. unknown category) |
| PATCH  | `/products/{id}`        | admin  | Partial update (`404`, `422`) |
| GET    | `/products/{id}/inventory` | admin | On hand, reserved and available stock (`404`) |
| POST   | `/products/{id}/inventory/adjustments` | admin | `{"delta": 10, "note": "delivery"}`; `409` if stock would drop below 0 or below what is reserved |
| GET    | `/products/{id}/inventory/movements` | admin | History of stock changes, newest first (`limit`, `offset`) |

### Data rules

- **Prices** are `NUMERIC(12,2)` and travel as JSON strings (`"1299.99"`), never floats, so
  money adds up exactly. They must be `>= 0` with at most 2 decimals. Single currency for now.
- **SKU** is the merchant's product code: trimmed, upper-cased (`lp-100` becomes `LP-100`), unique,
  and not editable after creation, because orders and other systems identify products by it.
- **Products are never deleted**, only deactivated (`is_active: false`): past orders keep
  referring to them. Inactive products disappear from public reads.
- **Category slugs** are lower-case words joined by hyphens (`smart-phones`), unique. A category
  that still has products cannot be deleted (`409`).
- **Images are URLs** (`http`/`https`). The image files themselves belong in object storage (S3,
  R2, MinIO) behind a CDN, not in this service's database or container disk; the usual upload flow
  is a pre-signed URL the client uploads to directly, which can be added later without changing
  this schema.
- Uniqueness and the category reference are enforced by database constraints, so they hold even
  under concurrent requests; the API maps their violations to `409`/`422`.
- **Inventory**: every product has one stock row (created with it) holding `quantity_on_hand`
  and `quantity_reserved`; available = on hand - reserved. CHECK constraints in the database keep
  both non-negative and `reserved <= on_hand`, whatever writes them.
- **Stock changes are atomic**: an adjustment is a single conditional
  `UPDATE ... SET on_hand = on_hand + :delta WHERE on_hand + :delta >= reserved`, never a read
  followed by a write, so concurrent changes are neither lost nor able to oversell. Every change
  is recorded in `stock_movements` (who, how much, resulting stock, note).
- `PATCH` changes only the fields sent; `null` clears an optional field and is a `422` for a
  required one. Unknown fields are a `422`.

## Stock reservations (internal)

The Order Service holds stock while a customer pays, then settles it. These endpoints are for
services, not customers: they require the `X-Internal-Api-Key` header (`401` otherwise; a user's
token, even an admin's, is not accepted) and are addressed by **order id**.

| Method | Path | Description |
| ------ | ---- | ----------- |
| POST | `/internal/reservations` | `{"order_id", "items": [{"product_id", "quantity"}]}` - hold stock. `201` created, `200` replay, `409` not enough stock (`detail.product_id` says which) or a different reservation for this order, `422` unknown/inactive product or invalid body |
| GET | `/internal/reservations/{order_id}` | Read (`404`) |
| POST | `/internal/reservations/{order_id}/release` | Order cancelled or failed: give the units back |
| POST | `/internal/reservations/{order_id}/commit` | Order paid: the units leave `quantity_on_hand` (recorded as a `sale` movement) |

```
            commit (paid)
reserved ─────────────────▶ committed
    │
    │ release (cancelled / failed / hold expired)
    ▼
 released
```

- **Idempotent, so callers can retry safely.** `order_id` is unique: repeating a reserve returns
  the existing reservation (`200`) without holding stock again, even when the retries arrive at
  the same time. Repeating a release or commit is a no-op `200`. Going the other way (commit after
  release, or release after commit) is a `409`.
- **All or nothing.** Every line is held or none is; a failed reserve leaves no trace, so it can
  simply be retried later (e.g. after a restock).
- **Concurrency-safe.** Each line is one conditional
  `UPDATE ... SET reserved = reserved + :q WHERE on_hand - reserved >= :q`, so concurrent orders
  can never oversell. Lines are always locked in product-id order, so two orders sharing products
  cannot deadlock. Release and commit lock the reservation row, so they settle it exactly once.
- **Holds expire.** A reservation still open `RESERVATION_TTL_MINUTES` (15) after it was made is
  released by `python -m product_catalog_service.cli release-expired-reservations` (docker-compose
  runs it every minute as `reservation-expiry`). A commit that arrives after that gets `409`: the
  Order Service must then compensate, e.g. refund the payment.

## Authentication

Access tokens are issued by the **User Service**. This service only verifies them
([ADR 002](../../docs/architecture/02-jwt-signing.md)):

- It downloads the User Service's public keys from `JWKS_URL` and caches them for
  `JWKS_CACHE_SECONDS`, so a request normally needs no call to the User Service. A token with an
  unknown `kid` (a rotated key) triggers one refetch, rate-limited so forged tokens cannot flood
  the User Service.
- Verification pins `RS256`, the issuer and the audience, and requires `sub`, `role`, `iat` and
  `exp`.
- The caller is available to endpoints as `CurrentPrincipal` (any valid token) or
  `AdminPrincipal` (role `admin`).

| Situation                                   | Response |
| ------------------------------------------- | -------- |
| No token, or an invalid / expired token     | `401`    |
| Valid token but the endpoint needs an admin | `403`    |
| The User Service's JWKS cannot be fetched   | `503`    |

A token is trusted until it expires. Unlike the User Service, this service does not re-check
whether the user was deactivated or changed their password in the meantime.

## Configuration

| Variable             | Required | Default        | Notes                                  |
| -------------------- | -------- | -------------- | -------------------------------------- |
| `DATABASE_URL`       | yes      |                | SQLAlchemy URL                         |
| `JWKS_URL`           | yes      |                | The User Service's `/.well-known/jwks.json` |
| `JWT_ISSUER`         | no       | `user-service` |                                        |
| `JWT_AUDIENCE`       | no       | `ecommerce`    |                                        |
| `JWKS_CACHE_SECONDS` | no       | `300`          |                                        |
| `INTERNAL_API_KEY`   | yes      |                | At least 32 characters; shared with the Order Service |
| `RESERVATION_TTL_MINUTES` | no  | `15`           | How long a reservation holds stock     |

## Run with Docker (recommended)

From the repository root:

```bash
docker compose -f infrastructure/docker-compose.yml up --build
```

The API is at <http://localhost:8002/docs> and its PostgreSQL is exposed on `localhost:5434`.
Migrations are applied on startup.

## Run locally

```bash
cd services/product-catalog-service
cp .env.example .env            # DATABASE_URL, JWKS_URL
uv sync
uv run alembic upgrade head
uv run uvicorn product_catalog_service.main:app --app-dir src --reload --port 8002
```

## Tests

```bash
docker compose -f infrastructure/docker-compose.yml up -d product-db   # from the repository root
cd services/product-catalog-service
uv run pytest
```

Tests use a separate `product_catalog_test` database (created automatically, name must end in
`_test`; override with `TEST_DATABASE_URL`). They do not need the User Service: they sign tokens
with a key generated per run and serve its JWKS from memory.
