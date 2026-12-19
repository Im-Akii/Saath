from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parent.parent / ".env", extra="ignore"
    )

    supabase_url: str
    database_url: str
    supabase_jwt_secret: str = ""
    cors_origins: str = "http://localhost:5173"
    bolna_api_key: str = ""
    bolna_agent_id: str = ""
    # Shared with Bolna so that only its agent can use /tools and /webhooks. Empty = all refused.
    bolna_tool_secret: str = ""
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_whatsapp_from: str = ""
    # One number for the whole server, so run it for one caregiver only while alerts are on.
    caregiver_whatsapp_to: str = ""

    @property
    def issuer(self) -> str:
        return f"{self.supabase_url.rstrip('/')}/auth/v1"

    @property
    def jwks_url(self) -> str:
        return f"{self.issuer}/.well-known/jwks.json"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # values come from the environment
