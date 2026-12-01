from fastapi import FastAPI

app = FastAPI(title="Product Catalog Service")


@app.get("/health", tags=["Health"])
def health() -> dict[str, str]:
    # Liveness only: it does not touch the database, so a slow database does not get the
    # container restarted.
    return {"status": "ok"}
