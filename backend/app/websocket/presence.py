import json
import hashlib
from uuid import UUID
from datetime import datetime, timezone

import redis.asyncio as aioredis

from app.domain.models import User
from app.config import settings

PRESENCE_TTL = 30


def _user_color(user_id: UUID) -> str:
    COLORS = [
        "#E57373", "#F06292", "#BA68C8", "#7986CB",
        "#4FC3F7", "#4DB6AC", "#81C784", "#FFD54F",
        "#FF8A65", "#A1887F",
    ]
    
    index = int(hashlib.md5(str(user_id).encode()).hexdigest(), 16) % len(COLORS)
    return COLORS[index]


class PresenceService:
    
    def __init__(self, redis: aioredis.Redis):
        self.redis = redis
        
    
    def _key(self, document_id: UUID) -> str:
        return f"presence:{document_id}"
    
    async def join(self, document_id: UUID, user: User):
        
        data = {
            "user_id": str(user.id),
            "name": user.name,
            "color": _user_color(user.id),
            "cursor_position": None,
            "last_seen": datetime.now(timezone.utc).isoformat()
        }
        
        key = self._key(document_id)
        await self.redis.hset(key, str(user.id), json.dumps(data))
        await self.redis.expire(key, PRESENCE_TTL)
        
    
    async def leave(self, document_id: UUID, user_id: UUID):
        key = self._key(document_id)
        await self.redis.hdel(key, str(user_id))
        
        
    async def refresh(self, document_id: UUID, user_id: UUID):
        key = self._key(document_id)
        raw = await self.redis.hget(key, str(user_id))
        
        if raw:
            data = json.loads(raw)
            data["last_seen"] = datetime.now(timezone.utc).isoformat()
            await self.redis.hset(key, str(user_id), json.dumps(data))
            
        await self.redis.expire(key, PRESENCE_TTL)
        
        
    async def update_cursor(self, document_id: UUID, user_id: UUID, position: int):
        key = self._key(document_id)
        raw = await self.redis.hget(key, str(user_id))
        if raw:
            data = json.loads(raw)
            data["cursor_position"] = position
            data["last_seen"] = datetime.now(timezone.utc).isoformat()
            await self.redis.hset(key, str(user_id), json.dumps(data))
            
        await self.redis.expire(key, PRESENCE_TTL)
        
        
    async def get_all(self, document_id: UUID) -> list[dict]:
        key = self._key(document_id)
        entries = await self.redis.hgetall(key)
        return [json.loads(v) for v in entries.values()]
            