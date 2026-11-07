"""
Tests for `llm7shi translate` in llm7shi/cli/translate.py (no network:
generate_with_schema is mocked). The fake records a deep copy of each call's
extra_body, since the command edits the same dict between paragraphs.
"""

import copy
import io
import sys
from unittest.mock import patch

import pytest

from llm7shi.cli import main
from llm7shi.cli.translate import load_glossary, split_blocks
from llm7shi.response import Response


class Fake:
    def __init__(self, replies=None, response=None, exc=None):
        self.replies = replies or {}
        self.response = response
        self.exc = exc
        self.calls = []

    def __call__(self, messages, *, file, extra_body, **kwargs):
        self.calls.append({"messages": copy.deepcopy(messages),
                           "extra_body": copy.deepcopy(extra_body), "file": file, **kwargs})
        if self.exc:
            raise self.exc
        if self.response:
            return self.response
        text = self.replies.get(messages[-1]["content"], "T:" + messages[-1]["content"])
        if file is not None:
            file.write(text + "\n")
        return Response(text=text)


def _run(args, fake, stdin=None):
    with patch("llm7shi.client.generate_with_schema", side_effect=fake):
        if stdin is not None:
            with patch.object(sys, "stdin", io.StringIO(stdin)):
                return main(["translate", *args])
        return main(["translate", *args])


def test_split_blocks():
    text = "a\nb\n\n\n```py\nx\n\ny\n```\nc\n\n~~~\nopen"
    assert split_blocks(text) == [
        ("a\nb", True),
        ("```py\nx\n\ny\n```", False),
        ("c", True),
        ("~~~\nopen", False),  # an unclosed fence stays verbatim
    ]


def test_load_glossary(tmp_path):
    path = tmp_path / "g.tsv"
    path.write_text("オーナー\tassignee\n\n管理画面\tdashboard\n", encoding="utf-8")
    assert load_glossary(path) == [{"source": "オーナー", "target": "assignee"},
                                   {"source": "管理画面", "target": "dashboard"}]
    path.write_text("no tab here\n", encoding="utf-8")
    with pytest.raises(ValueError, match="g.tsv:1"):
        load_glossary(path)


def test_paragraphs_and_code_blocks(tmp_path, capsys):
    path = tmp_path / "in.md"
    path.write_text("一\n\n```\ncode\n```\n\n二", encoding="utf-8")
    fake = Fake()
    assert _run(["-t", "en", "-f", str(path)], fake) == 0
    assert capsys.readouterr().out == "T:一\n\n```\ncode\n```\n\nT:二\n"
    assert [c["messages"][-1]["content"] for c in fake.calls] == ["一", "二"]
    # piped output: streamed without terminal formatting, warnings diverted
    assert all(c["markdown"] is False for c in fake.calls)
    assert all(hasattr(c["file"], "error") for c in fake.calls)


def test_stdin(capsys):
    fake = Fake()
    assert _run(["-t", "en", "-f", "-"], fake, stdin="一\n\n二\n") == 0
    assert capsys.readouterr().out == "T:一\n\nT:二\n"


def test_no_input_shows_help(capsys):
    fake = Fake()
    assert _run(["-t", "en"], fake, stdin="never read") == 2
    assert "usage: llm7shi translate" in capsys.readouterr().out
    assert fake.calls == []


def test_defaults(capsys):
    """auto -> ja, as the template's own default: no source_lang is sent"""
    fake = Fake()
    assert _run(["La réunion est lundi.", "Встреча в понедельник."], fake) == 0
    assert fake.calls[0]["extra_body"]["chat_template_kwargs"] == {"target_lang": "ja"}
    assert fake.calls[0]["model"] == "llama.cpp:"
    assert fake.calls[0]["temperature"] == 0

    fake = Fake()
    _run(["-t", "fr", "-s", "en", "-c", "ctx", "Hello."], fake)
    assert fake.calls[0]["extra_body"]["chat_template_kwargs"] == {
        "target_lang": "fr", "source_lang": "en", "context": "ctx"}


def test_glossary_filtered_per_paragraph(tmp_path, capsys):
    path = tmp_path / "g.tsv"
    path.write_text("オーナー\tassignee\n管理画面\tdashboard\n", encoding="utf-8")
    fake = Fake()
    _run(["-g", str(path), "オーナーを変える。", "何もない。"], fake)
    assert fake.calls[0]["extra_body"]["chat_template_kwargs"]["glossary"] == [
        {"source": "オーナー", "target": "assignee"}]
    assert "glossary" not in fake.calls[1]["extra_body"]["chat_template_kwargs"]


def test_history_trimmed(capsys):
    fake = Fake()
    _run(["--history", "1", "一。", "二。", "三。"], fake)
    assert [m["content"] for m in fake.calls[2]["messages"]] == ["二。", "T:二。", "三。"]

    fake = Fake()
    _run(["--history", "0", "一。", "二。"], fake)
    assert [m["content"] for m in fake.calls[1]["messages"]] == ["二。"]


def test_terminal_gets_formatting(monkeypatch, capsys):
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    fake = Fake()
    _run(["一。", "二。"], fake)
    assert all(c["markdown"] is True for c in fake.calls)
    # the stream's own trailing newline, no second copy of the text
    assert capsys.readouterr().out == "T:一。\n\nT:二。\n"


def test_warnings_go_to_stderr(capsys):
    def fake(messages, *, file, **kwargs):
        file.write("partial")
        file.error("⚠️ Repetition detected, stopping generation")
        file.write("\n")
        return Response(text="partial", repetition=True)

    _run(["一。"], fake)
    captured = capsys.readouterr()
    assert captured.out == "partial\n"
    assert "Repetition detected" in captured.err


def test_form_needs_ja(capsys):
    with pytest.raises(SystemExit) as e:
        _run(["-t", "en", "--form", "plain", "会議です。"], Fake())
    assert e.value.code == 2
    assert "--form needs the target language ja" in capsys.readouterr().err

    fake = Fake()
    _run(["--form", "polite", "Hello."], fake)
    assert fake.calls[0]["extra_body"]["chat_template_kwargs"]["form"] == "polite"


def test_text_and_file_conflict(capsys):
    with pytest.raises(SystemExit):
        _run(["-f", "x.txt", "text"], Fake())


def test_stop_reported(capsys):
    fake = Fake(response=Response(text="loop", repetition=True))
    assert _run(["一。"], fake) == 0
    assert "block 1: output stopped (repetition)" in capsys.readouterr().err
    assert len(fake.calls) == 1  # no retry: temperature 0 would repeat it


def test_error_exit(capsys):
    assert _run(["一。"], Fake(exc=ConnectionError("refused"))) == 1
    assert "ConnectionError: refused" in capsys.readouterr().err
