# LLM Client Module

## Why This Implementation Exists

To handle multi-turn conversational agents with built-in execution safety, we encapsulate LLM history tracking, XML persistence, and application-layer quality retries into a single stateful, callable client.

### Alignment with Low-Level Wrapper Defaults
**Problem**: Having differing default values between `Client` and `generate_with_schema` creates confusion and unpredictable behavior when switching between low-level and stateful interfaces.

**Solution**: Aligned all matching defaults in the `Client` constructor with `generate_with_schema` (including `max_length=None`, `show_params=True`, and `file=sys.stdout`). This ensures that `Client` behaves exactly as a stateful, runaway-guarded wrapper around the core generation logic without introducing arbitrary default discrepancies.

### History Accumulation in Batch Callers
**Problem**: `Client` records every turn, which is what a conversation needs but the opposite of what a batch of independent items needs. A caller that reused one client across a long run resent the whole transcript on every item, growing each request quadratically until token usage and rate limits became the symptom. The workaround — a fresh `copy()` per item — had to be repeated at every call site and explained in a comment each time.

**Solution**: Added the `keep_history` constructor flag. It gates only the writing of turns, not the sending of history: with `keep_history=False` a system prompt set once still applies to every call, while independent calls stop accumulating each other's turns. Kept on by default so existing multi-turn code is unaffected, making the batch case a decision made once, where the client is constructed, rather than a discipline enforced at every call.

### Schema Descriptions Not Reaching the Model
**Problem**: A schema's field `description`s are not guidance text for every provider. Ollama's `format=<json schema>` uses the schema only to constrain decoding, so the model never sees the descriptions and an opaque field name stays unexplained. The fix — appending `create_json_descriptions_prompt(schema)` to the prompt — already exists, but every caller had to repeat it at each schema call, which is the same per-call-site discipline `keep_history` was introduced to remove.

**Solution**: Added the `add_json_descriptions` constructor flag. When set, a call that passes `schema` appends the rendered descriptions as a final user message, so it is recorded in history and resent on retries exactly like any other prompt segment. Off by default: it changes the text actually sent, which can shift output even where schema descriptions already work (Gemini/OpenAI). Deliberately kept out of the low-level `generate_with_schema()` path, which stays explicit (see [compat.md](compat.md)) — `Client` is the convenience layer, so conveniences belong here.

### Usage Hidden Behind Quality Retries
**Problem**: A caller totaling token usage can only see `response.usage` of the `Response` it gets back, but the quality retry loop may have generated and discarded several responses before that one, each consuming tokens. Totals built at the call site under-count exactly the runs that went wrong, and every batch caller had to keep its own running total anyway.

**Solution**: `Client` appends each attempt's `Usage` to `self.usages` inside the retry loop, so `sum(client.usages)` is what the client actually consumed. It lives in `Client` rather than `generate_with_schema()` because the retries that hide usage are `Client`'s own, and because conveniences belong in this layer (see above). `copy()` starts the new client with an empty list, unlike `history`: usage is a record of calls made, and copying it would double-count the calls made before the copy when both clients are summed.

The `show_usage` flag (off by default, so existing output is unchanged) prints each `Usage` as it is appended. Printing at the same point as the append, rather than leaving it to the caller's `response.usage`, keeps the printed lines consistent with `sum(client.usages)` when a retry happened.

### Scattered Conversation State and Execution Logic
**Problem**: In conversational systems, maintaining the message history list and coordinating the safety wrappers (like runaway-guarding repetition checks) requires boilerplate code that is often duplicated across different callers.

**Solution**: Grouped chat history management, system prompt assembly, and the quality retry loop into the `Client` class, using python's `__call__` syntax for the primary generation entry point. Calling code simply invokes the client object (e.g. `client(prompt)`), which transparently ensures robust execution and history preservation.

### Model-Specific Smart Constructor for PLaMo 3 Translate
**Problem**: Through the generic `extra_body`, PLaMo 3 Translate needs hand-written template variables and settings that are easy to miss (`temperature=0` from the model card).

**Solution**: `Client.plamo3translate()` sets them up, placed in `Client` rather than `generate_with_schema()` so the low-level path stays generic and conveniences stay in this layer (see "Schema Descriptions Not Reaching the Model").

### Tool Calls Without History
**Problem**: With `keep_history=False` there is no history to carry a tool loop; raising when a response returns calls would waste that generation, and rejecting `tools` at construction would also forbid single requests whose calls serve as a structured decision.

**Solution**: The calls are returned as usual, and only continuing (`add_tool_result()`, or a call without a prompt) raises, at the point where the loop actually cannot proceed.
