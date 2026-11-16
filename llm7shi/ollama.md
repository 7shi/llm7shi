# Ollama Integration Module

## Why This Implementation Exists

### Need for Local Model Support
**Problem**: Users required access to locally-hosted LLMs through Ollama for privacy-sensitive applications and offline usage scenarios where cloud-based APIs were not suitable.

**Solution**: Created dedicated Ollama integration that mirrors the existing OpenAI and Gemini API patterns, ensuring consistent interface across all supported backends.

### API Consistency Requirement
**Problem**: Each LLM provider has different streaming response formats and chunk structures, creating fragmented user experience when switching between providers.

**Solution**: Adopted unified Response object structure and streaming patterns from existing modules, allowing seamless provider switching without changing user code.

### Structured Output Compatibility (Historical)
**Problem**: In earlier Ollama versions, combining thinking mode with structured output (JSON format) caused malformed JSON responses due to Ollama API behavior, where extra characters were inserted at the beginning of responses.

**Solution**: Previously implemented automatic thinking disabling when `format` parameter was present (structured output mode). This ensured JSON validity while preserving thinking capabilities for plain text generation.

**Resolution**: Later Ollama versions resolved this incompatibility. The library now supports concurrent use of thinking and structured output modes. For detailed investigation of the original issue, see [docs/20250702-ollama-thinking.md](../docs/20250702-ollama-thinking.md).

### Connection Cleanup on Stream Interruption
**Problem**: When streaming is interrupted due to quality control checks (repetition detection, max length limits), the server-side computing session persists because httpx connection pooling keeps the TCP connection alive. This causes unnecessary resource consumption on the Ollama server.

**Solution**: Changed from convenience functions (`ollama.chat()`) to explicit `ollama.Client()` instantiation, providing access to the internal httpx client so the streaming loop can force connection closure. For detailed investigation and technical analysis, see [docs/20251204-ollama-cleanup.md](../docs/20251204-ollama-cleanup.md).

### Server-Side Repetition Abort
**Problem**: Since 0.34.1, Ollama aborts a stream once the same token (white space trimmed) comes more than 100 times in a row, ending it with `ResponseError: prediction aborted, token repeat limit reached`; the limit is fixed in `llm/llama_server.go` and cannot be configured. It can stop before our own check, whose first repetition check comes at 512 characters: a runaway dot leader (GLM-OCR writing a hundred dots where the page has twenty) is cut at about 200. Raised as an error, it lost the text generated so far and ended `llm7shi ocr`'s whole run on one page. (Before 0.34.1 the limit was 30 and the stream simply ended, as if finished, with no error.)

**Solution**: `make_stream()` wraps the stream and turns this one error into a repetition stop: the text so far is kept and `Response.repetition` is set, exactly as when our own check stops. Callers then handle it in the same way, e.g. `Client` regenerates and `llm7shi ocr` writes and lists the page. Other errors are raised as before. The error is matched by its message, as the server sends it with no status code of its own (`-1`).
