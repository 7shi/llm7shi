"""
Tests for the multi-provider compatibility layer (generate_with_schema).

- Provider routing: same call must reach the right provider function for both
  vendor-prefixed ("openai:...", "google:...") and legacy model names.
- API abstraction: mocks both OpenAI and Gemini SDKs to confirm equivalent
  Response objects come back regardless of provider.
- Schema pipeline: Pydantic -> JSON -> provider-specific schema has several
  transform steps; tests check semantics survive end-to-end.

Vendor-prefix parsing edge cases (empty prefix, unknown vendor, malformed
input) are split out into test_compat_vendor.py.
"""

import pytest
from unittest.mock import patch, MagicMock
from typing import List
from pydantic import BaseModel, Field

# Set dummy API keys for all tests
import os
os.environ["GEMINI_API_KEY"] = "dummy"
os.environ["OPENAI_API_KEY"] = "dummy"

from llm7shi.compat import generate_with_schema


class LocationTemperature(BaseModel):
    """Test Pydantic model for temperature data"""
    location: str
    temperature: float = Field(description="Temperature in Celsius")


class LocationList(BaseModel):
    """Test Pydantic model for list of locations"""
    locations: List[LocationTemperature]


class TestModelSelection:
    """Test model selection logic"""
    
    @patch('llm7shi.compat._generate_with_gemini')
    def test_gemini_model_selection(self, mock_gemini):
        """Test that Gemini models are routed to Gemini function"""
        mock_gemini.return_value = "gemini_response"
        
        result = generate_with_schema(
            contents=["Test"],
            model="google:gemini-2.5-flash"
        )
        
        assert result == "gemini_response"
        mock_gemini.assert_called_once()
    
    @patch('llm7shi.compat._generate_with_openai')
    def test_openai_model_selection(self, mock_openai):
        """Test that OpenAI models are routed to OpenAI function"""
        mock_openai.return_value = "openai_response"
        
        result = generate_with_schema(
            contents=["Test"],
            model="openai:gpt-4.1-mini"
        )
        
        assert result == "openai_response"
        mock_openai.assert_called_once()
    
    @patch('llm7shi.compat._generate_with_gemini')
    def test_default_model_selection(self, mock_gemini):
        """Test default model selection (should use Gemini)"""
        mock_gemini.return_value = "default_response"
        
        result = generate_with_schema(contents=["Test"])
        
        assert result == "default_response"
        mock_gemini.assert_called_once()
        # Check that default model ("") was passed
        call_args = mock_gemini.call_args
        assert call_args[0][0] == ""  # model parameter is first positional arg


class TestGeminiIntegration:
    """Test integration with Gemini API"""
    
    @patch('llm7shi.generate_content_retry')
    def test_basic_gemini_generation(self, mock_generate):
        """Test basic text generation with Gemini"""
        mock_response = MagicMock()
        mock_response.text = "Gemini response"
        mock_generate.return_value = mock_response
        
        result = generate_with_schema(
            contents=["Hello World"],
            model="google:gemini-2.5-flash"
        )
        
        assert result.text == "Gemini response"
        mock_generate.assert_called_once()
    
    @patch('llm7shi.generate_content_retry')
    @patch('llm7shi.config_from_schema')
    def test_gemini_with_pydantic_schema(self, mock_config, mock_generate):
        """Test Gemini generation with Pydantic schema"""
        mock_config.return_value = {"response_schema": "test_schema"}
        mock_response = MagicMock()
        mock_response.text = '{"location": "Tokyo", "temperature": 25.0}'
        mock_generate.return_value = mock_response
        
        result = generate_with_schema(
            contents=["Temperature in Tokyo"],
            schema=LocationTemperature,
            model="google:gemini-2.5-flash"
        )
        
        mock_config.assert_called_once()
        mock_generate.assert_called_once()
        call_args = mock_generate.call_args
        assert call_args[1]['config'] == {"response_schema": "test_schema"}
    
    @patch('llm7shi.generate_content_retry')
    @patch('llm7shi.config_from_schema')
    def test_gemini_with_json_schema(self, mock_config, mock_generate):
        """Test Gemini generation with JSON schema"""
        json_schema = {"type": "object", "properties": {"name": {"type": "string"}}}
        mock_config.return_value = MagicMock()
        mock_response = MagicMock()
        mock_response.text = '{"name": "test"}'
        mock_generate.return_value = mock_response
        
        result = generate_with_schema(
            contents=["Generate name"],
            schema=json_schema,
            model="google:gemini-2.5-flash"
        )
        
        mock_config.assert_called_once_with(json_schema)
        mock_generate.assert_called_once()
        assert result.text == '{"name": "test"}'
    
    @patch('llm7shi.generate_content_retry')
    def test_gemini_with_temperature(self, mock_generate):
        """Test Gemini generation with temperature parameter"""
        mock_response = MagicMock()
        mock_response.text = "Creative response"
        mock_generate.return_value = mock_response
        
        result = generate_with_schema(
            contents=["Be creative"],
            temperature=0.9,
            model="google:gemini-2.5-flash"
        )
        
        call_args = mock_generate.call_args
        config = call_args[1]['config']
        assert config.temperature == 0.9
        assert result.text == "Creative response"
    
    @patch('llm7shi.generate_content_retry')
    def test_gemini_with_system_prompt(self, mock_generate):
        """Test Gemini generation with system prompt"""
        mock_response = MagicMock()
        mock_response.text = "Assistant response"
        mock_generate.return_value = mock_response
        
        result = generate_with_schema(
            contents=["User message"],
            system_prompt="You are helpful",
            model="google:gemini-2.5-flash"
        )
        
        call_args = mock_generate.call_args
        config = call_args[1]['config']
        assert config.system_instruction == ["You are helpful"]
        assert result.text == "Assistant response"


class TestOpenAIIntegration:
    """Test integration with OpenAI API"""
    # Patch llm7shi.openai.OpenAI (not the openai package) since compat delegates to
    # openai.py, which builds a client instance per request rather than reusing a module-level one.
    # base_url is None here (real OpenAI), so these calls go through the Responses API
    # (see TestOpenAIResponsesIntegration); gpt-4.1-mini is a legacy model, so no `reasoning`
    # param is sent, but the transport itself is still Responses, not Chat Completions.

    @patch('llm7shi.openai.OpenAI')
    @patch('llm7shi.compat.contents_to_openai_messages')
    def test_basic_openai_generation(self, mock_messages, mock_openai_class):
        """Test basic text generation with OpenAI"""
        mock_messages.return_value = [{"role": "user", "content": "Hello"}]

        # Mock OpenAI client instance
        mock_client = MagicMock()
        mock_openai_class.return_value = mock_client

        # Mock streaming response
        mock_event = MagicMock()
        mock_event.type = "response.output_text.delta"
        mock_event.delta = "OpenAI response"
        mock_client.responses.create.return_value = [mock_event]

        result = generate_with_schema(
            contents=["Hello World"],
            model="openai:gpt-4.1-mini"
        )

        assert result.text == "OpenAI response"
        mock_client.responses.create.assert_called_once()

    @patch('llm7shi.openai.OpenAI')
    @patch('llm7shi.compat.contents_to_openai_messages')
    @patch('llm7shi.compat.add_additional_properties_false')
    @patch('llm7shi.compat.inline_defs')
    def test_openai_with_pydantic_schema(self, mock_inline, mock_add_props, mock_messages, mock_openai_class):
        """Test OpenAI generation with Pydantic schema"""
        mock_messages.return_value = [{"role": "user", "content": "Test"}]
        mock_add_props.return_value = {"processed": "schema"}
        mock_inline.return_value = {"final": "schema"}

        # Mock OpenAI client instance
        mock_client = MagicMock()
        mock_openai_class.return_value = mock_client
        mock_client.responses.create.return_value = []

        result = generate_with_schema(
            contents=["Temperature data"],
            schema=LocationTemperature,
            model="openai:gpt-4.1-mini"
        )

        # Verify schema processing pipeline
        mock_add_props.assert_called_once()
        mock_inline.assert_called_once()

        # Verify OpenAI API call: response_format is translated to text.format for Responses
        call_args = mock_client.responses.create.call_args
        assert call_args[1]['text']['format']['schema'] == {"processed": "schema"}
    
    @patch('llm7shi.openai.OpenAI')
    @patch('llm7shi.compat.contents_to_openai_messages')
    @patch('llm7shi.compat.add_additional_properties_false')
    @patch('llm7shi.compat.inline_defs')
    def test_openai_with_json_schema(self, mock_inline, mock_add_props, mock_messages, mock_openai_class):
        """Test OpenAI generation with JSON schema"""
        json_schema = {"type": "object", "properties": {"name": {"type": "string"}}}
        mock_messages.return_value = [{"role": "user", "content": "Test"}]
        mock_add_props.return_value = {"processed": "schema"}
        mock_inline.return_value = {"final": "schema"}

        # Mock OpenAI client instance
        mock_client = MagicMock()
        mock_openai_class.return_value = mock_client

        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message = MagicMock()
        mock_response.choices[0].message.content = '{"name": "test"}'
        mock_client.chat.completions.create.return_value = mock_response

        result = generate_with_schema(
            contents=["Generate name"],
            schema=json_schema,
            model="openai:gpt-4.1-mini"
        )

        mock_add_props.assert_called_once_with(json_schema)
        # inline_defs is not called for non-Pydantic schemas in current implementation

    @patch('llm7shi.openai.OpenAI')
    @patch('llm7shi.compat.contents_to_openai_messages')
    def test_openai_with_temperature(self, mock_messages, mock_openai_class):
        """Test OpenAI generation with temperature parameter"""
        mock_messages.return_value = [{"role": "user", "content": "Test"}]

        # Mock OpenAI client instance
        mock_client = MagicMock()
        mock_openai_class.return_value = mock_client
        mock_client.responses.create.return_value = []

        result = generate_with_schema(
            contents=["Be creative"],
            temperature=0.8,
            model="openai:gpt-4.1-mini"
        )

        call_args = mock_client.responses.create.call_args
        assert call_args[1]['temperature'] == 0.8

    @patch('llm7shi.openai.OpenAI')
    @patch('llm7shi.compat.contents_to_openai_messages')
    def test_openai_with_system_prompt(self, mock_messages, mock_openai_class):
        """Test OpenAI generation with system prompt"""
        mock_messages.return_value = [
            {"role": "system", "content": "You are helpful"},
            {"role": "user", "content": "Hello"}
        ]

        # Mock OpenAI client instance
        mock_client = MagicMock()
        mock_openai_class.return_value = mock_client

        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message = MagicMock()
        mock_response.choices[0].message.content = "How can I help?"
        mock_client.chat.completions.create.return_value = mock_response

        result = generate_with_schema(
            contents=["Hello"],
            system_prompt="You are helpful",
            model="openai:gpt-4.1-mini"
        )

        mock_messages.assert_called_with(["Hello"], "You are helpful")


class TestOpenAIResponsesIntegration:
    """Test the Responses API transport, used for every `openai:` call with no
    base_url (real OpenAI); OpenAI-compatible endpoints reached via base_url keep
    using Chat Completions (see test_gpt_oss.py's TestFilterActivation/
    TestReasoningExtraction, which pass base_url explicitly for that reason).
    """

    def _make_event(self, event_type, delta=None):
        event = MagicMock()
        event.type = event_type
        event.delta = delta
        return event

    @patch('llm7shi.openai.OpenAI')
    @patch('llm7shi.compat.contents_to_openai_messages')
    def test_reasoning_summary_captured_as_thoughts(self, mock_messages, mock_openai_class):
        """response.reasoning_summary_text.delta events become result.thoughts,
        response.output_text.delta events become result.text."""
        mock_messages.return_value = [{"role": "user", "content": "Hello"}]

        mock_client = MagicMock()
        mock_openai_class.return_value = mock_client
        mock_client.responses.create.return_value = [
            self._make_event("response.reasoning_summary_text.delta", "Let me "),
            self._make_event("response.reasoning_summary_text.delta", "think."),
            self._make_event("response.output_text.delta", "Hi"),
            self._make_event("response.output_text.delta", "!"),
        ]

        result = generate_with_schema(
            contents=["Hello World"],
            model="openai:o3-mini"
        )

        assert result.thoughts == "Let me think."
        assert result.text == "Hi!"

        call_kwargs = mock_client.responses.create.call_args[1]
        assert call_kwargs["model"] == "o3-mini"
        assert call_kwargs["store"] is False
        assert call_kwargs["reasoning"] == {"effort": "medium", "summary": "auto"}
        assert call_kwargs["input"] == [{"role": "user", "content": [{"type": "input_text", "text": "Hello"}]}]

    @patch('llm7shi.openai.OpenAI')
    @patch('llm7shi.compat.contents_to_openai_messages')
    def test_reasoning_summary_parts_separated(self, mock_messages, mock_openai_class):
        """Each response.reasoning_summary_part.added after the first inserts a
        separator, since the parts' deltas carry none of their own: a blank line
        after a part with a body, a line break after a title-only part."""
        mock_messages.return_value = [{"role": "user", "content": "Hello"}]

        mock_client = MagicMock()
        mock_openai_class.return_value = mock_client
        mock_client.responses.create.return_value = [
            self._make_event("response.reasoning_summary_part.added"),
            self._make_event("response.reasoning_summary_text.delta", "**A**"),
            self._make_event("response.reasoning_summary_part.added"),
            self._make_event("response.reasoning_summary_text.delta", "**B**"),
            self._make_event("response.reasoning_summary_text.delta", "\n\nBody"),
            self._make_event("response.reasoning_summary_part.added"),
            self._make_event("response.reasoning_summary_text.delta", "**C**"),
            self._make_event("response.output_text.delta", "Hi"),
        ]

        result = generate_with_schema(contents=["Hello"], model="openai:o3-mini")

        assert result.thoughts == "**A**\n**B**\n\nBody\n\n**C**"
        assert result.text == "Hi"

    @patch('llm7shi.openai.OpenAI')
    @patch('llm7shi.compat.contents_to_openai_messages')
    def test_system_prompt_becomes_instructions(self, mock_messages, mock_openai_class):
        """The system message is extracted into `instructions`, not left in `input`."""
        mock_messages.return_value = [
            {"role": "system", "content": "You are helpful"},
            {"role": "user", "content": "Hello"},
        ]

        mock_client = MagicMock()
        mock_openai_class.return_value = mock_client
        mock_client.responses.create.return_value = []

        generate_with_schema(
            contents=["Hello"],
            system_prompt="You are helpful",
            model="openai:gpt-5.1"
        )

        call_kwargs = mock_client.responses.create.call_args[1]
        assert call_kwargs["instructions"] == "You are helpful"
        assert call_kwargs["input"] == [{"role": "user", "content": [{"type": "input_text", "text": "Hello"}]}]

    @patch('llm7shi.openai.OpenAI')
    def test_no_system_prompt_omits_instructions(self, mock_openai_class):
        """Without a system prompt `instructions` is left out, not sent as null."""
        mock_client = MagicMock()
        mock_openai_class.return_value = mock_client
        mock_client.responses.create.return_value = []

        generate_with_schema(contents=["Hello"], model="openai:gpt-5.1", file=None, show_params=False)

        assert "instructions" not in mock_client.responses.create.call_args[1]

    @patch('llm7shi.openai.OpenAI')
    @patch('llm7shi.compat.contents_to_openai_messages')
    @patch('llm7shi.compat.add_additional_properties_false')
    @patch('llm7shi.compat.inline_defs')
    def test_schema_uses_text_format(self, mock_inline, mock_add_props, mock_messages, mock_openai_class):
        """The Chat Completions `response_format` kwarg is translated to `text.format`."""
        mock_messages.return_value = [{"role": "user", "content": "Test"}]
        mock_add_props.return_value = {"processed": "schema"}
        mock_inline.return_value = {"final": "schema"}

        mock_client = MagicMock()
        mock_openai_class.return_value = mock_client
        mock_client.responses.create.return_value = []

        generate_with_schema(
            contents=["Temperature data"],
            schema=LocationTemperature,
            model="openai:o3-mini"
        )

        call_kwargs = mock_client.responses.create.call_args[1]
        assert "response_format" not in call_kwargs
        assert call_kwargs["text"]["format"]["type"] == "json_schema"
        assert call_kwargs["text"]["format"]["schema"] == {"processed": "schema"}

    @patch('llm7shi.openai.OpenAI')
    @patch('llm7shi.compat.contents_to_openai_messages')
    def test_legacy_model_omits_reasoning_param(self, mock_messages, mock_openai_class):
        """gpt-3/gpt-4 models still use the Responses API (destination-based routing),
        but never get a `reasoning` param, which they'd reject."""
        mock_messages.return_value = [{"role": "user", "content": "Hello"}]

        mock_client = MagicMock()
        mock_openai_class.return_value = mock_client
        mock_client.responses.create.return_value = []

        generate_with_schema(
            contents=["Hello World"],
            model="openai:gpt-4.1-mini"
        )

        mock_client.chat.completions.create.assert_not_called()
        call_kwargs = mock_client.responses.create.call_args[1]
        assert "reasoning" not in call_kwargs

    @patch('llm7shi.openai.OpenAI')
    @patch('llm7shi.compat.contents_to_openai_messages')
    def test_reasoning_effort_overrides_default(self, mock_messages, mock_openai_class):
        """reasoning_effort is forwarded into reasoning.effort instead of the "medium" default."""
        mock_messages.return_value = [{"role": "user", "content": "Hello"}]

        mock_client = MagicMock()
        mock_openai_class.return_value = mock_client
        mock_client.responses.create.return_value = []

        generate_with_schema(
            contents=["Hello World"],
            model="openai:o3-mini",
            reasoning_effort="high",
        )

        call_kwargs = mock_client.responses.create.call_args[1]
        assert call_kwargs["reasoning"] == {"effort": "high", "summary": "auto"}

    @patch('llm7shi.openai.OpenAI')
    @patch('llm7shi.compat.contents_to_openai_messages')
    def test_include_thoughts_false_disables_reasoning(self, mock_messages, mock_openai_class):
        """include_thoughts=False sends effort "none" without a summary, so the
        model does not think at its own default effort."""
        mock_messages.return_value = [{"role": "user", "content": "Hello"}]

        mock_client = MagicMock()
        mock_openai_class.return_value = mock_client
        mock_client.responses.create.return_value = []

        generate_with_schema(
            contents=["Hello World"],
            model="openai:gpt-5.6-luna",
            include_thoughts=False,
        )

        call_kwargs = mock_client.responses.create.call_args[1]
        assert call_kwargs["reasoning"] == {"effort": "none"}

    @patch('llm7shi.openai.OpenAI')
    @patch('llm7shi.compat.contents_to_openai_messages')
    def test_include_thoughts_false_keeps_explicit_effort(self, mock_messages, mock_openai_class):
        """An explicit reasoning_effort (e.g. "minimal" for models without "none")
        replaces the "none" default of include_thoughts=False."""
        mock_messages.return_value = [{"role": "user", "content": "Hello"}]

        mock_client = MagicMock()
        mock_openai_class.return_value = mock_client
        mock_client.responses.create.return_value = []

        generate_with_schema(
            contents=["Hello World"],
            model="openai:gpt-5",
            include_thoughts=False,
            reasoning_effort="minimal",
        )

        call_kwargs = mock_client.responses.create.call_args[1]
        assert call_kwargs["reasoning"] == {"effort": "minimal"}


class TestErrorHandling:
    """Test error handling scenarios"""

    @patch('llm7shi.openai.OpenAI')
    def test_openai_api_error(self, mock_openai_class):
        """Test handling of OpenAI API errors"""
        # Mock OpenAI client instance
        mock_client = MagicMock()
        mock_openai_class.return_value = mock_client
        mock_client.responses.create.side_effect = Exception("API Error")

        with pytest.raises(Exception, match="API Error"):
            generate_with_schema(
                contents=["Test"],
                model="openai:gpt-4.1-mini"
            )

    @patch('llm7shi.openai.OpenAI')
    @patch('llm7shi.compat.contents_to_openai_messages')
    def test_unsupported_model(self, mock_messages, mock_openai_class):
        """Test error handling for unsupported model names"""
        # Unsupported models go to OpenAI path, so mock it properly
        mock_messages.return_value = [{"role": "user", "content": "Test"}]

        # Mock OpenAI client instance
        mock_client = MagicMock()
        mock_openai_class.return_value = mock_client

        mock_event = MagicMock()
        mock_event.type = "response.output_text.delta"
        mock_event.delta = "fallback_response"
        mock_client.responses.create.return_value = [mock_event]

        result = generate_with_schema(
            contents=["Test"],
            model="unsupported-model"
        )

        assert result.text == "fallback_response"


class TestSchemaProcessing:
    """Test schema processing utilities"""
    
    def test_pydantic_model_detection(self):
        """Test that Pydantic models are correctly identified"""
        with patch('llm7shi.compat._generate_with_gemini') as mock_gemini:
            mock_gemini.return_value = MagicMock()
            
            # Test with Pydantic model
            generate_with_schema(
                contents=["Test"],
                schema=LocationTemperature,
                model="google:gemini-2.5-flash"
            )
            
            # Should use config_from_schema path
            mock_gemini.assert_called_once()
    
    def test_json_schema_processing(self):
        """Test that JSON schemas are correctly processed"""
        with patch('llm7shi.compat._generate_with_gemini') as mock_gemini:
            mock_gemini.return_value = "test_result"
            
            json_schema = {"type": "object"}
            result = generate_with_schema(
                contents=["Test"],
                schema=json_schema,
                model="google:gemini-2.5-flash"
            )
            
            # Should call _generate_with_gemini once
            mock_gemini.assert_called_once()
            assert result == "test_result"
    
    def test_no_schema_provided(self):
        """Test generation without schema"""
        with patch('llm7shi.compat._generate_with_gemini') as mock_gemini:
            mock_gemini.return_value = MagicMock()
            
            generate_with_schema(
                contents=["Test"],
                model="google:gemini-2.5-flash"
            )
            
            call_args = mock_gemini.call_args
            # Should not pass config when no schema
            assert 'config' not in call_args[1] or call_args[1]['config'] is None
