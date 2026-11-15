"""`llm7shi ocr` CLI: read page images with an OCR model (GLM-OCR on Ollama by default).

Run with: uv run llm7shi ocr IMAGE... [-o OUTDIR] [-m MODEL] [-p PROMPT]
          uv run llm7shi ocr --check [-o OUTDIR] [IMAGE...]
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from ..client import Client
from ..terminal import error

DEFAULT_MODEL = "ollama:glm-ocr"
# no trailing space: `ollama run glm-ocr "Text Recognition: FILE"` takes the path out of
# its prompt, and its output is matched only without the space left behind; a trailing
# space changes the output (a marginal label read into the first line, the page foot lost)
DEFAULT_PROMPT = "Text Recognition:"

# A repetition: a stretch of UNIT characters or more (across lines too) followed at once,
# after nothing but white space, by itself TIMES - 1 times more; or a short pattern
# repeated end to end over RUN characters or more (a character or a fence without end).
# Not llm7shi's detect_repetition, which is made to stop a stream early and safely, not to
# judge a finished page. Every page listed is looked at and cut by hand, so the check
# errs on the side of listing: missing a runaway costs more than looking at a page that
# is right. A text's own repetitions are listed too ("me alone, me alone", 10-18
# characters), and dot leaders; GLM-OCR's repeats seen were 20 characters or more (a
# note's last sentence written twice), but shorter ones are not ruled out.
TIMES, UNIT, RUN = 2, 10, 30


def repetition(text: str, times: int = TIMES, unit: int = UNIT, run: int = RUN) -> str | None:
    """The first repeated stretch of a text, or None."""
    m = re.search(r"(\S.{%d,}?)(?:\s*\1){%d}" % (unit - 1, times - 1), text, re.S)
    if m:
        return m.group(1)
    for m in re.finditer(r"(\S.{0,%d}?)\1+" % (unit - 2), text, re.S):
        if len(m.group(0)) >= run:
            return m.group(1)
    return None


def runaway(text: str) -> list[str]:
    """The signs of a runaway in a page's text: a repetition, or a code fence."""
    signs = []
    r = repetition(text)
    if r:
        signs.append(f"repetition {r[:40]!r}")
    # GLM-OCR may restart the page inside "```markdown" and repeat it, or the fences
    # alone; the stream check stops some of these, not all (a page written three times
    # between fences passed it), so a fence anywhere is a sign
    if "```" in text:
        signs.append("```")
    return signs


def output_path(image: Path, outdir: Path | None) -> Path:
    """NNN.txt for NNN.png: in OUTDIR when given, else beside the image."""
    return outdir / f"{image.stem}.txt" if outdir else image.with_suffix(".txt")


def check(paths: list[Path]) -> int:
    """List the files that show a runaway; return their number."""
    found = 0
    for f in paths:
        signs = runaway(f.read_text(encoding="utf-8"))
        if signs:
            found += 1
            print(f"{f}: {', '.join(signs)}")
    print(f"{len(paths)} files checked, {found} with a runaway", file=sys.stderr)
    return found


def read(image: Path, model: str, prompt: str):
    """One call on a fresh client; the response, stopped or not (resp.repetition)."""
    client = Client(
        model=model,
        # None sends no `think` at all, as `ollama run` does; `think: false` (what False
        # becomes for a model without thinking) changes GLM-OCR's output, and on a blank
        # page it emitted code fences without end
        include_thoughts=None,
        show_params=False,
        # one page per call: no earlier page is resent
        keep_history=False,
        # GLM-OCR runs at temperature 0, so a second try repeats the first, runaway included
        retries=1,
        # terminal formatting only on a terminal: a redirected log keeps the raw text
        markdown=sys.stderr.isatty(),
        file=sys.stderr,  # progress only; the text goes to the files
    )
    return client(prompt, images=[image])


def ocr(images: list[Path], outdir: Path | None, model: str, prompt: str) -> list[str]:
    """Read the images whose text file is missing; return the ones that ran away."""
    if outdir:
        outdir.mkdir(parents=True, exist_ok=True)
    todo = [p for p in images if not output_path(p, outdir).exists()]
    print(f"{len(images)} images, {len(images) - len(todo)} done, {len(todo)} to read",
          file=sys.stderr)
    stopped, skipped = [], []
    for i, image in enumerate(todo, 1):
        out = output_path(image, outdir)
        print(f"\n=== {image} ({i}/{len(todo)}) ===", file=sys.stderr)
        # checked again here: another run may have written it since the list was made
        if out.exists():
            skipped.append(str(image))
            print(f"-> {out} exists now, skipped", file=sys.stderr)
            continue
        resp = read(image, model, prompt)
        text = resp.text.strip()
        # written only once the page is finished or stopped, so an interrupted run
        # leaves no partial file to be skipped next time
        out.write_text(text + "\n" if text else "", encoding="utf-8")
        if resp.repetition or runaway(text):
            stopped.append(str(image))
            print(f"\n-> {out} (ran away)", file=sys.stderr)
        else:
            print(f"\n-> {out}", file=sys.stderr)
    if skipped:
        print(f"\n{len(skipped)} pages written meanwhile by another run, skipped: "
              f"{' '.join(skipped)}", file=sys.stderr)
    if stopped:
        print(f"\n{len(stopped)} pages ran away (stopped or with a sign), written as they "
              f"stood: {' '.join(stopped)}", file=sys.stderr)
    return stopped


def main(argv: list[str] | None = None, prog: str | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog=prog,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="""\
Read page images with an OCR model (GLM-OCR on Ollama by default), writing
NNN.txt for NNN.png. Images whose text file exists are skipped, so an
interrupted run can be started again. A page that runs away (repeats itself)
is stopped, written as it stood and listed at the end, to be cut by hand.""",
    )
    parser.add_argument("images", nargs="*", type=Path, metavar="IMAGE", help="Page images")
    parser.add_argument("-o", "--outdir", type=Path,
                        help="Directory for the text files (default: beside each image)")
    parser.add_argument("-m", "--model", default=DEFAULT_MODEL,
                        help=f"Model with vendor prefix (default: {DEFAULT_MODEL})")
    parser.add_argument("-p", "--prompt", default=DEFAULT_PROMPT,
                        help=f"Prompt sent with each image (default: {DEFAULT_PROMPT!r})")
    parser.add_argument("--check", action="store_true",
                        help="Read nothing; list the text files already written (of the "
                             "IMAGEs, or all *.txt in OUTDIR) that show a runaway")
    args = parser.parse_args(argv)

    if args.check:
        if args.images:
            paths = [output_path(p, args.outdir) for p in args.images]
        elif args.outdir:
            paths = sorted(args.outdir.glob("*.txt"))
        else:
            parser.error("--check needs IMAGEs or -o")
        check([p for p in paths if p.exists()])
        return 0
    if not args.images:
        # help rather than an error: a bare command is most likely a question
        parser.print_help()
        return 2
    missing = [str(p) for p in args.images if not p.is_file()]
    if missing:
        # fail before the first page rather than in the middle of a run
        error(f"no such image: {' '.join(missing)}")
        return 1

    try:
        ocr(args.images, args.outdir, args.model, args.prompt)
    except KeyboardInterrupt:
        print(file=sys.stderr)
        return 130
    except Exception as e:
        error(f"{type(e).__name__}: {e}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
