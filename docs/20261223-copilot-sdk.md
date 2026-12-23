# Copilot Subscription Usage and Agent SDKs

Date: 2026-12-23

**Status: not implemented.** Whether it will be is undecided.

This document records an investigation into running models on a GitHub Copilot subscription, as `chatgpt:` does on a ChatGPT plan, and how well that fits llm7shi. It is based on official documentation, the source of `microsoft-copilot-sdk` 2.0.16, VS Code's API definitions and the source of T3 Code. No request was sent, so anything about runtime behavior is unverified; such points are marked below.

## The Official Route

The documented way for a standalone app to use a Copilot subscription is the **Copilot SDK** (`microsoft-copilot-sdk` on PyPI; the former `github-copilot-sdk` is deprecated).

- **Authentication** ([docs](https://github.com/microsoft/copilot-sdk/blob/main/docs/auth/authenticate.md)): in order, an explicit token, a direct API token (`GITHUB_COPILOT_API_TOKEN` with `COPILOT_API_URL`), `COPILOT_GITHUB_TOKEN`/`GH_TOKEN`/`GITHUB_TOKEN`, the `copilot` CLI's stored login, and `gh`'s login. The CLI keeps its login in the system keychain, so llm7shi would not need its own OAuth flow or credential storage.
- **Billing** ([README](https://github.com/github/copilot-sdk/blob/main/README.md), [plans](https://docs.github.com/en/copilot/concepts/billing/usage-based-billing-for-individuals)): the same model as the Copilot CLI. Usage is counted in AI credits (1 credit = $0.01) priced by model and tokens; the monthly totals are 1,500 (Pro), 7,000 (Pro+) and 20,000 (Max).

No official documentation was found for third-party apps calling `api.githubcopilot.com` directly. OpenCode can use Copilot subscriptions, but through a [formal partnership](https://github.blog/changelog/2026-01-16-github-copilot-now-supports-opencode/). Borrowing another app's OAuth client ID was ruled out.

## What the SDK Is

SDK v2 is not a wrapper around the Copilot CLI. It is a JSON-RPC client for the agent runtime that the CLI is also built on. By default it loads the runtime as a native library in the application's process; a child process or a TCP server can be used instead. The agent loop, tool execution and session state live in the runtime, so what an app calls is an agent, not a model API.

The two sit on different layers: an agent SDK is a program that calls a model API many times. The Copilot SDK's usage events even name the endpoint behind each call (`/chat/completions`, `/responses`, `/v1/messages`, ...).

| | Model API (Completions, Responses) | Agent SDK |
|---|---|---|
| Tools | The model only asks for a call; the caller runs it | Built-in file and shell tools, run by the SDK |
| One request | Normally one inference | As many as the task takes |
| System prompt | Only what the caller writes | A coding-oriented default |
| History | Normally sent in full each time | Held as a session, possibly compacted automatically |
| Tokens | Roughly what was sent | Plus default instructions, tool definitions and loop rounds |

The line is not sharp. The Responses API has server-run tools and `previous_response_id`, and an agent SDK with no tools and a replaced system prompt comes close to plain generation, though still through sessions and events.

## Fit with llm7shi

| Need | Copilot SDK |
|---|---|
| Streamed text and reasoning, images, token usage, model list | Supported |
| `reasoning_effort` | Supported |
| Structured output | Supported, experimental |
| System prompt | Can be replaced entirely (`mode: "replace"`) |
| No agent behavior | `mode="empty"` with an empty tool list; remaining input-token overhead unverified |
| Caller-run tools | Tools can be declared without a handler and answered later; fit with the manual loop unverified |
| `temperature` | Not found among the session options |
| Python | 3.11+, while llm7shi supports 3.10 |
| Execution | Async only; downloads a native runtime on first use |

`chatgpt:` fitted because plan usage there is the plain Responses API with a bearer token, so a `StreamGenerator` subclass was enough. Copilot would share none of that code.

## The History Mismatch

The deeper problem is where the conversation lives. `Client.history` is a plain list sent in full on every call, while a Copilot session holds the conversation inside the runtime and receives only new messages. Three ways to reconcile them were considered:

- **Bind a session to a `Client`**: the SDK's intended use, but quality retries, `keep_history=False`, `copy()`, `load_xml()` and direct edits of `history` would each need to be synchronized with the session, and automatic compaction would have to be turned off.
- **A throwaway session per call**: import the history with `session.history.importConversation`, then send the last message. `Client.history` stays the only copy and `Client` would probably need no change. But the RPC is experimental, no field was found for replaying opaque reasoning state (`provider_data`), and the per-call cost and the effect on prompt caching are unverified.
- **Treat history as opaque**: `Client` holds only a handle to a point in the conversation and needs three operations: continue, fork (`sessions.fork`), and adopt or discard the result. Retries, `keep_history=False` and `copy()` all reduce to forking.

The opaque handle is the cleanest abstraction, and would also suit server-side state such as the Responses API's `previous_response_id`. It cannot cover operations that look inside the history: `to_xml()`/`load_xml()`, dropping old turns (`llm7shi translate`), and switching providers mid-conversation. `history` is also a public attribute, so the handle would have to be a separate mode in which those operations fail. That is too large a change for one provider.

### A Separate `Agent` Type

Instead of a `Client` mode in which some operations fail, an agent could be its own type, with a different responsibility rather than just a higher level of abstraction:

| | `Client` | `Agent` |
|---|---|---|
| One call | One model response | Runs until the task is done |
| History | A public list | Opaque |
| Tools | Run by the caller | Run by the agent; the caller decides on permission |
| `temperature`, XML, ... | Available | Not part of the common interface |

It could be backed either by `Client` plus a tool loop, or by an external agent through an SDK or ACP. The common interface would be small: send, progress events, permission requests and interruption, with forking declared as an optional capability. Two reservations remain:

- It does not serve the original goal of using the subscription as a model: for one-shot work such as translation or OCR, an agent is more than is needed.
- Defined around external agents, the abstraction would follow their needs, and an ACP client with permission handling goes beyond a thin wrapper. If it were ever added, a separate package would suit it better.

### The Loop That Already Exists

`llm7shi chat --bash` is already a minimal agent built on `Client`: one `bash` tool, approval per command (or `--yolo`), a timeout and an output limit, with all state in `Client.history`. Its loop is four lines in `_turn()` (`llm7shi/cli/chat.py`). What agent SDKs add lies mostly outside the loop: compaction, dedicated editing tools, subagents and resumable sessions.

Extracting an `Agent` class from it now would save only those four lines, since approval, display and error handling differ per program and would come back as callbacks (the same finding as in [20261022-tool-calling.md](20261022-tool-calling.md)). It would start to pay off when another program needs the same loop including approval and interruption, or when long loops overflow the context: compaction involves both the loop and the history, so it has no natural place in a caller's `while` loop.

## VS Code's Language Model API

The original goal was only to use the subscription for model calls, and VS Code's [Language Model API](https://code.visualstudio.com/api/extension-guides/ai/language-model) (`vscode.lm`) is the closest match: a model API, not an agent. Its limit is that only code running as a VS Code extension can call it.

| | Language Model API |
|---|---|
| History | The message list is sent on every call, as `Client.history` is |
| Tools | The model only asks for a call; the caller runs it |
| Streaming, image data | Supported |
| System prompt | Not supported; has to be sent as a user message |
| `temperature`, ... | Model-specific `modelOptions`; whether Copilot models honor it is unverified |
| Reasoning, token usage, structured output | No dedicated fields found in the stable type definitions |
| Requires | VS Code running, and the user's consent on first use |

Reaching it from outside takes an extension that runs a local HTTP server. Existing ones such as [LM Proxy](https://github.com/ryonakae/vscode-lm-proxy) are OpenAI-compatible, so llm7shi should need no change (untested; `vscode-lm-proxy` stands for the model selected in the extension):

```bash
uv run llm7shi chat 'openai:vscode-lm-proxy@http://localhost:4000/openai/v1'
```

This is much lighter than either the Copilot SDK or an `Agent` type, with these reservations:

- **Terms are unclear**: GitHub's [policy for Copilot extensibility](https://docs.github.com/en/early-access/copilot/github-copilot-extensibility-platform-partnership-plugin-acceptable-development-and-use-policy) neither allows nor forbids relaying to programs outside VS Code by name. It licenses the platform for integrations between one's own products and Copilot, and access can be disabled for non-compliance. The Copilot terms themselves were not reviewed. For this reason llm7shi should not present it as a supported feature.
- **Not for batch work**: the documentation asks extensions to use models responsibly and mentions rate limiting, so bulk translation or OCR is a poor fit.
- **The proxy itself**: LM Proxy's repository was last updated in September 2025, and a local server without authentication lets any program on the machine spend the subscription.

## Other Vendors' Agent SDKs

| | Copilot SDK | Claude Agent SDK | Antigravity SDK |
|---|---|---|---|
| What it drives | The runtime shared with the Copilot CLI | The bundled Claude Code CLI itself | A bundled compiled runtime |
| Subscription in third-party apps | Officially supported | Not allowed without prior approval ([docs](https://code.claude.com/docs/en/agent-sdk/overview)) | Not documented; API key or Google Cloud credentials |

Google's ADK is a different kind of tool: a framework for building agents, not access to a ready-made one.

For standalone apps, vendors therefore open subscriptions in two ways: OpenAI's Sign in with ChatGPT opens the **model API**, and the Copilot SDK opens an **agent**. (VS Code's Language Model API also opens a model API, but only to extensions.) Only the first fits a thin wrapper. The other two SDKs are agents as well, without a clear subscription benefit, so there is even less reason to integrate them.

## How T3 Code Does It

[T3 Code](https://github.com/pingdotgg/t3code) (read at `38ca159793`) is a GUI for coding agents that relies on users' own subscriptions, so it takes the agent side of that split.

- **Copilot**: runs the `copilot` CLI over ACP (Agent Client Protocol), not the Copilot SDK. It still needs Copilot-specific handling (`packages/provider-acp-registry/src/server/copilotAcp.ts`), such as attributing subagent output and restarting a process that lost its session.
- **Claude**: uses the Claude Agent SDK, and signs in by running the unmodified `claude auth login` without reading or storing its credentials.
- **Antigravity**: runs Google's ACP agent (`agy acp`), not the Antigravity SDK.
- **Codex**: runs the Codex CLI's app-server. It also supports Sign in with ChatGPT with the same `chatgpt.tokens.use.direct` scope as `chatgpt:`, but hands the token to a Codex runtime.
- **History**: stays in each agent's session. Adapters declare whether they can fork or roll back, and a fork without native support falls back to handing over the context in portable form.

For agents in general, one ACP client would reach more vendors than one integration per SDK, though the Copilot case shows that the common protocol is not enough by itself. Either way it is a different kind of program from llm7shi.

## Conclusion

Integrating the Copilot SDK would bring an agent runtime, an async-only dependency and a second model of conversation state into a library meant to stay a thin wrapper over model APIs. For plain model calls, connecting to a VS Code extension as one more OpenAI-compatible server is the lightest option and needs no `copilot:` prefix, but its standing under GitHub's terms is unclear. Two developments would make built-in support a better fit:

- GitHub documents a model API that standalone third-party apps can call on a user's subscription, which could follow the `chatgpt:` design
- Another provider that keeps history on its side becomes worth supporting, which would spread the cost of the opaque-history mode
