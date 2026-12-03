import sys
import time
from typing import Optional, List, Any

from .response import Response, ToolCall
from .usage import Usage

DEFAULT_MAX_ATTEMPTS = 5
DEFAULT_RETRY_DELAY = 15


class StreamGenerator:
    """Unified base class for streaming LLM generation with retry and monitoring logic."""

    def __init__(
        self,
        *,
        model: Optional[str] = None,
        config: Optional[Any] = None,
        contents: Optional[List[Any]] = None,
        file = sys.stdout,
        max_length: Optional[int] = None,
        check_repetition: bool = True,
        markdown: bool = True,
        message: str = "Retrying ({retry}/{max_retries})...",
    ):
        self.model = model
        self.config = config
        self.contents = contents
        self.file = file
        self.max_length = max_length
        self.check_repetition = check_repetition
        self.markdown = markdown
        self.message = message

    def make_stream(self) -> Any:
        """Create and return the stream iterator. Must be implemented by subclasses."""
        raise NotImplementedError

    def process_chunk(self, chunk: Any, processor: Any) -> bool:
        """Process a single stream chunk. Return False to stop generation early. Must be implemented by subclasses."""
        raise NotImplementedError

    def handle_error(self, e: Exception) -> Optional[dict]:
        """Check if an exception is retryable. Return a dict {"status_code": int, "delay": Optional[int]} if retryable, or None if not."""
        raise NotImplementedError

    def finalize_stream(self, processor: Any) -> None:
        """Hook called after the stream is consumed successfully. Can be overridden by subclasses."""
        pass

    def extract_usage(self, chunks: List[Any]) -> Optional[dict]:
        """Return the provider's raw token-usage info as a dict, or None. Can be overridden by subclasses."""
        return None

    def extract_tool_calls(self, chunks: List[Any]) -> List[ToolCall]:
        """Return the tool calls requested in the stream. Can be overridden by subclasses."""
        return []

    def extract_provider_data(self, chunks: List[Any], tool_calls: List[ToolCall]) -> Optional[dict]:
        """Return the provider-opaque state to send back with the tool calls, or None.

        Called only when there are tool calls. Can be overridden by subclasses.
        """
        return None

    def show_tool_calls(self, tool_calls: List[ToolCall], processor: Any) -> None:
        """Print one line per call; arguments bypass the processor, so they are
        not subject to repetition detection or max_length."""
        from .tool import format_tool_call
        if not self.file or not tool_calls:
            return
        # a stream can name another one for them, e.g. AnswerStream's stderr, so the
        # answer stream holds the answer alone (like thoughts_file in StreamProcessor)
        out = getattr(self.file, "tool_calls_file", None) or self.file
        if processor.thoughts or processor.text:
            print(file=out)
        for call in tool_calls:
            print(f"🔧 {format_tool_call(call.name, call.raw_arguments or call.arguments)}", file=out)

    def generate(self) -> Response:
        """Run the streaming generation with retry loop and monitoring."""
        import sys
        from .terminal import wait_retry, error
        from .monitor import StreamProcessor

        last_exception = None
        for attempt in range(DEFAULT_MAX_ATTEMPTS, 0, -1):
            processor = StreamProcessor(
                file=self.file,
                max_length=self.max_length,
                check_repetition=self.check_repetition,
                markdown=self.markdown,
            )
            chunks = []
            try:
                # per attempt, so a retry's countdown is not counted as processing time
                start_time = time.monotonic()
                stream = self.make_stream()
                with processor:
                    for chunk in stream:
                        chunks.append(chunk)
                        if not self.process_chunk(chunk, processor):
                            if hasattr(stream, "close"):
                                stream.close()
                            elif hasattr(stream, "_client") and hasattr(stream._client, "close"):
                                stream._client.close()
                            break
                    # inside the block, so the processor knows before it finalizes
                    tool_calls = self.extract_tool_calls(chunks)
                    if tool_calls:
                        processor.newline_if_empty = False
                self.finalize_stream(processor)
                end_time = time.monotonic()  # after finalize_stream, which may still flush buffered text

                raw_usage = self.extract_usage(chunks)
                provider_data = self.extract_provider_data(chunks, tool_calls) if tool_calls else None
                self.show_tool_calls(tool_calls, processor)

                return Response(
                    model=self.model,
                    config=self.config,
                    contents=self.contents,
                    response=stream,
                    chunks=chunks,
                    thoughts=processor.thoughts,
                    text=processor.text,
                    repetition=processor.repetition_detected,
                    max_length=processor.max_length_exceeded,
                    usage=Usage(raw=raw_usage) if raw_usage is not None else None,
                    start_time=start_time,
                    thoughts_start_time=processor.thoughts_start_time,
                    text_start_time=processor.text_start_time,
                    end_time=end_time,
                    tool_calls=tool_calls,
                    provider_data=provider_data,
                )

            except Exception as e:
                last_exception = e
                err_info = self.handle_error(e)
                if err_info is None:
                    raise
                
                status_code = err_info.get("status_code")
                delay = err_info.get("delay") or DEFAULT_RETRY_DELAY

                error(f"API Error ({status_code}): {e}", file=self.file)

                if attempt == 1:
                    continue

                retry = DEFAULT_MAX_ATTEMPTS - attempt + 1
                max_retries = DEFAULT_MAX_ATTEMPTS - 1
                message = self.message.format(retry=retry, max_retries=max_retries)
                wait_retry(delay, message=message, file=self.file)
                continue

        if last_exception:
            raise RuntimeError("Max retries exceeded.") from last_exception
        raise RuntimeError("Max retries exceeded.")
