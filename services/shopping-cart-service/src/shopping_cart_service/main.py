from fastapi import FastAPI

from shopping_cart_service.cart.router import router as cart_router

app = FastAPI(title="Shopping Cart Service")

app.include_router(cart_router)


@app.get("/health", tags=["Health"])
def health() -> dict[str, str]:
    # Liveness only: it touches neither the database nor the catalog.
    return {"status": "ok"}
