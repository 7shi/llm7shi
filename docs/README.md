# Documentation

This directory contains design notes, implementation insights, and technical discussions about llm7shi development.

## Overview

These documents capture important design decisions, experimental ideas, and technical explorations that inform the library's evolution. They complement the module-level documentation by providing broader context and future-looking perspectives.

## Available Documents

### [20250629-repetition-detection.md](20250629-repetition-detection.md) - Repetition Detection in Streaming Output
Technical exploration of detecting and handling repetitive patterns in LLM streaming output.

Key topics:
- Pattern detection algorithms for streaming text
- Performance considerations for real-time processing
- Integration with quality control mechanisms

### [20250630-schema-jsx.md](20250630-schema-jsx.md) - Thoughts on Schema Generation and JSX-like Syntax
Design exploration for more intuitive schema definition approaches.

Key topics:
- Dynamic schema generation from dictionaries
- JSX-like declarative syntax proposals
- Python-idiomatic alternatives (decorators, classes)
- Generation order considerations for better LLM output

### [20250702-ollama-thinking.md](20250702-ollama-thinking.md) - Ollama Thinking and JSON Format Conflict
Investigation and resolution of JSON malformation when combining Ollama's thinking functionality with structured output.

Key topics:
- Systematic debugging methodology for multi-provider issues
- Ollama API behavior with think=True and format parameters
- Automatic thinking disabling for structured output scenarios (Resolved in later Ollama versions)
- API limitation workarounds and design trade-offs

### [20250703-schema-descriptions.md](20250703-schema-descriptions.md) - Schema Descriptions and Multi-Provider Compatibility
Exploration of challenges and solutions for consistent schema-based structured output across different LLM providers.

Key topics:
- Provider-specific handling of schema metadata and descriptions
- Systematic evaluation of instruction formats for schema compliance
- Client-side solution for Ollama's schema description limitations
- Best practices for multi-provider structured output reliability

### [20251204-ollama-cleanup.md](20251204-ollama-cleanup.md) - Ollama Streaming Cleanup and Connection Management
Investigation and resolution of persistent server-side sessions when interrupting Ollama streaming responses.

Key topics:
- HTTP client connection pooling and session persistence issues
- Ollama API limitations for server-side cancellation
- Explicit client cleanup with try...finally pattern
- Implementation changes in llm7shi for proper resource cleanup

### [20251206-repetition-threshold.md](20251206-repetition-threshold.md) - Repetition Detection Threshold Adjustment
Adjustment of repetition detection thresholds following weighted whitespace detection enhancement.

Key topics:
- Dynamic base algorithm for threshold calculation
- Monotonic non-decreasing constraint for early termination
- Coordination with whitespace detection thresholds
- Selection of base=340 and pattern_len>=21 threshold

### [20251207-quasi-repetition.md](20251207-quasi-repetition.md) - Quasi-Repetition Detection Algorithm
Gap-tolerant detection for patterns with small variations like "foo1foo2foo3...".

Key topics:
- Gap constraint: `gap_length < pattern_length` for valid quasi-repetition
- Backward scanning algorithm for efficient detection
- Integration with existing exact-match algorithm
- Variable-length gap handling (e.g., "9", "10", "100")

### [20260112-api-key-security.md](20260112-api-key-security.md) - API Key Security for Custom OpenAI-Compatible Endpoints
Discovery and resolution of API key leakage vulnerability when using custom endpoints.

Key topics:
- OpenAI SDK's automatic `OPENAI_API_KEY` usage with `base_url`
- Security risk of sending production keys to local/test servers
- `api_key_env` parameter design with secure defaults
- Extended syntax `model@base_url|api_key_env` for explicit control
- Three-tier API key selection logic
- Syntax evaluation: `$`, `|`, and `?` delimiter comparison

### [20260607-openrouter-reasoning.md](20260607-openrouter-reasoning.md) - OpenRouter Reasoning Control
How `include_thoughts` maps onto OpenRouter's reasoning controls and why `reasoning.enabled` is sent explicitly for both states.

Key topics:
- Extracting `delta.reasoning` into `Response.thoughts` via the OpenAI-compatible layer
- Evolution of the disable mechanism: `exclude` → `max_tokens=0` → `enabled=False`
- Why `exclude` only hides reasoning while the model still thinks
- Sending `enabled` explicitly so models that default to no reasoning (e.g. google/gemma) honor `include_thoughts=True`
- Provider-specific caveat for the direct `google:` path
- Addendum: `reasoning_effort` sent as `reasoning.effort`, off winning over an effort, and forwarding to `groq:`/`grok:`/`cerebras:`/`sarashina:` after checking their documentation

### [20260608-provider-apis.md](20260608-provider-apis.md) - Raw Provider APIs Behind the Wrapper
Side-by-side look at the raw provider APIs that llm7shi wraps, using the same Gemma 4 model across Google, OpenRouter, and Ollama.

Key topics:
- Per-provider client creation, thinking enablement, and thinking/answer field differences
- Comparison table of all four divergence points
- How `generate_with_schema()` collapses them into one call with a vendor prefix
- Caveat: disabling reasoning is not uniform (Gemma via Gemini API vs. `gemini-2.5-flash`)

### [20260826-inline-rationale.md](20260826-inline-rationale.md) - Inlining Module Documentation into Code Comments
Restructuring of the module `.md` documentation policy to inline single-anchor rationale into code comments and narrow where paired `.md` files apply.

Key topics:
- Single-anchor rationale (tied to one function/line/constant) moves into a code comment; only cross-cutting rationale stays in the `.md`
- Paired `.md` files narrowed to `llm7shi/` only, since `tests/` and `examples/` are small standalone scripts
- `tests/` and `examples/` rationale folded into top-of-file docstrings, with "See also" notes replacing shared cross-file docs
- Two-round, parallelized migration verified with the full test suite after each pass
- Follow-up fix for dead links left in `examples/README.md` and `tests/README.md` after removing the per-file docs

### [20260831-statusline-extensibility.md](20260831-statusline-extensibility.md) - Making StatusLine Extensible
Rework of `statusline.py` so downstream projects can vary the progress bar by subclassing instead of reimplementing it.

Key topics:
- Provenance traced by commit through multilingual-reader and dante-corpus, showing the trailing clock's process-wide origin was inherited rather than chosen
- Subclassing (`ProgressContext.columns()`, `StatusLine.progress_context_class`) chosen over per-insertion-point keyword arguments
- Insertion points located by column type via `index_of()`, which is why `LabelColumn` and `SeparatorColumn` exist
- Where a customization hook stops being worth it: `MofNColumn`'s reverted `text_format` versus `ProcessElapsedColumn.elapsed()`
- `ElapsedColumn` (unix time, crosses processes) and `ProcessElapsedColumn` (monotonic) deliberately keeping different clocks
- `started_at` admitted as a keyword argument as a value the run has, not a knob on the layout
- Markup parsing, countdowns without a bar, and nested bars: three defects found in the downstream workarounds
- Why one shared `Progress` for all bars was deferred

### [20260903-responses-api.md](20260903-responses-api.md) - Responses API for OpenAI Reasoning Summaries
Why `openai.py` gained a second transport (the Responses API) for real OpenAI, and how the routing rule evolved from a reasoning-model whitelist to destination-only routing with a legacy-model blacklist.

Key topics:
- Chat Completions never exposes a reasoning summary for standard OpenAI models; the Responses API does, via `response.reasoning_summary_text.delta`
- Why routing by destination (`base_url is None`) beat a reasoning-model whitelist, and why the remaining model check (`NON_REASONING_MODEL_RE`) is a blacklist, not a whitelist
- `reasoning_effort` added as its own parameter rather than overloading `include_thoughts`, following the `thinking_budget` precedent
- `USE_COMPLETION` escape hatch and the `--completion` example flag
- Explicit scope cut: no multi-turn reasoning continuity, and why an empty `Response.thoughts` for a reasoning model isn't necessarily a bug

### [20260915-token-usage.md](20260915-token-usage.md) - Token Usage Fields Across Providers
Survey of where each provider puts token-usage information in its streaming response, which informed the design of `Response.usage` (the `Usage` class in `llm7shi/usage.py`).

Key topics:
- Ollama: flat fields (`prompt_eval_count`/`eval_count`) on the final chunk only, no separate reasoning-token count even with thinking enabled
- Gemini: cumulative `usage_metadata` repeated on every chunk
- OpenAI Responses API: `response.usage` on the final `ResponseCompletedEvent`
- OpenAI Chat Completions / OpenRouter: extra `choices=[]` chunk, requires `stream_options={"include_usage": True}`
- Comparison table of field names and delivery shapes across all four
- How each `extract_usage()` builds `Usage.raw` (whole-object `model_dump()`, or an exclude-list for Ollama's flat chunk) so provider fields added later show up automatically

### [20260918-llama-cpp.md](20260918-llama-cpp.md) - llama.cpp Endpoint Support: Four Fixes and a Prefix
A cluster of issues found while exercising `openai.py` against a real llama.cpp server, the `llama.cpp:` vendor prefix added once they were fixed, and reasoning control for the Chat Completions path.

Key topics:
- `openai` SDK 3.7+ rejecting an empty `api_key`; non-empty placeholder instead of `""`
- `delta.reasoning_content` (llama.cpp/vLLM) missed by the `delta.reasoning`-only check from the OpenRouter reasoning work
- `OPENAI_BASE_URL` bypassing the destination-based Responses/Chat-Completions routing rule
- New `llama.cpp:` vendor prefix, defaulting to `localhost:8080` only when `OPENAI_BASE_URL` is unset
- Why the gpt-oss template filter was kept despite llama.cpp now parsing reasoning natively
- `reasoning_effort`/`include_thoughts` forwarded to Chat Completions as a top-level param and `extra_body.chat_template_kwargs.enable_thinking`, merged safely against an existing `extra_body`

### [20260924-usage-log.md](20260924-usage-log.md) - Recording Token Usage in usage.jsonl
How a downstream CLI accumulates `Response.usage` over a run, records it in the shared `usage.jsonl`, and reads the totals back.

Key topics:
- Log format and the account-level default path from `find_usage_file()`
- Typical pattern: `Client.usages` collects every call (including quality retries), `sum()` once at the end, one `append_usage()`, then `print_today_totals()`
- Three levels of output: each call's `Usage` via `Client(show_usage=True)`, `--- Total Usage ---` for the run, and today's totals from the log
- Appending once per run versus once per call, and what is lost if a run is killed
- `USAGE_PATH = None` set via `find_usage_file()` only for metered models (or `--save-usage`), as the program's single switch for recording
- `models=[...]` to show only the models this run used from a shared file
- Checking and consolidating the log with the `llm7shi usage show`/`merge` command

### [20261007-disable-thinking.md](20261007-disable-thinking.md) - Making `include_thoughts=False` Stop the Thinking
Reasoning-token measurements showing that `include_thoughts=False` only hid reasoning on OpenAI and Gemini, and the fixes that make it stop the thinking itself.

Key topics:
- Why earlier checks missed it: judging by absent thought text instead of reasoning-token counts
- How `Response.usage`, with reasoning tokens reported across providers, made it measurable
- OpenAI: omitting `reasoning` leaves the default effort; `effort: "none"` stops it every time
- Gemini: `ThinkingConfig.include_thoughts` only controls whether thoughts are returned; `thinking_budget=0` stops 2.5 and only reduces 3.x
- `NO_ZERO_BUDGET_MODEL_RE` skipping Gemma and Pro models, which reject a zero budget
- OpenRouter: `enabled: false` confirmed to stop reasoning; `exclude: true` measured as hiding it
- Why local servers (Ollama, llama.cpp) cannot hide reasoning server-side

### [20261012-image-input.md](20261012-image-input.md) - Image Input Across Providers
How Gemini, OpenAI (Chat Completions and Responses API) and Ollama each take images, with sample code, and how llm7shi abstracts them into an `images` key on user messages.

Key topics:
- Gemini `Part.from_bytes`/Files API/`from_uri`, OpenAI `image_url` vs. `input_image` parts with data URLs, Ollama's `images` list and its path-or-Base64 guessing
- Comparison table of where images go, local-file handling, MIME types, and detail control
- An `images` key instead of list `content`, so text-only requests stay unchanged
- `Image.load()` normalization and the per-provider conversions, images placed before text everywhere
- `Client(images=...)` keeping images in history, XML file references, and `/image` in `llm7shi chat`
- What was left out (URLs, file stores, PIL, `detail`/`media_resolution`) and open points for real-API checks

### [20261022-tool-calling.md](20261022-tool-calling.md) - Tool Calling Across Providers
Survey of how Gemini, OpenAI (Responses API and Chat Completions) and Ollama expose tool calling, the abstraction implemented in llm7shi (manual loop only), and the real-API results before and after implementation.

Key topics:
- Comparison table of definitions, calls, results and streaming shapes across providers
- Layering: low-level `tools` argument and `Response.tool_calls`; `Client` records calls and results in history, while execution and the loop stay with the caller
- `tool_calls` on assistant messages and a `tool` role, following the `images` key precedent
- `provider_data` for opaque loop state (Gemini thought signatures, Responses reasoning items, Ollama thinking), tagged by API
- `extract_tool_calls()`/`extract_provider_data()` hooks parallel to `extract_usage()`
- Harness-style base: `resp.tool_calls`, `add_tool_result()` and `client()` without a prompt, with all loop state in history (so XML can save it)
- Tools and a schema made mutually exclusive, replacing an automatic schema-only follow-up request
- Real OpenAI's Chat Completions needing `reasoning_effort="none"` with tools
- Automatic loop helper deferred until a `bash` tool experiment in `llm7shi chat`
- Real-API results: Gemini's required thought signatures, optional Responses reasoning replay, streamed call shapes, and `examples/tools.py` on six providers

### [20261107-plamo3translate.md](20261107-plamo3translate.md) - PLaMo 3 Translate on llama.cpp
How PLaMo 3 Translate was brought in through `llama-server --jinja`, leading to a generic `extra_body` parameter, the `Client.plamo3translate()` smart constructor and the `llm7shi translate` command.

Key topics:
- Translation options as chat-template variables (`chat_template_kwargs`) rather than prompt text, and why Chat Completions was chosen over raw PFML3 prompts
- Real-server findings: no stop sequences needed, Japanese as the default target from any source language, system messages skipped, message-shape validation
- `extra_body` replacing a dedicated `chat_template_kwargs` parameter before release
- Merging with `reasoning.enabled` and `enable_thinking`, and rejecting `google:`/`ollama:` as an exception to ignoring unsupported parameters
- `Client.extra_body` edited between calls, and why `copy()` deep-copies it
- A classmethod constructor rather than a subclass, since `Client`'s history already matches the translation-history format
- `llm7shi translate`: paragraphs and verbatim code blocks, trimmed history, auto→ja by default like the constructor, per-paragraph glossary, streaming with `markdown=False` and warnings on stderr when piped, a runaway guard instead of retries
- Out of scope: Completions API, history trimming in `Client`, Ollama

### [20261116-repeat-limit.md](20261116-repeat-limit.md) - Ollama's Token Repeat Limit
How Ollama's fixed token repeat limit ended `llm7shi ocr` runs, how llm7shi now treats it as a repetition stop, and why GLM-OCR's runaway on dot leaders is accepted.

Key topics:
- The limit in `llm/llama_server.go`: more than 100 identical tokens (white space trimmed), not configurable
- Before 0.34.1: a limit of 30 and a silent end with no error and no `done` chunk, relevant to projects pinned to 0.30.6
- `ResponseError` with `status_code` `-1`, told apart only by its message
- The page image showing a real runaway (about 20 dots on the page, 102 in the output), not a wrong stop
- `make_stream()` and `StreamProcessor.stop_for_repetition()` keeping the text so far as `Response.repetition`
- The "regenerating" warning dropped after the last attempt
- Prompt experiments: free-form instructions and `Table Recognition:` leaving GLM-OCR's output unchanged
- Approaches not pursued: a patched Ollama, `repeat_penalty`, splitting or cleaning the image, another model

### [20261126-chatgpt-plan.md](20261126-chatgpt-plan.md) - ChatGPT Plan Usage (`chatgpt:`)
How Sign in with ChatGPT was re-implemented from the codex-oauth sample, which documented rules it follows, and why credentials are a keyring-held key plus an encrypted file.

Key topics:
- Rules carried over from codex-oauth's `SPEC.md` (registration, ID-token checks, refresh, sign-out, inference limits)
- Browser login on a `127.0.0.1` listener as in codex-oauth 0.0.1, with a port fallback; `--url` for the paste flow
- Windows Credential Manager's 2,560-byte UTF-16 limit against a 2,106-character access token
- The Codex CLI's key-in-keyring, encrypted-file design applied on every OS; host ID, client ID and issuer the only plain-text fields
- `ChatGPTStreamGenerator`: 401 refresh-and-retry, `response.completed` as the only success, no retry on the 429 usage limit
- Follow-up: the key read from the keyring once per process, so requests survive the keyring going away mid-run
- What the encryption protects: a leaked `chatgpt.json` on its own, not same-user code, against which an unlocked keyring and an in-memory key are equally exposed

### [20261127-summary-parts.md](20261127-summary-parts.md) - Reasoning Summary Parts Run Together
Why the Responses API reasoning summary was displayed without line breaks, and the fix.

Key topics:
- Summary structure: several reasoning items per response, several summary parts per item
- No newline delta between parts; `response.reasoning_summary_part.added` is the only boundary signal
- Inserting a blank line on each part after the first, shared by `openai:` and `chatgpt:`

### [20261223-copilot-sdk.md](20261223-copilot-sdk.md) - Copilot Subscription Usage and Agent SDKs
Investigation of running models on a GitHub Copilot subscription through the official Copilot SDK, and how well that fits llm7shi (not implemented, undecided).

Key topics:
- The Copilot SDK as the documented route: authentication order, AI-credit billing, no documented direct HTTP API for third-party apps
- An agent runtime shared with the Copilot CLI rather than a model API, unlike Sign in with ChatGPT
- How agent SDKs differ from model APIs such as Completions and Responses
- Session-held history against `Client.history`: binding a session, a throwaway session per call, or an opaque handle
- A separate `Agent` type, the minimal agent `llm7shi chat --bash` already is, and when extracting a class would pay off
- VS Code's Language Model API: a real model API, but for extensions only; reachable through an OpenAI-compatible proxy extension, with unclear terms
- Comparison with the Claude Agent SDK and the Antigravity SDK
- How T3 Code drives Copilot, Claude, Antigravity and Codex, and ACP as the common protocol
- What would make it a better fit

### [20261225-ollama-effort.md](20261225-ollama-effort.md) - Ollama Thinking Levels and `reasoning_effort`
Investigation of `ollama-python` and a live Ollama server (`0.40.25`) for string thinking levels on `/api/chat`, and how `ollama:` forwards `reasoning_effort`.

Key topics:
- `ollama-python` `think: Optional[Union[bool, str]]` (`>=0.6.3` for model-defined levels such as `xhigh`/`max`) and `ShowResponse.thinking` (unreleased after `0.6.5`)
- `/api/show` `thinking.values` across models (`qwen4`, `qwen3.8`, `muse-glimmer-1.5`, `gpt-oss`, `qwen3.5`, `gemma4`, `flint`, `glm-ocr`)
- Two `/api/chat` validation paths: legacy templates (strict fixed set, 400 on `"none"`/`"xhigh"`) vs. renderer models (accept any string, silently fall back to default thinking on `"none"` or unknown levels)
- Mapping `reasoning_effort="none"` and `include_thoughts=False` to `think=False` (off wins, matching OpenRouter) while leaving per-model level validation to the server

## Document Naming Convention

Documents follow the format: `YYYYMMDD-topic-name.md`

Where:
- `YYYYMMDD` is the date of creation or primary investigation
- `topic-name` should be 2 words maximum, using hyphens to separate words
- Examples: `ollama-thinking`, `schema-jsx`, `repetition-detection`

This convention ensures:
- Chronological ordering of ideas
- Easy tracking of when concepts were explored
- Clear, concise topic identification
- Consistent filename lengths

## Purpose

These documents serve multiple purposes:
1. **Design History**: Capture the evolution of key features
2. **Future Direction**: Explore potential improvements
3. **Technical Rationale**: Document non-obvious implementation choices
4. **Experimental Ideas**: Test concepts before implementation

## Contributing

When adding new documentation:
- Use the date-based naming convention
- Focus on "why" rather than "how"
- Include code examples for clarity
- Link to related implementations when applicable
