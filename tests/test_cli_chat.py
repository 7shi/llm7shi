"""
Tests for `llm7shi chat` in llm7shi/cli/chat.py (no network: generate_with_schema is mocked).
"""

import subprocess
from unittest.mock import patch

import pytest

from llm7shi.cli import main
from llm7shi.cli.chat import format_stats, token_rates
from llm7shi.response import Response
from llm7shi.usage import Usage


def _run(monkeypatch, lines, fake, args=("test:model",)):
    inputs = iter(lines)

    def fake_input(prompt=""):
        try:
            line = next(inputs)
        except StopIteration:
            raise EOFError  # Ctrl+D
        if line is KeyboardInterrupt:
            raise KeyboardInterrupt  # Ctrl+C
        return line

    monkeypatch.setattr("builtins.input", fake_input)
    with patch("llm7shi.client.generate_with_schema", side_effect=fake) as gen:
        assert main(["chat", *args]) == 0
    return gen


def _reply(messages, *, file, **kwargs):
    file.write("Hi")
    return Response(text="Hi", usage=Usage(raw={"input_tokens": 3, "output_tokens": 10}),
                    start_time=100.0, text_start_time=101.0, end_time=103.0)


def test_turn_shows_usage_and_tps(monkeypatch, capsys):
    gen = _run(monkeypatch, ["Hello"], _reply)
    err = capsys.readouterr().err  # stderr, so a redirected stdout holds the answers
    assert "input:3 (3.0 tps) | output:10 (5.0 tps) | total:13" in err
    assert gen.call_args.kwargs["show_params"] is False


def test_think_toggle(monkeypatch, capsys):
    gen = _run(monkeypatch, ["/think", "/think off", "Hello", "/think on", "Again"], _reply)
    out = capsys.readouterr().out
    assert "think: on" in out and "think: off" in out
    assert [c.kwargs["include_thoughts"] for c in gen.call_args_list] == [False, True]


def test_clear_history(monkeypatch, capsys):
    gen = _run(monkeypatch, ["first", "/clear", "second"], _reply)
    assert "history cleared" in capsys.readouterr().out
    # the second call sends only its own prompt, not the first turn
    assert gen.call_args_list[1].args[0] == [{"role": "user", "content": "second"}]


def test_copy(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr("llm7shi.cli.chat.shutil.which", lambda name: "/usr/bin/wl-copy")
    monkeypatch.setattr("llm7shi.cli.chat.subprocess.run",
                        lambda args, **kwargs: calls.append((args, kwargs["input"])) or
                        subprocess.CompletedProcess(args, 0, "", ""))
    _run(monkeypatch, ["/copy", "Hello", "/copy"], _reply)
    out = capsys.readouterr().out
    assert "no response to copy" in out and "copied 2 characters" in out
    assert calls == [(["wl-copy"], "Hi")]


def test_copy_without_wl_copy(monkeypatch, capsys):
    monkeypatch.setattr("llm7shi.cli.chat.shutil.which", lambda name: None)
    _run(monkeypatch, ["Hello", "/copy"], _reply)
    assert "wl-copy is not available" in capsys.readouterr().err


@pytest.mark.parametrize("args,forced", [
    (("test:model",), False),
    (("--completions", "test:model"), True),
])
def test_completions_flag(monkeypatch, capsys, args, forced):
    monkeypatch.setattr("llm7shi.openai.USE_COMPLETIONS", False)  # restored after the test
    _run(monkeypatch, ["Hello"], _reply, args)
    import llm7shi.openai
    assert llm7shi.openai.USE_COMPLETIONS is forced


@pytest.mark.parametrize("args,expected", [
    (("test:model",), None),
    (("-e", "low", "test:model"), "low"),
    (("test:model", "--effort", "xhigh"), "xhigh"),
])
def test_effort_option(monkeypatch, capsys, args, expected):
    gen = _run(monkeypatch, ["Hello"], _reply, args)
    assert gen.call_args.kwargs["reasoning_effort"] == expected
    captured = capsys.readouterr()
    assert "effort:" not in captured.out
    if expected is None:
        assert "effort:" not in captured.err
    else:
        assert f"effort: {expected}\n" in captured.err


def test_effort_option_with_prompt(monkeypatch, capsys):
    code, gen = _run_prompt(monkeypatch, "Hello", _reply, ("test:model", "-e", "high"))
    assert code == 0
    assert gen.call_args.kwargs["reasoning_effort"] == "high"
    captured = capsys.readouterr()
    assert captured.out == "Hi"
    assert "effort: high\n" in captured.err


def _records(path):
    import json
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


@pytest.mark.parametrize("args,recorded", [
    (("openai:gpt-x",), True),
    (("gpt-x",), True),
    (("test:model",), False),
    (("--save-usage", "test:model"), True),
])
def test_usage_recording(monkeypatch, tmp_path, capsys, args, recorded):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    path = tmp_path / "llm7shi" / "usage.jsonl"
    _run(monkeypatch, ["one", "two"], _reply, args)
    records = _records(path)
    captured = capsys.readouterr()
    err = captured.err  # stderr, so a redirected stdout holds the answers
    assert "recording" not in captured.out and "total:" not in captured.out
    if recorded:
        # one record for the whole session, written on exit
        assert [(r["model"], r["input_tokens"]) for r in records] == [(args[-1], 6)]
        assert "usage: recording to" in err
        assert f"{args[-1]}|input:6|output:20|total:26" in err  # today's totals on exit
    else:
        assert records == []
        assert "recording" not in err


def test_usage_recorded_on_interrupt(monkeypatch, tmp_path, capsys):
    # Ctrl+C is not caught, but the finally still records what the session consumed
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    with pytest.raises(KeyboardInterrupt):
        _run(monkeypatch, ["one", KeyboardInterrupt], _reply, ("openai:gpt-x",))
    assert [r["input_tokens"] for r in _records(tmp_path / "llm7shi" / "usage.jsonl")] == [3]


def test_usage_recorded_for_failed_turn(monkeypatch, tmp_path, capsys):
    # an attempt that consumed tokens before the turn failed is still recorded
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))

    def consume_then_fail(messages, **kwargs):
        raise RuntimeError("boom")

    from llm7shi.client import Client
    original = Client.__call__

    def call(self, prompt, schema=None, **kwargs):
        self.usages.append(Usage(raw={"input_tokens": 5}))
        return original(self, prompt, schema, **kwargs)

    monkeypatch.setattr(Client, "__call__", call)
    _run(monkeypatch, ["one"], consume_then_fail, ("openai:gpt-x",))
    assert [r["input_tokens"] for r in _records(tmp_path / "llm7shi" / "usage.jsonl")] == [5]


def test_exit_and_help(monkeypatch, capsys):
    gen = _run(monkeypatch, ["/help", "/h", "/?", "/exit", "never sent"], _reply)
    out = capsys.readouterr().out
    assert out.count("/think on|off") == 3 and "unknown command" not in out
    gen.assert_not_called()


@pytest.mark.parametrize("cmd", ["/exit", "/quit", "/q"])
def test_exit_aliases(monkeypatch, cmd):
    _run(monkeypatch, [cmd, "never sent"], _reply).assert_not_called()


def test_error_keeps_session(monkeypatch, capsys):
    calls = []

    def flaky(messages, **kwargs):
        calls.append(messages)
        if len(calls) == 1:
            raise RuntimeError("boom")
        return _reply(messages, **kwargs)

    _run(monkeypatch, ["first", "second"], flaky)
    assert "RuntimeError: boom" in capsys.readouterr().err
    # the failed turn is not in history, so the second call sends only its own prompt
    assert calls[1] == [{"role": "user", "content": "second"}]


def _run_prompt(monkeypatch, prompt, fake, args=("test:model",)):
    def no_input(prompt=""):
        raise AssertionError("input() must not be called with -p")

    monkeypatch.setattr("builtins.input", no_input)
    with patch("llm7shi.client.generate_with_schema", side_effect=fake) as gen:
        code = main(["chat", *args, "-p", prompt])
    return code, gen


def test_prompt_sends_one_message_and_exits(monkeypatch, capsys):
    # sent as is, even when it looks like a /command
    code, gen = _run_prompt(monkeypatch, "/think off", _reply)
    assert code == 0
    assert gen.call_count == 1 and gen.call_args.args[0] == [{"role": "user", "content": "/think off"}]
    captured = capsys.readouterr()
    assert captured.out == "Hi"  # the answer alone; the model and stats lines go to stderr
    assert captured.err.startswith("model: test:model\n") and "/help" not in captured.err
    assert "output:10 (5.0 tps)" in captured.err


def test_warnings_go_to_stderr(monkeypatch, capsys):
    def fake(messages, *, file, **kwargs):
        file.write("partial")
        file.error("⚠️ Repetition detected, stopping generation")
        file.write("\n")
        return Response(text="partial", repetition=True)

    code, _ = _run_prompt(monkeypatch, "Hello", fake)
    captured = capsys.readouterr()
    # the stop warning and Client's regeneration notices stay out of the answer
    assert captured.out == "partial\n" * 3
    assert "Repetition detected" in captured.err and "attempt 1/3" in captured.err


@pytest.mark.parametrize("tty", [True, False])
def test_markdown_only_on_terminal(monkeypatch, tty):
    # color codes would replace the Markdown markers in a pipe or a file
    monkeypatch.setattr("sys.stdout.isatty", lambda: tty)
    _, gen = _run_prompt(monkeypatch, "Hello", _reply)
    assert gen.call_args.kwargs["markdown"] is tty


def test_prompt_failure_exits_1(monkeypatch, capsys):
    def fail(messages, **kwargs):
        raise RuntimeError("boom")

    code, _ = _run_prompt(monkeypatch, "Hello", fail)
    assert code == 1 and "RuntimeError: boom" in capsys.readouterr().err


def test_prompt_records_usage(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    code, _ = _run_prompt(monkeypatch, "Hello", _reply, ("openai:gpt-x",))
    assert code == 0
    assert [r["input_tokens"] for r in _records(tmp_path / "llm7shi" / "usage.jsonl")] == [3]


PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 16


def test_image_attached_to_next_message(monkeypatch, tmp_path, capsys):
    path = tmp_path / "my image.png"  # space: the rest of the line is one path
    path.write_bytes(PNG)
    gen = _run(monkeypatch, [f"/image {path}", "/image", "Describe", "Again"], _reply)
    out = capsys.readouterr().out
    assert out.count(f"image: {path}, image/png") == 2  # on add and on listing
    first = gen.call_args_list[0].args[0]
    assert [image.data for image in first[0]["images"]] == [PNG]
    # sent once: the next message has none of its own, only the copy in history
    second = gen.call_args_list[1].args[0]
    assert "images" not in second[-1] and second[0]["images"] == first[0]["images"]


def test_image_errors_and_clear(monkeypatch, tmp_path, capsys):
    path = tmp_path / "a.png"
    path.write_bytes(PNG)
    gen = _run(monkeypatch, [f"/image {tmp_path / 'missing.png'}", f"/image {path}", "/image clear", "/image", "Hi"], _reply)
    captured = capsys.readouterr()
    assert "FileNotFoundError" in captured.err
    assert "images cleared" in captured.out and "no images" in captured.out
    assert "unknown command" not in captured.out
    assert "images" not in gen.call_args.args[0][0]


def test_image_duplicate_rejected(monkeypatch, tmp_path, capsys):
    path = tmp_path / "a.png"
    path.write_bytes(PNG)
    monkeypatch.chdir(tmp_path)
    gen = _run(monkeypatch, [f"/image {path}", "/image a.png", "Hi"], _reply)
    assert "already attached: a.png" in capsys.readouterr().err
    assert len(gen.call_args.args[0][0]["images"]) == 1


def test_clear_discards_images(monkeypatch, tmp_path, capsys):
    path = tmp_path / "a.png"
    path.write_bytes(PNG)
    gen = _run(monkeypatch, [f"/image {path}", "/clear", "/image", "Hi"], _reply)
    assert "no images" in capsys.readouterr().out
    assert "images" not in gen.call_args.args[0][0]


def test_image_kept_after_failed_turn(monkeypatch, tmp_path, capsys):
    path = tmp_path / "a.png"
    path.write_bytes(PNG)
    calls = []

    def flaky(messages, **kwargs):
        calls.append(messages)
        if len(calls) == 1:
            raise RuntimeError("boom")
        return _reply(messages, **kwargs)

    _run(monkeypatch, [f"/image {path}", "first", "second"], flaky)
    assert [image.data for image in calls[1][0]["images"]] == [PNG]


def test_image_option_with_prompt(monkeypatch, tmp_path, capsys):
    a, b = tmp_path / "a.png", tmp_path / "b.png"
    a.write_bytes(PNG)
    b.write_bytes(PNG + b"b")
    code, gen = _run_prompt(monkeypatch, "Compare", _reply,
                            ("test:model", "--image", str(a), "--image", str(b)))
    assert code == 0
    sent = gen.call_args.args[0]
    assert sent[0]["content"] == "Compare"
    assert [image.data for image in sent[0]["images"]] == [PNG, PNG + b"b"]
    captured = capsys.readouterr()
    assert captured.out == "Hi"  # the image lines go to stderr with the model line
    assert f"image: {a}, image/png" in captured.err and f"image: {b}, image/png" in captured.err


def test_image_option_interactive(monkeypatch, tmp_path, capsys):
    # as if /image had been typed first: listed, sent with the first message only
    path = tmp_path / "a.png"
    path.write_bytes(PNG)
    gen = _run(monkeypatch, ["/image", "Describe", "Again"], _reply,
               ("test:model", "--image", str(path)))
    assert f"image: {path}, image/png" in capsys.readouterr().out
    first = gen.call_args_list[0].args[0]
    assert [image.data for image in first[0]["images"]] == [PNG]
    assert "images" not in gen.call_args_list[1].args[0][-1]


@pytest.mark.parametrize("names", [["missing.png"], ["a.png", "./a.png"]])
def test_image_option_error(monkeypatch, tmp_path, capsys, names):
    (tmp_path / "a.png").write_bytes(PNG)
    monkeypatch.chdir(tmp_path)
    args = [arg for name in names for arg in ("--image", name)]
    code, gen = _run_prompt(monkeypatch, "Hi", _reply, ("test:model", *args))
    assert code == 1 and gen.call_count == 0
    err = capsys.readouterr().err
    assert "FileNotFoundError" in err or "already attached: ./a.png" in err


def test_format_stats():
    usages = [Usage(raw={"input_tokens": 1000, "output_tokens": 20}), Usage(raw={"input_tokens": 1000, "output_tokens": 30})]
    assert format_stats([], {}) is None
    assert format_stats(usages, {"input_tokens": 2000.0, "output_tokens": 10.0}) == \
        "input:2,000 (2000.0 tps) | output:50 (10.0 tps) | total:2,050"
    assert format_stats(usages, {}) == "input:2,000 | output:50 | total:2,050"


def _resp(raw, thoughts_start=None, text_start=None):
    return Response(usage=Usage(raw=raw), start_time=0.0, thoughts_start_time=thoughts_start,
                    text_start_time=text_start, end_time=10.0)


def test_token_rates_excludes_reasoning():
    # answer tokens (100 - 60) over the answer span (6s -> 10s)
    resp = _resp({"input_tokens": 40, "output_tokens": 100, "reasoning_tokens": 60}, thoughts_start=2.0, text_start=6.0)
    assert token_rates(resp) == {"input_tokens": 20.0, "output_tokens": 10.0}


def test_token_rates_hidden_thinking():
    # thinking not streamed but counted: its time falls before text_start, not in the answer span
    resp = _resp({"input_tokens": 40, "output_tokens": 100, "reasoning_tokens": 60}, text_start=8.0)
    assert token_rates(resp) == {"input_tokens": 5.0, "output_tokens": 20.0}


def test_token_rates_reasoning_outside_completion():
    # Usage folds reasoning back into output when completion < reasoning, so the answer is completion alone
    raw = {"prompt_tokens": 40, "completion_tokens": 40, "total_tokens": 80,
           "completion_tokens_details": {"reasoning_tokens": 60}}
    resp = _resp(raw, thoughts_start=2.0, text_start=6.0)
    assert token_rates(resp) == {"input_tokens": 20.0, "output_tokens": 10.0}


def test_token_rates_without_reasoning_count():
    # no reasoning count (Ollama): all output timed from the first chunk of either kind
    resp = _resp({"prompt_eval_count": 40, "eval_count": 80}, thoughts_start=2.0, text_start=6.0)
    assert token_rates(resp) == {"input_tokens": 20.0, "output_tokens": 10.0}


def test_token_rates_without_timestamps():
    assert token_rates(Response(usage=Usage(raw={"input_tokens": 3}))) == {}


def _bash_turns(commands):
    """A fake model that requests each command in turn, then answers "Done"."""
    from llm7shi.response import ToolCall
    calls = []

    def fake(messages, **kwargs):
        calls.append(messages)
        if len(calls) <= len(commands):
            call = ToolCall(id=f"c{len(calls)}", name="bash", arguments={"command": commands[len(calls) - 1]})
            return Response(text="", tool_calls=[call])
        kwargs["file"].write("Done")
        return Response(text="Done")
    return fake, calls


def test_prompt_with_bash_rejected(capsys):
    # -p reads no input, so a command could never be confirmed
    with pytest.raises(SystemExit) as e:
        main(["chat", "--bash", "test:model", "-p", "Go"])
    assert e.value.code == 2 and "add --yolo" in capsys.readouterr().err


def test_yolo_runs_without_asking(monkeypatch, capsys):
    fake, calls = _bash_turns(["echo hello"])
    code, gen = _run_prompt(monkeypatch, "Go", fake, ("--yolo", "test:model"))  # input() would fail
    assert code == 0
    assert [t.__name__ for t in gen.call_args.kwargs["tools"]] == ["bash"]  # --yolo implies --bash
    assert [m["content"] for m in calls[-1] if m["role"] == "tool"] == ["hello\n[exit code: 0]"]
    captured = capsys.readouterr()
    assert "tools: bash (--yolo: commands run without asking)" in captured.err and captured.out == "Done"


def test_yolo_interactive(monkeypatch, capsys):
    fake, calls = _bash_turns(["echo hello"])
    _run(monkeypatch, ["Go"], fake, ("--yolo", "test:model"))  # "Go" is the only input read
    assert [m["content"] for m in calls[-1] if m["role"] == "tool"] == ["hello\n[exit code: 0]"]


def test_bash_runs_after_approval(monkeypatch, capsys):
    fake, calls = _bash_turns(["echo hello", "exit 3"])
    gen = _run(monkeypatch, ["Go", "y", "yes"], fake, ("--bash", "test:model"))
    captured = capsys.readouterr()
    assert "tools: bash" in captured.err
    # the command's output stays out of the answers
    assert "hello\n[exit code: 0]" in captured.err and "exit code" not in captured.out
    assert [t.__name__ for t in gen.call_args.kwargs["tools"]] == ["bash"]
    results = [m for m in calls[-1] if m["role"] == "tool"]
    assert [r["content"] for r in results] == ["hello\n[exit code: 0]", "[exit code: 3]"]


@pytest.mark.parametrize("answer,content", [
    ("", "The user declined to run this command"),
    ("n", "The user declined to run this command"),
    ("use ls instead", "The user declined to run this command: use ls instead"),
])
def test_bash_declined(monkeypatch, tmp_path, capsys, answer, content):
    marker = tmp_path / "ran"
    fake, calls = _bash_turns([f"touch {marker}"])
    _run(monkeypatch, ["Go", answer], fake, ("--bash", "test:model"))
    assert not marker.exists()
    assert calls[-1][-1]["content"] == content


def test_bash_off_by_default(monkeypatch, capsys):
    gen = _run(monkeypatch, ["Hello"], _reply)
    assert gen.call_args.kwargs["tools"] is None
    assert "tools:" not in capsys.readouterr().out


def test_bash_output_and_timeout(monkeypatch):
    from llm7shi.cli import chat
    monkeypatch.setattr(chat, "BASH_OUTPUT_LIMIT", 5)
    assert chat.bash("echo 1234567890; echo err >&2") == \
        "12345\n... (10 more characters truncated)\n[exit code: 0]"
    monkeypatch.setattr(chat, "BASH_TIMEOUT", 0.1)
    assert chat.bash("sleep 5") == "Error: timed out after 0.1 seconds"


def test_bash_error_after_results_keeps_session(monkeypatch, capsys):
    fake, calls = _bash_turns(["true"])

    def failing_reply(messages, **kwargs):
        if len(calls) == 1:  # the call sending the result back
            calls.append(messages)
            raise RuntimeError("boom")
        return fake(messages, **kwargs)

    _run(monkeypatch, ["Go", "y", "next"], failing_reply, ("--bash", "test:model"))
    assert "RuntimeError: boom" in capsys.readouterr().err
    # the answered call stays in history, followed directly by the next message
    assert [m["role"] for m in calls[-1]] == ["user", "assistant", "tool", "user"]


def test_token_rates_excludes_cached_input():
    # 40 input of which 30 cached: only the 10 fresh tokens over 2s
    resp = _resp({"input_tokens": 40, "cached_tokens": 30, "output_tokens": 10}, text_start=2.0)
    assert token_rates(resp)["input_tokens"] == 5.0


@pytest.mark.parametrize("model,expected", [
    ("openai:", "openai:gpt-5.6-luna"),
    ("ollama:", "ollama:qwen3.5:4b"),
    ("openrouter:", "openrouter:google/gemma-4-31b-it:free"),
    ("openai:gpt-x", "openai:gpt-x"),
    ("gpt-x", "gpt-x"),
    ("llama.cpp:", "llama.cpp:"),  # no fixed model to name
    ("strata:my-model", "strata:my-model"),
])
def test_fill_default_model(model, expected):
    from llm7shi.compat import fill_default_model
    assert fill_default_model(model) == expected


def test_default_model_shown_and_used(monkeypatch, capsys):
    """A bare `vendor:` is resolved once at startup: shown on the model line and
    passed to every request, so chatgpt: lists its models only once."""
    with patch("llm7shi.chatgpt.default_model", return_value="gpt-y") as default:
        gen = _run(monkeypatch, ["one", "two"], _reply, ("chatgpt:",))
    assert "model: chatgpt:gpt-y" in capsys.readouterr().err
    assert default.call_count == 1
    assert [c.kwargs["model"] for c in gen.call_args_list] == ["chatgpt:gpt-y"] * 2


@pytest.mark.parametrize("model", ["strata:", "strata:@http://192.168.x.y:8000/v1"])
def test_strata_without_model_rejected_at_startup(model, capsys):
    assert main(["chat", model]) == 1
    captured = capsys.readouterr()
    assert "model:" not in captured.out
    assert "ValueError: strata: requires a model name" in captured.err


def test_default_model_error(monkeypatch, capsys):
    with patch("llm7shi.chatgpt.default_model", side_effect=RuntimeError("not signed in")):
        assert main(["chat", "chatgpt:"]) == 1
    assert "RuntimeError: not signed in" in capsys.readouterr().err
