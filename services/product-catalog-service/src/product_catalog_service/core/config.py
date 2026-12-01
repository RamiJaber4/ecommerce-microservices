from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str

    # Access tokens are issued by the User Service. This service only verifies them, with the
    # public keys the User Service publishes, so it holds no signing secret (ADR 002).
    jwks_url: str
    jwt_issuer: str = "user-service"
    jwt_audience: str = "ecommerce"
    # How long fetched keys are reused before the JWKS is downloaded again.
    jwks_cache_seconds: int = Field(default=300, gt=0)


@lru_cache
def get_settings() -> Settings:
    return Settings()
