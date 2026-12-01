from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str

    # Access tokens are issued by the User Service and verified here with its public keys.
    jwks_url: str
    jwt_issuer: str = "user-service"
    jwt_audience: str = "ecommerce"
    jwks_cache_seconds: int = Field(default=300, gt=0)

    # Base URL of the Product Catalog Service, e.g. http://product-catalog-service:8000.
    catalog_url: str
    # Short on purpose: a slow catalog must not make every cart request slow. When it does not
    # answer in time, the cart is still shown, just without prices (see CartService).
    catalog_timeout_seconds: float = Field(default=2.0, gt=0)


@lru_cache
def get_settings() -> Settings:
    return Settings()
