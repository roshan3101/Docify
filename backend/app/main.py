from contextlib import asynccontextmanager
from fastapi import FastAPI
from app.infrastructure.database import create_pool, run_migrations
from app.infrastructure.redis import create_redis

from app.api.auth import router as auth_router
from app.api.documents import router as document_router
from app.api.ws import router as ws_router, manager
from app.api.history import router as history_router
from app.websocket.redis_subscriber import RedisSubscriber

@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.db = await create_pool()
    await run_migrations(app.state.db)
    app.state.redis = await create_redis()
    subscriber = RedisSubscriber(app.state.redis, manager)
    await subscriber.start()
    app.state.subscriber = subscriber
    print("DB, Redis and RedisSubscriber initialized...")
    yield
    await subscriber.stop()
    await app.state.db.close()
    await app.state.redis.aclose()
    print("Shutting down...")
    
app = FastAPI(
    title = "Docify",
    lifespan = lifespan
)

app.include_router(auth_router)
app.include_router(document_router)
app.include_router(ws_router)
app.include_router(history_router)

@app.get("/")
async def health():
    async with app.state.db.acquire() as conn:
        await conn.fetchval("SELECT 1")
    await app.state.redis.ping()
    return {
        "status": "ok",
        "db": "connected",
        "redis": "connected",
        "message": "Docify is running"
    }