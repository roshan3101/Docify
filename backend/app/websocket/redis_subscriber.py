import asyncio
import json
from uuid import UUID

import redis.asyncio as aioredis

from app.websocket.connection_manager import ConnectionManager


class RedisSubscriber:
    
    def __init__(self, redis: aioredis.Redis, manager: ConnectionManager):
        self.redis = redis
        self.manager = manager
        self._subscribed_docs: set[str] = set()
        self._pubsub = None
        self._task: asyncio.Task | None = None
        
    
    async def start(self):
        self._pubsub = self.redis.pubsub()
        self._task = asyncio.create_task(self._listen())
        
    async def stop(self):
        if self._task:
            self._task.cancel()
            
        if self._pubsub:
            await self._pubsub.close()
            
    
    async def subscribe(self, document_id: UUID):
        channel = f"doc:{document_id}"
        if channel not in self._subscribed_docs:
            await self._pubsub.subscribe(channel)
            self._subscribed_docs.add(channel)
            
            
    async def unsubscribe(self, document_id: UUID):
        channel = f"doc:{document_id}"
        if channel in self._subscribed_docs:
            await self._pubsub.unsubscribe(channel)
            self._subscribed_docs.discard(channel)
            
            
    async def publish(self, document_id: UUID, message: dict):
        channel = f"doc:{document_id}"
        await self.redis.publish(channel, json.dumps(message))
        
    
    async def _listen(self):
        async for raw in self._pubsub.listen():
            if raw["type"] != "message":
                continue
            try:
                channel: str = raw["channel"]
                doc_id_str = channel.split(":", 1)[1]
                document_id = UUID(doc_id_str)
                message = json.loads(raw["data"])
                await self.manager.broadcast(document_id, message)
                
            except Exception:
                continue