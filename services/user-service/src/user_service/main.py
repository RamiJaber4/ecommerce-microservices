from fastapi import FastAPI

from user_service.authentication.router import router as authentication_router
from user_service.users.profile.router import router as profile_router
from user_service.users.registration.router import router as registration_router

app = FastAPI(title="User Service")

app.include_router(registration_router)
app.include_router(authentication_router)
app.include_router(profile_router)
