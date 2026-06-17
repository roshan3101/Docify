from uuid import UUID

from app.domain.models import Document, Permission, Role
from app.domain.errors import DocumentNotFound, PermissionDenied
from backend.app.repositories.permission_repo import PostgresPermissionRepository
from backend.app.repositories.document_repo import PostgresDocumentRepository


class DocumentService:
    
    def __init__(
        self, 
        document_repo: PostgresDocumentRepository,
        permission_repo: PostgresPermissionRepository
    ): 
        
        self.document_repo = document_repo
        self.permission_repo = permission_repo
        
    
    async def create(self, owner_id: UUID, title: str) -> Document:
        document = await self.document_repo.create(title, owner_id)
        await self.permission_repo.grant(
            document_id=document.id,
            user_id=owner_id,
            role=Role.OWNER,
            granted_by=owner_id
        )
        
        return document
    
    
    async def get(self, document_id: UUID, requester_id: UUID) -> Document:
        await self._require_any_role(document_id, requester_id)
        document = await self.document_repo.get_by_id(document_id)
        
        if not document:
            raise DocumentNotFound(f"Document {document_id} not found")
        
        return document
    
    async def list_for_user(self, user_id: UUID) -> list[Document]:
        return await self.document_repo.list_for_user(user_id)
    
    async def rename(self, document_id: UUID, title: str, requester_id: UUID) -> Document:
        await self._require_role(document_id, requester_id, [Role.OWNER, Role.EDITOR])
        return await self.document_repo.update_title(document_id, title)
    
    async def delete(self, document_id: UUID, requester_id: UUID):
        await self._require_role(document_id, requester_id, [Role.OWNER])
        await self.document_repo.soft_delete(document_id)
        
    async def share(self, document_id: UUID, target_user_id: UUID, role: Role, requester_id: UUID) -> Permission:
        await self._require_role(document_id, requester_id, [Role.OWNER])
        return await self.permission_repo.grant(document_id, target_user_id, role, requester_id)
    
    async def revoke(self, document_id: UUID, target_user_id: UUID, requester_id: UUID):
        await self._require_role(document_id, requester_id, [Role.OWNER])
        await self.permission_repo.revoke(document_id, target_user_id)
        
    async def list_permissions(self, document_id: UUID, requester_id: UUID) -> list[Permission]:
        await self._require_any_role(document_id, requester_id)
        return await self.permission_repo.list_for_document(document_id)
    
    async def _require_any_role(self, document_id: UUID, user_id: UUID):
        role = await self.permission_repo.get_role(document_id, user_id)
        if not role:
            raise PermissionDenied("Access denied")
        
    async def _require_role(self, document_id: UUID, user_id: UUID, allowed: list[Role]):
        role = await self.permission_repo.get_role(document_id, user_id)
        if not role or role not in allowed:
            raise PermissionDenied("Insufficient permissions")