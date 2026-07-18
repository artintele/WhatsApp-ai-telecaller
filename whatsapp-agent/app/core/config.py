"""Central settings. ALL secrets and config come from environment variables.

Nothing here holds a hard-coded credential. `Settings` reads from the process
environment (and a local `.env` in development) via pydantic-settings.
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # App
    app_env: Literal["local", "staging", "production"] = "local"
    # Console data layer: "mock" (in-memory, tests/demo) or "db" (Postgres,
    # production — requires DATABASE_URL + `alembic upgrade head`).
    repo_backend: Literal["mock", "db"] = "mock"
    log_level: str = "INFO"
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    active_vertical: Literal["education", "bfsi"] = "education"

    # Database / vector store. Placeholder default so the app boots in MOCK mode (the
    # in-memory repos never dial it); override with a real DSN when DB-backed repos land.
    database_url: str = "postgresql+psycopg://mock:mock@localhost:5432/wa"
    pgvector_dim: int = 1024

    # Redis. Placeholder default (not dialed in MOCK mode; PROTECTION_USE_REDIS=false).
    redis_url: str = "redis://localhost:6379/0"

    # BSP — choose the WhatsApp transport: mock | 360dialog | meta_cloud
    bsp_provider: str = "360dialog"
    threesixty_api_key: str = Field(default="", alias="THREESIXTY_API_KEY")
    threesixty_base_url: str = "https://waba-v2.360dialog.io"
    whatsapp_phone_number_id: str = ""
    whatsapp_business_account_id: str = ""
    whatsapp_webhook_verify_token: str = ""
    whatsapp_webhook_app_secret: str = ""
    # Meta WhatsApp Cloud API (direct) — System User / WhatsApp access token. Free test
    # number works with this; the Graph version comes from ``meta_graph_version``.
    whatsapp_access_token: str = ""

    # Meta Lead Ads (Facebook/Instagram) — Graph API webhook
    meta_app_secret: str = ""
    meta_verify_token: str = ""
    meta_page_access_token: str = ""
    meta_graph_version: str = "v20.0"
    # Which Meta page belongs to which tenant: "pageid:org,pageid2:org2".
    meta_page_org_map: str = ""
    # Instagram content import (Graph API Business Discovery). Empty => MOCK reels.
    instagram_handle: str = ""
    instagram_access_token: str = ""
    instagram_ig_user_id: str = ""

    # Tenant fallback when a contact/page isn't mapped to a specific org.
    default_org_id: str = "org-demo"

    # Voice bridge (separate AI voice-agent repo). The bridge is the ONLY coupling
    # point — neither repo imports the other's internals. MOCK by default so we
    # build/test without the voice repo connected.
    voice_provider: str = "mock"          # mock | http
    voice_webhook_secret: str = ""        # HMAC key for inbound voice events (Voice -> WA)
    voice_agent_base_url: str = ""        # the voice repo's API base (WA -> Voice)
    voice_agent_api_key: str = ""         # bearer for outbound calls to the voice repo

    # AI autopilot pause: a business-app takeover (Coexistence echo) pauses the AI for
    # this long, then auto-resumes so a one-off app reply doesn't silence it forever.
    ai_app_takeover_ttl_seconds: int = 86_400  # 24h

    # AI — which provider generates replies (the "brain"): sarvam | gemini | openai | groq.
    # Aliases accepted: chatgpt/gpt/gpt-4o -> openai, google -> gemini. Keys from env only.
    llm_provider: str = "sarvam"

    # AI — Sarvam
    sarvam_api_key: str = ""
    sarvam_base_url: str = "https://api.sarvam.ai"
    sarvam_routine_model: str = "sarvam-m"
    sarvam_complex_model: str = "sarvam-105b"

    # AI — OpenAI (ChatGPT / GPT-4o) chat + embeddings
    openai_api_key: str = ""
    openai_fallback_model: str = "gpt-4o"
    openai_embedding_model: str = "text-embedding-3-large"

    # AI — Google Gemini (OpenAI-compatible endpoint)
    gemini_api_key: str = ""
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    gemini_model: str = "gemini-2.5-flash"
    gemini_embedding_model: str = "gemini-embedding-001"

    # AI — Groq (OpenAI-compatible endpoint)
    groq_api_key: str = ""
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_model: str = "llama-3.3-70b-versatile"

    # Standalone two-phone demo (client phone + doctor phone). The shared key guards
    # demo mutations and the telecaller's booking endpoint — no operator session there.
    demo_api_key: str = "demo-key"
    demo_client_phone: str = "+919999999999"
    # Doctor WhatsApp for the two-phone demo / default appointment-playbook doctor party.
    demo_doctor_phone: str = "+919888888888"
    demo_doctor_name: str = "Dr. On-Call"

    # Scheduling
    google_calendar_credentials_json: str = ""
    calendly_api_token: str = ""

    # Payments — hosted links only (NEVER card data; out of PCI scope). Provider per org;
    # default "mock". Only the selected provider's keys are needed; all from env.
    payment_provider: str = "mock"  # mock | razorpay | stripe | payu
    razorpay_key_id: str = ""
    razorpay_key_secret: str = ""
    stripe_api_key: str = ""
    payu_base_url: str = "https://secure.payu.in"
    payu_merchant_key: str = ""

    # Anti-ban gate
    send_window_start_hour: int = 8
    send_window_end_hour: int = 21
    quality_poll_interval_seconds: int = 300
    warmup_day1_cap: int = 50
    frequency_cap_per_contact_per_day: int = 1

    # Scheduled-send driver for follow-ups (sequences/playbooks) + scheduled broadcasts:
    #   off        — compute schedules but never send (tests default)
    #   inprocess  — an in-process async loop delivers due work (dev/demo; no Redis)
    #   celery     — enqueue via Celery ETA tasks (production; needs Redis)
    send_scheduler: str = "off"
    send_poll_interval_seconds: float = 10.0

    # Security
    secret_key: str = ""
    # Short session lifetime (re-login/refresh after this); was 8h, hardened to 1h.
    session_ttl_seconds: int = 3600

    # Operator dashboard auth (session-based; password from env, never returned).
    # The env operator is seeded as the org `owner`; admins invite the rest with roles.
    operator_username: str = "operator"
    operator_password: str = ""
    operator_org_id: str = "org-demo"  # tenant the operator's session is scoped to

    @property
    def cookie_secure(self) -> bool:
        """Set the ``Secure`` cookie flag everywhere except local HTTP dev."""
        return self.app_env != "local"

    # Inbound protection (rate limiting, spam, bot defense) — all tunable
    protection_enabled: bool = True
    protection_use_redis: bool = False  # True in prod; in-memory fallback otherwise
    protection_rl_ip_limit: int = 2000
    protection_rl_ip_window_seconds: int = 60
    protection_rl_identifier_limit: int = 60
    protection_rl_identifier_window_seconds: int = 60
    protection_spam_max_urls: int = 3
    protection_spam_max_length: int = 4000
    protection_timestamp_max_skew_seconds: int = 300
    protection_honeypot_field: str = "website"
    protection_blocklist_ips: str = ""  # comma-separated
    protection_allowlist_ips: str = ""  # comma-separated
    protection_persist_events: bool = False  # True -> write protection_events to the DB


@lru_cache
def get_settings() -> Settings:
    """Cached singleton. Import this everywhere instead of reading os.environ."""
    return Settings()  # type: ignore[call-arg]
