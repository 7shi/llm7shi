"""
Tests for the `markdown` streaming option: False keeps the streamed display raw
(no terminal color codes) for pipes and files, and stop warnings go to the
stream's error() hook when it has one, so a caller can keep the stream for the
answer alone. The option is plumbed like check_repetition, from Client down to
StreamProcessor.
"""

import io
from unittest.mock import patch

from llm7shi import Client
from llm7shi.compat import generate_with_schema
from llm7shi.monitor import StreamProcessor
from llm7shi.response import Response
from llm7shi.terminal import ConsoleStream


def _display(markdown, chunks):
    buf = io.StringIO()
    with StreamProcessor(file=buf, markdown=markdown) as processor:
        for chunk in chunks:
            processor.add_text(chunk)
    return buf.getvalue(), processor.text


def test_markdown_false_keeps_raw_text():
    shown, text = _display(False, ["This is **important** and ", "`code`."])
    assert shown == "This is **important** and `code`.\n"
    assert text == "This is **important** and `code`."


def test_markdown_true_converts_by_default():
    shown, _ = _display(True, ["**bold**"])
    assert "\x1b[" in shown and "**" not in shown


class SplitStream(io.StringIO):
    """Answer in the buffer, warnings collected separately."""
    def __init__(self):
        super().__init__()
        self.warnings = []

    def error(self, text):
        self.warnings.append(text)


def test_stop_warning_uses_error_hook():
    out = SplitStream()
    with StreamProcessor(file=out, max_length=5, markdown=False) as processor:
        assert processor.add_text("123456") is False
    assert out.warnings == ["⚠️ Max length reached, stopping generation"]
    assert "⚠️" not in out.getvalue()


def test_stop_warning_printed_without_hook():
    buf = io.StringIO()
    with StreamProcessor(file=buf, max_length=5) as processor:
        processor.add_text("123456")
    assert "Max length reached" in buf.getvalue()


def test_console_stream_error_flushes_pending_line():
    lines = []

    class Printer:
        def print(self, text, end="\n"):
            lines.append(text + end)

    stream = ConsoleStream(Printer())
    stream.write("partial")
    stream.error("warning")
    assert lines == ["partial\n", "warning\n"]


@patch("llm7shi.client.generate_with_schema")
def test_client_passes_markdown(mock_generate):
    mock_generate.return_value = Response(text="x")
    client = Client(model="m", markdown=False)
    client("hi")
    assert mock_generate.call_args.kwargs["markdown"] is False
    assert client.copy().markdown is False
    assert Client().markdown is True


@patch("llm7shi.openai.generate_content")
def test_compat_passes_markdown(mock_generate, monkeypatch):
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    mock_generate.return_value = Response(text="x")
    generate_with_schema(["hi"], model="llama.cpp:", markdown=False)
    assert mock_generate.call_args.kwargs["markdown"] is False
