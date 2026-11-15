"""
Tests for `llm7shi ocr` in llm7shi/cli/ocr.py (no network: generate_with_schema
is mocked). The images are tiny files with a PNG signature, enough for
load_images to accept them.
"""

from unittest.mock import patch

import pytest

from llm7shi.cli import main
from llm7shi.cli.ocr import DEFAULT_PROMPT, output_path, repetition, runaway
from llm7shi.response import Response

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 8


class Fake:
    def __init__(self, replies=None, repetition=False):
        self.replies = replies or {}
        self.repetition = repetition
        self.calls = []

    def __call__(self, messages, *, file, **kwargs):
        self.calls.append({"messages": messages, **kwargs})
        path = messages[-1]["images"][0].path
        text = self.replies.get(path, f"text of {path}\n")
        return Response(text=text, repetition=self.repetition)


def _images(tmp_path, *names):
    paths = []
    for name in names:
        p = tmp_path / name
        p.write_bytes(PNG)
        paths.append(p)
    return paths


def _run(args, fake):
    with patch("llm7shi.client.generate_with_schema", side_effect=fake):
        return main(["ocr", *map(str, args)])


def test_repetition():
    assert repetition("See Inf. ii. 52 sqq. See Inf. ii. 52 sqq.") == "See Inf. ii. 52 sqq."
    assert repetition("ab" * 15) is not None  # a character pair without end
    assert repetition("ab" * 5) is None
    assert repetition("A page read once, with nothing twice.") is None


def test_runaway():
    assert runaway("a clean page") == []
    assert runaway("```markdown\nx\n```") == ["```"]


def test_output_path(tmp_path):
    assert output_path(tmp_path / "005.png", None) == tmp_path / "005.txt"
    assert output_path(tmp_path / "005.png", tmp_path / "out") == tmp_path / "out" / "005.txt"


def test_reads_beside_images(tmp_path):
    a, b = _images(tmp_path, "001.png", "002.png")
    fake = Fake()
    assert _run([a, b], fake) == 0
    assert (tmp_path / "001.txt").read_text() == f"text of {a}\n"
    assert (tmp_path / "002.txt").read_text() == f"text of {b}\n"
    call = fake.calls[0]
    assert call["model"] == "ollama:glm-ocr"
    assert call["include_thoughts"] is None  # no `think` sent, as `ollama run`
    assert call["messages"][-1]["content"] == DEFAULT_PROMPT
    assert len(fake.calls[1]["messages"]) == 1  # no earlier page resent


def test_outdir_model_prompt(tmp_path):
    (a,) = _images(tmp_path, "001.png")
    fake = Fake()
    out = tmp_path / "out"
    assert _run([a, "-o", out, "-m", "ollama:other", "-p", "OCR:"], fake) == 0
    assert (out / "001.txt").exists()
    assert fake.calls[0]["model"] == "ollama:other"
    assert fake.calls[0]["messages"][-1]["content"] == "OCR:"


def test_skips_existing(tmp_path):
    a, b = _images(tmp_path, "001.png", "002.png")
    (tmp_path / "001.txt").write_text("kept\n")
    fake = Fake()
    assert _run([a, b], fake) == 0
    assert len(fake.calls) == 1
    assert (tmp_path / "001.txt").read_text() == "kept\n"


def test_runaway_written_and_listed(tmp_path, capsys):
    (a,) = _images(tmp_path, "001.png")
    fake = Fake(repetition=True)
    assert _run([a], fake) == 0
    assert (tmp_path / "001.txt").exists()
    assert f"1 pages ran away (stopped or with a sign), written as they stood: {a}" \
        in capsys.readouterr().err


def test_empty_text(tmp_path):
    (a,) = _images(tmp_path, "001.png")
    assert _run([a], Fake({str(a): "  \n"})) == 0
    assert (tmp_path / "001.txt").read_text() == ""


def test_missing_image(tmp_path):
    fake = Fake()
    assert _run([tmp_path / "none.png"], fake) == 1
    assert fake.calls == []


def test_no_images(capsys):
    assert main(["ocr"]) == 2


def test_check(tmp_path, capsys):
    a, b, c = _images(tmp_path, "001.png", "002.png", "003.png")
    (tmp_path / "001.txt").write_text("clean page\n")
    (tmp_path / "002.txt").write_text("```\nx\n```\n")
    fake = Fake()
    assert _run(["--check", a, b, c], fake) == 0
    out = capsys.readouterr()
    assert out.out == f"{tmp_path / '002.txt'}: ```\n"
    assert "2 files checked, 1 with a runaway" in out.err
    assert fake.calls == []


def test_check_outdir(tmp_path, capsys):
    (tmp_path / "001.txt").write_text("same line here\nsame line here\n")
    assert main(["ocr", "--check", "-o", str(tmp_path)]) == 0
    assert "001.txt: repetition 'same line here'" in capsys.readouterr().out


def test_check_needs_target():
    with pytest.raises(SystemExit):
        main(["ocr", "--check"])
