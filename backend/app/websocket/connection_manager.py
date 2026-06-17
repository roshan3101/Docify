from uuid import UUID
from fastapi import WebSocket


class ConnectionManager:
    
    def __init__(self):
        self._rooms: dict[str, list[WebSocket]] = {}
        
    async def connect(
        self,
        document_id: UUID,
        websocket: WebSocket
    ):
        
        await websocket.accept()
        key = str(document_id)
        if key not in self._rooms:
            self._rooms[key] = []
            
        self._rooms[key].append(websocket)
        
    
    def disconnect(
        self,
        document_id: UUID,
        websocket: WebSocket
    ):
        
        key = str(document_id)
        room = self._rooms.get(key, [])
        if websocket in room:
            room.remove(websocket)
        if not room:
            self._rooms.pop(key, None)
            
            
    async def broadcast(
        self,
        document_id: UUID,
        message: dict,
        exclude: WebSocket = None
    ):
        
        key = str(document_id)
        dead = []
        for ws in self._rooms.get(key, []):
            if ws is exclude:
                continue
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
                
        for ws in dead:
            self.disconnect(document_id, ws)
            
    
    def connection_count(self, document_id: UUID) -> int:
        key = str(document_id)
        return len(self._rooms.get(key, []))
    
    def is_first_connection(self, document_id: UUID) -> bool:
        return self.connection_count(document_id) == 1
    
    def is_last_connection(self, document_id: UUID) -> bool:
        return self.connection_count(document_id) == 0