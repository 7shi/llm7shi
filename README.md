# llm7shi

A simplified Python library for interacting with large language models. Supports Google's Gemini AI, OpenAI, and local Ollama models.

## Why llm7shi?

This library emerged from a common developer problem: reusing Gemini API code across multiple projects led to "secret sauce" code that became increasingly complex with error handling, retry logic, and other production necessities. Rather than continuing to copy-paste and modify the same code, we extracted it into a standalone library.

The name is admittedly a personal project identifier. If you find the name off-putting, please feel free to fork this project under a different name - it's released under CC0, so you have complete freedom to do so.

## Design Philosophy

llm7shi is intentionally a **thin wrapper** around LLM APIs - it doesn't attempt to abstract away the underlying APIs or create a complex universal interface. However, it does provide unified API access for specific workflows where they add clear value, which are isolated in the optional `compat` module. The core library focuses on:

- **Preserving provider capabilities**: Access provider-specific features like thinking process visualization
- **Solving real-world problems**: Built-in retry logic, error handling, and streaming support
- **Minimal learning curve**: If you know the underlying APIs, you know llm7shi
- **Production-ready**: Handle the tedious but essential aspects like rate limiting and error recovery

## Features

- **Minimal Wrapper**: Thin layer over LLM APIs without complex abstraction
- **Multi-Provider Support**: Works with Gemini, OpenAI, Ollama, and OpenAI-compatible providers (OpenRouter, Groq, X.AI, Cerebras, llama.cpp, LocalAI, etc.) through separate modules and unified `compat` interface
- **ChatGPT Plan Usage**: `chatgpt:<model>` runs on your ChatGPT Plus/Pro plan after `llm7shi chatgpt login`, with tokens encrypted under a key in the OS keyring
- **Secure Custom Endpoint Support**: Flexible API key management with `model@base_url|api_key_env` syntax prevents accidental key leakage to local servers
- **Production-Ready Error Handling**: Built-in retry logic for API errors (429, 500, 502, 503) respecting API-suggested retry delays
- **Streaming Output**: Both text and schema-based generation support real-time streaming
- **Thinking Process Visualization**: Leverage thinking capabilities in Gemini 2.5, Ollama models, OpenAI reasoning models (o1/o3/o4/gpt-5 family, via the Responses API), and reasoning-capable custom endpoints
- **Image Input**: Attach images to prompts with the same code for every provider
- **Tool Calling**: Pass tool definitions, get the model's calls back, and send the results with the history; your code runs the tools, so the loop stays yours
- **Schema-based Generation**: JSON schema and Pydantic model support for structured outputs
- **Terminal Formatting**: Convert Markdown formatting to colored terminal output
- **Progress Display** (optional `statusline` extra): Rich-based progress bars that coexist with streamed model output
- **Token Usage Tracking**: Provider-agnostic `Usage`, per-client totals, a shared `usage.jsonl` log, and the `llm7shi usage` command
- **Repetition Detection**: Automatic detection and stopping of repetitive output patterns (configurable)
- **Battle-Tested**: Handles the tedious but essential production concerns

## Requirements

- Python >= 3.10
- API keys for desired providers:
  - Gemini API key from Google AI Studio
  - OpenAI API key (optional, for OpenAI models)
  - Local Ollama installation (optional, for local models)
  - ChatGPT Plus/Pro account and an OS keyring (optional, for `chatgpt:` models)

## Installation

### As a library

To use llm7shi as a library in your project:

```bash
uv add https://github.com/7shi/llm7shi.git
```

To also include the `statusline` module (Rich-based progress display, see [llm7shi/statusline.md](llm7shi/statusline.md)), install the `statusline` extra:

```bash
uv add "llm7shi[statusline] @ git+https://github.com/7shi/llm7shi.git"
```

### For development

To download and develop the project:

```bash
git clone https://github.com/7shi/llm7shi.git
cd llm7shi
uv sync
```

## Setup

Set your API key as an environment variable. For Gemini (default provider):

```bash
export GEMINI_API_KEY="your-api-key-here"
```

For other providers, see the table below; for custom endpoints that take an API key, see [llm7shi/README.md](llm7shi/README.md#custom-openai-compatible-endpoints).

### Vendor Prefixes

The `compat` module, `Client` and the CLI pick the provider from the model's prefix (`vendor:model`). A bare `vendor:` uses that vendor's default model.

| Prefix | Provider | Environment variables |
|---|---|---|
| `google:` | Gemini | `GEMINI_API_KEY` |
| `openai:` | OpenAI | `OPENAI_API_KEY`; `OPENAI_BASE_URL` sends requests to a compatible server instead, without the key |
| `chatgpt:` | ChatGPT plan | None (`llm7shi chatgpt login`, see [ChatGPT Plan](#chatgpt-plan)) |
| `openrouter:` | OpenRouter | `OPENROUTER_API_KEY` |
| `grok:` | X.AI | `XAI_API_KEY` |
| `groq:` | Groq | `GROQ_API_KEY` |
| `cerebras:` | Cerebras | `CEREBRAS_API_KEY` |
| `sarashina:` | SB Intuitions Sarashina | `SARASHINA_API_KEY` |
| `ollama:` | Ollama | `OLLAMA_HOST` (read by the `ollama` package) |
| `llama.cpp:` | llama-server | `LLAMA_CPP_HOST` (`host[:port]`, port 9931 if omitted), then `OPENAI_BASE_URL`, else `http://localhost:9931/v1`; `LLAMA_CPP_API_KEY` if the server needs a key |
| `strata:` | Strata (model name required) | `STRATA_HOST` (`host[:port]`, port 47832 if omitted), then `OPENAI_BASE_URL`, else `http://127.0.0.1:47831/v1`; `STRATA_API_KEY` if the server needs a key |

- Without a prefix, names starting with `gemini` go to Gemini and others to OpenAI; an empty model name uses Gemini.
- For the OpenAI-compatible prefixes (all but `google:`, `chatgpt:` and `ollama:`), `model@base_url` (optionally `|API_KEY_ENV`) overrides the endpoint and any variable above.
- `llm7shi models google`, `llm7shi models openai`, `llm7shi models openrouter`, `llm7shi models chatgpt`, `llm7shi models llama.cpp` and `llm7shi models strata` list the model IDs to put after the prefix. `openai`, `llama.cpp` and `strata` ask the server their requests would reach (so `OPENAI_BASE_URL` and the host variables apply), and take the part after `@` as an argument to ask another: `llm7shi models openai 'http://host:8000/v1|MY_API_KEY'`.

### ChatGPT Plan

ChatGPT Plus and Pro users can run `chatgpt:` models on their plan with no API key, using OpenAI's [Sign in with ChatGPT for open-source apps](https://developers.openai.com/siwc/token-sharing-open-source) (a preview feature):

```bash
uv run llm7shi chatgpt login          # opens a browser; --url to paste the redirected URL instead (SSH, VMs)
uv run llm7shi models chatgpt         # list the model slugs your plan offers
uv run llm7shi chat chatgpt:<slug>    # or model="chatgpt:<slug>" in code; "chatgpt:" picks the last listed model
uv run llm7shi chatgpt status         # account, scopes and expiry (never the tokens)
uv run llm7shi chatgpt logout         # revoke the session
```

- Access tokens are refreshed automatically. `temperature` is not supported on this route and is rejected.
- For Plus, the five-hour limit is shared with other apps that use the plan. Check remaining limits at [ChatGPT Settings → Usage](https://chatgpt.com/settings/usage).

#### Where Credentials Are Stored

| Location | Content |
|---|---|
| `~/.config/llm7shi/chatgpt.json` (or `$XDG_CONFIG_HOME/llm7shi/`; `C:\Users\<user>\.config\llm7shi\` on Windows) | In plain text: the host ID, the client ID issued to this installation, and the issuer. Encrypted: your account (subject, email) and the tokens |
| OS keyring, service `llm7shi-chatgpt`, user `secrets-key` | The key that decrypts the file (Secret Service on Linux/WSL, Keychain on macOS, Credential Manager on Windows) |
| `chatgpt.lock` next to `chatgpt.json` | Empty; serializes token refreshes across processes |

- Tokens and account details are never stored in plain text. Without a secure keyring, login fails instead of falling back to a plain file.
- The file only works with the key on the machine where you signed in. Copying `chatgpt.json` to another machine does not move the session: run `llm7shi chatgpt login` there.
- `logout` revokes the session and deletes the tokens, but keeps the registration so the next login reuses it. To remove everything, sign out, then delete the files and the keyring entry:

  ```bash
  uv run llm7shi chatgpt logout
  rm ~/.config/llm7shi/chatgpt.json ~/.config/llm7shi/chatgpt.lock
  uv run python -m keyring del llm7shi-chatgpt secrets-key
  ```

See [docs/20261126-chatgpt-plan.md](docs/20261126-chatgpt-plan.md) for the rules followed and the storage design.

## API Reference

See [llm7shi/README.md](llm7shi/README.md) for complete API documentation and module details.

## Examples

See [examples/README.md](examples/README.md) for complete examples and documentation.

### Basic Text Generation

```python
from llm7shi import generate_content_retry

generate_content_retry(["Hello, World!"])
```

### Pydantic Schema Example

```python
from typing import List
from pydantic import BaseModel, Field
from llm7shi import config_from_schema, generate_content_retry

class LocationTemperature(BaseModel):
    location: str
    temperature: float = Field(description="Temperature in Celsius")

class LocationsAndTemperatures(BaseModel):
    locations_and_temperatures: List[LocationTemperature]

generate_content_retry(
    ["The temperature in Tokyo is 90 degrees Fahrenheit."],
    config=config_from_schema(LocationsAndTemperatures),
)
```

### Multi-Provider Example (via compat module)

```python
from llm7shi.compat import generate_with_schema

# Switch providers with vendor prefixes
response = generate_with_schema(["Hello"], model="openai:gpt-4.1-mini")
response = generate_with_schema(["Hello"], model="google:gemini-2.5-flash")
response = generate_with_schema(["Hello"], model="groq:llama-3.1-8b-instant")
```

### Image Input

```python
from llm7shi import Client

client = Client(model="ollama:gemma3:4b")
client("What is in this image?", images=["photo.jpg"])
client("What color is it?")  # the image stays in the history
```

For how each provider takes images and how llm7shi unifies them, see [docs/20261012-image-input.md](docs/20261012-image-input.md).

### Tool Calling

```python
from llm7shi import Client

def get_weather(city: str) -> dict:
    """Get the current weather for a city."""
    return {"city": city, "temp_c": 18}

handlers = {"get_weather": get_weather}
client = Client(model="google:", tools=[get_weather])

resp = client("What's the weather in Tokyo?")
while resp.tool_calls:
    for call in resp.tool_calls:
        client.add_tool_result(call, handlers[call.name](**call.arguments))
    resp = client()  # no prompt: sends the results back
```

`Client` never runs a tool itself. For how each provider handles tool calls and why the loop is the caller's, see [docs/20261022-tool-calling.md](docs/20261022-tool-calling.md).

### Raw Streamed Output

Streamed output is converted from Markdown into terminal formatting. `markdown=False` writes the text as it arrives instead, for a pipe or a file:

```python
import sys
from llm7shi import Client

client = Client(model="ollama:", markdown=sys.stdout.isatty())
```

Stop warnings (repetition, max length) go to the stream's `error()` hook when it has one, like retry messages, so a wrapper can send them to stderr.

### Extra Request Fields

`extra_body` adds fields to the request body of OpenAI-compatible vendors (`openai:`, `llama.cpp:`, `openrouter:`, etc.; not `google:` or `ollama:`), such as server-specific sampling parameters or chat-template variables:

```python
from llm7shi import Client

client = Client(model="llama.cpp:", extra_body={"top_k": 20, "chat_template_kwargs": {"enable_thinking": False}})
```

### PLaMo 3 Translate

`Client.plamo3translate()` sets up a client for PLaMo 3 Translate served with its chat template (`llama-server --jinja` or vLLM), passing the options as template variables:

```python
from llm7shi import Client

client = Client.plamo3translate("en", source_lang="ja")  # model="llama.cpp:" by default
client("会議は来週の月曜日に変更されました。")
client("参加者には追ってご連絡します。")  # the previous pair is sent as translation history
```

`context`, `glossary` and `form` are also accepted, and the variables can be edited between calls through `client.extra_body["chat_template_kwargs"]`. See [examples/plamo3translate.py](examples/plamo3translate.py).

See [llm7shi/README.md](llm7shi/README.md) for comprehensive multi-provider examples including OpenRouter, X.AI, Cerebras, custom endpoints, and message formats.

## Usage Management

Every response carries its token usage as a provider-agnostic `Usage` object, and `Client` collects them so a run's total is one `sum()` away. The total can be appended to a shared `usage.jsonl` log (by default `~/.local/state/llm7shi/usage.jsonl`, account-level so every project on the machine adds to one daily total).

For how to use it, see [docs/20260924-usage-log.md](docs/20260924-usage-log.md): the recommended pattern for a CLI (recording only metered models, per-call/per-run/per-day output) and the `llm7shi usage` command.

A minimal example:

```python
from llm7shi import Client
from llm7shi.usage import append_usage, find_usage_file, print_today_totals

client = Client(model="openai:gpt-4.1-mini", show_usage=True)  # print each call's usage
for prompt in ["Hello", "How are you?"]:
    client(prompt)

if client.usages:
    total_usage = sum(client.usages)  # includes responses regenerated by quality retries
    print(f"\n--- Total Usage ---\n{total_usage}")
    usage_path = find_usage_file()
    append_usage(total_usage, client.model, usage_path)
    print_today_totals(usage_path, models=[client.model])
```

To inspect or tidy the log, install the `llm7shi` command once, independent of any project:

```bash
uv tool install git+https://github.com/7shi/llm7shi.git
llm7shi usage show        # today's totals per model
llm7shi usage show -a     # every date plus a grand total
llm7shi usage show -w     # like -a, but only the last 7 days
llm7shi usage merge       # collapse to one record per UTC date and model
```

To pick an OpenRouter model, list them sorted by ID (`--free` keeps only `:free` models), then try one interactively (`/help` lists the chat commands), or send a single message with `-p`:

```bash
llm7shi models openrouter --free
llm7shi chat openrouter:google/gemma-4-31b-it:free
llm7shi chat openrouter:google/gemma-4-31b-it:free -p "Hello"
```

To translate with PLaMo 3 Translate on a llama-server (`--jinja`; `LLAMA_CPP_HOST` or `-m` for another host), paragraph by paragraph with the previous pairs as history. The source language is detected and the target defaults to Japanese (`-t` to change it); output is plain text when redirected:

```bash
llm7shi translate "La réunion a été reportée à lundi prochain."
llm7shi translate -t en -f README_ja.md -g glossary.tsv > README.md   # glossary: source<TAB>target per line
```

To read page images with GLM-OCR on Ollama (`ollama pull glm-ocr`), `ocr` writes `NNN.txt` for each `NNN.png` (beside the image, or in `-o DIR`). Pages already written are skipped; pages that run away (repeat themselves) are stopped, written as they stood and listed at the end, and `--check` lists the written files that show a runaway:

```bash
llm7shi ocr scans/*.png -o text
llm7shi ocr --check -o text
```

Inside a project that depends on llm7shi, `uv run llm7shi usage ...` does the same. Run `llm7shi --help` for the other subcommands. For the design rationale, see [llm7shi/usage.md](llm7shi/usage.md).

## Important Notes

### llama.cpp and Custom Endpoints

When using llama.cpp server or other custom OpenAI-compatible endpoints, behavior varies between plain text and structured output modes. For detailed information about template filters and control token handling, see [llm7shi/openai.md](llm7shi/openai.md).

## Testing

Run the test suite with:

```bash
uv run pytest
```

See [tests/README.md](tests/README.md) for detailed testing documentation.
