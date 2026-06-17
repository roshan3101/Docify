from uuid import UUID
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Query
from fastapi.websockets import WebSocketState

from app.websocket.connection_manager import ConnectionManager
from app.services.auth_service import AuthService
from app.services.snapshot_service import SnapshotService
from app.repositories.user_repo import PostgresUserRepository
from app.repositories.document_repo import PostgresDocumentRepository
from app.repositories.permission_repo import PostgresPermissionRepository
from app.repositories.event_repo import EventRepository
from app.factories.operation_factory import OperationFactory, UnknownOperationError
from app.ot.rich_text_ot import RichTextOTStrategy
from app.domain.errors import AuthError, UserNotFound, PermissionDenied
from app.domain.models import Role


router = APIRouter()
manager = ConnectionManager()
ot_strategy = RichTextOTStrategy()


@router.websocket("/ws/{document_id}")
async def websocket_endpoint(
    websocket: WebSocket,
    document_id: UUID,
    token: str = Query(...)
):
    
    db = websocket.app.state.db
    redis = websocket.app.state.redis
    
    user_repo = PostgresUserRepository(db)
    auth_service = AuthService(user_repo)
    
    try:
        user = await auth_service.get_user_from_token(token)
    except (AuthError, UserNotFound):
        await websocket.close(code=4001, reason="Unauthorized")
        return
    
    permission_repo = PostgresPermissionRepository(db, redis)
    role = await permission_repo.get_role(document_id, user.id)
    if not role:
        await websocket.close(code=4003, reason="Forbidden")
        return
    
    await manager.connect(document_id, websocket)
    
    event_repo = EventRepository(db)
    snapshot_service = SnapshotService(db, event_repo)
    
    
    try:
        content, latest_seq = await snapshot_service.rebuild_content(document_id)
        await websocket.send_json({
            "type": "INIT",
            "payload": {
                "content": content,
                "sequence_number": latest_seq
            }
        })
    except Exception as e:
        await websocket.close(code=4500, reason="Failed to load document")
        manager.disconnect(document_id, websocket)
        return
    
    
    try:
        while True:
            raw = await websocket.receive_json()
            
            if role == Role.VIEWER:
                await websocket.send_json({
                    "type": "ERROR",
                    "payload": {"message": "Read-only access"}
                })
                continue
            
            try:
                command = OperationFactory.create(raw)
            except (UnknownOperationError, ValueError) as e:
                await websocket.send_json({
                    "type": "ERROR",
                    "payload": {"message": str(e)}
                })
                continue
            
            client_seq = raw.get("client_seq", 0)
            
            current_content, server_seq = await snapshot_service.rebuild_content(document_id)
            
            
            ops_since = await event_repo.get_since(document_id, after_sequence=client_seq)
            for missed_event in ops_since:
                missed_raw = {
                    "type": missed_event.operation_type,
                    "payload": missed_event.operation_payload
                }
                
                try:
                    missed_cmd = OperationFactory.create(missed_raw)
                    command = ot_strategy.transform(command, missed_cmd)
                    if command is None:
                        break
                except Exception:
                    break
                
            if command is None:
                await websocket.send_json({
                    "type": "ACK",
                    "payload": {"sequence_number": server_seq}
                })
                continue
            
            event = await event_repo.append(document_id, user.id, command, client_seq)
            
            new_content = command.execute(current_content)
            await snapshot_service.maybe_snapshot(
                document_id, event.sequence_number, new_content, user.id
            )
            
            
            await websocket.send_json({
                "type": "ACK",
                "payload": {"sequence_number": event.sequence_number}
            })
            
            await manager.broadcast(
                document_id,
                {
                    "type": "OP",
                    "payload": {
                        "operation_type": command.operation_type,
                        "operation_payload": command.to_payload(),
                        "sequence_number": event.sequence_number,
                        "user_id": str(user.id)
                    }
                },
                exclude=websocket
            )
            
    except WebSocketDisconnect:
        manager.disconnect(document_id, websocket)