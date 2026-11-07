# cli/translate.py - `llm7shi translate` Command

## Why This Implementation Exists

`Client.plamo3translate()` made PLaMo 3 Translate usable from Python, but translating a file still meant a script that split the text, carried the history and filtered the glossary.

### Built on One `Client`, Trimming Kept Here
**Problem**: The model card recommends translating a long document in pieces with earlier pairs as history, but `Client` keeps every turn while input and output share one context window.

**Solution**: Each paragraph is one call on a single `Client`, whose history already has the pair shape the template reads (see `client.md`), and the command trims it to the latest `--history` pairs. The trimming stays here rather than in `Client`, which has no general history limit, until another caller needs it.
