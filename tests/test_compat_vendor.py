"""
Tests for vendor-prefix routing ("openai:model", "google:model", "ollama:model").

Split out from test_compat.py to isolate pure routing-logic concerns from full
API-integration mocking:
- Prefix parsing (regex `([^:]+):(.*)`) across empty/unknown/malformed inputs.
- Legacy model names (no prefix) still route correctly for backward compat.
- Empty prefix ("openai:") delegates to the provider's own default-model logic
  rather than being treated as an error.
"""

import copy

import pytest
from unittest.mock import patch

# Set dummy API keys for all tests
import os
os.environ["GEMINI_API_KEY"] = "dummy"
os.environ["OPENAI_API_KEY"] = "dummy"

from llm7shi.compat import OPENAI_COMPATIBLE_VENDORS, generate_with_schema


class TestVendorPrefixSelection:
    """Test vendor prefix model selection logic"""
    
    @patch('llm7shi.compat._generate_with_openai')
    def test_openai_vendor_prefix(self, mock_openai):
        """Test OpenAI vendor prefix routing"""
        mock_openai.return_value = "prefix_response"
        
        result = generate_with_schema(
            contents=["Test"],
            model="openai:gpt-4.1-mini"
        )
        
        assert result == "prefix_response"
        mock_openai.assert_called_once()
        # Check that vendor prefix was removed
        call_args = mock_openai.call_args
        assert call_args[0][0] == "gpt-4.1-mini"
    
    @patch('llm7shi.compat._generate_with_gemini')
    def test_google_vendor_prefix(self, mock_gemini):
        """Test Google vendor prefix routing"""
        mock_gemini.return_value = "google_response"
        
        result = generate_with_schema(
            contents=["Test"],
            model="google:gemini-2.5-flash"
        )
        
        assert result == "google_response"
        mock_gemini.assert_called_once()
        # Check that vendor prefix was removed
        call_args = mock_gemini.call_args
        assert call_args[0][0] == "gemini-2.5-flash"
    
    @patch('llm7shi.compat._generate_with_openai')
    def test_empty_openai_prefix(self, mock_openai):
        """Test empty OpenAI prefix uses default model"""
        mock_openai.return_value = "empty_response"
        
        result = generate_with_schema(
            contents=["Test"],
            model="openai:"
        )
        
        assert result == "empty_response"
        mock_openai.assert_called_once()
        # Check that empty string was passed (will use default model)
        call_args = mock_openai.call_args
        assert call_args[0][0] == ""
    
    @patch('llm7shi.compat._generate_with_gemini')
    def test_empty_google_prefix(self, mock_gemini):
        """Test empty Google prefix uses default model"""
        mock_gemini.return_value = "empty_google_response"
        
        result = generate_with_schema(
            contents=["Test"],
            model="google:"
        )
        
        assert result == "empty_google_response"
        mock_gemini.assert_called_once()
        # Check that empty string was passed (will use default model)
        call_args = mock_gemini.call_args
        assert call_args[0][0] == ""
    
    @patch('llm7shi.compat._generate_with_ollama')
    def test_ollama_vendor_prefix(self, mock_ollama):
        """Test Ollama vendor prefix routing"""
        mock_ollama.return_value = "ollama_response"
        
        result = generate_with_schema(
            contents=["Test"],
            model="ollama:qwen3:4b"
        )
        
        assert result == "ollama_response"
        mock_ollama.assert_called_once()
        # Check that vendor prefix was removed
        call_args = mock_ollama.call_args
        assert call_args[0][0] == "qwen3:4b"
    
    @patch('llm7shi.compat._generate_with_ollama')
    def test_empty_ollama_prefix(self, mock_ollama):
        """Test empty Ollama prefix uses default model"""
        mock_ollama.return_value = "empty_ollama_response"
        
        result = generate_with_schema(
            contents=["Test"],
            model="ollama:"
        )
        
        assert result == "empty_ollama_response"
        mock_ollama.assert_called_once()
        # Check that empty string was passed (will use default model)
        call_args = mock_ollama.call_args
        assert call_args[0][0] == ""
    
    def test_unsupported_vendor_prefix(self):
        """Test unsupported vendor prefix raises ValueError"""
        # Must fail fast with a clear message rather than silently defaulting to a provider
        with pytest.raises(ValueError, match="Unsupported vendor prefix: unknown"):
            generate_with_schema(
                contents=["Test"],
                model="unknown:some-model"
            )
    
    @patch('llm7shi.compat._generate_with_gemini')
    def test_backward_compatibility_gemini(self, mock_gemini):
        """Test backward compatibility for gemini models without prefix"""
        mock_gemini.return_value = "compat_response"
        
        result = generate_with_schema(
            contents=["Test"],
            model="gemini-2.5-flash"
        )
        
        assert result == "compat_response"
        mock_gemini.assert_called_once()
        call_args = mock_gemini.call_args
        assert call_args[0][0] == "gemini-2.5-flash"
    
    @patch('llm7shi.compat._generate_with_openai')
    def test_backward_compatibility_openai(self, mock_openai):
        """Test backward compatibility for non-gemini models without prefix"""
        mock_openai.return_value = "compat_openai_response"
        
        result = generate_with_schema(
            contents=["Test"],
            model="gpt-4.1-mini"
        )
        
        assert result == "compat_openai_response"
        mock_openai.assert_called_once()
        call_args = mock_openai.call_args
        assert call_args[0][0] == "gpt-4.1-mini"
    
    @patch('llm7shi.compat._generate_with_openai')
    def test_unknown_model_defaults_to_openai(self, mock_openai):
        """Test unknown model name defaults to OpenAI"""
        mock_openai.return_value = "unknown_model_response"

        result = generate_with_schema(
            contents=["Test"],
            model="some-unknown-model"
        )

        assert result == "unknown_model_response"
        mock_openai.assert_called_once()
        call_args = mock_openai.call_args
        assert call_args[0][0] == "some-unknown-model"


class TestBaseUrlAndApiKeyEnvParsing:
    """Test base_url and api_key_env parsing from model string"""
    # Pipe delimiter lets users specify a custom endpoint's key env var explicitly
    # while keeping the simpler @base_url form backward compatible

    @patch('llm7shi.openai.generate_content')
    def test_model_with_base_url_only(self, mock_generate):
        """Test model@base_url syntax without api_key_env"""
        mock_generate.return_value = "response"

        result = generate_with_schema(
            contents=["Test"],
            model="openai:gpt-4@http://localhost:8080/v1"
        )

        assert result == "response"
        mock_generate.assert_called_once()

        # Check that base_url was extracted and api_key_env is None
        call_kwargs = mock_generate.call_args.kwargs
        assert call_kwargs["base_url"] == "http://localhost:8080/v1"
        assert call_kwargs["api_key_env"] is None

        # Check that model name was cleaned
        assert mock_generate.call_args.kwargs["model"] == "gpt-4"

    @patch('llm7shi.openai.generate_content')
    def test_model_with_base_url_and_api_key_env(self, mock_generate):
        """Test model@base_url|api_key_env syntax"""
        mock_generate.return_value = "response"

        result = generate_with_schema(
            contents=["Test"],
            model="openai:gpt-4@http://localhost:8080/v1|MY_API_KEY"
        )

        assert result == "response"
        mock_generate.assert_called_once()

        # Check that both base_url and api_key_env were extracted
        call_kwargs = mock_generate.call_args.kwargs
        assert call_kwargs["base_url"] == "http://localhost:8080/v1"
        assert call_kwargs["api_key_env"] == "MY_API_KEY"

        # Check that model name was cleaned
        assert mock_generate.call_args.kwargs["model"] == "gpt-4"

    @patch('llm7shi.openai.generate_content')
    def test_model_without_base_url(self, mock_generate):
        """Test model without @base_url syntax"""
        mock_generate.return_value = "response"

        result = generate_with_schema(
            contents=["Test"],
            model="openai:gpt-4.1-mini"
        )

        assert result == "response"
        mock_generate.assert_called_once()

        # Check that base_url and api_key_env are None
        call_kwargs = mock_generate.call_args.kwargs
        assert call_kwargs["base_url"] is None
        assert call_kwargs["api_key_env"] is None

        # Check that model name was preserved
        assert mock_generate.call_args.kwargs["model"] == "gpt-4.1-mini"

    @patch('llm7shi.openai.generate_content')
    def test_base_url_with_port(self, mock_generate):
        """Test base_url with port number (colon in URL)"""
        mock_generate.return_value = "response"

        result = generate_with_schema(
            contents=["Test"],
            model="openai:llama.cpp/gpt-oss@http://192.168.x.y:8080/v1|CUSTOM_KEY"
        )

        assert result == "response"
        mock_generate.assert_called_once()

        # Check that URL with port was parsed correctly
        call_kwargs = mock_generate.call_args.kwargs
        assert call_kwargs["base_url"] == "http://192.168.x.y:8080/v1"
        assert call_kwargs["api_key_env"] == "CUSTOM_KEY"
        assert mock_generate.call_args.kwargs["model"] == "llama.cpp/gpt-oss"

    @patch('llm7shi.openai.generate_content')
    def test_empty_api_key_env(self, mock_generate):
        """Test model@base_url| with empty api_key_env"""
        mock_generate.return_value = "response"

        result = generate_with_schema(
            contents=["Test"],
            model="openai:gpt-4@http://localhost:8080/v1|"
        )

        assert result == "response"
        mock_generate.assert_called_once()

        # Check that empty string api_key_env was extracted
        call_kwargs = mock_generate.call_args.kwargs
        assert call_kwargs["base_url"] == "http://localhost:8080/v1"
        assert call_kwargs["api_key_env"] == ""

    @patch('llm7shi.openai.generate_content')
    def test_api_key_env_with_underscores(self, mock_generate):
        """Test api_key_env with underscores and numbers"""
        mock_generate.return_value = "response"

        result = generate_with_schema(
            contents=["Test"],
            model="openai:gpt-4@http://localhost:8080/v1|MY_CUSTOM_API_KEY_123"
        )

        assert result == "response"
        mock_generate.assert_called_once()

        # Check that api_key_env with special characters was parsed
        call_kwargs = mock_generate.call_args.kwargs
        assert call_kwargs["api_key_env"] == "MY_CUSTOM_API_KEY_123"


class TestOpenAICompatibleVendors:
    """Test OpenAI-compatible vendor prefixes (openrouter, groq, grok, sarashina)"""
    # Covers both automatic base_url/api_key_env defaults and that user-specified
    # @base_url|api_key_env overrides still take precedence

    @patch('llm7shi.openai.generate_content')
    def test_openrouter_with_default_model(self, mock_generate):
        """Test openrouter: prefix uses default model"""
        mock_generate.return_value = "response"

        result = generate_with_schema(
            contents=["Test"],
            model="openrouter:"
        )

        assert result == "response"
        mock_generate.assert_called_once()

        # Check that default model and vendor config were applied
        call_kwargs = mock_generate.call_args.kwargs
        assert call_kwargs["model"] == "google/gemma-4-31b-it:free"
        assert call_kwargs["base_url"] == "https://openrouter.ai/api/v1"
        assert call_kwargs["api_key_env"] == "OPENROUTER_API_KEY"

    @patch('llm7shi.openai.generate_content')
    def test_openrouter_with_specific_model(self, mock_generate):
        """Test openrouter: prefix with specific model"""
        mock_generate.return_value = "response"

        result = generate_with_schema(
            contents=["Test"],
            model="openrouter:anthropic/claude-3.5-sonnet"
        )

        assert result == "response"
        mock_generate.assert_called_once()

        # Check that vendor config was applied to specified model
        call_kwargs = mock_generate.call_args.kwargs
        assert call_kwargs["model"] == "anthropic/claude-3.5-sonnet"
        assert call_kwargs["base_url"] == "https://openrouter.ai/api/v1"
        assert call_kwargs["api_key_env"] == "OPENROUTER_API_KEY"

    @patch('llm7shi.openai.generate_content')
    def test_groq_vendor_prefix(self, mock_generate):
        """Test groq: vendor prefix"""
        mock_generate.return_value = "response"

        result = generate_with_schema(
            contents=["Test"],
            model="groq:llama-3.3-70b-versatile"
        )

        assert result == "response"
        mock_generate.assert_called_once()

        # Check that groq vendor config was applied
        call_kwargs = mock_generate.call_args.kwargs
        assert call_kwargs["model"] == "llama-3.3-70b-versatile"
        assert call_kwargs["base_url"] == "https://api.groq.com/openai/v1"
        assert call_kwargs["api_key_env"] == "GROQ_API_KEY"

    @patch('llm7shi.openai.generate_content')
    def test_grok_vendor_prefix(self, mock_generate):
        """Test grok: vendor prefix"""
        mock_generate.return_value = "response"

        result = generate_with_schema(
            contents=["Test"],
            model="grok:grok-4-1"
        )

        assert result == "response"
        mock_generate.assert_called_once()

        # Check that grok vendor config was applied
        call_kwargs = mock_generate.call_args.kwargs
        assert call_kwargs["model"] == "grok-4-1"
        assert call_kwargs["base_url"] == "https://api.x.ai/v1"
        assert call_kwargs["api_key_env"] == "XAI_API_KEY"

    @patch('llm7shi.openai.generate_content')
    def test_sarashina_default_model(self, mock_generate):
        """Test sarashina: prefix with empty model uses default and drops stream_options"""
        mock_generate.return_value = "response"

        generate_with_schema(contents=["Test"], model="sarashina:")

        call_kwargs = mock_generate.call_args.kwargs
        assert call_kwargs["model"] == "sarashina3-mini"
        assert call_kwargs["base_url"] == "https://api.sarashina.ai/v1"
        assert call_kwargs["api_key_env"] == "SARASHINA_API_KEY"
        # rejected with a 400 (Invalid JSON or disallowed fields)
        assert call_kwargs["send_stream_options"] is False

    @patch('llm7shi.openai.generate_content')
    def test_other_vendors_send_stream_options(self, mock_generate):
        """Only vendors that opt out drop stream_options; others need it for usage"""
        mock_generate.return_value = "response"

        generate_with_schema(contents=["Test"], model="groq:llama-3.3-70b-versatile")

        assert mock_generate.call_args.kwargs["send_stream_options"] is True

    @patch('llm7shi.openai.generate_content')
    def test_openrouter_with_custom_url(self, mock_generate):
        """Test that user-specified @base_url is not overridden"""
        mock_generate.return_value = "response"

        result = generate_with_schema(
            contents=["Test"],
            model="openrouter:custom-model@http://custom-url/v1|MY_KEY"
        )

        assert result == "response"
        mock_generate.assert_called_once()

        # Check that user's custom URL was preserved (no vendor defaults applied)
        call_kwargs = mock_generate.call_args.kwargs
        assert call_kwargs["model"] == "custom-model"
        assert call_kwargs["base_url"] == "http://custom-url/v1"
        assert call_kwargs["api_key_env"] == "MY_KEY"

    @patch('llm7shi.openai.generate_content')
    def test_groq_default_model(self, mock_generate):
        """Test groq: prefix with empty model uses default"""
        mock_generate.return_value = "response"

        result = generate_with_schema(
            contents=["Test"],
            model="groq:"
        )

        assert result == "response"
        mock_generate.assert_called_once()

        # Check that default groq model was used
        call_kwargs = mock_generate.call_args.kwargs
        assert call_kwargs["model"] == "llama-3.1-8b-instant"
        assert call_kwargs["base_url"] == "https://api.groq.com/openai/v1"
        assert call_kwargs["api_key_env"] == "GROQ_API_KEY"


class TestLlamaCppPrefix:
    """Test llama.cpp: vendor prefix"""
    # Unlike OPENAI_COMPATIBLE_VENDORS, there's no api_key_env (llama-server needs no
    # key) and the localhost:9931 default only applies when OPENAI_BASE_URL is unset,
    # since that env var is honored by the underlying OpenAI() client itself.

    @pytest.fixture(autouse=True)
    def _no_llama_cpp_host(self, monkeypatch):
        monkeypatch.delenv("LLAMA_CPP_HOST", raising=False)

    @pytest.mark.parametrize("host, expected", [
        ("192.168.x.y", "http://192.168.x.y:9931/v1"),
        ("192.168.x.y:8080", "http://192.168.x.y:8080/v1"),
    ])
    @patch('llm7shi.openai.generate_content')
    def test_llama_cpp_host(self, mock_generate, host, expected, monkeypatch):
        """LLAMA_CPP_HOST wins over OPENAI_BASE_URL; port 9931 when omitted"""
        monkeypatch.setenv("LLAMA_CPP_HOST", host)
        monkeypatch.setenv("OPENAI_BASE_URL", "http://192.168.x.y:8000/v1")
        mock_generate.return_value = "response"

        generate_with_schema(contents=["Test"], model="llama.cpp:my-model")

        assert mock_generate.call_args.kwargs["base_url"] == expected

    @patch('llm7shi.openai.generate_content')
    def test_default_url_when_env_unset(self, mock_generate, monkeypatch):
        """No @base_url and no OPENAI_BASE_URL: defaults to localhost:9931"""
        monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
        mock_generate.return_value = "response"

        result = generate_with_schema(
            contents=["Test"],
            model="llama.cpp:my-model"
        )

        assert result == "response"
        call_kwargs = mock_generate.call_args.kwargs
        assert call_kwargs["model"] == "my-model"
        assert call_kwargs["base_url"] == "http://localhost:9931/v1"
        assert call_kwargs["api_key_env"] is None

    @patch('llm7shi.openai.generate_content')
    def test_no_default_url_when_env_set(self, mock_generate, monkeypatch):
        """OPENAI_BASE_URL set: no @base_url is added, letting the client use the env var"""
        monkeypatch.setenv("OPENAI_BASE_URL", "http://192.168.x.y:8080/v1")
        mock_generate.return_value = "response"

        result = generate_with_schema(
            contents=["Test"],
            model="llama.cpp:my-model"
        )

        assert result == "response"
        call_kwargs = mock_generate.call_args.kwargs
        assert call_kwargs["model"] == "my-model"
        assert call_kwargs["base_url"] is None

    @patch('llm7shi.openai.generate_content')
    def test_explicit_url_not_overridden(self, mock_generate, monkeypatch):
        """User-specified @base_url takes precedence over the localhost default"""
        monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
        mock_generate.return_value = "response"

        result = generate_with_schema(
            contents=["Test"],
            model="llama.cpp:my-model@http://192.168.x.y:8080/v1"
        )

        assert result == "response"
        call_kwargs = mock_generate.call_args.kwargs
        assert call_kwargs["model"] == "my-model"
        assert call_kwargs["base_url"] == "http://192.168.x.y:8080/v1"

    @patch('llm7shi.openai.generate_content')
    def test_empty_model_uses_placeholder(self, mock_generate, monkeypatch):
        """Empty model name after the prefix gets a display-only placeholder"""
        monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
        mock_generate.return_value = "response"

        result = generate_with_schema(
            contents=["Test"],
            model="llama.cpp:"
        )

        assert result == "response"
        call_kwargs = mock_generate.call_args.kwargs
        assert call_kwargs["model"] == "local"
        assert call_kwargs["base_url"] == "http://localhost:9931/v1"


class TestStrataPrefix:
    """strata: is handled like llama.cpp: but with its own endpoint and no default model"""

    @pytest.fixture(autouse=True)
    def _no_strata_host(self, monkeypatch):
        monkeypatch.delenv("STRATA_HOST", raising=False)

    @patch('llm7shi.openai.generate_content')
    def test_default_url(self, mock_generate, monkeypatch):
        monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
        mock_generate.return_value = "response"

        generate_with_schema(contents=["Test"], model="strata:my-model",
                             include_thoughts=False, reasoning_effort="low")

        call_kwargs = mock_generate.call_args.kwargs
        assert call_kwargs["model"] == "my-model"
        assert call_kwargs["base_url"] == "http://127.0.0.1:47831/v1"
        assert call_kwargs["api_key_env"] is None
        assert call_kwargs["include_thoughts"] is False
        assert call_kwargs["reasoning_effort"] == "low"

    @patch('llm7shi.openai.generate_content')
    def test_env_url(self, mock_generate, monkeypatch):
        monkeypatch.setenv("OPENAI_BASE_URL", "http://192.168.x.y:8000/v1")
        mock_generate.return_value = "response"

        generate_with_schema(contents=["Test"], model="strata:my-model")

        assert mock_generate.call_args.kwargs["base_url"] is None

    @patch('llm7shi.openai.generate_content')
    def test_explicit_url(self, mock_generate, monkeypatch):
        monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
        mock_generate.return_value = "response"

        generate_with_schema(contents=["Test"], model="strata:my-model@http://192.168.x.y:8000/v1")

        assert mock_generate.call_args.kwargs["base_url"] == "http://192.168.x.y:8000/v1"

    @pytest.mark.parametrize("host, expected", [
        ("192.168.x.y", "http://192.168.x.y:47832/v1"),
        ("192.168.x.y:8080", "http://192.168.x.y:8080/v1"),
        ("https://strata.example/", "https://strata.example:47832/v1"),
    ])
    @patch('llm7shi.openai.generate_content')
    def test_strata_host(self, mock_generate, host, expected, monkeypatch):
        """STRATA_HOST wins over OPENAI_BASE_URL; port 47832 when omitted"""
        monkeypatch.setenv("STRATA_HOST", host)
        monkeypatch.setenv("OPENAI_BASE_URL", "http://192.168.x.y:8000/v1")
        mock_generate.return_value = "response"

        generate_with_schema(contents=["Test"], model="strata:my-model")

        assert mock_generate.call_args.kwargs["base_url"] == expected

    @patch('llm7shi.openai.generate_content')
    def test_explicit_url_over_strata_host(self, mock_generate, monkeypatch):
        monkeypatch.setenv("STRATA_HOST", "192.168.x.y")
        mock_generate.return_value = "response"

        generate_with_schema(contents=["Test"], model="strata:my-model@http://192.168.x.y:8000/v1")

        assert mock_generate.call_args.kwargs["base_url"] == "http://192.168.x.y:8000/v1"

    @patch('llm7shi.openai.generate_content')
    def test_hosts_not_shared(self, mock_generate, monkeypatch):
        """Each vendor reads only its own host variable"""
        monkeypatch.setenv("STRATA_HOST", "192.168.x.y")
        monkeypatch.setenv("LLAMA_CPP_HOST", "192.168.x.z")
        monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
        mock_generate.return_value = "response"

        generate_with_schema(contents=["Test"], model="llama.cpp:my-model")
        assert mock_generate.call_args.kwargs["base_url"] == "http://192.168.x.z:9931/v1"
        generate_with_schema(contents=["Test"], model="strata:my-model")
        assert mock_generate.call_args.kwargs["base_url"] == "http://192.168.x.y:47832/v1"

    @pytest.mark.parametrize("vendor, key_env", [("llama.cpp", "LLAMA_CPP_API_KEY"), ("strata", "STRATA_API_KEY")])
    @patch('llm7shi.openai.generate_content')
    def test_api_key_env(self, mock_generate, vendor, key_env, monkeypatch):
        """The vendor's key variable is sent when set, to the resolved endpoint only"""
        monkeypatch.delenv("LLAMA_CPP_HOST", raising=False)
        monkeypatch.setenv("STRATA_HOST", "192.168.x.y")
        monkeypatch.setenv("OPENAI_BASE_URL", "http://192.168.x.z:8000/v1")
        mock_generate.return_value = "response"

        generate_with_schema(contents=["Test"], model=f"{vendor}:my-model")
        assert mock_generate.call_args.kwargs["api_key_env"] is None

        monkeypatch.setenv(key_env, "secret")
        generate_with_schema(contents=["Test"], model=f"{vendor}:my-model")
        kwargs = mock_generate.call_args.kwargs
        assert kwargs["model"] == "my-model" and kwargs["api_key_env"] == key_env
        # OPENAI_BASE_URL is resolved here, since "|ENV" needs an endpoint before it
        expected = "http://192.168.x.y:47832/v1" if vendor == "strata" else "http://192.168.x.z:8000/v1"
        assert kwargs["base_url"] == expected

        # an explicit "@" names its own key, so the variable is not sent there
        generate_with_schema(contents=["Test"], model=f"{vendor}:my-model@http://other:1/v1")
        assert mock_generate.call_args.kwargs["api_key_env"] is None

    @pytest.mark.parametrize("model", ["strata:", "strata:@http://192.168.x.y:8000/v1"])
    @patch('llm7shi.openai.generate_content')
    def test_empty_model_raises(self, mock_generate, model, monkeypatch):
        monkeypatch.delenv("OPENAI_BASE_URL", raising=False)

        with pytest.raises(ValueError, match="model name"):
            generate_with_schema(contents=["Test"], model=model)
        mock_generate.assert_not_called()


class TestOpenRouterReasoningControl:
    """Test reasoning control via include_thoughts (OpenRouter only) and reasoning_effort"""
    # enabled must be sent explicitly for both states: some models (e.g. google/gemma)
    # don't emit reasoning unless requested, and the control must not leak to other vendors

    @patch('llm7shi.openai.generate_content')
    def test_openrouter_disable_reasoning(self, mock_generate):
        """include_thoughts=False disables reasoning for openrouter via enabled=False"""
        mock_generate.return_value = "response"

        generate_with_schema(
            contents=["Test"],
            model="openrouter:anthropic/claude-3.5-sonnet",
            include_thoughts=False,
        )

        call_kwargs = mock_generate.call_args.kwargs
        assert call_kwargs["extra_body"] == {"reasoning": {"enabled": False}}

    @patch('llm7shi.openai.generate_content')
    def test_openrouter_default_enables_reasoning(self, mock_generate):
        """Default include_thoughts explicitly enables reasoning for openrouter"""
        mock_generate.return_value = "response"

        generate_with_schema(
            contents=["Test"],
            model="openrouter:anthropic/claude-3.5-sonnet",
        )

        call_kwargs = mock_generate.call_args.kwargs
        assert call_kwargs["extra_body"] == {"reasoning": {"enabled": True}}

    @pytest.mark.parametrize("kwargs, expected", [
        ({"reasoning_effort": "low"}, {"reasoning": {"effort": "low", "enabled": True}}),
        # the argument wins over both spellings in extra_body; other fields survive
        ({"reasoning_effort": "low",
          "extra_body": {"reasoning": {"effort": "high", "exclude": True},
                         "reasoning_effort": "high", "provider": {"sort": "price"}}},
         {"reasoning": {"effort": "low", "exclude": True, "enabled": True},
          "provider": {"sort": "price"}}),
        # off wins, and no effort is sent alongside enabled=False
        ({"reasoning_effort": "low", "include_thoughts": False}, {"reasoning": {"enabled": False}}),
        ({"reasoning_effort": "low", "include_thoughts": False,
          "extra_body": {"reasoning": {"effort": "high"}}}, {"reasoning": {"enabled": False}}),
        ({"reasoning_effort": "none"}, {"reasoning": {"enabled": False}}),
        # effort given only through extra_body keeps working
        ({"extra_body": {"reasoning": {"effort": "low"}}},
         {"reasoning": {"effort": "low", "enabled": True}}),
    ])
    @patch('llm7shi.openai.OpenAI')
    def test_openrouter_reasoning_effort(self, mock_openai_cls, kwargs, expected, monkeypatch):
        """reasoning_effort goes into reasoning.effort only, never the top-level param"""
        monkeypatch.setenv("OPENROUTER_API_KEY", "dummy")
        mock_create = mock_openai_cls.return_value.chat.completions.create
        mock_create.return_value = iter([])
        original = copy.deepcopy(kwargs)

        generate_with_schema(contents=["Test"], model="openrouter:some/model",
                             file=None, show_params=False, **kwargs)

        sent = mock_create.call_args.kwargs
        assert sent["extra_body"] == expected
        assert "reasoning_effort" not in sent
        assert kwargs == original

    @pytest.mark.parametrize("vendor", ["groq", "grok", "cerebras", "sarashina"])
    @patch('llm7shi.openai.OpenAI')
    def test_other_vendors_reasoning_effort(self, mock_openai_cls, vendor, monkeypatch):
        """Other vendors get the top-level param, only when given; it wins over extra_body"""
        monkeypatch.setenv(OPENAI_COMPATIBLE_VENDORS[vendor]["api_key_env"], "dummy")
        mock_create = mock_openai_cls.return_value.chat.completions.create
        mock_create.side_effect = lambda **kwargs: iter([])

        def send(**kwargs):
            generate_with_schema(contents=["Test"], model=f"{vendor}:some-model",
                                 file=None, show_params=False, **kwargs)
            return mock_create.call_args.kwargs

        sent = send(reasoning_effort="low")
        assert sent["reasoning_effort"] == "low"
        assert "extra_body" not in sent

        assert "reasoning_effort" not in send()

        body = {"reasoning_effort": "high", "top_k": 20}
        sent = send(reasoning_effort="low", extra_body=body)
        assert sent["reasoning_effort"] == "low"
        assert sent["extra_body"] == {"top_k": 20}
        assert body == {"reasoning_effort": "high", "top_k": 20}

    @patch('llm7shi.openai.generate_content')
    def test_groq_no_reasoning_control(self, mock_generate):
        """include_thoughts control is openrouter-only; groq is unaffected"""
        mock_generate.return_value = "response"

        generate_with_schema(
            contents=["Test"],
            model="groq:llama-3.3-70b-versatile",
            include_thoughts=False,
        )

        call_kwargs = mock_generate.call_args.kwargs
        assert "extra_body" not in call_kwargs

    @pytest.mark.parametrize("kwargs, expected_think", [
        ({}, True),
        ({"include_thoughts": False}, False),
        ({"include_thoughts": None}, None),
        ({"reasoning_effort": "low"}, "low"),
        ({"reasoning_effort": "xhigh"}, "xhigh"),
        # native /api/chat rejects "none" or keeps thinking, so map it to False
        ({"reasoning_effort": "none"}, False),
        # off wins over an effort, matching OpenRouter
        ({"reasoning_effort": "high", "include_thoughts": False}, False),
        ({"reasoning_effort": "low", "include_thoughts": None}, "low"),
        ({"reasoning_effort": "none", "include_thoughts": None}, False),
    ])
    @patch('llm7shi.ollama.generate_content')
    def test_ollama_reasoning_effort(self, mock_generate, kwargs, expected_think):
        """reasoning_effort reaches Ollama as `think`, with "none" and off mapped to False"""
        mock_generate.return_value = "response"

        generate_with_schema(
            contents=["Test"],
            model="ollama:qwen3.8",
            file=None,
            show_params=False,
            **kwargs,
        )

        assert mock_generate.call_args.kwargs["think"] is expected_think or \
            mock_generate.call_args.kwargs["think"] == expected_think
        assert type(mock_generate.call_args.kwargs["think"]) is type(expected_think)


class TestExtraBody:
    """Test extra_body forwarding to OpenAI-compatible vendors"""
    # rejected on google:/ollama:, which have no such mechanism, since a silently
    # dropped field (e.g. a template variable) changes the output without an error

    @pytest.mark.parametrize("model", ["llama.cpp:plamo", "openai:m@http://localhost:8000/v1",
                                       "gpt-4.1-mini", "groq:llama-3.3-70b-versatile"])
    @patch('llm7shi.openai.generate_content')
    def test_forwarded(self, mock_generate, model, monkeypatch):
        monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
        monkeypatch.setenv("GROQ_API_KEY", "dummy")
        mock_generate.return_value = "response"
        body = {"chat_template_kwargs": {"target_lang": "en"}, "top_k": 20}

        generate_with_schema(contents=["Test"], model=model, extra_body=body)

        assert mock_generate.call_args.kwargs["extra_body"] == body

    @patch('llm7shi.openai.generate_content')
    def test_no_extra_body_when_empty(self, mock_generate):
        mock_generate.return_value = "response"

        generate_with_schema(contents=["Test"], model="llama.cpp:plamo")
        assert "extra_body" not in mock_generate.call_args.kwargs

        generate_with_schema(contents=["Test"], model="llama.cpp:plamo", extra_body={})
        assert "extra_body" not in mock_generate.call_args.kwargs

    @patch('llm7shi.openai.generate_content')
    def test_openrouter_merges_reasoning(self, mock_generate, monkeypatch):
        """reasoning.enabled is added without dropping the caller's fields"""
        monkeypatch.setenv("OPENROUTER_API_KEY", "dummy")
        mock_generate.return_value = "response"
        body = {"reasoning": {"effort": "high"}, "provider": {"sort": "price"}}

        generate_with_schema(contents=["Test"], model="openrouter:some/model",
                             include_thoughts=False, extra_body=body)

        assert mock_generate.call_args.kwargs["extra_body"] == {
            "reasoning": {"effort": "high", "enabled": False},
            "provider": {"sort": "price"},
        }
        assert body == {"reasoning": {"effort": "high"}, "provider": {"sort": "price"}}

    @pytest.mark.parametrize("model", ["google:gemini-2.5-flash", "gemini-2.5-flash", "", "ollama:qwen3:4b"])
    def test_unsupported_vendors_raise(self, model):
        with pytest.raises(ValueError, match="extra_body"):
            generate_with_schema(contents=["Test"], model=model, extra_body={"top_k": 20})

    @patch('llm7shi.openai.OpenAI')
    def test_merges_with_enable_thinking(self, mock_openai_cls, monkeypatch):
        """include_thoughts=False adds enable_thinking without dropping the caller's variables"""
        monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
        mock_create = mock_openai_cls.return_value.chat.completions.create
        mock_create.return_value = iter([])
        body = {"chat_template_kwargs": {"target_lang": "en"}}

        generate_with_schema(contents=["Test"], model="llama.cpp:plamo", include_thoughts=False,
                             extra_body=body, file=None, show_params=False)

        sent = mock_create.call_args.kwargs["extra_body"]["chat_template_kwargs"]
        assert sent == {"target_lang": "en", "enable_thinking": False}
        assert body == {"chat_template_kwargs": {"target_lang": "en"}}
