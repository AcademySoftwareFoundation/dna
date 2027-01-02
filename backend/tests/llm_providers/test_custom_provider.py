"""Tests for the Custom LLM provider."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from dna.llm_providers.custom_provider import CustomProvider


class TestCustomProviderInit:
    """Tests for Custom provider initialization."""

    def test_init_with_api_key(self):
        """Test initialization with explicit API key."""
        provider = CustomProvider(api_key="test-key", model="custom-model")
        assert provider.api_key == "test-key"
        assert provider.model == "custom-model"

    def test_init_from_env_var(self):
        """Test initialization from environment variables."""
        with patch.dict(
            "os.environ",
            {"CUSTOM_LLM_API_KEY": "env-key", "CUSTOM_LLM_MODEL": "custom-env"},
            clear=True,
        ):
            provider = CustomProvider()
            assert provider.api_key == "env-key"
            assert provider.model == "custom-env"

    def test_init_default_model(self):
        """Test that default model is llama3.2:latest."""
        with patch.dict("os.environ", {}, clear=True):
            provider = CustomProvider(api_key="test-key")
            assert provider.model == "llama3.2:latest"

    # ── URL tests ──────────────────────────────────────────────────────

    @patch("dna.llm_providers.custom_provider.AsyncOpenAI")
    def test_get_provider_client_uses_default_url(self, mock_async_openai):
        """Custom provider should target the default Ollama endpoint by default."""
        with patch.dict("os.environ", {}, clear=True):
            provider = CustomProvider(api_key="test-key", timeout=45.0)
            provider._get_provider_client()

        mock_async_openai.assert_called_once_with(
            api_key="test-key",
            base_url="http://host.docker.internal:11434/v1",
            timeout=45.0,
        )

    @patch("dna.llm_providers.custom_provider.AsyncOpenAI")
    def test_get_provider_client_uses_env_override_for_url(self, mock_async_openai):
        """Custom provider should allow overriding the URL via env var."""
        with patch.dict(
            "os.environ",
            {"CUSTOM_LLM_URL": "https://example.test/v1/"},
            clear=False,
        ):
            provider = CustomProvider(api_key="test-key", timeout=45.0)
            provider._get_provider_client()

        mock_async_openai.assert_called_once_with(
            api_key="test-key",
            base_url="https://example.test/v1/",
            timeout=45.0,
        )


class TestCustomProviderReasoningEffort:
    """Tests for CUSTOM_LLM_REASONING_EFFORT."""

    @staticmethod
    def _provider():
        provider = CustomProvider(api_key="test-key", model="custom-model")
        response = MagicMock()
        response.choices[0].message.content = "A note."
        response.choices[0].message.tool_calls = None
        provider._client = MagicMock()
        provider._client.chat.completions.create = AsyncMock(return_value=response)
        return provider, provider._client.chat.completions.create

    @pytest.mark.parametrize("env", [{}, {"CUSTOM_LLM_REASONING_EFFORT": ""}])
    async def test_not_sent_when_unset(self, env):
        """Servers that reject the parameter must not receive it by default."""
        with patch.dict("os.environ", env, clear=True):
            provider, create = self._provider()
            await provider.generate_note("p", "t", "c", "n")

        assert "reasoning_effort" not in create.call_args.kwargs

    async def test_sent_for_notes_and_tool_use(self):
        """Both note generation and the tool loop send the configured value."""
        with patch.dict(
            "os.environ", {"CUSTOM_LLM_REASONING_EFFORT": "none"}, clear=True
        ):
            provider, create = self._provider()
            await provider.generate_note("p", "t", "c", "n")
            await provider.generate_with_tools("s", "u", [], AsyncMock())

        assert [c.kwargs["reasoning_effort"] for c in create.call_args_list] == [
            "none",
            "none",
        ]

    @patch("dna.llm_providers.llm_provider_base.instructor.from_openai")
    async def test_sent_for_structured_extraction(self, mock_from_openai):
        """QC checks send it in the tool phase and the structured extraction."""
        extract = AsyncMock()
        mock_from_openai.return_value.chat.completions.create = extract
        with patch.dict(
            "os.environ", {"CUSTOM_LLM_REASONING_EFFORT": "none"}, clear=True
        ):
            provider, create = self._provider()
            await provider.generate_structured_with_tools(
                "s", "u", [], AsyncMock(), response_model=MagicMock
            )

        assert create.call_args.kwargs["reasoning_effort"] == "none"
        assert extract.call_args.kwargs["reasoning_effort"] == "none"
