# cli/chatgpt.py - `llm7shi chatgpt` Command

## Why This Implementation Exists

### Sign-In Separate From Requests
**Problem**: A `chatgpt:` request cannot open a browser mid-call: library callers and batch jobs have no one to sign in, and a failed sign-in would surface as an API error.

**Solution**: Signing in, signing out and checking the session are explicit commands. Requests only use what `login` saved and fail with `LoginRequired` pointing at `llm7shi chatgpt login`. There is no `test` command as in codex-oauth: `llm7shi chat chatgpt:<slug>` already exercises the full request path, and `llm7shi models chatgpt` lists the slugs.
