"""Command-line entry point for llm7shi, installed as the `llm7shi` command.

Run with: uv run llm7shi <command> [args]
"""
import argparse
import os
import sys

from .. import __version__
from ..terminal import render_file


def main(argv=None):
    try:
        try:
            return _main(argv)
        finally:
            # flush here so buffered output (one big print, or argparse's help before
            # SystemExit) fails inside this try rather than at interpreter exit
            sys.stdout.flush()
    except BrokenPipeError:
        # the reader closed early (e.g. `llm7shi models openrouter | head`): stop quietly
        # instead of a traceback. stdout is pointed at devnull because the interpreter
        # flushes it again at exit, which would raise and print "Exception ignored ..."
        # (recipe from the Python docs, "Note on SIGPIPE").
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
        return 1


def _main(argv):
    argv = sys.argv[1:] if argv is None else list(argv)

    # "usage", "models", "chat", "translate", "ocr" and "chatgpt" own their argparse CLIs (see usage.py
    # etc.); forward to them rather than redefining their parsers here. Imported on demand so that
    # `python -m llm7shi.cli.usage` does not find itself already in sys.modules
    # (runpy's RuntimeWarning).
    if argv and argv[0] == "usage":
        from .usage import main as usage_main
        return usage_main(argv[1:], prog="llm7shi usage")
    if argv and argv[0] == "models":
        from .models import main as models_main
        return models_main(argv[1:], prog="llm7shi models")
    if argv and argv[0] == "chat":
        from .chat import main as chat_main
        return chat_main(argv[1:], prog="llm7shi chat")
    if argv and argv[0] == "translate":
        from .translate import main as translate_main
        return translate_main(argv[1:], prog="llm7shi translate")
    if argv and argv[0] == "ocr":
        from .ocr import main as ocr_main
        return ocr_main(argv[1:], prog="llm7shi ocr")
    if argv and argv[0] == "chatgpt":
        from .chatgpt import main as chatgpt_main
        return chatgpt_main(argv[1:], prog="llm7shi chatgpt")

    parser = argparse.ArgumentParser(
        prog="llm7shi",
        description="Command-line tools bundled with the llm7shi library.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True, metavar="<command>")

    md = sub.add_parser(
        "md",
        help="Render a Markdown file with llm7shi's terminal formatting",
        description="Render a Markdown file to the terminal with the same colored "
                    "formatting llm7shi applies to streamed LLM output (bold, inline "
                    "code, code fences). The file is fed through the streaming "
                    "converter in chunks, so this is mainly for checking how output "
                    "will look without calling an API; it also works as a simple "
                    "Markdown viewer.",
    )
    md.add_argument("file", help="Path to the Markdown file")

    sub.add_parser(
        "usage",
        help="Show or merge recorded token usage (usage.jsonl); "
             "run 'llm7shi usage -h' for its options",
        add_help=False,  # never reached: "usage" is dispatched above before parsing
    )
    sub.add_parser(
        "models",
        help="List the models a provider offers (e.g. 'openrouter --free'); "
             "run 'llm7shi models -h' for its options",
        add_help=False,  # never reached: dispatched above like "usage"
    )
    sub.add_parser(
        "chat",
        help="Chat interactively with a model; run 'llm7shi chat -h' for its options",
        add_help=False,  # never reached: dispatched above like "usage"
    )
    sub.add_parser(
        "translate",
        help="Translate text with PLaMo 3 Translate; run 'llm7shi translate -h' for its options",
        add_help=False,  # never reached: dispatched above like "usage"
    )
    sub.add_parser(
        "ocr",
        help="Read page images with GLM-OCR; run 'llm7shi ocr -h' for its options",
        add_help=False,  # never reached: dispatched above like "usage"
    )
    sub.add_parser(
        "chatgpt",
        help="Sign in with ChatGPT for chatgpt: models; run 'llm7shi chatgpt -h' for its commands",
        add_help=False,  # never reached: dispatched above like "usage"
    )

    args = parser.parse_args(argv)

    if args.command == "md":
        render_file(args.file)  # streams in chunks, exercising the same path as live LLM output
        return 0

    parser.error(f"unknown command: {args.command}")  # pragma: no cover

