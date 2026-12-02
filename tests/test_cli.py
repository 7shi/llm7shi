"""
Tests for the command-line entry point in llm7shi/cli/__init__.py.
"""

import pytest

from llm7shi import __version__
from llm7shi.cli import main


def test_version(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out == f"llm7shi {__version__}\n"


def test_usage_help_shows_invoked_name(capsys):
    # "usage" is dispatched before the top-level parser, so its help must still
    # name the command as typed rather than a bare script name
    with pytest.raises(SystemExit):
        main(["usage", "-h"])
    assert capsys.readouterr().out.startswith("usage: llm7shi usage ")


def test_closed_pipe_is_quiet(tmp_path):
    # a reader that stops early (`llm7shi ... | head`) must not produce a traceback
    # or an "Exception ignored" message at interpreter exit; a real process is needed
    # because the second message comes from the shutdown flush of stdout
    import subprocess
    import sys

    md = tmp_path / "big.md"
    md.write_text("line\n" * 200_000)  # well past the pipe buffer, so writes block then fail
    proc = subprocess.Popen(
        [sys.executable, "-m", "llm7shi", "md", str(md)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    proc.stdout.read(10)
    proc.stdout.close()
    err = proc.stderr.read().decode()
    assert proc.wait(timeout=60) == 1
    assert err == ""


def test_closed_pipe_is_quiet_for_buffered_output():
    # short output stays in the buffer until exit; with the reader already gone the
    # final flush fails, here after argparse's SystemExit from --help
    import os
    import subprocess
    import sys

    r, w = os.pipe()
    os.close(r)
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "llm7shi", "--help"],
            stdout=w, stderr=subprocess.PIPE, timeout=60,
        )
    finally:
        os.close(w)
    assert proc.returncode == 1
    assert proc.stderr.decode() == ""
