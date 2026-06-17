import asyncio
from uuid import UUID
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Query

from app.services.undo_service import UndoService, UndoError
from app.websocket.connection_manager import ConnectionManager
from app.websocket.redis_subscriber import RedisSubscriber
from app.websocket.presence import PresenceService
from app.services.auth_service import AuthService
from app.services.snapshot_service import SnapshotService
from app.repositories.user_repo import PostgresUserRepository
from app.repositories.permission_repo import PostgresPermissionRepository
from app.repositories.event_repo import EventRepository
from app.factories.operation_factory import OperationFactory, UnknownOperationError
from app.ot.rich_text_ot import RichTextOTStrategy
from app.domain.errors import AuthError, UserNotFound
from app.domain.models import Role, User


router = APIRouter()
manager = ConnectionManager()
ot_strategy = RichTextOTStrategy()

HEARTBEAT_INTERVAL = 30
PONG_TIMEOUT = 10


async def _get_next_sequence(redis, document_id: UUID) -> int:
    return await redis.incr(f"doc:seq:{document_id}")


async def _heartbeat_loop(websocket: WebSocket, presence: PresenceService, document_id: UUID, user_id: UUID):
    try:
        while True:
            await asyncio.sleep(HEARTBEAT_INTERVAL)
            await websocket.send_json({"type": "PING"})
            await presence.refresh(document_id, user_id)
    except Exception:
        pass


@router.websocket("/ws/{document_id}")
async def websocket_endpoint(
    websocket: WebSocket,
    document_id: UUID,
    token: str = Query(...)
):
    db = websocket.app.state.db
    redis = websocket.app.state.redis
    subscriber: RedisSubscriber = websocket.app.state.subscriber
    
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
    if manager.is_first_connection(document_id):
        await subscriber.subscribe(document_id)
        
    presence = PresenceService(redis)
    event_repo = EventRepository(db)
    snapshot_service = SnapshotService(db, event_repo)
    undo_service = UndoService(event_repo)
    
    try:
        content, latest_seq = await snapshot_service.rebuild_content(document_id)
        await websocket.send_json({
            "type": "INIT",
            "payload": {
                "content": content,
                "sequence_number": latest_seq
            }
        })
    except Exception:
        await websocket.close(code=4500, reason="Failed to load document")
        manager.disconnect(document_id, websocket)
        return
    
    
    await presence.join(document_id, user)
    all_presence = await presence.get_all(document_id)
    await websocket.send_json({
        "type": "PRESENCE_STATE",
        "payload": all_presence
    })
    await subscriber.publish(document_id, {
        "type": "PRESENCE_JOINED",
        "payload": {
            "user_id": str(user.id),
            "name": user.name
        }
    })
    
    heartbeat_task = asyncio.create_task(
        _heartbeat_loop(websocket, presence, document_id, user.id)
    )
    
    try:
        while True:
            raw = await websocket.receive_json()
            msg_type = raw.get("type", "").upper()

            # --- Ephemeral messages: no persist, no broadcast via event log ---
            if msg_type == "PONG":
                await presence.refresh(document_id, user.id)
                continue

            if msg_type == "HEARTBEAT":
                await presence.refresh(document_id, user.id)
                continue

            if msg_type == "CURSOR_UPDATE":
                position = raw.get("payload", {}).get("position")
                if position is not None:
                    await presence.update_cursor(document_id, user.id, position)
                    await subscriber.publish(document_id, {
                        "type": "CURSOR_UPDATE",
                        "payload": {"user_id": str(user.id), "position": position},
                    })
                continue

            if msg_type == "LEAVE":
                break

            # --- All remaining messages mutate document state ---
            if role == Role.VIEWER:
                await websocket.send_json({
                    "type": "ERROR",
                    "payload": {"message": "Read-only access"},
                })
                continue

            # Resolve command from message type
            command = None
            client_seq = raw.get("client_seq", 0)

            if msg_type == "UNDO":
                target_seq = raw.get("payload", {}).get("target_seq")
                if target_seq is None:
                    await websocket.send_json({
                        "type": "ERROR",
                        "payload": {"message": "UNDO requires payload.target_seq"},
                    })
                    continue
                try:
                    command = await undo_service.compute_undo(document_id, target_seq)
                except UndoError as e:
                    await websocket.send_json({
                        "type": "ERROR", "payload": {"message": str(e)},
                    })
                    continue

            elif msg_type == "REDO":
                target_seq = raw.get("payload", {}).get("target_seq")
                if target_seq is None:
                    await websocket.send_json({
                        "type": "ERROR",
                        "payload": {"message": "REDO requires payload.target_seq"},
                    })
                    continue
                try:
                    command = await undo_service.compute_redo(document_id, target_seq)
                except UndoError as e:
                    await websocket.send_json({
                        "type": "ERROR", "payload": {"message": str(e)},
                    })
                    continue

            else:
                try:
                    command = OperationFactory.create(raw)
                except (UnknownOperationError, ValueError) as e:
                    await websocket.send_json({
                        "type": "ERROR", "payload": {"message": str(e)},
                    })
                    continue

            # --- Shared persist + broadcast pipeline for OP / UNDO / REDO ---
            current_content, server_seq = await snapshot_service.rebuild_content(document_id)
            ops_since = await event_repo.get_since(document_id, after_sequence=client_seq)
            for missed_event in ops_since:
                missed_raw = {
                    "type": missed_event.operation_type,
                    "payload": missed_event.operation_payload,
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
                    "payload": {"sequence_number": server_seq},
                })
                continue

            sequence_number = await _get_next_sequence(redis, document_id)
            await event_repo.append(document_id, user.id, command, client_seq, sequence_number)

            new_content = command.execute(current_content)
            await snapshot_service.maybe_snapshot(
                document_id, sequence_number, new_content, user.id
            )

            await websocket.send_json({
                "type": "ACK",
                "payload": {"sequence_number": sequence_number},
            })

            await subscriber.publish(document_id, {
                "type": "OP",
                "payload": {
                    "operation_type": command.operation_type,
                    "operation_payload": command.to_payload(),
                    "sequence_number": sequence_number,
                    "user_id": str(user.id),
                },
            })

    except WebSocketDisconnect:
        pass
    finally:
        heartbeat_task.cancel()
        await presence.leave(document_id, user.id)
        manager.disconnect(document_id, websocket)
        if manager.is_last_connection(document_id):
            await subscriber.unsubscribe(document_id)
        await subscriber.publish(document_id, {
            "type": "PRESENCE_LEFT",
            "payload": {
                "user_id": str(user.id)
            }
        })
