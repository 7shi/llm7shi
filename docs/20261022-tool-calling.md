# Tool Calling Across Providers

How Gemini, OpenAI (Responses API and Chat Completions) and Ollama each expose tool calling, and how llm7shi abstracts them. Written as a design proposal, verified against the real APIs with raw-SDK scripts, then implemented (manual loop only) and checked again with `examples/tools.py`; see [Verification Results](#verification-results-2026-10-22). The rationale that belongs to the code lives in `llm7shi/tool.md` and the other module docs; this report keeps the survey, the decisions and the results.

The term **tool calling** is used throughout (in names as well: `tools`, `ToolCall`, `Response.tool_calls`), rather than "function calling" or "tool use".

The SDK details were read from the local checkouts of `openai-python`, `ollama-python` and `python-genai`.

## Provider Survey

### Where the four divergence points sit

| | Gemini (`google-genai`) | OpenAI Responses | OpenAI Chat Completions (also OpenRouter, llama.cpp, ...) | Ollama |
|---|---|---|---|---|
| Definition | `types.Tool(function_declarations=[FunctionDeclaration(name, description, parameters_json_schema)])` | `{"type": "function", "name", "description", "parameters", "strict"}` (`strict` is a required field) | `{"type": "function", "function": {"name", "description", "parameters", "strict"?}}` | Same shape as Chat Completions, or a Python callable |
| Call (model → client) | `Part.function_call` (`id`?, `name`, `args: dict`) in a `role="model"` content, plus `Part.thought_signature` | `function_call` output item (`call_id`, `name`, `arguments: str`) | `message.tool_calls[i]` (`id`, `function.name`, `function.arguments: str`) | `message.tool_calls[i]` (`function.name`, `function.arguments: dict`); **no id** |
| Result (client → model) | `Part.from_function_response(name, response: dict, id)` in a `role="user"` content | `{"type": "function_call_output", "call_id", "output": str}` input item | `{"role": "tool", "tool_call_id", "content": str}` | `{"role": "tool", "content": str, "tool_name"}` |
| Streaming | Whole `function_call` parts per chunk (argument streaming only on Vertex AI via `stream_function_call_arguments`) | `response.function_call_arguments.delta`/`.done`, complete item in `response.output_item.done` | `delta.tool_calls[index]` fragments to be concatenated per `index` | Whole `tool_calls` per chunk |

Notes:
- Gemini's SDK itself sends function responses back as `role="user"` content in its automatic loop (`models.py`, around line 6331), even though some examples elsewhere use `role="tool"`.
- llm7shi already disables Gemini's automatic function calling (`_disable_afc` in `gemini.py`), and that stays: the loop is run by the caller (see `Client` below), so it behaves the same on every provider.

### Provider-opaque state in the loop

A tool loop is one logical turn split across several requests, and reasoning models need their state carried across those requests:

- **Gemini**: `thought_signature` (bytes) on the `function_call` part. Confirmed on `gemini-3.8-flash`: without it the next request fails with `400 INVALID_ARGUMENT` ("Function call is missing a thought_signature in functionCall parts"). In a parallel batch only the first call carries one. Google's documented placeholder (`skip_thought_signature_validator`) is accepted in its place.
- **OpenAI Responses**: llm7shi sends `store=False`, so reasoning is not kept server-side. Keeping it across the loop takes `include=["reasoning.encrypted_content"]` and replaying the returned reasoning items before the `function_call` items. Checked on `gpt-5.6-luna`: replaying them, dropping them, or replaying them without the encrypted content all worked, so this is for quality only, not correctness.
- **Ollama**: thinking models (e.g. gpt-oss) are recommended to get their `thinking` back on the assistant message. Omitting it caused no error on `gpt-oss:20b`.

This is the main thing that does not fit the existing message shape, and it drives `provider_data` below.

## Implemented Abstraction

### Layering

| Layer | Responsibility |
|---|---|
| `generate_with_schema()` / `_generate_with_*` | Send tool definitions (`tools=`, normalized by `llm7shi/tool.py`), return the model's requested calls as `Response.tool_calls`, and convert tool calls/results found in the history into each provider's format. **Never executes anything.** |
| `Client` | Build definitions from Python callables, record tool calls and results in history, check the history before sending, integrate with the quality retry loop. **Never executes anything either.** |
| Caller (the harness) | Execute the requested calls (asking the user first where needed), hand the results to `Client`, and decide when to call again |

This follows the existing split: conveniences belong in `Client`, and the low-level path stays explicit (see `llm7shi/client.md` and `llm7shi/compat.md`). Execution is left to the caller because it is the harness's job: which tools exist, which need the user's approval, and when to stop are decisions of the application, not of an API wrapper. Unlike images, tool definitions cannot ride inside messages, so `generate_with_schema()` does gain one argument, `tools`; everything else is carried by the message shape, as with `images`.

### Tool definition (low-level form)

```python
{"name": "get_weather", "description": "...", "parameters": {...}}  # JSON Schema
```

- Flat, like the Responses API and Gemini's `FunctionDeclaration`; wrapped into `{"type": "function", "function": {...}}` for Chat Completions and Ollama.
- `parameters` goes through the existing schema pipeline (`inline_defs`, etc.). Gemini receives it via `parameters_json_schema`, as raw JSON Schema; `build_schema_from_json` is not used because it supports only a subset of types.
- On the Responses API, `strict` is sent as `False`: the field is required there, and strict mode makes every property required, which conflicts with ordinary functions that have defaulted parameters. Chat Completions, where the field is optional, gets none, so compatible servers that don't know it are not affected.

### Requested calls: `Response.tool_calls`

```python
@dataclass
class ToolCall:
    id: str                             # provider's id; generated locally when absent (Ollama, some Gemini)
    name: str
    arguments: dict                     # always a dict; OpenAI's JSON string is parsed here
    raw_arguments: Optional[str] = None # kept when parsing failed, for retry and diagnostics
```

`Response.tool_calls` defaults to an empty list. Every call gets an `id` so calls and results pair up the same way on every provider; for Ollama, which has no id, the conversion matches by `tool_name` instead.

### Message shape

```python
{"role": "assistant", "content": "", "tool_calls": [{"id": ..., "name": ..., "arguments": {...}}],
 "provider_data": {"api": "gemini", ...}}
{"role": "tool", "tool_call_id": "...", "name": "get_weather", "content": "<result as str>"}
```

- `content` stays a string (possibly empty), for the same reason as the `images` key (see `llm7shi/image.md`): validation, parameter display, XML serialization and `Client`'s history all assume a string.
- `is_openai_messages()` accepts the `tool` role and the new keys, and rejects them in the wrong place (e.g. `tool_calls` on a user message), consistent with how `images` is validated.
- Each provider path converts these per the survey table: Gemini into `function_call`/`function_response` parts, Responses into `function_call`/`function_call_output` items, Chat Completions and Ollama into their native `tool_calls`/`role="tool"` messages.

### `provider_data` for opaque state

The opaque state from the survey is stored in one assistant-message key, `provider_data`, tagged with the API that produced it: `gemini`, `openai-responses` or `ollama`. The tag names the transport rather than the vendor (an earlier draft used the vendor), because one `openai:` prefix can go through either OpenAI API and only the Responses API has reasoning items. When the history is sent through the same API the state is replayed (thought signatures onto the `function_call` parts, reasoning items before the `function_call` items, `thinking` onto the Ollama message); for any other it is dropped silently. Keeping history portable across models is an existing llm7shi capability (one `Client` history, different `model`), so foreign state must never cause an error. Bytes are stored Base64-encoded so the history stays JSON- and XML-friendly.

Dropping is not enough in one direction: Gemini rejects function calls without a signature, so tool calls that came from another provider (or whose `provider_data` was lost) would make the next Gemini request fail. When converting such a model turn for Gemini, the conversion puts the documented placeholder `skip_thought_signature_validator` on its first `function_call` part, where the model itself puts the real signature. The value is the literal string in the JSON request; the SDK urlsafe-Base64-encodes `bytes`, so it is passed as `base64.urlsafe_b64decode("skip_thought_signature_validator")`.

### Streaming

Two new `StreamGenerator` hooks, parallel to `extract_usage(chunks)`, run on the recorded chunks after the stream ends, so `process_chunk()` is unchanged: `extract_tool_calls(chunks)` collects the calls, and `extract_provider_data(chunks, tool_calls)` the opaque state, only when there are calls. The calls are read as follows:

- Gemini and Ollama: read whole calls from the chunks.
- Chat Completions: concatenate `delta.tool_calls` fragments per `index`.
- Responses: read `function_call` items from `response.output_item.done`.

Tool arguments are excluded from repetition detection and `max_length`, which apply to text. Each call is printed as one line, e.g. `🔧 get_weather({"city": "Tokyo"})`, alongside the existing 🤔/💡 convention. A response of calls only skips the newline `StreamProcessor` otherwise prints for empty output, which left two blank lines before the 🔧 lines in the first runs.

### `Client` API

The base model is the plain harness loop: the response carries the model's tool calls, the caller executes them, and the results go back attached to the history (the shape described in the article "LLM を制御するハーネスの初歩", `zenn/articles/20260310-llm-harness.md`). `Client` provides only the pieces of that loop that are provider-specific or easy to get wrong; the loop itself is the caller's.

```python
def bash(command: str) -> str:
    """Run a shell command."""
    ...  # asks the user before running, as the harness decides

handlers = {"bash": bash}
client = Client(model="google:", tools=[bash])

resp = client("List the Python files here.")
while resp.tool_calls:
    for call in resp.tool_calls:
        client.add_tool_result(call, handlers[call.name](**call.arguments))
    resp = client()   # sends the history back, no new prompt
print(resp.text)
```

- `tools` is a constructor argument, since tools are session-wide (`__call__` takes only turn-specific arguments). `client.tools` can be reassigned later. Entries are only definitions; passing a callable does not make `Client` run it.
  - **Callable**: `name` from `__name__`; the whole docstring becomes `description` (as `google-genai` does), with no Google-style `Args:` parsing; parameters from a model built with `pydantic.create_model()` over the signature, so `Annotated[str, Field(description=...)]` works for per-parameter descriptions.
  - **Flat dict**: the low-level form, passed through.
  - **Pydantic model**: the argument type, named after the class.
  - **Arguments are not marshalled.** A parameter typed with a Pydantic model becomes a nested object in the schema, but `call.arguments` holds only the dicts parsed from the JSON, so `handler(**call.arguments)` passes a dict where the signature says a model. Converting them would take a layer that calls the function, which `Client` does not have. The caller converts instead: `Model.model_validate(call.arguments)` for a model tool, or `pydantic.validate_call` on a callable. Checked: `tool_definition()` reads the same name, docstring and parameters through the decorator, and a call then gets `Location(city='Tokyo', ...)`. A mismatch raises `ValidationError`, which, returned as the result, lets the model correct its arguments.
- **A response with calls**: `Client` appends the assistant message (with `tool_calls` and `provider_data`) to `history` and returns the `Response`; `resp.tool_calls` is what the caller has to answer.
- **`add_tool_result(call, result)`** appends a `tool` message. A `str` is sent as-is, anything else as `json.dumps(result, default=str)`, and an `Exception` instance as `Error: ...`, so a failing or declined call is just a result the model can act on.
- **`client()` without a prompt** sends the history as it is. `prompt` became optional for this, a backward-compatible change.
- **History check before sending**: OpenAI and Gemini reject a call without a matching result, and a user message between a call and its result breaks the pairing. So a request whose history still has unanswered calls raises `ValueError` before anything is sent, whether it carries a new prompt or not.
- **State lives in `history` only.** There is no separate paused state: a turn waiting on tool results is just a history ending in calls, so `to_xml()`/`load_xml()` (which round-trip `tool_calls`, `tool` messages and `provider_data`) let a harness stop and resume across a process restart, and `copy()` needs nothing new.
- **`keep_history=False`** cannot carry a tool loop, which spans several calls through the history. A request that returns calls still returns them, since one call can serve as a structured decision; only continuing (`add_tool_result()`, or a call without a prompt) raises `ValueError`. The draft raised as soon as calls came back, which wasted that generation; rejecting `tools` at construction would have forbidden the single-request use.
- **Quality retries** stay per call. Since `Client` never executes tools, retrying can never re-run one. `should_retry()` changes accordingly:
  - A response with `tool_calls` is not an "empty reply".
  - Unparseable arguments (`raw_arguments` set) are retried as `invalid tool arguments`.
- **Tools and a schema are never sent together** (see Open Points). A call with a schema leaves the tools out, so a structured answer after a loop is one more call, e.g. `client("Answer in the given format.", schema=...)`; the prompt keeps the request from ending on the assistant's answer. Dropping rather than raising, because the tools are session-wide and raising would force reassigning `client.tools` around every schema call. `generate_with_schema()` rejects the combination with `ValueError`.

## Out of Scope for the First Version

- **An automatic loop helper** (pass the handlers, `Client` runs the loop to the end). Deferred until a harness showed whether it is worth adding. That harness is `llm7shi chat --bash`, an experimental `bash` tool that asks before each command (see `llm7shi/cli/chat.md`); it was tried on `ollama:qwen3.5:4b`. It and `examples/tools.py` share only the four-line loop, while what differs between them is the policy a helper would have to take as parameters: approval (with a reason sent back on decline), a round limit, showing the output, validating the arguments, and whether an error mid-loop ends the turn or propagates. So no helper was added. Choosing the function by name and turning errors into results is the only shared part, left until a third caller needs it.
- `tool_choice` (auto/none/required/a named tool) and `parallel_tool_calls`.
- Built-in provider tools (Google Search, code execution, ...), MCP, and async/parallel execution.

## Open Points

1. ~~`provider_data` on the Responses API~~ **Implemented.** It is required for Gemini (see results); for the Responses API it is optional, since replaying encrypted reasoning costs one `include` value and about 1.7 KB of history per round and helps only quality. It went into the first version because the mechanism exists for Gemini anyway, with the `include` sent only when tools are, so requests without tools are unchanged.
2. ~~Whether manual mode belongs in the first version~~ **Decided: manual is the base, and the only mode in the first version** (see `Client` API). An earlier draft made an automatic loop the default and bolted manual mode on as a pause/resume with its own paused state; that state could not be saved by `to_xml()` and needed rules of its own. Keeping all loop state in `history` removed both problems.
3. ~~`tools` together with `schema`~~ **Decided: mutually exclusive.** On Gemini, a schema sent while tools are still declared kept the model calling the tool and it never answered; dropping the tools fixed it. Sending both every round works on OpenAI and Ollama, but special-casing Gemini would make behavior vary by provider, so the two are never sent together anywhere. The first implementation did this automatically: a tools round that returned no calls had its free-text answer discarded and was followed by a schema request without the tools. It was replaced by plain exclusivity, since the request count is the same either way (the structured answer always takes one more request after the last tool round), and exclusivity drops the hidden discard and the phase switching in `Client`, while the free-text answer stays in the history as an ordinary turn.
4. ~~Remaining real-API check: llama.cpp fragment streaming~~ **Done** (see results).
5. **Found in the implementation runs: real OpenAI on Chat Completions** (`--completions`) rejects tools with the model's default reasoning (`400`: "Function tools with reasoning_effort are not supported for gpt-5.6-luna in /v1/chat/completions"). Since llm7shi sends no effort by default, the model's own default applied; with tools, `reasoning_effort="none"` is now sent unless one is given. Tools together with reasoning on real OpenAI therefore need the Responses API, the default path.

## Verification Scripts (Before Implementation)

Raw-SDK scripts for the checks above, in [20261022-tool-calling/](20261022-tool-calling/). Each runs the same two-city weather loop, so parallel calls show up too:

| Script | Checks | Decides |
|---|---|---|
| `check_gemini_signature.py` | Loop with `thought_signature` kept / stripped / replaced by the documented validator-skip value; which streamed parts carry calls, ids and signatures | Whether `provider_data` is required for Gemini |
| `check_openai_reasoning.py` | `store=False` loop replaying encrypted reasoning / no reasoning / reasoning without encrypted content; streamed argument deltas and output items | Whether `include=["reasoning.encrypted_content"]` is needed in the first version |
| `check_schema_tools.py` | Schema sent every round / only after results / after results with the tools dropped, on Gemini, Responses and Ollama | Open point 3 |
| `check_completions_stream.py` | `delta.tool_calls` fragments per vendor (any `OPENAI_COMPATIBLE_VENDORS` entry or llama.cpp) and the `role="tool"` round trip | How `extract_tool_calls()` reassembles Chat Completions calls |
| `check_ollama_thinking.py` | Streamed `tool_calls` shape (and any id), loop with and without `thinking` passed back | Whether Ollama's `thinking` goes into `provider_data` |

## Verification Results (2026-10-22)

### Raw-SDK scripts (before implementation)

**Gemini** (`gemini-3.8-flash`): both cities were requested in one turn as two `function_call` parts, each with an id (`call_1633132`, ...). Only the first part carried a `thought_signature` (371 bytes). Replaying the turn as returned or with the placeholder signature led to a final answer; stripping the signature failed with `400 INVALID_ARGUMENT`. So `provider_data` is required, and foreign tool calls need the placeholder.

**OpenAI Responses** (`gpt-5.6-luna`, effort `medium`): both calls came in one response, each as a single `function_call_arguments.delta` with the complete arguments, followed by `output_item.done`. `function_call` items replayed without their item id worked under `store=False`. With the plain two-city prompt the model used 0 reasoning tokens and produced no reasoning item, so the script now hides the cities behind anagrams. With effort `high` it then produced one reasoning item (1676 characters of encrypted content, one summary) before three parallel calls. All three replay modes reached a final answer without error, including the reasoning item replayed by id without encrypted content. Round-2 reasoning tokens (36 / 49 / 27) showed no clear pattern. In that run the stub returned the same temperature for all three cities, which made the answers ties but does not affect whether the requests were accepted; the stub has since been fixed.

**Schema with tools**:

| Provider | Schema every round | Schema after results only | Schema after results, tools dropped |
|---|---|---|---|
| Gemini (`gemini-3.8-flash`) | Called the tool again every round; no answer within 4 rounds | Same | Valid JSON in round 2 |
| OpenAI (`gpt-5.6-luna`) | Tools called in round 1, valid JSON in round 2 | Same | Not run |
| Ollama (`qwen3.5:4b`) | Tools called in round 1, valid JSON in round 2 | Same | Not run |

The schema did not stop any provider from calling the tool in the first round. On Gemini, a schema sent while the tools were still declared kept the model calling the tool (reproduced in two runs); without the tools it answered with valid JSON.

**Chat Completions** (OpenRouter, `minimax/minimax-m3.1-flash:free`): each call's first fragment carried `index`, `id` and `name` with empty arguments; the arguments followed in a later fragment with `id`/`name` unset. Concatenating per `index` rebuilt both calls, and the `role="tool"` round trip produced the final answer.

**Chat Completions** (llama.cpp, `MAI-Code-1.1-Flash-Q2-XS`): finer-grained than OpenRouter. The first fragment carried `index`, a server-generated `id` (32 random characters) and `name` together with the first piece of the arguments (`{`), and the rest followed token by token with `id`/`name` unset. The model called one city per round, never in parallel. The same per-`index` concatenation rebuilt each call, and the loop reached the final answer in round 3. The arguments' whitespace differed between rounds (`{"city":"Tokyo"}` vs. `{"city": "Paris"}`), so they must be compared parsed, never as strings.

**Ollama** (`gpt-oss:20b`): one call per round (Tokyo, then Paris), never parallel. Each call arrived whole in one chunk, with no id. Passing `thinking` back or not made no visible difference and neither errored; since the replay mechanism exists anyway for the other vendors, keeping it costs little.

### Implementation (`examples/tools.py`)

The example asks which of Tokyo, Paris and Cairo is warmest, with a stub `get_weather` returning distinct temperatures (18 / 14 / 31 °C), and prints the XML history at the end. Every run reached the correct answer (Cairo):

| Model | Calls | Notes |
|---|---|---|
| `google:` (`gemma-4-26b-a4b-it`) | 3 parallel, round 1 | Ids from the model; one signature on the first call stored in `provider_data` and accepted in round 2 |
| `openai:` (`gpt-5.6-luna`, Responses API) | 3 parallel, round 1 | `include` accepted; one reasoning item with encrypted content stored and replayed |
| `openai: --completions` | 3 parallel, round 1 | Failed with the 400 in open point 5 until `reasoning_effort="none"` was sent; then passed |
| `openrouter:minimax/minimax-m3.1-flash:free` | 3 parallel, round 1 | Text alongside the calls ("I'll check ..."), kept as the call turn's `content` |
| `ollama:` (`qwen3.5:4b`) | 3 parallel, round 1 | Generated ids; `thinking` stored in `provider_data` |
| `llama.cpp:MAI-Code-1.1-Flash-Q2-XS` | 1 per round, 3 rounds | Server-generated ids; fragments concatenated as in the raw-SDK run |

The XML histories round-tripped the calls, results and `provider_data`. An earlier `--schema` option of the example also confirmed the first implementation of open point 3 on Gemini (tool round, discarded free-text round, then valid JSON); it was removed with the switch to exclusivity, since a schema request after the loop is just two existing features combined.
