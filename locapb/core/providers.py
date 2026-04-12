"""LLM provider abstraction. Ollama → LM Studio → OpenRouter → Direct API → rule-only fallback."""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from typing import Any

import httpx

logger = logging.getLogger(__name__)

# TTL for provider availability cache (seconds). Prevents sticky failure where
# a provider marked unavailable is never retried even after it comes back up.
AVAILABILITY_CACHE_TTL = 60.0

DEFAULT_OLLAMA_URL = "http://localhost:11434"
DEFAULT_OLLAMA_MODEL = "llama3.2:3b"
DEFAULT_OPENROUTER_URL = "https://openrouter.ai/api/v1"
# F12: LM Studio defaults
DEFAULT_LMSTUDIO_URL = "http://localhost:1234/v1"
DEFAULT_LMSTUDIO_MODEL = "local-model"


@dataclass
class LLMResponse:
    text: str
    model: str
    provider: str
    tokens_used: int = 0


class LLMProvider:
    """Tiered LLM provider: Ollama → LM Studio → OpenRouter → Direct API → None."""

    def __init__(
        self,
        ollama_url: str = DEFAULT_OLLAMA_URL,
        ollama_model: str = DEFAULT_OLLAMA_MODEL,
        openrouter_api_key: str | None = None,
        openrouter_model: str = "anthropic/claude-3-haiku",
        timeout: float = 30.0,
        # F12: LM Studio
        lmstudio_url: str | None = None,
        lmstudio_model: str = DEFAULT_LMSTUDIO_MODEL,
        # F12: Direct API (any OpenAI-compatible endpoint)
        direct_api_url: str | None = None,
        direct_api_key: str | None = None,
        direct_api_model: str | None = None,
    ):
        self.ollama_url = ollama_url.rstrip("/")
        self.ollama_model = ollama_model
        self.openrouter_api_key = openrouter_api_key
        self.openrouter_model = openrouter_model
        self.timeout = timeout
        self._ollama_available: bool | None = None
        self._ollama_checked_at: float = 0.0
        # F12
        self.lmstudio_url = lmstudio_url.rstrip("/") if lmstudio_url else None
        self.lmstudio_model = lmstudio_model
        self._lmstudio_available: bool | None = None
        self._lmstudio_checked_at: float = 0.0
        self.direct_api_url = direct_api_url.rstrip("/") if direct_api_url else None
        self.direct_api_key = direct_api_key
        self.direct_api_model = direct_api_model

    async def generate(
        self,
        prompt: str,
        system: str | None = None,
        max_tokens: int = 500,
        temperature: float = 0.3,
    ) -> LLMResponse | None:
        """Generate text. Tries Ollama → LM Studio → OpenRouter → Direct API → None."""
        # Tier 1: Local Ollama
        result = await self._try_ollama(prompt, system, max_tokens, temperature)
        if result:
            return result

        # Tier 1.5: F12 — LM Studio (OpenAI-compatible local)
        if self.lmstudio_url:
            result = await self._try_openai_compatible(
                prompt, system, max_tokens, temperature,
                base_url=self.lmstudio_url, model=self.lmstudio_model,
                provider_name="lmstudio", api_key=None,
                available_cache="_lmstudio_available",
            )
            if result:
                return result

        # Tier 2: OpenRouter
        if self.openrouter_api_key:
            result = await self._try_openrouter(prompt, system, max_tokens, temperature)
            if result:
                return result

        # Tier 2.5: F12 — Direct API (any OpenAI-compatible endpoint)
        if self.direct_api_url and self.direct_api_key:
            result = await self._try_openai_compatible(
                prompt, system, max_tokens, temperature,
                base_url=self.direct_api_url, model=self.direct_api_model or "default",
                provider_name="direct", api_key=self.direct_api_key,
            )
            if result:
                return result

        # Tier 3: No LLM available
        logger.debug("No LLM available, returning None")
        return None

    def generate_sync(
        self,
        prompt: str,
        system: str | None = None,
        max_tokens: int = 500,
        temperature: float = 0.3,
    ) -> LLMResponse | None:
        """Synchronous version. Ollama → LM Studio → OpenRouter → Direct API → None."""
        result = self._try_ollama_sync(prompt, system, max_tokens, temperature)
        if result:
            return result

        # F12: LM Studio sync
        if self.lmstudio_url:
            result = self._try_openai_compatible_sync(
                prompt, system, max_tokens, temperature,
                base_url=self.lmstudio_url, model=self.lmstudio_model,
                provider_name="lmstudio", api_key=None,
                available_cache="_lmstudio_available",
            )
            if result:
                return result

        if self.openrouter_api_key:
            result = self._try_openrouter_sync(prompt, system, max_tokens, temperature)
            if result:
                return result

        # F12: Direct API sync
        if self.direct_api_url and self.direct_api_key:
            result = self._try_openai_compatible_sync(
                prompt, system, max_tokens, temperature,
                base_url=self.direct_api_url, model=self.direct_api_model or "default",
                provider_name="direct", api_key=self.direct_api_key,
            )
            if result:
                return result

        return None

    def _is_cache_expired(self, checked_at: float) -> bool:
        """Check if a provider availability cache entry has expired."""
        return (time.monotonic() - checked_at) > AVAILABILITY_CACHE_TTL

    async def _try_ollama(
        self, prompt: str, system: str | None, max_tokens: int, temperature: float
    ) -> LLMResponse | None:
        if self._ollama_available is False and not self._is_cache_expired(self._ollama_checked_at):
            return None

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                messages = []
                if system:
                    messages.append({"role": "system", "content": system})
                messages.append({"role": "user", "content": prompt})

                resp = await client.post(
                    f"{self.ollama_url}/api/chat",
                    json={
                        "model": self.ollama_model,
                        "messages": messages,
                        "stream": False,
                        "options": {
                            "num_predict": max_tokens,
                            "temperature": temperature,
                        },
                    },
                )
                resp.raise_for_status()
                data = resp.json()
                self._ollama_available = True
                self._ollama_checked_at = time.monotonic()

                return LLMResponse(
                    text=data.get("message", {}).get("content", ""),
                    model=self.ollama_model,
                    provider="ollama",
                    tokens_used=data.get("eval_count", 0),
                )
        except (httpx.ConnectError, httpx.TimeoutException, httpx.HTTPStatusError) as e:
            logger.debug("Ollama unavailable: %s", e)
            self._ollama_available = False
            self._ollama_checked_at = time.monotonic()
            return None

    def _try_ollama_sync(
        self, prompt: str, system: str | None, max_tokens: int, temperature: float
    ) -> LLMResponse | None:
        if self._ollama_available is False and not self._is_cache_expired(self._ollama_checked_at):
            return None

        try:
            with httpx.Client(timeout=self.timeout) as client:
                messages = []
                if system:
                    messages.append({"role": "system", "content": system})
                messages.append({"role": "user", "content": prompt})

                resp = client.post(
                    f"{self.ollama_url}/api/chat",
                    json={
                        "model": self.ollama_model,
                        "messages": messages,
                        "stream": False,
                        "options": {
                            "num_predict": max_tokens,
                            "temperature": temperature,
                        },
                    },
                )
                resp.raise_for_status()
                data = resp.json()
                self._ollama_available = True
                self._ollama_checked_at = time.monotonic()

                return LLMResponse(
                    text=data.get("message", {}).get("content", ""),
                    model=self.ollama_model,
                    provider="ollama",
                    tokens_used=data.get("eval_count", 0),
                )
        except (httpx.ConnectError, httpx.TimeoutException, httpx.HTTPStatusError) as e:
            logger.debug("Ollama unavailable: %s", e)
            self._ollama_available = False
            self._ollama_checked_at = time.monotonic()
            return None

    async def _try_openrouter(
        self, prompt: str, system: str | None, max_tokens: int, temperature: float
    ) -> LLMResponse | None:
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                messages = []
                if system:
                    messages.append({"role": "system", "content": system})
                messages.append({"role": "user", "content": prompt})

                resp = await client.post(
                    f"{DEFAULT_OPENROUTER_URL}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {self.openrouter_api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": self.openrouter_model,
                        "messages": messages,
                        "max_tokens": max_tokens,
                        "temperature": temperature,
                    },
                )
                resp.raise_for_status()
                data = resp.json()

                choice = data.get("choices", [{}])[0]
                return LLMResponse(
                    text=choice.get("message", {}).get("content", ""),
                    model=self.openrouter_model,
                    provider="openrouter",
                    tokens_used=data.get("usage", {}).get("total_tokens", 0),
                )
        except (httpx.ConnectError, httpx.TimeoutException, httpx.HTTPStatusError) as e:
            logger.debug("OpenRouter unavailable: %s", e)
            return None

    def _try_openrouter_sync(
        self, prompt: str, system: str | None, max_tokens: int, temperature: float
    ) -> LLMResponse | None:
        try:
            with httpx.Client(timeout=self.timeout) as client:
                messages = []
                if system:
                    messages.append({"role": "system", "content": system})
                messages.append({"role": "user", "content": prompt})

                resp = client.post(
                    f"{DEFAULT_OPENROUTER_URL}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {self.openrouter_api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": self.openrouter_model,
                        "messages": messages,
                        "max_tokens": max_tokens,
                        "temperature": temperature,
                    },
                )
                resp.raise_for_status()
                data = resp.json()

                choice = data.get("choices", [{}])[0]
                return LLMResponse(
                    text=choice.get("message", {}).get("content", ""),
                    model=self.openrouter_model,
                    provider="openrouter",
                    tokens_used=data.get("usage", {}).get("total_tokens", 0),
                )
        except (httpx.ConnectError, httpx.TimeoutException, httpx.HTTPStatusError) as e:
            logger.debug("OpenRouter unavailable: %s", e)
            return None

    async def check_availability(self) -> dict[str, bool]:
        """Check which providers are available."""
        status: dict[str, bool] = {
            "ollama": False, "lmstudio": False,
            "openrouter": False, "direct": False,
        }

        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(f"{self.ollama_url}/api/tags")
                status["ollama"] = resp.status_code == 200
        except (httpx.ConnectError, httpx.TimeoutException):
            pass

        # F12: Check LM Studio
        if self.lmstudio_url:
            try:
                async with httpx.AsyncClient(timeout=5.0) as client:
                    resp = await client.get(f"{self.lmstudio_url}/models")
                    status["lmstudio"] = resp.status_code == 200
            except (httpx.ConnectError, httpx.TimeoutException):
                pass

        if self.openrouter_api_key:
            status["openrouter"] = True  # Assume available if key is set

        if self.direct_api_url and self.direct_api_key:
            status["direct"] = True  # Assume available if configured

        return status

    # F12: Generic OpenAI-compatible provider (works for LM Studio, Direct API, etc.)

    async def _try_openai_compatible(
        self, prompt: str, system: str | None, max_tokens: int, temperature: float,
        *, base_url: str, model: str, provider_name: str,
        api_key: str | None = None, available_cache: str | None = None,
    ) -> LLMResponse | None:
        """F12: Try any OpenAI-compatible API (LM Studio, Direct, etc.)."""
        # Check availability cache with TTL
        if available_cache:
            cached_val = getattr(self, available_cache, None)
            checked_at = getattr(self, f"{available_cache.rstrip('_available')}_checked_at",
                                 getattr(self, f"_{provider_name}_checked_at", 0.0))
            if cached_val is False and not self._is_cache_expired(checked_at):
                return None

        try:
            headers = {"Content-Type": "application/json"}
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"

            messages = []
            if system:
                messages.append({"role": "system", "content": system})
            messages.append({"role": "user", "content": prompt})

            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(
                    f"{base_url}/chat/completions",
                    headers=headers,
                    json={
                        "model": model,
                        "messages": messages,
                        "max_tokens": max_tokens,
                        "temperature": temperature,
                    },
                )
                resp.raise_for_status()
                data = resp.json()

                if available_cache:
                    setattr(self, available_cache, True)
                    setattr(self, f"_{provider_name}_checked_at", time.monotonic())

                choice = data.get("choices", [{}])[0]
                return LLMResponse(
                    text=choice.get("message", {}).get("content", ""),
                    model=model,
                    provider=provider_name,
                    tokens_used=data.get("usage", {}).get("total_tokens", 0),
                )
        except (httpx.ConnectError, httpx.TimeoutException, httpx.HTTPStatusError) as e:
            logger.debug("%s unavailable: %s", provider_name, e)
            if available_cache:
                setattr(self, available_cache, False)
                setattr(self, f"_{provider_name}_checked_at", time.monotonic())
            return None

    def _try_openai_compatible_sync(
        self, prompt: str, system: str | None, max_tokens: int, temperature: float,
        *, base_url: str, model: str, provider_name: str,
        api_key: str | None = None, available_cache: str | None = None,
    ) -> LLMResponse | None:
        """F12: Synchronous version of _try_openai_compatible."""
        # Check availability cache with TTL
        if available_cache:
            cached_val = getattr(self, available_cache, None)
            checked_at = getattr(self, f"_{provider_name}_checked_at", 0.0)
            if cached_val is False and not self._is_cache_expired(checked_at):
                return None

        try:
            headers = {"Content-Type": "application/json"}
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"

            messages = []
            if system:
                messages.append({"role": "system", "content": system})
            messages.append({"role": "user", "content": prompt})

            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(
                    f"{base_url}/chat/completions",
                    headers=headers,
                    json={
                        "model": model,
                        "messages": messages,
                        "max_tokens": max_tokens,
                        "temperature": temperature,
                    },
                )
                resp.raise_for_status()
                data = resp.json()

                if available_cache:
                    setattr(self, available_cache, True)
                    setattr(self, f"_{provider_name}_checked_at", time.monotonic())

                choice = data.get("choices", [{}])[0]
                return LLMResponse(
                    text=choice.get("message", {}).get("content", ""),
                    model=model,
                    provider=provider_name,
                    tokens_used=data.get("usage", {}).get("total_tokens", 0),
                )
        except (httpx.ConnectError, httpx.TimeoutException, httpx.HTTPStatusError) as e:
            logger.debug("%s unavailable: %s", provider_name, e)
            if available_cache:
                setattr(self, available_cache, False)
                setattr(self, f"_{provider_name}_checked_at", time.monotonic())
            return None


def create_provider(config_data: dict[str, Any]) -> LLMProvider:
    """Create an LLMProvider from config data."""
    import os

    providers = config_data.get("providers", {})
    local = providers.get("local", {})
    openrouter = providers.get("openrouter", {})

    api_key = None
    if openrouter.get("enabled"):
        env_var = openrouter.get("api_key_env", "OPENROUTER_API_KEY")
        api_key = os.environ.get(env_var)

    # F12: LM Studio config
    lmstudio = providers.get("lmstudio", {})
    lmstudio_url = lmstudio.get("url") if lmstudio.get("enabled") else None

    # F12: Direct API config
    direct = providers.get("direct", {})
    direct_api_url = direct.get("url") if direct.get("enabled") else None
    direct_api_key = None
    if direct_api_url:
        env_var = direct.get("api_key_env", "DIRECT_API_KEY")
        direct_api_key = os.environ.get(env_var)

    return LLMProvider(
        ollama_url=local.get("url", DEFAULT_OLLAMA_URL),
        ollama_model=local.get("model", DEFAULT_OLLAMA_MODEL),
        openrouter_api_key=api_key,
        openrouter_model=openrouter.get("model", "anthropic/claude-3-haiku"),
        lmstudio_url=lmstudio_url,
        lmstudio_model=lmstudio.get("model", DEFAULT_LMSTUDIO_MODEL),
        direct_api_url=direct_api_url,
        direct_api_key=direct_api_key,
        direct_api_model=direct.get("model"),
    )

