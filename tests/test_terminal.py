"""
Tests for terminal formatting.

ANSI escape sequences are hard to assert on directly, so tests check content
(markdown markers removed, expected text preserved) rather than exact
escape-sequence output — decoupling tests from ANSI implementation details.
"""

import pytest

from llm7shi.terminal import (
    bold,
    convert_markdown,
    MarkdownStreamConverter,
    ConsoleStream,
    AnswerStream,
    wait_retry,
    BOLD_ON,
    BOLD_OFF,
    CODE_ON,
    CODE_OFF,
    ITALIC_ON,
    INLINE_OFF,
    BLOCK_ON,
    BLOCK_OFF,
)


class TestBoldFunction:
    """Test simple bold text formatting"""
    
    def test_bold_simple_text(self):
        """Test bold formatting with simple text"""
        result = bold("Hello World")
        # Check that result contains the input text and has ANSI formatting
        assert "Hello World" in result
        assert len(result) > len("Hello World")  # Should be longer due to formatting
    
    def test_bold_empty_string(self):
        """Test bold formatting with empty string"""
        result = bold("")
        # Should still contain formatting codes even for empty string
        assert len(result) > 0
    
    def test_bold_with_special_characters(self):
        """Test bold formatting with special characters"""
        result = bold("Hello\nWorld!")
        # Should preserve special characters
        assert "Hello\nWorld!" in result
        assert "\n" in result


class TestConvertMarkdown:
    """Test one-shot markdown conversion"""
    
    def test_convert_single_bold(self):
        """Test conversion of single bold text"""
        text = "This is **bold** text"
        result = convert_markdown(text)
        # Should contain the plain text parts
        assert "This is " in result
        assert "bold" in result
        assert " text" in result
        # Should not contain markdown markers
        assert "**" not in result
    
    def test_convert_multiple_bold(self):
        """Test conversion of multiple bold sections"""
        text = "**First** bold and **second** bold"
        result = convert_markdown(text)
        assert "First" in result
        assert "second" in result
        assert " bold and " in result
        assert " bold" in result
        assert "**" not in result
    
    def test_convert_bold_at_start(self):
        """Test conversion of bold text at the start"""
        text = "**Bold** at start"
        result = convert_markdown(text)
        assert "Bold" in result
        assert " at start" in result
        assert "**" not in result
    
    def test_convert_bold_at_end(self):
        """Test conversion of bold text at the end"""
        text = "End with **bold**"
        result = convert_markdown(text)
        assert "End with " in result
        assert "bold" in result
        assert "**" not in result
    
    def test_convert_only_bold(self):
        """Test conversion of text that is entirely bold"""
        text = "**Everything is bold**"
        result = convert_markdown(text)
        assert "Everything is bold" in result
        assert "**" not in result
    
    def test_convert_no_bold(self):
        """Test conversion of text without bold formatting"""
        text = "Just plain text"
        result = convert_markdown(text)
        assert result == "Just plain text"
    
    def test_convert_empty_string(self):
        """Test conversion of empty string"""
        result = convert_markdown("")
        assert result == ""
    
    def test_convert_unclosed_bold(self):
        """Test conversion with unclosed bold marker"""
        text = "This has **unclosed bold"
        result = convert_markdown(text)
        # Should handle unclosed markers gracefully
        assert "This has " in result
        assert "unclosed bold" in result
    
    def test_convert_empty_bold(self):
        """Test conversion with empty bold markers"""
        text = "Empty **** bold markers"
        result = convert_markdown(text)
        assert "Empty " in result
        assert " bold markers" in result
    
    def test_convert_only_asterisks(self):
        """Test conversion with only asterisks"""
        text = "****"
        result = convert_markdown(text)
        # Should handle empty bold section
        assert len(result) >= 0
    
    def test_convert_bold_with_newlines(self):
        """Test conversion of bold text spanning multiple lines"""
        text = "**Bold\nacross\nlines**"
        result = convert_markdown(text)
        assert "Bold" in result
        assert "across" in result
        assert "lines" in result
        assert "\n" in result
        assert "**" not in result
    
    def test_convert_mixed_content(self):
        """Test conversion of mixed content with newlines"""
        text = "Regular text\n**Bold text**\nMore regular text"
        result = convert_markdown(text)
        assert "Regular text" in result
        assert "Bold text" in result
        assert "More regular text" in result
        assert "\n" in result
        assert "**" not in result

    def test_convert_single_italic(self):
        """Test conversion of single italic text"""
        text = "This is *italic* text"
        result = convert_markdown(text)
        assert ITALIC_ON in result
        assert INLINE_OFF in result
        assert "italic" in result
        # The italic markers are consumed
        assert "*" not in result

    def test_convert_list_marker_stays_literal(self):
        """A '* ' list marker (single '*' before a space) is left literal"""
        text = "* item one\n* item two"
        result = convert_markdown(text)
        # The asterisks are kept and no italic color is emitted
        assert "* item one" in result
        assert "* item two" in result
        assert ITALIC_ON not in result

    def test_convert_indented_list_marker_stays_literal(self):
        """An indented '  * ' list marker is also left literal"""
        text = "  * nested item"
        result = convert_markdown(text)
        assert "  * nested item" in result
        assert ITALIC_ON not in result

    def test_convert_italic_inside_bold_restores_bold(self):
        """Italic nested in bold restores the bold color when it closes"""
        text = "**bold *italic* bold**"
        result = convert_markdown(text)
        assert ITALIC_ON in result
        # Bold ON appears again after the italic closes (parent restored)
        assert result.count(BOLD_ON) >= 2
        assert "*" not in result


class TestMarkdownStreamConverter:
    """Test streaming markdown conversion"""
    # Covers markers split across feed() chunk boundaries, since the converter must
    # buffer/reassemble state across calls for real-time LLM streaming to render correctly
    
    def test_converter_initialization(self):
        """Test MarkdownStreamConverter initialization"""
        converter = MarkdownStreamConverter()
        assert converter.buffer == ""
        assert converter.bright_mode is False
    
    def test_converter_complete_bold_in_single_chunk(self):
        """Test complete bold formatting in single chunk"""
        converter = MarkdownStreamConverter()
        result = converter.feed("This is **bold** text")
        assert "This is " in result
        assert "bold" in result
        assert " text" in result
        assert "**" not in result
        assert converter.buffer == ""
    
    def test_converter_bold_across_chunks(self):
        """Test bold formatting split across multiple chunks"""
        converter = MarkdownStreamConverter()
        
        # Start bold but don't complete
        result1 = converter.feed("Start **bold")
        assert "Start " in result1
        assert "bold" in result1
        assert converter.buffer == ""
        
        # Complete the bold
        result2 = converter.feed(" text**")
        assert " text" in result2
        assert converter.buffer == ""
        assert converter.bright_mode is False
    
    def test_converter_opening_marker_split(self):
        """Test opening bold marker split across chunks"""
        converter = MarkdownStreamConverter()
        
        # Send partial opening marker
        result1 = converter.feed("Text *")
        assert result1 == "Text "
        assert converter.buffer == "*"
        
        # Complete opening marker and add content
        result2 = converter.feed("*bold content**")
        assert "bold content" in result2
        assert converter.buffer == ""
    
    def test_converter_closing_marker_split(self):
        """Test closing bold marker split across chunks"""
        converter = MarkdownStreamConverter()
        
        # Start and maintain bold state
        result1 = converter.feed("**bold content*")
        assert "bold content" in result1
        
        # Send final marker
        result2 = converter.feed("*")
        assert converter.buffer == ""
    
    def test_converter_multiple_bold_sections(self):
        """Test multiple bold sections in stream"""
        converter = MarkdownStreamConverter()
        
        result1 = converter.feed("**First**")
        assert "First" in result1
        assert "**" not in result1
        
        result2 = converter.feed(" and **Second**")
        assert " and " in result2
        assert "Second" in result2
        assert "**" not in result2
        
        assert converter.buffer == ""
    
    def test_converter_soft_newline_keeps_bold(self):
        """A single (soft) newline keeps bold active; a blank line resets it"""
        converter = MarkdownStreamConverter()

        # A soft newline after a non-empty line does not close bold
        result = converter.feed("**bold text\n")
        assert "bold text" in result
        assert "\n" in result
        assert converter.buffer == ""
        assert converter.bright_mode is True

        # A following blank line dissolves the stack and resets formatting
        result = converter.feed("\n")
        assert converter.bright_mode is False
    
    def test_converter_italic_in_single_chunk(self):
        """Test complete italic formatting in a single chunk"""
        converter = MarkdownStreamConverter()
        result = converter.feed("This is *italic* text")
        assert ITALIC_ON in result
        assert INLINE_OFF in result
        assert "italic" in result
        assert "*" not in result
        assert converter.buffer == ""

    def test_converter_italic_across_chunks(self):
        """Test italic with the closing '*' split into a separate chunk"""
        converter = MarkdownStreamConverter()

        # A lone trailing "*" is buffered until disambiguated
        result1 = converter.feed("Start *italic")
        assert "Start " in result1
        assert "italic" in result1
        assert ITALIC_ON in result1

        result2 = converter.feed("*")  # buffered, resolved on flush
        assert converter.buffer == "*"
        result2 += converter.flush()
        assert "*" not in (result1 + result2)

    def test_converter_bold_italic_triple_asterisk(self):
        """'***' opens bold then italic; closing '***' restores order"""
        converter = MarkdownStreamConverter()
        result = converter.feed("***both***") + converter.flush()
        assert BOLD_ON in result
        assert ITALIC_ON in result
        assert "both" in result
        assert "*" not in result
        assert converter.buffer == ""

    def test_converter_list_marker_stays_literal(self):
        """A '* ' list marker stays literal in streaming mode"""
        converter = MarkdownStreamConverter()
        result = converter.feed("* item one\n")
        assert "* item one" in result
        assert ITALIC_ON not in result
        assert converter.buffer == ""

    def test_converter_indented_list_marker_stays_literal(self):
        """An indented '  * ' list marker stays literal in streaming mode"""
        converter = MarkdownStreamConverter()
        result = converter.feed("  * nested\n")
        assert "  * nested" in result
        assert ITALIC_ON not in result
        assert converter.buffer == ""

    def test_converter_flush_lone_asterisk_literal(self):
        """A dangling lone '*' (chunk end, no open italic) stays literal on flush"""
        converter = MarkdownStreamConverter()
        result = converter.feed("text*")
        assert converter.buffer == "*"
        result += converter.flush()
        # Nothing follows it to open italic, so it is emitted literally
        assert "*" in result
        assert ITALIC_ON not in result

    def test_converter_flush_lone_asterisk_closes_italic(self):
        """A buffered lone '*' closes an already-open italic on flush"""
        converter = MarkdownStreamConverter()
        result = converter.feed("*italic")  # opens italic
        assert ITALIC_ON in result
        result += converter.feed("*")  # buffered
        assert converter.buffer == "*"
        result += converter.flush()
        assert "*" not in result

    def test_converter_newline_in_complete_bold(self):
        """Test newlines within properly closed bold"""
        converter = MarkdownStreamConverter()
        
        result = converter.feed("**bold\nwith\nnewlines**")
        assert "bold" in result
        assert "with" in result
        assert "newlines" in result
        assert "\n" in result
        assert "**" not in result
        assert converter.buffer == ""
    
    def test_converter_plain_text_only(self):
        """Test converter with plain text (no formatting)"""
        converter = MarkdownStreamConverter()
        
        result = converter.feed("Just plain text")
        assert result == "Just plain text"
        assert converter.buffer == ""
    
    def test_converter_empty_input(self):
        """Test converter with empty input"""
        converter = MarkdownStreamConverter()
        
        result = converter.feed("")
        assert result == ""
        assert converter.buffer == ""
    
    def test_converter_flush_with_pending_content(self):
        """Test flush method with pending content in buffer"""
        converter = MarkdownStreamConverter()
        
        # Leave some content in buffer
        converter.feed("**incomplete")
        
        # Flush should output remaining content and auto-close bold
        result = converter.flush()
        # The flush should contain some content (possibly just formatting codes)
        assert len(result) > 0
        assert converter.buffer == ""
        assert converter.bright_mode is False
    
    def test_converter_flush_empty_buffer(self):
        """Test flush method with empty buffer"""
        converter = MarkdownStreamConverter()
        
        result = converter.flush()
        assert result == ""
        assert converter.buffer == ""
    
    def test_converter_buffer_management(self):
        """Test buffer management with partial markers"""
        converter = MarkdownStreamConverter()
        
        # Partial marker should be buffered
        result1 = converter.feed("Text *")
        assert result1 == "Text "
        assert converter.buffer == "*"

        # A "*" followed by a non-space opens italic once the next chunk arrives
        result2 = converter.feed("regular")
        assert ITALIC_ON in result2
        assert "regular" in result2
        assert "*" not in result2
        assert converter.buffer == ""
    
    def test_converter_complex_streaming_scenario(self):
        """Test complex streaming scenario with multiple partial updates"""
        converter = MarkdownStreamConverter()
        
        # Simulate realistic streaming chunks
        chunks = [
            "This is a **str",
            "eaming** response with **mult",
            "iple** bold sections.\n**New line",
            " bold** text."
        ]
        
        results = []
        for chunk in chunks:
            results.append(converter.feed(chunk))
        
        full_result = "".join(results)
        # Check that key content words are preserved
        assert "This is a " in full_result
        assert "streaming" in full_result
        assert " response with " in full_result
        assert "multiple" in full_result
        assert " bold sections." in full_result
        assert "New line" in full_result
        assert " text." in full_result
        assert "**" not in full_result
    
    def test_converter_state_persistence(self):
        """Test that converter maintains state correctly across feeds"""
        converter = MarkdownStreamConverter()
        
        # Start a bold section
        converter.feed("Start **bold")
        
        # Continue without closing
        converter.feed(" content")
        
        # Finally close
        result = converter.feed("**")
        assert converter.bright_mode is False
        assert converter.buffer == ""


class TestInlineCodeAndFence:
    """Test inline `code` and fenced ``` block conversion"""
    # Toggling on every backtick would corrupt fences (```), which must be told apart
    # from a single inline backtick

    def test_inline_code_one_shot(self):
        """Inline code is colored and its backtick markers are removed"""
        result = convert_markdown("a `inline` b")
        assert "inline" in result
        assert CODE_ON in result
        assert CODE_OFF in result
        assert "`" not in result

    def test_inline_code_unclosed_closes_at_end(self):
        """Unclosed inline code is auto-closed at end of text"""
        result = convert_markdown("a `inline")
        assert result.endswith(CODE_OFF)
        assert "`" not in result

    def test_inline_code_persists_across_soft_newline(self):
        """Inline code persists across a soft newline and closes at end of text"""
        result = convert_markdown("a `inline\nmore")
        assert CODE_OFF in result
        # A soft newline keeps the code open, so the OFF code comes after it
        assert result.index("\n") < result.index(CODE_OFF)
        assert result.endswith(CODE_OFF)

    def test_inline_code_closes_at_blank_line(self):
        """Inline code is reset at a blank line"""
        result = convert_markdown("a `inline\n\nmore")
        # The OFF code is emitted at the blank line, before the second newline
        assert CODE_OFF in result
        assert result.index(CODE_OFF) < result.rindex("\n")

    def test_fence_is_not_inline(self):
        """A triple-backtick fence opens a block, not inline code"""
        result = convert_markdown("```\ncode\n```")
        assert BLOCK_ON in result
        assert BLOCK_OFF in result
        # Fence delimiters are kept literally; no inline blue toggles
        assert "```" in result
        assert CODE_ON not in result

    def test_fence_suppresses_formatting_inside(self):
        """Bold/inline markers inside a fence are left literal"""
        result = convert_markdown("```\n**x** and `y`\n```")
        assert "**x**" in result
        assert "`y`" in result

    def test_fence_distinguished_from_inline_same_text(self):
        """Inline code and a fence coexist correctly in one string"""
        result = convert_markdown("`in`\n```\nblock\n```")
        assert CODE_ON in result
        assert BLOCK_ON in result

    def test_unclosed_fence_closes_at_end(self):
        """An unclosed fenced block is closed at end of text"""
        result = convert_markdown("```\ncode")
        assert result.endswith(BLOCK_OFF)


class TestInlineCodeAndFenceStreaming:
    """Test streaming conversion of inline code and fences"""
    # Backtick runs can be split across chunks just like **, and must stay
    # equivalent to the one-shot conversion path

    def test_inline_split_across_chunks(self):
        """A backtick run split across chunks is buffered then resolved"""
        converter = MarkdownStreamConverter()
        out = converter.feed("a `code") + converter.feed("` b")
        out += converter.flush()
        assert "code" in out
        assert CODE_ON in out
        assert CODE_OFF in out
        assert "`" not in out
        assert converter.code_mode is False

    def test_fence_delimiter_split_across_chunks(self):
        """A ``` fence split across chunks still opens a block"""
        converter = MarkdownStreamConverter()
        out = converter.feed("`")
        # A lone trailing backtick is buffered (might grow into a fence)
        assert converter.buffer == "`"
        out += converter.feed("``\ncode\n```")
        out += converter.flush()
        assert BLOCK_ON in out
        assert BLOCK_OFF in out
        assert converter.code_block is False

    def test_streaming_matches_one_shot(self):
        """Streaming output matches the one-shot conversion"""
        text = "a `inline` b\n```py\nx=1 **not bold**\n```\nafter **bold**"
        one = convert_markdown(text)
        converter = MarkdownStreamConverter()
        out = ""
        for k in range(0, len(text), 3):
            out += converter.feed(text[k:k + 3])
        out += converter.flush()
        assert out == one

    def test_flush_closes_open_inline_code(self):
        """flush() closes an unclosed inline code section"""
        converter = MarkdownStreamConverter()
        converter.feed("`open and never closed ")
        result = converter.flush()
        assert CODE_OFF in result
        assert converter.code_mode is False

    def test_flush_closes_open_fence(self):
        """flush() closes an unclosed fenced block"""
        converter = MarkdownStreamConverter()
        converter.feed("```\nunclosed block\n")
        result = converter.flush()
        assert BLOCK_OFF in result
        assert converter.code_block is False


class TestNestedInlineFormatting:
    """Test inline `code` nested inside **bold** (stack-based restore)"""

    def test_code_inside_bold_restores_bold(self):
        """Closing inline code re-applies the surrounding bold color"""
        result = convert_markdown("**a `b` c**")
        # When the inline code closes, INLINE_OFF is immediately followed by
        # BOLD_ON so the trailing "c" stays bold.
        assert INLINE_OFF + BOLD_ON in result
        assert "**" not in result
        assert "`" not in result
        # The trailing "c" is between the restored BOLD_ON and the final OFF
        assert "c" in result
        assert result.endswith(BOLD_OFF)

    def test_code_inside_bold_streaming_matches_one_shot(self):
        """Nested formatting streams identically to the one-shot conversion"""
        text = "x **a `b` c** y"
        one = convert_markdown(text)
        converter = MarkdownStreamConverter()
        out = ""
        for k in range(0, len(text), 2):
            out += converter.feed(text[k:k + 2])
        out += converter.flush()
        assert out == one

    def test_markup_suppressed_inside_inline_code(self):
        """** inside inline code is literal, not a bold toggle"""
        result = convert_markdown("`a**b**c`")
        # The asterisks survive as literal content (no bold toggle applied)
        assert "a**b**c" in result
        assert CODE_ON in result
        assert result.endswith(CODE_OFF)


class TestNewlineSemantics:
    """Soft newlines keep formatting; blank lines reset the stack"""

    def test_soft_newline_keeps_bold_one_shot(self):
        """Bold persists across a single newline and closes at the final **"""
        result = convert_markdown("**a\nb**")
        # No reset between "a" and "b": the only OFF is the closing one at the end
        assert result.count(INLINE_OFF) == 1
        assert result.endswith(INLINE_OFF)

    def test_blank_line_resets_stack(self):
        """A blank line dissolves the stack (bold does not bleed past it)"""
        result = convert_markdown("**a\n\nb")
        # The reset is emitted at the blank line, before the second newline
        assert INLINE_OFF in result
        assert result.index(INLINE_OFF) < result.rindex("\n")
        # "b" after the blank line is not bold (no BOLD_ON after the reset)
        assert BOLD_ON not in result[result.index(INLINE_OFF):]
        assert result.endswith("b")

    def test_whitespace_only_line_counts_as_blank(self):
        """A line with only spaces is treated as blank"""
        result = convert_markdown("**a\n   \nb")
        # Reset happens at the whitespace-only line, before the final newline
        assert INLINE_OFF in result
        assert result.index(INLINE_OFF) < result.rindex("\n")

    def test_newline_semantics_streaming_matches_one_shot(self):
        """Soft/blank-line handling streams identically to one-shot"""
        text = "**a\nb** c\n\n**d\n\ne `f`\ng"
        one = convert_markdown(text)
        converter = MarkdownStreamConverter()
        out = ""
        for k in range(0, len(text), 3):
            out += converter.feed(text[k:k + 3])
        out += converter.flush()
        assert out == one


class TestWindowsConsoleIntegration:
    """Test Windows console compatibility"""
    # Verifies Colorama-based cross-platform ANSI support without needing a Windows test env
    
    def test_windows_console_import_works(self):
        """Test that terminal module imports successfully"""
        # Simply test that we can import the module without errors
        import llm7shi.terminal
        assert hasattr(llm7shi.terminal, 'bold')
        assert hasattr(llm7shi.terminal, 'convert_markdown')
        assert hasattr(llm7shi.terminal, 'MarkdownStreamConverter')


class TestEdgeCases:
    """Test edge cases and error conditions"""
    # Malformed/unclosed markers must degrade gracefully, not break or leave the terminal
    # in an inconsistent formatting state
    
    def test_many_consecutive_asterisks(self):
        """Test handling of many consecutive asterisks"""
        text = "Text with ******** asterisks"
        result = convert_markdown(text)
        # Should handle this gracefully
        assert "Text with" in result
        assert "asterisks" in result
    
    def test_nested_bold_markers(self):
        """Test handling of nested bold markers"""
        text = "**Outer **inner** content**"
        result = convert_markdown(text)
        # Should handle nested formatting reasonably
        assert "Outer" in result
        assert "inner" in result
        assert "content" in result
    
    def test_very_long_text(self):
        """Test handling of very long text"""
        long_text = "a" * 10000
        text = f"**{long_text}**"
        result = convert_markdown(text)
        assert long_text in result
        # Should not contain markdown markers
        assert "**" not in result


class TestConsoleStream:
    """Test ConsoleStream functionality"""
    # Line buffering, dynamic countdown padding, and retry-handler delegation must hold
    # across different console targets (Rich, sys.stdout, or a mock file)

    def test_console_print_buffered(self):
        """Test ConsoleStream line-buffered mode with print-based console"""
        from unittest.mock import MagicMock
        mock_console = MagicMock()
        stream = ConsoleStream(mock_console, line_buffered=True)

        stream.write("hello\nworld\n")
        # should call mock_console.print for each line
        mock_console.print.assert_any_call("hello", end="\n", highlight=False)
        mock_console.print.assert_any_call("world", end="\n", highlight=False)
        assert mock_console.print.call_count == 2

        mock_console.reset_mock()
        stream.write("part1")
        mock_console.print.assert_not_called()
        stream.write("part2\n")
        mock_console.print.assert_called_once_with("part1part2", end="\n", highlight=False)

    def test_console_print_unbuffered(self):
        """Test ConsoleStream unbuffered mode with print-based console"""
        from unittest.mock import MagicMock
        mock_console = MagicMock()
        stream = ConsoleStream(mock_console, line_buffered=False)

        stream.write("hello\n")
        mock_console.print.assert_called_once_with("hello\n", end="", highlight=False)

        mock_console.reset_mock()
        stream.write("partial")
        mock_console.print.assert_called_once_with("partial", end="", highlight=False)

    def test_write_method_buffered(self):
        """Test ConsoleStream line-buffered mode with file-like console"""
        from io import StringIO
        mock_file = StringIO()
        stream = ConsoleStream(mock_file, line_buffered=True)

        stream.write("hello\nworld\n")
        assert mock_file.getvalue() == "hello\nworld\n"

        stream.write("partial")
        assert mock_file.getvalue() == "hello\nworld\n"
        stream.end()
        assert mock_file.getvalue() == "hello\nworld\npartial\n"

    def test_write_method_unbuffered(self):
        """Test ConsoleStream unbuffered mode with file-like console"""
        from io import StringIO
        mock_file = StringIO()
        stream = ConsoleStream(mock_file, line_buffered=False)

        stream.write("hello\n")
        assert mock_file.getvalue() == "hello\n"

        stream.write("partial")
        assert mock_file.getvalue() == "hello\npartial"
        stream.end()
        assert mock_file.getvalue() == "hello\npartial"

    def test_fallback_print(self):
        """Test ConsoleStream fallback print when console has neither print nor write"""
        from unittest.mock import patch
        stream = ConsoleStream(None, line_buffered=True)
        with patch("builtins.print") as mock_print:
            stream.write("hello\n")
            mock_print.assert_called_once_with("hello", end="\n")

    def test_wait_retry_default_fallback(self):
        """Test wait_retry falls back to standard countdown printing"""
        from unittest.mock import MagicMock, patch
        mock_console = MagicMock()
        stream = ConsoleStream(mock_console)

        with patch("time.sleep") as mock_sleep:
            stream.wait_retry(2, message="Waiting...")
            assert mock_sleep.call_count == 3  # for 2, 1, 0 (includes 0s margin)
            mock_console.print.assert_any_call("\rWaiting... 2s", end="", highlight=False)
            mock_console.print.assert_any_call("\rWaiting... 1s", end="", highlight=False)
            mock_console.print.assert_any_call("\rWaiting... 0s", end="", highlight=False)
            mock_console.print.assert_any_call("", end="\n", highlight=False)

    def test_error_default_fallback(self):
        """Test error falls back to standard print"""
        from unittest.mock import MagicMock
        mock_console = MagicMock()
        stream = ConsoleStream(mock_console)

        stream.error("Error occurred")
        mock_console.print.assert_called_once_with("Error occurred", end="\n", highlight=False)

    def test_console_stream_subclassing(self):
        """Test subclassing ConsoleStream and overriding hooks"""
        from unittest.mock import MagicMock
        
        class CustomConsoleStream(ConsoleStream):
            def print(self, text, end="\n"):
                self._console.write(f"PRINT: {text}{end}")
            
            def wait_retry(self, delay, message="Retrying..."):
                self._console.write(f"RETRY: {message} {delay}s")
                
            def error(self, text):
                self._console.write(f"ERROR: {text}")

        mock_console = MagicMock()
        stream = CustomConsoleStream(mock_console)
        
        stream.write("hello\n")
        mock_console.write.assert_called_with("PRINT: hello\n")
        
        mock_console.reset_mock()
        stream.wait_retry(5, "Wait")
        mock_console.write.assert_called_with("RETRY: Wait 5s")
        
        mock_console.reset_mock()
        stream.error("Failed")
        mock_console.write.assert_called_with("ERROR: Failed")



class TestAnswerStream:
    """Text goes to the wrapped stream; error()/wait_retry() hooks go to stderr."""

    def test_text_to_out_hooks_to_stderr(self, capsys):
        from io import StringIO
        from unittest.mock import patch

        out = StringIO()
        stream = AnswerStream(out)
        stream.write("answer")
        stream.flush()
        stream.error("warning")
        with patch("time.sleep"):
            stream.wait_retry(1, message="Waiting...")
        assert out.getvalue() == "answer"
        assert capsys.readouterr().err == "warning\n\rWaiting... 1s\rWaiting... 0s\n"

    def test_side_files_are_current_stderr(self, monkeypatch):
        from io import StringIO
        import sys

        err = StringIO()
        monkeypatch.setattr(sys, "stderr", err)
        stream = AnswerStream(StringIO())
        assert stream.thoughts_file is err and stream.tool_calls_file is err


class TestModuleWaitRetry:
    """Test module-level wait_retry function"""
    # Same countdown/formatting guarantees as ConsoleStream, exercised via the module-level entry point

    def test_module_wait_retry(self):
        from unittest.mock import patch
        from io import StringIO

        mock_file = StringIO()
        with patch("time.sleep") as mock_sleep:
            wait_retry(2, message="Waiting...", file=mock_file)
            assert mock_sleep.call_count == 3
            assert mock_file.getvalue() == "\rWaiting... 2s\rWaiting... 1s\rWaiting... 0s\n"