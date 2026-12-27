from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./twiggy.db"
    auth_secret: str = "dev-secret-change-me"
    token_expire_minutes: int = 60 * 24 * 7

    delivery_fee: float = 30.0
    confirmation_ttl_minutes: int = 10
    high_value_limit: float = 2000.0
    order_step_seconds: int = 15

    cors_origins: str = "*"

    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    mcp_base_url: str = "http://127.0.0.1:8000"

    @property
    def cors_origin_list(self) -> list[str]:
        if self.cors_origins.strip() == "*":
            return ["*"]
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def sqlalchemy_url(self) -> str:
        url = self.database_url
        # Render and some hosts give postgres:// URLs. SQLAlchemy needs postgresql://.
        if url.startswith("postgres://"):
            url = "postgresql://" + url[len("postgres://"):]
        # Use the psycopg (v3) driver when a plain postgresql:// URL is given,
        # since that is the driver we ship in requirements.txt.
        if url.startswith("postgresql://") and "+" not in url.split("://", 1)[0]:
            url = "postgresql+psycopg://" + url[len("postgresql://"):]
        return url


@lru_cache
def get_settings() -> Settings:
    return Settings()
