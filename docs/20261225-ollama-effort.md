# Ollama Thinking Levels and `reasoning_effort`

When `Client(reasoning_effort=...)` and `llm7shi chat -e/--effort` were added, `generate_with_schema()` still ignored `reasoning_effort` for `ollama:` (passing only `think=include_thoughts`). This document records the investigation of `ollama-python` and a live Ollama server (`0.40.25`), and the resulting `ollama:` mapping in `llm7shi`.

## `ollama-python` Findings

Unlike OpenAI-compatible APIs, Ollama's native `/api/chat` and `/api/generate` endpoints have no separate `reasoning_effort` parameter; string effort levels are sent in the `think` parameter itself (`think: Optional[Union[bool, str]] = None`, omitted from JSON when `None`):

- **`v0.5.3`**: `think` gained `Literal['low', 'medium', 'high']` alongside `bool` (for `gpt-oss` models).
- **`v0.6.3` (#744)**: relaxed to `Optional[Union[bool, str]]` so model-defined levels such as `'xhigh'` and `'max'` (e.g. `qwen3.8`) serialize without client-side validation failure. `pyproject.toml` therefore raised its lower bound from `ollama>=0.6.2` to `ollama>=0.6.3`.
- **`main` after `v0.6.5` (#851)**: `ShowResponse` gained a `thinking` field (`Thinking(values: Sequence[Union[bool, str]], default: Union[bool, str])`) matching `/api/show`. In the released `ollama==0.6.5`, `ShowResponse` does not yet expose this attribute and Pydantic drops unknown fields (`hasattr(info, "thinking")` is `False` and `info.model_extra` is `None`).

## Live Server Survey (Ollama 0.40.25)

### `/api/show` Metadata

Querying `/api/show` across installed models showed wide variation in both `thinking.values` and whether `thinking` is populated at all:

| Model | `renderer` | `"thinking"` in `capabilities` | `/api/show` `thinking` |
|---|---|---|---|
| `qwen4:latest` | `qwen4` | Yes | `{"values": [False, "off", "low", "high", "xhigh"], "default": "high"}` |
| `qwen3.8:latest` | `qwen3.8` | Yes | `{"values": [False, "low", "medium", "xhigh"], "default": "medium"}` |
| `muse-glimmer-1.5:latest` | `glimmer-1.5` | Yes | `{"values": ["low", "medium", "high", "xhigh"], "default": "xhigh"}` |
| `gpt-oss:20b` | `None` | Yes | `{"values": ["low", "medium", "high"], "default": "medium"}` |
| `qwen3.6:latest`, `qwen3.5:4b`, `gemma4:*` | Yes | Yes | `{"values": [False, True], "default": True}` |
| `qwen3:0.6b` | `None` | Yes | `{"values": [False, True], "default": True}` |
| `flint:latest` | `flint` | Yes | `None` |
| `glm-ocr:latest` | `glm-ocr` | No | `{"values": [False], "default": False}` |
| `gemma3:*`, `ministral-3:*`, `phi4-mini` | `None` | No | `None` |

Notable per-model differences:
- `qwen4` has `"off"` and no `"medium"`; `qwen3.8` has no `"high"`.
- `gpt-oss:20b` and `muse-glimmer-1.5` list no `False` (always-on thinking).
- `flint:latest` advertises the `"thinking"` capability while `/api/show` returns `thinking: None`.

### `/api/chat` Behavior: Two Validation Paths

Testing `/api/chat` (`options={"num_predict": 8}`) showed that server-side handling splits cleanly by whether the model uses a built-in `renderer`:

1. **Legacy template models (`renderer: None`: `gemma3:1b`, `qwen3:0.6b`, `gpt-oss:20b`)**:
   - Strict validation on `think`: only `"high"`, `"medium"`, `"low"`, `"max"`, `true`, and `false` are accepted. Any other string (`"none"`, `"off"`, `"xhigh"`, unknown values) returns **HTTP 400** (`invalid think value: "..." (must be "high", "medium", "low", "max", true, or false)`).
   - Non-thinking models (`gemma3:1b`): `think=False` succeeds (HTTP 200); `think=True` or `think="low"` returns HTTP 400 (`"gemma3:1b" does not support thinking`).
   - Bool-only thinking models (`qwen3:0.6b`): `think="low"` / `"medium"` / `"high"` are accepted (HTTP 200, with thinking).
   - Always-on level models (`gpt-oss:20b`): `think=False` returns HTTP 200, but **thinking does not stop** (the model still emits `message.thinking`).

2. **Renderer models (`renderer` set: `qwen3.8:latest`, `qwen3.5:4b`)**:
   - Any string value for `think` returns **HTTP 200** — including `"xhigh"`, `"none"`, `"off"`, `"high"`, and arbitrary strings like `"bogus"`.
   - Unrecognized strings do **not** error; they silently fall back to the model's default thinking mode.
   - **Only `think=False` stops thinking.** Passing `think="none"` on both `qwen3.8:latest` and `qwen3.5:4b` returned HTTP 200 while still generating a thinking trace.

Measuring `qwen3.8:latest` on a single prompt (`"How many prime numbers are there between 10 and 50? Answer with just the count."`, correct answer `11`):

| `think` | `eval_count` | `len(thinking)` | Answer |
|---|---:|---:|---|
| `False` | 3 | 0 | `15` |
| `"low"` | 159 | 232 | `11` |
| `"medium"` | 154 | 240 | `11` |
| `"xhigh"` | 147 | 411 | `11` |

### Comparison with Ollama's `/v1/chat/completions`

For reference, Ollama's OpenAI-compatible endpoint (`/v1/chat/completions`, tested on `gemma3:1b` and `qwen3:0.6b`) accepts a different set of strings on `reasoning_effort`: `"minimal"`, `"low"`, `"medium"`, `"high"`, `"xhigh"`, `"ultra"`, `"max"`, and `"none"` (other strings return HTTP 400 `invalid reasoning value`). Unlike native `/api/chat`, `/v1/chat/completions` translates `reasoning_effort="none"` into thinking-off (HTTP 200 with no reasoning on both `qwen3:0.6b` and `gemma3:1b`), while `"low"`–`"max"` on `gemma3:1b` return HTTP 400 (`does not support thinking`).

## Implementation in llm7shi

`generate_with_schema()` forwards `reasoning_effort` through `_generate_with_ollama()` into `ollama.generate_content(think=...)`:

| `include_thoughts` | `reasoning_effort` | Sent `think` |
|---|---|---|
| `True` (default) | `None` | `True` (unchanged) |
| `False` | `None` | `False` (unchanged) |
| `None` (e.g. `llm7shi ocr`) | `None` | `None` (omitted, unchanged) |
| `True` or `None` | `"low"`, `"xhigh"`, ... | `"low"`, `"xhigh"`, ... |
| `True` or `None` | `"none"` | `False` |
| `False` | any string | `False` |

- **`"none"` maps to `False`**: Native `/api/chat` rejects `"none"` on legacy models (400) and keeps thinking on renderer models, so passing `"none"` through unchanged would break both cases. Mapping it to `False` matches OpenRouter (`reasoning_effort="none"` → `reasoning.enabled=False`; see [20260607-openrouter-reasoning.md](20260607-openrouter-reasoning.md)).
- **Off wins**: `include_thoughts=False` always sends `think=False`, even if `reasoning_effort` is set. This matches OpenRouter (both have a dedicated off switch, unlike `openai:`) and ensures `/think off` in `llm7shi chat -e high` actually disables thinking.
- **No per-model level validation**: `ollama.py`'s existing `if think:` check already queries `client.show(model).capabilities` and falls back to `think=False` when `"thinking"` is absent, so string levels also avoid 400 errors on non-thinking models. Checking `thinking.values` client-side is not done: `ShowResponse.thinking` is not exposed in `ollama==0.6.5`, some thinking models return `thinking: None`, and level sets vary by model. As a caveat, passing an unsupported level string to a renderer model (e.g. `"high"` on `qwen3.8`) silently falls back to the model's default effort on the server.

## Testing

- `tests/test_compat_vendor.py::TestVendorPrefixes::test_ollama_reasoning_effort`: verifies all combinations of `include_thoughts` (`True`/`False`/`None`) and `reasoning_effort` (`None`/`"none"`/level strings).
- `tests/test_ollama.py::TestThinkLevel`: verifies string `think` values pass through for thinking-capable models and fall back to `False` when `"thinking"` is not in `capabilities`.

See [compat.md](../llm7shi/compat.md) for the module-level summary, and [20260607-openrouter-reasoning.md](20260607-openrouter-reasoning.md), [20260903-responses-api.md](20260903-responses-api.md), and [20261007-disable-thinking.md](20261007-disable-thinking.md) for the other providers.
