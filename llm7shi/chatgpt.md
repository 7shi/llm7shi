# chatgpt.py - Sign in with ChatGPT

## Why This Implementation Exists

OpenAI lets open-source apps run Responses API requests on a user's ChatGPT Plus/Pro plan instead of an API key ("Sign in with ChatGPT — ChatGPT plan usage for open-source apps"). The flow was first written as a standalone sample, [codex-oauth](https://github.com/7shi/codex-oauth), whose `SPEC.md` lists the documented rules that each constant and check traces back to. This module re-implements it inside llm7shi rather than depending on it: the sample is a single-file reference, and llm7shi needs a different login UX, a different storage model and integration with its own stream/retry machinery. The detailed write-up is [docs/20261126-chatgpt-plan.md](../docs/20261126-chatgpt-plan.md).

### Browser Login by Default, Pasted URL as an Option
**Problem**: The documented flow starts a loopback listener before opening the browser. codex-oauth 0.1.0 dropped the listener in favor of pasting the redirected URL back into the terminal, which works over SSH but costs a manual copy on every sign-in.

**Solution**: The default binds the listener on `127.0.0.1` and opens the browser, as codex-oauth 0.0.1 did (confirmed to work from WSL, where the Windows browser reaches the WSL listener through localhost forwarding). `--url` keeps the paste flow for SSH sessions and VMs. Both paths return the same callback dict, so state validation, code exchange and ID-token checks are shared.

### No Bearer Credential or Personal Data in Plain Text
**Problem**: codex-oauth stores the whole record as a `0600` JSON file, which meets the documented minimum but lets any process of the same user read the tokens. Putting the record in the OS keyring instead fails on Windows: Credential Manager limits a credential to 2,560 bytes of UTF-16 (about 1,280 characters), and a single access token is about 2,100 characters, so even splitting the record per token does not fit (openai/codex issue #10353 hit exactly this).

**Solution**: Follow the design the Codex CLI adopted for the same problem: only a Fernet key (44 characters) goes into the keyring, and the secrets are encrypted into the credential file. The file keeps in plain text only what is neither a credential nor personal: the host ID (documented as not a credential), the issued client ID (a public client, protected by PKCE) and the issuer. `subject` and `email` are encrypted with the tokens, since they identify the person. One file plus one keyring entry also keeps the documented "replace access token, expiry, scopes and refresh token together" atomic: a refresh only rewrites the file via rename, and the key never changes.

### Losing the Key Is Recoverable
**Problem**: The key can disappear (a reset keyring, or the file copied to another machine), leaving an undecryptable blob next to a still-valid registration.

**Solution**: An undecryptable blob is treated as "not signed in", not as an error that blocks login. The plain-text client ID and host ID let the next login reauthorize the same registration (only `login_hint` is lost, so the account selector appears). This also satisfies the documented VM rule that importing credentials must not overwrite the local host ID: a copied file is useless without the local key.

### A Generator Subclass, Not a New Transport
**Problem**: Plan usage is the plain Responses API with a bearer token, but with stricter rules than `openai:` (success only on `response.completed`, no retry on the usage-limit 429, tokens that can be rejected before expiry). A separate client or event loop, as codex-oauth has, would duplicate message conversion, reasoning summaries, tools, streaming display and usage extraction.

**Solution**: `ChatGPTStreamGenerator` subclasses `OpenAIResponsesStreamGenerator` and overrides only the hooks those rules touch, so everything else stays shared with `openai:`. `openai.generate_content(chatgpt=True)` selects it ahead of the API-key and `OPENAI_BASE_URL` handling, since plan usage exists on no other route.
