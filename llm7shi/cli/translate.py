"""`llm7shi translate` CLI: translate text with PLaMo 3 Translate, paragraph by paragraph.

Run with: uv run llm7shi translate [TEXT ...] [-f FILE] [-t LANG]
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from ..client import Client
from ..terminal import error, wait_retry

FENCE_RE = re.compile(r"^\s*(```|~~~)")

DEFAULT_HISTORY = 4


def split_blocks(text: str) -> list[tuple[str, bool]]:
    """Split text into (block, translate) pairs: paragraphs separated by blank
    lines are translated, fenced code blocks are kept verbatim."""
    blocks: list[tuple[str, bool]] = []
    lines: list[str] = []
    fence: str | None = None  # opening marker while inside a code block

    def flush(translate: bool) -> None:
        if lines:
            blocks.append(("\n".join(lines), translate))
            lines.clear()

    for line in text.splitlines():
        m = FENCE_RE.match(line)
        if fence is not None:
            lines.append(line)
            if m and m.group(1) == fence:
                fence = None
                flush(False)
        elif m:
            flush(True)
            fence = m.group(1)
            lines.append(line)
        elif line.strip():
            lines.append(line)
        else:
            flush(True)
    flush(fence is None)  # an unclosed fence stays verbatim to the end
    return blocks


def load_glossary(path: Path) -> list[dict[str, str]]:
    """Read a glossary file: one `source<TAB>target` pair per line, blank lines skipped."""
    glossary = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        source, sep, target = line.partition("\t")
        if not sep or not source.strip() or not target.strip():
            raise ValueError(f"{path}:{n}: expected 'source<TAB>target'")
        glossary.append({"source": source.strip(), "target": target.strip()})
    return glossary


class AnswerStream:
    """Output stream for the client: the translation goes to `out`, while the
    error()/wait_retry() hooks (stop warnings, retry messages and countdowns)
    go to stderr, so a redirected stdout holds the translation alone."""

    def __init__(self, out):
        self.out = out

    def write(self, text: str) -> None:
        self.out.write(text)

    def flush(self) -> None:
        self.out.flush()

    def error(self, text: str) -> None:
        error(text)

    def wait_retry(self, delay: int, message: str = "Retrying...") -> None:
        wait_retry(delay, message)


def translate(
    client: Client,
    blocks: list[tuple[str, bool]],
    glossary: list[dict[str, str]],
    history: int,
    out,
) -> None:
    """Translate the blocks in order, writing each with a blank line in between.

    The client streams each translation to its own `file`; `out` is the same
    stdout, written directly for the separators and the verbatim code blocks.
    """
    variables = client.extra_body["chat_template_kwargs"]
    for i, (block, do_translate) in enumerate(blocks):
        if i:
            out.write("\n")
        if not do_translate:
            out.write(block + "\n")
            continue
        # only the entries that occur in this paragraph, so a large glossary
        # doesn't fill every request
        terms = [g for g in glossary if g["source"] in block]
        if terms:
            variables["glossary"] = terms
        else:
            variables.pop("glossary", None)
        # a runaway guard sized to the paragraph: a translation is rarely more
        # than a few times longer than its source, even from Japanese to English
        client.max_length = len(block) * 5 + 100
        resp = client(block)  # the stream ends with exactly one newline
        if resp.repetition or resp.max_length is not None:
            reason = "repetition" if resp.repetition else "length limit"
            error(f"block {i + 1}: output stopped ({reason})")
        if history:
            # keep the latest pairs only: input and output share the context window
            del client.history[:-2 * history]
        out.flush()


def main(argv: list[str] | None = None, prog: str | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog=prog,
        # raw, so the license URL in the epilog is never broken across lines
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="""\
Translate text with PLaMo 3 Translate (llama-server --jinja by default).
Paragraphs separated by blank lines are translated in order, with the previous
pairs sent as translation history; fenced code blocks are kept.""",
        # the help is where users of the command meet the model's terms on outputs
        epilog="""\
The translations are outputs of PLaMo 3 Translate, provided under the
PLaMo Community License:
  https://plamo.preferredai.jp/info/plamo-community-license-en
Article 5 (Usage of Outputs): outputs may be publicly distributed only when
clearly indicated as outputs of the model, and models trained on them are
derived models under the same license.""",
    )
    parser.add_argument("text", nargs="*", help="Text to translate; each argument is its own paragraph")
    parser.add_argument("-f", "--file", type=Path, help="Read the text from a file ('-' for stdin)")
    parser.add_argument("-t", "--to", dest="target", metavar="LANG", default="ja",
                        help="Target language code (default: ja, the model's own default)")
    parser.add_argument("-s", "--from", dest="source", metavar="LANG",
                        help="Source language code; detected by the model when omitted")
    parser.add_argument("-c", "--context", help="Reference context for interpreting the text")
    parser.add_argument("-g", "--glossary", type=Path, metavar="FILE",
                        help="Glossary file with one 'source<TAB>target' pair per line")
    parser.add_argument("--form", choices=["plain", "polite"], help="Japanese style (only with target ja)")
    parser.add_argument("-m", "--model", default="llama.cpp:",
                        help="Model with vendor prefix (default: llama.cpp:, see OPENAI_BASE_URL)")
    parser.add_argument("--history", type=int, default=DEFAULT_HISTORY, metavar="N",
                        help=f"Previous pairs sent as translation history (default: {DEFAULT_HISTORY}; 0 for none)")
    args = parser.parse_args(argv)

    if not args.text and not args.file:
        # no implicit stdin: a bare command would otherwise sit waiting for input
        parser.print_help()
        return 2
    if args.text and args.file:
        parser.error("give TEXT or -f, not both")
    if args.history < 0:
        parser.error("--history must be 0 or more")
    if args.form and args.target != "ja":
        # the template raises on it; fail before reading the input
        parser.error(f"--form needs the target language ja (target: {args.target})")
    try:
        glossary = load_glossary(args.glossary) if args.glossary else []
        if args.text:
            text = "\n\n".join(args.text)  # each argument is its own paragraph
        elif str(args.file) == "-":
            text = sys.stdin.read()
        else:
            text = args.file.read_text(encoding="utf-8")
    except (OSError, ValueError) as e:
        error(str(e))
        return 1

    blocks = split_blocks(text)
    client = Client.plamo3translate(
        args.target,
        model=args.model,
        source_lang=args.source,
        context=args.context,
        form=args.form,
        show_params=False,
        keep_history=args.history > 0,
        # temperature 0 makes a retry repeat the same output; the stop is reported instead
        retries=1,
        # terminal formatting only on a terminal: in a pipe or a file the color
        # codes would replace the Markdown markers of the translation
        markdown=sys.stdout.isatty(),
        file=AnswerStream(sys.stdout),
    )
    try:
        translate(client, blocks, glossary, args.history, sys.stdout)
    except KeyboardInterrupt:
        print(file=sys.stderr)
        return 130
    except Exception as e:
        error(f"{type(e).__name__}: {e}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
