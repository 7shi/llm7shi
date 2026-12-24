import copy
import json
import sys
from typing import List, Dict, Optional, Any, Union, Type
from xml.dom.minidom import parseString
from pydantic import BaseModel

from .response import Response, ToolCall
from .tool import ToolSource, check_tool_results, tool_result_content
from .usage import Usage
from .compat import generate_with_schema
from .image import ImageSource, load_images
from .xml import messages_to_xml, xml_to_str, xml_to_messages
from .terminal import error
from .utils import create_json_descriptions_prompt

DEFAULT_LLM_RETRIES = 3

class Client:
    def __init__(
        self,
        model: str = "",
        include_thoughts: bool = True,
        temperature: Optional[float] = None,
        thinking_budget: Optional[int] = None,
        file = sys.stdout,
        show_params: bool = True,
        max_length: Optional[int] = None,
        check_repetition: bool = True,
        markdown: bool = True,
        # Extended arguments
        retries: int = DEFAULT_LLM_RETRIES,
        keep_history: bool = True,
        add_json_descriptions: bool = False,
        show_usage: bool = False,
        tools: Optional[List[ToolSource]] = None,
        extra_body: Optional[Dict[str, Any]] = None,
        # appended here rather than next to thinking_budget to keep positional arg order
        reasoning_effort: Optional[str] = None,
    ):
        self.model = model
        self.include_thoughts = include_thoughts
        self.temperature = temperature
        self.thinking_budget = thinking_budget
        self.reasoning_effort = reasoning_effort
        self.file = file
        self.show_params = show_params
        self.max_length = max_length
        self.check_repetition = check_repetition
        self.markdown = markdown
        self.retries = retries
        # False turns off only the writing of turns: history is still sent, so a
        # system prompt set once still applies to every call, while independent
        # calls on one client no longer accumulate each other's turns
        self.keep_history = keep_history
        # off by default: it changes the prompt actually sent, which can change output even
        # where schema descriptions already work (Gemini/OpenAI); on for providers that
        # ignore them (Ollama), decided once here instead of at every call site
        self.add_json_descriptions = add_json_descriptions
        # off by default: existing output stays unchanged; printed per attempt (not
        # per returned Response) so the printed lines add up to sum(self.usages)
        self.show_usage = show_usage
        # definitions only: Client never runs a tool, the caller does (see add_tool_result)
        self.tools = tools
        # session-wide like tools; change the attribute between calls for a per-call
        # value (e.g. a glossary that differs per paragraph)
        self.extra_body = extra_body
        self.history: List[Dict[str, Any]] = []
        # every attempt's usage, including quality retries the caller never sees
        # as a Response, so sum(client.usages) is what the run actually consumed
        self.usages: List[Usage] = []

    # a classmethod, not a subclass: the call loop is unchanged, and the user/assistant
    # history already has the source/translation pairs the model reads as history
    @classmethod
    def plamo3translate(
        cls,
        target_lang: str = "ja",
        *,
        model: str = "llama.cpp:",
        source_lang: Optional[str] = None,
        context: Optional[str] = None,
        glossary: Optional[List[Dict[str, str]]] = None,
        form: Optional[str] = None,
        temperature: Optional[float] = 0,
        **kwargs,
    ) -> 'Client':
        """Create a Client for PLaMo 3 Translate served with a chat template
        (llama-server --jinja, vLLM).

        The options are chat-template variables, sent as
        extra_body.chat_template_kwargs and kept in
        `client.extra_body["chat_template_kwargs"]`, which can be edited between
        calls (e.g. a glossary per paragraph). Each call translates one prompt
        string; the history of earlier calls is sent as translation history, so
        use keep_history=False for independent texts.

        Args:
            target_lang: Target language code; "ja" by default, matching the
                template's own default, so any non-Japanese source is
                translated into Japanese (a source already in the target
                language comes back as it is)
            model: Model with vendor prefix (llama.cpp: or openai:)
            source_lang: Source language code; detected by the model when
                omitted, so the default direction holds for any non-Japanese source
            context: Reference text or situation for interpreting the source
            glossary: [{"source": term, "target": translation}, ...]
            form: "plain" or "polite" (only with target_lang="ja")
            temperature: 0 by default, as in the model card
            **kwargs: Other Client arguments (keep_history, file, ...)
        """
        variables = {
            "target_lang": target_lang,
            "source_lang": source_lang,
            "context": context,
            "glossary": glossary,
            "form": form,
        }
        # omitted rather than sent as null: the template treats an undefined
        # variable as unset (e.g. source_lang left to detection)
        variables = {k: v for k, v in variables.items() if v is not None}
        return cls(
            model=model,
            temperature=temperature,
            extra_body={"chat_template_kwargs": variables},
            **kwargs,
        )

    def copy(self) -> 'Client':
        """Create a copy of the Client with the same config and history."""
        new_client = Client(
            model=self.model,
            include_thoughts=self.include_thoughts,
            temperature=self.temperature,
            thinking_budget=self.thinking_budget,
            reasoning_effort=self.reasoning_effort,
            file=self.file,
            show_params=self.show_params,
            max_length=self.max_length,
            check_repetition=self.check_repetition,
            markdown=self.markdown,
            retries=self.retries,
            keep_history=self.keep_history,
            add_json_descriptions=self.add_json_descriptions,
            show_usage=self.show_usage,
            tools=self.tools,
            # deep: it is nested and edited in place between calls, which on a
            # shallow copy would leak into the original
            extra_body=copy.deepcopy(self.extra_body),
        )
        new_client.history = self.history.copy()
        # usages not copied: each client counts only its own calls, so summing
        # both never double-counts the calls made before the copy
        return new_client

    def set_system_prompt(self, system_prompt: str) -> None:
        """Set or update the system prompt at the beginning of the history.

        If the history starts with a system prompt, it is replaced.
        Otherwise, a new system prompt is inserted at the beginning.
        """
        # kept inside history (not a separate field) so to_xml/load_xml round-trip it too
        if self.history and self.history[0].get('role') == 'system':
            self.history[0]['content'] = system_prompt
        else:
            self.history.insert(0, {'role': 'system', 'content': system_prompt})

    def should_retry(
        self,
        resp: Response,
        schema: Union[Dict[str, Any], Type[BaseModel], None] = None,
    ) -> Optional[str]:
        """Decide whether a response should be regenerated.

        Override in a subclass to customize quality checks.

        A response with tool calls is accepted unless their arguments could not
        be parsed.

        Args:
            resp: The response to evaluate
            schema: The schema passed to __call__. When given, resp.text is validated
                as JSON against it instead of the plain-text quality checks (Pydantic
                models are validated in full; dict JSON schemas are only checked for
                parseability)

        Returns:
            A reason string if the response should be retried, or None if it is acceptable.
        """
        # overridable so callers can swap in custom quality gates without duplicating the retry loop
        if resp.tool_calls:
            # calls are the answer of this round: the text checks below don't apply
            invalid = [call.name for call in resp.tool_calls if call.raw_arguments is not None]
            if invalid:
                return f"invalid tool arguments ({', '.join(invalid)})"
            return None
        if schema is not None:
            # schema validity supersedes the text heuristics below (e.g. structured JSON can look "repetitive")
            try:
                if isinstance(schema, type) and issubclass(schema, BaseModel):
                    resp.data = schema.model_validate_json(resp.text)
                else:
                    resp.data = json.loads(resp.text)  # no schema-validation lib is a dependency, so parse-only
            except Exception as e:
                return f"invalid JSON ({e})"
            return None

        if resp.repetition:
            return "repetition"
        if resp.max_length is not None:
            return f"max_length ({self.max_length} chars) exceeded"
        if not resp.text.strip():
            return "empty reply"
        return None

    def __call__(
        self,
        # only turn-specific args here; session-wide config lives on self from __init__
        prompt: Union[str, List[str], None] = None,
        schema: Union[Dict[str, Any], Type[BaseModel], None] = None,
        images: Optional[List[ImageSource]] = None,
    ) -> Response:
        """Call LLM with quality retry and automatically add query/response to history.

        With `keep_history=False`, the existing history is still sent but the
        turn is not appended, so every call starts from the same state.

        With `tools`, a response may carry `tool_calls` instead of an answer;
        they are appended to the history unexecuted. Answer each with
        add_tool_result(), then call again without a prompt to send the results
        back. A history with unanswered calls raises ValueError before anything
        is sent.

        Args:
            prompt: A single user prompt string (`client("question")`), or a list
                of strings, each added as its own user-role message in the same
                turn, in list order (`client(["Essay:\\n" + essay, question])`).
                Splitting into multiple messages -- rather than one concatenated
                string -- matters for providers/models that treat message
                boundaries as structure (e.g. so a later message reads as "the
                question about the text above" rather than part of the text).
                None sends the history as it is, e.g. after add_tool_result().
            schema: JSON schema for structured output, Pydantic model, or None for plain text
            images: Images (file paths, `Path`s or bytes) attached to the last
                prompt message. They are read once here and kept in the history,
                so later turns can still refer to them, at the cost of resending them
                (and paying their input tokens) on every turn.

        With `add_json_descriptions=True`, a schema call also appends the schema's
        field descriptions as a final user message, so providers that ignore
        `description` in the schema itself still see them.

        A call with a schema is sent without the tools, so a structured answer
        after a tool loop takes one more call, e.g. `client("Answer in the given
        format.", schema=...)`.

        Returns:
            The final checkable Response object
        """
        if prompt is None:
            if not self.keep_history:
                raise ValueError("Calling without a prompt needs keep_history=True")
            if not self.history:
                raise ValueError("Calling without a prompt needs a history to send")
            if images:
                raise ValueError("images need a prompt to attach to")
            prompts = []
        else:
            prompts = [prompt] if isinstance(prompt, str) else prompt
        prompt_messages = [{'role': 'user', 'content': p} for p in prompts]
        if images:
            # attached before the description prompt is appended, so they stay with
            # the caller's own text rather than the generated schema instructions
            prompt_messages[-1]['images'] = load_images(images)
        if schema is not None and self.add_json_descriptions:
            description_prompt = create_json_descriptions_prompt(schema)
            if description_prompt:  # empty when the schema carries no descriptions at all
                prompt_messages.append({'role': 'user', 'content': description_prompt})
        messages = self.history.copy() + prompt_messages
        check_tool_results(messages)

        # never sent together (generate_with_schema rejects it); tools are
        # session-wide, so a schema call drops them rather than raising, which
        # would force reassigning client.tools around every schema call
        tools = self.tools if schema is None else None

        # Quality retry loop
        for attempt in range(1, self.retries + 1):
            resp = generate_with_schema(
                messages,
                schema=schema,
                model=self.model,
                temperature=self.temperature,
                include_thoughts=self.include_thoughts,
                thinking_budget=self.thinking_budget,
                reasoning_effort=self.reasoning_effort,
                show_params=self.show_params,
                max_length=self.max_length,
                check_repetition=self.check_repetition,
                markdown=self.markdown,
                file=self.file,
                tools=tools,
                extra_body=self.extra_body,
            )
            if resp.usage:
                self.usages.append(resp.usage)
                if self.show_usage:
                    print(f"\n{resp.usage}", file=self.file)

            reason = self.should_retry(resp, schema)
            if reason is None:
                break

            # Print warnings; after the last attempt nothing is regenerated
            suffix = "; regenerating" if attempt < self.retries else ""
            error(
                f"Client: attempt {attempt}/{self.retries} hit {reason}{suffix}",
                file=self.file
            )

        # Add to history
        if self.keep_history:
            self.history += prompt_messages
            message = {'role': 'assistant', 'content': resp.text.strip()}
            if resp.tool_calls:
                message['tool_calls'] = [call.to_dict() for call in resp.tool_calls]
                if resp.provider_data:
                    message['provider_data'] = resp.provider_data
            self.history.append(message)

        return resp

    def add_tool_result(self, call: ToolCall, result: Any) -> None:
        """Append the result of a requested tool call to the history.

        Args:
            call: A call from resp.tool_calls
            result: The tool's return value: a str is sent as-is, an Exception as
                "Error: ...", anything else as JSON
        """
        if not self.keep_history:
            raise ValueError("Tool results need keep_history=True")
        self.history.append({
            'role': 'tool',
            'tool_call_id': call.id,
            'name': call.name,
            'content': tool_result_content(result),
        })

    def to_xml(self) -> str:
        """Serialize current history to a flat XML string."""
        doc = messages_to_xml(self.history)
        return xml_to_str(doc)

    def load_xml(self, xml_string: str) -> None:
        """Load history from a flat XML string."""
        doc = parseString(xml_string)
        self.history = xml_to_messages(doc)
