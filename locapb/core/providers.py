"""LLM provider abstraction. Ollama (local) → OpenRouter (hosted) → rule-only fallback."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

import httpx

logger = logging.getLogger(__name__)

DEFAULT_OLLAMA_URL = "http://localhost:11434"
DEFAULT_OLLAMA_MODEL = "llama3.2:3b"
DEFAULT_OPENROUTER_URL = "https://openrouter.ai/api/v1"


@dataclass
class LLMResponse:
    text: str
    model: str
    provider: str
    tokens_used: int = 0


class LLMProvider:
    """Tiered LLM provider: tries Ollama (free, local) → OpenRouter (cheap) → returns None."""

    def __init__(
        self,
        ollama_url: str = DEFAULT_OLLAMA_URL,
        ollama_model: str = DEFAULT_OLLAMA_MODEL,
        openrouter_api_key: str | None = None,
        openrouter_model: str = "anthropic/claude-3-haiku",
        timeout: float = 30.0,
    ):
        self.ollama_url = ollama_url.rstrip("/")
        self.ollama_model = ollama_model
        self.openrouter_api_key = openrouter_api_key
        self.openrouter_model = openrouter_model
        self.timeout = timeout
        self._ollama_available: bool | None = None

    async def generate(
        self,
        prompt: str,
        system: str | None = None,
        max_tokens: int = 500,
        temperature: float = 0.3,
    ) -> LLMResponse | None:
        """Generate text. Tries Ollama first, falls back to OpenRouter, returns None if both fail."""
        # Tier 1: Local Ollama
        result = await self._try_ollama(prompt, system, max_tokens, temperature)
        if result:
            return result

        # Tier 2: OpenRouter
        if self.openrouter_api_key:
            result = await self._try_openrouter(prompt, system, max_tokens, temperature)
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
        """Synchronous version of generate. Tries Ollama first."""
        result = self._try_ollama_sync(prompt, system, max_tokens, temperature)
        if result:
            return result

        if self.openrouter_api_key:
            result = self._try_openrouter_sync(prompt, system, max_tokens, temperature)
            if result:
                return result

        return None

    async def _try_ollama(
        self, prompt: str, system: str | None, max_tokens: int, temperature: float
    ) -> LLMResponse | None:
        if self._ollama_available is False:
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

                return LLMResponse(
                    text=data.get("message", {}).get("content", ""),
                    model=self.ollama_model,
                    provider="ollama",
                    tokens_used=data.get("eval_count", 0),
                )
        except (httpx.ConnectError, httpx.TimeoutException, httpx.HTTPStatusError) as e:
            logger.debug("Ollama unavailable: %s", e)
            self._ollama_available = False
            return None

    def _try_ollama_sync(
        self, prompt: str, system: str | None, max_tokens: int, temperature: float
    ) -> LLMResponse | None:
        if self._ollama_available is False:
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

                return LLMResponse(
                    text=data.get("message", {}).get("content", ""),
                    model=self.ollama_model,
                    provider="ollama",
                    tokens_used=data.get("eval_count", 0),
                )
        except (httpx.ConnectError, httpx.TimeoutException, httpx.HTTPStatusError) as e:
            logger.debug("Ollama unavailable: %s", e)
            self._ollama_available = False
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
        status: dict[str, bool] = {"ollama": False, "openrouter": False}

        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(f"{self.ollama_url}/api/tags")
                status["ollama"] = resp.status_code == 200
        except (httpx.ConnectError, httpx.TimeoutException):
            pass

        if self.openrouter_api_key:
            status["openrouter"] = True  # Assume available if key is set

        return status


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

    return LLMProvider(
        ollama_url=local.get("url", DEFAULT_OLLAMA_URL),
        ollama_model=local.get("model", DEFAULT_OLLAMA_MODEL),
        openrouter_api_key=api_key,
        openrouter_model=openrouter.get("model", "anthropic/claude-3-haiku"),
    )
