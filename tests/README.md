# Tests

This directory contains pytest tests for llm7shi library modules and functionality. All tests use mocked API calls to avoid requiring real API keys or making network requests.

## Test Structure

Tests are organized by module to provide comprehensive unit test coverage:

### Core Module Tests

#### [test_gemini.py](test_gemini.py) - Gemini API Module Tests
Unit tests for the core Gemini API wrapper functionality in `llm7shi/gemini.py`.

**Key Features**: Response dataclass, schema building, content generation with retry logic, file operations, thinking process extraction, usage extraction from `usage_metadata`.

#### [test_openai.py](test_openai.py) - OpenAI API Module Tests
Unit tests for the OpenAI API wrapper in `llm7shi/openai.py`.

**Key Features**: Retry-After extraction from 429 errors, usage extraction for both the Chat Completions (`choices=[]` extra chunk) and Responses (`response.completed` event) transports, skipping the empty-choices usage chunk in `process_chunk()`.

#### [test_chatgpt.py](test_chatgpt.py) - Sign in with ChatGPT Tests
Unit tests for `llm7shi/chatgpt.py` and the `chatgpt:` route, with the token endpoint, discovery, JWKS and Responses API mocked and an in-memory keyring.

**Key Features**: Nothing secret or personal in the credential file and only the key in the keyring, plain-text keyring refused, a lost key requiring login while keeping the registration, registration and reauthorization parameters, browser login through the loopback listener (including the free-port fallback), pasted-URL validation, state/client/account mismatches, consent, refresh rotation and terminal errors, revocation, ID-token checks, and inference rules (`store`/`stream`/`instructions`, last model by default, `OPENAI_BASE_URL` ignored, `temperature` rejected, 401 refresh-and-retry, missing `response.completed`, `response.failed`, no retry on the 429 usage limit).

#### [test_ollama.py](test_ollama.py) - Ollama API Module Tests
Unit tests for usage extraction in `llm7shi/ollama.py`.

**Key Features**: Excluding non-usage keys (`model`, `message`, etc.) from the final chunk's `model_dump()`, returning `None` before the stream reaches `done=True`.

#### [test_utils.py](test_utils.py) - Utility Functions Tests
Unit tests for helper functions in `llm7shi/utils.py`.

**Key Features**: Parameter display, OpenAI message conversion, `locked()`'s read/write round trip, lock release on exit, `TimeoutError` when another handle already holds the lock, the content staying readable while locked (Windows locks are mandatory), and four processes appending without interleaving.

#### [test_utils_schema.py](test_utils_schema.py) - Schema Processing Tests
Unit tests for schema transformation functions in `llm7shi/utils.py`.

**Key Features**: Schema modification for OpenAI compatibility, reference resolution and inlining, circular reference handling.

#### [test_utils_descriptions.py](test_utils_descriptions.py) - Schema Description Processing Tests
Unit tests for schema description extraction and prompt generation functions in `llm7shi/utils.py`.

**Key Features**: Description extraction from JSON schemas and Pydantic models, cross-provider prompt generation, multi-provider consistency validation.

#### [test_monitor_repetition.py](test_monitor_repetition.py) - Repetition Detection Tests
Unit tests for the `detect_repetition()` function in `llm7shi/monitor.py`.

**Key Features**: Pattern detection algorithms, threshold validation, edge case handling, LLM loop prevention.

#### [test_monitor_whitespace.py](test_monitor_whitespace.py) - Whitespace Detection Tests
Unit tests for the `_calculate_trailing_whitespace_weight()` function in `llm7shi/monitor.py`.

**Key Features**: Weighted whitespace calculation, \r\n pair handling, threshold validation, edge case coverage, mixed whitespace combinations.

#### [test_compat.py](test_compat.py) - Multi-Provider Compatibility Tests
Unit tests for the compatibility layer in `llm7shi/compat.py`.

**Key Features**: Model selection, multi-provider generation, schema processing, error handling.

#### [test_compat_vendor.py](test_compat_vendor.py) - Vendor Prefix Routing Tests
Unit tests for vendor prefix functionality in `llm7shi/compat.py`.

**Key Features**: Vendor prefix parsing, backward compatibility, default model delegation, error boundary validation.

#### [test_stream.py](test_stream.py) - Stream Generator Module Tests
Unit tests for the core `StreamGenerator` base class and execution loop in `llm7shi/stream.py`.

**Key Features**: Streaming generator success, early stopping via monitor, rate-limit countdown retry execution, exception propagation, backoff sleeps, wrapping `extract_usage()`'s result into a `Usage` object, and recording request/first-thought/first-answer/end timestamps on `Response` (restarted per retry attempt).

#### [test_response.py](test_response.py) - Response Module Tests
Unit tests for the `Response` dataclass in `llm7shi/response.py`.

**Key Features**: `usage` defaults to `None`.

#### [test_usage.py](test_usage.py) - Usage Module Tests
Unit tests for the `Usage` dataclass and the usage.jsonl persistence helpers in `llm7shi/usage.py`.

**Key Features**: Normalized field fallback across each provider's raw shape (Ollama, Gemini, OpenAI Responses, OpenAI Chat Completions), `to_dict()` omitting `None`s and `raw`, `__repr__` matching `to_dict()`, `+` aggregation across multiple calls (ignoring `raw`, chaining correctly); `format_usage_line()`'s compact rendering; `append_usage()`/`parse_usage_file()` round-tripping and summing records with UTC date bucketing; `merge_usage()` consolidating same-day/model records idempotently; Chat Completions reasoning folded into output/total when `completion_tokens < reasoning_tokens`; `print_today_totals()`'s date lookup, model filtering, `file=` output stream, and default path/date; `append_usage()` creating missing parent directories; `find_usage_file()`'s account-level default (`$XDG_STATE_HOME` or `~/.local/state`) without creating anything, and `search_upward=True`'s upward search with `FileNotFoundError` when nothing is found; the `llm7shi usage show -m`/`-w` CLI (`-w` keeping only the last 7 UTC dates and rejecting `-a` alongside it) (`llm7shi/cli/usage.py`), and `llm7shi.usage.main` still forwarding to it.

#### [test_terminal.py](test_terminal.py) - Terminal Formatting Tests
Unit tests for terminal output formatting in `llm7shi/terminal.py`.

**Key Features**: Bold formatting, markdown conversion, streaming processing, Windows compatibility, `AnswerStream` sending its hooks, thinking section and tool call lines to stderr.

#### [test_statusline.py](test_statusline.py) - Progress Display Tests
Unit tests for the Rich-based `StatusLine`/`StatusLineConsoleStream` in `llm7shi/statusline.py` (requires the `statusline` extra).

**Key Features**: Headless Rich console output verification, retry countdown with and without an active progress bar, `active_progress` lifecycle.

#### [test_gpt_oss.py](test_gpt_oss.py) - gpt-oss Template Filter Tests
Unit tests for the gpt-oss template filter in `llm7shi/monitor.py`.

**Key Features**: Control token parsing, channel-based routing, role filtering, filter activation logic, stream chunk boundary handling.

#### [test_xml.py](test_xml.py) - XML Serialization Tests
Unit tests for the XML serialization/deserialization helper functions in `llm7shi/xml.py`.

**Key Features**: CDATA escaping, roundtrip data integrity, flat formatting style (no indentation, newline-separated), handling of empty content.

#### [test_image.py](test_image.py) - Image Input Tests
Unit tests for `llm7shi/image.py` and the `images` message key across modules.

**Key Features**: Loading paths/bytes with MIME detection, user-only validation, parameter display, conversion for Gemini, the Responses API, Chat Completions (text-only messages left untouched) and Ollama, XML references round trip, `Client` attaching images to the last prompt and keeping them in history.

#### [test_client.py](test_client.py) - LLM Client Tests
Unit tests for the stateful Client implementation in `llm7shi/client.py`.

**Key Features**: Initialization, deep copying of history state, callable syntax (`client(...)`), parameter propagation validation, quality retry execution (repetition, empty, max length), `usages` collecting every attempt including quality retries (and starting empty on `copy()`), `show_usage` printing each attempt's usage (off by default), XML state loading and saving.

#### [test_cli.py](test_cli.py) - Command-Line Entry Point Tests
Unit tests for the `llm7shi` command in `llm7shi/cli/__init__.py`.

**Key Features**: `--version` printing the package version, `usage -h` naming the command as `llm7shi usage`, and exiting quietly when stdout is closed early (run as a subprocess).

#### [test_cli_chat.py](test_cli_chat.py) - Chat Command Tests
Unit tests for `llm7shi chat` in `llm7shi/cli/chat.py`, with generation mocked and input fed until a simulated Ctrl+D.

**Key Features**: Per-turn usage line with input/output tokens/s, `/think` showing and toggling `include_thoughts`, `/image` attaching an image to the next message only (listing, clearing, a bad path, kept after a failed turn), `/clear` emptying the history and the waiting images, a duplicate `/image` rejected, `/copy` passing the last response to `wl-copy` (or an error without it), `/help` and `/exit`, usage recorded once on exit for `openai:`/`gpt-` models or `--save-usage` (also on Ctrl+C, including attempts of a failed turn), an API error keeping the session alive without adding the failed prompt to history, `-p/--prompt` sending one message without reading input (exit code 1 on failure, usage still recorded, stdout holding the response alone, stop warnings and regeneration notices on stderr), terminal formatting only when stdout is a terminal, `-p` with `--bash` rejected and `--yolo` running commands without asking (also implying `--bash`), `format_stats()` formatting, and `token_rates()` excluding reasoning tokens and thinking time (falling back to all output when no reasoning count is reported).

#### [test_cli_models.py](test_cli_models.py) - Model Listing Command Tests
Unit tests for `llm7shi models` in `llm7shi/cli/models.py`, with the provider fetches mocked.

**Key Features**: Sorting by ID and column formatting (token counts, prices including router `var`, input abbreviations, the `RTJ` flags, `YYYY/MM/DD` expiry, decimal and binary token sizes), `--free` filtering, the OpenAI date/ID list (with `OPENAI_BASE_URL` ignored), the Google table (`GEN` mark, `models/` dropped), the ChatGPT name/ID list, the model-list cache (reuse within the TTL, `--refresh`, broken files, the header line, clearing on ChatGPT login/logout), and dispatch from the `llm7shi` command.

## Running Tests

Execute all tests with:

```bash
uv run pytest
```

### Test Options

```bash
# Run with verbose output
uv run pytest -v

# Run specific test module
uv run pytest tests/test_gemini.py

# Run specific test class
uv run pytest tests/test_gemini.py::TestResponse

# Run specific test function
uv run pytest tests/test_gemini.py::TestResponse::test_response_init

# Run with coverage report
uv run pytest --cov=llm7shi

# Run tests matching a pattern
uv run pytest -k "schema"
```

## Test Strategy

### Mock Implementation
- **No API Calls**: Most tests use `unittest.mock.patch` to mock API clients and methods
- **Dummy Credentials**: API tests set `GEMINI_API_KEY=dummy` and `OPENAI_API_KEY=dummy` to avoid requiring real API keys
- **Realistic Responses**: Mock data simulates actual API response patterns for Gemini, OpenAI, and Ollama
- **Pure I/O Testing**: Terminal formatting tests use actual colorama output without mocking for realistic validation
- **Isolated Testing**: Complete separation from external dependencies

### Mock Patterns
- **Gemini API**: Mock `genai.Client` and `client.models.generate_content_stream()`
- **OpenAI API**: Mock `openai.OpenAI` and `client.chat.completions.create()` (OpenAI-compatible endpoints via `base_url`) or `client.responses.create()` (real OpenAI, no `base_url`)
- **Ollama API**: Mock `ollama.chat()` function for local model interactions
- **File Operations**: Mock file upload/delete operations and processing state polling
- **Environment Variables**: Use `monkeypatch.setenv()` for API key setup
- **Streaming Responses**: `MockChunk` class simulates realistic streaming chunks

### Test Organization
Tests are organized by functionality within each module:

1. **Class-based Testing**: Related tests grouped into test classes (e.g., `TestResponse`, `TestSchemaBuilding`)
2. **Comprehensive Coverage**: Each public function and method has dedicated test cases
3. **Edge Case Testing**: Error conditions, empty inputs, malformed data, and boundary conditions
4. **Parameter Validation**: All function parameters and their combinations are tested
5. **State Management**: Streaming converters and stateful objects are thoroughly tested

## Benefits

- **Fast Execution**: No network delays or API quota consumption
- **Reliable Results**: Consistent behavior regardless of API availability
- **Development Workflow**: Enable test-driven development without external dependencies
- **CI/CD Ready**: Tests can run in any environment without API credentials
- **Modular Coverage**: Each module can be tested independently
- **Regression Prevention**: Comprehensive unit tests catch breaking changes early

## Test Structure

Each test file follows a consistent pattern:

1. **Imports**: Module-specific imports and test utilities
2. **Mock Classes**: Reusable mock objects (e.g., `MockChunk` for API responses)
3. **Fixtures**: Shared test setup (e.g., `set_dummy_api_key`)
4. **Test Classes**: Grouped by functionality for better organization
5. **Test Methods**: Individual test cases with descriptive names
6. **Assertions**: Comprehensive validation of outputs and side effects

### Shared Fixtures
[conftest.py](conftest.py) points `XDG_CACHE_HOME` at a temporary directory for every test, so the `llm7shi models` cache written with mocked data never lands in the real `~/.cache`.

### Test Naming Convention
- Test files: `test_{module_name}.py`
- Test classes: `Test{ClassName}` or `Test{FunctionGroup}`
- Test methods: `test_{specific_functionality}`

All tests are designed to be independent, fast, and provide comprehensive coverage of the library's functionality without requiring external API access.