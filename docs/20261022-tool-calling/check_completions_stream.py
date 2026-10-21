"""Check how Chat Completions endpoints stream tool calls, and that the loop round-trips.

Prints every `delta.tool_calls` fragment (index, id, name, arguments piece) as
it arrives, the calls reassembled per index, and then sends the results back
as `role="tool"` messages until the model answers. Endpoints differ in whether
a call arrives whole or in pieces, and in which fragment carries the id/name,
which is what the planned `extract_tool_calls()` has to reassemble.

The endpoint comes from llm7shi's vendor table (base_url and api_key_env), so
this runs against any OpenAI-compatible vendor llm7shi knows, plus llama.cpp.

Usage (from the llm7shi repo, the vendor's API key set):
  uv run python docs/20261022-tool-calling/check_completions_stream.py -v openrouter [-m MODEL]
  uv run python docs/20261022-tool-calling/check_completions_stream.py -v llama.cpp [--base-url http://localhost:8080/v1]
"""

import argparse
import json
import os

from openai import OpenAI

from llm7shi.compat import OPENAI_COMPATIBLE_VENDORS

PROMPT = ("What's the weather in Tokyo and Paris right now? "
          "Use the get_weather tool for each city, then answer in one sentence.")
MAX_ROUNDS = 4

parser = argparse.ArgumentParser()
parser.add_argument("-v", "--vendor", required=True, help=f"llama.cpp or one of {', '.join(OPENAI_COMPATIBLE_VENDORS)}")
parser.add_argument("-m", "--model", help="model (default: the vendor's default_model)")
parser.add_argument("--base-url", help="override the vendor's base_url")
args = parser.parse_args()

if args.vendor == "llama.cpp":
    base_url = args.base_url or "http://localhost:8080/v1"
    client = OpenAI(base_url=base_url, api_key="not-needed")
    model = args.model or "local"
    send_stream_options = True
else:
    vendor = OPENAI_COMPATIBLE_VENDORS[args.vendor]
    client = OpenAI(base_url=args.base_url or vendor["base_url"], api_key=os.environ[vendor["api_key_env"]])
    model = args.model or vendor["default_model"]
    send_stream_options = vendor.get("send_stream_options", True)

TOOLS = [{
    "type": "function",
    "function": {
        "name": "get_weather",
        "description": "Get the current weather for a city.",
        "parameters": {
            "type": "object",
            "properties": {"city": {"type": "string", "description": "City name"}},
            "required": ["city"],
        },
    },
}]


def run_tool(name, call_args):
    return {"city": call_args.get("city"), "condition": "sunny", "temp_c": 22}


def stream_round(messages, verbose):
    """Stream one request; return (text, calls reassembled by index)."""
    stream_options = {"stream_options": {"include_usage": True}} if send_stream_options else {}
    stream = client.chat.completions.create(model=model, messages=messages, tools=TOOLS, stream=True, **stream_options)
    text, calls = "", {}
    for i, chunk in enumerate(stream):
        if not chunk.choices:
            continue
        delta = chunk.choices[0].delta
        text += delta.content or ""
        for tc in delta.tool_calls or []:
            name = tc.function.name if tc.function else None
            piece = tc.function.arguments if tc.function else None
            if verbose:
                print(f"    chunk {i}: index={tc.index} id={tc.id!r} name={name!r} args={piece!r}")
            call = calls.setdefault(tc.index, {"id": None, "name": "", "arguments": ""})
            call["id"] = call["id"] or tc.id
            call["name"] += name or ""
            call["arguments"] += piece or ""
    return text, [calls[k] for k in sorted(calls)]


messages = [{"role": "user", "content": PROMPT}]
print(f"=== {args.vendor}: {model} ===")
for round_no in range(1, MAX_ROUNDS + 1):
    text, calls = stream_round(messages, verbose=True)
    if not calls:
        print(f"  round {round_no}: final answer: {text.strip()!r}")
        break
    print(f"  round {round_no}: reassembled: {calls}")
    messages.append({
        "role": "assistant",
        "content": text or None,
        "tool_calls": [{"id": c["id"], "type": "function",
                        "function": {"name": c["name"], "arguments": c["arguments"]}} for c in calls],
    })
    for c in calls:
        try:
            call_args = json.loads(c["arguments"] or "{}")
        except json.JSONDecodeError as e:
            print(f"  round {round_no}: unparseable arguments {c['arguments']!r}: {e}")
            call_args = {}
        messages.append({"role": "tool", "tool_call_id": c["id"], "content": json.dumps(run_tool(c["name"], call_args))})
else:
    print(f"  stopped after {MAX_ROUNDS} rounds")
