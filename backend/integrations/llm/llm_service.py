"""
LLM Service Layer
Manages LLM access with configuration, caching, and error handling

Built with Pride for Obex Blackvault
"""

from typing import Optional, Dict
from langchain_core.language_models import BaseChatModel
import logging

from backend.integrations.llm.llm_factory import LLMFactory
from backend.config.settings import Settings

logger = logging.getLogger(__name__)


class LLMService:
    """
    Service layer for LLM access with configuration management

    Responsibilities:
    - Map agent types to LLM providers/models
    - Cache LLM instances for reuse
    - Handle API key management
    - Provide fallback mechanisms
    """

    def __init__(
        self, settings: Settings, *, paper_model=None, paper_url=None, paper_disabled=False
    ):
        """
        Initialize LLM Service

        Args:
            settings: Application settings with LLM configuration
        """
        self.settings = settings
        self.paper_disabled = paper_disabled
        if paper_disabled and (paper_model or paper_url):
            raise ValueError("Conflicting paper model configuration")
        self.paper_model = paper_model
        self.paper_url = paper_url
        if paper_model is not None:
            from backend.core.execution.paper_gateway import loopback_origin

            self.paper_url = loopback_origin(paper_url)
            import httpx

            self._paper_client = httpx.Client(timeout=2.0, trust_env=False, follow_redirects=False)
        self._llm_cache: Dict[str, BaseChatModel] = {}
        logger.info("LLM Service initialized")

    def _paper_llm(self, tenant_id):
        key = f"{tenant_id}:paper:{self.paper_model}"
        if key not in self._llm_cache:
            self._llm_cache[key] = LLMFactory.create_llm(
                provider="ollama",
                model=self.paper_model,
                base_url=self.paper_url,
                temperature=0.0,
                max_tokens=2048,
                client_kwargs={"trust_env": False, "timeout": 10.0, "follow_redirects": False},
            )
        return self._llm_cache[key]

    def paper_ready(self):
        if self.paper_disabled:
            return False
        if self.paper_model is None:
            return True
        import httpx

        try:
            with self._paper_client.stream("GET", self.paper_url + "/api/tags") as response:
                response.raise_for_status()
                data = bytearray()
                for chunk in response.iter_bytes():
                    data.extend(chunk)
                    if len(data) > 65536:
                        return False
            import json

            models = json.loads(data)["models"]
            return any(isinstance(m, dict) and m.get("name") == self.paper_model for m in models)
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return False

    def close_paper(self):
        if self.paper_model is not None:
            self._paper_client.close()

    def get_llm(self, agent_type: str, tenant_id: str) -> BaseChatModel:
        """
        Get LLM for specific agent type

        Args:
            agent_type: "commander", "guardian", "archivist", "fork", "custom"
            tenant_id: Tenant identifier (for future per-tenant config)

        Returns:
            Configured LLM instance

        Raises:
            ValueError: If agent_type is invalid or provider not configured
        """
        if self.paper_disabled:
            raise ValueError("Paper model explicitly disabled")
        if self.paper_model is not None:
            return self._paper_llm(tenant_id)
        # Normalize agent type
        agent_type = agent_type.lower()

        # Get provider and model from settings
        provider_key = f"{agent_type.upper()}_PROVIDER"
        model_key = f"{agent_type.upper()}_MODEL"
        temp_key = f"{agent_type.upper()}_TEMPERATURE"

        provider = getattr(self.settings, provider_key, None)
        model = getattr(self.settings, model_key, None)
        temperature = getattr(self.settings, temp_key, 0.7)

        # Fallback to OpenAI if not configured
        if not provider:
            logger.warning(f"No provider configured for {agent_type}, using OpenAI")
            provider = "openai"
            model = "gpt-3.5-turbo"

        # Get API key
        api_key = self._get_api_key(provider)

        # Validate API key (except for Ollama)
        if provider != "ollama" and not api_key:
            raise ValueError(
                f"No API key configured for provider '{provider}'. "
                f"Set {provider.upper()}_API_KEY environment variable."
            )

        # Cache key
        cache_key = f"{tenant_id}:{agent_type}:{provider}:{model}"

        # Return cached instance if available
        if cache_key in self._llm_cache:
            logger.debug(f"Using cached LLM: {cache_key}")
            return self._llm_cache[cache_key]

        # Create new LLM instance
        try:
            logger.info(
                f"Creating LLM: provider={provider}, model={model}, agent_type={agent_type}"
            )

            # Set default max_tokens based on provider
            # Anthropic requires max_tokens to be set
            max_tokens = 4096  # Default for most providers
            if provider == "anthropic":
                max_tokens = 4096  # Claude's default
            elif provider == "openai":
                max_tokens = None  # OpenAI allows None (uses model default)
            elif provider == "google":
                max_tokens = 8192  # Gemini's default
            elif provider == "xai":
                max_tokens = None  # Grok uses OpenAI-compatible API
            elif provider == "ollama":
                max_tokens = 2048  # Local models default

            llm = LLMFactory.create_llm(
                provider=provider,
                model=model,
                temperature=temperature,
                max_tokens=max_tokens,
                api_key=api_key,
            )

            # Record in Prometheus
            from backend.integrations.observability.prometheus_metrics import (
                get_metrics,
            )

            get_metrics().record_agent_invocation(agent_type, model)

            # Cache for reuse
            self._llm_cache[cache_key] = llm

            return llm

        except Exception as e:
            logger.error(f"Failed to create LLM for {agent_type}: {e}")
            raise ValueError(f"Failed to create LLM: {str(e)}")

    def get_llm_by_model(
        self, model_name: str, tenant_id: str, temperature: float = 0.7
    ) -> BaseChatModel:
        """
        Get LLM by specific model name

        Useful when Commander selects a specific model for a task.

        Args:
            model_name: Specific model name (e.g., "gpt-4", "claude-3-5-sonnet")
            tenant_id: Tenant identifier
            temperature: Temperature setting (0.0-1.0)

        Returns:
            Configured LLM instance

        Raises:
            ValueError: If model not supported or provider not configured
        """
        if self.paper_disabled:
            raise ValueError("Paper model explicitly disabled")
        if self.paper_model is not None:
            if model_name != self.paper_model:
                raise ValueError("Model outside configured paper scope")
            return self._paper_llm(tenant_id)
        # Determine provider from model name
        provider = self._infer_provider(model_name)
        api_key = self._get_api_key(provider)

        # Validate API key
        if provider != "ollama" and not api_key:
            raise ValueError(
                f"No API key configured for provider '{provider}'. "
                f"Set {provider.upper()}_API_KEY environment variable."
            )

        # Cache key
        cache_key = f"{tenant_id}:custom:{provider}:{model_name}:{temperature}"

        # Return cached instance if available
        if cache_key in self._llm_cache:
            logger.debug(f"Using cached LLM: {cache_key}")
            return self._llm_cache[cache_key]

        # Create new LLM instance
        try:
            logger.info(f"Creating custom LLM: provider={provider}, model={model_name}")

            # Set default max_tokens based on provider
            max_tokens = 4096  # Default for most providers
            if provider == "anthropic":
                max_tokens = 4096  # Claude's default
            elif provider == "openai":
                max_tokens = None  # OpenAI allows None
            elif provider == "google":
                max_tokens = 8192  # Gemini's default
            elif provider == "xai":
                max_tokens = None  # Grok uses OpenAI-compatible API
            elif provider == "ollama":
                max_tokens = 2048  # Local models default

            llm = LLMFactory.create_llm(
                provider=provider,
                model=model_name,
                temperature=temperature,
                max_tokens=max_tokens,
                api_key=api_key,
            )

            # Record in Prometheus
            from backend.integrations.observability.prometheus_metrics import (
                get_metrics,
            )

            get_metrics().record_agent_invocation("custom", model_name)

            # Cache for reuse
            self._llm_cache[cache_key] = llm

            return llm

        except Exception as e:
            logger.error(f"Failed to create LLM for model {model_name}: {e}")
            raise ValueError(f"Failed to create LLM: {str(e)}")

    def _get_api_key(self, provider: str) -> Optional[str]:
        """
        Get API key for provider

        Args:
            provider: Provider name ("openai", "anthropic", "google", "xai", "ollama")

        Returns:
            API key or None for Ollama
        """
        key_map = {
            "openai": self.settings.OPENAI_API_KEY,
            "anthropic": self.settings.ANTHROPIC_API_KEY,
            "google": self.settings.GOOGLE_API_KEY,
            "xai": self.settings.XAI_API_KEY,
            "ollama": None,  # Ollama doesn't need API key
        }
        return key_map.get(provider)

    def _infer_provider(self, model_name: str) -> str:
        """
        Infer provider from model name

        Args:
            model_name: Model name (e.g., "gpt-4", "claude-3-5-sonnet")

        Returns:
            Provider name
        """
        model_lower = model_name.lower()

        if "gpt" in model_lower or "o1" in model_lower:
            return "openai"
        elif "claude" in model_lower:
            return "anthropic"
        elif "gemini" in model_lower:
            return "google"
        elif "grok" in model_lower:
            return "xai"
        elif "llama" in model_lower or "mistral" in model_lower:
            return "ollama"
        else:
            # Default to OpenAI
            logger.warning(f"Unknown model '{model_name}', defaulting to OpenAI")
            return "openai"

    def clear_cache(self):
        """Clear LLM cache (useful for testing or config changes)"""
        self._llm_cache.clear()
        logger.info("LLM cache cleared")

    def get_cache_stats(self) -> Dict[str, int]:
        """Get cache statistics"""
        return {
            "cached_llms": len(self._llm_cache),
            "cache_keys": list(self._llm_cache.keys()),
        }
