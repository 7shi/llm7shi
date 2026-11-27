# Reasoning Summary Parts Run Together

This document records why the reasoning summary of `openai:` and `chatgpt:` models was displayed without line breaks, what the stream actually contains, and how it was fixed.

## Symptom

With GPT reasoning models on the Responses API, the thinking section printed the summary as one unbroken line: headings such as `**Counting letter occurrences**` ran straight into the next one (`**A****B****C**`), which also broke the Markdown rendering.

## Investigation

The guess going in was that some chunk equivalent to a newline was being sent and dropped. To check, one `chatgpt:` request with `reasoning_effort="high"` was made and every raw event in `Response.chunks` was dumped.

The summary turned out to be structured on two levels:

- A response contains **several reasoning output items** (`output_index` 20, 21, 22, ... in the probe), one per reasoning step between other output.
- Each item contains **several summary parts** (`summary_index` 0, 1, 2, ...).

Every part arrives as the same event sequence:

```
response.reasoning_summary_part.added   (part.text = '')
response.reasoning_summary_text.delta   ... the part's text
response.reasoning_summary_text.done    (text = '**Revisiting divisor conditions and sums**')
response.reasoning_summary_part.done
```

Each part's text opens with a `**Title**` line and none ends in a newline, and no delta consisting of a newline appears between parts. The separator is therefore not a chunk at all: it is the structure itself, signaled by `response.reasoning_summary_part.added`. `OpenAIResponsesStreamGenerator.process_chunk` handled only `response.reasoning_summary_text.delta` and `response.output_text.delta`, so the part boundaries were discarded.

(On the ChatGPT plan with `summary: "auto"`, the parts in the probe consisted of the title line only; on the API they usually carry a body after the title. Both cases lose their separation the same way.)

## Fix

`process_chunk` now handles `response.reasoning_summary_part.added`: if any thought text has already been emitted, it adds `"\n\n"` before the new part. A blank line keeps each `**Title**` as its own Markdown paragraph. The first part adds nothing, so the thinking section does not start with blank lines.

Only the part event is needed. A new reasoning item always starts with a new part, so item boundaries are covered too, and handling `response.output_item.added` as well would double the separator.

Because `ChatGPTStreamGenerator` subclasses `OpenAIResponsesStreamGenerator`, the fix applies to both `openai:` and `chatgpt:`. The separator also goes into `Response.thoughts`, not only the terminal display, so stored thoughts keep the same paragraph structure.
