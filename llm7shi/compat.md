# llm7shi/compat.py - LLM API Compatibility Layer

## Why This Exists

As the library evolved, we realized that different LLM providers have significant API differences that make it difficult to switch between them or test the same prompts across providers. This compatibility layer was created to address specific interoperability challenges:

### Unified Interface Need
**Problem**: OpenAI, Gemini, and Ollama have completely different API structures:
- OpenAI uses message arrays with role-based conversations
- Gemini uses content arrays with different parameter names
- Ollama uses message arrays similar to OpenAI but with different parameter names
- Each has different schema requirements for structured output

**Solution**: Created `generate_with_schema()` as a single function that abstracts these differences while preserving provider-specific features.

### Schema Format Incompatibilities  
**Problem**: The same Pydantic model generates different JSON schemas for different APIs:
- OpenAI requires `additionalProperties: false` for strict mode
- OpenAI doesn't support `$defs` references that Pydantic generates
- Gemini uses its own Schema object format
- Ollama uses `format` parameter with JSON schema directly

**Solution**: Implemented automatic schema transformations that convert between formats while preserving the original model structure.

### Feature Parity vs Specificity
**Problem**: Some features are provider-specific (like Gemini's and Ollama's thinking process), but we wanted a way to use them when available without breaking compatibility.

**Solution**: Made provider-specific parameters optional and ignored when not supported, allowing code to work across providers while leveraging unique features when available.

### Multi-Format Message Support
**Problem**: Users needed a consistent way to handle both simple prompts and multi-turn conversations with conversation history:
- Simple use cases work well with `List[str]` format
- Multi-turn conversations require role-based message format like OpenAI's
- Gemini uses different Content objects while OpenAI/Ollama use message arrays
- System prompts could be provided both as parameter and embedded in messages, causing conflicts

**Solution**: Extended `generate_with_schema()` to accept both formats:
- `List[str]` - Legacy format for simple prompts (backward compatible)
- `List[Dict[str, str]]` - OpenAI-compatible message format with roles: `system`, `user`, `assistant`
- Automatic format detection via `is_openai_messages()` utility
- Role mapping: `assistant` → `model` for Gemini API compatibility
- System prompt conflict detection: raises error if provided in both messages and parameter
- Provider-specific handling: Gemini converts to Content objects, OpenAI/Ollama use messages directly except for messages carrying images
- Optional `images` key on user messages, converted per provider (see `image.md` for why it is a key rather than list content)

## Key Design Decisions

### `include_thoughts` Reaches the OpenAI Path Too
**Problem**: `include_thoughts` already controlled reasoning display for Gemini, Ollama, and (via `extra_body`) `openrouter:`, but the plain `openai:` vendor path dropped it — there was no way to opt out of requesting a reasoning summary for OpenAI's own reasoning models.

**Solution**: `generate_with_schema()` now forwards `include_thoughts` through `_generate_with_openai()` into `openai.py`'s `generate_content()`, where `False` sends effort `"none"` without a summary on Responses API calls, stopping the thinking itself as on the other providers (see [openai.md](openai.md)). This keeps the same on/off knob meaningful across every provider, not just three of the four. `reasoning_effort` rides alongside it the same way, for tuning how much a reasoning model thinks rather than just whether its summary is shown.

### `llama.cpp:` Prefix Kept Separate from `OPENAI_COMPATIBLE_VENDORS`
**Problem**: `llama.cpp:` needed the same "fill in a default endpoint unless the user already gave one" behavior as `OPENAI_COMPATIBLE_VENDORS`, but two of that dict's assumptions don't hold for a local llama-server: it always requires an `api_key_env` (llama-server takes no key), and it always injects its `base_url` whenever `"@"` is absent from the model string, with no way to defer to an already-configured endpoint.

**Solution**: Handled as its own `elif` branch instead of a dict entry. It falls back to its default endpoint only when `OPENAI_BASE_URL` is *also* unset, so a user who already pointed that env var elsewhere (see [openai.md](openai.md)'s `effective_base_url`) isn't overridden by the vendor default. No `api_key_env` is set, so `openai.py`'s existing placeholder logic for keyless endpoints applies unchanged.

A server can still require a key (llama-server's `--api-key`, or Strata exposed on a network), so each vendor reads an optional key variable (`LLAMA_CPP_API_KEY`, `STRATA_API_KEY`), named after its host variable. It is added as `|ENV` only when set, keeping the keyless default, and only when the model names no `@`: an explicit endpoint may be another server, which should get only the key named with it. Because `|ENV` needs an endpoint before it, `OPENAI_BASE_URL` is then resolved in compat rather than left to the client.

### Per-Vendor `send_stream_options`
**Problem**: Chat Completions requests always carried `stream_options={"include_usage": True}`, since OpenAI and OpenRouter return no usage without it. Sarashina rejects any parameter it doesn't document, `stream_options` included, with a 400 (`Invalid JSON or disallowed fields`), so every `sarashina:` call failed.

**Solution**: An optional `send_stream_options` key in `OPENAI_COMPATIBLE_VENDORS`, set to `False` only for `sarashina`, passed down to `openai.py`. Sarashina still reports usage in the final `choices=[]` chunk, so nothing is lost. Dropping the field for every vendor would cost usage on OpenAI/OpenRouter, and retrying without it after a 400 would add a failed request per call while guessing the cause from the error text. The `include_thoughts` mapping stays off this vendor path, which matters here too: Sarashina would reject `chat_template_kwargs` the same way.

### `extra_body` for OpenAI-Compatible Vendors
**Problem**: OpenAI-compatible servers take fields the OpenAI API does not define (chat-template variables, `top_k`, OpenRouter's `provider`), but only the low-level `openai.generate_content()` could send them. A parameter for chat-template variables alone was considered, but the SDK sends `extra_body` to every Chat Completions vendor, so singling out one field would leave the others unreachable.

**Solution**: `generate_with_schema()` takes `extra_body` and merges into it the fields llm7shi sets itself (`reasoning.enabled`/`reasoning.effort` here, `chat_template_kwargs.enable_thinking` in `openai.py`), letting them win on a clash since they come from the explicit `include_thoughts`/`reasoning_effort`. Rejecting it for `google:`/`ollama:` is an exception to "Feature Parity vs Specificity"; the reason is at the check.

### OpenRouter Reasoning Control (Historical)
**Problem**: An earlier version sent `reasoning.enabled=False` only when opting out, leaving `include_thoughts=True` to rely on each model's default — which broke for models that do not reason unless asked (e.g. `google/gemma`), so their thinking process never appeared despite `include_thoughts=True`.

**Solution**: Sending `enabled` explicitly for both states ensures reason-on-request models think when `True`, and fully disables the reasoning process when `False`. The mapping is scoped to the `openrouter:` prefix (the only vendor here that supports it). Capturing and displaying any reasoning that OpenRouter returns is handled downstream in `openai.py`.

### `reasoning_effort` on OpenRouter
**Problem**: `reasoning_effort` was dropped without a warning on `openrouter:`, so models kept thinking at their default effort and a long thinking phase had no visible cause.

**Solution**: It goes into the `reasoning` object that already carries `enabled`, not the top-level shorthand OpenRouter also accepts, so the reasoning settings stay in one place. Combined with `include_thoughts=False`, off wins, unlike on `openai:`, where a given effort replaces `"none"`: there effort is the only switch and some models reject `"none"`, while OpenRouter has a separate off switch.

### `reasoning_effort` on the Other Compatible Vendors
**Problem**: `groq:`, `grok:`, `cerebras:` and `sarashina:` dropped `reasoning_effort` silently too. Which models take it, and which values, differs by vendor and model.

**Solution**: It is forwarded unchanged when given. Checking it here would need a per-model table that goes stale as models change, and a warning would still leave the effort unapplied on models that support it, so rejecting a bad combination is left to the API.

### `reasoning_effort` on Ollama
**Problem**: `ollama:` also ignored `reasoning_effort`, even though Ollama's native `/api/chat` accepts string effort levels (such as `"low"`, `"medium"`, `"high"`, `"xhigh"`, `"max"`) on `think` (and `ollama-python >= 0.6.3` accepts arbitrary strings). Unlike OpenAI-compatible endpoints, Ollama's native API does not accept `"none"` as an off switch: legacy-template models reject it with a 400 and renderer-based models silently fall back to thinking.

**Solution**: `_generate_with_ollama()` passes `reasoning_effort` through `think`, mapping `"none"` to `False` and letting `include_thoughts=False` win (matching OpenRouter, where an explicit off switch also exists). Per-model level validation is left to Ollama: `ShowResponse.thinking` is not yet exposed in `ollama==0.6.5`, some thinking models report `thinking: None`, and `ollama.py` already falls back to `think=False` when `"thinking"` is absent from `capabilities`. See [20261225-ollama-effort.md](../docs/20261225-ollama-effort.md) for the live-server investigation.

### Response Object Unification
Extended the existing `Response` dataclass to work with all providers, ensuring the same fields are available regardless of which API was used.

### Non-Breaking Integration
The compatibility layer imports and uses existing library functions rather than reimplementing them. For OpenAI and Ollama support, it delegates to the optional `openai.py` and `ollama.py` modules while handling schema transformations and message conversion locally.

### Schema Transformation Pipeline
Created a series of transformation functions that modify schemas step-by-step to meet each API's requirements, making the process debuggable and extensible.

## Quality Control Integration

### Unified Stream Monitoring
**Problem**: OpenAI, Gemini, and Ollama implementations could have duplicated repetition detection and max length logic.

**Solution**: All providers use the shared `StreamMonitor` class (see [monitor.md](monitor.md)) for consistent quality control. The OpenAI and Ollama implementations are handled by the dedicated `openai.py` and `ollama.py` modules while maintaining the same monitoring capabilities.

## Schema Description Compatibility

### Provider-Specific Schema Handling
**Problem**: Different providers handle JSON schema `description` fields inconsistently:
- OpenAI and Gemini partially respect schema descriptions but may still misinterpret instructions
- Ollama completely ignores schema `description` fields, making structured output unreliable when field meanings are crucial

**Solution**: Rather than attempting automatic enhancement at the API level, we provide the `create_json_descriptions_prompt()` utility function (see [utils.md](utils.md)) that allows client-side explicit inclusion of schema descriptions in prompts. This approach maintains transparency and gives users control over when enhanced prompts are needed.

### Multi-Provider Structured Output Strategy
**Problem**: Applications requiring consistent structured output across providers faced reliability issues, particularly with models that needed explicit field explanations (like temperature unit conversions).

**Solution**: Adopted a client-side approach where users can explicitly extract and include schema descriptions in their prompts using `create_json_descriptions_prompt()`. This ensures all providers receive the same field explanations while maintaining the flexibility to omit them when not needed. The solution is documented in detail in [20250703-schema-descriptions.md](../docs/20250703-schema-descriptions.md).
