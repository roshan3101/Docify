import os
import uuid
import asyncpg
from app.config import settings


async def _init_connection(conn):
    await conn.set_type_codec(
        "uuid",
        encoder=lambda x: str(x),
        decoder=lambda x: uuid.UUID(x),
        schema="pg_catalog",
        format="text",
    )

async def run_migrations(pool: asyncpg.Pool):
    migrations_dir = os.path.join(os.path.dirname(__file__), "..", "..", "migrations")
    migrations_dir = os.path.abspath(migrations_dir)
    
    async with pool.acquire() as conn:
        await conn.execute("""
                CREATE TABLE IF NOT EXISTS _migrations (
                    filename TEXT PRIMARY KEY,
                    applied_at TIMESTAMPTZ DEFAULT now()
                )
        """)
        
        files = sorted(f for f in os.listdir(migrations_dir) if f.endswith(".sql"))
        
        for filename in files:
            already_applied = await conn.fetchval(
                "SELECT filename FROM _migrations WHERE filename = $1", filename
            )
            
            if already_applied:
                continue
            
            filepath = os.path.join(migrations_dir, filename)
            with open(filepath) as f:
                sql = f.read()
                
            await conn.execute(sql)
            await conn.execute(
                "INSERT INTO _migrations (filename) VALUES ($1)", filename
            )
            
            print(f"Applied migration: {filename}")

async def create_pool() -> asyncpg.Pool:
    return await asyncpg.create_pool(
        settings.DATABASE_URL,
        init=_init_connection,
    )