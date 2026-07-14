"""LLM + embedding clients behind small Protocols.

The pipeline depends only on the ``LLMClient`` and ``Embedder`` Protocols, so tests
inject fakes and production injects the real httpx-backed clients. Keys/base URLs
come from settings (env), read lazily — importing this module never loads settings.

Real clients speak the OpenAI-compatible chat/embeddings schema (Sarvam exposes
one; OpenAI is the fallback + embeddings provider).

Phase: 1.
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

import httpx
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential


@runtime_checkable
class LLMClient(Protocol):
    model: str

    async def complete(self, *, system: str, user: str, temperature: float = 0.3,
                       history: list[dict] | None = None) -> str: ...


@runtime_checkable
class Embedder(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]: ...


def _is_retryable(exc: BaseException) -> bool:
    if isinstance(exc, httpx.TransportError):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code == 429 or exc.response.status_code >= 500
    return False


_retry = retry(
    reraise=True,
    stop=stop_after_attempt(4),   # transient 429/5xx (e.g. Gemini overloaded) clear fast
    wait=wait_exponential(multiplier=0.5, max=8),
    retry=retry_if_exception(_is_retryable),
)


class _OpenAICompatChat:
    """Shared OpenAI-compatible /chat/completions caller."""

    def __init__(self, *, base_url: str, api_key: str, model: str, client: httpx.AsyncClient | None = None):
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self.model = model
        self._client = client

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self._base_url,
                headers={"Authorization": f"Bearer {self._api_key}"},
                timeout=60.0,
            )
        return self._client

    @_retry
    async def complete(self, *, system: str, user: str, temperature: float = 0.3,
                       history: list[dict] | None = None) -> str:
        # Prior turns go between the system prompt and the current message so the model
        # has conversation memory (knows it already greeted, remembers the name, etc.).
        messages: list[dict] = [{"role": "system", "content": system}]
        for h in history or []:
            role, content = h.get("role"), h.get("content")
            if role in ("user", "assistant") and content:
                messages.append({"role": role, "content": content})
        messages.append({"role": "user", "content": user})
        payload: dict[str, Any] = {
            "model": self.model,
            "temperature": temperature,
            "messages": messages,
        }
        resp = await self._http().post("/chat/completions", json=payload)
        resp.raise_for_status()
        data = resp.json()
        return data["choices"][0]["message"]["content"]

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None


class SarvamClient(_OpenAICompatChat):
    """Sarvam Indic chat model (routine or complex tier).

    NOTE: Sarvam's auth header may be ``api-subscription-key`` rather than Bearer on
    some plans — confirm against your Sarvam dashboard when wiring the real key.
    """

    @classmethod
    def from_settings(cls, settings: Any, *, model: str | None = None) -> "SarvamClient":
        return cls(
            base_url=f"{settings.sarvam_base_url.rstrip('/')}/v1",
            api_key=settings.sarvam_api_key,
            model=model or settings.sarvam_routine_model,
        )


class OpenAIClient(_OpenAICompatChat):
    """OpenAI (ChatGPT / GPT-4o) chat + embeddings provider."""

    def __init__(self, *, base_url: str = "https://api.openai.com/v1", api_key: str,
                 model: str, embedding_model: str, client: httpx.AsyncClient | None = None):
        super().__init__(base_url=base_url, api_key=api_key, model=model, client=client)
        self.embedding_model = embedding_model

    @classmethod
    def from_settings(cls, settings: Any, *, model: str | None = None) -> "OpenAIClient":
        return cls(
            api_key=settings.openai_api_key,
            model=model or settings.openai_fallback_model,
            embedding_model=settings.openai_embedding_model,
        )

    @_retry
    async def embed(self, texts: list[str]) -> list[list[float]]:
        resp = await self._http().post(
            "/embeddings", json={"model": self.embedding_model, "input": texts}
        )
        resp.raise_for_status()
        data = resp.json()
        return [item["embedding"] for item in data["data"]]


class GeminiClient(_OpenAICompatChat):
    """Google Gemini via its OpenAI-compatible endpoint (chat only)."""

    @classmethod
    def from_settings(cls, settings: Any, *, model: str | None = None) -> "GeminiClient":
        return cls(
            base_url=settings.gemini_base_url,
            api_key=settings.gemini_api_key,
            model=model or settings.gemini_model,
        )


class GroqClient(_OpenAICompatChat):
    """Groq via its OpenAI-compatible endpoint (chat only)."""

    @classmethod
    def from_settings(cls, settings: Any, *, model: str | None = None) -> "GroqClient":
        return cls(
            base_url=settings.groq_base_url,
            api_key=settings.groq_api_key,
            model=model or settings.groq_model,
        )


class OpenAICompatEmbedder(_OpenAICompatChat):
    """Embeddings over the OpenAI-compatible ``/embeddings`` schema (Gemini + OpenAI
    both expose it). Reuses the shared client; ``model`` is the embedding model id."""

    @_retry
    async def embed(self, texts: list[str]) -> list[list[float]]:
        resp = await self._http().post("/embeddings", json={"model": self.model, "input": texts})
        resp.raise_for_status()
        return [item["embedding"] for item in resp.json()["data"]]



# --- provider selection (config-driven; no provider hardcoded) ---------------

# Canonical provider name -> (client class, settings attr holding the default model).
# All four speak the OpenAI-compatible chat schema, so they share one base + factory.
_PROVIDERS: dict[str, tuple[type[_OpenAICompatChat], str]] = {
    "sarvam": (SarvamClient, "sarvam_routine_model"),
    "gemini": (GeminiClient, "gemini_model"),
    "openai": (OpenAIClient, "openai_fallback_model"),
    "groq": (GroqClient, "groq_model"),
}
# Friendly aliases callers/config might use.
_PROVIDER_ALIASES = {"chatgpt": "openai", "gpt": "openai", "gpt-4o": "openai", "google": "gemini"}

# Per-provider (routine_model_attr, complex_model_attr) for the dual-tier router.
# Non-Sarvam providers use one configured model for both tiers.
_TIER_MODELS: dict[str, tuple[str, str]] = {
    "sarvam": ("sarvam_routine_model", "sarvam_complex_model"),
    "gemini": ("gemini_model", "gemini_model"),
    "openai": ("openai_fallback_model", "openai_fallback_model"),
    "groq": ("groq_model", "groq_model"),
}


def resolve_provider(name: str | None) -> str:
    key = (name or "sarvam").strip().lower()
    key = _PROVIDER_ALIASES.get(key, key)
    if key not in _PROVIDERS:
        raise ValueError(f"unknown LLM provider {name!r}; choose one of {sorted(_PROVIDERS)}")
    return key


def build_chat_client(provider: str, settings: Any, *, model: str | None = None) -> LLMClient:
    """Build a chat client for the named provider. Keys/models come from settings (env)."""
    key = resolve_provider(provider)
    cls, _ = _PROVIDERS[key]
    return cls.from_settings(settings, model=model)


# Provider -> the settings attribute holding its API key.
_KEY_ATTR: dict[str, str] = {
    "sarvam": "sarvam_api_key", "gemini": "gemini_api_key",
    "openai": "openai_api_key", "groq": "groq_api_key",
}


def _safe_provider(settings: Any) -> str | None:
    """resolve_provider, but unknown/sentinel values (e.g. ``mock``) return None so the
    caller falls back to the deterministic MOCK path instead of raising."""
    try:
        return resolve_provider(getattr(settings, "llm_provider", "sarvam"))
    except ValueError:
        return None


def has_llm_key(settings: Any) -> bool:
    """True when the configured provider has an API key set (env). Selects the real
    LLM brain over the deterministic MOCK in the running app."""
    provider = _safe_provider(settings)
    return bool(provider and getattr(settings, _KEY_ATTR[provider], ""))


def build_embedder(settings: Any) -> Embedder | None:
    """Real embedder for the configured provider, or None if no key is available
    (callers then fall back to the MOCK keyword embedder). Gemini/OpenAI expose
    native embeddings; Groq/Sarvam have none, so OpenAI embeddings are used if present."""
    provider = _safe_provider(settings)
    if provider == "gemini" and settings.gemini_api_key:
        return OpenAICompatEmbedder(base_url=settings.gemini_base_url,
                                    api_key=settings.gemini_api_key,
                                    model=settings.gemini_embedding_model)
    if settings.openai_api_key:  # openai provider, or fallback for groq/sarvam
        return OpenAICompatEmbedder(base_url="https://api.openai.com/v1",
                                    api_key=settings.openai_api_key,
                                    model=settings.openai_embedding_model)
    return None


def build_router(settings: Any, provider: str | None = None) -> "Any":
    """Build a dual-tier ModelRouter for the configured (or given) provider.

    The provider is chosen by ``settings.llm_provider`` unless overridden — this is the
    single knob that switches the brain between Sarvam / Gemini / ChatGPT / Groq.
    """
    from app.rag.router_model import ModelRouter

    key = resolve_provider(provider if provider is not None else getattr(settings, "llm_provider", "sarvam"))
    routine_attr, complex_attr = _TIER_MODELS[key]
    return ModelRouter(
        routine=build_chat_client(key, settings, model=getattr(settings, routine_attr)),
        complex=build_chat_client(key, settings, model=getattr(settings, complex_attr)),
    )
