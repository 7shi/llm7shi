# Ollama's Token Repeat Limit

How a page of `llm7shi ocr` ended the whole run with `ResponseError: prediction aborted, token repeat limit reached`, what the Ollama server does behind that message, how llm7shi now handles it, and why the runaway itself is accepted as a limitation of GLM-OCR.

## Symptom

`llm7shi ocr` (GLM-OCR on Ollama 0.40.9-rc1) stopped in the first line of a table of contents, after the title and author, while writing the dot leader:

```
<title> <author> . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .
ResponseError: prediction aborted, token repeat limit reached (status code: -1)
```

The exception was not handled, so the text read so far was lost, no text file was written for the page, and the remaining pages of the run were never read.

## The Server Side

### Where the Limit Lives

In Ollama's `llm/llama_server.go`, the loop that relays llama-server's SSE stream compares each chunk's content, with white space trimmed, to the previous one:

```go
switch {
case strings.TrimSpace(lsResp.Content) == lastToken:
    tokenRepeat++
default:
    lastToken = strings.TrimSpace(lsResp.Content)
    tokenRepeat = 0
}
if tokenRepeat > 100 {
    slog.Debug("prediction aborted, token repeat limit reached")
    return fmt.Errorf("prediction aborted, token repeat limit reached")
}
```

The limit is a constant. No environment variable (all `OLLAMA_*` names in the installed binary were checked) and no request option changes it. Because white space is trimmed, `" ."` and `"."` count as the same token, so a dot leader is exactly what it catches.

### History

| Version | Limit | On reaching it |
|---|---|---|
| #3080 (2024-03) to 0.34.0 | 30 | `return ctx.Err()` |
| 0.34.1 and later (#18374, 2026-09-11) | 100 | `return fmt.Errorf(...)` |

Before 0.34.1 the context was not cancelled, so `ctx.Err()` was `nil`. In 0.30.6, the chat handler in `server/routes.go` treats a `nil` error from `Completion()` as the end of generation and closes the stream: no error is sent, and no `done: true` chunk either. To the client this looks like a finished response. The only trace is that the last chunk has `done: False`, so `Response.usage` is `None`.

0.30.6 is the version the book-transcription project, where `llm7shi ocr` came from, is deliberately pinned to. There, a page that hits the limit is cut silently and is not stopped by any check. The 31 identical tokens left at its end will probably trip `runaway()`'s run check (30 characters or more), so it is likely to be listed, but this was not verified. A legitimate run of more than 30 identical tokens is cut the same way.

### The Client Side

ollama-python raises `ResponseError(err)` when a streamed part carries an `error` field (`ollama/_client.py`). The HTTP status was already 200, so `status_code` keeps its default of `-1`. The error can only be told apart by its message.

## Was the Stop Wrong?

The first guess was that the server had stopped a legitimate dot leader that llm7shi's own check is tuned to let through. The page image showed otherwise: the leader in that line has about 20 dots, while the output had 102 when it was stopped. GLM-OCR had run away, and the server stopped it correctly. It got there before llm7shi's check, whose first repetition check comes at 512 characters; the dots took about 200.

## Change in llm7shi

`OllamaStreamGenerator.make_stream()` wraps the stream and catches this one `ResponseError`, matched by its message. `finalize_stream()` then calls `StreamProcessor.stop_for_repetition()`, which sets the repetition flag and shows the warning. The response comes back with the text so far and `Response.repetition` set, exactly as when llm7shi's own check stops. Every caller handles it unchanged: `Client` treats it as a quality failure, and `llm7shi ocr` writes the page and lists it as ran away. Any other `ResponseError` is raised as before.

The same run now ends normally:

```
⚠️ Repetition detected by the server, generation stopped (prediction aborted, token repeat limit reached (status code: -1))

Client: attempt 1/1 hit repetition

-> <page>.txt (ran away)

1 pages ran away (stopped or with a sign), written as they stood: <page>.png
```

This run also showed that the warning said `; regenerating` after the last attempt, where nothing is regenerated (here `retries=1`). The suffix is now shown only when another attempt follows.

Detecting the silent end of 0.30.6 (a stream with no `done: true` chunk) was considered and not implemented.

## Prompt Experiments

To avoid the runaway itself, the prompt was changed to ask GLM-OCR to leave out the dot leaders. Each output went to a separate directory so that the text already written was kept.

| Prompt | Result |
|---|---|
| `Text Recognition: Do not output dot leaders (". . .") between titles and page numbers.` | Same as the default |
| `Omit the dots between each title and its page number. Text Recognition:` | Same as the default |
| `Table Recognition:` (GLM-OCR's task prompt for tables) | Same as the default |

All three gave the same text up to the stop, with the same dots. GLM-OCR appears to be trained on fixed task prompts and to ignore free-form instructions; at temperature 0 the output did not move at all.

## Conclusion

The runaway on dot leaders is accepted as a limitation of GLM-OCR. With the change above, such a page no longer ends the run: it is written as it stood, listed, and completed by hand.

Approaches considered and not pursued:

- **Building Ollama with a higher limit**: the stop was correct here, and a patched build would have to be kept up with every Ollama update.
- **`repeat_penalty` and similar options**: may avoid the stop but change the text elsewhere, against the rule that `llm7shi ocr`'s request matches `ollama run`'s.
- **Splitting the image**: reading the table of contents and the body separately would keep the body clear of the runaway, but not stop it.
- **Another model for such pages**: a general VLM (e.g. Qwen3.5) should follow instructions, through `-m`.
- **Erasing the dot leaders from the image**: preprocessing with no guarantee of removing them cleanly.
