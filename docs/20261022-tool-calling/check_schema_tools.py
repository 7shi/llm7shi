"""Check whether tools and structured output (a JSON schema) can be combined.

For each provider, runs the two-city weather loop in two ways:
  - every: the schema is sent on every round, together with the tools
  - final: the tools-only rounds first, the schema added once results are sent back
  - notools: like final, but the tools are also dropped once results are sent back
             (on Gemini, a schema with tools kept the model calling the tool forever)

and reports, per round, whether the request was accepted, whether the model
called the tool or answered directly (a schema on the first round may make it
skip the tool), and whether the final text parses as JSON. This decides
whether Client can simply send the schema on every round.

Usage (from the llm7shi repo; GEMINI_API_KEY / OPENAI_API_KEY set, Ollama running, as needed):
  uv run python docs/20261022-tool-calling/check_schema_tools.py [-p google] [-p openai] [-p ollama]
      [--google-model gemini-3.8-flash] [--openai-model gpt-5.6-luna] [--ollama-model qwen3.5:4b]
"""

import argparse
import json
import os

PROMPT = ("What's the weather in Tokyo and Paris right now? "
          "Use the get_weather tool for each city, then answer with the result.")
MAX_ROUNDS = 4

PARAMETERS = {
    "type": "object",
    "properties": {"city": {"type": "string", "description": "City name"}},
    "required": ["city"],
}
# reasoning first so the model thinks before filling the values; additionalProperties
# false everywhere because OpenAI's strict structured output requires it
SCHEMA = {
    "type": "object",
    "properties": {
        "reasoning": {"type": "string"},
        "cities": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "city": {"type": "string"},
                    "condition": {"type": "string"},
                    "temp_c": {"type": "integer"},
                },
                "required": ["city", "condition", "temp_c"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["reasoning", "cities"],
    "additionalProperties": False,
}

parser = argparse.ArgumentParser()
parser.add_argument("-p", "--provider", action="append", choices=["google", "openai", "ollama"],
                    help="provider (repeatable, default: all)")
parser.add_argument("--mode", action="append", choices=["every", "final", "notools"],
                    help="mode (repeatable, default: all)")
parser.add_argument("--google-model", default="gemini-3.8-flash")
parser.add_argument("--openai-model", default="gpt-5.6-luna")
parser.add_argument("--ollama-model", default="qwen3.5:4b")
args = parser.parse_args()
providers = args.provider or ["google", "openai", "ollama"]
modes = args.mode or ["every", "final", "notools"]


def run_tool(name, call_args):
    return {"city": call_args.get("city"), "condition": "sunny", "temp_c": 22}


class Google:
    """Each round returns (calls as (id, name, args), text); history kept in self.contents."""

    def __init__(self):
        from google import genai
        from google.genai import types
        self.types = types
        self.client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
        self.model = args.google_model
        self.contents = [types.Content(role="user", parts=[types.Part(text=PROMPT)])]

    def request(self, with_schema, with_tools):
        types = self.types
        config = types.GenerateContentConfig(
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        if with_tools:
            config.tools = [types.Tool(function_declarations=[types.FunctionDeclaration(
                name="get_weather", description="Get the current weather for a city.",
                parameters_json_schema=PARAMETERS)])]
        if with_schema:
            config.response_mime_type = "application/json"
            config.response_json_schema = SCHEMA
        parts = []
        for chunk in self.client.models.generate_content_stream(model=self.model, contents=self.contents, config=config):
            if chunk.candidates and chunk.candidates[0].content and chunk.candidates[0].content.parts:
                parts.extend(chunk.candidates[0].content.parts)
        self.contents.append(types.Content(role="model", parts=parts))
        calls = [(p.function_call.id, p.function_call.name, p.function_call.args or {}) for p in parts if p.function_call]
        text = "".join(p.text for p in parts if p.text and not p.thought)
        return calls, text

    def send_results(self, results):
        types = self.types
        self.contents.append(types.Content(role="user", parts=[
            types.Part(function_response=types.FunctionResponse(id=call_id, name=name, response={"result": result}))
            for call_id, name, result in results
        ]))


class OpenAIResponses:
    def __init__(self):
        from openai import OpenAI
        self.client = OpenAI()
        self.model = args.openai_model
        self.input_items = [{"role": "user", "content": [{"type": "input_text", "text": PROMPT}]}]

    def request(self, with_schema, with_tools):
        kwargs = {}
        if with_schema:
            kwargs["text"] = {"format": {"type": "json_schema", "name": "weather", "schema": SCHEMA, "strict": True}}
        if with_tools:
            kwargs["tools"] = [{"type": "function", "name": "get_weather", "description": "Get the current weather for a city.",
                                "parameters": PARAMETERS, "strict": False}]
        stream = self.client.responses.create(
            model=self.model, input=self.input_items, store=False, stream=True,
            include=["reasoning.encrypted_content"],
            **kwargs,
        )
        calls, text = [], ""
        for event in stream:
            if event.type == "response.output_text.delta":
                text += event.delta
            elif event.type == "response.output_item.done":
                item = event.item
                if item.type == "reasoning":
                    self.input_items.append(item.model_dump(exclude_none=True))
                elif item.type == "function_call":
                    self.input_items.append({"type": "function_call", "call_id": item.call_id,
                                             "name": item.name, "arguments": item.arguments})
                    calls.append((item.call_id, item.name, json.loads(item.arguments)))
        return calls, text

    def send_results(self, results):
        for call_id, name, result in results:
            self.input_items.append({"type": "function_call_output", "call_id": call_id, "output": json.dumps(result)})


class Ollama:
    def __init__(self):
        import ollama
        self.client = ollama.Client()
        self.model = args.ollama_model
        self.messages = [{"role": "user", "content": PROMPT}]

    def request(self, with_schema, with_tools):
        kwargs = {"format": SCHEMA} if with_schema else {}
        if with_tools:
            kwargs["tools"] = [{
                "type": "function",
                "function": {"name": "get_weather", "description": "Get the current weather for a city.",
                             "parameters": PARAMETERS},
            }]
        calls, text = [], ""
        for chunk in self.client.chat(model=self.model, messages=self.messages, stream=True, **kwargs):
            text += chunk.message.content or ""
            for tc in chunk.message.tool_calls or []:
                calls.append((None, tc.function.name, dict(tc.function.arguments)))
        self.messages.append({"role": "assistant", "content": text,
                              "tool_calls": [{"function": {"name": n, "arguments": a}} for _, n, a in calls]})
        return calls, text

    def send_results(self, results):
        for _, name, result in results:
            self.messages.append({"role": "tool", "tool_name": name, "content": json.dumps(result)})


def run_loop(provider_class, mode):
    session = provider_class()
    results_sent = False
    for round_no in range(1, MAX_ROUNDS + 1):
        with_schema = mode == "every" or results_sent
        with_tools = not (mode == "notools" and results_sent)
        label = (f"  [{mode}] round {round_no} "
                 f"(schema={'on' if with_schema else 'off'}, tools={'on' if with_tools else 'off'})")
        try:
            calls, text = session.request(with_schema, with_tools)
        except Exception as e:
            print(f"{label}: error: {e}")
            return
        if calls:
            print(f"{label}: {len(calls)} call(s): {[(n, a) for _, n, a in calls]}")
            session.send_results([(call_id, name, run_tool(name, a)) for call_id, name, a in calls])
            results_sent = True
            continue
        try:
            json.loads(text)
            verdict = "valid JSON"
        except json.JSONDecodeError:
            verdict = "not JSON"
        skipped = "" if results_sent else " (answered without calling the tool)"
        print(f"{label}: final answer, {verdict}{skipped}: {text.strip()[:200]!r}")
        return
    print(f"  [{mode}] stopped after {MAX_ROUNDS} rounds")


classes = {"google": Google, "openai": OpenAIResponses, "ollama": Ollama}
for name in providers:
    provider_class = classes[name]
    print(f"=== {name} ===")
    for mode in modes:
        run_loop(provider_class, mode)
