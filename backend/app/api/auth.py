from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, EmailStr
from app.services.auth_service import AuthService
from app.repositories.user_repo import PostgresUserRepository
from app.domain.errors import AuthError, UserAlreadyExists

router = APIRouter(
    prefix="/api/auth",
    tags=["auth"]
)

class RegisterRequest(BaseModel):
    email: EmailStr
    name: str
    password: str
    
class LoginRequest(BaseModel):
    email: EmailStr
    password: str
    
class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    
def get_auth_service(request: Request) -> AuthService:
    user_repo = PostgresUserRepository(request.app.state.db)
    return AuthService(user_repo)

@router.post("/register", status_code=201)
async def register(body: RegisterRequest, request: Request):
    service = get_auth_service(request)
    try:
        user = await service.register(
            email=body.email,
            name=body.name,
            password=body.password
        )
        
        return {
            "id": str(user.id),
            "email": user.email,
            "name": user.name
        }
        
    except UserAlreadyExists as e:
        raise HTTPException(status_code=409, detail=str(e))
    
@router.post("/login")
async def login(body: LoginRequest, request: Request):
    service = get_auth_service(request)
    try:
        token = await service.login(
            email=body.email,
            password=body.password
        )
        return TokenResponse(access_token=token)
    except AuthError as e:
        raise HTTPException(status_code=401, detail=str(e))