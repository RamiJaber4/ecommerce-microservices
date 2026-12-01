from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str

    # RS256: this service signs with the private key; every other service verifies with the
    # public key (served at /.well-known/jwks.json) and so can never mint a token itself.
    # Give the PEM inline (JWT_PRIVATE_KEY, "\n" escapes allowed) or as a file path
    # (JWT_PRIVATE_KEY_FILE) - exactly one of them.
    jwt_private_key: SecretStr | None = None
    jwt_private_key_file: Path | None = None
    jwt_issuer: str = "user-service"
    jwt_audience: str = "ecommerce"
    access_token_expire_minutes: int = Field(default=30, gt=0)

    @model_validator(mode="after")
    def _exactly_one_private_key_source(self) -> "Settings":
        if (self.jwt_private_key is None) == (self.jwt_private_key_file is None):
            raise ValueError("Set exactly one of JWT_PRIVATE_KEY or JWT_PRIVATE_KEY_FILE")
        return self

    def private_key_pem(self) -> str:
        if self.jwt_private_key_file is not None:
            return self.jwt_private_key_file.read_text()
        # Single-line env vars (CI secrets, docker -e) cannot hold real newlines.
        return self.jwt_private_key.get_secret_value().replace("\\n", "\n")


@lru_cache
def get_settings() -> Settings:
    return Settings()
