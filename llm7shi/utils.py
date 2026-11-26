import argparse
import base64
import json
import os
import sys
import time
import inspect
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, Any, IO, Iterator, List, Union, Type

from pydantic import BaseModel

from .image import load_images

try:
    import fcntl
except ImportError:  # Windows: importing fcntl unconditionally made `import llm7shi` fail there
    fcntl = None
    # msvcrt.locking rather than a named mutex: a mutex name would be derived from
    # the path, so two spellings of one file (case, junctions, subst) would get
    # different locks, and it would not cover files on a network share
    import msvcrt

# Windows byte-range locks are mandatory: a locked byte cannot be read or written
# through other handles. Locking one byte far past any real data keeps the lock
# from blocking I/O on the file's content; locking beyond EOF is allowed. Kept
# below 2**31 because the CRT's _locking() takes a 32-bit file position.
_MSVCRT_LOCK_OFFSET = 0x7FFFFFF0


def _try_lock(f) -> bool:
    """Take an exclusive lock on `f` without blocking; False if another handle holds it."""
    if fcntl is not None:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False
    try:
        _msvcrt_locking(f, msvcrt.LK_NBLCK)
        return True
    except OSError:
        return False


def _unlock(f):
    if fcntl is not None:
        fcntl.flock(f, fcntl.LOCK_UN)
    else:
        f.flush()  # pending writes go out at the position they were meant for
        _msvcrt_locking(f, msvcrt.LK_UNLCK)


def _msvcrt_locking(f, mode):
    # msvcrt.locking() works from the descriptor's current position, so move the
    # raw position to the lock byte and back; the buffered layers above never see it
    fd = f.fileno()
    pos = os.lseek(fd, 0, os.SEEK_CUR)
    os.lseek(fd, _MSVCRT_LOCK_OFFSET, os.SEEK_SET)
    try:
        msvcrt.locking(fd, mode, 1)
    finally:
        os.lseek(fd, pos, os.SEEK_SET)


@contextmanager
def locked(path: Path, mode: str, retry_interval: float = 0.5, timeout: float = 5.0) -> Iterator[IO[str]]:
    """Open `path` in `mode` while holding an exclusive lock on it.

    Retries acquiring the lock non-blockingly every `retry_interval` seconds, up to
    `timeout` seconds total, then raises TimeoutError. Locks `path` itself rather
    than a separate lock file, so concurrent writers (e.g. parallel batch jobs
    appending to the same file) don't interleave or clobber each other's writes,
    with nothing extra to clean up if a process dies mid-write. Uses `flock` on
    Unix and a one-byte `msvcrt.locking` range on Windows; both are released by
    the OS when the process exits.
    """
    with open(path, mode, encoding="utf-8") as f:
        deadline = time.monotonic() + timeout
        while not _try_lock(f):
            if time.monotonic() >= deadline:
                raise TimeoutError(f"{path}: could not acquire lock within {timeout}s")
            time.sleep(retry_interval)
        try:
            yield f
        finally:
            _unlock(f)


def do_show_params(contents, *, model=None, file=sys.stdout, **kwargs):
    """Display generation parameters for debugging/logging.

    Args:
        contents: The content/prompts to display (List[str] or List[Dict[str, str]])
        model: Model name being used
        file: File object to write output to (default: sys.stdout)
        **kwargs: Additional parameters to display
    """
    # Do nothing if file is None
    if file is None:
        return

    # Collect all parameters
    params = {"model": model, **kwargs}

    # Find the maximum key length for alignment
    max_key_len = max(len(k) for k in params.keys()) if params else 0

    # Print parameters with aligned colons
    for k, v in params.items():
        print(f"- {k:<{max_key_len}}: {v}", file=file)

    # Display contents based on format (message format needs role labels for readability)
    if contents and isinstance(contents[0], dict):
        # OpenAI message format
        for msg in contents:
            print(file=file)
            role = msg.get("role", "unknown")
            content = msg.get("content", "")
            if role == "tool":
                print(f"> [tool: {msg.get('name')}]", file=file)
            else:
                print(f"> [{role}]", file=file)
            for image in load_images(msg.get("images")):
                print(f"> [image: {image.describe()}]", file=file)
            for line in content.splitlines():
                print(">", line, file=file)
            if msg.get("tool_calls"):
                from .tool import format_tool_call  # tool.py imports this module
                for call in msg["tool_calls"]:
                    print(f"> 🔧 {format_tool_call(call['name'], call['arguments'])}", file=file)
    else:
        # Legacy List[str] format - quote each line of contents
        for content in contents:
            print(file=file)
            for line in content.splitlines():
                print(">", line, file=file)
    print(file=file)


def contents_to_openai_messages(
    contents: Union[List[str], List[Dict[str, str]]],
    system_prompt: str = None
) -> List[Dict[str, str]]:
    """Convert contents and system prompt to OpenAI message format.

    Args:
        contents: List of user content strings OR OpenAI message format
        system_prompt: System prompt as string (only used if contents is List[str])

    Returns:
        List of OpenAI format messages

    Raises:
        ValueError: If system prompt provided in both places
    """
    # Detect format
    if is_openai_messages(contents):
        # Already in OpenAI format
        if system_prompt:
            # Check for conflict with message-embedded system prompt
            system_messages = [msg for msg in contents if msg["role"] == "system"]
            if system_messages:
                raise ValueError(
                    "System prompt provided in both messages (role='system') and system_prompt parameter. "
                    "Please use only one method."
                )
            # Add system_prompt to the beginning
            openai_messages = [{"role": "system", "content": system_prompt}]
            openai_messages.extend(contents)
            return openai_messages
        else:
            # No copy/transform needed: avoids unnecessary object creation when nothing changes
            return contents
    else:
        # Legacy List[str] format
        openai_messages = []

        if system_prompt:
            openai_messages.append({"role": "system", "content": system_prompt})

        for content in contents:
            openai_messages.append({"role": "user", "content": content})

        return openai_messages


def add_additional_properties_false(schema: Dict[str, Any]) -> Dict[str, Any]:
    """Add additionalProperties: false to schema for OpenAI compatibility."""
    # OpenAI's strict mode rejects schemas without this set explicitly
    def process_schema(obj: Any) -> Any:
        if isinstance(obj, dict):
            obj = obj.copy()
            
            # Add additionalProperties: false to objects
            if obj.get("type") == "object":
                obj["additionalProperties"] = False
            
            # Recursively process all nested schemas
            for key, value in obj.items():
                if key == "properties" and isinstance(value, dict):
                    # Process each property
                    obj[key] = {k: process_schema(v) for k, v in value.items()}
                elif key == "items":
                    # Process array items
                    obj[key] = process_schema(value)
                elif isinstance(value, dict):
                    # Process any other nested dict
                    obj[key] = process_schema(value)
            
            return obj
        else:
            return obj
    
    return process_schema(schema)


def inline_defs(schema: Dict[str, Any]) -> Dict[str, Any]:
    """Inline $defs references in JSON schema and remove title fields.
    
    Args:
        schema: JSON schema with $defs
        
    Returns:
        JSON schema with $defs inlined and titles removed
        
    Raises:
        ValueError: If a circular reference is detected in the schema.
    """
    # Pydantic emits $defs refs and title fields that OpenAI doesn't accept; inline and strip them
    schema = schema.copy()
    defs = schema.pop("$defs", {})
    
    def resolve_ref(obj: Any, seen_defs: set) -> Any:
        if isinstance(obj, dict):
            if "$ref" in obj:
                ref = obj["$ref"]
                if ref.startswith("#/$defs/"):
                    def_name = ref[8:]
                    if def_name in seen_defs:
                        # Cycle detected, raise an error
                        raise ValueError(f"Circular reference detected in schema: {def_name}")
                    if def_name in defs:
                        # Add current def to seen set for this path and recurse
                        return resolve_ref(defs[def_name], seen_defs | {def_name})
            
            # Recursively resolve in all values, excluding 'title'
            return {k: resolve_ref(v, seen_defs) for k, v in obj.items() if k != "title"}
        elif isinstance(obj, list):
            return [resolve_ref(item, seen_defs) for item in obj]
        else:
            return obj
    
    # Start resolution with an empty set of seen definitions
    return resolve_ref(schema, set())


def extract_descriptions(schema: Dict[str, Any]) -> Dict[str, str]:
    """Extract description values with their parent keys from JSON schema.
    
    Args:
        schema: JSON schema dictionary
        
    Returns:
        Dictionary mapping parent keys to their description values
    """
    # lets descriptions be re-embedded into prompts for models that ignore schema `description` fields
    descriptions = {}
    
    def traverse_schema(obj: Any, parent_key: str = None) -> None:
        if isinstance(obj, dict):
            # If this object has a description and we have a parent key
            if "description" in obj and parent_key:
                descriptions[parent_key] = obj["description"]
            
            # Traverse properties
            if "properties" in obj and isinstance(obj["properties"], dict):
                for prop_key, prop_value in obj["properties"].items():
                    traverse_schema(prop_value, prop_key)
            
            # Handle array items separately - don't pass parent_key to avoid overwriting
            if "items" in obj and isinstance(obj["items"], dict):
                traverse_schema(obj["items"], None)
            
            # Traverse other nested structures (excluding properties, items, and description)
            for key, value in obj.items():
                if key not in ["properties", "items", "description"]:
                    if isinstance(value, (dict, list)):
                        traverse_schema(value, None)
        
        elif isinstance(obj, list):
            for item in obj:
                traverse_schema(item, parent_key)
    
    traverse_schema(schema)
    return descriptions


def create_json_descriptions_prompt(schema: Union[Dict[str, Any], Type[BaseModel]]) -> str:
    """Create a prompt with JSON field descriptions for better schema compliance.

    Args:
        schema: JSON schema dictionary or Pydantic model class

    Returns:
        String prompt with field descriptions
    """
    # explicit client-side call (not automatic) so users retain visibility/control over what's sent;
    # Ollama in particular ignores schema description fields entirely
    # Convert Pydantic model to JSON schema if needed
    if inspect.isclass(schema) and issubclass(schema, BaseModel):
        schema = schema.model_json_schema()

    descriptions = extract_descriptions(schema)
    if not descriptions:
        return ""

    description_text = "\n".join([f"- {key}: {value}" for key, value in descriptions.items()])
    return f"Please extract information to the following JSON fields.\n{description_text}"


def is_openai_messages(contents: Union[List[str], List[Dict[str, str]]]) -> bool:
    """Detect if contents is in OpenAI message format.

    Args:
        contents: Either List[str] or List[Dict[str, str]]

    Returns:
        True if OpenAI message format, False if List[str]

    Raises:
        ValueError: If format is ambiguous or invalid
    """
    # validates role/content keys and role values so malformed input fails fast, not deep in a provider call
    if not contents:
        return False

    if isinstance(contents[0], str):
        # Verify all items are strings
        if not all(isinstance(item, str) for item in contents):
            raise ValueError("Mixed format: contents must be either all strings or all dicts")
        return False
    elif isinstance(contents[0], dict):
        # Verify all items are dicts with required keys
        for i, item in enumerate(contents):
            if not isinstance(item, dict):
                raise ValueError(f"Mixed format: contents must be either all strings or all dicts")
            if "role" not in item or "content" not in item:
                raise ValueError(f"Invalid message format at index {i}: missing 'role' or 'content' key")
            if not isinstance(item["role"], str) or not isinstance(item["content"], str):
                raise ValueError(f"Invalid message format at index {i}: 'role' and 'content' must be strings")
            # Validate role values
            if item["role"] not in ["system", "user", "assistant", "tool"]:
                raise ValueError(f"Invalid role at index {i}: '{item['role']}' (must be 'system', 'user', 'assistant', or 'tool')")
            _validate_tool_keys(item, i)
            # Fail here rather than let a converter drop the key silently
            if "images" in item:
                if item["role"] != "user":
                    raise ValueError(f"Invalid message format at index {i}: 'images' is only allowed on 'user' messages")
                if not isinstance(item["images"], (list, tuple)):
                    raise ValueError(f"Invalid message format at index {i}: 'images' must be a list")
        return True
    else:
        raise ValueError("Invalid contents format: must be List[str] or List[Dict[str, str]]")


def _validate_tool_keys(item: Dict[str, Any], i: int) -> None:
    """Check the tool-calling keys of one message, as is_openai_messages() does for images."""
    role = item["role"]
    for key in ("tool_calls", "provider_data"):
        if key in item and role != "assistant":
            raise ValueError(f"Invalid message format at index {i}: '{key}' is only allowed on 'assistant' messages")
    if "tool_calls" in item:
        if not isinstance(item["tool_calls"], (list, tuple)):
            raise ValueError(f"Invalid message format at index {i}: 'tool_calls' must be a list")
        for call in item["tool_calls"]:
            if not (isinstance(call, dict) and isinstance(call.get("id"), str)
                    and isinstance(call.get("name"), str) and isinstance(call.get("arguments"), dict)):
                raise ValueError(f"Invalid tool call at index {i}: needs 'id' and 'name' strings and an 'arguments' dict")
    if "provider_data" in item and item["provider_data"] is not None and not isinstance(item["provider_data"], dict):
        raise ValueError(f"Invalid message format at index {i}: 'provider_data' must be a dict")
    if role == "tool":
        if not isinstance(item.get("tool_call_id"), str) or not isinstance(item.get("name"), str):
            raise ValueError(f"Invalid message format at index {i}: 'tool' messages need 'tool_call_id' and 'name' strings")
    else:
        for key in ("tool_call_id", "name"):
            if key in item:
                raise ValueError(f"Invalid message format at index {i}: '{key}' is only allowed on 'tool' messages")


def provider_data_for(msg: Dict[str, Any], api: str) -> Dict[str, Any]:
    """Return the message's provider_data if it came from `api`, else {}.

    State from another API is dropped silently, so one history stays usable
    across providers.
    """
    data = msg.get("provider_data") or {}
    return data if data.get("api") == api else {}


# Gemini's documented value for calls without a real signature; the SDK
# urlsafe-Base64-encodes bytes, so it is decoded here to reach the API as-is
GEMINI_DUMMY_SIGNATURE = base64.urlsafe_b64decode("skip_thought_signature_validator")


def openai_messages_to_contents(messages: List[Dict[str, str]]) -> tuple[List, Union[str, None]]:
    """Convert OpenAI message format to Gemini Content objects and extract system prompt.

    Args:
        messages: OpenAI format messages with 'role' and 'content' keys

    Returns:
        Tuple of (List of Gemini Content objects, system_prompt or None)

    Raises:
        ValueError: If multiple system messages are found

    Note:
        - 'user' role maps to role='user', with any 'images' as inline image parts
        - 'assistant' role maps to role='model' (Gemini terminology), with any
          'tool_calls' as function_call parts
        - 'tool' role maps to function_response parts in a role='user' content
        - 'system' role is extracted and returned separately
    """
    from google.genai import types

    # single pass: converts and extracts system_prompt together instead of a separate extraction step
    contents = []
    system_prompt = None

    for msg in messages:
        role = msg["role"]
        content = msg["content"]

        if role == "system":
            # Extract system prompt
            if system_prompt is not None:
                raise ValueError("Multiple system messages found in messages list")
            system_prompt = content
        elif role == "user":
            # Map to Gemini user role; images go before the text, as Gemini recommends
            parts = [
                types.Part.from_bytes(data=image.data, mime_type=image.mime_type)
                for image in load_images(msg.get("images"))
            ]
            parts.append(types.Part(text=content))
            contents.append(types.Content(role="user", parts=parts))
        elif role == "assistant":
            # Map to Gemini model role
            parts = [types.Part(text=content)] if content or not msg.get("tool_calls") else []
            parts += _gemini_function_call_parts(msg)
            contents.append(types.Content(role="model", parts=parts))
        elif role == "tool":
            # Gemini's own AFC loop sends results as user content; consecutive
            # results (a parallel batch) share one content, as the calls do
            part = types.Part(function_response=types.FunctionResponse(
                id=msg["tool_call_id"], name=msg["name"], response={"result": content}))
            last = contents[-1] if contents else None
            if last is not None and last.role == "user" and last.parts and all(p.function_response for p in last.parts):
                last.parts.append(part)
            else:
                contents.append(types.Content(role="user", parts=[part]))
        else:
            raise ValueError(f"Unsupported role: {role}")

    return contents, system_prompt


def _gemini_function_call_parts(msg: Dict[str, Any]) -> List:
    """Build the function_call parts of a model turn, with thought signatures.

    Gemini rejects a call turn without a signature, so calls with none (from
    another provider, or with provider_data lost) get the documented
    placeholder on the first part, where the model puts its real one.
    """
    from google.genai import types

    signatures = provider_data_for(msg, "gemini").get("signatures") or {}
    parts = []
    for call in msg.get("tool_calls") or []:
        signature = signatures.get(call["id"])
        parts.append(types.Part(
            function_call=types.FunctionCall(id=call["id"], name=call["name"], args=call["arguments"]),
            thought_signature=base64.b64decode(signature) if signature else None,
        ))
    if parts and not any(p.thought_signature for p in parts):
        parts[0].thought_signature = GEMINI_DUMMY_SIGNATURE
    return parts


def parse_model_args(description: Union[str, None] = None, default_model="ollama:", parser=None):
    """Add -m/--model and --completions to a parser and return the parsed args.

    Lives in the library rather than examples/ so any script can reuse the same
    options. Builds the parser from `description` (typically `__doc__`) so the
    common case is a one-liner; pass `parser` instead when a script needs its
    own arguments added before parsing.

    --completions forces llm7shi.openai.USE_COMPLETIONS, so real OpenAI (no custom
    base_url) falls back to Chat Completions instead of the Responses API
    (see llm7shi/openai.py).
    """
    if parser is None:
        parser = argparse.ArgumentParser(description=description)
    elif description is not None:
        raise ValueError("Pass description or parser, not both")
    parser.add_argument(
        "-m", "--model",
        default=default_model,
        help="Model name with optional vendor prefix (e.g. openai:gpt-4.1-mini)",
    )
    parser.add_argument(
        "--completions", action="store_true",
        help="Force Chat Completions instead of the Responses API for real OpenAI",
    )
    args = parser.parse_args()

    if args.completions:
        import llm7shi.openai
        llm7shi.openai.USE_COMPLETIONS = True

    return args
