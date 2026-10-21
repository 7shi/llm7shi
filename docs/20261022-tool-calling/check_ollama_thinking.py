"""Check how Ollama streams tool calls, and whether passing `thinking` back matters.

Prints every streamed chunk that carries tool_calls (whole calls or pieces,
and whatever extra fields such as an id the server sends), then runs the
two-city weather loop twice:
  - with:    the assistant message keeps its `thinking`
  - without: `thinking` dropped, as llm7shi's history does today

Neither variant is expected to error; compare the final answers and the
eval_count of each round.

Usage (from the llm7shi repo, Ollama running):
  uv run python docs/20261022-tool-calling/check_ollama_thinking.py [-m qwen3.5:4b] [-m gpt-oss:20b]
"""

import argparse
import json

import ollama

PROMPT = ("What's the weather in Tokyo and Paris right now? "
          "Use the get_weather tool for each city, then answer in one sentence.")
MAX_ROUNDS = 4

parser = argparse.ArgumentParser()
parser.add_argument("-m", "--model", action="append", help="Ollama model (repeatable)")
args = parser.parse_args()
models = args.model or ["qwen3.5:4b"]

client = ollama.Client()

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


def stream_round(model, messages, verbose):
    """Stream one request; return (thinking, text, tool calls, eval_count)."""
    thinking, text, calls, eval_count = "", "", [], None
    for i, chunk in enumerate(client.chat(model=model, messages=messages, tools=TOOLS, think=True, stream=True)):
        thinking += chunk.message.thinking or ""
        text += chunk.message.content or ""
        if chunk.message.tool_calls:
            if verbose:
                # model_dump shows any field the server adds beyond the SDK's types (e.g. an id)
                print(f"    chunk {i}: tool_calls={[tc.model_dump() for tc in chunk.message.tool_calls]}")
            calls.extend(chunk.message.tool_calls)
        if chunk.done:
            eval_count = chunk.eval_count
    return thinking, text, calls, eval_count


def run_loop(model, mode):
    messages = [{"role": "user", "content": PROMPT}]
    for round_no in range(1, MAX_ROUNDS + 1):
        try:
            thinking, text, calls, eval_count = stream_round(
                model, messages, verbose=(round_no == 1 and mode == "with"))
        except Exception as e:
            print(f"  [{mode}] round {round_no}: error: {e}")
            return
        if not calls:
            print(f"  [{mode}] round {round_no}: eval={eval_count} thinking={len(thinking)} chars "
                  f"final answer: {text.strip()!r}")
            return
        print(f"  [{mode}] round {round_no}: eval={eval_count} thinking={len(thinking)} chars "
              f"{len(calls)} call(s): {[(c.function.name, dict(c.function.arguments)) for c in calls]}")
        assistant = {"role": "assistant", "content": text,
                     "tool_calls": [{"function": {"name": c.function.name, "arguments": dict(c.function.arguments)}}
                                    for c in calls]}
        if mode == "with":
            assistant["thinking"] = thinking
        messages.append(assistant)
        for c in calls:
            result = run_tool(c.function.name, c.function.arguments)
            messages.append({"role": "tool", "tool_name": c.function.name, "content": json.dumps(result)})
    print(f"  [{mode}] stopped after {MAX_ROUNDS} rounds")


for model in models:
    print(f"=== {model} ===")
    for mode in ["with", "without"]:
        run_loop(model, mode)
