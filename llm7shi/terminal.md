# terminal.py - Terminal Formatting Utilities

## Why This Exists

When building CLI applications that display LLM responses, standard terminal output couldn't address streaming markdown formatting, incomplete text at chunk boundaries, or coexisting with a live progress bar.

## Key Design Decisions

### Minimal Scope
Focused on the markdown constructs that actually appear in LLM responses — `**bold**`, `*italic*`, inline `` `code` ``, and ``` fenced code blocks ``` — rather than full markdown support. These are what matter for displaying LLM thinking processes, emphasis, and code.

### Subclassing and Override Hooks (ConsoleStream)
`ConsoleStream` is designed as an extensible base class that developers can inherit and subclass to integrate output streams with advanced UI frameworks like `rich`. Rather than relying on fragile callback delegation, applications can subclass `ConsoleStream` and override specific hook methods to route and style outputs — see [statusline.md](statusline.md) for a built-in Rich-based implementation:

- `print(self, text: str, end: str)`: Hook for standard streaming chunk writes. Subclasses can override this to write directly to custom Rich panels or GUI text areas.
- `wait_retry(self, delay: int, message: str)`: Hook for the rate-limit retry countdown. Subclasses can override this to add, update, and remove countdown tasks inside `rich`'s progress bar contexts.
- `error(self, text: str)`: Hook for API errors or warning messages. Subclasses can override this to output styled error messages (such as applying `[red]` styling) or pop up alert dialogs.

This inheritance-based design decouples CLI UI orchestration from the core library, ensuring standard terminal outputs and custom Rich displays can coexist cleanly without layout corruption.

### Keeping stdout for the Answer (AnswerStream)
**Problem**: `error()` and `wait_retry()` write to the stream they are given when it has no hooks, so a CLI streaming to a plain `sys.stdout` got stop warnings, retry messages and countdowns mixed into a redirected answer. `llm7shi translate` solved this with its own wrapper, which `llm7shi chat` needed as well.

**Solution**: `AnswerStream` lives here, next to the hooks it implements, so every CLI that streams an answer to stdout shares one wrapper that sends the hooks to stderr. It also names stderr as its `thoughts_file` and `tool_calls_file`, so a reasoning model's thinking section (see [monitor.md](monitor.md)) and the 🔧 tool call lines (printed by `StreamGenerator`, outside `StreamProcessor`) stay out of the redirected answer too.