"""`llm7shi chat` CLI: an interactive chat session with one model.

Run with: uv run llm7shi chat <model>
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
from pathlib import Path

from ..client import Client
from ..image import Image
from ..response import Response, ToolCall
from ..usage import _display_path, append_usage, find_usage_file, print_today_totals
from ..terminal import error

HELP = """\
/think            Show whether thinking is on
/think on|off     Turn thinking on or off
/image <path>     Attach an image to the next message
/image            Show the images waiting to be sent
/image clear      Discard the waiting images
/clear            Clear the conversation history and waiting images
/copy             Copy the last response to the clipboard (needs wl-copy)
/help, /h, /?     Show this help
/exit, /quit, /q  Exit (or Ctrl+D)"""


BASH_TIMEOUT = 60  # seconds
BASH_OUTPUT_LIMIT = 10_000  # characters sent back to the model per command


def bash(command: str) -> str:
    """Run a command with bash in the current directory and return its output
    (stdout and stderr merged) followed by the exit code. Each call is a fresh
    shell, so `cd` and variables do not carry over; stdin is closed, so
    interactive commands fail instead of waiting."""
    # the docstring above is the tool description the model sees
    try:
        proc = subprocess.run(["bash", "-c", command], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, errors="replace", timeout=BASH_TIMEOUT)
    except subprocess.TimeoutExpired:
        return f"Error: timed out after {BASH_TIMEOUT} seconds"
    output = proc.stdout
    if len(output) > BASH_OUTPUT_LIMIT:
        # a runaway listing would otherwise fill the context on every later turn
        rest = len(output) - BASH_OUTPUT_LIMIT
        output = output[:BASH_OUTPUT_LIMIT] + f"\n... ({rest:,} more characters truncated)\n"
    if output and not output.endswith("\n"):
        output += "\n"
    return f"{output}[exit code: {proc.returncode}]"


def _run_tool(call: ToolCall) -> str | Exception:
    """Ask before running a requested command; a declined call returns a result
    the model can act on, carrying the user's reason when one was typed."""
    if call.name != "bash":
        return ValueError(f"unknown tool: {call.name}")
    if call.raw_arguments is not None or not isinstance(call.arguments.get("command"), str):
        return ValueError("expected arguments {\"command\": \"...\"}")
    try:
        answer = input("run? [y/N or a reason to decline] ").strip()
    except EOFError:  # Ctrl+D declines rather than ending the session mid-turn
        print()
        answer = ""
    if answer.lower() not in ("y", "yes"):
        reason = "" if answer.lower() in ("", "n", "no") else f": {answer}"
        return f"The user declined to run this command{reason}"
    result = bash(call.arguments["command"])
    print(result)
    return result


def token_rates(resp: Response) -> dict[str, float]:
    """Tokens/s for the input and answer of one response, from its stream timestamps.

    Input: uncached input tokens (cached ones excluded) over request to first chunk (network latency included, so a
    lower bound). Output: answer tokens (output minus reasoning) over the answer's
    own span. Reasoning is left out because OpenAI and Gemini do not stream their
    thinking in full, so its timing is noise. Without a reasoning count (e.g. Ollama)
    thinking can't be split off, so all output tokens are timed from the first chunk
    of either kind.
    """
    rates = {}
    usage = resp.usage
    if usage is None or resp.start_time is None or resp.end_time is None:
        return rates
    first = min((t for t in (resp.thoughts_start_time, resp.text_start_time) if t is not None), default=None)
    # cache hits aren't processed again, so only the uncached part counts as prefill work
    fresh = (usage.input_tokens or 0) - (usage.cached_tokens or 0)
    if first is not None and fresh > 0 and first > resp.start_time:
        rates["input_tokens"] = fresh / (first - resp.start_time)
    if resp.text_start_time is not None and usage.output_tokens:
        if usage.reasoning_tokens is not None:
            tokens, since = usage.output_tokens - usage.reasoning_tokens, resp.text_start_time
        else:
            tokens, since = usage.output_tokens, first
        if tokens > 0 and resp.end_time > since:
            rates["output_tokens"] = tokens / (resp.end_time - since)
    return rates


def format_stats(usages: list, rates: dict[str, float]) -> str | None:
    """Render this turn's usage as `input:N (N.N tps) | output:N (N.N tps) | ...`."""
    if not usages:
        return None
    usage = sum(usages)  # quality retries add attempts; show what the turn consumed
    parts = []
    for key, value in usage.to_dict().items():
        part = f"{key.removesuffix('_tokens')}:{value:,}"
        if key in rates:
            part += f" ({rates[key]:.1f} tps)"
        parts.append(part)
    return " | ".join(parts)


def _image_command(arg: str, pending: list[Image]) -> None:
    """Handle /image: queue an image for the next message, list or clear the queue."""
    if arg == "clear":
        pending.clear()
        print("images cleared")
    elif arg:
        # compared by resolved path so `a.png` and `./a.png` count as the same file
        if any(image.path and Path(image.path).resolve() == Path(arg).resolve() for image in pending):
            error(f"already attached: {arg}")
            return
        try:
            # loaded now so a bad path is reported here rather than after typing the message
            pending.append(Image.load(arg))
        except (OSError, ValueError) as e:
            error(f"{type(e).__name__}: {e}")
            return
        print(f"image: {pending[-1].describe()}")
    elif pending:
        for image in pending:
            print(f"image: {image.describe()}")
    else:
        print("no images")


def _copy(history: list[dict]) -> None:
    """Handle /copy: put the last response's text on the clipboard with wl-copy."""
    # the last assistant message with text: a tool-call message may have none
    text = next((m["content"] for m in reversed(history)
                 if m.get("role") == "assistant" and m.get("content")), None)
    if text is None:
        print("no response to copy")
        return
    # Wayland only for now; other clipboards would need their own tool (xclip, pbcopy, ...)
    if shutil.which("wl-copy") is None:
        error("wl-copy is not available")
        return
    # no pipes for stdout/stderr: wl-copy leaves a child serving the clipboard that
    # inherits them, so reading them to EOF would hang until the clipboard changes;
    # its own error messages go straight to the terminal instead
    proc = subprocess.run(["wl-copy"], input=text, text=True, stdout=subprocess.DEVNULL)
    if proc.returncode != 0:
        error(f"wl-copy failed (exit code {proc.returncode})")
        return
    print(f"copied {len(text):,} characters")


def _command(client: Client, line: str, pending: list[Image]) -> bool:
    """Handle a /command; return False when the session should end."""
    cmd, *args = line.split()
    if cmd == "/image":
        # the rest of the line as one path, so paths with spaces work
        _image_command(line[len(cmd):].strip(), pending)
    elif cmd in ("/exit", "/quit", "/q"):
        return False
    elif cmd in ("/help", "/h", "/?"):
        print(HELP)
    elif cmd == "/clear":
        client.history.clear()
        pending.clear()  # images queued for the old conversation should not leak into the new one
        print("history cleared")
    elif cmd == "/copy":
        _copy(client.history)
    elif cmd == "/think":
        if args and args[0] in ("on", "off"):
            client.include_thoughts = args[0] == "on"
        elif args:
            print("usage: /think [on|off]")
            return True
        print(f"think: {'on' if client.include_thoughts else 'off'}")
    else:
        print(f"unknown command: {cmd} (/help for commands)")
    return True


def fill_default_model(model: str) -> str:
    """Return `vendor:name` with the vendor's default name filled in when `model`
    is a bare `vendor:`; other names are returned unchanged."""
    # resolved once here rather than left to each request, so the startup line and
    # usage.jsonl name the model actually used, and chatgpt: lists its models once
    # per session instead of on every turn
    vendor, sep, name = model.partition(":")
    if not sep or name:
        return model
    from ..compat import OPENAI_COMPATIBLE_VENDORS
    if vendor in OPENAI_COMPATIBLE_VENDORS:
        name = OPENAI_COMPATIBLE_VENDORS[vendor]["default_model"]
    elif vendor == "google":
        from ..gemini import DEFAULT_MODEL as name
    elif vendor == "openai":
        from ..openai import DEFAULT_MODEL as name
    elif vendor == "ollama":
        from ..ollama import DEFAULT_MODEL as name
    elif vendor == "chatgpt":
        from ..chatgpt import default_model
        name = default_model()
    else:
        # llama.cpp: serves whatever model is loaded, so there is no name to show;
        # unknown vendors are left for the first request to reject
        return model
    return f"{vendor}:{name}"


def chat(client: Client, usage_path: Path | None = None) -> None:
    """Run the chat loop; with `usage_path`, record the session's usage there on exit."""
    try:
        import readline  # noqa: F401  line editing and history for input(); absent on Windows
    except ImportError:
        pass

    print(f"model: {client.model} (/help for commands)")
    if client.tools:
        print("tools: bash (each command asks before it runs)")
    if usage_path is not None:
        print(f"usage: recording to {_display_path(usage_path)}")
    try:
        _loop(client)
    finally:
        # finally so a session ended with Ctrl+C is still recorded
        if usage_path is not None and client.usages:
            append_usage(sum(client.usages), client.model, usage_path)
            print()
            print_today_totals(usage_path, models=[client.model])


def _loop(client: Client) -> None:
    pending: list[Image] = []  # images for the next message, set by /image
    while True:
        try:
            line = input("> ").strip()
        except EOFError:  # Ctrl+D
            print()
            break
        if not line:
            continue
        if line.startswith("/"):
            if not _command(client, line, pending):
                break
            continue

        count = len(client.usages)
        try:
            resp = client(line, images=pending or None)
        except Exception as e:
            # keep the session (and its history) alive across a failed turn; the failed
            # prompt is not added to history since Client appends only after success,
            # and the images stay queued so the turn can simply be retyped
            error(f"{type(e).__name__}: {e}")
            continue
        pending.clear()
        try:
            # no round limit: every command waits for the user, who can decline to stop
            while resp.tool_calls:
                for call in resp.tool_calls:
                    client.add_tool_result(call, _run_tool(call))
                resp = client()
        except Exception as e:
            # the results already added keep every call answered, so the next
            # message can follow them; the model just never replied to them
            error(f"{type(e).__name__}: {e}")
        # rates from the final attempt only: each attempt has its own timestamps
        stats = format_stats(client.usages[count:], token_rates(resp))
        if stats:
            print(f"\n{stats}")
        print()


def main(argv: list[str] | None = None, prog: str | None = None) -> int:
    parser = argparse.ArgumentParser(prog=prog, description="Chat interactively with a model")
    parser.add_argument("model", help="Model name with vendor prefix, e.g. openrouter:google/gemma-4-31b-it:free")
    parser.add_argument("--save-usage", action="store_true",
                        help="Record usage to usage.jsonl regardless of the model "
                             "(OpenAI models are always recorded)")
    parser.add_argument("--completions", action="store_true",
                        help="Force Chat Completions instead of the Responses API for real OpenAI")
    parser.add_argument("--bash", action="store_true",
                        help="Experimental: let the model run bash commands in the current "
                             "directory, each after asking for confirmation")
    args = parser.parse_args(argv)
    if args.bash and shutil.which("bash") is None:
        parser.error("--bash needs bash on PATH")

    if args.completions:
        import llm7shi.openai
        llm7shi.openai.USE_COMPLETIONS = True

    try:
        model = fill_default_model(args.model)
    except Exception as e:  # e.g. chatgpt: before `llm7shi chatgpt login`
        error(f"{type(e).__name__}: {e}")
        return 1

    # same rule as docs/20260924-usage-log.md: record metered OpenAI models by default
    usage_path = None
    if model.startswith(("openai:", "gpt-")) or args.save_usage:
        usage_path = find_usage_file()

    # show_params off: the model is shown once at startup instead of on every turn
    client = Client(model=model, show_params=False, tools=[bash] if args.bash else None)
    chat(client, usage_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
