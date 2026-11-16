import sys
import ollama
from typing import List, Dict, Any, Optional

from .image import load_images
from .response import Response, ToolCall
from .tool import new_tool_call_id
from .utils import provider_data_for
from .monitor import StreamProcessor
from .stream import StreamGenerator

# balances thinking capability and resource needs for local deployment
DEFAULT_MODEL = "qwen3.5:4b"


class OllamaStreamGenerator(StreamGenerator):
    """Ollama-specific stream generator."""

    def __init__(self, *args, client=None, messages=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.client = client
        self.messages = messages

    def make_stream(self):
        self.server_repetition = None
        stream = self.client.chat(
            model=self.model,
            messages=self.messages,
            stream=True,
            **self.config
        )

        def guarded():
            try:
                yield from stream
            except ollama.ResponseError as e:
                # newer Ollama servers abort a stream that repeats itself with this error;
                # it is the same stop as our own repetition check, so the text so far is
                # kept and reported, not lost to an exception
                if "token repeat limit" not in str(e):
                    raise
                self.server_repetition = str(e)

        return guarded()

    def finalize_stream(self, processor) -> None:
        if self.server_repetition:
            processor.stop_for_repetition(
                f"Repetition detected by the server, generation stopped ({self.server_repetition})")

    def process_chunk(self, chunk, processor) -> bool:
        # Handle thinking content (same 🤔/💡 display convention as gemini.py)
        if getattr(chunk.message, 'thinking', None) is not None:
            if not processor.add_thought(chunk.message.thinking):
                # ollama has no cancellation endpoint; closing the httpx client is the only
                # way to stop the server-side session when breaking out of the stream early
                self.client._client.close()
                return False

        # Handle regular content
        if chunk.message.content:
            if not processor.add_text(chunk.message.content):
                self.client._client.close()
                return False
        return True

    # Ollama has no separate usage sub-object: counts/durations sit on the final
    # chunk (done=True) alongside message/model/timing fields that aren't usage.
    # Dumping the whole chunk and excluding those keeps any usage field Ollama
    # adds in the future without needing a code change here.
    _NON_USAGE_KEYS = {"model", "created_at", "done", "done_reason", "message", "logprobs"}

    def extract_usage(self, chunks) -> Optional[dict]:
        if not chunks or not chunks[-1].done:
            return None
        return {k: v for k, v in chunks[-1].model_dump().items() if k not in self._NON_USAGE_KEYS}

    def extract_tool_calls(self, chunks) -> List[ToolCall]:
        # calls arrive whole, with no id; one is generated so results pair up as elsewhere
        return [
            ToolCall(id=new_tool_call_id(), name=tc.function.name, arguments=dict(tc.function.arguments or {}))
            for chunk in chunks
            for tc in chunk.message.tool_calls or []
        ]

    def extract_provider_data(self, chunks, tool_calls) -> Optional[dict]:
        # thinking models are recommended to get their thinking back on the call turn
        thinking = "".join(chunk.message.thinking or "" for chunk in chunks)
        return {"api": "ollama", "thinking": thinking} if thinking else None

    def handle_error(self, e: Exception) -> Optional[dict]:
        # Ollama is local, no retry logic by default (returns None)
        return None


def _to_ollama_message(msg: Dict[str, Any]) -> Dict[str, Any]:
    if msg.get("images"):
        # The ollama SDK takes `images` natively; pass bytes so it never has to guess
        # whether a string is a path or Base64
        return {**msg, "images": [image.data for image in load_images(msg["images"])]}
    if msg["role"] == "tool":
        # Ollama has no call ids and pairs results by tool name
        return {"role": "tool", "content": msg["content"], "tool_name": msg["name"]}
    if msg["role"] == "assistant" and ("tool_calls" in msg or "provider_data" in msg):
        ollama_msg = {"role": "assistant", "content": msg["content"]}
        if msg.get("tool_calls"):
            ollama_msg["tool_calls"] = [
                {"function": {"name": call["name"], "arguments": call["arguments"]}}
                for call in msg["tool_calls"]
            ]
        thinking = provider_data_for(msg, "ollama").get("thinking")
        if thinking:
            ollama_msg["thinking"] = thinking
        return ollama_msg
    return msg


def generate_content(
    messages: List[Dict[str, Any]],
    model: str = "",
    file=sys.stdout,
    max_length=None,
    check_repetition: bool = True,
    markdown: bool = True,
    **kwargs
) -> Response:
    """Generate with Ollama API with streaming and monitoring."""
    client = ollama.Client()
    
    # Use default model if not provided
    if not model:
        model = DEFAULT_MODEL
    
    # Extract think parameter from kwargs
    think = kwargs.get("think", False)
    if think:
        # not all models support thinking (e.g. Gemma3); check capabilities to avoid an API error
        model_info = client.show(model)
        if "thinking" not in model_info.capabilities:
            kwargs["think"] = False  # Workaround: graceful fallback for unsupported models
    
    if kwargs.get("tools"):
        kwargs["tools"] = [{"type": "function", "function": d} for d in kwargs["tools"]]

    ollama_messages = [_to_ollama_message(msg) for msg in messages]

    generator = OllamaStreamGenerator(
        model=model,
        config=kwargs,
        contents=messages,
        file=file,
        max_length=max_length,
        check_repetition=check_repetition,
        markdown=markdown,
        client=client,
        messages=ollama_messages,
    )
    return generator.generate()
