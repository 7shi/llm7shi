import inspect
import json
import uuid
from typing import Any, Callable, Dict, List, Optional, Tuple, Type, Union

from pydantic import BaseModel, create_model

from .utils import inline_defs

ToolSource = Union[Callable, Dict[str, Any], Type[BaseModel]]

EMPTY_PARAMETERS = {"type": "object", "properties": {}}


def _parameters_from_model(model: Type[BaseModel]) -> Dict[str, Any]:
    return inline_defs(model.model_json_schema())


def _parameters_from_callable(func: Callable) -> Dict[str, Any]:
    # from the signature via Pydantic rather than by parsing docstring conventions
    # (Google-style Args:), which vary by project; Annotated[..., Field(description=...)]
    # gives per-parameter descriptions
    fields = {}
    for name, param in inspect.signature(func).parameters.items():
        if param.kind in (param.VAR_POSITIONAL, param.VAR_KEYWORD):
            raise ValueError(f"Tool {func.__name__!r}: *args/**kwargs cannot be described as parameters")
        annotation = Any if param.annotation is param.empty else param.annotation
        default = ... if param.default is param.empty else param.default
        fields[name] = (annotation, default)
    return _parameters_from_model(create_model(func.__name__, **fields))


def tool_definition(tool: ToolSource) -> Dict[str, Any]:
    """Normalize a tool into the flat form {"name", "description", "parameters"}.

    Args:
        tool: A flat dict (passed through; the Chat Completions form
            {"type": "function", "function": {...}} is unwrapped), a Pydantic
            model (named after the class), or a callable (named after the
            function, parameters from its signature)

    The docstring, whole, becomes the description.
    """
    if isinstance(tool, dict):
        tool = tool.get("function", tool)
        if not isinstance(tool.get("name"), str):
            raise ValueError(f"Tool definition without a name: {tool!r}")
        return {
            "name": tool["name"],
            "description": tool.get("description") or "",
            "parameters": inline_defs(tool.get("parameters") or EMPTY_PARAMETERS),
        }
    if inspect.isclass(tool) and issubclass(tool, BaseModel):
        parameters = _parameters_from_model(tool)
    elif callable(tool):
        parameters = _parameters_from_callable(tool)
    else:
        raise ValueError(f"Unsupported tool: {tool!r}")
    # the class's own docstring only: BaseModel's would otherwise be inherited
    doc = tool.__dict__.get("__doc__") if inspect.isclass(tool) else tool.__doc__
    return {
        "name": tool.__name__,
        "description": inspect.cleandoc(doc) if doc else "",
        "parameters": parameters,
    }


def tool_definitions(tools: Optional[List[ToolSource]]) -> Optional[List[Dict[str, Any]]]:
    """Normalize a list of tools; None or an empty list gives None (no tools sent)."""
    if not tools:
        return None
    return [tool_definition(tool) for tool in tools]


def tool_result_content(result: Any) -> str:
    """Turn a tool's return value into the string sent back to the model.

    A str is sent as-is, an Exception as "Error: ...", anything else as JSON,
    so a failing or declined call is just a result the model can act on.
    """
    if isinstance(result, str):
        return result
    if isinstance(result, BaseException):
        return f"Error: {result}"
    return json.dumps(result, ensure_ascii=False, default=str)


def new_tool_call_id() -> str:
    """Generate a call id for providers that send none."""
    return f"call_{uuid.uuid4().hex[:24]}"


def parse_tool_arguments(raw: Optional[str]) -> Tuple[dict, Optional[str]]:
    """Parse a JSON argument string into (arguments, raw_arguments).

    raw_arguments is set only when parsing failed (or gave a non-object), so the
    caller can retry; an empty string means no arguments.
    """
    if raw is None or not raw.strip():
        return {}, None
    try:
        arguments = json.loads(raw)
    except json.JSONDecodeError:
        return {}, raw
    if not isinstance(arguments, dict):
        return {}, raw
    return arguments, None


def format_tool_call(name: str, arguments: Any) -> str:
    """Format a call for display, e.g. get_weather({"city": "Tokyo"})."""
    return f"{name}({json.dumps(arguments, ensure_ascii=False, default=str)})"


def check_tool_results(messages: List[Dict[str, Any]]) -> None:
    """Raise ValueError unless every tool call is answered right after it.

    OpenAI and Gemini reject a call without its result, and any other message
    between a call and its result breaks the pairing, so this fails before
    anything is sent instead.
    """
    pending: Dict[str, str] = {}

    def unanswered() -> str:
        return ", ".join(f"{name} ({call_id})" for call_id, name in pending.items())

    for i, msg in enumerate(messages):
        role = msg.get("role")
        if role == "tool":
            call_id = msg.get("tool_call_id")
            if call_id not in pending:
                raise ValueError(f"Tool result at index {i} answers no pending call: {call_id!r}")
            del pending[call_id]
            continue
        if pending:
            raise ValueError(f"Unanswered tool calls before index {i}: {unanswered()}")
        if role == "assistant":
            pending = {call["id"]: call["name"] for call in msg.get("tool_calls") or []}
    if pending:
        raise ValueError(f"Unanswered tool calls: {unanswered()}; add their results with add_tool_result()")
