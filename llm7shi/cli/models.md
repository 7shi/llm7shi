# cli/models.py - `llm7shi models` Command

## Why This Implementation Exists

### One `models` Command With Providers Below It
**Problem**: Listing models is the only OpenRouter-specific task the CLI has;
a per-provider command (`llm7shi openrouter models`) would add a top-level
name holding a single subcommand.

**Solution**: Group by task instead: `llm7shi models <provider>`. Each provider
gets its own subparser, since listing options such as `--free` only make sense
for one provider.

### OpenRouter First
**Problem**: The `openrouter:` prefix accepts several hundred model IDs, and the
free tier (`:free` suffix) changes often. Picking one meant opening the website
or running ad-hoc `curl | jq` pipelines, neither of which showed how a model
would behave when called through llm7shi.

**Solution**: Fetch the list live on every run and print it sorted by ID, with
`--free` keeping only the free variants. A model counts as free if its ID ends
with `:free` or both prices are 0: the suffix is a naming convention that not
every zero-priced model follows. The price rule is limited to models that output
only text: the listed prices cover text tokens alone, so a model that also
generates audio (e.g. Lyria) shows 0 while being billed for its main output.
A `:free` ID with a nonzero price should not
exist, so it is still listed but warned about after the table rather than
silently trusted or dropped.

### OpenAI and Gemini APIs
**Problem**: `openai:<id>` and `google:<id>` accept any ID the API key can use,
and what that covers is known only to the API: OpenAI's includes the account's
fine-tuned models, which no public list shows.

**Solution**: List what each API itself reports for the key, rather than a static
table that could not include them.

### Choosing Columns for llm7shi Callers
**Problem**: Each model record has around twenty fields; printing them all is
unreadable, while printing only IDs hides differences that change how a call
behaves.

**Solution**: Show only fields that decide whether llm7shi's own options work
with a model (reasoning control, structured output, tools) plus the practical
limits for choosing one (context, output length, price, input types, expiration).
Descriptions, tokenizer, benchmarks, and the detailed pricing breakdown are left
out to keep one model per line.

### Caching the Lists
**Problem**: Picking a model usually means running the command several times in
a row (with and without `--free`, after checking a name), and each run fetched
the full list again: about 1 MB from OpenRouter, and a request on the user's
ChatGPT plan.

**Solution**: Cache each provider's list for an hour under `$XDG_CACHE_HOME`
(the XDG directory for data that can be fetched again, alongside the config and
state directories used for credentials and usage logs). OpenRouter is cached
unfiltered so `--free` reuses it. `--refresh` bypasses the cache, and a failed
fetch is an error rather than a fallback to a stale copy, so what is shown is
never older than the TTL. The header line, in the same shape as `llm7shi usage
show`, tells where the file is and how old the list is.

The ChatGPT list depends on the signed-in account, but the cache cannot record
which one: the account's identifiers are kept encrypted in `chatgpt.json`, and
copying them into a plain cache file would undo that. Instead
`llm7shi chatgpt login` and `logout` delete the ChatGPT cache, so a list from
the previous account is not shown for the rest of the hour.
