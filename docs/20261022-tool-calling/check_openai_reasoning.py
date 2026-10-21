"""Check what a Responses API tool loop needs replayed under store=False.

Runs a three-city weather loop (raw openai SDK, streaming, store=False,
as llm7shi sends it) with the model's output replayed in three ways:
  - encrypted: include=["reasoning.encrypted_content"], reasoning items replayed
               before the function_call items
  - none:      only function_call items replayed, reasoning dropped
  - as-is:     no include, reasoning items replayed without encrypted content
               (what a naive replay of the output items would send)

The first request of each run also reports the streamed events relevant to
tool calls (argument deltas and completed output items), and every round
reports reasoning tokens, to compare how much the model re-thinks without its
earlier reasoning.

Usage (from the llm7shi repo, OPENAI_API_KEY set):
  uv run python docs/20261022-tool-calling/check_openai_reasoning.py [-m gpt-5.6-luna] [-m gpt-6-luna]
"""

import argparse
import json

from openai import OpenAI

# the cities are hidden behind anagrams so the model must reason before calling:
# the plain two-city prompt drew 0 reasoning tokens, leaving no reasoning item to replay
PROMPT = ("Unscramble these anagrams of world capitals: OKYOT, SIRAP, ORICA. "
          "Use the get_weather tool for each capital, then say which one is warmest, in one sentence.")
MAX_ROUNDS = 4

parser = argparse.ArgumentParser()
parser.add_argument("-m", "--model", action="append", help="OpenAI model (repeatable)")
parser.add_argument("--effort", default="medium", help="reasoning effort")
args = parser.parse_args()
models = args.model or ["gpt-5.6-luna"]

client = OpenAI()

TOOLS = [{
    "type": "function",
    "name": "get_weather",
    "description": "Get the current weather for a city.",
    "parameters": {
        "type": "object",
        "properties": {"city": {"type": "string", "description": "City name"}},
        "required": ["city"],
    },
    "strict": False,  # required field in the Responses API; strict would force every property required
}]


def run_tool(name, call_args):
    # distinct temperatures so "which is warmest" needs the results, not a guess
    # (an earlier length-based formula gave all three 5-letter capitals the same value)
    city = call_args.get("city") or ""
    temps = {"tokyo": 18, "paris": 14, "cairo": 31}
    return {"city": city, "condition": "sunny", "temp_c": temps.get(city.lower(), 20)}


def stream_round(model, input_items, mode, verbose):
    """Stream one request; return (output items, text, reasoning tokens)."""
    kwargs = {"include": ["reasoning.encrypted_content"]} if mode == "encrypted" else {}
    stream = client.responses.create(
        model=model,
        input=input_items,
        tools=TOOLS,
        reasoning={"effort": args.effort, "summary": "auto"},
        store=False,
        stream=True,
        **kwargs,
    )
    items, text, reasoning_tokens = [], "", None
    for event in stream:
        if event.type == "response.output_text.delta":
            text += event.delta
        elif event.type == "response.function_call_arguments.delta" and verbose:
            print(f"    args delta: item={event.item_id} {event.delta!r}")
        elif event.type == "response.output_item.done":
            items.append(event.item)
            if verbose:
                item = event.item
                if item.type == "function_call":
                    print(f"    item done: function_call call_id={item.call_id} name={item.name} args={item.arguments}")
                elif item.type == "reasoning":
                    enc = len(item.encrypted_content) if item.encrypted_content else None
                    print(f"    item done: reasoning id={item.id} encrypted_content={enc} summaries={len(item.summary)}")
                else:
                    print(f"    item done: {item.type}")
        elif event.type == "response.completed" and event.response.usage:
            details = event.response.usage.output_tokens_details
            reasoning_tokens = details.reasoning_tokens if details else None
    return items, text, reasoning_tokens


def replay(items, mode):
    replayed = []
    for item in items:
        if item.type == "reasoning" and mode != "none":
            replayed.append(item.model_dump(exclude_none=True))
        elif item.type == "function_call":
            # no item id: with store=False there is no stored item for it to refer to
            replayed.append({"type": "function_call", "call_id": item.call_id,
                             "name": item.name, "arguments": item.arguments})
    return replayed


def run_loop(model, mode):
    input_items = [{"role": "user", "content": [{"type": "input_text", "text": PROMPT}]}]
    for round_no in range(1, MAX_ROUNDS + 1):
        try:
            items, text, reasoning_tokens = stream_round(
                model, input_items, mode, verbose=(round_no == 1 and mode == "encrypted"))
        except Exception as e:
            print(f"  [{mode}] round {round_no}: error: {e}")
            return
        calls = [item for item in items if item.type == "function_call"]
        if not calls:
            print(f"  [{mode}] round {round_no}: reasoning={reasoning_tokens} final answer: {text.strip()!r}")
            return
        print(f"  [{mode}] round {round_no}: reasoning={reasoning_tokens} "
              f"{len(calls)} call(s): {[(c.name, c.arguments) for c in calls]}")
        input_items += replay(items, mode)
        for c in calls:
            result = run_tool(c.name, json.loads(c.arguments))
            input_items.append({"type": "function_call_output", "call_id": c.call_id, "output": json.dumps(result)})
    print(f"  [{mode}] stopped after {MAX_ROUNDS} rounds")


for model in models:
    print(f"=== {model} ===")
    for mode in ["encrypted", "none", "as-is"]:
        run_loop(model, mode)
