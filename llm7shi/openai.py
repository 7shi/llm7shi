import json
import re
import sys
import os
from typing import List, Dict, Any, Optional
from openai import OpenAI

from .image import load_images
from .response import Response, ToolCall
from .tool import new_tool_call_id, parse_tool_arguments
from .utils import provider_data_for
from .monitor import StreamProcessor, GptOssTemplateFilter
from .stream import StreamGenerator

# provider_data tag (see tool.md)
RESPONSES_API = "openai-responses"

# optional model param, matching gemini.py's default-model pattern
DEFAULT_MODEL = "gpt-5.6-luna"

# Set to True to force Chat Completions even against real OpenAI (e.g. if the
# Responses API misbehaves); flipped as a whole-module escape hatch, not per-call.
USE_COMPLETIONS = False

# Legacy non-reasoning OpenAI models: the Responses API rejects the `reasoning`
# param on these, so `reasoning` is never sent for them regardless of the caller's
# include_thoughts/reasoning_effort. Blacklist (not a reasoning-model whitelist) so
# new model families default to being treated as reasoning-capable.
NON_REASONING_MODEL_RE = re.compile(r"^gpt-[34]", re.IGNORECASE)


def _handle_openai_error(e: Exception) -> Optional[dict]:
    import openai
    if isinstance(e, openai.APIStatusError) and e.status_code in [429, 500, 502, 503, 504]:
        result = {"status_code": e.status_code}
        retry_after = e.response.headers.get("Retry-After")
        if retry_after is None and isinstance(e.body, dict):
            # some providers (e.g. OpenRouter) only surface it inside the JSON body
            retry_after = e.body.get("error", {}).get("metadata", {}).get("headers", {}).get("Retry-After")
        if retry_after is not None:
            try:
                result["delay"] = int(float(retry_after))
            except (TypeError, ValueError):
                pass
        return result
    return None


def _messages_to_responses_input(messages: List[Dict[str, Any]]):
    """Split Chat-Completions-style messages into (instructions, input items) for the Responses API.

    The Responses API takes the system prompt separately as `instructions` and wants
    each remaining turn's content wrapped in typed parts (input_text for user,
    output_text for assistant) rather than a bare string.
    """
    instructions = None
    input_items = []
    for msg in messages:
        role = msg["role"]
        content = msg["content"]
        if role == "system":
            instructions = content
        elif role == "user":
            parts = [
                {"type": "input_image", "image_url": image.to_data_url()}
                for image in load_images(msg.get("images"))
            ]
            parts.append({"type": "input_text", "text": content})
            input_items.append({"role": "user", "content": parts})
        elif role == "assistant":
            # reasoning items go first, as the model produced them; under store=False
            # they are only usable with their encrypted content (see generate_content)
            input_items += provider_data_for(msg, RESPONSES_API).get("reasoning") or []
            if content or not msg.get("tool_calls"):
                input_items.append({"role": "assistant", "content": [{"type": "output_text", "text": content}]})
            for call in msg.get("tool_calls") or []:
                # no item id: with store=False there is no stored item for it to refer to
                input_items.append({"type": "function_call", "call_id": call["id"], "name": call["name"],
                                    "arguments": json.dumps(call["arguments"], ensure_ascii=False)})
        elif role == "tool":
            input_items.append({"type": "function_call_output", "call_id": msg["tool_call_id"], "output": content})
    return instructions, input_items


def _messages_to_chat_messages(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Expand each message's `images` key into Chat Completions content parts,
    and tool calls/results into their native fields.

    Only messages that carry images are rewritten, so text-only requests stay
    exactly as before for servers whose templates don't handle list content.
    """
    result = []
    for msg in messages:
        if msg["role"] == "tool":
            result.append({"role": "tool", "tool_call_id": msg["tool_call_id"], "content": msg["content"]})
            continue
        if msg["role"] == "assistant" and ("tool_calls" in msg or "provider_data" in msg):
            # provider_data is dropped: Chat Completions has no opaque state to replay
            chat_msg = {"role": "assistant", "content": msg["content"]}
            if msg.get("tool_calls"):
                chat_msg["content"] = msg["content"] or None  # null content is the documented form with calls
                chat_msg["tool_calls"] = [
                    {"id": call["id"], "type": "function",
                     "function": {"name": call["name"],
                                  "arguments": json.dumps(call["arguments"], ensure_ascii=False)}}
                    for call in msg["tool_calls"]
                ]
            result.append(chat_msg)
            continue
        images = load_images(msg.get("images"))
        if not images:
            # drop an empty `images` key, which the API would reject as unknown
            result.append({k: v for k, v in msg.items() if k != "images"} if "images" in msg else msg)
            continue
        parts = [{"type": "image_url", "image_url": {"url": image.to_data_url()}} for image in images]
        parts.append({"type": "text", "text": msg["content"]})
        result.append({"role": msg["role"], "content": parts})
    return result


def _response_format_to_text_format(response_format: Dict[str, Any]) -> Dict[str, Any]:
    """Translate a Chat Completions `response_format` kwarg into the Responses API's `text` param."""
    json_schema = response_format["json_schema"]
    return {
        "format": {
            "type": "json_schema",
            "name": json_schema["name"],
            "schema": json_schema["schema"],
            "strict": json_schema.get("strict", True),
        }
    }


class OpenAIStreamGenerator(StreamGenerator):
    """OpenAI-specific stream generator."""
    # thoughts/text split mirrors the 🤔/💡 display convention from gemini.py and ollama.py

    def __init__(self, *args, client=None, messages=None, needs_gpt_oss_filter=False, send_stream_options=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.client = client
        self.messages = messages
        self.needs_gpt_oss_filter = needs_gpt_oss_filter
        self.send_stream_options = send_stream_options
        
        # State variables for chunk processing (reset on each attempt)
        self.content_filter = None
        self.previous_thoughts_len = 0
        self.previous_text_len = 0

    def make_stream(self):
        import openai
        # Reset filter and offsets on retry
        self.content_filter = GptOssTemplateFilter() if self.needs_gpt_oss_filter else None
        self.previous_thoughts_len = 0
        self.previous_text_len = 0
        
        # OpenAI and OpenRouter return no usage without stream_options, but some
        # servers (Sarashina) reject it with a 400 and send usage regardless
        stream_options = {"stream_options": {"include_usage": True}} if self.send_stream_options else {}
        return self.client.chat.completions.create(
            model=self.model,
            messages=self.messages,
            stream=True,
            **stream_options,
            **self.config
        )

    def process_chunk(self, chunk, processor) -> bool:
        # the include_usage chunk above arrives as a final extra chunk with no choices
        if not chunk.choices:
            return True
        delta = chunk.choices[0].delta

        # some providers put thinking in delta.reasoning (e.g. OpenRouter) or
        # delta.reasoning_content (e.g. llama.cpp/vLLM) instead of delta.content;
        # independent of the gpt-oss filter below (control-token providers never
        # populate these fields)
        reasoning = getattr(delta, "reasoning", None) or getattr(delta, "reasoning_content", None)
        if reasoning:
            if not processor.add_thought(reasoning):
                return False

        if delta.content is not None:
            content = delta.content

            # Apply filter if present
            if self.content_filter:
                self.content_filter.feed(content)

                # Output incremental thoughts (analysis channel)
                if len(self.content_filter.thoughts) > self.previous_thoughts_len:
                    new_thoughts = self.content_filter.thoughts[self.previous_thoughts_len:]
                    self.previous_thoughts_len = len(self.content_filter.thoughts)
                    if not processor.add_thought(new_thoughts):
                        return False

                # Output incremental text (final channel)
                if len(self.content_filter.text) > self.previous_text_len:
                    new_text = self.content_filter.text[self.previous_text_len:]
                    self.previous_text_len = len(self.content_filter.text)
                    if not processor.add_text(new_text):
                        return False
            else:
                # No filter: direct passthrough
                if not processor.add_text(content):
                    return False
        return True

    def finalize_stream(self, processor) -> None:
        if self.content_filter:
            self.content_filter.flush()

            # Output any remaining thoughts
            if len(self.content_filter.thoughts) > self.previous_thoughts_len:
                processor.add_thought(self.content_filter.thoughts[self.previous_thoughts_len:])

            # Output any remaining text
            if len(self.content_filter.text) > self.previous_text_len:
                processor.add_text(self.content_filter.text[self.previous_text_len:])

    def extract_usage(self, chunks) -> Optional[dict]:
        for chunk in reversed(chunks):
            if getattr(chunk, "usage", None):
                return chunk.usage.model_dump()
        return None

    def extract_tool_calls(self, chunks) -> List[ToolCall]:
        # calls arrive as fragments per index: the first carries id and name, the
        # arguments string follows in pieces (token by token on llama.cpp)
        calls: Dict[int, Dict[str, str]] = {}
        for chunk in chunks:
            if not chunk.choices:
                continue
            for fragment in getattr(chunk.choices[0].delta, "tool_calls", None) or []:
                index = fragment.index if fragment.index is not None else len(calls)
                call = calls.setdefault(index, {"id": "", "name": "", "arguments": ""})
                if fragment.id:
                    call["id"] = fragment.id
                function = fragment.function
                if function is not None:
                    if function.name and not call["name"]:  # whole in the first fragment
                        call["name"] = function.name
                    if function.arguments:
                        call["arguments"] += function.arguments
        result = []
        for index in sorted(calls):
            call = calls[index]
            arguments, raw_arguments = parse_tool_arguments(call["arguments"])
            result.append(ToolCall(id=call["id"] or new_tool_call_id(), name=call["name"],
                                   arguments=arguments, raw_arguments=raw_arguments))
        return result

    def handle_error(self, e: Exception) -> Optional[dict]:
        return _handle_openai_error(e)


class OpenAIResponsesStreamGenerator(StreamGenerator):
    """Responses API stream generator, used for real OpenAI (base_url is None) so
    reasoning models' summaries can be captured (Chat Completions never exposes
    them for standard OpenAI)."""

    def __init__(self, *args, client=None, instructions=None, input_items=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.client = client
        self.instructions = instructions
        self.input_items = input_items
        self._part_has_body = False

    def make_stream(self):
        # omitted rather than sent as null when there is no system prompt: the SDK
        # serializes an explicit None, and not every route is known to accept null
        # (ChatGPT plan usage is documented only with a string)
        optional = {"instructions": self.instructions} if self.instructions is not None else {}
        return self.client.responses.create(
            model=self.model,
            input=self.input_items,
            store=False,  # this library is stateless: no need for OpenAI to retain the response server-side
            stream=True,
            **optional,
            **self.config,
        )

    def process_chunk(self, event, processor) -> bool:
        event_type = getattr(event, "type", None)
        if event_type == "response.reasoning_summary_part.added":
            # the summary arrives as parts (several per reasoning item, several items
            # per response), each opening with a "**Title**" line and none ending in a
            # newline; the deltas carry no separator, so without this they run together.
            # A part with a body ("**Title**\n\nBody", the API) gets a blank line after
            # it; a title-only part (the ChatGPT plan) just a line break, so a list of
            # bare titles does not spread out
            if processor.thoughts:
                separator = "\n\n" if self._part_has_body else "\n"
                if not processor.add_thought(separator):
                    return False
            self._part_has_body = False
        elif event_type == "response.reasoning_summary_text.delta":
            if "\n" in event.delta:
                self._part_has_body = True
            if not processor.add_thought(event.delta):
                return False
        elif event_type == "response.output_text.delta":
            if not processor.add_text(event.delta):
                return False
        return True

    @staticmethod
    def _done_items(chunks, item_type):
        for chunk in chunks:
            if getattr(chunk, "type", None) == "response.output_item.done" and chunk.item.type == item_type:
                yield chunk.item

    def extract_tool_calls(self, chunks) -> List[ToolCall]:
        # the completed item has the whole arguments string; the deltas before it are skipped
        result = []
        for item in self._done_items(chunks, "function_call"):
            arguments, raw_arguments = parse_tool_arguments(item.arguments)
            result.append(ToolCall(id=item.call_id, name=item.name,
                                   arguments=arguments, raw_arguments=raw_arguments))
        return result

    def extract_provider_data(self, chunks, tool_calls) -> Optional[dict]:
        reasoning = [item.model_dump(exclude_none=True) for item in self._done_items(chunks, "reasoning")]
        return {"api": RESPONSES_API, "reasoning": reasoning} if reasoning else None

    def extract_usage(self, chunks) -> Optional[dict]:
        for chunk in reversed(chunks):
            if getattr(chunk, "type", None) == "response.completed":
                usage = getattr(chunk.response, "usage", None)
                if usage:
                    return usage.model_dump()
        return None

    def handle_error(self, e: Exception) -> Optional[dict]:
        return _handle_openai_error(e)


def _responses_kwargs(model: str, kwargs: Dict[str, Any], include_thoughts: bool,
                      reasoning_effort: Optional[str]) -> Dict[str, Any]:
    """Translate generate_content's Chat-Completions-style kwargs into responses.create() params.

    Shared by the openai: and chatgpt: branches so both translate response_format,
    tools and reasoning the same way.
    """
    responses_kwargs = dict(kwargs)
    if "response_format" in responses_kwargs:
        responses_kwargs["text"] = _response_format_to_text_format(responses_kwargs.pop("response_format"))
    if responses_kwargs.get("tools"):
        # strict is a required field here; True would force every property required,
        # which conflicts with ordinary functions that have defaulted parameters
        responses_kwargs["tools"] = [{"type": "function", **d, "strict": False} for d in responses_kwargs["tools"]]
    # include_thoughts=False must stop the thinking itself, as it does on the
    # other providers; omitting `reasoning` would leave the model's own default
    # effort in place, so effort "none" is sent instead (without a summary).
    if not NON_REASONING_MODEL_RE.match(model):
        if include_thoughts:
            responses_kwargs["reasoning"] = {"effort": reasoning_effort or "medium", "summary": "auto"}
        else:
            responses_kwargs["reasoning"] = {"effort": reasoning_effort or "none"}
        if responses_kwargs.get("tools"):
            # under store=False, reasoning carries over to the next round of a tool
            # loop only if its encrypted content is returned and replayed; only with
            # tools, since it adds about 1.7 KB per round and helps quality only
            responses_kwargs["include"] = ["reasoning.encrypted_content"]
    return responses_kwargs


def generate_content(
    messages: List[Dict[str, Any]],
    model: str = "",
    file=sys.stdout,
    max_length=None,
    check_repetition: bool = True,
    markdown: bool = True,  # False keeps the streamed display raw (no terminal formatting)
    base_url: str = None,  # points at OpenAI-compatible endpoints (llama.cpp, LocalAI, etc.)
    api_key_env: str = None,
    include_thoughts: bool = True,  # Responses API: False disables thinking via reasoning.effort "none" and skips the summary; Chat Completions: False disables thinking via extra_body.chat_template_kwargs.enable_thinking
    reasoning_effort: str = None,  # Responses API: "none"/"minimal"/"low"/"medium"/"high"/"xhigh"/"max" (default: "medium", or "none" with include_thoughts=False); Chat Completions: forwarded as-is via the top-level reasoning_effort param (server-dependent, e.g. llama.cpp/vLLM)
    send_stream_options: bool = True,  # Chat Completions: False omits stream_options for servers that reject it
    chatgpt: bool = False,  # bill the ChatGPT plan via Sign in with ChatGPT (chatgpt.py) instead of an API key
    **kwargs
) -> Response:
    """Generate with OpenAI API with streaming and monitoring."""

    # Use default model if not provided
    if not model:
        model = DEFAULT_MODEL

    if chatgpt:
        # always the Responses API at api.openai.com, whatever OPENAI_BASE_URL or
        # USE_COMPLETIONS say: plan usage is offered on no other route
        from .chatgpt import AuthManager, ChatGPTStreamGenerator
        auth = AuthManager()
        auth.ensure_valid()  # fail before anything streams
        instructions, input_items = _messages_to_responses_input(messages)
        generator = ChatGPTStreamGenerator(
            model=model,
            config=_responses_kwargs(model, kwargs, include_thoughts, reasoning_effort),
            contents=messages,
            file=file,
            max_length=max_length,
            check_repetition=check_repetition,
            markdown=markdown,
            instructions=instructions,
            input_items=input_items,
            auth=auth,
        )
        return generator.generate()

    # llama-server ignores the model name and serves one model at a time, so
    # "llama.cpp/gpt-oss" is repurposed as a client-side marker to select this template's
    # filter, not an actual model identifier. Skipped for structured output because
    # llama.cpp doesn't emit control tokens in JSON mode.
    has_response_format = 'response_format' in kwargs
    needs_gpt_oss_filter = (model == "llama.cpp/gpt-oss") and not has_response_format

    # The OpenAI() client below resolves an unset base_url from OPENAI_BASE_URL on its
    # own, so the transport routing further down must check the same effective value,
    # not just the `model@base_url` syntax, or a third-party endpoint set only via the
    # env var would be misdetected as real OpenAI and routed to the Responses API.
    effective_base_url = base_url or os.environ.get("OPENAI_BASE_URL")

    # client is created per request (not a global singleton) so base_url can vary per call;
    # connection pooling at the HTTP level keeps this efficient
    if api_key_env is not None:
        # A named key is required: failing here, before anything is sent, beats a
        # placeholder that the server rejects as an auth error (or a rate-limit retry)
        api_key = os.environ.get(api_key_env)
        if not api_key:
            raise ValueError(f"API key environment variable {api_key_env!r} is not set")
        client = OpenAI(base_url=base_url, api_key=api_key)
    elif effective_base_url is not None:
        # base_url specified (directly or via OPENAI_BASE_URL) but api_key_env is None:
        # use a dummy placeholder for security. This prevents leaking OPENAI_API_KEY to
        # untrusted local servers. A non-empty value is required because openai>=3.7
        # rejects an empty api_key as "missing credentials" even when the server doesn't
        # check it.
        client = OpenAI(base_url=base_url, api_key="not-needed")
    else:
        # No base_url, no api_key_env: use default OpenAI client
        # (will automatically use OPENAI_API_KEY environment variable)
        client = OpenAI()

    # Destination decides the transport, not the model: real OpenAI (no base_url,
    # from either the `model@base_url` syntax or OPENAI_BASE_URL) always goes through
    # the Responses API; OpenAI-compatible endpoints keep using Chat Completions,
    # since they don't implement Responses.
    if not USE_COMPLETIONS and effective_base_url is None:
        instructions, input_items = _messages_to_responses_input(messages)
        generator = OpenAIResponsesStreamGenerator(
            model=model,
            config=_responses_kwargs(model, kwargs, include_thoughts, reasoning_effort),
            contents=messages,
            file=file,
            max_length=max_length,
            check_repetition=check_repetition,
            markdown=markdown,
            client=client,
            instructions=instructions,
            input_items=input_items,
        )
        return generator.generate()

    # Chat Completions (llama.cpp, vLLM, OpenRouter, Groq, ...): `reasoning_effort` is
    # an OpenAI-compatible top-level param some servers (llama.cpp, vLLM) honor directly;
    # disabling thinking instead goes through the chat-template flag these Qwen3-style
    # templates check (`enable_thinking`), injected via `extra_body.chat_template_kwargs`
    # since it isn't a real API param. Only takes effect when the caller actually passes
    # these through (openai:/llama.cpp:/strata: vendors). For OPENAI_COMPATIBLE_VENDORS
    # compat.py passes neither, so this is a no-op: openrouter: carries both in
    # `extra_body.reasoning` instead, and the rest (groq:, ...) ignore them for now.
    completion_kwargs = dict(kwargs)
    if completion_kwargs.get("tools"):
        completion_kwargs["tools"] = [{"type": "function", "function": d} for d in completion_kwargs["tools"]]
    if reasoning_effort is not None:
        completion_kwargs["reasoning_effort"] = reasoning_effort
    if (not include_thoughts or completion_kwargs.get("tools")) and effective_base_url is None:
        # real OpenAI forced onto Chat Completions (USE_COMPLETIONS) rejects
        # chat_template_kwargs as an unknown parameter; stop the thinking through
        # reasoning_effort instead, as the Responses API branch above does. With
        # tools it rejects any effort but "none" ("Function tools with
        # reasoning_effort are not supported"), and leaving it unset applies the
        # model's default, so "none" is sent there too
        if not NON_REASONING_MODEL_RE.match(model):
            completion_kwargs["reasoning_effort"] = reasoning_effort or "none"
    elif not include_thoughts:
        extra_body = dict(completion_kwargs.get("extra_body") or {})
        chat_template_kwargs = dict(extra_body.get("chat_template_kwargs") or {})
        chat_template_kwargs["enable_thinking"] = False
        extra_body["chat_template_kwargs"] = chat_template_kwargs
        completion_kwargs["extra_body"] = extra_body

    generator = OpenAIStreamGenerator(
        model=model,
        config=completion_kwargs,
        contents=messages,
        file=file,
        max_length=max_length,
        check_repetition=check_repetition,
        markdown=markdown,
        client=client,
        messages=_messages_to_chat_messages(messages),
        needs_gpt_oss_filter=needs_gpt_oss_filter,
        send_stream_options=send_stream_options,
    )
    return generator.generate()
