"""
Tests for image input: Image normalization in llm7shi/image.py and how each
provider path turns a message's `images` key into its own format.

Kept in one file because the feature is one message-level convention spread
over several modules (utils, openai, ollama, xml, client); the point is that
every path agrees on it, including that text-only messages are left untouched.
See also: tests/test_cli_chat.py for the /image command.
"""

import io
from pathlib import Path
from unittest.mock import MagicMock, patch
from xml.dom.minidom import parseString

import pytest

from llm7shi.client import Client
from llm7shi.image import Image, guess_mime_type, load_images
from llm7shi.openai import _messages_to_chat_messages, _messages_to_responses_input
from llm7shi.response import Response
from llm7shi.utils import do_show_params, is_openai_messages, openai_messages_to_contents
from llm7shi.xml import messages_to_xml, xml_to_messages, xml_to_str

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 16
JPEG = b"\xff\xd8\xff\xe0" + b"\0" * 16


@pytest.fixture
def png_path(tmp_path):
    path = tmp_path / "a.png"
    path.write_bytes(PNG)
    return path


class TestImage:
    def test_load_path(self, png_path):
        image = Image.load(png_path)
        assert (image.data, image.mime_type, image.path) == (PNG, "image/png", str(png_path))
        assert Image.load(str(png_path)) == image

    def test_load_bytes_sniffs_type(self):
        assert Image.load(JPEG) == Image(JPEG, "image/jpeg")
        assert guess_mime_type(b"RIFF\0\0\0\0WEBPVP8 ") == "image/webp"

    def test_extension_wins_over_content(self, tmp_path):
        path = tmp_path / "a.jpg"
        path.write_bytes(PNG)
        assert Image.load(path).mime_type == "image/jpeg"

    def test_unknown_format_and_missing_file(self, tmp_path):
        with pytest.raises(ValueError):
            Image.load(b"not an image")
        with pytest.raises(FileNotFoundError):
            Image.load(tmp_path / "missing.png")

    def test_load_images_requires_list(self, png_path):
        assert load_images(None) == []
        with pytest.raises(TypeError):
            load_images(png_path)

    def test_data_url_and_repr(self):
        image = Image(PNG, "image/png")
        assert image.to_data_url().startswith("data:image/png;base64,iVBORw0KGgo")
        assert repr(image) == "Image(image/png, 0 KB)"  # never the raw bytes


class TestValidationAndDisplay:
    def test_images_allowed_on_user_only(self):
        assert is_openai_messages([{"role": "user", "content": "x", "images": [PNG]}])
        with pytest.raises(ValueError, match="only allowed on 'user'"):
            is_openai_messages([{"role": "assistant", "content": "x", "images": [PNG]}])
        with pytest.raises(ValueError, match="must be a list"):
            is_openai_messages([{"role": "user", "content": "x", "images": PNG}])

    def test_show_params_lists_images(self, png_path):
        out = io.StringIO()
        do_show_params([{"role": "user", "content": "Describe", "images": [png_path]}], file=out)
        assert f"> [image: {png_path}, image/png, 0 KB]\n> Describe" in out.getvalue()


class TestProviderConversion:
    messages = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "Describe", "images": [PNG]},
        {"role": "assistant", "content": "ok"},
    ]

    def test_gemini_parts(self):
        contents, system_prompt = openai_messages_to_contents(self.messages)
        parts = contents[0].parts
        assert system_prompt == "sys"
        assert parts[0].inline_data.data == PNG and parts[0].inline_data.mime_type == "image/png"
        assert parts[1].text == "Describe"

    def test_responses_parts(self):
        _, items = _messages_to_responses_input(self.messages)
        assert items[0]["content"][0] == {"type": "input_image", "image_url": Image(PNG, "image/png").to_data_url()}
        assert items[0]["content"][1] == {"type": "input_text", "text": "Describe"}

    def test_chat_completions_parts(self):
        converted = _messages_to_chat_messages(self.messages)
        assert converted[0] is self.messages[0]  # text-only messages are passed as-is
        assert converted[1] == {"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": Image(PNG, "image/png").to_data_url()}},
            {"type": "text", "text": "Describe"},
        ]}
        assert _messages_to_chat_messages([{"role": "user", "content": "x", "images": []}]) == [{"role": "user", "content": "x"}]

    @patch("llm7shi.ollama.ollama.Client")
    def test_ollama_bytes(self, mock_client_class, png_path):
        from llm7shi.ollama import generate_content
        mock_client = mock_client_class.return_value
        mock_client.chat.return_value = iter([])
        messages = [{"role": "user", "content": "Describe", "images": [png_path]}]
        generate_content(messages, model="llava", file=None)
        sent = mock_client.chat.call_args.kwargs["messages"]
        assert sent == [{"role": "user", "content": "Describe", "images": [PNG]}]
        assert messages[0]["images"] == [png_path]  # caller's messages are not mutated


class TestXml:
    def test_roundtrip(self, png_path):
        history = [{"role": "user", "content": "Describe", "images": [Image.load(png_path), Image(JPEG, "image/jpeg")]}]
        xml_str = xml_to_str(messages_to_xml(history))
        assert f'<image src="{png_path}" mime="image/png"/>' in xml_str  # a reference, not the bytes
        restored = xml_to_messages(parseString(xml_str))
        assert restored[0]["content"] == "Describe\n"
        assert restored[0]["images"] == history[0]["images"]

    def test_raw_path_saved_without_reading(self, tmp_path):
        xml_str = xml_to_str(messages_to_xml([{"role": "user", "content": "x", "images": [tmp_path / "later.png"]}]))
        assert f'<image src="{tmp_path / "later.png"}"/>' in xml_str


class TestClient:
    @patch("llm7shi.client.generate_with_schema")
    def test_images_attached_and_kept_in_history(self, mock_gen, png_path):
        mock_gen.return_value = Response(text="A cat")
        client = Client(model="dummy", show_params=False)
        client(["Context", "Describe"], images=[png_path])
        sent = mock_gen.call_args.args[0]
        assert "images" not in sent[0]
        assert sent[1]["images"] == [Image.load(png_path)]  # loaded once, at call time

        client("And the color?")
        sent = mock_gen.call_args.args[0]
        assert sent[1]["images"] == [Image.load(png_path)] and "images" not in sent[-1]

    @patch("llm7shi.client.generate_with_schema")
    def test_images_stay_off_description_prompt(self, mock_gen):
        mock_gen.return_value = Response(text='{"a": "x"}')
        client = Client(model="dummy", show_params=False, add_json_descriptions=True)
        schema = {"type": "object", "properties": {"a": {"type": "string", "description": "d"}}}
        client("Describe", schema=schema, images=[PNG])
        sent = mock_gen.call_args.args[0]
        assert sent[0]["images"] == [Image(PNG, "image/png")] and "images" not in sent[1]
