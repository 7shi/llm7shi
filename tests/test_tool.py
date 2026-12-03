"""
Tests for tool calling across the layers.

Covers definition normalization (tool.py), the history checks and message
validation, each provider's extraction of calls from stream chunks and its
conversion of calls/results in the history, the stream hook, XML round trips
and Client's manual loop. Chunks are built from the real SDK types where they
are cheap to construct, so the attribute access matches what streaming
delivers; nothing is sent to an API.
"""

import base64
import io
import json
from types import SimpleNamespace
from typing import Annotated
from unittest.mock import MagicMock, patch

import pytest
from google.genai import types
from ollama import ChatResponse, Message
from openai.types.responses import ResponseFunctionToolCall, ResponseReasoningItem
from pydantic import BaseModel, Field

from llm7shi.client import Client
from llm7shi.compat import generate_with_schema
from llm7shi.gemini import GeminiStreamGenerator, tools_to_gemini
from llm7shi.ollama import OllamaStreamGenerator, _to_ollama_message
from llm7shi.openai import (
    OpenAIResponsesStreamGenerator, OpenAIStreamGenerator, generate_content,
    _messages_to_chat_messages, _messages_to_responses_input,
)
from llm7shi.response import Response, ToolCall
from llm7shi.stream import StreamGenerator
from llm7shi.tool import (
    check_tool_results, parse_tool_arguments, tool_definition, tool_definitions, tool_result_content,
)
from llm7shi.usage import Usage
from llm7shi.utils import GEMINI_DUMMY_SIGNATURE, do_show_params, is_openai_messages, openai_messages_to_contents
from llm7shi.xml import messages_to_xml, xml_to_messages, xml_to_str
from xml.dom.minidom import parseString


WEATHER = {
    "name": "get_weather",
    "description": "Get the current weather for a city.",
    "parameters": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]},
}


def call_turn(*calls, provider_data=None, content=""):
    msg = {"role": "assistant", "content": content,
           "tool_calls": [{"id": i, "name": "get_weather", "arguments": {"city": c}} for i, c in calls]}
    if provider_data is not None:
        msg["provider_data"] = provider_data
    return msg


def result(call_id, content="sunny"):
    return {"role": "tool", "tool_call_id": call_id, "name": "get_weather", "content": content}


# --- tool.py ---

class TestToolDefinition:
    def test_callable(self):
        def get_weather(city: Annotated[str, Field(description="City name")], unit: str = "c") -> str:
            """Get the current weather.

            Returns a short report.
            """
        d = tool_definition(get_weather)
        assert d["name"] == "get_weather"
        # the whole docstring, not just its first line
        assert d["description"] == "Get the current weather.\n\nReturns a short report."
        assert d["parameters"]["properties"]["city"] == {"description": "City name", "type": "string"}
        assert d["parameters"]["properties"]["unit"] == {"default": "c", "type": "string"}
        assert d["parameters"]["required"] == ["city"]
        assert "title" not in d["parameters"]

    def test_callable_without_docstring(self):
        def ping(): pass
        assert tool_definition(ping) == {"name": "ping", "description": "",
                                         "parameters": {"properties": {}, "type": "object"}}

    def test_callable_with_varargs_rejected(self):
        def f(*args): pass
        with pytest.raises(ValueError, match="args"):
            tool_definition(f)

    def test_pydantic_model(self):
        class Search(BaseModel):
            """Search the web."""
            query: str
        d = tool_definition(Search)
        assert d["name"] == "Search"
        assert d["description"] == "Search the web."
        assert d["parameters"]["properties"] == {"query": {"type": "string"}}

    def test_pydantic_model_without_docstring_gets_no_inherited_doc(self):
        class Query(BaseModel):
            q: str
        assert tool_definition(Query)["description"] == ""

    def test_flat_dict_passes_through(self):
        assert tool_definition(WEATHER) == WEATHER

    def test_chat_completions_form_is_unwrapped(self):
        assert tool_definition({"type": "function", "function": WEATHER}) == WEATHER

    def test_dict_without_name_rejected(self):
        with pytest.raises(ValueError, match="name"):
            tool_definition({"description": "x"})

    def test_empty_list_sends_no_tools(self):
        assert tool_definitions([]) is None
        assert tool_definitions(None) is None


class TestToolResultContent:
    def test_str_as_is(self):
        assert tool_result_content("ok") == "ok"

    def test_other_values_as_json(self):
        assert tool_result_content({"temp": 18, "city": "東京"}) == '{"temp": 18, "city": "東京"}'

    def test_exception_as_error(self):
        assert tool_result_content(PermissionError("declined")) == "Error: declined"


class TestParseToolArguments:
    def test_json_object(self):
        assert parse_tool_arguments('{"city": "Tokyo"}') == ({"city": "Tokyo"}, None)

    def test_empty_means_no_arguments(self):
        assert parse_tool_arguments("") == ({}, None)
        assert parse_tool_arguments(None) == ({}, None)

    def test_invalid_kept_as_raw(self):
        assert parse_tool_arguments('{"city": ') == ({}, '{"city": ')
        assert parse_tool_arguments("[1]") == ({}, "[1]")


class TestCheckToolResults:
    def test_answered_calls_pass(self):
        check_tool_results([{"role": "user", "content": "q"}, call_turn(("a", "Tokyo"), ("b", "Paris")),
                            result("b"), result("a")])

    def test_unanswered_call_rejected(self):
        with pytest.raises(ValueError, match=r"get_weather \(b\)"):
            check_tool_results([call_turn(("a", "Tokyo"), ("b", "Paris")), result("a")])

    def test_message_between_call_and_result_rejected(self):
        with pytest.raises(ValueError, match="before index 1"):
            check_tool_results([call_turn(("a", "Tokyo")), {"role": "user", "content": "q"}, result("a")])

    def test_result_without_call_rejected(self):
        with pytest.raises(ValueError, match="no pending call"):
            check_tool_results([{"role": "user", "content": "q"}, result("a")])


# --- message validation and display ---

class TestValidation:
    def test_tool_messages_accepted(self):
        assert is_openai_messages([{"role": "user", "content": "q"},
                                   call_turn(("a", "Tokyo"), provider_data={"api": "gemini"}), result("a")])

    @pytest.mark.parametrize("msg, match", [
        ({"role": "user", "content": "q", "tool_calls": []}, "only allowed on 'assistant'"),
        ({"role": "user", "content": "q", "provider_data": {}}, "only allowed on 'assistant'"),
        ({"role": "assistant", "content": "", "tool_calls": [{"id": "a", "name": "f"}]}, "arguments"),
        ({"role": "assistant", "content": "", "provider_data": "x"}, "must be a dict"),
        ({"role": "tool", "content": "r", "name": "f"}, "tool_call_id"),
        ({"role": "assistant", "content": "", "tool_call_id": "a"}, "only allowed on 'tool'"),
    ])
    def test_misplaced_keys_rejected(self, msg, match):
        with pytest.raises(ValueError, match=match):
            is_openai_messages([msg])

    def test_show_params(self):
        out = io.StringIO()
        do_show_params([call_turn(("a", "Tokyo")), result("a", "18C")], model="m", file=out)
        text = out.getvalue()
        assert '> 🔧 get_weather({"city": "Tokyo"})' in text
        assert "> [tool: get_weather]\n> 18C" in text


# --- stream hook ---

class FakeGenerator(StreamGenerator):
    def __init__(self, calls, **kwargs):
        super().__init__(**kwargs)
        self.calls = calls

    def make_stream(self):
        return ["text"]

    def process_chunk(self, chunk, processor):
        return processor.add_text(chunk)

    def handle_error(self, e):
        return None

    def extract_tool_calls(self, chunks):
        return self.calls

    def extract_provider_data(self, chunks, tool_calls):
        return {"api": "fake"}


class TestStreamHook:
    def test_calls_and_provider_data_reach_response(self):
        out = io.StringIO()
        calls = [ToolCall("a", "get_weather", {"city": "Tokyo"})]
        resp = FakeGenerator(calls, file=out).generate()
        assert resp.tool_calls == calls
        assert resp.provider_data == {"api": "fake"}
        assert out.getvalue().endswith('\n🔧 get_weather({"city": "Tokyo"})\n')

    def test_calls_only_add_no_blank_line(self):
        # parameter display already ends with a blank line; the empty-output newline would add a second
        class CallsOnly(FakeGenerator):
            def make_stream(self):
                return []
        out = io.StringIO()
        CallsOnly([ToolCall("a", "f", {})], file=out).generate()
        assert out.getvalue() == "🔧 f({})\n"

    def test_calls_to_tool_calls_file(self):
        # a stream naming tool_calls_file (as AnswerStream does) keeps the 🔧 lines,
        # and the blank line before them, out of the answer
        out = io.StringIO()
        out.tool_calls_file = io.StringIO()
        FakeGenerator([ToolCall("a", "f", {})], file=out).generate()
        assert "🔧" not in out.getvalue()
        assert out.tool_calls_file.getvalue() == "\n🔧 f({})\n"

    def test_no_provider_data_without_calls(self):
        resp = FakeGenerator([], file=None).generate()
        assert resp.tool_calls == []
        assert resp.provider_data is None


# --- Gemini ---

def gemini_chunk(*parts):
    return types.GenerateContentResponse(candidates=[types.Candidate(content=types.Content(role="model", parts=list(parts)))])


class TestGemini:
    def test_tools_to_gemini(self):
        tool = tools_to_gemini([WEATHER])
        declaration = tool.function_declarations[0]
        assert declaration.name == "get_weather"
        assert declaration.parameters_json_schema == WEATHER["parameters"]

    def test_extract_calls_and_signatures(self):
        chunks = [
            gemini_chunk(types.Part(text="thinking", thought=True)),
            gemini_chunk(types.Part(function_call=types.FunctionCall(id="a", name="get_weather", args={"city": "Tokyo"}),
                                    thought_signature=b"sig")),
            gemini_chunk(types.Part(function_call=types.FunctionCall(name="get_weather", args={"city": "Paris"}))),
        ]
        gen = GeminiStreamGenerator(file=None)
        calls = gen.extract_tool_calls(chunks)
        assert [(c.name, c.arguments) for c in calls] == [("get_weather", {"city": "Tokyo"}), ("get_weather", {"city": "Paris"})]
        assert calls[0].id == "a" and calls[1].id.startswith("call_")  # generated when missing
        assert gen.extract_provider_data(chunks, calls) == {
            "api": "gemini", "signatures": {"a": base64.b64encode(b"sig").decode()}}

    def test_history_conversion(self):
        sig = base64.b64encode(b"sig").decode()
        contents, _ = openai_messages_to_contents([
            {"role": "user", "content": "q"},
            call_turn(("a", "Tokyo"), ("b", "Paris"), provider_data={"api": "gemini", "signatures": {"a": sig}}),
            result("a", "18"), result("b", "14"),
        ])
        model, results = contents[1], contents[2]
        assert model.role == "model"
        assert [p.function_call.name for p in model.parts] == ["get_weather", "get_weather"]  # no empty text part
        assert [p.thought_signature for p in model.parts] == [b"sig", None]
        # the parallel results share one user content
        assert len(contents) == 3 and results.role == "user"
        assert [(p.function_response.id, p.function_response.response) for p in results.parts] == [
            ("a", {"result": "18"}), ("b", {"result": "14"})]

    def test_foreign_calls_get_the_placeholder_signature(self):
        contents, _ = openai_messages_to_contents([
            call_turn(("a", "Tokyo"), ("b", "Paris"), provider_data={"api": "openai-responses", "reasoning": []}),
            result("a"), result("b"),
        ])
        assert [p.thought_signature for p in contents[0].parts] == [GEMINI_DUMMY_SIGNATURE, None]

    def test_placeholder_reaches_the_api_as_the_documented_string(self):
        part = types.Part(thought_signature=GEMINI_DUMMY_SIGNATURE)
        assert part.model_dump(mode="json")["thought_signature"] == "skip_thought_signature_validator"


# --- OpenAI Chat Completions ---

def chat_chunk(*fragments):
    tool_calls = [SimpleNamespace(index=i, id=id_, function=SimpleNamespace(name=name, arguments=args))
                  for i, id_, name, args in fragments]
    return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=None, tool_calls=tool_calls))])


class TestChatCompletions:
    def test_fragments_concatenated_per_index(self):
        chunks = [
            chat_chunk((0, "c1", "get_weather", "{")),
            chat_chunk((1, "c2", "get_weather", "")),
            chat_chunk((0, None, None, '"city": "Tokyo"}')),
            chat_chunk((1, None, None, '{"city":"Paris"}')),
            SimpleNamespace(choices=[], usage=None),  # the include_usage chunk
        ]
        calls = OpenAIStreamGenerator(file=None).extract_tool_calls(chunks)
        assert calls == [ToolCall("c1", "get_weather", {"city": "Tokyo"}), ToolCall("c2", "get_weather", {"city": "Paris"})]

    def test_unparseable_arguments_kept(self):
        calls = OpenAIStreamGenerator(file=None).extract_tool_calls([chat_chunk((0, "c1", "f", '{"a": '))])
        assert calls[0].arguments == {} and calls[0].raw_arguments == '{"a": '

    def test_history_conversion(self):
        messages = _messages_to_chat_messages([
            call_turn(("c1", "Tokyo"), provider_data={"api": "openai-responses"}), result("c1", "18"),
        ])
        assert messages == [
            {"role": "assistant", "content": None, "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "get_weather", "arguments": '{"city": "Tokyo"}'}}]},
            {"role": "tool", "tool_call_id": "c1", "content": "18"},
        ]

    @patch('llm7shi.openai.OpenAI')
    def test_tools_wrapped(self, mock_openai_class):
        create = mock_openai_class.return_value.chat.completions.create
        create.return_value = iter([])
        generate_content(messages=[{"role": "user", "content": "q"}], file=None,
                         model="m", base_url="http://localhost:8080/v1", tools=[WEATHER])
        assert create.call_args.kwargs["tools"] == [{"type": "function", "function": WEATHER}]


    @patch('llm7shi.openai.OpenAI')
    @patch('llm7shi.openai.USE_COMPLETIONS', True)
    def test_real_openai_with_tools_sends_effort_none(self, mock_openai_class, monkeypatch):
        # real OpenAI's Chat Completions rejects tools with the model's default effort
        monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
        create = mock_openai_class.return_value.chat.completions.create
        create.return_value = iter([])
        generate_content(messages=[{"role": "user", "content": "q"}], file=None, model="gpt-5.6-luna", tools=[WEATHER])
        assert create.call_args.kwargs["reasoning_effort"] == "none"

    @patch('llm7shi.openai.OpenAI')
    def test_compatible_server_with_tools_gets_no_effort(self, mock_openai_class):
        create = mock_openai_class.return_value.chat.completions.create
        create.return_value = iter([])
        generate_content(messages=[{"role": "user", "content": "q"}], file=None,
                         model="m", base_url="http://localhost:8080/v1", tools=[WEATHER])
        assert "reasoning_effort" not in create.call_args.kwargs


# --- OpenAI Responses ---

def done(item):
    return SimpleNamespace(type="response.output_item.done", item=item)


class TestResponses:
    def test_extract_calls_and_reasoning(self):
        reasoning = ResponseReasoningItem(id="rs_1", type="reasoning", summary=[], encrypted_content="enc")
        chunks = [
            done(reasoning),
            SimpleNamespace(type="response.function_call_arguments.delta", delta='{"ci'),
            done(ResponseFunctionToolCall(type="function_call", call_id="c1", name="get_weather", arguments='{"city": "Tokyo"}')),
        ]
        gen = OpenAIResponsesStreamGenerator(file=None)
        calls = gen.extract_tool_calls(chunks)
        assert calls == [ToolCall("c1", "get_weather", {"city": "Tokyo"})]
        assert gen.extract_provider_data(chunks, calls) == {
            "api": "openai-responses",
            "reasoning": [{"id": "rs_1", "summary": [], "type": "reasoning", "encrypted_content": "enc"}]}

    def test_history_conversion_replays_reasoning_first(self):
        reasoning = {"id": "rs_1", "type": "reasoning", "summary": [], "encrypted_content": "enc"}
        _, items = _messages_to_responses_input([
            call_turn(("c1", "Tokyo"), provider_data={"api": "openai-responses", "reasoning": [reasoning]}),
            result("c1", "18"),
        ])
        assert items == [
            reasoning,
            {"type": "function_call", "call_id": "c1", "name": "get_weather", "arguments": '{"city": "Tokyo"}'},
            {"type": "function_call_output", "call_id": "c1", "output": "18"},
        ]

    def test_foreign_provider_data_dropped(self):
        _, items = _messages_to_responses_input([call_turn(("c1", "Tokyo"), provider_data={"api": "gemini"}), result("c1")])
        assert [item["type"] for item in items] == ["function_call", "function_call_output"]

    @patch('llm7shi.openai.OpenAI')
    def test_tools_sent_flat_with_strict_false_and_encrypted_reasoning(self, mock_openai_class):
        create = mock_openai_class.return_value.responses.create
        create.return_value = iter([])
        generate_content(messages=[{"role": "user", "content": "q"}], file=None, model="gpt-5.6-luna", tools=[WEATHER])
        kwargs = create.call_args.kwargs
        assert kwargs["tools"] == [{"type": "function", **WEATHER, "strict": False}]
        assert kwargs["include"] == ["reasoning.encrypted_content"]

    @patch('llm7shi.openai.OpenAI')
    def test_no_include_without_tools(self, mock_openai_class):
        create = mock_openai_class.return_value.responses.create
        create.return_value = iter([])
        generate_content(messages=[{"role": "user", "content": "q"}], file=None, model="gpt-5.6-luna")
        assert "include" not in create.call_args.kwargs and "tools" not in create.call_args.kwargs


# --- Ollama ---

def ollama_chunk(thinking=None, calls=(), done=False):
    tool_calls = [Message.ToolCall(function=Message.ToolCall.Function(name=n, arguments=a)) for n, a in calls]
    return ChatResponse(model="m", done=done, message=Message(role="assistant", content="", thinking=thinking,
                                                              tool_calls=tool_calls or None))


class TestOllama:
    def test_extract_calls_and_thinking(self):
        chunks = [ollama_chunk(thinking="hmm"), ollama_chunk(calls=[("get_weather", {"city": "Tokyo"})]),
                  ollama_chunk(done=True)]
        gen = OllamaStreamGenerator(file=None)
        calls = gen.extract_tool_calls(chunks)
        assert [(c.name, c.arguments) for c in calls] == [("get_weather", {"city": "Tokyo"})]
        assert calls[0].id.startswith("call_")
        assert gen.extract_provider_data(chunks, calls) == {"api": "ollama", "thinking": "hmm"}

    def test_history_conversion(self):
        assert _to_ollama_message(call_turn(("a", "Tokyo"), provider_data={"api": "ollama", "thinking": "hmm"})) == {
            "role": "assistant", "content": "", "thinking": "hmm",
            "tool_calls": [{"function": {"name": "get_weather", "arguments": {"city": "Tokyo"}}}]}
        assert _to_ollama_message(result("a", "18")) == {"role": "tool", "content": "18", "tool_name": "get_weather"}

    def test_foreign_thinking_dropped(self):
        assert "thinking" not in _to_ollama_message(call_turn(("a", "Tokyo"), provider_data={"api": "gemini"}))


# --- compat ---

class TestCompat:
    @pytest.mark.parametrize("model, target", [
        ("google:", "_generate_with_gemini"),
        ("openai:", "_generate_with_openai"),
        ("openrouter:", "_generate_with_openai"),
        ("llama.cpp:", "_generate_with_openai"),
        ("ollama:", "_generate_with_ollama"),
    ])
    def test_tools_normalized_and_passed(self, model, target):
        def get_weather(city: str):
            """Get the weather."""
        with patch(f"llm7shi.compat.{target}") as mock:
            generate_with_schema(["q"], model=model, tools=[get_weather], file=None)
        assert mock.call_args.kwargs["tools"] == [tool_definition(get_weather)]

    def test_tools_with_schema_rejected(self):
        with pytest.raises(ValueError, match="cannot be combined"):
            generate_with_schema(["q"], {"type": "object"}, model="google:", tools=[WEATHER], file=None)

    @patch("llm7shi.generate_content_retry")
    def test_gemini_config_gets_tools(self, mock_generate):
        generate_with_schema(["q"], model="google:", tools=[WEATHER], file=None)
        config = mock_generate.call_args.kwargs["config"]
        assert config.tools[0].function_declarations[0].name == "get_weather"
        assert config.automatic_function_calling.disable is True


# --- XML ---

class TestXml:
    def test_round_trip(self):
        history = [
            {"role": "user", "content": "q\n"},
            call_turn(("a", "東京"), ("b", "]]>"), content="checking\n",
                      provider_data={"api": "gemini", "signatures": {"a": "c2ln"}}),
            result("a", "18\n"),
            result("b", "14\n"),
        ]
        loaded = xml_to_messages(parseString(xml_to_str(messages_to_xml(history))))
        assert loaded == history

    def test_call_turn_without_text_reads_back_empty(self):
        history = [call_turn(("a", "Tokyo")), result("a", "18\n")]
        assert xml_to_messages(parseString(xml_to_str(messages_to_xml(history)))) == history


# --- Client ---

def tool_resp(*calls, text="", usage=None):
    return Response(text=text, tool_calls=list(calls), provider_data={"api": "fake"} if calls else None, usage=usage)


CALL = ToolCall("a", "get_weather", {"city": "Tokyo"})


class TestClient:
    @patch("llm7shi.client.generate_with_schema")
    def test_manual_loop(self, mock_generate):
        mock_generate.side_effect = [tool_resp(CALL), tool_resp(text="It is 18C.")]
        client = Client(tools=[WEATHER], file=None)

        resp = client("Weather in Tokyo?")
        assert resp.tool_calls == [CALL]
        assert client.history[-1] == {"role": "assistant", "content": "",
                                      "tool_calls": [CALL.to_dict()], "provider_data": {"api": "fake"}}

        client.add_tool_result(resp.tool_calls[0], {"temp_c": 18})
        resp = client()
        assert resp.text == "It is 18C."

        sent = mock_generate.call_args.args[0]
        assert sent[-1] == {"role": "tool", "tool_call_id": "a", "name": "get_weather", "content": '{"temp_c": 18}'}
        assert mock_generate.call_args.kwargs["tools"] == [WEATHER]
        assert [m["role"] for m in client.history] == ["user", "assistant", "tool", "assistant"]

    @patch("llm7shi.client.generate_with_schema")
    def test_unanswered_calls_rejected_before_sending(self, mock_generate):
        mock_generate.return_value = tool_resp(CALL)
        client = Client(tools=[WEATHER], file=None)
        client("q")
        with pytest.raises(ValueError, match="Unanswered"):
            client("another question")
        with pytest.raises(ValueError, match="Unanswered"):
            client()
        assert mock_generate.call_count == 1

    def test_no_prompt_needs_history(self):
        with pytest.raises(ValueError, match="history"):
            Client(file=None)()

    @patch("llm7shi.client.generate_with_schema")
    def test_keep_history_false_returns_calls_but_cannot_continue(self, mock_generate):
        mock_generate.return_value = tool_resp(CALL)
        client = Client(tools=[WEATHER], keep_history=False, file=None)
        assert client("q").tool_calls == [CALL]
        assert client.history == []
        with pytest.raises(ValueError, match="keep_history"):
            client.add_tool_result(CALL, "x")
        with pytest.raises(ValueError, match="keep_history"):
            client()

    @patch("llm7shi.client.generate_with_schema")
    def test_schema_call_sends_no_tools(self, mock_generate):
        class Answer(BaseModel):
            reasoning: str
            temp_c: int
        mock_generate.side_effect = [tool_resp(CALL), tool_resp(text="18C."),
                                     tool_resp(text='{"reasoning": "r", "temp_c": 18}')]
        client = Client(tools=[WEATHER], file=None)
        client("q")
        client.add_tool_result(CALL, "18")
        client()
        resp = client("Answer in the given format.", schema=Answer)
        assert resp.data == Answer(reasoning="r", temp_c=18)
        sent = [(c.kwargs["schema"], c.kwargs["tools"]) for c in mock_generate.call_args_list]
        assert sent == [(None, [WEATHER]), (None, [WEATHER]), (Answer, None)]
        assert client.tools == [WEATHER]  # dropped for that call only

    @patch("llm7shi.client.generate_with_schema")
    def test_invalid_arguments_retried(self, mock_generate):
        bad = ToolCall("a", "get_weather", {}, raw_arguments='{"city": ')
        mock_generate.side_effect = [tool_resp(bad), tool_resp(CALL)]
        client = Client(tools=[WEATHER], file=None)
        assert client("q").tool_calls == [CALL]
        assert mock_generate.call_count == 2

    def test_should_retry_accepts_calls_without_text(self):
        assert Client().should_retry(tool_resp(CALL)) is None

    def test_copy_keeps_tools(self):
        assert Client(tools=[WEATHER]).copy().tools == [WEATHER]

    @patch("llm7shi.client.generate_with_schema")
    def test_xml_resume_mid_loop(self, mock_generate):
        mock_generate.side_effect = [tool_resp(CALL), tool_resp(text="done")]
        client = Client(tools=[WEATHER], file=None)
        client("q")
        resumed = Client(tools=[WEATHER], file=None)
        resumed.load_xml(client.to_xml())
        resumed.add_tool_result(resumed_call := ToolCall(**{**resumed.history[-1]["tool_calls"][0]}), "18")
        assert resumed_call == CALL
        assert resumed().text == "done"
