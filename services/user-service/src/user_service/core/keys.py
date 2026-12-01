import base64
import hashlib
import json
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey, RSAPublicKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from jwt.algorithms import RSAAlgorithm

from user_service.core.config import get_settings

ALGORITHM = "RS256"
MIN_KEY_SIZE = 2048


class InvalidSigningKeyError(ValueError):
    pass


@dataclass(frozen=True)
class SigningKey:
    private_key: RSAPrivateKey
    public_key: RSAPublicKey
    # Sent in each token's header so verifiers can pick the matching key from the JWKS, which is
    # what makes rotating keys possible without downtime.
    kid: str

    def public_jwk(self) -> dict[str, Any]:
        jwk = RSAAlgorithm.to_jwk(self.public_key, as_dict=True)
        return {**jwk, "kid": self.kid, "use": "sig", "alg": ALGORITHM}


def load_signing_key(pem: str) -> SigningKey:
    try:
        private_key = load_pem_private_key(pem.encode(), password=None)
    except (ValueError, TypeError) as error:
        raise InvalidSigningKeyError("JWT private key is not an unencrypted PEM key") from error

    if not isinstance(private_key, RSAPrivateKey):
        raise InvalidSigningKeyError("JWT private key must be an RSA key")
    if private_key.key_size < MIN_KEY_SIZE:
        raise InvalidSigningKeyError(f"JWT private key must be at least {MIN_KEY_SIZE} bits")

    public_key = private_key.public_key()
    return SigningKey(private_key=private_key, public_key=public_key, kid=_thumbprint(public_key))


def _thumbprint(public_key: RSAPublicKey) -> str:
    # RFC 7638 JWK thumbprint: SHA-256 over the required members in lexicographic order, so the
    # same key always gets the same kid.
    jwk = RSAAlgorithm.to_jwk(public_key, as_dict=True)
    canonical = json.dumps(
        {"e": jwk["e"], "kty": jwk["kty"], "n": jwk["n"]},
        separators=(",", ":"),
        sort_keys=True,
    )
    digest = hashlib.sha256(canonical.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


@lru_cache
def get_signing_key() -> SigningKey:
    # Parsed once per process; tests clear this cache together with the settings cache.
    return load_signing_key(get_settings().private_key_pem())
