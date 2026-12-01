# Product Catalog Service

Owns products, categories and inventory, including stock reservation for orders (see
[ADR 001](../../docs/architecture/01-service-boundaries.md)). Built with FastAPI, SQLAlchemy and
PostgreSQL.

> Status: service skeleton with authentication. Categories, products, inventory and stock
> reservation come in the following pull requests.

## Endpoints

| Method | Path      | Description              |
| ------ | --------- | ------------------------ |
| GET    | `/health` | Liveness check (`200`)   |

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
