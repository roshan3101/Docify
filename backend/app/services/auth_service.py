from datetime import datetime, timedelta
from uuid import UUID
import bcrypt
from jose import jwt, JWTError

from app.config import settings
from app.domain.models import User
from app.domain.errors import AuthError, UserAlreadyExists, UserNotFound
from app.repositories.base import UserRepositoryBase


class AuthService:
    
    def __init__(self, user_repo: UserRepositoryBase):
        self.user_repo = user_repo
        
        
    async def register(self, email: str, name: str, password: str) -> User:
        
        existing = await self.user_repo.get_by_email(email)
        if existing:
            raise UserAlreadyExists(f"Email already in use: {email}")
        
        password_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
        return await self.user_repo.create(email, name, password_hash)
    
    
    async def login(self, email:str, password: str) -> str:
        user = await self.user_repo.get_by_email(email)
        if not user:
            raise AuthError("Invalid credentials")
        
        if not bcrypt.checkpw(password.encode(), user.password_hash.encode()):
            raise AuthError("Invalid credentials")
        
        return self._issue_token(user)
    
    
    async def get_user_from_token(self, token: str) -> User:
        
        try:
            payload = jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
            user_id = payload.get("sub")
            if not user_id:
                raise AuthError("Invalid token")
            
        except JWTError:
            raise AuthError("Invalid token")
        
        user = await self.user_repo.get_by_id(UUID(user_id))
        if not user:
            raise UserNotFound("User not found")
        
        return user
    
    
    def _issue_token(self, user: User) -> str:
        expire = datetime.utcnow() + timedelta(minutes=settings.JWT_EXPIRY_MINUTES)
        payload = {
            "sub": str(user.id),
            "email": user.email,
            "exp": expire,
        }
        
        return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)
        