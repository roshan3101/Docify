from fastapi import Depends, Request, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from app.services.auth_service import AuthService
from app.repositories.user_repo import PostgresUserRepository
from app.domain.models import User
from app.domain.errors import AuthError, UserNotFound


bearer_scheme = HTTPBearer()

def get_auth_service(request: Request) -> AuthService:
    user_repo = PostgresUserRepository(request.app.state.db)
    return AuthService(user_repo)


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme)
) -> User:
    
    service = get_auth_service(request)
    try:
        return await service.get_user_from_token(credentials.credentials)
    
    except (AuthError, UserNotFound):
        raise HTTPException(status_code=401, detail="Invalid or expired token")