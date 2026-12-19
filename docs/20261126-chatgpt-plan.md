# ChatGPT Plan Usage (`chatgpt:`)

This document records how the `chatgpt:` provider was brought in from the separate [codex-oauth](https://github.com/7shi/codex-oauth) sample, which documented rules it follows, and how the credential storage was chosen, including the Windows constraint that shaped it. Module-level rationale is in [llm7shi/chatgpt.md](../llm7shi/chatgpt.md).

## Background

OpenAI's "Sign in with ChatGPT — ChatGPT plan usage for open-source apps" lets an app run Responses API requests on a signed-in user's Plus/Pro plan, with no API key, client secret or application form: the app registers itself on first sign-in through dynamic client registration. codex-oauth 0.1.0 implements that flow in one file and collects the documented rules in its `SPEC.md` (retrieved 2026-11-26). llm7shi re-implements it rather than depending on it, because three things had to differ:

- **Login UX**: browser login by default, the pasted-URL flow only as `--url`
- **Storage**: no tokens or personal data in a plain-text file
- **Integration**: requests go through llm7shi's `StreamGenerator` (streaming display, repetition detection, `Response`/`Usage`), not a hand-written event loop

The page abbreviations below follow codex-oauth's `SPEC.md`: **SI** [sign-in](https://developers.openai.com/siwc/token-sharing-open-source/sign-in), **PS** [profiles-and-sessions](https://developers.openai.com/siwc/token-sharing-open-source/profiles-and-sessions), **ER** [errors-and-recovery](https://developers.openai.com/siwc/token-sharing-open-source/errors-and-recovery), **MI** [models-and-inference](https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference), **PL** [preview-limitations](https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations).

## Rules Carried Over Unchanged

- **Authorization (SI §2)**: `client_id=dynamic_agent_client` plus `agent_name_hint` on first registration, the issued `oaiapp_...` ID afterwards; `ext_agent_host_id` persisted before the first sign-in; scopes `openid profile email offline_access resource.invoke chatgpt.tokens.use.direct`; `resource=https://api.openai.com/v1`; fresh `state`/`nonce`/PKCE S256; `redirect_uri` on `127.0.0.1`, never `localhost`
- **Callback (SI §3)**: `state` first, then `error`; a new registration must return an issued `client_id`; a reauthorization returning a different one is rejected
- **ID token (SI §4)**: RS256 against `jwks_uri` from discovery, issuer, audience = issued client ID, expiration, nonce, `sub` matching the saved account
- **Plan permission (SI §4, ER)**: without `chatgpt.tokens.use.direct` the sign-in is kept but requests are refused until `login --consent` (`prompt=consent`)
- **Refresh (PS)**: `grant_type=refresh_token` with the issued client ID and `resource`, no `scope`; 5-minute margin on the 1-hour token; serialized across processes with a lock, re-reading under it; the six terminal codes clear the tokens but keep the registration
- **Sign-out (PS)**: revoke the refresh token at `revocation_endpoint`, retry network/5xx, clear tokens even if unconfirmed, keep client ID and host ID
- **Inference (MI, PL)**: `store: false`, `stream: true`, system prompt as `instructions`, no `temperature`/`max_output_tokens`/...; success only after `response.completed`; models from `GET /v1/models` (`models[]`, `visibility == "list"`, `slug`)
- **Errors (ER)**: the documented `subscription_sharing_*`/`chatpass_v2_*` codes reported with their recovery hint, status and request ID

`agent_name_hint` is `llm7shi`, so the first `llm7shi chatgpt login` registers a new client; codex-oauth's `auth.json` is not imported.

## Login

codex-oauth 0.0.1 (the version that still borrowed the Codex CLI's client ID) ran a loopback `HTTPServer` and opened the browser with `webbrowser.open()`, and that was confirmed to work from WSL. The same structure is used again, with the current rules applied: the listener binds `127.0.0.1` (0.0.1 used `localhost`) and the handler records `code`/`state`/`client_id`/`error` for the shared validation. Two additions:

- **Port fallback**: 1455 is the docs' example port and also the Codex CLI's, so a busy port falls back to a free one. SI allows later sign-ins to change only the port, and the code exchange sends the same redirect URI that the authorization used.
- **Printed URL**: the authorization URL is printed before the browser opens, in case no browser can be launched. Because of that, `id_token_hint` is not sent in either mode (PS: URLs that contain it must be kept out of logs).

## Storage

### Requirements

- No tokens in a plain-text file (codex-oauth's `auth.json` is plain JSON with `0600`)
- No personal data (`email`, `subject`) in plain text either
- Use the OS keyring

### Token Sizes

Measured on a real record (values replaced with dummies of the same length):

| Field | Characters |
|---|---|
| `access_token` | 2,106 |
| `refresh_token` | 196 |
| `id_token` | 1,148 |

### The Windows Limit

Windows Credential Manager limits a generic credential to 2,560 bytes, and the value is stored as UTF-16, so about 1,280 characters fit. The Codex CLI hit this with its keyring mode ([openai/codex#10353](https://github.com/openai/codex/issues/10353): "Attribute 'password encoded as UTF-16' is longer than platform limit of 2560 chars"). The access token alone exceeds it, so the record cannot go into the keyring whole, and splitting it into one entry per token does not help either.

Approaches found:

| Approach | Used by | Drawback |
|---|---|---|
| Split the value over several entries plus a manifest | [docker/secrets-engine#474](https://github.com/docker/secrets-engine/pull/474), [pydantic-ai-harness#886](https://github.com/pydantic/pydantic-ai-harness/pull/886) | Multi-entry writes are not atomic; more entries |
| Key in the keyring, encrypted payload in a file | Codex CLI ([openai/codex#27504](https://github.com/openai/codex/pull/27504), [#27539](https://github.com/openai/codex/pull/27539); default on Windows) | None found for this use |
| DPAPI-encrypted file | [msal-extensions](https://pypi.org/project/msal_extensions) | Windows-only code path |

### Result

The Codex CLI approach is used on every OS, not only Windows, so there is one code path:

- **Keyring**: one entry, service `llm7shi-chatgpt`, holding a Fernet key (44 characters)
- **File** `$XDG_CONFIG_HOME/llm7shi/chatgpt.json` (`0600`): `ext_agent_host_id`, `client_id`, `issuer` in plain text, and `secrets`, the Fernet-encrypted JSON of `subject`, `email`, `access_token`, `refresh_token`, `expires_in`, `saved_at`, `scopes`

Why the three plain-text fields are safe to show: the host ID is documented as opaque and not a credential, the client ID identifies a public client whose exchanges are protected by PKCE, and the issuer is a fixed URL. `subject` is not a credential either, but it is a stable per-person identifier (and, depending on its format, names the identity provider and that provider's user ID), and nothing needs it without the key, so it is encrypted with the email.

Side effects of this layout:

- **Atomic refresh**: the key stays fixed, so a refresh rewrites only the file (temp file + rename); tokens, expiry and scopes are replaced together as SI §5 requires. Refreshes and sign-outs are serialized by `utils.locked()` on an empty `chatgpt.lock` next to the file (the credential file itself is replaced by rename, so it cannot carry the lock).
- **Sign-out**: only the token fields are dropped from the blob; `subject` and `email` stay encrypted as the account mapping PS asks to keep, so the next login can send `login_hint`.
- **ID token not kept**: with `id_token_hint` gone, nothing reads it after sign-in.
- **Copied files**: a file copied from another machine cannot be decrypted without that machine's key, so it is treated as "not signed in" and the local host ID is never replaced, which is what PS asks for self-hosted VMs.
- **No silent downgrade**: keyring backends that store nothing or store plain text (`keyring.backends.fail`/`null`, `keyrings.alt`) are refused instead of falling back to a file.

On this WSL machine `keyring` selected the Secret Service backend (gnome-keyring over D-Bus) without configuration.

## Request Path

`compat` routes `chatgpt:<slug>` to `openai.generate_content(chatgpt=True)`, which skips the API-key client setup and the `OPENAI_BASE_URL`/`USE_COMPLETIONS` routing and builds a `ChatGPTStreamGenerator`. The Responses parameters (`text` format, tools, `reasoning`) come from the same `_responses_kwargs()` helper as `openai:`, so the two providers cannot drift apart. An empty slug resolves to the last listed model, as codex-oauth's `test` did. `temperature` and `@base_url` are rejected in `compat` before any request.

## Windows

Choosing the storage for Windows showed that llm7shi did not run there at all: `llm7shi.utils` imported `fcntl` unconditionally, so `import llm7shi` failed. Two changes made it work:

- **`utils.locked()`**: falls back to `msvcrt.locking`. Windows byte-range locks are mandatory, so the lock is one byte at a fixed offset far past any data (below 2 GiB for the CRT's 32-bit position) rather than the start of the file, which keeps the content readable by other handles. A named mutex was rejected because its name would come from the path, so two spellings of one file would get different locks. The reasons are kept as comments in `utils.py`.
- **Credential file replacement**: Windows refuses to replace a file another process has open, so `chatgpt.py` retries the rename briefly.

Verified on the Windows host of this WSL setup (2026-11-26, `uv.exe`, repository copied to `%TEMP%`):

| Check | Result |
|---|---|
| Whole test suite | All passed, without `PYTHONUTF8` (`tests/test_utils.py` includes four processes appending under `locked()`) |
| `keyring` backend | Credential Manager, accepted by the plain-text check |
| 44-character key | Stored, read back and deleted |
| Credential size | 1,280 characters stored, 1,281 refused (`CredWrite` error 1783); 2,106 characters (an access token) refused, confirming the limit above |
| `python -m llm7shi chatgpt status` | Works (`C:\Users\<user>\.config\llm7shi\chatgpt.json`) |

The usage tests needed one fix of their own: on Windows `tmp_path` lies under the home directory, so expected paths came out as `~/...`, and `Path.home()` reads `USERPROFILE` rather than `HOME`. The tests now point both at a separate directory.

## Limitations

- **Browser sign-in on Windows**: not tried yet; the listener, `webbrowser.open()` and keyring parts were each exercised separately.
- **`uv run llm7shi` on Windows**: inside the repository, uv runs the `llm7shi\` directory as a script instead of the console script and fails on a relative import. `uv run llm7shi.exe`, `python -m llm7shi`, or running from another directory with `--project` work. This is unrelated to the `chatgpt:` changes.
- **File permissions on Windows**: `0600` has no effect there; the secrets are protected by the encryption alone.
- **Plan limits**: remaining five-hour or weekly limits are not available through the API; the usage-limit error links to [ChatGPT Settings → Usage](https://chatgpt.com/settings/usage).
- **Preview**: plan usage is a preview feature, and the rules above are as of 2026-11-26.

## Follow-up: Keyring Read Once per Process (2026-12-19)

A long-running process failed mid-run with `CredentialStoreError: The OS keyring could not be used: Failed to create the collection: Remote peer disconnected`. Every `chatgpt:` request builds a fresh `AuthManager`, and loading or saving the credential file read the keyring each time, so a Secret Service connection that went away after startup broke the next request although the credentials had not changed.

The key now stays in memory after the first read. It is a locally generated Fernet key, not anything issued by OpenAI: a symmetric key that both encrypts and decrypts `secrets`, created only when the keyring holds none (first save, or after the key was lost), and left in place by re-login, refresh and sign-out. With the "key stays fixed" property above, it never needs re-reading in normal operation. Two cases still go to the keyring:

- **Stale key**: if another process re-created the key after a keyring reset, it also re-encrypted the file, so a blob the cached key cannot decrypt triggers one re-read before being treated as lost.
- **Login**: always re-reads, since it is the step that checks the keyring and the key it saves with must be the one other processes will find.

The first read in a process still needs a working keyring. A refresh saved after a keyring reset would encrypt with a key no longer in the keyring, leaving other processes signed out until the next login; that case was left alone.

Only the key is cached. The credential file is still read on every request, and a 401 re-reads it under the refresh lock before refreshing, so tokens another process rotated are picked up as before.

### What the Encryption Protects

The protection is scoped to `chatgpt.json` leaking on its own: picked up by a backup or a dotfile sync, committed or sent by mistake, or copied to another machine. Those are the likely leaks in everyday use, and without the key the file holds nothing usable.

It does not protect against code running as the same user, and is not meant to. Such code can read the key from the keyring, the tokens from a running process, or the browser's ChatGPT session; no application-level measure changes that.

Within that scope, keeping the key in memory loses nothing. An unlocked Secret Service keyring (and Windows Credential Manager) hands its items to any process of the same user over D-Bus or the API, with no per-application check, whereas reading another process's memory needs ptrace, which Yama's common `ptrace_scope=1` limits to descendants. The keyring adds protection only while it is locked or when the disk is read offline, and the cache does not change either case, since the key is still never written to disk in plain text.
