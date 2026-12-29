from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    app_name: str = "GhuptaChara"
    database_url: str = "sqlite:///./ghuptachara.db"
    access_token: str = ""
    production: bool = False
    model_config = SettingsConfigDict(env_prefix="GC_", env_file=".env", extra="ignore")

settings = Settings()
