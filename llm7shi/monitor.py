"""Stream output monitor for detecting repetition and max length.

Whitespace detection uses weighted calculation:
- Newlines (\n, \r\n, \r): weight 8
- Tabs (\t): weight 4
- Spaces and other whitespace: weight 1
- Threshold: 512 weighted units
"""
import sys
import time
from typing import Optional
from math import ceil
import re

from .terminal import MarkdownStreamConverter, PlainStreamConverter

# Lookup table for required repetitions (pattern_len 1-20)
# Generated dynamically by _initialize_required_reps_table()
_REQUIRED_REPS_TABLE = {}


def _initialize_required_reps_table():
    """Initialize the required repetitions lookup table using dynamic base algorithm.

    Uses base=340 with monotonic non-decreasing constraint to generate
    required repetitions for pattern lengths 1-20.
    """
    global _REQUIRED_REPS_TABLE

    base = 340  # tuned to stay coordinated with the whitespace threshold (512); see docs/20251206-repetition-threshold.md
    prev_total = 0

    for pattern_len in range(1, 21):
        required_reps = base // pattern_len
        total = required_reps * pattern_len

        # Ensure monotonic non-decreasing
        if total < prev_total:
            total = prev_total
            required_reps = ceil(total / pattern_len)
            total = required_reps * pattern_len

        _REQUIRED_REPS_TABLE[pattern_len] = required_reps

        base = total
        prev_total = total


def _calculate_required_reps(pattern_len: int) -> int:
    """Calculate required repetitions for a given pattern length.

    Uses lookup table for pattern lengths 1-20 (generated from base=340),
    then returns fixed value of 20 for longer patterns.

    Args:
        pattern_len: Length of the pattern to check

    Returns:
        int: Number of repetitions required for this pattern length
    """
    # Initialize table on first use
    if not _REQUIRED_REPS_TABLE:
        _initialize_required_reps_table()

    # For patterns >= 21 characters, use fixed repetition count
    if pattern_len >= 21:
        return 20

    # For patterns < 21, use lookup table
    return _REQUIRED_REPS_TABLE[pattern_len]


def _check_quasi_repetition(text: str, pattern: str, required_reps: int) -> bool:
    """Check if text ends with pattern repeating with valid gaps.

    A pattern is considered repeating if it appears multiple times at the end
    of the text, with gaps between occurrences that are shorter than the pattern
    itself. This allows detection of quasi-repetition like "foo1foo2foo3..."
    where gaps ("1", "2", "3") are shorter than the pattern ("foo").

    Args:
        text: Text to check
        pattern: The pattern to look for
        required_reps: Minimum number of pattern occurrences needed

    Returns:
        bool: True if quasi-repetition detected, False otherwise
    """
    pattern_len = len(pattern)
    if not pattern_len:
        return False
    text_len = len(text)

    # Must end with pattern
    if not text.endswith(pattern):
        return False

    # Quick check: exact repetition (fastest path)
    if text.endswith(pattern * required_reps):
        return True

    # Scan backward for quasi-repetition using rfind()
    reps = 1
    pos = text_len - pattern_len

    while reps < required_reps and pos > 0:
        # Use rfind to find the previous occurrence of the pattern
        prev_pos = text.rfind(pattern, 0, pos)

        if prev_pos == -1:
            # No more occurrences found
            break

        # Calculate the gap between the current and previous pattern
        gap_len = pos - (prev_pos + pattern_len)

        # The gap must be shorter than the pattern itself
        if gap_len >= pattern_len:
            # Invalid gap, repetition chain is broken
            break

        # Valid quasi-repetition found, continue searching from the new position
        reps += 1
        pos = prev_pos

    return reps >= required_reps


def detect_repetition(text: str, threshold: Optional[int] = None) -> bool:
    """Detect if text has repetitive patterns (including quasi-repetition).

    Checks for patterns of 1-threshold characters that repeat based on
    pattern length: shorter patterns need more repetitions, longer patterns
    need fewer (minimum 20 repetitions for patterns >= 21 chars).

    Also detects quasi-repetition where patterns repeat with gaps shorter
    than the pattern length (e.g., "foo1foo2foo3..." where gaps "1", "2", "3"
    are shorter than pattern "foo").

    Args:
        text: Text to check for repetitions
        threshold: Maximum pattern length to check (default: len(text)/10)

    Returns:
        bool: True if repetition detected, False otherwise
    """
    # Set default threshold based on text length
    if threshold is None:
        threshold = len(text) // 10

    # Phase 1: Check patterns from 1 to 10 characters
    for pattern_len in range(1, min(10, threshold) + 1):
        # Calculate required repetitions
        required_reps = _calculate_required_reps(pattern_len)

        # Break early if text is too short based on pattern length
        if pattern_len * required_reps > len(text):
            break

        # Extract pattern from the end
        pattern = text[-pattern_len:]

        # Check for exact or quasi-repetition
        if _check_quasi_repetition(text, pattern, required_reps):
            return True

    # Phase 2: Handle patterns > 10 characters
    if threshold <= 10:
        return False

    # For patterns > 10, they must contain the 10-char pattern
    # Use rfind optimization
    suffix_marker = text[-10:]  # Last 10 characters as a marker

    # Find all occurrences of suffix_marker and check patterns
    search_end = len(text) - 10
    min_search_pos = max(search_end - threshold, 0)
    while True:
        pos = text[:search_end].rfind(suffix_marker)

        # Stop if we've gone beyond the threshold limit
        if pos < min_search_pos:
            break

        # Extract the candidate pattern from this position to end
        candidate_pattern = text[pos + 10:]

        # Check for exact or quasi-repetition
        required_reps = _calculate_required_reps(len(candidate_pattern))
        if _check_quasi_repetition(text, candidate_pattern, required_reps):
            return True

        # Continue searching before this position
        search_end = pos

    return False


def _calculate_trailing_whitespace_weight(text: str) -> int:
    """Calculate weighted count of trailing whitespace.

    Different whitespace types have different weights:
    - Newlines (\n, \r\n, \r): weight 8 each
    - Tabs (\t): weight 4 each
    - Spaces and other whitespace: weight 1 each

    Args:
        text: Text to analyze

    Returns:
        int: Total weighted count of trailing whitespace
    """
    stripped_len = len(text.rstrip())
    diff = len(text) - stripped_len

    if diff == 0:
        return 0

    trailing = text[stripped_len:]

    # Start with base weight (all characters have at least weight 1)
    weight = diff

    # Add extra weight for special characters
    weight += trailing.count("\n") * 7  # Newlines: 8 - 1 = 7 extra
    weight += trailing.count("\t") * 3  # Tabs: 4 - 1 = 3 extra

    # Standalone \r (not part of \r\n)
    standalone_r = trailing.count("\r") - trailing.count("\r\n")
    weight += standalone_r * 7  # Standalone \r: 8 - 1 = 7 extra

    # Adjust for \r\n pairs (2 chars but should be weight 8, not 9)
    weight -= trailing.count("\r\n")

    return weight


class StreamMonitor:
    """Monitors streaming text output for repetition patterns and max length."""

    def __init__(self, converter, max_length=None, check_repetition=True, filter=None):
        """Initialize the stream monitor.

        Args:
            converter: MarkdownStreamConverter instance for formatting output
            max_length: Maximum length of generated text (None for no limit)
            check_repetition: Whether to check for repetitive patterns
            filter: Optional filter for processing content (e.g., GptOssTemplateFilter)
        """
        self.converter = converter
        self.max_length = max_length
        self.check_repetition = check_repetition
        self.filter = filter
        self.repetition_detected = False
        self.max_length_exceeded = None
        # frequent enough to catch problems early without wasting tokens; cheap since
        # detect_repetition is O(1)-ish per call (see docs/20250629-repetition-detection.md)
        self.check_interval = 128  # Check trailing whitespace every 128 characters
        self.whitespace_threshold = self.check_interval * 4  # 512 weighted units for detection
        self.next_check = self.check_interval  # Initial whitespace check
        self.rep_check_interval = 4  # Check repetition every check_interval * 4 = 512 characters
        self.rep_check_count = 0  # Counter for repetition check frequency
    
    def check(self, text, file=None):
        """Check text for repetition and max length violations.
        
        Args:
            text: The accumulated text to check
            file: Optional file to write warning messages to
            
        Returns:
            bool: True if generation should continue, False if it should stop.
            Caller (each provider) is responsible for its own connection cleanup on False.
        """
        # Check max_length first
        if self.max_length is not None and len(text) >= self.max_length:
            self.max_length_exceeded = self.max_length
            if file:
                self._warn("Max length reached, stopping generation", file)
            return False
        
        # Check for repetition if enabled
        if self.check_repetition and len(text) >= self.next_check:
            # Check for weighted trailing whitespace (newlines: 8×, tabs: 4×, spaces: 1×)
            if _calculate_trailing_whitespace_weight(text) >= self.whitespace_threshold:
                self.repetition_detected = True
                if file:
                    self._warn("Excessive whitespace detected, stopping generation", file)
                return False
            
            self.next_check += self.check_interval
            
            # Check for repetition every 512 characters
            self.rep_check_count += 1
            if self.rep_check_count >= self.rep_check_interval:
                if detect_repetition(text):
                    self.repetition_detected = True
                    if file:
                        self._warn("Repetition detected, stopping generation", file)
                    return False
                self.rep_check_count = 0

        return True

    def _warn(self, message, file):
        """Show a stop warning, through the stream's error() hook when it has one
        (see terminal.error), so a caller keeping the stream for the answer alone
        can send warnings elsewhere."""
        if hasattr(file, "error"):
            file.error(f"⚠️ {message}")
        else:
            print(self.converter.feed(f"\n\n⚠️ **{message}**\n"), file=file)


THINKING_HEADER = "🤔 **Thinking...**\n"
ANSWER_HEADER = "\n💡 **Answer:**\n"


class StreamProcessor:
    """Manages the thinking/answer display state machine shared by all providers.

    Owns a MarkdownStreamConverter and two StreamMonitor instances (one for the
    answer, one for the thoughts). Providers feed raw chunks via add_thought() and
    add_text(); this class emits the thinking/answer headers once each, streams the
    formatted output to the terminal, accumulates the raw text, and runs repetition /
    max-length monitoring.

    Display-only blank-line suppression: leading newlines at the start of each
    section are dropped, and trailing newlines are held back from the terminal, so
    that exactly one blank line separates the thinking and answer sections (and no
    leading or trailing blank lines remain). The accumulated thoughts / text always
    preserve the server output verbatim, since stripping newlines there would
    desync the conversation history from the server-side KV cache on resend.
    """

    def __init__(self, file=sys.stdout, max_length=None, check_repetition=True, markdown=True):
        """Initialize the stream processor.

        Args:
            file: Output file for streaming display (None to suppress display)
            max_length: Maximum length of the answer text (None for no limit)
            check_repetition: Whether to check for repetitive patterns
            markdown: Whether to convert Markdown into terminal formatting
                (False keeps the displayed text raw, e.g. for a pipe or a file)
        """
        self.converter = MarkdownStreamConverter() if markdown else PlainStreamConverter()
        self.file = file
        # A stream can name another one for the thinking section (its header through
        # the answer header), e.g. AnswerStream's stderr, so the answer stream holds
        # the answer alone. _out is where display goes now; _last_char tracks it.
        self._thoughts_file = getattr(file, "thoughts_file", None) or file
        self._out = file
        self.thoughts = ""  # Raw server thoughts (verbatim)
        self.text = ""      # Raw server answer text (verbatim)
        self._thoughts_shown = False
        self._answer_shown = False
        # set on the first non-empty chunk of each section, before display, so they
        # mark arrival rather than when buffered markdown reaches the terminal
        self.thoughts_start_time: Optional[float] = None
        self.text_start_time: Optional[float] = None
        self._held = ""  # Trailing newlines held back from display only
        self._leading = True  # Drop leading newlines at the start of a section
        self._last_char = ""  # Last character written to the display
        # cleared for a response of tool calls only, whose 🔧 lines follow right
        # after the parameter display's blank line instead of a second one
        self.newline_if_empty = True
        self._answer_monitor = StreamMonitor(
            self.converter, max_length=max_length, check_repetition=check_repetition
        )
        self._thoughts_monitor = StreamMonitor(
            self.converter, max_length=None, check_repetition=check_repetition
        )

    def add_thought(self, chunk: str) -> bool:
        """Accumulate and display a thinking chunk.

        Args:
            chunk: Raw thinking text chunk from the provider stream

        Returns:
            bool: True if generation should continue, False if it should stop
        """
        if not chunk:
            return True
        if self.thoughts_start_time is None:
            self.thoughts_start_time = time.monotonic()
        if not self._thoughts_shown:
            # a thought after the answer started stays in the answer stream, where
            # the display left off (no second header)
            if not self._answer_shown:
                self._switch(self._thoughts_file)
            self._emit_header(THINKING_HEADER)
            self._thoughts_shown = True
        self.thoughts += chunk  # Store verbatim
        self._emit_stream(chunk)
        return self._thoughts_monitor.check(self.thoughts, self.file)

    def add_text(self, chunk: str) -> bool:
        """Accumulate and display an answer chunk.

        Args:
            chunk: Raw answer text chunk from the provider stream

        Returns:
            bool: True if generation should continue, False if it should stop
        """
        if not chunk:
            return True
        if self.text_start_time is None:
            self.text_start_time = time.monotonic()
        if self._thoughts_shown and not self._answer_shown:
            self._close_section()
            self._emit_header(ANSWER_HEADER)
            self._switch(self.file)
            self._answer_shown = True
        self.text += chunk  # Store verbatim
        self._emit_stream(chunk)
        return self._answer_monitor.check(self.text, self.file)

    def __enter__(self) -> "StreamProcessor":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        """Flush buffered output and reset terminal formatting on block exit.

        Runs whether the streaming loop finished normally or was broken off by an
        exception (or interrupt), so the terminal is never left in a bold/colored
        state. Returning None lets any in-flight exception propagate unchanged.
        """
        self.finalize()

    def finalize(self) -> None:
        """Flush any buffered display output and ensure a single trailing newline.

        Resolves any incomplete markdown markers, closes open formatting, and
        emits a trailing newline. Safe to use both on normal completion and when
        a stream is aborted: a half-formed marker is at worst rendered literally,
        and the trailing newline keeps a following exception traceback readable.
        """
        self._close_section()
        remaining = self.converter.flush()
        if remaining:
            self._write(remaining)
        # Match the providers' "ensure trailing newline" behavior (and emit one for
        # empty output, where _last_char is still "").
        if self.file and self._last_char != "\n" and (self._last_char or self.newline_if_empty):
            print(flush=True, file=self._out)
            self._last_char = "\n"

    def stop_for_repetition(self, message: str) -> None:
        """Record a repetition found outside the monitors (e.g. by the server), so the
        response reports it like one found here."""
        self._answer_monitor.repetition_detected = True
        if self.file:
            self._answer_monitor._warn(message, self.file)

    @property
    def repetition_detected(self) -> bool:
        return (
            self._answer_monitor.repetition_detected
            or self._thoughts_monitor.repetition_detected
        )

    @property
    def max_length_exceeded(self):
        return self._answer_monitor.max_length_exceeded

    def _write(self, s: str) -> None:
        """Print already-converted output and track the last displayed character."""
        if not s or not self.file:
            return
        print(s, end="", flush=True, file=self._out)
        self._last_char = s[-1]

    def _switch(self, out) -> None:
        """Send further display to `out`; a no-op when it is the current stream."""
        if out is not self._out:
            self._out = out
            self._last_char = ""  # nothing shown there yet as far as this response goes

    def _emit_header(self, header: str) -> None:
        """Display a section header (reproduces ``print(converter.feed(header))``)."""
        if self.file:
            # The trailing "\n" matches print()'s default line ending in the original
            # provider code, leaving one blank line after the header.
            self._write(self.converter.feed(header) + "\n")

    def _emit_stream(self, chunk: str) -> None:
        """Display a content chunk, holding back trailing newlines (blank lines).

        Trailing newlines are cached in ``self._held`` so they are not shown until
        more non-newline content arrives in the same section. Internal blank lines
        are therefore preserved, while trailing blank lines at a section boundary can
        be discarded by ``_close_section()``. Leading newlines at the start of a
        section are dropped outright (``self._leading``) so a section never opens with
        blank lines. Display only; never alters accumulation.
        """
        if not self.file:
            return
        data = self._held + chunk
        body = data.rstrip("\n")
        self._held = data[len(body):]
        if self._leading:
            body = body.lstrip("\n")  # display-only: drop leading blank lines
            if body:
                self._leading = False
        if body:
            self._write(self.converter.feed(body))

    def _close_section(self) -> None:
        """Discard held trailing blank lines, reset markdown formatting, and close
        an open display line.

        Drops the cached trailing newlines so no extra blank lines leak across the
        thinking->answer boundary or before finalize. The converter's inline format
        stack (bold/italic/code) and code-block background are shared across both
        sections, so an unclosed marker at the end of one section (e.g. a stray
        "**" the model never closed) would otherwise bleed into the next; flushing
        here forces it closed. Finally emits a single newline if the last displayed
        character did not already end the line. Combined with the leading "\\n" of
        ANSWER_HEADER, this yields exactly one blank line at the boundary regardless
        of how many newlines the model emitted.
        """
        self._held = ""
        self._leading = True  # Next section also drops its leading blank lines
        # flush() closes any open formatting; empty when nothing was left open
        remaining = self.converter.flush()
        if remaining:
            self._write(remaining)
        if self.file and self._last_char not in ("", "\n"):
            self._write(self.converter.feed("\n"))


class GptOssTemplateFilter:
    """Filter for parsing gpt-oss template format with channel-based output.

    Parses control tokens like <|channel|>analysis/final<|message|> to separate
    thoughts (analysis channel) from final text (final channel).

    Stateful buffer-based parsing (not naive string matching) because control tokens
    can arrive split across separate stream chunks.
    """

    def __init__(self):
        """Initialize the filter."""
        self.thoughts = ""
        self.text = ""
        self.buffer = ""
        self.channel = None  # None, 'analysis', or 'final'
        self.expecting_channel_name = False  # True after <|channel|> token
        self.expecting_role_name = False  # True after <|start|> token

        # Control tokens to detect
        self.control_tokens = [
            '<|channel|>',
            '<|message|>',
            '<|start|>',
            '<|end|>',
        ]

    def feed(self, content: str) -> str:
        """Process content and extract thoughts/text based on channels.

        Args:
            content: Raw content chunk from stream

        Returns:
            str: Filtered content for display (final channel only)
        """
        self.buffer += content
        output = ""

        # Process buffer to detect control tokens and channel switches
        while self.buffer:
            # If we're expecting a role name, extract and discard it
            # (role name after <|start|> is protocol structure, not output content)
            if self.expecting_role_name:
                # Common role names: 'assistant', 'user', 'system'
                role_names = ['assistant', 'user', 'system']
                role_found = False
                for role in role_names:
                    if self.buffer.startswith(role):
                        self.buffer = self.buffer[len(role):]
                        self.expecting_role_name = False
                        role_found = True
                        break

                if role_found:
                    continue
                else:
                    # Buffer might be too short, wait for more content
                    if any(role.startswith(self.buffer) for role in role_names):
                        break
                    else:
                        # Not a valid role name, treat as normal content
                        self.expecting_role_name = False

            # If we're expecting a channel name, extract it
            if self.expecting_channel_name:
                # Try to extract channel name
                if self.buffer.startswith('analysis'):
                    self.channel = 'analysis'
                    self.buffer = self.buffer[len('analysis'):]
                    self.expecting_channel_name = False
                    continue
                elif self.buffer.startswith('final'):
                    self.channel = 'final'
                    self.buffer = self.buffer[len('final'):]
                    self.expecting_channel_name = False
                    continue
                else:
                    # Buffer might be too short, wait for more content
                    # Check if buffer could be start of 'analysis' or 'final'
                    if ('analysis'.startswith(self.buffer) or
                        'final'.startswith(self.buffer)):
                        break
                    else:
                        # Not a valid channel name, treat as normal content
                        self.expecting_channel_name = False

            # Check for control tokens
            token_found = False
            for token in self.control_tokens:
                if self.buffer.startswith(token):
                    self.buffer = self.buffer[len(token):]
                    token_found = True

                    # Handle channel token
                    if token == '<|channel|>':
                        self.expecting_channel_name = True
                    elif token == '<|start|>':
                        self.expecting_role_name = True

                    break

            if token_found:
                continue

            # No control token found, process regular content
            # Look ahead to see if a control token is starting (avoids delaying output
            # any more than needed to detect a possible token boundary)
            min_pos = len(self.buffer)
            for token in self.control_tokens:
                # Check if buffer might be starting a control token
                for i in range(1, min(len(token), len(self.buffer)) + 1):
                    if token.startswith(self.buffer[-i:]):
                        min_pos = len(self.buffer) - i
                        break

            if min_pos == 0:
                # Entire buffer might be start of a control token
                break

            # Extract content up to potential control token
            content_chunk = self.buffer[:min_pos]
            self.buffer = self.buffer[min_pos:]

            # Route to appropriate channel
            if self.channel == 'analysis':
                self.thoughts += content_chunk
            elif self.channel == 'final':
                self.text += content_chunk
                output += content_chunk
            else:
                # No channel set, assume it's final text
                self.text += content_chunk
                output += content_chunk

        return output

    def flush(self) -> str:
        """Flush any remaining buffer content.

        Returns:
            str: Any remaining filtered content
        """
        if self.buffer:
            output = ""
            if self.channel == 'final' or self.channel is None:
                self.text += self.buffer
                output = self.buffer
            elif self.channel == 'analysis':
                self.thoughts += self.buffer
            self.buffer = ""
            return output
        return ""
