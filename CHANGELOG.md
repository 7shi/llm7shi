# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.36.0] - 2026-12-25

### Added
- **`Client(reasoning_effort=...)`** - Forwards `reasoning_effort` to `generate_with_schema()` and preserves it on `copy()`
- **`llm7shi chat -e/--effort`** - Sets the session's reasoning effort (e.g. `none`, `minimal`, `low`, `medium`, `high`, `xhigh`, `max`; vendor- and model-dependent)
- **`reasoning_effort` on `ollama:`** - Forwarded through Ollama's `think` parameter (requires `ollama>=0.6.3`), with `"none"` and `include_thoughts=False` mapped to `False`

## [0.35.3] - 2026-12-23

### Fixed
- **`reasoning_effort` ignored for `openrouter:`** - Now sent as `reasoning.effort`, taking precedence over an effort in `extra_body`; with `include_thoughts=False` or `reasoning_effort="none"`, reasoning is disabled and no effort is sent
- **`reasoning_effort` ignored for `groq:`, `grok:`, `cerebras:` and `sarashina:`** - Now forwarded to the API; a model that does not support it, or the given value, may answer with a 400 error where the setting was silently dropped before

## [0.35.2] - 2026-12-19

### Fixed
- **`chatgpt:` in long-running processes** - The keyring is read once per process, so requests no longer fail with `CredentialStoreError` when the keyring becomes unreachable mid-run

## [0.35.1] - 2026-12-09

### Fixed
- **`llm7shi models openai`/`llama.cpp`/`strata` with a compatible server** - No longer fails with `Invalid timeout` on newer `openai` releases, which run on `httpx2`

## [0.35.0] - 2026-12-09

### Added
- **`LLAMA_CPP_API_KEY` and `STRATA_API_KEY`** - When set, `llama.cpp:` and `strata:` requests (and `llm7shi models llama.cpp`/`strata`) send the key, for servers started with an API key; unset, they stay keyless as before
- **`llm7shi models llama.cpp` and `llm7shi models strata`** - List the models of the server `llama.cpp:` or `strata:` requests reach (`LLAMA_CPP_HOST`/`STRATA_HOST`, then `OPENAI_BASE_URL`, else the default endpoint), with the context length, input types, parameter count, quantization, load status and name the server reports
- **Endpoint argument for `llm7shi models openai`, `llama.cpp` and `strata`** - `BASE_URL[|API_KEY_ENV]`, as a model name takes it after `@`, lists another compatible server's models

### Changed
- **`llm7shi models openai` output** - Adds an `EXPIRED` column with each model's shutdown date
- **`llm7shi models openrouter` output** - The `EXPIRE` column is renamed `EXPIRED` and shows dates as `YYYY/MM/DD`, like `CREATED` in the other tables, instead of `YYMMDD`
- **`llm7shi models openai` with `OPENAI_BASE_URL`** - Lists that compatible server's models, as `openai:` requests would reach it, instead of api.openai.com's; `OPENAI_API_KEY` is still never sent to it, and the list is not cached

## [0.34.0] - 2026-12-04

### Added
- **`llm7shi chat --image`** - Attaches images (repeatable) to the first message, as `/image` does in a session; mainly for `-p`

### Fixed
- **`llm7shi chat -p --bash` error message** - Now says to add `--yolo` rather than use it instead of `--bash`, since `--bash --yolo` works too

## [0.33.0] - 2026-12-03

### Added
- **`AnswerStream`** - Output stream (from `llm7shi.terminal`, formerly internal to `llm7shi translate`) that keeps the thinking section, tool call lines, stop warnings, retry messages and countdowns on stderr, so a CLI's redirected stdout holds only the answer
- **`llm7shi models openai`** - Lists the models your `OPENAI_API_KEY` can use, fine-tuned ones included, sorted by ID with their creation date
- **`llm7shi models google`** - Lists the models your `GEMINI_API_KEY` can use, sorted by ID with their token limits, whether `google:` can call them, and display name
- **`llm7shi chat -p/--prompt`** - Sends one message and exits without starting an interactive session; exits with code 1 if the request fails
- **`llm7shi chat --yolo`** - Like `--bash`, but runs every command without asking; the only way to give `-p` the bash tool, since `-p --bash` cannot ask and is rejected
- **`print_today_totals(file=...)`** - Optional output stream, e.g. `sys.stderr` to keep a CLI's stdout for its own output

### Changed
- **`llm7shi chat` output** - The model line, per-turn stats, usage lines (including today's totals), the thinking section, tool calls (including `--bash`'s command output), stop warnings and retry messages go to stderr, and responses are not colored when stdout is redirected, so the response can be saved or piped as plain text
- **Token limits in `llm7shi models` tables** - Sizes such as 65536 and 131072 are shown as `64K` and `128K` instead of `66K` and `131K`

## [0.32.0] - 2026-12-03

### Added
- **Model list cache** - `llm7shi models` reuses the list fetched within the last hour (stored in `~/.cache/llm7shi/`, shown on the first line with the fetch time); `--refresh` fetches it again, and `llm7shi chatgpt login`/`logout` clear the ChatGPT list

### Changed
- **`llm7shi models openrouter` output** - Narrower table: reasoning, tools and JSON support are merged into a three-letter `RTJ` column, `EXPIRE` shows dates as `YYMMDD`, and the ID moves to the last column so only unusually long IDs wrap
- **`llm7shi models chatgpt` output** - Shows a header and lists the name before the ID, matching the OpenRouter table

### Fixed
- **Piping `llm7shi` output into `head` and similar** - Stops quietly when the reader closes early instead of printing a `BrokenPipeError` message

## [0.31.0] - 2026-11-30

### Added
- **`strata:` vendor prefix** - Works like `llama.cpp:` but requires a model name; connects to `STRATA_HOST` (`host` or `host:port`, port 47832 by default) if set, then `OPENAI_BASE_URL`, else `http://127.0.0.1:47831/v1`
- **`LLAMA_CPP_HOST`** - Points `llama.cpp:` at a server (`host` or `host:port`, port 9931 by default), taking precedence over `OPENAI_BASE_URL`

### Changed
- **`llama.cpp:` default endpoint** - Now `http://localhost:9931/v1` instead of `http://localhost:8080/v1`, following llama-server's default port change in llama.cpp v0.7.0; for an older server, set `LLAMA_CPP_HOST=localhost:8080`

## [0.30.1] - 2026-11-28

### Fixed
- **OpenAI reasoning summary** - `chatgpt:` thinking, whose summary sections are headings only, now lists the headings on consecutive lines instead of separating each with a blank line

## [0.30.0] - 2026-11-28

### Changed
- **ChatGPT dependencies** - `keyring` and `pyjwt[crypto]` are now regular dependencies, so `chatgpt:` works without installing the `chatgpt` extra, which has been removed

## [0.29.2] - 2026-11-27

### Changed
- **Chat default model** - `llm7shi chat` with a bare vendor prefix (e.g. `chatgpt:`) now shows the default model it picked on the `model:` line, and records that name in usage

### Fixed
- **OpenAI reasoning summary** - The thinking of `openai:` and `chatgpt:` reasoning models is now shown with a blank line between summary sections, instead of all headings running together on one line

## [0.29.1] - 2026-11-27

### Added
- **`usage show -w/--week`** - Like `-a`, but only the last 7 days (UTC, including today), with the grand total covering just that week; combines with `-m`

## [0.29.0] - 2026-11-26

### Added
- **ChatGPT plan (`chatgpt:`)** - Plus and Pro users can run models on their ChatGPT plan without an API key: `llm7shi chatgpt login` signs in through the browser (`--url` to paste the redirected URL over SSH), `llm7shi models chatgpt` lists the available models, and `logout`/`status` manage the session. Tokens are refreshed automatically and stored encrypted with a key in the OS keyring, never in plain text. Install the `chatgpt` extra

### Fixed
- **Windows** - `import llm7shi` no longer fails on Windows; file locking for `usage.jsonl` (and the ChatGPT credentials) uses the Windows API there

## [0.28.1] - 2026-11-16

### Fixed
- **Ollama repetition abort** - When a newer Ollama server stops a repeating stream itself ("token repeat limit reached"), the text so far is now returned as a repetition stop instead of raising an error; `llm7shi ocr` writes and lists such a page instead of ending the run
- **Client retry warning** - The warning after the last attempt no longer says "regenerating", since nothing is regenerated

## [0.28.0] - 2026-11-16

### Added
- **`llm7shi ocr`** - Reads page images with GLM-OCR on Ollama (or another model with `-m`/`-p`), writing a text file per image and skipping those already written; pages that run away are stopped, written and listed, and `--check` lists the written files that show a runaway

## [0.27.0] - 2026-11-07

### Added
- **`markdown` option in `generate_with_schema()` and `Client`** - `markdown=False` streams the text as it arrives, without terminal formatting, for pipes and files
- **`extra_body` in `generate_with_schema()` and `Client`** - Adds server-specific fields to requests for OpenAI-compatible vendors, e.g. chat-template variables or sampling parameters on llama.cpp; rejected for `google:` and `ollama:`
- **`Client.plamo3translate()`** - Sets up a client for PLaMo 3 Translate on llama.cpp (`--jinja`) or vLLM, with target language, source language, context, glossary and plain/polite style; earlier calls are sent as translation history
- **`llm7shi translate`** - Translates text, files or stdin (`-f -`) with PLaMo 3 Translate paragraph by paragraph, keeping code blocks; the source language is detected and the target defaults to Japanese, with a tab-separated glossary file and plain text output when redirected

### Changed
- **Stop warnings** - Repetition and max-length warnings go to the output stream's `error()` hook when it has one, like retry messages (`ConsoleStream` prints the interrupted line first)

## [0.26.3] - 2026-11-02

### Fixed
- **Input tokens/s in `llm7shi chat`** - Cached input tokens are no longer counted, so a cache hit no longer inflates the rate

## [0.26.2] - 2026-11-02

### Added
- **`/copy` in `llm7shi chat`** - Copies the last response to the clipboard with `wl-copy` (Wayland)

### Changed
- **`/clear` in `llm7shi chat`** - Also discards the images waiting to be sent
- **`/image <path>` in `llm7shi chat`** - Attaching the same file twice is now an error

## [0.26.1] - 2026-10-22

### Added
- **`/h`, `/?`, `/quit` and `/q` in `llm7shi chat`** - Shortcuts for `/help` and `/exit`

### Fixed
- **`/image` in `llm7shi chat`** - No longer prints "unknown command" after handling the command

## [0.26.0] - 2026-10-22

### Added
- **Tool calling** - `Client(tools=[...])` takes callables, Pydantic models or dicts as tool definitions; the model's calls come back in `resp.tool_calls`, `client.add_tool_result(call, result)` answers them, and `client()` without a prompt sends the results back. Your code runs the tools. Works with Gemini, OpenAI (Responses API and Chat Completions), OpenAI-compatible providers and Ollama, keeps the state reasoning models need between rounds, and `to_xml()`/`load_xml()` resume a loop mid-way. `generate_with_schema()` takes `tools=` as well. A schema is not sent together with tools: `Client` leaves the tools out of a schema call, and `generate_with_schema()` rejects the combination
- **`--bash` for `llm7shi chat` (experimental)** - Lets the model run bash commands in the current directory, each only after you confirm it; a declined command can carry a reason back to the model

## [0.25.0] - 2026-10-18

### Added
- **`--completions` for `llm7shi chat`** - Forces Chat Completions instead of the Responses API for real OpenAI, like the examples' flag
- **`sarashina:` model prefix** - SB Intuitions' Sarashina API (`SARASHINA_API_KEY`, default model `sarashina3-mini`), with token usage reported as for other providers

### Changed
- **Missing API key fails before sending** - When the environment variable named by `|api_key_env` or a pre-configured provider (`OPENROUTER_API_KEY`, `GROQ_API_KEY`, ...) is unset or empty, a `ValueError` is raised instead of sending a placeholder key
- **Breaking: `--completion` renamed to `--completions`** - Matches the Chat Completions API name; `llm7shi.openai.USE_COMPLETION` is now `USE_COMPLETIONS` and `parse_model_args()` returns `args.completions`
- **`llm7shi models openrouter --free`** - Also includes zero-priced text-output models (`IN$/M` and `OUT$/M` both 0) that lack the `:free` ID suffix, and warns about `:free` models with a nonzero price

## [0.24.0] - 2026-10-12

### Added
- **Image input** - Attach images (file paths or bytes) with `client(prompt, images=[...])`, or via an `images` key on user messages in `generate_with_schema()`; works with Gemini, OpenAI, OpenAI-compatible providers and Ollama. Images stay in the history for follow-up questions, and `to_xml()` saves them as file references
- **`/image <path>` in `llm7shi chat`** - Attaches an image to the next message; `/image` lists and `/image clear` discards the waiting images

### Fixed
- **`include_thoughts=False` with `--completion` on real OpenAI** - No longer fails with "Unknown parameter: 'chat_template_kwargs'"; thinking is stopped with `reasoning_effort="none"` as on the Responses API

## [0.23.0] - 2026-10-07

### Added
- **`llm7shi chat <model>` command** - Interactive chat showing usage and tokens/s after each reply, with `/think [on|off]`, `/clear`, `/help` and `/exit`; usage is recorded like other OpenAI runs (`--save-usage` for any model)
- **`llm7shi models openrouter` command** - Lists OpenRouter models with limits, prices and capabilities; `--free` shows only free models
- **Stream timestamps on `Response`** - `start_time`, `thoughts_start_time`, `text_start_time` and `end_time` for measuring latency and tokens/s

### Changed
- **CLI code moved to `llm7shi.cli`** - Point console scripts at `llm7shi.cli.usage:main`; `llm7shi.usage:main` still works

### Fixed
- **`include_thoughts=False` on OpenAI and Gemini** - Now actually stops (or, on Gemini 3, reduces) the thinking instead of only hiding it; an explicit `reasoning_effort`/`thinking_budget` still takes precedence
- **`Usage.output_tokens` on some OpenRouter models** - Now includes reasoning tokens even when the provider reports them separately
- **Default `openrouter:` model** - Changed to `google/gemma-4-31b-it:free`, since the previous one is no longer offered

## [0.22.1] - 2026-10-06

### Fixed
- **`Usage.output_tokens` for Gemini** - Now includes thinking tokens, matching OpenAI and Ollama, so `output_tokens` means the same across providers

## [0.22.0] - 2026-09-24

### Added
- **`Client.usages`** - Every call's token usage is collected on the client, including responses regenerated by the quality retry, so `sum(client.usages)` gives what a run actually consumed. `show_usage=True` prints each call's usage as it arrives
- **`llm7shi` command** - The command-line entry point is now installed as a console script, so `llm7shi usage show` / `llm7shi usage merge` and `llm7shi md <file>` work directly (`uv run llm7shi ...` inside a project); `llm7shi --version` prints the installed version

## [0.21.2] - 2026-09-24

### Changed
- **`parse_model_args()` moved to `llm7shi.utils`** - The shared `-m`/`--model` and `--completion` CLI helper is now part of the library instead of `examples/args.py`, so your own scripts can use it too
- **`usage show` / `print_today_totals()` header shows the file path** - The header is now `# {date} | {path}` (home shown as `~`), and `usage show -a` prints `# {path}` once at the top, so you can see which `usage.jsonl` the totals came from
- **`find_usage_file()` no longer creates directories** - Just looking up or reading usage leaves nothing behind; `append_usage()` now creates the parent directory when it first writes

## [0.21.1] - 2026-09-23

### Added
- **`print_today_totals(models=[...])`** - Optional list of model names to restrict the printed totals to, so a CLI can show only the models it actually uses instead of every model recorded in the shared account-level `usage.jsonl`
- **`usage show -m/--model MODEL`** - Restricts `show` (with or without `-a`) to the given model; repeat it (`-m foo -m bar`) for several

## [0.21.0] - 2026-09-21

### Added
- **`Client(add_json_descriptions=True)`** - Automatically appends the schema's field descriptions to the prompt on every call that passes `schema`, so providers that ignore schema `description` fields (notably Ollama) still see them. Off by default; replaces calling `create_json_descriptions_prompt()` by hand at each call site
- **`llm7shi.usage.print_today_totals(path=None, date=None)`** - Reads and prints a date's per-model usage totals (the same lookup-and-display logic behind `usage show`'s default output), so downstream CLIs that append usage after each call can show today's running total with one call instead of reimplementing it; both arguments default to `find_usage_file()`/`today()`

### Changed
- **`llm7shi.usage.find_usage_file()` now returns one account-level path by default** - `$XDG_STATE_HOME/llm7shi/usage.jsonl` (falling back to `~/.local/state/llm7shi/usage.jsonl`), creating the directory if needed, instead of searching upward from the current directory for a project-local `usage.jsonl`. Token quota is tracked per account, not per project, so a single shared file now reflects actual usage. The default no longer raises `FileNotFoundError`; pass `search_upward=True` to restore the previous per-project search-and-raise behavior

## [0.20.1] - 2026-09-19

### Fixed
- **`reasoning_effort`/`include_thoughts` ignored for llama.cpp and other OpenAI-compatible servers** - These were already accepted for `llama.cpp:` and `openai:` models but only applied to real OpenAI's Responses API; the Chat Completions path (llama.cpp, vLLM, ...) now forwards `reasoning_effort` as-is and sends `chat_template_kwargs.enable_thinking=False` when `include_thoughts=False`

## [0.20.0] - 2026-09-19

### Added
- **`llama.cpp:` vendor prefix** - Defaults to `http://localhost:8080/v1`, llama.cpp's standard local port, unless `OPENAI_BASE_URL` is already set

### Fixed
- **Requests to custom OpenAI-compatible endpoints failing with "Missing credentials"** - Newer versions of the `openai` package reject an empty API key outright, even for servers that don't require one
- **Thinking not shown for llama.cpp and vLLM** - These servers stream reasoning via a different field than OpenRouter's, which was going unread
- **`OPENAI_BASE_URL` alone picking the wrong transport** - Setting only the environment variable (without the `model@base_url` syntax) now correctly talks to OpenAI-compatible endpoints instead of assuming real OpenAI

## [0.19.1] - 2026-09-18

### Changed
- **`llm7shi.usage` CLI now standalone** - `usage.py` gained its own `main()` (the `show [-a]`/`merge` CLI, previously defined in `__main__.py`), so a downstream project can point a console script directly at it (e.g. `usage = "llm7shi.usage:main"`) without a wrapper to strip a leading `"usage"` token from `argv`. `uv run -m llm7shi usage ...` now just forwards to it

## [0.19.0] - 2026-09-18

### Added
- **`usage.jsonl` persistence for `Usage`** - `llm7shi.usage` gained `append_usage()`, `parse_usage_file()`, and `merge_usage()` to record, aggregate, and consolidate token usage across processes, plus `find_usage_file()` to locate `usage.jsonl` by searching upward from the current directory. A new `uv run -m llm7shi usage show [-a]` / `usage merge` CLI summarizes or consolidates the recorded usage

## [0.18.1] - 2026-09-17

### Changed
- **`Usage` supports `sum()` and `+=`** - `Usage()` now defaults to an empty (zero) value, and `Usage` implements `__radd__` so `sum(usages)` works without an explicit start value

## [0.18.0] - 2026-09-15

### Added
- **`Response.usage`** - Token-usage info as a `Usage` object, or `None` if the provider returned none. `usage.raw` keeps the provider's own dict untouched (field names vary by provider); `input_tokens`/`output_tokens`/`reasoning_tokens`/`cached_tokens`/`total_tokens` normalize across providers (`None` where unreported), and two `Usage` objects can be summed with `+` to total a batch

### Changed
- **Default model updates** - Refreshed the stale example model names: `gemini.py`'s `models` list (used only to derive `DEFAULT_MODEL`), `ollama.py`'s `DEFAULT_MODEL` (now `qwen3.5:4b`), and `openai.py`'s `DEFAULT_MODEL` (now `gpt-5.6-luna`). Note: the `DEFAULT_MODEL` mechanism itself is deprecated and kept only for backward compatibility; callers should pass `model` explicitly instead of relying on it

## [0.17.0] - 2026-09-12

### Added
- **`dual` option for progress bars** - `StatusLine.progress(..., dual=True)` shows both elapsed clocks: the process clock takes the spot beside the label and the run clock trails the bar, both reading the monotonic clock. When no `started_at` is given, the run counts from context creation; a handed-down start time must then be a monotonic reading

### Changed
- **`ElapsedColumn` monotonic clock option** - `ElapsedColumn(started_at, monotonic=True)` measures against the monotonic clock instead of wall-clock time, so a subclass no longer needs to override `elapsed()` to keep a different clock; `ProcessElapsedColumn` now just passes the flag

## [0.16.3] - 2026-09-07

### Fixed
- **Crash on quota-exhaustion 429 from Gemini** - A 429 whose body carries no `details` (as quota exhaustion returns) is retried with the default delay instead of raising `KeyError: 'details'` from the retry handler

## [0.16.2] - 2026-09-05

### Added
- **`keep_history` option for `Client`** - `Client(..., keep_history=False)` stops calls from recording their turns, so one client can serve a batch of independent items without each request carrying every earlier one. Any history already set is still sent, so a system prompt applies to every call. Defaults to `True`, leaving multi-turn use unchanged

## [0.16.1] - 2026-09-04

### Fixed
- **Formatting leak from thinking into answer** - Bold/italic/inline-code and code-block background left open at the end of the thinking section (e.g. an unclosed `**`) no longer bleed into the answer section

## [0.16.0] - 2026-09-03

### Added
- **`-m`/`--model` CLI option for examples** - Most examples now take a `-m`/`--model` option to override the default `"ollama:"`, plus `--completion` to force Chat Completions over the Responses API for real OpenAI, via a shared `parse_model_args()` helper in the new `examples/args.py`
- **Reasoning summaries for OpenAI models** - Every `openai:` call against real OpenAI (no custom `base_url`) now streams via the Responses API instead of Chat Completions, so a reasoning model's summary is captured in `Response.thoughts`; legacy gpt-3/gpt-4 models use the same new transport but never get a `reasoning` param (they'd reject it), so their behavior is otherwise unchanged. New `reasoning_effort` parameter tunes how much a reasoning model thinks (`none`/`minimal`/`low`/`medium`/`high`/`xhigh`/`max`, default `medium`); `include_thoughts=False` skips requesting a summary. OpenAI-compatible endpoints reached via `base_url` (llama.cpp, LocalAI, OpenRouter, Groq, ...) keep using Chat Completions, unaffected. Set `llm7shi.openai.USE_COMPLETION = True` to force Chat Completions everywhere

## [0.15.1] - 2026-08-31

### Changed
- **`Client.__call__` accepts multiple prompt messages** - `prompt` can now be a single string or a list of strings, each sent as its own user-role message in the same turn (e.g. `client(["Essay:\n" + essay, question])`), instead of requiring the caller to push earlier turns onto `history` beforehand
- **essay example rewritten on `Client`** - `examples/essay.py` now builds its evaluation schema dynamically as a Pydantic model and folds the criteria descriptions into the prompt via `create_json_descriptions_prompt()`, matching `statusline.py`'s use of `Client`, and reads the parsed evaluation from `result.data` instead of re-parsing the text

### Added
- **statusline example** - `examples/statusline.py` demonstrates a progress bar over a batch of independent questions, streaming each answer to the terminal without subclassing

## [0.15.0] - 2026-08-31

### Added
- **Customizable progress bar** - The bar's columns can be adapted by subclassing (`ProgressContext.columns()`, `StatusLine.progress_context_class`); `StatusLine(console=...)` takes a Rich `Console` and `StatusLine.progress(started_at=...)` shows elapsed time for a run spanning several processes

### Fixed
- **Progress display glitches** - Rich markup is no longer parsed in streamed model output (a `[...]` in the text used to vanish or raise `MarkupError`), retry countdowns now render as a bar of their own when none is active, and leaving a nested bar no longer deregisters the enclosing one

### Changed
- **Public column classes** - `_MofNColumn`, `_ProcessElapsedColumn` and `_ProgressContext` are renamed without the leading underscore, breaking code that imported the private names

## [0.14.5] - 2026-08-28

### Added
- **Retry-After support for OpenAI-compatible errors** - Rate limit (429) and server error retries now honor the provider's requested wait time from the `Retry-After` response header, falling back to OpenRouter's `error.metadata.headers.Retry-After` field when the header itself isn't present

## [0.14.4] - 2026-08-27

### Fixed
- **OpenAI retryable error detection** - Retry-on-error check now uses `openai.APIStatusError` instead of `openai.APIError`; the base `APIError` class (e.g. connection/timeout errors) has no `status_code` attribute, causing an `AttributeError` when a non-HTTP error occurred

## [0.14.3] - 2026-08-25

### Fixed
- **Automatic function calling warning** - Gemini configs now explicitly disable automatic function calling, suppressing the `google-genai` library's "Direct use of automatic function calling (AFC) ... is not recommended" warning

## [0.14.2] - 2026-08-24

### Changed
- **Safety margin in retry countdown** - `ConsoleStream.wait_retry` and `StatusLineConsoleStream.wait_retry` now sleep for 1 second on 0s as well to provide a 1-second safety margin before retrying

## [0.14.1] - 2026-07-03

### Added
- **Overridable retry judgment in `Client`** - New `should_retry(resp, schema)` method factors out the quality-retry decision so subclasses can customize it; when a `schema` is passed to `Client.__call__`, it validates the response as JSON against the schema instead of the plain-text quality checks
- **`Response.data` field** - Holds the parsed JSON (or validated Pydantic instance) when `Client.__call__` is given a schema

## [0.14.0] - 2026-07-03

### Added
- **statusline module** (optional `statusline` extra) - Rich-based `StatusLine`/`StatusLineConsoleStream` for progress bars that coexist with streamed model output, promoted from dante-corpus

### Fixed
- **Retry count in retry message** - The default retry message now counts retries (`Retrying (1/4)...` through `(4/4)...`) instead of attempts, so the counter can actually reach its maximum; previously it counted failed attempts out of `DEFAULT_MAX_ATTEMPTS`, which never reached that number since the final attempt is not followed by a retry

## [0.13.1] - 2026-07-03

### Changed
- **Attempt count in retry message** - The default retry message now reads `Retrying (1/5)...` etc., showing the failed attempt number out of `DEFAULT_MAX_ATTEMPTS`

## [0.13.0] - 2026-06-27

### Added
- **Stateful Client** - New `Client` class managing conversational history, system prompt updates, quality retries, and XML persistence (`to_xml`/`load_xml`)
- **XML Serialization** - New `xml.py` utilities for serializing/deserializing chat logs to XML with CDATA escaping
- **StreamGenerator base class** - Unified streaming, monitoring, and retry logic across all providers (Gemini, OpenAI, Ollama) via a shared `stream.py` base class; extends rate-limit and connection error retries with countdown display to OpenAI
- **ConsoleStream** - Line-buffered terminal stream utility in `llm7shi.terminal` for coordinating retries and error logs with progress bars via subclassing
- **Dynamic countdown alignment** - Countdown digits aligned right with dynamic width for clean display as values decrease

## [0.12.0] - 2026-06-17

### Fixed
- **Terminal formatting after interrupted streaming** - When an exception or interrupt breaks off generation mid-stream, terminal formatting (bold/color/code-block background) is now reset and the line is properly terminated, so the terminal is no longer left in a colored state and the following traceback stays readable

## [0.11.9] - 2026-06-12

### Fixed
- **Gemini import without API key** - `import llm7shi` no longer fails when `GEMINI_API_KEY` is not set; the Gemini client is now initialized lazily on first use, matching the behavior of the OpenAI and Ollama providers

## [0.11.8] - 2026-06-07

### Fixed
- **Gemini thinking leak with `include_thoughts=False`** - Thought parts are now always identified by `part.thought`; previously, with `include_thoughts=False`, models that keep emitting thoughts (e.g. Gemma) had their reasoning leak into the answer body. It is now discarded instead

## [0.11.7] - 2026-06-07

### Fixed
- **OpenRouter reasoning with `include_thoughts=True`** - The compat layer now sends `reasoning.enabled` explicitly for both states, so models that do not emit reasoning by default (e.g. `google/gemma`) now return their thinking process when requested

## [0.11.6] - 2026-06-06

### Added
- **Italic formatting** - Terminal output now renders `*italic*` text in yellow (`ITALIC_ON = Fore.YELLOW`); a `* `/`  * ` list marker stays literal, and `*italic*` composes inside `**bold**`

### Changed
- **Leading blank-line trimming** - Streaming display now drops leading blank lines at the start of the thinking and answer sections (symmetric with existing trailing-newline trimming); the returned `thoughts`/`text` remain verbatim

## [0.11.5] - 2026-06-05

### Added
- **Nested inline formatting** - Inline `` `code` `` inside `**bold**` now restores the bold color once the code closes, using a general stack so future inline elements compose the same way; markup inside inline code is left literal

### Changed
- **Markdown newline handling** - A single (soft) newline now keeps inline formatting active across the line; bold/inline code are reset only at a blank line (whitespace-only counts) or end of text, instead of at every newline

## [0.11.4] - 2026-06-04

### Fixed
- **Indented code-fence closing** - A closing ` ``` ` with leading whitespace no longer gets a gray background; the indent is buffered alongside the held newline and emitted after `BLOCK_OFF`

## [0.11.3] - 2026-06-04

### Added
- **Inline code and code-fence formatting** - Terminal output now renders inline `` `code` `` in bright blue and fenced ` ``` ` code blocks with the inner lines on a gray background, distinguishing them from `**bold**`; customize via `CODE_ON`/`CODE_OFF`/`BLOCK_ON`/`BLOCK_OFF`
- **Command-line entry point** - `uv run -m llm7shi md <file>` renders a Markdown file to the terminal for checking formatting

## [0.11.2] - 2026-06-04

### Fixed
- **OpenRouter reasoning disable** - `include_thoughts=False` now sets `reasoning.enabled=False` to fully skip the thinking process; `exclude: True` only hides reasoning tokens from the response while the model still thinks

### Added
- **OpenRouter example** - New `examples/openrouter.py` demonstrating `include_thoughts=True/False` with a free tier model

## [0.11.1] - 2026-06-04

### Fixed
- ~~**OpenRouter reasoning disable** - `include_thoughts=False` now sets `reasoning.max_tokens=0` to fully skip the thinking process; previously used `exclude: True` which hid the output but still consumed reasoning tokens~~ (incorrect: use `enabled=False` instead)

## [0.11.0] - 2026-06-04

### Added
- **OpenRouter reasoning support** - Reasoning output is now displayed and captured (`Response.thoughts`) for OpenAI-compatible providers; ~~`include_thoughts=False` suppresses it for `openrouter:` models~~ (incorrect: used `exclude: True` which only hid output)

### Changed
- **Unified stream processing** - Thinking/answer display, streaming, and monitoring are now shared across all providers via `StreamProcessor`, ensuring exactly one blank line between the thinking and answer sections regardless of provider
- **Bold text color** - Terminal bold formatting now renders in bright red (`Style.BRIGHT + Fore.RED`) for improved visibility on both dark and light backgrounds; customize via `BOLD_ON`/`BOLD_OFF` variables

## [0.10.2] - 2026-05-01

### Fixed
- **Repetition detection in thinking content** - Repetition checks now apply to thinking/reasoning output in all providers (Gemini, OpenAI, Ollama)

## [0.10.1] - 2026-01-14

### Added
- **Cerebras support** - Added `cerebras` vendor prefix for OpenAI-compatible API access

## [0.10.0] - 2026-01-12

### Added
- **OpenAI-compatible vendor prefixes** - Added support for `openrouter`, `groq`, and `grok` prefixes
- **Secure API key management** for custom OpenAI endpoints

### Changed
- **Default model updates** - Examples now use Ollama by default

### Fixed
- **Config mutation bug** - Prevented `config_text` mutation by ensuring fresh instances are generated

## [0.9.0] - 2026-01-10

### Added
- **Multi-format message support** - Accept both `List[str]` and OpenAI-compatible `List[Dict[str, str]]` message formats

### Fixed
- **Temperature parameter passing** in Ollama API

## [0.8.0] - 2026-01-02

### Changed
- **Ollama thinking with structured output** can now be used concurrently - removed restriction after Ollama API improvements resolved JSON formatting issues

## [0.7.1] - 2025-12-07

### Changed
- **Optimized quasi-repetition detection** with efficient backward searching using `rfind()`

## [0.7.0] - 2025-12-07

### Added
- **Quasi-repetition detection** for patterns with gaps - detects "foo1foo2foo3..." where counters change, using gap constraint (gap_length < pattern_length)

## [0.6.1] - 2025-12-07

### Changed
- **Adjusted repetition detection threshold** to coordinate with weighted whitespace detection - reduced false positives while maintaining effective detection (base increased from 100 to 340)

## [0.6.0] - 2025-12-06

### Changed
- **Improved whitespace detection** with weighted calculation - newlines: 8×, tabs: 4×, spaces: 1× (threshold: 512 weighted units = 512 spaces or 128 tabs or 64 newlines)

### Fixed
- **Ollama stream interruption** with explicit connection cleanup
- **Rate limit retry** variable reference in delay extraction

## [0.5.0] - 2025-10-23

### Added
- **Custom endpoint support** for OpenAI-compatible APIs
- **gpt-oss template filter** for llama.cpp structured output parsing
- **Adaptive threshold calculation** for repetition detection

### Changed
- **Improved essay evaluation** with reasoning-first schema approach

## [0.4.0] - 2025-07-03

### Added
- **Ollama integration** with full multi-provider support through compat module
- **Schema description prompts** via `create_json_descriptions_prompt()` utility

### Changed
- **Three-provider compatibility** - Gemini, OpenAI, and Ollama with unified interface
- **Improved examples** demonstrating consistent behavior across all providers

## [0.3.0] - 2025-06-30

### Added
- New `monitor.py` module centralizing stream monitoring logic
- **StreamMonitor class** for unified output quality control

### Changed
- **Eliminated code duplication** between Gemini and OpenAI implementations
- **Optimized detection frequency** - every 512 characters for repetition, 128 for whitespace

## [0.2.3] - 2025-06-29

### Changed
- **Improved repetition detection** for English text with new threshold (200) and formula
- Better handling of longer repetitive patterns with linear interpolation
- Added early termination optimization for short text inputs

## [0.2.2] - 2025-06-28

### Added
- **Repetition detection** to prevent LLM output loops
- `check_repetition` parameter in generation functions (default: True)

### Changed
- Improved OpenAI streaming with `MarkdownStreamConverter` for consistent formatting

## [0.2.1] - 2025-06-27

### Added
- **Length limitation** via `max_length` parameter in generation functions
- Early termination during streaming when output reaches specified length

## [0.2.0] - 2025-06-26

### Added
- **Multi-provider compatibility** through new `compat` module
- **OpenAI integration** with unified interface via `generate_with_schema()`

### Changed
- Refactored Response class from gemini.py to response.py for better modularity

## [0.1.0] - 2025-06-21

### Added
- Initial release with Gemini API wrapper
- Response dataclass with comprehensive generation results
- Automatic retry logic and error handling
- Streaming support and schema-based generation
- Pydantic model integration
- Terminal formatting utilities
- Thinking process visualization
- File upload/delete operations
