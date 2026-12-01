import hmac
from typing import Annotated

from fastapi import Depends, HTTPException, Security, status
from fastapi.security import APIKeyHeader

from product_catalog_service.core.config import get_settings

internal_api_key_header = APIKeyHeader(name="X-Internal-Api-Key", auto_error=False)


def require_internal_caller(
    api_key: Annotated[str | None, Security(internal_api_key_header)],
) -> None:
    """Guards service-to-service endpoints. In a deployment they are also kept off the public
    gateway; once orders flow over the message broker they are replaced by its consumers."""
    expected = get_settings().internal_api_key.get_secret_value()
    # Constant-time comparison, so response timing does not leak how much of a guess matched.
    if api_key is None or not hmac.compare_digest(api_key.encode(), expected.encode()):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing internal API key",
        )


InternalCaller = Annotated[None, Depends(require_internal_caller)]
