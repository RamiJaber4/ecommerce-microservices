# User Service

Handles user registration, authentication and profile management. Built with FastAPI,
SQLAlchemy and PostgreSQL; this service owns the `users` table.

## Endpoints

| Method | Path          | Description                                                           |
| ------ | ------------- | --------------------------------------------------------------------- |
| POST   | `/users`      | Register a user (`201`, `409` duplicate email, `422` invalid input)   |
| POST   | `/auth/login` | Exchange email + password for a JWT access token (`200`, `401`)       |
| GET    | `/auth/me`    | Return the user the bearer token belongs to (`200`, `401`)            |
| GET    | `/users/me`   | Same as `/auth/me`, under the profile resource (`200`, `401`)         |
| PATCH  | `/users/me`   | Update `full_name`; omitted fields are kept, `null` clears (`200`, `401`, `422`) |
| PUT    | `/users/me/password` | Change password with `current_password` + `new_password` (`204`, `400`, `401`, `422`) |
| GET    | `/.well-known/jwks.json` | Public key(s) for verifying access tokens (`200`)          |

`POST /users` also accepts an optional `full_name`. Email and role cannot be changed through the
profile endpoints; sending them is a `422`.

Emails are trimmed and lower-cased before they are stored, so `Rami@Example.com` and
`rami@example.com` are the same account.

## Authentication

`/auth/login` follows the OAuth2 password flow: it takes **form fields** `username` (the email)
and `password`, and returns `{"access_token": "...", "token_type": "bearer"}`. Send the token as
`Authorization: Bearer <token>`. In `/docs`, the **Authorize** button does this for you.

- Tokens are RS256-signed JWTs carrying `iss` (`user-service`), `aud` (`ecommerce`),
  `sub` (user id), `role`, `ver`, `iat` and `exp` (30 minutes by default). The header's `kid`
  names the signing key. See [ADR 002](../../docs/architecture/02-jwt-signing.md) for why.
- **Other services verify tokens without calling this one:** fetch
  `/.well-known/jwks.json` (cache it), pick the key whose `kid` matches the token header, and
  verify with `algorithms=["RS256"]`, the issuer and the audience pinned. They hold only the
  public key, so they cannot mint tokens.
- `ver` is the user's `token_version`. Changing the password increments it, which revokes every
  token issued before the change (including the one used to change it), so the client logs in
  again.
- Unknown email, wrong password and inactive account all return the same `401`, and an unknown
  email still costs one password hash, so responses do not reveal which emails are registered.
- Every authenticated request to this service re-checks that the user still exists, is active
  and has the token's `ver`. Other services trust the token until it expires.
- Password hashes made with older Argon2 parameters are upgraded on the next successful login.

## Admin users

Everyone registers as a `customer`. There is deliberately no API for granting roles; an operator
with database access runs:

```bash
# Docker (from the repository root)
docker compose -f infrastructure/docker-compose.yml exec user-service \
  python -m user_service.cli set-role rami@example.com admin

# Locally (from services/user-service)
PYTHONPATH=src uv run python -m user_service.cli set-role rami@example.com admin
```

Changing a role revokes the user's existing tokens (they carry the old role), so the user logs
in again to get an admin token.

## Configuration

| Variable                      | Required | Default | Notes                         |
| ----------------------------- | -------- | ------- | ----------------------------- |
| `DATABASE_URL`                | yes      |         | SQLAlchemy URL                |
| `JWT_PRIVATE_KEY_FILE`        | one of   |         | Path to an RSA (2048+ bit) PEM private key |
| `JWT_PRIVATE_KEY`             | one of   |         | The PEM itself; `\n` escapes allowed |
| `JWT_ISSUER`                  | no       | `user-service` |                        |
| `JWT_AUDIENCE`                | no       | `ecommerce` |                           |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | no       | `30`    |                               |

Set exactly one of `JWT_PRIVATE_KEY_FILE` and `JWT_PRIVATE_KEY`. The service refuses to start
without a usable key.

## Run with Docker (recommended)

From the repository root:

```bash
docker compose -f infrastructure/docker-compose.yml up --build
```

On first start a development signing key is generated into the `jwt-keys` volume (it survives
restarts, so tokens stay valid). Migrations are applied on startup. The API is at <http://localhost:8001/docs> and the service's
PostgreSQL is exposed on `localhost:5433`.

## Run locally

Requires a running PostgreSQL (for example the `user-db` container from the compose file).

```bash
cd services/user-service
cp .env.example .env            # DATABASE_URL, JWT_PRIVATE_KEY_FILE
uv sync
PYTHONPATH=src uv run python -m user_service.core.generate_dev_key .keys/jwt_private_key.pem
uv run alembic upgrade head
uv run uvicorn user_service.main:app --app-dir src --reload
```

## Tests

```bash
cd services/user-service
uv run pytest
```

Tests run against real PostgreSQL, so start the database first:

```bash
docker compose -f infrastructure/docker-compose.yml up -d user-db   # from the repository root
```

They use a separate `user_service_test` database on that container (created automatically),
build its schema with the Alembic migrations, and empty the tables after every test. Point them at
another server with `TEST_DATABASE_URL`; its database name must end in `_test`, because the tests
delete all rows.

## Migrations

```bash
uv run alembic revision --autogenerate -m "describe the change"   # then review the file
uv run alembic upgrade head
uv run alembic check                                              # fails if models and migrations drift
```

Always review autogenerated migrations. The test suite also fails if models and migrations drift,
and checks that every migration downgrades and upgrades cleanly.
