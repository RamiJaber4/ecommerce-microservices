from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from user_service.authentication.jwks import router as jwks_router
from user_service.authentication.router import router as authentication_router
from user_service.core.keys import get_signing_key
from user_service.users.profile.router import router as profile_router
from user_service.users.registration.router import router as registration_router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # Load the signing key at startup so a missing or invalid key stops the service right away
    # instead of failing the first login.
    get_signing_key()
    yield


app = FastAPI(title="User Service", lifespan=lifespan)

app.include_router(registration_router)
app.include_router(authentication_router)
app.include_router(jwks_router)
app.include_router(profile_router)
