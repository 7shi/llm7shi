# Response dataclass for LLM API interactions
from dataclasses import dataclass, field
from typing import List, Optional, Any

from .usage import Usage  # re-exported: Response.usage's type, kept importable from here too


@dataclass
class ToolCall:
    """A tool call requested by the model.

    Attributes:
        id: The provider's call id, or one generated locally when the provider
            sends none (Ollama), so calls and results pair up the same way everywhere
        name: The tool name
        arguments: The arguments as a dict (OpenAI's JSON string is parsed here)
        raw_arguments: The unparsed argument string, set only when parsing failed
    """
    id: str
    name: str
    arguments: dict = field(default_factory=dict)
    raw_arguments: Optional[str] = None

    def to_dict(self) -> dict:
        """Return the call in the history's message shape."""
        return {"id": self.id, "name": self.name, "arguments": self.arguments}


@dataclass
class Response:
    """Response object containing the results from LLM API calls.

    Attributes:
        model: The model used for generation
        config: The configuration object used (provider-specific)
        contents: The input contents sent to the API
        response: The raw API response object
        chunks: List of all streaming chunks received
        thoughts: The thinking process text (if include_thoughts=True)
        text: The final generated text
        repetition: Whether repetitive patterns were detected during generation
        max_length: Set to the length limit if generation was truncated (None for normal completion)
        data: Parsed JSON content of text (dict/list, or a Pydantic instance when a
            Pydantic schema was used), set when a schema is passed to Client.__call__
        usage: Token-usage info as a Usage object, or None if the provider
            didn't return any. See Usage for details
        start_time: When the request was sent (time.monotonic()), for the attempt
            that produced this response; waits before API-error retries are not
            included. The *_time fields are only meaningful as differences between
            each other, not as wall-clock times
        thoughts_start_time: When the first thinking chunk arrived, or None if
            no thinking was streamed
        text_start_time: When the first answer chunk arrived, or None if there
            was no answer text
        end_time: When the stream finished (or was stopped early)
        tool_calls: Tool calls requested by the model (empty when none)
        provider_data: Provider-opaque state that has to be sent back with the
            tool calls (thought signatures, reasoning items, thinking), or None
    """
    model: Optional[str] = None
    config: Optional[Any] = None  # provider-specific objects stay Any; only common fields are standardized
    contents: Optional[List[Any]] = None
    response: Optional[Any] = None
    chunks: List[Any] = field(default_factory=list)
    thoughts: str = ""
    text: str = ""
    repetition: bool = False  # distinguishes early termination (repetition loop) from normal completion
    max_length: Optional[int] = None  # set only when truncated by max_length; None means natural completion
    data: Optional[Any] = None
    usage: Optional[Usage] = None
    start_time: Optional[float] = None
    thoughts_start_time: Optional[float] = None
    text_start_time: Optional[float] = None
    end_time: Optional[float] = None
    tool_calls: List[ToolCall] = field(default_factory=list)
    provider_data: Optional[dict] = None

    def __str__(self) -> str:
        """Return the text content when converting to string."""
        return self.text  # print(response) shows text directly, no need for response.text

    def __repr__(self) -> str:
        """Return a concise representation showing contents and text."""
        if self.contents is None:
            contents_repr = "None"
        else:
            contents_repr = str(self.contents[0])
            if len(contents_repr) > 10:
                contents_repr = contents_repr[:10] + "..."

        text_repr = self.text
        if len(text_repr) > 10:
            text_repr = text_repr[:10] + "..."

        return f"Response(contents={contents_repr!r}, text={text_repr!r})"
