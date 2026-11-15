# cli/ocr.py - `llm7shi ocr` Command

## Why This Implementation Exists

`ollama run glm-ocr "Text Recognition: FILE"` reads one page well, but a book has hundreds of pages, and on some of them GLM-OCR runs away. With `ollama run`, such a page fills the screen until it is killed by hand. The command began as a script in a book-transcription project (2026-11-15, Ollama 0.30.6) and was taken in so that other projects can use it.

### `ollama run` as the Reference
**Problem**: Small differences in the request, unnoticed by an API wrapper, changed GLM-OCR's output for the worse, and nothing in a single page's text shows that it came out worse.

**Solution**: The request was made to equal `ollama run`'s, and checked by comparing outputs on a page with notes. The prompt and the `think` setting each carry a comment on where they differed. A change to the request is checked the same way.

### Stop, Write and List Instead of Retry or Drop
**Problem**: Retrying a runaway doesn't help, because GLM-OCR at temperature 0 repeats it. Dropping the page would lose its good part, and blank pages always run away.

**Solution**: Stopping is left to the stream check, writing the page as it stood to `ocr()`, and judging the finished text to `runaway()`, which errs on the side of listing. A person then cuts each listed page by hand. `--check` runs the same judgment alone over files already written, e.g. after cutting.

### Resumable by the Output Files Alone
**Problem**: Long runs get interrupted, or a second run is started on the same pages.

**Solution**: Whether a text file exists is the only state, so no state file has to be kept in step with the output. The comments in `ocr()` say how a file never stands for an unfinished page.
