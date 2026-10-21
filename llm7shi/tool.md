# llm7shi/tool.py - Tool Calling

For each provider's raw tool-calling API and the real-API checks behind these choices, see [docs/20261022-tool-calling.md](../docs/20261022-tool-calling.md).

## Why This Implementation Exists

Each provider defines tools, returns calls and takes results in its own shape, so without a shared convention tool calling would only be reachable through the provider SDKs. This module holds the parts of that convention that more than one layer uses.

### The Caller Runs the Loop
**Problem**: An automatic loop has to decide which tools need the user's approval and when to stop, which are the harness's decisions, and pausing it for them needs a state of its own that `to_xml()` could not save.

**Solution**: No layer executes anything: `generate_with_schema()` returns the calls, `Client` records calls and results in `history`, and the caller runs the tools. All loop state then lives in `history`, so XML save/resume and `copy()` work unchanged; an automatic helper was deferred until a harness built on this base shows whether it is worth adding.

### Calls and Results as Message Keys
**Problem**: The providers' native shapes would make `content` a list or the history provider-specific, while validation, parameter display, XML and `Client` all assume a string `content`.

**Solution**: As with `images` (see [image.md](image.md)), calls ride on a `tool_calls` key of assistant messages and results are `tool` messages, converted by each provider path at its boundary. Only the definitions, which cannot ride inside messages, became a new `generate_with_schema()` argument.

### Every Call Has an Id
**Problem**: Ollama sends no call ids and some Gemini models omit them, while OpenAI pairs results to calls only by id.

**Solution**: Extraction generates an id where the provider sent none, so `add_tool_result()` and `check_tool_results()` pair calls the same way on every provider.

### Opaque State Tagged by Transport
**Problem**: Gemini needs its thought signatures back, the Responses API needs its reasoning items under `store=False`, and Ollama's thinking models benefit from their `thinking`; none fits the message shape, and replaying one provider's state to another would fail.

**Solution**: Each provider's `extract_provider_data()` stores its state in one `provider_data` key, and the converters replay it only when the tag matches (`provider_data_for()`), dropping it silently elsewhere so one history stays usable across models. The tag names the API rather than the vendor, because one `openai:` prefix can go through either OpenAI API and only the Responses API has reasoning items.
