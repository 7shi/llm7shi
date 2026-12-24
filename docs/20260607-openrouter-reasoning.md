# OpenRouter Reasoning Control

This document explains how llm7shi maps the `include_thoughts` parameter onto OpenRouter's reasoning controls, and why the implementation arrived at sending `reasoning.enabled` explicitly for both states.

## Background

OpenRouter is reached through the OpenAI-compatible layer (`_generate_with_openai`), so reasoning-capable models routed via OpenRouter expose their thinking process through `delta.reasoning` on the streaming response rather than through a provider-specific field. llm7shi extracts this into `Response.thoughts` and displays it under the same Thinking/Answer indicators used for Gemini and Ollama, giving a consistent experience regardless of provider.

The harder question was the inverse: how to honor `include_thoughts=False`, i.e. how to actually turn reasoning *off* for a model that would otherwise reason. OpenRouter exposes this through a `reasoning` object passed in `extra_body`, but the correct key was not obvious, and several approaches were tried before settling on the current one.

## The Evolution of the Disable Mechanism

### Attempt 1: `reasoning.exclude = True`

The first implementation suppressed reasoning with `{"reasoning": {"exclude": True}}`. This looked correct because the thinking process disappeared from the output, but it was misleading: `exclude` only hides the reasoning tokens from the response. The model still performs the full reasoning process server-side, so the user pays the latency and token cost without seeing any benefit. That is the opposite of what `include_thoughts=False` is meant to achieve — the goal is to *skip* reasoning, not merely to hide it.

### Attempt 2: `reasoning.max_tokens = 0`

To actually stop the model from reasoning, the next attempt used `{"reasoning": {"max_tokens": 0}}`, reasoning that a zero budget would leave no room for the thinking process. This was also incorrect; `max_tokens` is a budget hint, not a switch, and zero is not the intended way to disable reasoning entirely.

### Attempt 3: `reasoning.enabled = False`

The correct switch is `{"reasoning": {"enabled": False}}`. This tells OpenRouter to skip the reasoning process altogether rather than hide its output, which is exactly the semantics `include_thoughts=False` promises.

## Sending `enabled` Explicitly for Both States

A subtler problem remained even after the disable path was correct. Some models do not reason *by default*. For example, `google/gemma-4-31b-it:free` stays silent unless reasoning is explicitly requested. With the earlier logic — which only sent `extra_body` when `include_thoughts` was `False` — these models would never emit a thinking process, so `include_thoughts=True` had no effect on them.

The fix was to send `reasoning.enabled` explicitly in both directions:

```python
extra_body = None
if vendor_prefix == "openrouter":
    extra_body = {"reasoning": {"enabled": include_thoughts}}
```

By always passing the flag, `include_thoughts=True` reliably turns reasoning *on* (even for models that default to off), and `include_thoughts=False` reliably turns it off. This makes the parameter behave consistently across OpenRouter models regardless of each model's default reasoning behavior.

## Scope and Caveats

This control applies only to the `openrouter:` vendor prefix. Other OpenAI-compatible vendors (`groq`, `grok`, plain `openai`) do not receive the `reasoning` field, because it is an OpenRouter extension.

The behavior is not perfectly uniform across providers even for the *same* model. The Gemma model, for instance, can be reached through `google:`, `openrouter:`, and `ollama:`. OpenRouter and Ollama cleanly suppress reasoning when reasoning is disabled, but the direct `google:` path cannot — with reasoning off, the Gemini API keeps generating thought parts for Gemma anyway. llm7shi discards those parts so they no longer leak into the answer, but the model still performs the reasoning server-side, which is outside llm7shi's control. See [examples/gemma4.md](../examples/gemma4.md) for a side-by-side demonstration, [20260608-provider-apis.md](20260608-provider-apis.md) for the raw provider APIs this wraps, and [examples/openrouter.md](../examples/openrouter.md) for the OpenRouter-specific reasoning toggle example. The same hide-versus-stop distinction later turned up on the first-party OpenAI and Gemini paths; see [20261007-disable-thinking.md](20261007-disable-thinking.md).

## Addendum (2026-12-23): `reasoning_effort`

### The Problem

`generate_with_schema()` accepted `reasoning_effort` for `openrouter:` but dropped it: the request carried only `{"enabled": true}`, with no error or warning. It surfaced with `openrouter:meta/muse-glimmer-1.5`, which kept thinking at its default strength despite `reasoning_effort="low"`. The workaround was `extra_body={"reasoning": {"effort": "low"}}`, which already merged with `enabled` and still works. With it, three runs used 455–613 reasoning tokens, against roughly 1,000–2,400 without; the inputs differed, so this is an indication rather than a measurement.

### What Is Sent Now

| Arguments | `reasoning` |
|---|---|
| none | `{"enabled": true}` (unchanged) |
| `reasoning_effort="low"` | `{"effort": "low", "enabled": true}` |
| `reasoning_effort="low", include_thoughts=False` | `{"enabled": false}` |
| `reasoning_effort="none"` | `{"enabled": false}` |
| `extra_body={"reasoning": {"effort": "low"}}` only | `{"effort": "low", "enabled": true}` (unchanged) |

- **One place only.** OpenRouter also accepts a top-level `reasoning_effort` as a shorthand, but [its reference](https://openrouter.ai/docs/api-reference/chat-completion) says the two cannot be used together if they differ. The argument therefore replaces both spellings in the caller's `extra_body`.
- **Off wins.** The reference does not say how `enabled: false` with an effort, or `enabled: true` with `"none"`, is resolved, so neither combination is built from the arguments. `enabled: false` alone was already measured to stop reasoning ([20261007-disable-thinking.md](20261007-disable-thinking.md)).

### The Other Compatible Vendors

`groq:`, `grok:`, `cerebras:` and `sarashina:` go through the same branch and dropped the argument too. Each vendor's Chat Completions documentation was checked before forwarding anything (as of 2026-12-23):

| Vendor | Top-level `reasoning_effort` | Documented for unsupported use |
|---|---|---|
| [groq](https://console.groq.com/docs/api-reference) | Yes, values depend on the model | 400 for a value outside the model's set |
| [grok](https://docs.grok.com/developers/rest-api-reference/inference/chat-completions) | Yes, values depend on the model | 400 for `"none"` on models that cannot stop reasoning |
| [cerebras](https://inference-docs.cerebras.ai/api-reference/chat-completions) | Yes, values depend on the model | Ignored on `kimi-k2.7-code`; otherwise not stated |
| [sarashina](https://docs.sarashina.ai/api-reference/chat-completions) | `low`/`medium`/`high`, thinking models only | 400 on non-thinking models |

The argument is now forwarded unchanged as the top-level parameter; [compat.md](../llm7shi/compat.md) explains why it is not checked per model. A call whose effort used to be dropped can therefore start failing with a 400. `include_thoughts=False` still has no effect on these four vendors.

### Not Verified

The requests were checked with mocks and, for `openrouter:` and `groq:`, a fake local server; no real API was called for this change. The groq, grok and cerebras documentation does not say what happens on models outside their reasoning lists, which include llm7shi's default models for these vendors.

For `ollama:`, which later adopted the same `"none"`-disables and off-wins rules via Ollama's native `think` parameter, see [20261225-ollama-effort.md](20261225-ollama-effort.md).
