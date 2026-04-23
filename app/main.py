from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.database import Base, engine
from app.redis_client import close_redis
from app.routers import health, products


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    await close_redis()
    await engine.dispose()


app = FastAPI(title="Ecommerce API", lifespan=lifespan)
app.include_router(health.router)
app.include_router(products.router)


@app.get("/")
async def root() -> dict[str, str]:
    return {"service": "ecommerce-api", "docs": "/docs"}
