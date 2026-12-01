from fastapi import APIRouter, Response

from user_service.core.keys import get_signing_key

router = APIRouter(tags=["Authentication"])


@router.get("/.well-known/jwks.json")
def read_jwks(response: Response) -> dict:
    """Public keys other services use to verify access tokens (RFC 7517)."""
    # Verifiers may cache the key set; a short max-age still lets a rotated key spread quickly.
    response.headers["Cache-Control"] = "public, max-age=300"
    return {"keys": [get_signing_key().public_jwk()]}
