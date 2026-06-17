from uuid import UUID
from fastapi import APIRouter, HTTPException, Depends, Request
from pydantic import BaseModel
from app.domain.models import User, Role
from app.domain.errors import DocumentNotFound, PermissionDenied
from app.dependencies import get_current_user
from app.services.document_service import DocumentService
from app.repositories.document_repo import PostgresDocumentRepository
from app.repositories.permission_repo import PostgresPermissionRepository


router = APIRouter(
    prefix="/api/documents",
    tags=["documents"]
)


class CreateDocumentRequest(BaseModel):
    title: str = "Untitled"
    

class RenameDocumentRequest(BaseModel):
    title: str
    
class ShareDocumentRequest(BaseModel):
    user_id: UUID
    role: Role
    

def get_document_service(request: Request) -> DocumentService:
    document_repo = PostgresDocumentRepository(request.app.state.db)
    permission_repo = PostgresPermissionRepository(request.app.state.db, request.app.state.redis)
    return DocumentService(document_repo, permission_repo)


@router.get("")
async def list_documents(
    request: Request,
    current_user: User = Depends(get_current_user)
):
    service = get_document_service(request)
    docs = await service.list_for_user(current_user.id)
    return [{"id": str(d.id), "title": d.title, "updated_at": d.updated_at} for d in docs]


@router.post("", status_code=201)
async def create_document(
    body: CreateDocumentRequest,
    request: Request,
    current_user: User = Depends(get_current_user)
):
    service = get_document_service(request)
    doc = await service.create(body.title, current_user.id)
    return {"id": str(doc.id), "title": doc.title, "updated_at": doc.updated_at}


@router.get("/{document_id}")
async def get_document(
    document_id: UUID,
    request: Request,
    current_user: User = Depends(get_current_user)
):
    service = get_document_service(request)
    try:
        doc = await service.get(document_id, current_user.id)
        return {"id": str(doc.id), "title": doc.title, "updated_at": doc.updated_at}
    except DocumentNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PermissionDenied as e:
        raise HTTPException(status_code=403, detail=str(e))
    
    
@router.put("/{document_id}/title")
async def rename_document(
    document_id: UUID,
    body: RenameDocumentRequest,
    request: Request,
    current_user: User = Depends(get_current_user)
):
    service = get_document_service(request)
    try:
        doc = await service.rename(document_id, body.title, current_user.id)
        return {"id": str(doc.id), "title": doc.title}
    except PermissionDenied as e:
        raise HTTPException(status_code=403, detail=str(e))
    
    
@router.delete("/{document_id}", status_code=204)
async def delete_document(
    document_id: UUID,
    request: Request,
    current_user: User = Depends(get_current_user)
):
    service = get_document_service(request)
    try:
        await service.delete(document_id, current_user.id)
    except PermissionDenied as e:
        raise HTTPException(status_code=403, detail=str(e))
    

@router.post("/{document_id}/permissions", status_code=201)
async def share_document(
    document_id: UUID,
    body: ShareDocumentRequest,
    request: Request,
    current_user: User = Depends(get_current_user)
):
    service = get_document_service(request)
    try:
        perm = await service.share(document_id, body.user_id, body.role, current_user.id)
        return {"user_id": str(perm.user_id), "role": perm.role}
    except PermissionDenied as e:
        raise HTTPException(status_code=403, detail=str(e))
    
    
@router.get("/{document_id}/permissions")
async def list_permissions(
    document_id: UUID,
    request: Request,
    current_user: User = Depends(get_current_user)
):
    service = get_document_service(request)
    try:
        perms = await service.list_permissions(document_id, current_user.id)
        return [{"user_id": str(p.user_id), "role": p.role} for p in perms]
    except PermissionDenied as e:
        raise HTTPException(status_code=403, detail=str(e))
    
    
@router.delete("/{document_id}/permissions/{user_id}", status_code=204)
async def revoke_permission(
    document_id: UUID,
    user_id: UUID,
    request: Request,
    current_user: User = Depends(get_current_user)
):
    service = get_document_service(request)
    try:
        await service.revoke(document_id, user_id, current_user.id)
    except PermissionDenied as e:
        raise HTTPException(status_code=403, detail=str(e))