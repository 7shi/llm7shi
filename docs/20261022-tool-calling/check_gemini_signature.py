"""Check how Gemini behaves when a tool loop's thought_signature is dropped.

Runs the same two-city weather loop (raw google-genai, streaming, AFC off)
with the model's function-call contents replayed in three ways:
  - keep:  as returned, thought_signature included
  - strip: thought_signature removed from every part
  - dummy: thought_signature replaced by Google's documented validator-skip value

The first request of each run also reports what streaming delivers: which
parts carry a function_call, whether it has an id, and which parts carry a
thought_signature (only the first call of a parallel batch is expected to).

Usage (from the llm7shi repo, GEMINI_API_KEY set):
  uv run python docs/20261022-tool-calling/check_gemini_signature.py [-m gemini-3.8-flash] [-m gemini-2.5-flash]
"""

import argparse
import base64
import os

from google import genai
from google.genai import types

PROMPT = ("What's the weather in Tokyo and Paris right now? "
          "Use the get_weather tool for each city, then answer in one sentence.")
MAX_ROUNDS = 4
# documented as the literal JSON value; the SDK urlsafe-base64-encodes bytes, so decode it first
DUMMY_SIGNATURE = base64.urlsafe_b64decode("skip_thought_signature_validator")

parser = argparse.ArgumentParser()
parser.add_argument("-m", "--model", action="append", help="Gemini model (repeatable)")
args = parser.parse_args()
models = args.model or ["gemini-3.8-flash"]

client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

get_weather = types.FunctionDeclaration(
    name="get_weather",
    description="Get the current weather for a city.",
    parameters_json_schema={
        "type": "object",
        "properties": {"city": {"type": "string", "description": "City name"}},
        "required": ["city"],
    },
)
config = types.GenerateContentConfig(
    tools=[types.Tool(function_declarations=[get_weather])],
    automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    thinking_config=types.ThinkingConfig(include_thoughts=True),
)


def run_tool(name, call_args):
    return {"city": call_args.get("city"), "condition": "sunny", "temp_c": 22}


def stream_parts(model, contents, verbose):
    """Stream one request and return all parts of the model turn, in order."""
    parts = []
    for i, chunk in enumerate(client.models.generate_content_stream(model=model, contents=contents, config=config)):
        if not (chunk.candidates and chunk.candidates[0].content and chunk.candidates[0].content.parts):
            continue
        for part in chunk.candidates[0].content.parts:
            parts.append(part)
            if verbose:
                kind = ("function_call" if part.function_call else
                        "thought" if part.thought else
                        "text" if part.text else "other")
                detail = ""
                if part.function_call:
                    fc = part.function_call
                    detail = f" name={fc.name} id={fc.id!r} args={fc.args}"
                sig = f" signature={len(part.thought_signature)}B" if part.thought_signature else ""
                print(f"    chunk {i}: {kind}{detail}{sig}")
    return parts


def replay(parts, mode):
    if mode == "keep":
        return parts
    replaced = DUMMY_SIGNATURE if mode == "dummy" else None
    return [p.model_copy(update={"thought_signature": replaced if p.thought_signature else None}) for p in parts]


def run_loop(model, mode):
    contents = [types.Content(role="user", parts=[types.Part(text=PROMPT)])]
    for round_no in range(1, MAX_ROUNDS + 1):
        try:
            parts = stream_parts(model, contents, verbose=(round_no == 1 and mode == "keep"))
        except Exception as e:
            print(f"  [{mode}] round {round_no}: error: {e}")
            return
        calls = [p.function_call for p in parts if p.function_call]
        if not calls:
            text = "".join(p.text for p in parts if p.text and not p.thought)
            print(f"  [{mode}] round {round_no}: final answer: {text.strip()!r}")
            return
        print(f"  [{mode}] round {round_no}: {len(calls)} call(s): {[(c.name, c.args) for c in calls]}")
        contents.append(types.Content(role="model", parts=replay(parts, mode)))
        contents.append(types.Content(role="user", parts=[
            types.Part(function_response=types.FunctionResponse(
                id=c.id, name=c.name, response={"result": run_tool(c.name, c.args or {})}))
            for c in calls
        ]))
    print(f"  [{mode}] stopped after {MAX_ROUNDS} rounds")


for model in models:
    print(f"=== {model} ===")
    for mode in ["keep", "strip", "dummy"]:
        run_loop(model, mode)
