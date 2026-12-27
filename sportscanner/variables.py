"""For fetching environment variables used across all modules"""

import os
from typing import Literal, Optional
from urllib.parse import urljoin

from pydantic import BaseModel, Field, HttpUrl
from pydantic_settings import BaseSettings, SettingsConfigDict
from rich import print

# Check for an environment variable to determine the environment
env_file = ".env" if os.getenv("ENV") == "prod" else ".dev.env"


class Settings(BaseSettings):
    DB_CONNECTION_STRING: str
    HTTPX_CLIENT_MAX_CONNECTIONS: int
    HTTPX_CLIENT_MAX_KEEPALIVE_CONNECTIONS: int
    HTTPX_CLIENT_TIMEOUT: float
    CRAWLER_MAX_CONCURRENT_REQUESTS_PER_PROVIDER: int = 20
    # Playtomic padel is switched off: the many Playtomic venues added recently
    # make the padel crawl so slow that it stalls and drags down the other
    # padel providers. Set PLAYTOMIC_PADEL_ENABLED=true to bring it back.
    PLAYTOMIC_PADEL_ENABLED: bool = False
    # ClubSpark reads the LTA's own public, unauthenticated availability endpoint
    # (clubspark.lta.org.uk GetVenueSessions - no login, cookie or token). It only
    # answers a UK residential IP and 403s from every data centre (GitHub Actions,
    # the AWS VPS), which also skip it via CRAWL_SKIP_PROVIDERS. Off right now
    # because no UK residential IP is available (owner travelling; the VPS is not in
    # the UK). Flip to True once there is a UK line or a UK residential egress.
    CLUBSPARK_ENABLED: bool = False
    # Comma-separated providers the pipeline leaves to another machine, e.g.
    # "matchi,playtomic". See pipeline.unless_skipped.
    CRAWL_SKIP_PROVIDERS: str = ""
    # Per-process database pool. The API keeps the default (5 total). Crawl jobs
    # set DB_POOL_SIZE=1, which holds no connection between reads and writes, so
    # they and the API stay under Aiven's 20-connection limit.
    DB_POOL_SIZE: int = 3
    DB_MAX_OVERFLOW: int = 2
    API_BASE_URL: Optional[str] = "http://localhost:8000/"
    CLOUD_FIRESTORE_CREDENTIALS_PATH: Optional[str]
    CLOUD_FIRESTORE_PROJECT_ID: Optional[str]
    FIRESTORE_USER_COLLECTION: Optional[str] = "users"
    JWT_SECRET: str
    JWT_ALGORITHM: str
    ENV: str
    KINDE_DOMAIN: str
    KINDE_CLIENT_ID: str
    # Comma-separated Kinde user ids allowed to post announcements to every
    # user's notification bell. Empty means nobody can.
    ADMIN_USER_IDS: str = ""
    # Valkey (Redis-protocol-compatible) cache for near-static lookups (postcode
    # geocoding, venues-within-radius). Optional — caching is skipped entirely if unset.
    VALKEY_URL: Optional[str] = None
    CACHE_TTL_SECONDS: int = 300
    # Search responses are cached for much less time than the near-static venue
    # lookups above: availability genuinely changes, just not faster than the
    # 15-40 minute crawl cadence. Short enough that a slot starting mid-window
    # is the only realistic form of staleness.
    SEARCH_CACHE_TTL_SECONDS: int = 30
    # Public API origin used in discovery links (no /mcp suffix).
    # Retain the environment variable name for deployment compatibility.
    MCP_PUBLIC_BASE_URL: str = "https://api.sportscanner.co.uk"
    # A2A Sportscanner Agent (sportscanner/agents/a2a). The LLM is reached
    # through an OpenAI-compatible API: OpenRouter (default) or OpenCode.
    # A2A_MODEL uses the selected provider's model ids. Without a key the
    # agent card is still served, but tasks fail with a clear error.
    A2A_LLM_PROVIDER: Literal["openrouter", "opencode"] = "openrouter"
    A2A_MODEL: str = "deepseek/deepseek-v4.1-flash"
    OPENROUTER_API_KEY: Optional[str] = None
    OPENROUTER_BASE_URL: str = "https://openrouter.ai/api/v1"
    OPENCODE_API_KEY: Optional[str] = None
    OPENCODE_BASE_URL: str = "https://opencode.ai/inference/openai/v1"
    # Every A2A message costs an LLM call, so callers must present a
    # Sportscanner API token (ssc_...) or Kinde access token by default.
    A2A_REQUIRE_AUTH: bool = True
    # The website's Agent mode (POST /agent/chat) runs the same agent. Signed-in
    # users send their Kinde refresh token (like /user); signed-out homepage
    # visitors are allowed with a tighter per-IP limit. REQUIRE_AUTH=false
    # skips identity checks entirely (local dev only).
    AGENT_CHAT_REQUIRE_AUTH: bool = True
    AGENT_CHAT_ALLOW_ANONYMOUS: bool = True
    AGENT_CHAT_MESSAGES_PER_HOUR: int = 40
    AGENT_CHAT_ANON_MESSAGES_PER_HOUR: int = 10

    # Court alerts (docs/alerts.md). Email is off until RESEND_API_KEY is set and
    # browser push until both VAPID keys are; the website hides alerts when
    # email is off.
    RESEND_API_KEY: Optional[str] = None
    ALERTS_FROM_EMAIL: str = "Sportscanner <alerts@sportscanner.co.uk>"
    ALERTS_REPLY_TO: str = "info@sportscanner.co.uk"
    # Stay inside the email plan. Confirmation emails count towards it too.
    ALERTS_DAILY_EMAIL_LIMIT: int = 90
    ALERTS_POLL_SECONDS: int = 300
    VAPID_PUBLIC_KEY: Optional[str] = None
    VAPID_PRIVATE_KEY: Optional[str] = None
    WEBSITE_URL: str = "https://www.sportscanner.co.uk"
    # Server-side alert events, only for people who accepted analytics.
    MIXPANEL_TOKEN: Optional[str] = None
    MIXPANEL_API_HOST: str = "https://api-eu.mixpanel.com"

    model_config = SettingsConfigDict(
        env_file=env_file, env_file_encoding="utf-8", extra="ignore"
    )


settings = Settings()
