from fastapi import FastAPI

app = FastAPI(title="FINRAG API", version="0.1.0")


@app.get("/health", tags=["health"])
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "finrag-api"}


@app.get("/ready", tags=["health"])
async def ready() -> dict[str, str]:
    # Dependency checks will be added when database and vector services are wired.
    return {"status": "not-configured", "service": "finrag-api"}
