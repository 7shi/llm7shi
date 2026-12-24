import json
import sys
import inspect
import os
import re
from typing import Dict, Any, List, Union, Type, Optional
from pydantic import BaseModel

from .utils import contents_to_openai_messages, add_additional_properties_false, do_show_params, inline_defs
from .response import Response
from .tool import ToolSource, tool_definitions
from .terminal import MarkdownStreamConverter
from .monitor import StreamMonitor

# Vendor prefixes for examples (use vendor prefix only for easier maintenance)
VENDOR_PREFIXES = ["google:", "openai:", "ollama:"]

# OpenAI-compatible vendor configurations
OPENAI_COMPATIBLE_VENDORS = {
    "openrouter": {
        "base_url": "https://openrouter.ai/api/v1",
        "api_key_env": "OPENROUTER_API_KEY",
        "default_model": "google/gemma-4-31b-it:free",  # gemma-3-4b-it:free was retired; check with `llm7shi models openrouter --free`
    },
    "groq": {
        "base_url": "https://api.groq.com/openai/v1",
        "api_key_env": "GROQ_API_KEY",
        "default_model": "llama-3.1-8b-instant",
    },
    "grok": {
        "base_url": "https://api.x.ai/v1",
        "api_key_env": "XAI_API_KEY",
        "default_model": "grok-4-1-fast-non-reasoning",
    },
    "cerebras": {
        "base_url": "https://api.cerebras.ai/v1",
        "api_key_env": "CEREBRAS_API_KEY",
        "default_model": "llama3.1-8b",
    },
    "sarashina": {
        "base_url": "https://api.sarashina.ai/v1",
        "api_key_env": "SARASHINA_API_KEY",
        "default_model": "sarashina3-mini",
        # rejects stream_options with a 400 but puts usage in the last chunk anyway
        "send_stream_options": False,
    },
}

def fill_default_model(model: str) -> str:
    """Return `vendor:name` with the vendor's default name filled in when `model`
    is a bare `vendor:`; other names are returned unchanged.

    Raises ValueError for strata:, which has no default model, when the name is
    missing (also before an "@base_url"). Lets callers such as the chat CLI name
    the model actually used, and reject a missing one, before the first request.
    """
    vendor, sep, name = model.partition(":")
    if not sep:
        return model
    if vendor == "strata":
        # Strata holds multiple models and a request must name one, so there is
        # no default to fill in; checked here so callers can fail before a request
        if not name.split("@", 1)[0]:
            raise ValueError("strata: requires a model name (e.g. strata:my-model)")
        return model
    if name:
        return model
    if vendor in OPENAI_COMPATIBLE_VENDORS:
        name = OPENAI_COMPATIBLE_VENDORS[vendor]["default_model"]
    elif vendor == "google":
        from .gemini import DEFAULT_MODEL as name
    elif vendor == "openai":
        from .openai import DEFAULT_MODEL as name
    elif vendor == "ollama":
        from .ollama import DEFAULT_MODEL as name
    elif vendor == "chatgpt":
        from .chatgpt import default_model
        name = default_model()
    else:
        # llama.cpp: serves whatever model is loaded, so there is no name to show;
        # unknown vendors are left for generate_with_schema() to reject
        return model
    return f"{vendor}:{name}"


# Local servers: env var naming the host, port when that host omits one, endpoint
# when neither it nor OPENAI_BASE_URL is set, and env var holding an optional key
LOCAL_SERVER_VENDORS = {
    # llama-server's default port since llama.cpp v0.7.0 (8080 before)
    "llama.cpp": ("LLAMA_CPP_HOST", 9931, "http://localhost:9931/v1", "LLAMA_CPP_API_KEY"),
    # 47832, not the 127.0.0.1-only default 47831: a host named in STRATA_HOST is
    # reached over the network, which Strata serves on a separate port
    "strata": ("STRATA_HOST", 47832, "http://127.0.0.1:47831/v1", "STRATA_API_KEY"),
}


def _host_base_url(env: str, default_port: int) -> Optional[str]:
    """Build an endpoint from the env var `env` (`host` or `host:port`, with an
    optional scheme, as OLLAMA_HOST takes), or None when it is unset."""
    # A variable per vendor, ahead of OPENAI_BASE_URL, so one server's host can be
    # set without also redirecting other vendors' requests that read that variable
    host = os.environ.get(env, "").strip().rstrip("/")
    if not host:
        return None
    scheme, sep, rest = host.partition("://")
    if not sep:
        scheme, rest = "http", host
    if ":" not in rest:
        rest += f":{default_port}"
    return f"{scheme}://{rest}/v1"


def local_server_base_url(vendor: str) -> Optional[str]:
    """Endpoint of a LOCAL_SERVER_VENDORS vendor: its own host variable, then None
    when OPENAI_BASE_URL is set (left for the caller to read), else the default."""
    env, port, default_url, _ = LOCAL_SERVER_VENDORS[vendor]
    base_url = _host_base_url(env, port)
    if base_url:
        return base_url
    if "OPENAI_BASE_URL" in os.environ:
        return None
    return default_url


def local_server_endpoint(vendor: str) -> str:
    """`base_url[|API_KEY_ENV]` that a LOCAL_SERVER_VENDORS vendor's requests use
    when the model names no "@": the endpoint (OPENAI_BASE_URL resolved too), and
    the vendor's key variable only when it is set, since these servers usually
    take no key."""
    base_url = local_server_base_url(vendor) or os.environ["OPENAI_BASE_URL"]
    key_env = LOCAL_SERVER_VENDORS[vendor][3]
    return f"{base_url}|{key_env}" if os.environ.get(key_env) else base_url


# Type alias for message content
MessageContent = Union[List[str], List[Dict[str, str]]]


def generate_with_schema(
    contents: MessageContent,
    schema: Union[Dict[str, Any], Type[BaseModel], None] = None,
    *,
    model: str = "",
    temperature: Optional[float] = None,
    system_prompt: Optional[str] = None,
    include_thoughts: bool = True,
    thinking_budget: Optional[int] = None,
    reasoning_effort: Optional[str] = None,
    file=sys.stdout,
    show_params: bool = True,
    max_length: Optional[int] = None,
    check_repetition: bool = True,
    markdown: bool = True,
    tools: Optional[List[ToolSource]] = None,
    extra_body: Optional[Dict[str, Any]] = None,
) -> Response:
    """Generate content using OpenAI, Gemini, or Ollama API.

    Args:
        contents: List of user content strings OR OpenAI message format
        schema: JSON schema for structured output, Pydantic model, or None for plain text
        model: Model name with optional vendor prefix (e.g., "openai:gpt-4.1-mini", "google:gemini-2.5-flash", "ollama:qwen3:4b", "llama.cpp:my-model" - uses LLAMA_CPP_HOST (host[:port], port 9931 if omitted) ahead of OPENAI_BASE_URL, else http://localhost:9931/v1, "strata:my-model" - like llama.cpp: but requires a model name and uses STRATA_HOST (host[:port], port 47832 if omitted) ahead of OPENAI_BASE_URL, else http://127.0.0.1:47831/v1, "chatgpt:<slug>" - your ChatGPT plan after `llm7shi chatgpt login`, last listed model if empty). Defaults to Gemini.
        temperature: Temperature parameter for generation (None = use model default)
        system_prompt: System prompt as string
        include_thoughts: Whether to include thinking process (Gemini and Ollama; for Gemini, False also sends thinking_budget=0 unless given, except Gemma/Pro models; for Ollama, False sends think=False even if reasoning_effort is given; for OpenRouter, False disables reasoning via reasoning.enabled=False, and a given reasoning_effort is then not sent; for openai and chatgpt, False disables reasoning via reasoning.effort="none" (or the given reasoning_effort) without a summary; for llama.cpp, False sends chat_template_kwargs.enable_thinking=False)
        thinking_budget: Optional thinking budget (Gemini only)
        reasoning_effort: Optional reasoning effort - "none"/"minimal"/"low"/"medium"/"high"/"xhigh"/"max" (openai and chatgpt, default: "medium", or "none" with include_thoughts=False; llama.cpp and strata, forwarded as the top-level reasoning_effort param, server-dependent range e.g. "low"/"medium"/"xhigh" for Qwen3.8; OpenRouter, sent as reasoning.effort, where "none" disables reasoning like include_thoughts=False; groq, grok, cerebras and sarashina, forwarded as the top-level reasoning_effort param, where the accepted values depend on the model and an unsupported model or value may be rejected with a 400; ollama, forwarded as `think`, with "none" mapped to False and include_thoughts=False taking precedence, where accepted levels depend on the model). Ignored for Gemini
        file: File to stream output to. Defaults to sys.stdout.
        show_params: Whether to display parameters before generation
        max_length: Maximum length of generated text (default: None, no limit)
        check_repetition: Whether to check for repetitive patterns (default: True)
        markdown: Whether the streamed display converts Markdown into terminal
            formatting (default: True); False writes the text to `file` as it
            arrives, e.g. for a pipe or a file. Stop warnings then go to the
            stream's error() hook if it has one
        tools: Tool definitions (flat dicts, Pydantic models or callables; see
            llm7shi.tool.tool_definition). The requested calls come back as
            Response.tool_calls and are never executed here. Not combinable
            with schema
        extra_body: Extra fields merged into the request body of OpenAI-compatible
            vendors (openai:, llama.cpp: and OPENAI_COMPATIBLE_VENDORS; not google:
            or ollama:), e.g. {"chat_template_kwargs": {"target_lang": "en"}} for
            PLaMo 3 Translate on llama-server --jinja. Fields llm7shi sets itself
            (reasoning.enabled, reasoning.effort when reasoning_effort is given,
            chat_template_kwargs.enable_thinking) are merged into the given dicts,
            taking precedence over the same keys

    Returns:
        Response: Response object containing generated text and metadata
    """
    definitions = tool_definitions(tools)
    if definitions and schema is not None:
        # on Gemini a schema sent with tools declared kept the model calling them
        # without ever answering; rejected everywhere so behavior doesn't vary by
        # provider, leaving the structured answer to a separate request
        raise ValueError("tools and schema cannot be combined; request the structured answer separately")

    # Parse vendor prefix from model name (e.g. "openai:gpt-4.1-mini"); unprefixed
    # names fall back to legacy behavior (gemini* -> Gemini, else -> OpenAI) for
    # backward compatibility with model strings predating vendor prefixes
    actual_model = model
    vendor_prefix = "google"  # default to Google

    if model:
        # Check for vendor prefix using regex
        vendor_match = re.match(r"([^:]+):(.*)", model)
        if vendor_match:
            vendor_prefix = vendor_match.group(1)
            actual_model = vendor_match.group(2)
        else:
            # No vendor prefix - check for backward compatibility patterns
            if model.startswith("gemini"):
                # Backward compatibility: gemini models use Gemini
                pass
            else:
                vendor_prefix = "openai"

    # rejected rather than ignored: a dropped field can change the output without
    # an error (PLaMo 3 Translate without target_lang falls back to translating into ja)
    if extra_body is not None and vendor_prefix in ("google", "ollama"):
        raise ValueError(f"extra_body is not supported for {vendor_prefix}: (OpenAI-compatible vendors only)")

    # Pre-configured so users don't have to specify base_url/api_key_env by hand for each request
    if vendor_prefix in OPENAI_COMPATIBLE_VENDORS:
        vendor_config = OPENAI_COMPATIBLE_VENDORS[vendor_prefix]

        # Use default model if actual_model is empty
        if not actual_model:
            actual_model = vendor_config["default_model"]

        # Only add base_url if not already specified by user
        if "@" not in actual_model:
            # Construct model string with vendor defaults
            actual_model = f"{actual_model}@{vendor_config['base_url']}|{vendor_config['api_key_env']}"

        # The argument wins over the same field in extra_body, which the SDK would
        # otherwise let override it (and OpenRouter rejects it if it differs from
        # reasoning.effort)
        if reasoning_effort is not None and extra_body:
            extra_body = {k: v for k, v in extra_body.items() if k != "reasoning_effort"}

        # OpenRouter-only: explicitly toggle reasoning via include_thoughts.
        # Some models (e.g. google/gemma) do not emit reasoning unless
        # enabled is sent explicitly, so set it for both True and False.
        # (distinct from `exclude`, which only hides reasoning tokens while still thinking)
        if vendor_prefix == "openrouter":
            # merged so a caller's other reasoning fields (e.g. effort) survive
            extra_body = dict(extra_body or {})
            reasoning = dict(extra_body.get("reasoning") or {})
            enabled = include_thoughts
            if reasoning_effort is not None:
                reasoning.pop("effort", None)
                enabled = include_thoughts and reasoning_effort != "none"
                # off wins: how OpenRouter resolves enabled=False with an effort
                # (or enabled=True with "none") is undocumented, so never send both
                if enabled:
                    reasoning["effort"] = reasoning_effort
                reasoning_effort = None  # carried above; not sent at the top level too
            extra_body["reasoning"] = {**reasoning, "enabled": enabled}

        return _generate_with_openai(actual_model, contents, schema, temperature, system_prompt, file, show_params, max_length, check_repetition, reasoning_effort=reasoning_effort, extra_body=extra_body, send_stream_options=vendor_config.get("send_stream_options", True), tools=definitions, markdown=markdown)

    elif vendor_prefix in LOCAL_SERVER_VENDORS:
        # strata: shares this branch since it is also usually keyless; it differs in
        # its endpoints (see LOCAL_SERVER_VENDORS) and in requiring a model name (see
        # fill_default_model()).
        # llama-server needs no API key unless started with --api-key, and ignores the
        # model name (it serves one model at a time), so unlike OPENAI_COMPATIBLE_VENDORS
        # the key variable is optional and there's no meaningful default_model - "local"
        # is just a display placeholder.
        if vendor_prefix == "strata":
            fill_default_model(model)  # raises without a model name
        if not actual_model:
            actual_model = "local"

        # An explicit "@" wins, then the vendor's own host variable; OPENAI_BASE_URL
        # is respected if set, and the default endpoint is the last resort. The key
        # variable is added only then: an explicit "@" names its own (as "|ENV"), so
        # the key never goes to a server the variable was not set for.
        if "@" not in actual_model:
            key_env = LOCAL_SERVER_VENDORS[vendor_prefix][3]
            if os.environ.get(key_env):
                actual_model = f"{actual_model}@{local_server_endpoint(vendor_prefix)}"
            else:
                # without a key, OPENAI_BASE_URL is left for the client to read
                base_url = local_server_base_url(vendor_prefix)
                if base_url:
                    actual_model = f"{actual_model}@{base_url}"

        return _generate_with_openai(actual_model, contents, schema, temperature, system_prompt, file, show_params, max_length, check_repetition, include_thoughts=include_thoughts, reasoning_effort=reasoning_effort, tools=definitions, extra_body=extra_body, markdown=markdown)

    elif vendor_prefix == "google":
        return _generate_with_gemini(actual_model, contents, schema, temperature, system_prompt, include_thoughts, thinking_budget, file, show_params, max_length, check_repetition, tools=definitions, markdown=markdown)
    elif vendor_prefix == "chatgpt":
        # Sign in with ChatGPT: rejected rather than dropped, like extra_body above,
        # since the plan's Responses route refuses these instead of ignoring them
        if temperature is not None:
            raise ValueError("temperature is not supported for chatgpt: (ChatGPT plan usage rejects it)")
        if "@" in actual_model:
            raise ValueError("chatgpt: always uses api.openai.com; a @base_url cannot be given")
        if not actual_model:
            from .chatgpt import default_model
            actual_model = default_model()  # slugs vary by account, so no fixed default
        return _generate_with_openai(actual_model, contents, schema, temperature, system_prompt, file, show_params, max_length, check_repetition, include_thoughts=include_thoughts, reasoning_effort=reasoning_effort, tools=definitions, extra_body=extra_body, markdown=markdown, chatgpt=True)
    elif vendor_prefix == "openai":
        return _generate_with_openai(actual_model, contents, schema, temperature, system_prompt, file, show_params, max_length, check_repetition, include_thoughts=include_thoughts, reasoning_effort=reasoning_effort, tools=definitions, extra_body=extra_body, markdown=markdown)
    elif vendor_prefix == "ollama":
        return _generate_with_ollama(actual_model, contents, schema, temperature, system_prompt, include_thoughts, file, show_params, max_length, check_repetition, reasoning_effort=reasoning_effort, tools=definitions, markdown=markdown)
    else:
        raise ValueError(f"Unsupported vendor prefix: {vendor_prefix}")


def _generate_with_gemini(
    model: str,
    contents: MessageContent,
    schema: Union[Dict[str, Any], Type[BaseModel], None],
    temperature: float = None,
    system_prompt: str = None,
    include_thoughts: bool = True,
    thinking_budget=None,
    file=sys.stdout,
    show_params: bool = True,
    max_length=None,
    check_repetition: bool = True,
    markdown: bool = True,
    tools=None,
) -> Response:
    """Generate with Gemini API."""
    from . import config_from_schema, generate_content_retry, config_text, DEFAULT_MODEL
    from .gemini import tools_to_gemini
    from .utils import is_openai_messages, openai_messages_to_contents

    # Convert to Gemini format if needed
    if is_openai_messages(contents):
        # Convert OpenAI message format to Gemini Content objects and extract system prompt
        gemini_contents, message_system_prompt = openai_messages_to_contents(contents)

        # Check for conflict between message-embedded and parameter system prompts
        if message_system_prompt and system_prompt:
            raise ValueError(
                "System prompt provided in both messages (role='system') and system_prompt parameter. "
                "Please use only one method."
            )

        # Use message-embedded system prompt if present, otherwise use parameter
        final_system_prompt = message_system_prompt or system_prompt
    else:
        # Legacy List[str] format
        gemini_contents = contents
        final_system_prompt = system_prompt

    # Build config from schema or use text config
    if schema is not None:
        generate_content_config = config_from_schema(schema)
    else:
        generate_content_config = config_text

    if temperature is not None:
        generate_content_config.temperature = temperature
    if tools:
        generate_content_config.tools = [tools_to_gemini(tools)]
    if final_system_prompt:
        generate_content_config.system_instruction = [final_system_prompt]

    # Display parameters if requested
    if show_params and file is not None:
        do_show_params(contents, model=(model or DEFAULT_MODEL), file=file)

    # Generate content
    result = generate_content_retry(
        model=model,
        config=generate_content_config,
        contents=gemini_contents,
        show_params=False,
        include_thoughts=include_thoughts,
        thinking_budget=thinking_budget,
        file=file,
        max_length=max_length,
        check_repetition=check_repetition,
        markdown=markdown
    )

    # Return Response object
    return result


def _generate_with_openai(
    model: str,
    contents: MessageContent,
    schema: Union[Dict[str, Any], Type[BaseModel], None],
    temperature: float = None,
    system_prompt: str = None,
    file=sys.stdout,
    show_params: bool = True,
    max_length=None,
    check_repetition: bool = True,
    markdown: bool = True,
    extra_body=None,
    include_thoughts: bool = True,
    reasoning_effort: Optional[str] = None,
    send_stream_options: bool = True,
    tools=None,
    chatgpt: bool = False,
) -> Response:
    """Generate with OpenAI API with streaming."""
    from .openai import DEFAULT_MODEL, generate_content

    # Extract base_url and api_key_env from model if present
    # Format: model@base_url|api_key_env
    # keeps endpoint config in one string param instead of adding args to every call site
    base_url = None
    api_key_env = None
    if model and "@" in model:
        model, url_rest = model.rsplit("@", 1)
        # Check for api_key_env specification
        if "|" in url_rest:
            base_url, api_key_env = url_rest.split("|", 1)
        else:
            base_url = url_rest

    # Build kwargs for OpenAI API
    kwargs = {}
    
    if schema is not None:
        # Convert Pydantic model to JSON schema
        if inspect.isclass(schema) and issubclass(schema, BaseModel):
            schema = schema.model_json_schema()
            schema = inline_defs(schema)  # Inline $defs references
        
        # Adjust JSON schema
        schema_for_openai = add_additional_properties_false(schema)
        
        kwargs["response_format"] = {
            "type": "json_schema",
            "json_schema": {
                "name": "evaluation_response",
                "schema": schema_for_openai,
                "strict": True
            }
        }
    
    # Add temperature only if provided
    if temperature is not None:
        kwargs["temperature"] = temperature

    if tools:
        kwargs["tools"] = tools  # flat; openai.generate_content wraps them per API

    # empty means nothing to add; openai.generate_content copies before merging
    # enable_thinking, so the caller's dicts (e.g. Client's, reused across calls) stay intact
    if extra_body:
        kwargs["extra_body"] = extra_body

    # Convert contents to OpenAI format messages
    openai_messages = contents_to_openai_messages(contents, system_prompt)

    # Display parameters if requested
    if show_params and file is not None:
        do_show_params(contents, model=(model or DEFAULT_MODEL), file=file)

    return generate_content(
        model=model,
        messages=openai_messages,
        file=file,
        max_length=max_length,
        check_repetition=check_repetition,
        markdown=markdown,
        base_url=base_url,
        api_key_env=api_key_env,
        include_thoughts=include_thoughts,
        reasoning_effort=reasoning_effort,
        send_stream_options=send_stream_options,
        chatgpt=chatgpt,
        **kwargs
    )


def _generate_with_ollama(
    model: str,
    contents: MessageContent,
    schema: Union[Dict[str, Any], Type[BaseModel], None],
    temperature: float = None,
    system_prompt: str = None,
    include_thoughts: bool = True,
    file=sys.stdout,
    show_params: bool = True,
    max_length=None,
    check_repetition: bool = True,
    markdown: bool = True,
    reasoning_effort: Optional[str] = None,
    tools=None,
) -> Response:
    """Generate with Ollama API with streaming."""
    from .ollama import DEFAULT_MODEL, generate_content
    
    # Build kwargs for Ollama API
    kwargs = {}
    
    if schema is not None:
        # Convert Pydantic model to JSON schema
        if inspect.isclass(schema) and issubclass(schema, BaseModel):
            schema = schema.model_json_schema()
        
        kwargs["format"] = schema
    
    # Add temperature only if provided
    if temperature is not None:
        kwargs["options"] = {"temperature": temperature}

    if tools:
        kwargs["tools"] = tools  # flat; ollama.generate_content wraps them

    # Convert contents to OpenAI format messages (Ollama uses similar format)
    ollama_messages = contents_to_openai_messages(contents, system_prompt)

    # Display parameters if requested
    if show_params and file is not None:
        do_show_params(contents, model=(model or DEFAULT_MODEL), file=file)

    if include_thoughts is False or reasoning_effort == "none":
        # off wins, as on OpenRouter; native /api/chat rejects "none" on legacy
        # templates (400) and falls back to thinking on renderer models
        think = False
    elif reasoning_effort is not None:
        think = reasoning_effort
    else:
        # keeps True, False, and None (e.g. llm7shi ocr omits `think` entirely)
        think = include_thoughts

    return generate_content(
        model=model,
        messages=ollama_messages,
        think=think,
        file=file,
        max_length=max_length,
        check_repetition=check_repetition,
        markdown=markdown,
        **kwargs
    )
