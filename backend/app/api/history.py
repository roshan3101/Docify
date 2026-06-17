from uuid import UUID
from fastapi import APIRouter, HTTPException, Depends, Request, Query

from app.domain.models import User
from app.dependencies import get_current_user
from app.repositories.event_repo import EventRepository
from app.repositories.permission_repo import PostgresPermissionRepository
from app.services.snapshot_service import SnapshotService


router = APIRouter(
    prefix="/api/documents",
    tags=["history"]
)


def get_repos(request: Request):
    event_repo = EventRepository(request.app.state.db)
    permission_repo = PostgresPermissionRepository(
        request.app.state.db,
        request.app.state.redis
    )
    
    snapshot_service = SnapshotService(
        request.app.state.db,
        event_repo
    )
    
    return event_repo, permission_repo, snapshot_service


@router.get("/{document_id}/history")
async def list_history(
    document_id: UUID,
    request: Request,
    after: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    current_user: User = Depends(get_current_user)
) :
    
    event_repo, permission_repo, _ = get_repos(request)
    
    role = await permission_repo.get_role(document_id, current_user.id)
    if not role:
        raise HTTPException(status_code=403, detail="Access denied")
    
    events = await event_repo.get_since(document_id, after_sequence=after)
    page = events[:limit]
    
    return [
        {
            "sequence_number": e.sequence_number,
            "operation_type": e.operation_type,
            "operation_payload": e.operation_payload,
            "user_id": str(e.user_id),
            "created_at": e.created_at
        }
        for e in page
    ]
    
    
@router.get("/{document_id}/history/{sequence_number}")
async def get_document_at_version(
    document_id: UUID,
    sequence_number: int,
    request: Request,
    current_user: User = Depends(get_current_user)
):
    
    event_repo, permission_repo, snapshot_service = get_repos(request)
    
    role = await permission_repo.get_role(document_id, current_user.id)
    if not role:
        raise HTTPException(status_code=403, detail="Access denied")
    
    latest_seq = await event_repo.get_latest_sequence(document_id)
    if sequence_number > latest_seq:
        raise HTTPException(
            status_code=404,
            detail=f"Sequence {sequence_number} does not exist. Latest is {latest_seq}."
        )
        
    content, actual_seq = await snapshot_service.rebuild_content(
        document_id,
        up_to_sequence=sequence_number
    )
    
    
    return {
        "document_id": str(document_id),
        "sequence_number": actual_seq,
        "content": content
    }