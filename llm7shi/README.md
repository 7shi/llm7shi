# llm7shi Package

This directory contains the core modules of the llm7shi library for interacting with large language models.

## Core Modules

### [__init__.py](__init__.py) - Package Interface
Package initialization and public API exports. Provides convenient access to all main functions.

**Documentation**: [__init__.md](__init__.md)

**Key Exports**:
- Functions from all modules for easy import
- Dynamic version management
- Clean public API interface

### [gemini.py](gemini.py) - Gemini API Client
Main API wrapper for Google's Gemini AI models with automatic retry logic, streaming support, and structured output generation.

**Documentation**: [gemini.md](gemini.md)

**Key Features**:
- `generate_content_retry()` - Main generation function with retry logic
- `build_schema_from_json()` - JSON schema to Gemini Schema conversion
- `config_from_schema()` - Create config for structured output
- File upload/delete operations
- Thinking process visualization
- Repetition detection and automatic stopping

### [response.py](response.py) - Response Data Class
Provider-agnostic response object that encapsulates results from LLM API calls.

**Documentation**: [response.md](response.md)

**Key Features**:
- `Response` dataclass - Comprehensive result object
- Provider-independent design
- Text, thoughts, and metadata access
- String conversion support
- `usage: Optional[Usage]` field - see [usage.py](usage.py) below
- `start_time`/`thoughts_start_time`/`text_start_time`/`end_time` - `time.monotonic()` points of the request, the first thinking chunk, the first answer chunk, and the end of the stream (for the attempt that produced this response), for deriving time to first token or answer-only tokens/s

### [usage.py](usage.py) - Token-Usage Data Class
Provider-agnostic token-usage object (`Response.usage`), split out from `response.py` once it grew its own set of normalization and aggregation logic.

**Documentation**: [usage.md](usage.md)

**Key Features**:
- `Usage` dataclass - `raw` keeps the provider's own token-usage dict untouched; `input_tokens`/`output_tokens`/`reasoning_tokens`/`cached_tokens`/`total_tokens` are best-effort fields normalized across providers (`None` where a provider doesn't report that dimension); `to_dict()` returns just those normalized fields
- `+` (`__add__`) - Sums the normalized fields across multiple `Usage` objects (e.g. for totaling a batch), ignoring `raw`
- `append_usage()`/`parse_usage_file()`/`merge_usage()` - Persist `Usage` records to a `usage.jsonl` file (one JSON object per call), re-derive per-date/per-model totals by summing with `+`, and consolidate same-day/model records into one line each; reads and writes are serialized via `utils.locked()`
- `find_usage_file()` - The account-level `usage.jsonl` path (`$XDG_STATE_HOME/llm7shi/usage.jsonl`, falling back to `~/.local/state/llm7shi/usage.jsonl`), without creating anything (`append_usage()` creates the directory on first write); pass `search_upward=True` to instead search upward from the current directory for a project-local file, raising `FileNotFoundError` if none is found
- `format_usage_line()` - Render a model name and its `Usage` as a compact `model|input:N|output:N|...` line
- `print_today_totals()` - Print a date's `# {date} | {path}` header (home shown as `~`) and per-model `format_usage_line()` lines, reading and parsing `usage.jsonl` itself (`path`/`date` both default to `find_usage_file()`/`today()`; `models` optionally restricts output to the given model names; `file` sets the output stream, default `sys.stdout`), for downstream CLIs that show today's running total after appending usage
- `main()` - Forwards to [cli/usage.py](cli/usage.py)'s CLI, kept so existing `llm7shi.usage:main` console-script entries keep working

### [stream.py](stream.py) - Unified Stream Processing & Retry
Unified base class and execution loop for streaming LLM generation, coordinating retry loops, exception handling, and real-time output monitoring.

**Documentation**: [stream.md](stream.md)

**Key Features**:
- `StreamGenerator` base class implementing the Template Method Pattern
- Unified backoff and retry execution loop for connection errors and rate limits (429/500/503)
- Integrates `StreamProcessor` monitoring context natively into the execution flow
- Globally configurable retry settings (`DEFAULT_MAX_ATTEMPTS` and `DEFAULT_RETRY_DELAY`)

### [utils.py](utils.py) - Utility Functions
Helper functions for parameter display, message formatting, and schema transformations.

**Documentation**: [utils.md](utils.md)

**Key Functions**:
- `do_show_params()` - Display generation parameters
- `contents_to_openai_messages()` - Convert to OpenAI message format
- `add_additional_properties_false()` - Add OpenAI schema requirements
- `inline_defs()` - Inline $defs references in JSON schemas
- `extract_descriptions()` - Extract property descriptions for prompt enhancement
- `create_json_descriptions_prompt()` - Generate enhanced prompts with schema field descriptions
- `locked()` - Context manager holding an exclusive lock on a file (`flock`, or `msvcrt.locking` on Windows), with retry-with-timeout; used by [usage.py](usage.py) to serialize concurrent readers/writers of `usage.jsonl`

### [openai.py](openai.py) - OpenAI API Client
Direct OpenAI API wrapper with streaming support and monitoring capabilities.

**Documentation**: [openai.md](openai.md)

**Key Features**:
- `generate_content()` - Pure OpenAI API wrapper with streaming
- Accepts pre-converted OpenAI message format
- Streaming output with terminal formatting
- Repetition detection and length monitoring
- Custom endpoint support via `base_url` parameter
- Secure API key management via `api_key_env` parameter with safe defaults
- gpt-oss template filter for reasoning-capable models (model name `"llama.cpp/gpt-oss"` serves as client-side template identifier)
- Thoughts capture and real-time display
- Real OpenAI (no `base_url`) streams via the Responses API, capturing a reasoning model's summary in `Response.thoughts`; tune with `include_thoughts` (default `True`) and `reasoning_effort` (`"none"`/`"minimal"`/`"low"`/`"medium"`/`"high"`/`"xhigh"`/`"max"`, default `"medium"`), or set `llm7shi.openai.USE_COMPLETIONS = True` to force Chat Completions everywhere

**Note**: This module is optional and not exported in `__init__.py`. Import explicitly:
```python
from llm7shi.openai import generate_content
```

### [chatgpt.py](chatgpt.py) - Sign in with ChatGPT
Runs Responses API requests on the user's ChatGPT Plus/Pro plan instead of an API key (`chatgpt:` prefix).

**Documentation**: [chatgpt.md](chatgpt.md)

**Key Features**:
- `login(browser=True, consent=False)` - Browser sign-in on a `127.0.0.1` loopback listener (port 1455, or a free port when busy); `browser=False` reads the pasted redirected URL instead. Registers a client on first use, reauthorizes it afterwards
- `logout()` - Revokes the refresh token and clears the tokens, keeping the registration
- `AuthManager` - Loads `$XDG_CONFIG_HOME/llm7shi/chatgpt.json`: host ID, client ID and issuer in plain text, subject, email and tokens Fernet-encrypted with a key in the OS keyring; refreshes the access token under a file lock. Plain-text keyring backends are refused (`CredentialStoreError`)
- `list_models()`/`default_model()` - The plan's listed models in server order; the default is the last one
- `ChatGPTStreamGenerator` - `OpenAIResponsesStreamGenerator` plus refresh-and-retry on 401, `response.completed` as the only success, and no retry on the 429 usage limit (`InferenceError` with the documented hint)

### [ollama.py](ollama.py) - Ollama API Client
Local Ollama API wrapper with streaming support and thinking process visualization.

**Documentation**: [ollama.md](ollama.md)

**Key Features**:
- `generate_content()` - Ollama API wrapper with streaming
- Thinking process extraction via `chunk.message.thinking`
- Automatic capability detection for thinking support
- Consistent interface matching OpenAI and Gemini modules
- Real-time thinking and answer display

**Note**: This module is optional and not exported in `__init__.py`. Import explicitly:
```python
from llm7shi.ollama import generate_content
```

### [compat.py](compat.py) - API Compatibility Layer
Unified interface for OpenAI, Gemini, and Ollama APIs, enabling seamless switching between providers.

**Documentation**: [compat.md](compat.md)

**Key Features**:
- `generate_with_schema()` - Unified generation function
- Vendor prefixes (`openai:`, `google:`, `ollama:`, `llama.cpp:`, ...) - the list and the environment variables each one reads are in the root README's [Vendor Prefixes](../README.md#vendor-prefixes)
- Base URL embedding support (e.g., "openai:model@http://localhost:8080/v1") - model name acts as client-side template identifier for llama-server
- API key environment variable specification (e.g., "openai:model@http://proxy.com/v1|MY_PROXY_KEY"), see [Custom OpenAI-Compatible Endpoints](#custom-openai-compatible-endpoints)
- Secure defaults: Custom endpoints without an explicit `api_key_env` never send your real `OPENAI_API_KEY`
- Backward compatible automatic API selection based on model name
- Support for JSON schemas, Pydantic models, or plain text
- Preserves provider-specific features
- Delegates OpenAI and Ollama processing to respective modules
- `include_thoughts`/`reasoning_effort` reach `openai:`, `chatgpt:`, `llama.cpp:`, `strata:`, `openrouter:`, `groq:`, `grok:`, `cerebras:`, `sarashina:`, and `ollama:` (on `ollama:`, `reasoning_effort` is sent via `think`, with `"none"` and `include_thoughts=False` mapped to `False`; see [compat.md](compat.md) and [openai.md](openai.md))
- `tools=[...]` sends tool definitions; the requested calls come back as `Response.tool_calls`, unexecuted, and calls/results in the history are converted per provider

**Note**: This module is optional and not exported in `__init__.py`. Import explicitly:
```python
from llm7shi.compat import generate_with_schema
```

### [terminal.py](terminal.py) - Terminal Formatting
Terminal output formatting utilities for better display of streaming responses.

**Documentation**: [terminal.md](terminal.md)

**Key Features**:
- `convert_markdown()` - Convert Markdown to terminal colors
- `MarkdownStreamConverter` - Stream converter for real-time formatting
- `bold()` - Simple bold text formatting
- `ConsoleStream` - Line-buffered terminal stream utility for progress bar coexistence
- `AnswerStream` - Stream wrapper for a CLI whose stdout carries the answer: the answer goes to the wrapped stream; the thinking section (from `🤔 Thinking...` through `💡 Answer:`), 🔧 tool call lines, stop warnings, retry messages and countdowns go to stderr
- `wait_retry()` - Customizable sleep countdown helper with dynamic padding
- Bold (`**text**`), inline code (`` `code` ``, bright blue), and fenced ` ``` ` code blocks (inner lines on a gray background)
- Windows console compatibility


### [statusline.py](statusline.py) - Rich-Based Progress Display
Rich-based progress bar display (`StatusLine`) that coexists with streamed LLM output, for build-time and batch-processing scripts.

**Documentation**: [statusline.md](statusline.md)

**Key Features**:
- `StatusLine` - Owns a Rich `Console` (or takes one: `StatusLine(Console(stderr=True))`); `status_line.progress(total, label=...)` gives a live progress bar
- `StatusLineConsoleStream` - `ConsoleStream` subclass that routes streamed output and retry countdowns through the same `Console` as the progress bar
- Retry countdowns render as a progress row instead of a raw `\r` countdown, on the live bar when there is one and on a bar of their own otherwise
- Process-wide elapsed time display, independent of individual task lifetimes; `progress(started_at=...)` adds a second clock for a run spanning several processes, and `progress(dual=True)` swaps the two clocks and reads both on the monotonic clock, counting the run from context creation when no start time is given
- Customizable columns: override `ProgressContext.columns()` and point `StatusLine.progress_context_class` at the subclass

**Note**: This module requires the optional `statusline` extra (for `rich`) and is not exported in `__init__.py`. Install with:
```bash
uv add "llm7shi[statusline] @ git+https://github.com/7shi/llm7shi.git"
```
Import explicitly:
```python
from llm7shi.statusline import StatusLine
```

### [xml.py](xml.py) - XML Serialization
XML serialization/deserialization utilities for message logs, with flat style formatting and robust CDATA escape handling.

**Documentation**: [xml.md](xml.md)

**Key Features**:
- `messages_to_xml()` - Convert message lists to a minidom Document object
- `xml_to_str()` - Serialize a minidom Document object to a flat XML string (no indentation, newline-separated)
- `xml_to_messages()` - Convert a minidom Document back to a list of message dicts
- CDATA end sequence (`]]>`) escape/unescape handling to prevent parsing errors
- Message images saved as `<image src="..." mime="..."/>` references (Base64 only for images given as bytes) and read back on load
- Tool calls, tool results and `provider_data` round-trip, so a history saved mid-loop resumes


### [client.py](client.py) - LLM Client
Stateful LLM client encapsulating chat history tracking, XML serialization integration, and application-layer quality retries (runaway-guarding).

**Documentation**: [client.md](client.md)

**Key Features**:
- `Client` stateful, callable class (invoked via `client(...)`)
- Configuration via instance properties (model, temperature, etc.) for a clean call signature
- Integrated quality retry logic (detecting repetition, empty output, or length cap limits)
- Auto-appending conversation query/responses to history
- `usages` list collecting every call's `Usage`, including quality retries, for `sum(client.usages)`; `show_usage=True` also prints each one as it arrives
- `to_xml()` and `load_xml()` helper methods for seamless history persistence
- `images=[...]` attaches images (paths, `Path`s or bytes) to the turn's last prompt message; they stay in the history for later turns
- `tools=[...]` (callables, Pydantic models or dicts) for tool calling: calls are recorded in the history unexecuted, `add_tool_result(call, result)` answers them, and `client()` without a prompt sends the results back



### [image.py](image.py) - Image Input
Normalizes image sources for the `images` key of user messages, which each provider path converts into its own format. For the raw provider APIs behind it, see [docs/20261012-image-input.md](../docs/20261012-image-input.md).

**Documentation**: [image.md](image.md)

**Key Features**:
- `Image.load(source)` - Read a file path, `Path` or bytes into `Image(data, mime_type, path)`; the MIME type comes from the extension or, for bytes, the PNG/JPEG/GIF/WebP signature
- `to_data_url()` / `to_base64()` for providers that take encoded images
- `load_images()` - Normalize a message's `images` list

### [tool.py](tool.py) - Tool Calling
Shared conventions for tool calling: definitions, results and the history check. For the provider APIs behind it, see [docs/20261022-tool-calling.md](../docs/20261022-tool-calling.md).

**Documentation**: [tool.md](tool.md)

**Key Features**:
- `tool_definition()` - Normalize a callable, Pydantic model or dict into `{"name", "description", "parameters"}`
- `tool_result_content()` - A tool's return value as the string sent back (str as-is, `Exception` as `Error: ...`, otherwise JSON)
- `check_tool_results()` - Reject a history whose calls are not answered right after them
- `ToolCall` (in `response.py`) - `id`, `name`, `arguments` dict, and `raw_arguments` when parsing failed

### [monitor.py](monitor.py) - Stream Output Monitoring
Stream monitoring for output quality control, including repetition detection and length limits.

**Documentation**: [monitor.md](monitor.md)

**Key Features**:
- `StreamMonitor` - Class for monitoring streaming output
- `detect_repetition()` - Detect repetitive patterns in text output
- Real-time pattern and whitespace detection
- Provider-agnostic design for unified quality control
- `GptOssTemplateFilter` - Parser for gpt-oss template control tokens
- Channel-based content routing (analysis/final separation)

### [cli/](cli/) - Command-Line Interface
The `llm7shi` command, installed via `pyproject.toml [project.scripts]`. `python -m llm7shi` ([__main__.py](__main__.py), [__main__.md](__main__.md)) runs the same dispatcher.

#### [cli/__init__.py](cli/__init__.py) - Dispatcher
**Documentation**: [cli/__init__.md](cli/__init__.md)

**Key Features**:
- `md` subcommand - Render a Markdown file to the terminal, streamed through `MarkdownStreamConverter` to exercise the streaming path:
  ```bash
  uv run llm7shi md <markdown-file>
  ```
- `usage`, `models`, `chat`, `translate`, `ocr` and `chatgpt` subcommands - forwarded to their own modules below rather than redefining their parsers here
- `--version` prints `__version__`

#### [cli/usage.py](cli/usage.py) - Usage Log Command
**Documentation**: [cli/usage.md](cli/usage.md)

**Key Features**:
- `show [-a | -w] [-m MODEL ...]`/`merge` over `usage.jsonl`; `-f/--file` overrides `find_usage_file()`'s account-level default path; `show -w/--week` is `-a` limited to the last 7 UTC dates; `show -m/--model` (repeatable) limits output to the given models:
  ```bash
  uv run llm7shi usage show [-a | -w] [-m MODEL ...]
  uv run llm7shi usage merge
  ```
- `main()` can be pointed at directly as a downstream project's own console script, e.g. `usage = "llm7shi.cli.usage:main"`

#### [cli/models.py](cli/models.py) - Provider Model Listing
Lists the models a provider offers, to pick a value for the `model` argument. Supports OpenRouter, fetched from its public API (no API key needed), the OpenAI API (with `OPENAI_API_KEY`), the Gemini API (with `GEMINI_API_KEY`), and the ChatGPT plan (after `llm7shi chatgpt login`). Lists are cached for an hour in `$XDG_CACHE_HOME/llm7shi/` (default `~/.cache/llm7shi/`); the first output line shows the fetch time and cache file.

**Documentation**: [cli/models.md](cli/models.md)

**Key Features**:
- `format_openrouter_models(models, free=False)` - Table sorted by ID with the ID last: context, max output, USD per 1M tokens, non-text inputs, `RTJ` flags (reasoning `M`/`D`/`O`, tools `T`, JSON `S`/`J`), expiration date as `YYYY/MM/DD`
- `--free` limits the list to IDs ending with `:free` or text-output models whose input and output prices (`IN$/M`, `OUT$/M`) are both 0; a `:free` ID with a nonzero price is listed with a warning on stderr:
  ```bash
  uv run llm7shi models openrouter [--free]
  ```
- `openai` prints the models `OPENAI_API_KEY` can use at api.openai.com (fine-tuned ones included), sorted by ID with the creation date; `OPENAI_BASE_URL` is ignored:
  ```bash
  uv run llm7shi models openai
  ```
- `google` prints the models `GEMINI_API_KEY` can use, sorted by ID with the input/output token limits, whether `google:` can call it (`GEN`: `Y` if it supports `generateContent`), and display name; the ID is what goes after `google:`:
  ```bash
  uv run llm7shi models google
  ```
- `chatgpt` prints the plan's model names and slugs in server order:
  ```bash
  uv run llm7shi models chatgpt
  ```
- `--refresh` fetches again even when the cached list is less than an hour old; `llm7shi chatgpt login`/`logout` clear the ChatGPT cache

#### [cli/chatgpt.py](cli/chatgpt.py) - ChatGPT Sign-In
**Documentation**: [cli/chatgpt.md](cli/chatgpt.md)

**Key Features**:
- `login [--url] [--consent]`, `logout`, `status` (exits non-zero when the session is unusable):
  ```bash
  uv run llm7shi chatgpt login
  ```

#### [cli/chat.py](cli/chat.py) - Interactive Chat
**Documentation**: [cli/chat.md](cli/chat.md)

**Key Features**:
- Chat with one model through `Client`, keeping history across turns:
  ```bash
  uv run llm7shi chat openrouter:google/gemma-4-31b-it:free
  ```
- Each turn ends with an `input:N (N tps) | output:N (N tps) | ...` line on stderr (usage summed over quality retries; tokens/s from the final attempt's `Response` timestamps: uncached input over the time to the first chunk, which includes network latency, and output over the answer's own span using answer tokens only, since OpenAI and Gemini don't stream their thinking in full)
- `/think` shows whether thinking is on (default on), `/think on|off` switches it; `/image <path>` attaches an image to the next message (`/image` lists, `/image clear` discards; the same file twice is an error; kept after a failed turn); `/clear` clears the conversation history and the waiting images; `/copy` copies the last response to the clipboard with `wl-copy` (Wayland only); `/help`; `/exit` or Ctrl+D to quit
- An API error is reported and the session continues; the failed prompt is not added to history
- `-p/--prompt PROMPT` sends one message and exits without reading input (the text is sent as is, never as a `/` command); the model line, stats line and usage recording work as in a session, and the exit code is 1 if the turn fails. The model, stats and usage lines, the thinking section, tool calls (with `--bash`, also the command output), stop warnings and retry messages go to stderr and Markdown is not turned into terminal colors when stdout is not a terminal, so a redirect keeps the response as plain text:
  ```bash
  uv run llm7shi chat openrouter:google/gemma-4-31b-it:free -p "Hello"
  ```
- `-e/--effort EFFORT` sets the session's `reasoning_effort` (e.g. `none`, `minimal`, `low`, `medium`, `high`, `xhigh`, `max`; accepted values depend on the vendor and model)
- `--image PATH` (repeatable) attaches images to the first message, as if `/image PATH` had been typed before it; mainly for `-p`. A missing file or the same file twice exits with code 1 before any request:
  ```bash
  uv run llm7shi chat google:gemini-2.5-flash -p "What is in this picture?" --image photo.jpg
  ```
- `--completions` forces Chat Completions instead of the Responses API for real OpenAI, as in `parse_model_args()`
- `--bash` (experimental) gives the model a `bash` tool that runs a command in the current directory; each command is shown and runs only after `y` at the `run?` prompt, while Enter declines and any other text declines with that text as the reason the model sees. Output is cut at 10,000 characters and a command times out after 60 seconds; the turn continues until the model answers without a call
- `--yolo` is `--bash` with every command run without asking; `-p` takes `--yolo` only, since it reads no input to confirm a command with (`-p` with `--bash` is an error):
  ```bash
  uv run llm7shi chat --yolo ollama:qwen3:1.7b -p "Count the Python files here"
  ```
- For `openai:`/`gpt-` models, or any model with `--save-usage` (the rule from [docs/20260924-usage-log.md](../docs/20260924-usage-log.md)), the session's usage is appended to `usage.jsonl` on exit (Ctrl+C included) and today's totals for the model are printed

## Usage Examples

### Basic Import
```python
from llm7shi import generate_content_retry, Response

response = generate_content_retry(["Hello, World!"])
print(response.text)
```

### Structured Output
```python
from llm7shi import build_schema_from_json, config_from_schema

schema = build_schema_from_json(json_schema_dict)
config = config_from_schema(schema)
response = generate_content_retry(contents, config=config)
```

### Enhanced Schema Prompts
```python
from llm7shi import create_json_descriptions_prompt

# Automatically extract schema descriptions for better model compliance
enhanced_prompt = create_json_descriptions_prompt(your_schema)
response = generate_content_retry([user_input, enhanced_prompt], config=config)
```

### Multi-Provider Support
```python
from llm7shi.compat import generate_with_schema

# Works with all providers
response = generate_with_schema(
    contents=["Your prompt"],
    schema=YourModel,
    model="openai:gpt-4.1-mini"  # or "google:gemini-2.5-flash" or "ollama:qwen3:4b"
)
print(response.text)

# OpenAI-compatible providers (OpenRouter, Groq, X.AI)
response = generate_with_schema(
    contents=["Your prompt"],
    model="openrouter:"  # Uses default model: google/gemma-4-31b-it:free
)

response = generate_with_schema(
    contents=["Your prompt"],
    model="groq:llama-3.3-70b-versatile"  # Specify a model
)

response = generate_with_schema(
    contents=["Your prompt"],
    model="grok:grok-4-1"  # X.AI Grok
)

response = generate_with_schema(
    contents=["Your prompt"],
    model="cerebras:llama3.1-8b"  # Cerebras
)

response = generate_with_schema(
    contents=["Your prompt"],
    model="sarashina:"  # SB Intuitions Sarashina, default model: sarashina3-mini
)

# Local llama.cpp server (endpoint: see ../README.md#vendor-prefixes)
response = generate_with_schema(
    contents=["Your prompt"],
    model="llama.cpp:my-model"
)

# Images go in an `images` key on user messages (paths, Paths or bytes)
response = generate_with_schema(
    [{"role": "user", "content": "Describe this image.", "images": ["photo.jpg"]}],
    model="google:gemini-2.5-flash",
)

# Tool calls come back unexecuted; results go back as `tool` messages
def get_weather(city: str) -> dict:
    """Get the current weather for a city."""
    ...
response = generate_with_schema(["Weather in Tokyo?"], model="google:", tools=[get_weather])
for call in response.tool_calls:
    print(call.name, call.arguments)

# Multi-turn conversation with message format
messages = [
    {"role": "system", "content": "You are helpful."},
    {"role": "user", "content": "What is Python?"},
    {"role": "assistant", "content": "Python is a programming language."},
    {"role": "user", "content": "What makes it special?"}
]
response = generate_with_schema(messages, model="google:gemini-2.5-flash")

# Custom endpoint with authentication
response = generate_with_schema(
    contents=["Your prompt"],
    schema=YourModel,
    model="openai:gpt-4@http://my-proxy.com/v1|MY_PROXY_KEY"
)

# Local server without authentication (secure default)
response = generate_with_schema(
    contents=["Your prompt"],
    schema=YourModel,
    model="openai:gpt-4@http://localhost:11434/v1"
)

# Backward compatibility still works
response = generate_with_schema(
    contents=["Your prompt"],
    schema=YourModel,
    model="gemini-2.5-flash"  # or "gpt-4.1-mini"
)
```

## Architecture

The package follows a modular design with clear separation of concerns:

```
llm7shi/
├── __init__.py      # Public API exports
├── __main__.py      # Command-line entry point
├── gemini.py        # Gemini-specific implementation
├── openai.py        # OpenAI-specific implementation
├── ollama.py        # Ollama-specific implementation
├── response.py      # Response data class
├── usage.py         # Token-usage data class
├── utils.py         # Shared utility functions
├── compat.py        # Multi-provider compatibility
├── terminal.py      # Output formatting
├── statusline.py    # Rich-based progress display (optional)
├── monitor.py       # Stream output monitoring
├── xml.py           # XML serialization/deserialization
├── tool.py          # Tool calling conventions
└── client.py        # Stateful LLM client
```

Each module:
- Has comprehensive documentation in a corresponding `.md` file
- Can be used independently or in combination
- Follows consistent patterns and conventions
- Is designed for extensibility

## Environment Setup

The environment variables each vendor prefix reads (API keys, `OLLAMA_HOST`, `LLAMA_CPP_HOST`, `STRATA_HOST`, `LLAMA_CPP_API_KEY`, `STRATA_API_KEY`, `OPENAI_BASE_URL`) are listed in the root README's [Vendor Prefixes](../README.md#vendor-prefixes).

### Custom OpenAI-Compatible Endpoints
For authenticated custom endpoints, set a custom environment variable:
```bash
export MY_PROXY_KEY="your-proxy-api-key"
```

Then use with: `model="openai:gpt-4@http://my-proxy.com/v1|MY_PROXY_KEY"`

If the variable named by `|api_key_env` (or a pre-configured provider's, such as `OPENROUTER_API_KEY`) is unset or empty, a `ValueError` is raised before any request is sent.

**Security Note**: When using `@base_url` without `|api_key_env`, the library sends a non-functional placeholder instead of your real `OPENAI_API_KEY`, to prevent accidentally leaking it to untrusted servers.

## Dependencies

- `google-genai` - Google's Gemini API client
- `openai` - OpenAI API client (for compat.py)
- `ollama` - Ollama API client (for ollama.py)
- `pydantic` - Data validation (for schema support)
- `rich` - Progress display (optional, for statusline.py; install via the `statusline` extra)
- `keyring`, `pyjwt[crypto]` - OS keyring access, ID-token verification and token encryption (for chatgpt.py)

See the main project README for installation instructions.
