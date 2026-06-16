from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    DATABASE_URL: str
    REDIS_URL: str
    JWT_SECRET: str
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRY_MINUTES: int = 60
    SNAPSHOT_INTERVAL: int = 100
    PERMISSION_CACHE_TTL: int = 30
    
    class Config:
        env_file = ".env"
        
settings = Settings()