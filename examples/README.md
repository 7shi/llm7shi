# Examples

This directory contains practical examples demonstrating various features of llm7shi.

## Quick Start

To run any example:

1. Set your API key(s):
   - Gemini only: `export GEMINI_API_KEY="your-key"`
   - OpenAI compatibility: `export OPENAI_API_KEY="your-key"`
2. Run the example: `uv run examples/[filename].py`

## Example Categories

| Original | Compatibility | Purpose |
|----------|--------------|---------|
| `hello.py` | `compat0.py` | Basic text generation |
| `schema1.py` | `compat1.py` | JSON schema output |
| `schema2.py` | `compat2.py` | Pydantic model output |

The compatibility versions use `llm7shi.compat.generate_with_schema()` to work seamlessly with both Gemini and OpenAI models, while the original versions use Gemini-specific functions. The `compat` module provides optional API abstraction that is kept separate from the core thin wrapper functionality.

### Vendor Prefix Support

The compat examples demonstrate the vendor prefix format for provider selection:

- **Examples use vendor prefix only**: `"ollama:"` (uses local Ollama by default to avoid unexpected costs)
- **Production use (recommended)**: `"openai:gpt-4.1-mini"`, `"google:gemini-2.5-flash"` (explicit model specification)
- **Legacy format (still supported)**: `"gpt-4.1-mini"`, `"gemini-2.5-flash"`

Note: Examples in this directory default to `"ollama:"`. For production use or to use other providers, pass `-m`/`--model` explicitly (see below).

**Implementation example**:
```python
from llm7shi.compat import generate_with_schema

generate_with_schema(["Your prompt"], model="ollama:")
```

### Model Selection

Most examples accept a `-m`/`--model` option to override the default `"ollama:"`, and a `--completions` flag to force OpenAI's Chat Completions API instead of the Responses API. Both come from `parse_model_args()` in [`llm7shi/utils.py`](../llm7shi/utils.py), so your own scripts can reuse the same options.

```bash
uv run examples/compat0.py -m openai:gpt-4.1-mini
uv run examples/compat0.py -m google:gemini-2.5-flash
uv run examples/compat0.py --completions  # force Chat Completions for real OpenAI
uv run examples/compat0.py -m llama.cpp:dummy  # local llama-server, defaults to http://localhost:8080/v1
OPENAI_BASE_URL=http://192.168.x.y:8080/v1 uv run examples/compat0.py -m llama.cpp:dummy  # llama-server on another host
```

Exceptions: `hello.py`, `schema1.py`, and `schema2.py` use Gemini-specific functions with no vendor prefix support, so they take no `-m`. `gemma4.py` and `openrouter.py` each compare multiple hardcoded models in one run and likewise take no `-m`.

## Basic Usage

### [hello.py](hello.py) - Basic Text Generation
Simple text generation example showing the most basic usage of the library.

```bash
uv run examples/hello.py
```

## Structured Output

### [schema1.py](schema1.py) - JSON Schema Example
Demonstrates structured JSON output using manual JSON schema definition with validation.

**Schema**: [schema1.json](schema1.json)

```bash
uv run examples/schema1.py
```

### [schema2.py](schema2.py) - Pydantic Schema Example
Shows how to use Pydantic models for type-safe schema definition and simpler code.

```bash
uv run examples/schema2.py
```

## Multi-Provider Compatibility

### [compat0.py](compat0.py) - Multi-Provider Hello World
Compatibility version of hello.py that works with both Gemini and OpenAI models.

```bash
uv run examples/compat0.py [-m MODEL]
```

### [compat1.py](compat1.py) - Multi-Provider JSON Schema
Compatibility version of schema1.py using the same JSON schema with both providers. Demonstrates schema description enhancement for better cross-provider compliance.

**Schema**: [schema1.json](schema1.json)

```bash
uv run examples/compat1.py [-m MODEL]
```

### [compat2.py](compat2.py) - Multi-Provider Pydantic Schema
Compatibility version of schema2.py using Pydantic models with both providers. Demonstrates cross-provider schema description enhancement and automatic schema transformation.

```bash
uv run examples/compat2.py [-m MODEL]
```

### [multiturn.py](multiturn.py) - Multi-Turn Conversation
Demonstrates multi-turn conversations using OpenAI-compatible message format with role-based interactions across all providers.

Features:
- OpenAI-compatible message format with roles (`system`, `user`, `assistant`)
- Conversation history support
- System prompt integration within messages
- Automatic role mapping (assistant → model) for Gemini compatibility

```bash
uv run examples/multiturn.py [-m MODEL]
```

### [client.py](client.py) - Stateful Client Conversation
Demonstrates multi-turn conversations using the stateful `Client` class, showing automatic history tracking and flat XML serialization.

Features:
- Stateful `Client` initialization and callable syntax (`client(...)`)
- Automatic conversation history management and system prompt prepending
- Raw XML history persistence and restoration via `to_xml()` and `load_xml()`

```bash
uv run examples/client.py [-m MODEL]
```

### [image.py](image.py) - Image Input
Describes an image with `Client(...)(prompt, images=[...])`, then asks a follow-up question that relies on the image kept in the history. See [docs/20261012-image-input.md](../docs/20261012-image-input.md) for the provider APIs behind it.

Features:
- The same `images=[...]` call for every provider (needs a vision-capable model)
- Without an argument, a test picture is drawn in memory with the standard library and passed as bytes; pass a file path to describe your own image

```bash
uv run examples/image.py [IMAGE] [-m MODEL]
```

### [tools.py](tools.py) - Tool Calling
Runs a plain harness loop with a `get_weather` tool: the model's calls come back in `resp.tool_calls`, the script runs them and answers with `client.add_tool_result()`, and `client()` without a prompt sends the results back. Ends with the XML history, which includes the calls and results. See [docs/20261022-tool-calling.md](../docs/20261022-tool-calling.md) for the provider APIs behind it.

Works with every provider (needs a model with tool support).

```bash
uv run examples/tools.py [-m MODEL] [--completions]
```

### [plamo3translate.py](plamo3translate.py) - PLaMo 3 Translate on llama.cpp
Translates paragraphs with PLaMo 3 Translate served by `llama-server --jinja`, using `Client.plamo3translate()` to pass the target language, context and a glossary as chat-template variables. The client's history is sent as the model's translation history, so each paragraph follows the earlier wording.

```bash
uv run examples/plamo3translate.py  # defaults to llama.cpp:, http://localhost:8080/v1
OPENAI_BASE_URL=http://192.168.x.y:8000/v1 uv run examples/plamo3translate.py
```

### [openrouter.py](openrouter.py) - OpenRouter Reasoning Control
Demonstrates how `include_thoughts` controls the reasoning behavior of thinking-capable models via OpenRouter, using a free tier model.

```bash
uv run examples/openrouter.py
```

### [gemma4.py](gemma4.py) - Same Model Across Multiple Providers
Demonstrates that the same model (`gemma-4-31b-it`) can be accessed uniformly through Google, OpenRouter, and Ollama, with consistent `include_thoughts` reasoning control across all providers.

Note: With `include_thoughts=False`, the `google:` provider cannot suppress reasoning for Gemma - the model keeps generating thought parts server-side. llm7shi discards them so they no longer leak into the answer, but the reasoning still happens and cannot be worked around from the client. OpenRouter and Ollama suppress reasoning cleanly.

```bash
uv run examples/gemma4.py
```

### [usage.py](usage.py) - Token Usage Info
Shows `Response.usage`, a `Usage` object with cross-provider normalized fields (`input_tokens`, `output_tokens`, `reasoning_tokens`, `cached_tokens`, `total_tokens` - `None` where a provider doesn't report that dimension) plus the provider's untouched data in `.raw` (field names differ per vendor - see [docs/20260915-token-usage.md](../docs/20260915-token-usage.md)).

```bash
uv run examples/usage.py [-m MODEL]
```

## Advanced Examples

### [essay.py](essay.py) - Automated Essay Evaluation
Demonstrates multi-criteria essay evaluation with dynamic schema generation and cross-model comparison.

**Essay**: [essay.txt](essay.txt)

Features:
- Dynamic schema generation from evaluation criteria
- Reasoning-first evaluation approach for better quality
- Schema description independence for multi-provider compatibility via `Client(add_json_descriptions=True)`
- Multi-model comparison through `Client`, with the essay and prompt sent as separate messages in one call
- Structured output read back from `result.data`, already parsed by `Client`'s schema validation
- Automatic score calculation and aggregation

```bash
uv run examples/essay.py [-m MODEL]
```

## Progress Display

### [statusline.py](statusline.py) - Progress Bar Over a Batch
Answers five questions about the same essay, tracking them with a single `StatusLine` progress bar while the model's plain-text answers stream above it.

**Essay**: [essay.txt](essay.txt)

Features:
- Basic `StatusLine` usage without subclassing or custom columns
- Streamed output routed through `status_line.stream` so it coexists with the live bar
- `ui.log()` for messages that must survive the bar redrawing itself
- One `Client` with `keep_history=False` for all questions, with the essay and question sent as separate messages in one call - independent turns, the counterpart to client.py's continued session

Requires the `statusline` extra (Rich):

```bash
uv sync --extra statusline
uv run examples/statusline.py [-m MODEL]
```
