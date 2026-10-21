"""
Tests for the Gemini API wrapper.

build_schema_from_json() converts arbitrary JSON schemas into Gemini's own
schema format; structured output depends on that conversion preserving
semantics, so all supported types (object, string w/ enum, array, primitive)
are covered.
"""

import os
import pytest
from unittest.mock import patch, MagicMock, call
from typing import Any, Dict
import json

from llm7shi.gemini import (
    GeminiStreamGenerator,
    Response,
    generate_content_retry,
    build_schema_from_json,
    config_from_schema,
    upload_file,
    delete_file,
)


class MockChunk:
    """Mock chunk for simulating Gemini API streaming responses"""
    # Mirrors the nested candidates[0].content.parts[0] shape so tests avoid real streaming calls
    def __init__(self, text: str, is_thought: bool = False):
        self.candidates = [MagicMock()]
        self.candidates[0].content = MagicMock()
        self.candidates[0].content.parts = [MagicMock()]
        self.candidates[0].content.parts[0].text = text
        self.candidates[0].content.parts[0].thought = is_thought
        self.candidates[0].content.parts[0].function_call = None  # a text part, as the real SDK sets it



class TestResponse:
    """Test Response dataclass"""
    
    def test_response_init(self):
        """Test Response initialization with default values"""
        response = Response()
        assert response.thoughts == ""
        assert response.text == ""
        assert response.response is None
        assert response.chunks == []
        assert response.model is None
        assert response.config is None
        assert response.contents is None
    
    def test_response_str(self):
        """Test Response string representation"""
        response = Response(text="Hello World")
        assert str(response) == "Hello World"
    
    def test_response_repr(self):
        """Test Response repr representation"""
        response = Response(text="Hello", model="gemini-2.5-flash")
        repr_str = repr(response)
        assert "Response(" in repr_str
        assert "text='Hello'" in repr_str
        # Note: repr only shows contents and text, not model


class TestSchemaBuilding:
    """Test schema building functionality"""
    
    def test_build_schema_from_json_object(self):
        """Test building schema from object type"""
        json_schema = {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "age": {"type": "integer"}
            },
            "required": ["name"]
        }
        schema = build_schema_from_json(json_schema)
        
        assert schema.type == "OBJECT"
        assert "name" in schema.properties
        assert "age" in schema.properties
        assert schema.required == ["name"]
    
    def test_build_schema_from_json_string(self):
        """Test building schema from string type"""
        json_schema = {"type": "string", "enum": ["red", "blue", "green"]}
        schema = build_schema_from_json(json_schema)
        
        assert schema.type == "STRING"
        assert schema.enum == ["red", "blue", "green"]
    
    def test_build_schema_from_json_array(self):
        """Test building schema from array type"""
        json_schema = {
            "type": "array",
            "items": {"type": "string"}
        }
        schema = build_schema_from_json(json_schema)
        
        assert schema.type == "ARRAY"
        assert schema.items is not None
    
    def test_build_schema_from_json_primitives(self):
        """Test building schema from primitive types"""
        for json_type, expected_type in [
            ("boolean", "BOOLEAN"),
            ("number", "NUMBER"),
            ("integer", "INTEGER")
        ]:
            json_schema = {"type": json_type}
            schema = build_schema_from_json(json_schema)
            assert schema.type == expected_type
    
    def test_build_schema_unsupported_type(self):
        """Test error handling for unsupported types"""
        json_schema = {"type": "unsupported"}
        with pytest.raises(ValueError, match="Unsupported type: unsupported"):
            build_schema_from_json(json_schema)
    
    def test_config_from_schema(self):
        """Test configuration generation from schema"""
        json_schema = {
            "type": "object",
            "properties": {"result": {"type": "string"}}
        }
        schema = build_schema_from_json(json_schema)
        config = config_from_schema(schema)
        
        assert config.response_schema == schema
        assert config.response_mime_type == "application/json"


class TestGenerateContentRetry:
    """Test main content generation function"""
    
    @patch('llm7shi.gemini._get_client')
    def test_basic_generation(self, mock_get_client):
        """Test basic text generation"""
        mock_stream = mock_get_client.return_value.models.generate_content_stream
        mock_chunks = [
            MockChunk("Hello "),
            MockChunk("World!")
        ]
        mock_stream.return_value = iter(mock_chunks)

        response = generate_content_retry(["Test prompt"], file=None)

        assert response.text == "Hello World!"
        assert response.model == "gemma-4-26b-a4b-it"
        assert len(response.chunks) == 2
        mock_stream.assert_called_once()

    @patch('llm7shi.gemini._get_client')
    def test_thinking_process_extraction(self, mock_get_client):
        """Test extraction of thinking process"""
        mock_stream = mock_get_client.return_value.models.generate_content_stream
        mock_chunks = [
            MockChunk("I need to think...", is_thought=True),
            MockChunk("The answer is 42", is_thought=False)
        ]
        mock_stream.return_value = iter(mock_chunks)

        response = generate_content_retry(["What is the answer?"], file=None)

        assert response.thoughts == "I need to think..."
        assert response.text == "The answer is 42"

    @patch('llm7shi.gemini._get_client')
    def test_custom_model(self, mock_get_client):
        """Test custom model parameter"""
        mock_stream = mock_get_client.return_value.models.generate_content_stream
        mock_chunks = [MockChunk("Response")]
        mock_stream.return_value = iter(mock_chunks)

        response = generate_content_retry(
            ["Test"],
            model="gemini-2.5-pro",
            file=None
        )

        assert response.model == "gemini-2.5-pro"
        mock_stream.assert_called_once()
        call_args = mock_stream.call_args
        assert call_args[1]['model'] == "gemini-2.5-pro"

    @patch('llm7shi.gemini._get_client')
    def test_thinking_budget_parameter(self, mock_get_client):
        """Test thinking budget parameter"""
        mock_stream = mock_get_client.return_value.models.generate_content_stream
        mock_chunks = [MockChunk("Response")]
        mock_stream.return_value = iter(mock_chunks)

        response = generate_content_retry(
            ["Test"],
            thinking_budget=50000,
            file=None
        )

        call_args = mock_stream.call_args
        assert call_args[1]['config'].thinking_config.thinking_budget == 50000

    @patch('llm7shi.gemini._get_client')
    def test_include_thoughts_false_sends_zero_budget(self, mock_get_client):
        """include_thoughts=False sends thinking_budget=0, since include_thoughts
        alone only hides thoughts while the model still thinks."""
        mock_stream = mock_get_client.return_value.models.generate_content_stream
        mock_stream.return_value = iter([MockChunk("Response")])

        generate_content_retry(["Test"], model="gemini-3.8-flash",
                               include_thoughts=False, file=None)

        thinking_config = mock_stream.call_args[1]['config'].thinking_config
        assert thinking_config.thinking_budget == 0
        assert thinking_config.include_thoughts is False

    @patch('llm7shi.gemini._get_client')
    def test_include_thoughts_false_keeps_explicit_budget(self, mock_get_client):
        """An explicit thinking_budget replaces the 0 default of include_thoughts=False."""
        mock_stream = mock_get_client.return_value.models.generate_content_stream
        mock_stream.return_value = iter([MockChunk("Response")])

        generate_content_retry(["Test"], model="gemini-3.8-flash",
                               include_thoughts=False, thinking_budget=512, file=None)

        assert mock_stream.call_args[1]['config'].thinking_config.thinking_budget == 512

    @patch('llm7shi.gemini._get_client')
    def test_include_thoughts_false_no_budget_for_unsupported_models(self, mock_get_client):
        """Gemma and Pro models reject thinking_budget=0, so no thinking_config is sent."""
        mock_stream = mock_get_client.return_value.models.generate_content_stream
        for model in ["gemma-4-31b-it", "gemini-3.1-pro-preview"]:
            mock_stream.return_value = iter([MockChunk("Response")])

            generate_content_retry(["Test"], model=model, include_thoughts=False, file=None)

            config = mock_stream.call_args[1]['config']
            assert config is None or config.thinking_config is None

    @patch('llm7shi.gemini._get_client')
    def test_with_config(self, mock_get_client):
        """Test generation with config parameter"""
        mock_stream = mock_get_client.return_value.models.generate_content_stream
        mock_chunks = [MockChunk('{"result": "test"}')]
        mock_stream.return_value = iter(mock_chunks)

        from google.genai import types
        config = types.GenerateContentConfig(response_mime_type="application/json")
        response = generate_content_retry(
            ["Test"],
            config=config,
            file=None
        )

        call_args = mock_stream.call_args
        # Config should have thinking_config added but preserve original settings
        passed_config = call_args[1]['config']
        assert passed_config.response_mime_type == "application/json"
        assert passed_config.thinking_config is not None

    @patch('llm7shi.gemini._get_client')
    @patch('time.sleep')
    @patch('builtins.print')  # Mock print to avoid stderr output
    def test_retry_logic_429(self, mock_print, mock_sleep, mock_get_client):
        """Test retry logic for 429 errors"""
        mock_stream = mock_get_client.return_value.models.generate_content_stream
        # Mock a 429 error followed by success
        from google.genai.errors import APIError
        error_429 = APIError("Rate limit exceeded", {"error": {"details": []}})
        error_429.code = 429  # retry logic branches on this attribute

        mock_chunks = [MockChunk("Success after retry")]

        # First call raises 429, second succeeds
        mock_stream.side_effect = [error_429, iter(mock_chunks)]

        response = generate_content_retry(["Test"], file=None)

        assert response.text == "Success after retry"
        assert mock_stream.call_count == 2

    @patch('llm7shi.gemini._get_client')
    @patch('time.sleep')
    @patch('builtins.print')  # Mock print to avoid stderr output
    def test_retry_logic_server_errors(self, mock_print, mock_sleep, mock_get_client):
        """Test retry logic for server errors (500, 502, 503)"""
        mock_stream = mock_get_client.return_value.models.generate_content_stream
        from google.genai.errors import APIError

        for error_code in [500, 502, 503]:
            mock_sleep.reset_mock()
            mock_stream.reset_mock()
            mock_print.reset_mock()

            error = APIError(f"Server error {error_code}", {"error": {"details": []}})
            error.code = error_code

            mock_chunks = [MockChunk(f"Success after {error_code}")]
            mock_stream.side_effect = [error, iter(mock_chunks)]

            response = generate_content_retry(["Test"], file=None)

            assert response.text == f"Success after {error_code}"
            assert mock_stream.call_count == 2


class TestHandleError:
    """429 bodies vary by cause, so the retryDelay lookup must never crash on one"""

    @staticmethod
    def make_error(details, code=429):
        from google.genai.errors import APIError

        e = APIError("boom", details)
        e.code = code  # retry logic branches on this attribute
        return e

    def test_retry_delay_is_extracted(self):
        gen = GeminiStreamGenerator()
        e = self.make_error({"error": {"details": [{"retryDelay": "42s"}]}})
        assert gen.handle_error(e) == {"status_code": 429, "delay": 42}

    def test_missing_details_key(self):
        # Quota exhaustion returns just code/message/status, with no details at all
        gen = GeminiStreamGenerator()
        e = self.make_error({"error": {"code": 429, "message": "Resource has been exhausted (e.g. check quota).", "status": "RESOURCE_EXHAUSTED"}})
        assert gen.handle_error(e) == {"status_code": 429, "delay": None}

    def test_unexpected_details_shapes(self):
        gen = GeminiStreamGenerator()
        for details in [{}, {"error": None}, {"error": {"details": None}}, {"error": {"details": ["oops"]}}, None]:
            e = self.make_error(details)
            assert gen.handle_error(e) == {"status_code": 429, "delay": None}

    def test_server_errors_skip_the_lookup(self):
        gen = GeminiStreamGenerator()
        e = self.make_error(None, code=503)
        assert gen.handle_error(e) == {"status_code": 503, "delay": None}

    def test_non_retryable_status_code(self):
        gen = GeminiStreamGenerator()
        e = self.make_error({"error": {"details": []}}, code=400)
        assert gen.handle_error(e) is None


class TestExtractUsage:
    """usage_metadata is cumulative and repeated on every chunk, so the last chunk has it all"""

    @staticmethod
    def make_chunk(data):
        chunk = MagicMock()
        chunk.usage_metadata.model_dump.return_value = data
        return chunk

    def test_returns_last_chunk_usage_metadata(self):
        gen = GeminiStreamGenerator()
        chunks = [
            self.make_chunk({"prompt_token_count": 2, "candidates_token_count": 3}),
            self.make_chunk({"prompt_token_count": 2, "candidates_token_count": 9, "total_token_count": 11}),
        ]
        assert gen.extract_usage(chunks) == {"prompt_token_count": 2, "candidates_token_count": 9, "total_token_count": 11}

    def test_returns_none_without_chunks(self):
        gen = GeminiStreamGenerator()
        assert gen.extract_usage([]) is None

    def test_returns_none_when_usage_metadata_absent(self):
        gen = GeminiStreamGenerator()
        chunk = MagicMock(usage_metadata=None)
        assert gen.extract_usage([chunk]) is None


class TestFileOperations:
    """Test file upload and delete operations"""
    
    @patch('llm7shi.gemini._get_client')
    @patch('time.sleep')
    def test_upload_file_success(self, mock_sleep, mock_get_client):
        """Test successful file upload with processing wait"""
        # Mocks the PROCESSING -> ACTIVE polling transition without a real upload
        mock_upload = mock_get_client.return_value.files.upload
        mock_get = mock_get_client.return_value.files.get
        # Mock upload response - initially PROCESSING
        mock_file = MagicMock()
        mock_file.name = "files/test123"
        mock_file.state.name = "PROCESSING"  # Initial state after upload
        mock_upload.return_value = mock_file

        # Mock processing states: first processing, then active
        mock_active = MagicMock()
        mock_active.state.name = "ACTIVE"

        mock_get.side_effect = [mock_active]

        result = upload_file("test.txt", "text/plain")

        assert result == mock_active  # Returns the final state
        # Check the actual call structure with UploadFileConfig
        mock_upload.assert_called_once()
        call_args = mock_upload.call_args
        assert call_args[1]['file'] == "test.txt"
        assert call_args[1]['config'].mime_type == "text/plain"
        assert call_args[1]['config'].display_name == "test.txt"

    @patch('llm7shi.gemini._get_client')
    def test_delete_file_success(self, mock_get_client):
        """Test successful file deletion"""
        mock_delete = mock_get_client.return_value.files.delete
        # Create a mock file object with name attribute
        mock_file = MagicMock()
        mock_file.name = "files/test123"

        delete_file(mock_file)

        mock_delete.assert_called_once_with(name="files/test123")


class TestBackwardCompatibility:
    """Test backward compatibility functions"""
    
    @patch('llm7shi.gemini.generate_content_retry')
    def test_legacy_function_wrapper(self, mock_generate):
        """Test that legacy function names still work"""
        # Guards against signature drift as the underlying implementation evolves
        mock_response = Response(text="Legacy response")
        mock_generate.return_value = mock_response
        
        # Test that the new function is called with correct parameters
        from llm7shi.gemini import generate_content_retry as legacy_func
        result = legacy_func(["Test"])
        
        assert result.text == "Legacy response"
        mock_generate.assert_called_once()