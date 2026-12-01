# Architecture Decision 002: Asymmetric JWT Signing (RS256)

## Status
Accepted

## Context
The User Service issues JWT access tokens. Every other service (Product Catalog, Cart, Order,
Payment) must authenticate requests with those tokens and authorize by role, for example only
an `admin` may create products.

The first version signed tokens with HS256, a shared secret. With HS256 the key that verifies a
token is the same key that signs one, so every service that verifies tokens could also mint a
token for any user, including an admin. A leak from any one service would compromise all of
them.

## Decision
- The User Service signs access tokens with **RS256**. Only it holds the RSA private key
  (2048 bits or more).
- It publishes the public key as a JWK Set at `GET /.well-known/jwks.json`. Each token header
  carries a `kid` (the key's RFC 7638 thumbprint) naming the key that signed it.
- Tokens carry `iss = "user-service"` and `aud = "ecommerce"`. Verifiers require and check
  both, and pin `algorithms=["RS256"]`, so a token cannot choose `none` or HS256.
- Other services verify tokens **locally**: they fetch and cache the JWKS, and they never call
  the User Service per request. They authorize with the `role` claim.
- A token stays valid in other services until it expires (30 minutes). Only the User Service
  re-checks the user's current state (exists, active, `token_version`).
- For local development, docker-compose generates a key into a volume on first start. No key
  material is committed. Production keys are provisioned outside the service.

## Consequences
- A compromised downstream service can read tokens but cannot forge them.
- Keys can be rotated without downtime: publish the new key in the JWKS alongside the old one,
  switch signing to it, and remove the old key after the longest token lifetime has passed.
  The service currently serves a single key; serving several is a small change when rotation is
  needed.
- Deactivating a user or changing their password takes effect immediately in the User Service,
  but other services can accept that user's existing token for up to 30 minutes. This is an
  accepted trade-off for an MVP; shorter token lifetimes or refresh tokens would narrow it.
- Downstream services depend on the JWKS endpoint being reachable when they start or refresh
  their cache, but not on every request.
