from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import field_validator
from typing import Literal
from app.origin import canonical_origin

class Settings(BaseSettings):
    app_name: str = "GhuptaChara"
    database_url: str = "sqlite:///./ghuptachara.db"
    access_token: str = ""
    auth_mode: Literal["legacy", "accounts"] = "legacy"
    production: bool = False
    public_origin: str = ""

    @field_validator("public_origin")
    @classmethod
    def validate_public_origin(cls, value):
        if not value:
            return ""
        origin = canonical_origin(value, configuration=True)
        if not origin.startswith("https://"):
            raise ValueError("GC_PUBLIC_ORIGIN must be an HTTPS origin")
        return origin
    model_config = SettingsConfigDict(env_prefix="GC_", env_file=".env", extra="ignore")

settings = Settings()
