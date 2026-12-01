from fastapi import FastAPI

from product_catalog_service.categories.router import router as categories_router
from product_catalog_service.inventory.router import router as inventory_router
from product_catalog_service.products.router import router as products_router
from product_catalog_service.reservations.router import router as reservations_router

app = FastAPI(title="Product Catalog Service")

app.include_router(categories_router)
app.include_router(products_router)
app.include_router(inventory_router)
app.include_router(reservations_router)


@app.get("/health", tags=["Health"])
def health() -> dict[str, str]:
    # Liveness only: it does not touch the database, so a slow database does not get the
    # container restarted.
    return {"status": "ok"}
