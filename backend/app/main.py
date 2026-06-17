from contextlib import asynccontextmanager
from fastapi import FastAPI
from app.infrastructure.database import create_pool, run_migrations
from app.infrastructure.redis import create_redis

from app.api.auth import router as auth_router

@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.db = await create_pool()
    await run_migrations(app.state.db)
    app.state.redis = await create_redis()
    print("DB and Redis initialized...")
    yield
    await app.state.db.close()
    await app.state.redis.aclose()
    print("Shutting down...")
    
app = FastAPI(
    title = "Docify",
    lifespan = lifespan
)

app.include_router(auth_router)

from app.dependencies import get_current_user
from app.domain.models import User
from fastapi import Depends

@app.get("/api/me")
async def me(current_user: User = Depends(get_current_user)):
    return {"id": str(current_user.id), "email": current_user.email}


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