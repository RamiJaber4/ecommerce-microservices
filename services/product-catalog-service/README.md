# Product Catalog Service

Owns products, categories and inventory, including stock reservation for orders (see
[ADR 001](../../docs/architecture/01-service-boundaries.md)). Built with FastAPI, SQLAlchemy and
PostgreSQL.

> Status: categories and products. Inventory and stock reservation come in the following pull
> requests.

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
| GET    | `/products`             | anyone | Paged list, newest first: `category_id`, `q` (name search), `limit` (1-100, default 20), `offset`; `include_inactive=true` is admin only |
| GET    | `/products/{id}`        | anyone | One product; inactive ones are `404` except for admins |
| POST   | `/products`             | admin  | Create (`201`, `409` SKU taken, `422` incl. unknown category) |
| PATCH  | `/products/{id}`        | admin  | Partial update (`404`, `422`) |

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
- `PATCH` changes only the fields sent; `null` clears an optional field and is a `422` for a
  required one. Unknown fields are a `422`.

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
