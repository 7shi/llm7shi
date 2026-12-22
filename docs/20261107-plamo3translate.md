# PLaMo 3 Translate on llama.cpp: `extra_body`, a Smart Constructor and `llm7shi translate`

This document covers how PLaMo 3 Translate was brought into llm7shi through llama.cpp. Three features came out of it: a generic `extra_body` parameter on `generate_with_schema()` and `Client`, a model-specific `Client.plamo3translate()` constructor, and the `llm7shi translate` command built on that constructor. Making the command's output usable in pipes also led to the `markdown` streaming option, committed separately before this work. The investigation was done against a real `llama-server` (build `b12128`) serving `plamo-3-translate-0.8b-Q4_K_M.gguf`.

Model card: https://huggingface.co/pfnet/plamo-3-translate-0.8b

## License of the Outputs

The translations quoted in this document, in the tables and in the `# ->` comments of the code examples, are outputs of PLaMo 3 Translate 0.8B (`plamo-3-translate-0.8b-Q4_K_M.gguf`). The model is provided under the [PLaMo Community License](https://plamo.preferredai.jp/info/plamo-community-license-en). Its terms on outputs, quoted from the `LICENSE/en` file of the model repository:

> Article 1 (Definitions)
>
> (6) "OUTPUT" means the results produced by the MODEL or DERIVED MODEL.

> Article 5 (Usage of Outputs)
>
> (1) The USER may publicly distribute the OUTPUT provided that the USER clearly indicates that it is the output of the MODEL or DERIVED MODEL.
>
> (2) If models are trained using the OUTPUT, those models shall be treated as DERIVED MODEL subject to this AGREEMENT's terms, and may only be used, distributed, and commercialized under the same license conditions.

> Article 10 (Ownership Rights)
>
> (3) All rights to the OUTPUT belong to the USER.

llm7shi itself contains no part of the model (weights, code, tokenizer or chat template); it only sends requests to a server running it.

## Background

PLaMo 3 Translate is a translation-only model from Preferred Networks. It is published in several sizes and formats, including GGUF for llama.cpp. Its native prompt format, PFML3, separates the parts of a request with special tokens (`<|plamo:tag|>`, `<|plamo:msg|>`, and so on). The translation options are written into those tags rather than given as instructions in the text:

- target and source language
- reference context
- a glossary
- plain or polite style for Japanese
- earlier source/translation pairs as history

The GGUF files embed a Jinja chat template that builds PFML3 from ordinary chat messages. The options come from template variables (`target_lang`, `source_lang`, `context`, `glossary`, `form`). With `llama-server --jinja`, these variables are sent per request as `chat_template_kwargs`. The GGUF model card gives the server command:

```bash
llama-server -m plamo-3-translate-0.8b-Q4_K_M.gguf -c 16384 --jinja --no-prefill-assistant
```

Two ways of calling the model were possible:

- Chat Completions, with the options in `chat_template_kwargs`
- the Completions API, with a hand-built PFML3 prompt

llm7shi only speaks Chat Completions for OpenAI-compatible servers, and the embedded template already does the PFML3 conversion. Chat Completions was therefore the natural fit, and no raw-prompt path was added.

## Findings on a Real Server

Before any library change, the model was called through curl and through the low-level `llm7shi.openai.generate_content()`. That function already forwards unknown keyword arguments, `extra_body` included, to `client.chat.completions.create()`. The translation options therefore worked with no library change, but only at this low level:

```python
from llm7shi.openai import generate_content

# OPENAI_BASE_URL points at the llama-server; the model name is ignored by the server
generate_content(
    [{"role": "user", "content": "会議は来週の月曜日に変更されました。"}],
    model="plamo-3-translate-0.8b-Q4_K_M",
    temperature=0,
    extra_body={"chat_template_kwargs": {"target_lang": "en"}},
)
# -> The meeting has been rescheduled for next Monday.
```

- **No stop sequences are needed.** The model card lists `["<|plamo:tag|>", "<|plamo:bos|>"]` as stop sequences. Without them, the server still ended with `finish_reason: "stop"` and nothing leaked into the text. The GGUF marks these tokens as end-of-generation, so llm7shi does not set `stop`.
- **The default target is Japanese, from any source language.** The embedded template defaults `target_lang` to `"ja"`. When `source_lang` is omitted, the prompt carries no source language at all and the model reads it from the text. English, French, Russian, German and Korean sources sent without options were all translated into Japanese. Without `form`, the style followed the source: plain (だ/である) from French, Russian and German, polite (です/ます) from English and Korean. A Japanese source came back as it was, with no error, because it was already in the target language. The `llama.cpp:` prefix alone therefore only covers the default direction. Losing `target_lang` changes the output without any error, which is why `extra_body` is rejected on vendors that would drop it (see below).
- **System messages are skipped.** The template ignores leading `system` turns, which it says it does for server probes. The model card describes a workaround for Ollama and LM Studio, which cannot send `chat_template_kwargs`: put the settings in a system message that starts with `[plamo-translate]`. That workaround does not apply to this GGUF on llama.cpp, so the options can only travel as template variables.
- **The template checks message shape.** It raises an exception unless the messages are source/translation pairs followed by exactly one user message. Two consecutive user messages are therefore rejected. That is what `Client` sends when a prompt is a list of strings.
- **One context example differed from the model card.** The model card's example translates 「かみを切りました。」 as "I cut the paper." when the context is origami. Here it came out as "I cut the hair." The same output came from a hand-built PFML3 prompt sent to `/v1/completions`. That rules out the template, so the difference comes from the 0.8B Q4_K_M model itself.

## Design

### `extra_body` instead of `chat_template_kwargs`

The first implementation added a dedicated `chat_template_kwargs` parameter. It was replaced by a generic `extra_body` before release. The OpenAI SDK merges `extra_body` into the request body for every Chat Completions vendor. Chat-template variables are only one of many server-specific fields, alongside things like llama.cpp's `top_k` and `min_p`, vLLM's guided decoding, and OpenRouter's `provider` routing. A parameter for one field would have left the others unreachable, which runs against the thin-wrapper principle.

`extra_body` is accepted for every OpenAI-compatible vendor: `openai:`, `llama.cpp:`, unprefixed non-Gemini models, and the `OPENAI_COMPATIBLE_VENDORS` (`openrouter:`, `groq:`, and so on). Template variables and server-specific sampling fields travel together:

```python
from llm7shi.compat import generate_with_schema

generate_with_schema(
    ["会議は来週の月曜日に変更されました。"],
    model="llama.cpp:",
    extra_body={"chat_template_kwargs": {"target_lang": "en"}, "top_k": 20},
)
```

### Merging with fields llm7shi sets itself

llm7shi already wrote into `extra_body` in two places:

- **OpenRouter** (`compat.py`): `reasoning.enabled`
- **`include_thoughts=False` on Chat Completions** (`openai.py`): `chat_template_kwargs.enable_thinking`

Both now merge into the caller's nested dict rather than replacing it. A caller's `reasoning.effort`, or their template variables, therefore survive. On a key clash llm7shi's value wins, because it comes from the explicit `include_thoughts` argument. Every merge works on a copy, so a dict that `Client` reuses across calls is never changed. An empty `extra_body` sends nothing.

```python
# openrouter:, include_thoughts=False
extra_body={"reasoning": {"effort": "high"}, "provider": {"sort": "price"}}
# sent: {"reasoning": {"effort": "high", "enabled": False}, "provider": {"sort": "price"}}

# llama.cpp:, include_thoughts=False
extra_body={"chat_template_kwargs": {"target_lang": "en"}}
# sent: {"chat_template_kwargs": {"target_lang": "en", "enable_thinking": False}}
```

> **Note (2026-12-23)**: On `openrouter:`, an explicit `reasoning_effort` argument is now a third such field. It replaces the caller's `reasoning.effort`, which survives as shown above only when the argument is not given. See the addendum in [20260607-openrouter-reasoning.md](20260607-openrouter-reasoning.md).

### Rejecting `google:` and `ollama:`

`compat.md` says that provider-specific parameters are ignored where unsupported, so code stays portable. `extra_body` is an exception: it raises `ValueError` before sending on `google:` and `ollama:`, which have no such mechanism. An empty model name is included, since it resolves to `google:`. The `target_lang` default shows why. A dropped field does not always produce an error. It can produce plausible output in a direction the caller did not ask for. This follows the precedent of `tools` combined with `schema`, which is also rejected rather than quietly altered.

```python
generate_with_schema(["..."], model="ollama:qwen3:4b", extra_body={"top_k": 20})
# ValueError: extra_body is not supported for ollama: (OpenAI-compatible vendors only)
```

Real OpenAI (`openai:` with no `base_url`) is not rejected. There the request goes to the Responses API, and the SDK forwards `extra_body` there too. Whether OpenAI accepts or rejects a given field is left to the API and was not tested.

### `Client.extra_body`

`Client` keeps `extra_body` as session-wide configuration next to `tools`, following the rule that `__init__` holds session config and `__call__` holds per-turn arguments. Values that change per call are handled by editing the attribute between calls, not by adding a `__call__` argument. A glossary that differs per paragraph is the typical case. Because editing in place is the expected pattern, `copy()` deep-copies `extra_body`. With a shallow copy, an edit on one client would show up in the other through the shared nested dict.

```python
from llm7shi import Client

client = Client(model="llama.cpp:", extra_body={"chat_template_kwargs": {"target_lang": "en"}})
client("プロジェクトの管理画面を開きます。")
# glossary for the next paragraph only
client.extra_body["chat_template_kwargs"]["glossary"] = [{"source": "オーナー", "target": "assignee"}]
client("オーナーでフィルタリングすることもできます。")

other = client.copy()
other.extra_body["chat_template_kwargs"]["target_lang"] = "fr"  # client still sends "en"
```

### `Client.plamo3translate()`

With only `extra_body`, using PLaMo means writing `{"chat_template_kwargs": {...}}` by hand and knowing the variable names. It also means remembering `temperature=0` from the model card. A smart constructor takes the options as named arguments and builds an ordinary `Client`. `target_lang` defaults to `"ja"` and `source_lang` is left to detection, so with no arguments any non-Japanese source is translated into Japanese, the same as the template's own default. `temperature` defaults to 0, and `model` defaults to `"llama.cpp:"`. All other `Client` arguments pass through. Options left unset are omitted rather than sent as null, so the template's own defaults apply.

```python
from llm7shi import Client

ja = Client.plamo3translate()  # extra_body: {"chat_template_kwargs": {"target_lang": "ja"}}
ja("The meeting has been moved to next Monday.")
# -> 会議は来週の月曜日に変更になりました。

en = Client.plamo3translate("en", source_lang="ja", context="プロジェクト管理ツールのヘルプページです。")
en("プロジェクトの管理画面を開きます。")
# -> Open the project management screen.
en("進行中のタスクがすべて表示されます。")  # the first pair is sent as translation history
# -> All ongoing tasks will be displayed.
```

`examples/plamo3translate.py` runs the full paragraph loop, with a glossary added for the last paragraph.

- **Model-specific code in `Client`, not in `generate_with_schema()`.** This follows the layering already used for `add_json_descriptions` and `usages`: the low-level path stays generic, and conveniences live in `Client`.
- **A classmethod, not a subclass.** Nothing about the call loop changes. `Client`'s alternating user/assistant history already has the shape the template reads as translation history. Translating paragraphs one call at a time therefore sends the earlier pairs automatically, as the model card recommends. Independent texts use `keep_history=False`.

## `llm7shi translate`

`Client.plamo3translate()` made the model usable from Python. Translating a file still meant a script that split the text, carried the history and filtered the glossary. The command does that for files, arguments and pipes.

### Usage

```bash
llm7shi translate "La réunion a été reportée à lundi prochain."      # -> Japanese
llm7shi translate -t en -f guide_ja.md -g glossary.tsv > guide.md     # -> English, to a file
echo "The meeting has been moved." | llm7shi translate -t fr -f -    # from stdin
```

| Option | Meaning | Default |
|---|---|---|
| `TEXT...` | Text to translate; each argument is its own paragraph | |
| `-f, --file FILE` | Read the text from a file, `-` for stdin | |
| `-t, --to LANG` | Target language | `ja` |
| `-s, --from LANG` | Source language | detected by the model |
| `-c, --context TEXT` | Reference context | |
| `-g, --glossary FILE` | One `source<TAB>target` pair per line | |
| `--form plain\|polite` | Japanese style (target `ja` only) | |
| `-m, --model MODEL` | Model with vendor prefix | `llama.cpp:` (see `OPENAI_BASE_URL`) |
| `--history N` | Previous pairs sent as translation history | 4 (0 for none) |

One of `TEXT` and `-f` is required. Without either, the command prints its help and exits, rather than reading stdin implicitly, which would leave a bare `llm7shi translate` waiting for input. The exit code is 0 on success, 1 on a read or server error, 2 on missing input or invalid options (argparse), and 130 on Ctrl-C.

### Processing

The command is a loop over one `Client` made by `Client.plamo3translate()`:

1. The input is split into blocks. Blank lines separate paragraphs, and fenced code blocks (```` ``` ```` or `~~~`) are kept whole, including any blank lines inside them. An unclosed fence runs to the end of the input.
2. Each paragraph is one call, with line breaks inside it sent as they are. Code blocks are written out verbatim and never sent to the model.
3. Blocks are written in order with one blank line between them, so the original paragraph structure survives, though runs of blank lines are collapsed into one.

On the Markdown sample used for verification, headings, `**`/`` ` `` markers and the code block came through unchanged. The glossary turned オーナー into "Assignees".

### Design decisions

- **auto→ja by default.** `-t` defaults to `ja` and `-s` is left out, the same as the template's and `Client.plamo3translate()`'s defaults. A first version switched the target to English when the input contained kana, so that Japanese input would not come back unchanged. It was dropped so that the command, the constructor and the model share one default. `--form` with a target other than `ja` is rejected before the input is read, since the template would raise on it.
- **History trimmed in the command.** `Client` keeps every turn, but input and output share one context window. After each paragraph the command keeps only the latest `--history` pairs in `client.history`, and `--history 0` turns history off through `keep_history=False`. The trimming stays in the CLI rather than in `Client`, which has no general history limit, until another caller needs it.
- **Glossary filtered per paragraph.** Only the entries whose source occurs in the paragraph (a plain, case-sensitive substring match) are put in `extra_body["chat_template_kwargs"]["glossary"]` for that call. A large glossary therefore does not fill every request. Entries are cleared again for a paragraph without matches.
- **Streaming in both modes.** `Client`'s live stream converted Markdown into terminal colors. Piped through `cat -v`, 「これは**重要**な`設定`です。」 came out as `This is a ^[[1m^[[31mimportant^[[22m^[[39m ^[[1m^[[34msetting^[[22m^[[39m.` A first version therefore streamed only to a terminal and otherwise wrote `resp.text` after each call. That led to the `markdown` option. The command now always streams, with `markdown=sys.stdout.isatty()`. Its output stream, `AnswerStream`, writes the text to stdout and sends the `error()`/`wait_retry()` hooks to stderr. Stop warnings, retry messages and retry countdowns therefore stay out of a redirected translation. PLaMo 3 Translate does not reason, so no thinking output reaches stdout either.
- **Runaway guard instead of retries.** `client.max_length` is set per paragraph to five times its length plus 100 characters. A translation is rarely longer than that, even from Japanese to English. At temperature 0 a regenerated answer repeats the first, so `retries=1`. A stop by repetition or by length is reported on stderr with the block number, and the run continues.

### Verification

On the same `llama-server`:

| Case | Result |
|---|---|
| Markdown file with a glossary, `-t en`, piped through `cat -v` | Markers and code block kept, no color codes, オーナー→Assignees |
| Same file on a pseudo-terminal (`script`) | Colored display, one blank line between blocks |
| Russian sentence, no options | 会合は来週の月曜日に延期された。 |
| French sentence, `--form polite` | 会議は来週の月曜日に延期されました。 |
| English from stdin, `-t fr -f -` | La réunion a été reportée. |
| `-t en --form plain` | `--form needs the target language ja`, exit code 2 |

The pseudo-terminal run first showed two blank lines between blocks. The stream already ends each answer with exactly one newline, and the command was adding another. The command now relies on the stream's newline.

## Out of Scope

- **Completions API with raw PFML3.** The embedded template covers every option. A second transport would add a whole code path to gain nothing on llama.cpp.
- **History trimming in `Client`.** Input and output together are limited to 32,768 tokens in training, and to the server's `-c` setting. The model card recommends dropping the oldest pairs first. `Client` has no history-trimming feature in general, so callers edit `client.history` themselves, as `llm7shi translate` does.
- **`llm7shi chat` support.**
- **More in `llm7shi translate`.** An interactive mode, line-by-line translation (subtitles), splitting paragraphs too long for the server's context, and recording token usage, which matters little for a local model.
- **Ollama.** Ollama's request `options` are a different mechanism, and the GGUF's system-message workaround is not exposed.

## Verification (2026-11-07)

These results (the command's own are in its section above) come from `llama-server` `b12128` at a LAN address, reached through `OPENAI_BASE_URL`, serving `plamo-3-translate-0.8b-Q4_K_M.gguf`:

| Case | Output |
|---|---|
| ja→en, no options besides `target_lang` | The meeting has been rescheduled for next Monday. |
| history (2 pairs) + context + glossary (オーナー→assignee) | You can also filter by assignee. |
| en→ja, `form="polite"` | このシステムは便利です。 |
| ja→en, context "origami" for 「かみを切りました。」 | I cut the hair. (raw PFML3: same) |
| no options, English source | 会議は来週の月曜日に変更になりました。 (default target ja) |
| no options, French / Russian / German source | 会議は来週の月曜日に延期された。 (Russian: 会合は…) |
| no options, Korean source | 会議が来週の月曜日に変更になりました。 |
| `llama.cpp:` prefix with no options, Japanese source | source returned as it is (already the default target) |
| `Client.plamo3translate("en", source_lang="ja")`, two calls | second call translated with the first pair as history |
| `extra_body` on `ollama:` | `ValueError` before sending |

`examples/plamo3translate.py` reproduces the paragraph-translation case with a glossary set for the last paragraph only. Regression tests are in `tests/test_compat_vendor.py::TestExtraBody` and `tests/test_client.py`. The first covers forwarding per vendor, the empty-dict no-op, the OpenRouter `reasoning` merge, the `enable_thinking` merge and the rejected vendors. The second covers deep copy, editing between calls and the constructor's defaults. `tests/test_cli_translate.py` covers the command's block splitting, the auto→ja default, glossary loading and filtering, history trimming, `--form` validation, warnings sent to stderr, and the `markdown` setting for piped versus terminal output. `tests/test_markdown_option.py` covers the `markdown` option itself.
