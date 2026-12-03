"""List the models a provider offers, to pick a value for the `model` argument.

Run with: uv run llm7shi models {openrouter [--free],openai,google,chatgpt} [--refresh]
"""
import argparse
import json
import os
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

from ..usage import _display_path

OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"
OPENAI_BASE_URL = "https://api.openai.com/v1"

# Long enough that repeated runs while picking a model reuse one fetch, short enough
# that the weekly-changing free tier is never far behind.
CACHE_TTL = 3600

# Non-text input modalities, abbreviated to one letter each in a fixed order so
# the column lines up regardless of how the API happens to order the list.
_INPUT_ABBREV = [("image", "i"), ("file", "f"), ("audio", "a"), ("video", "v")]

# ID comes last: IDs vary widely in length (a few outliers are twice the median), so
# as the last column a long one only wraps its own row instead of widening every row
_OPENROUTER_HEADER = ("CTX", "MAXO", "IN$/M", "OUT$/M", "IN", "RTJ", "EXPIRE", "ID")


def fetch_openrouter_models(url: str = OPENROUTER_MODELS_URL) -> list[dict]:
    """Fetch the public model list (no API key needed)."""
    # urllib rather than requests to avoid a dependency for a single GET
    with urllib.request.urlopen(url) as res:
        return json.load(res)["data"]


def fetch_openai_models() -> list[dict]:
    """GET /v1/models at api.openai.com with OPENAI_API_KEY."""
    from openai import OpenAI

    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise ValueError("OPENAI_API_KEY is not set")
    # base_url is fixed so OPENAI_BASE_URL (a compatible server) never receives the key
    client = OpenAI(api_key=api_key, base_url=OPENAI_BASE_URL)
    return [m.model_dump() for m in client.models.list()]


def fetch_google_models() -> list[dict]:
    """List the Gemini API models GEMINI_API_KEY can use."""
    # the client google: requests use, so the list is for the same key
    from ..gemini import _get_client

    # the pager fetches every page; exclude_none keeps the cache file small
    return [m.model_dump(mode="json", exclude_none=True) for m in _get_client().models.list()]


def cache_path(provider: str) -> Path:
    """`$XDG_CACHE_HOME/llm7shi/models-<provider>.json`, or under `~/.cache`."""
    base = Path(os.environ["XDG_CACHE_HOME"]) if os.environ.get("XDG_CACHE_HOME") else Path.home() / ".cache"
    return base / "llm7shi" / f"models-{provider}.json"


def load_models(provider: str, fetch, refresh: bool = False) -> tuple[list[dict], float, Path]:
    """(models, fetch time as epoch seconds, cache path); fetches only when the cache is
    missing, unreadable, older than CACHE_TTL or refresh is set. Fetch errors propagate."""
    path = cache_path(provider)
    if not refresh:
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
            # the fetch time is stored in the file rather than taken from its mtime, so a
            # copied or touched file is not mistaken for a fresh one
            if 0 <= time.time() - cached["fetched_at"] < CACHE_TTL:
                return cached["models"], cached["fetched_at"], path
        except (OSError, ValueError, KeyError, TypeError):
            pass  # a broken cache is just a miss
    models = fetch()
    fetched_at = time.time()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({"fetched_at": fetched_at, "models": models}), encoding="utf-8")
    os.replace(tmp, path)  # never leave a half-written cache for a concurrent run to read
    return models, fetched_at, path


def clear_cache(provider: str) -> None:
    cache_path(provider).unlink(missing_ok=True)


def _cache_header(fetched_at: float, path: Path) -> str:
    # same shape as `llm7shi usage show`; the time also tells how old the list is
    return f"# {datetime.fromtimestamp(fetched_at):%Y/%m/%d %H:%M} | {_display_path(path)}"


def _tokens(n) -> str:
    if n is None:
        return "-"
    # providers use both decimal and binary sizes; an exact multiple of either is shown
    # by its usual name (65536 as 64K, not 66K), anything else is rounded
    for unit, suffix in ((1_000_000, "M"), (1 << 20, "M"), (1000, "K"), (1 << 10, "K")):
        if n >= unit and n % unit == 0:
            return f"{n // unit}{suffix}"
    if n >= 1000:
        return f"{round(n / 1000)}K"
    return str(n)


def _price(per_token) -> str:
    if per_token is None:
        return "-"
    p = float(per_token)
    if p < 0:
        return "var"  # routers such as openrouter/auto bill per the model they pick
    if p == 0:
        return "0"
    return f"{p * 1_000_000:.2f}"


def _inputs(model: dict) -> str:
    mods = model.get("architecture", {}).get("input_modalities") or []
    return "".join(c for name, c in _INPUT_ABBREV if name in mods) or "-"


def _think(model: dict) -> str:
    """Whether the model reasons, and whether include_thoughts=False can stop it.

    The compat layer maps include_thoughts=False to reasoning.enabled=False, which
    mandatory-reasoning models ignore; that is the case worth flagging.
    """
    if "reasoning" not in (model.get("supported_parameters") or []):
        return "-"
    info = model.get("reasoning") or {}
    if info.get("mandatory"):
        return "M"  # mandatory: reasoning.enabled=False is ignored, so it always thinks
    return "D" if info.get("default_enabled") else "O"  # on by default / optional


def _flags(model: dict) -> str:
    """Think, tools and JSON support as one fixed-position letter each, like INPUT."""
    params = model.get("supported_parameters") or []
    tools = "T" if "tools" in params else "-"
    # structured_outputs means json_schema is enforced; response_format alone may only be
    # JSON mode, so schema= output is not guaranteed to match
    json_ = "S" if "structured_outputs" in params else "J" if "response_format" in params else "-"
    return _think(model) + tools + json_


def _expires(date) -> str:
    """YYYY-MM-DD as YYMMDD to keep the column narrow; anything else is shown as is."""
    if not date:
        return "-"
    parts = date.split("-")
    if len(parts) == 3 and len(parts[0]) == 4 and all(p.isdigit() for p in parts):
        return parts[0][2:] + parts[1] + parts[2]
    return date


def _openrouter_row(model: dict) -> tuple[str, ...]:
    pricing = model.get("pricing") or {}
    return (
        _tokens(model.get("context_length")),
        _tokens((model.get("top_provider") or {}).get("max_completion_tokens")),
        _price(pricing.get("prompt")),
        _price(pricing.get("completion")),
        _inputs(model),
        _flags(model),
        _expires(model.get("expiration_date")),  # free/preview models are retired on a schedule
        model["id"],
    )


def _zero_priced(model: dict) -> bool:
    # routers (-1) and models without pricing are not zero-priced
    pricing = model.get("pricing") or {}
    try:
        return all(float(pricing[k]) == 0 for k in ("prompt", "completion"))
    except (KeyError, TypeError, ValueError):
        return False


def _text_only_output(model: dict) -> bool:
    outputs = model.get("architecture", {}).get("output_modalities") or ["text"]
    return set(outputs) == {"text"}


def _is_free(model: dict) -> bool:
    # either signal counts: some zero-priced models lack the ":free" suffix. Zero
    # prices only cover text tokens, so models that also output e.g. audio (Lyria)
    # are billed in a way the pricing does not show and are not counted as free.
    if model["id"].endswith(":free"):
        return True
    return _zero_priced(model) and _text_only_output(model)


def priced_free_ids(models: list[dict]) -> list[str]:
    """IDs that end with ':free' but are not zero-priced; not expected to occur."""
    return sorted(m["id"] for m in models if m["id"].endswith(":free") and not _zero_priced(m))


def format_openrouter_models(models: list[dict], free: bool = False) -> str:
    if free:
        models = [m for m in models if _is_free(m)]
    rows = [_OPENROUTER_HEADER] + [_openrouter_row(m) for m in sorted(models, key=lambda m: m["id"])]
    widths = [max(len(r[i]) for r in rows) for i in range(len(_OPENROUTER_HEADER))]
    # left-align the text columns (IN, RTJ, EXPIRE, ID), right-align numbers
    left = {4, 5, 6, 7}
    lines = []
    for r in rows:
        cells = [c.ljust(w) if i in left else c.rjust(w) for i, (c, w) in enumerate(zip(r, widths))]
        lines.append(" ".join(cells).rstrip())
    return "\n".join(lines)


def format_chatgpt_models(models: list[dict]) -> str:
    # ID last, as in the OpenRouter table; the wider gap suits a two-column list
    rows = [("NAME", "ID")] + [(m.get("display_name") or "-", m["slug"]) for m in models]
    width = max(len(name) for name, _ in rows)
    return "\n".join(f"{name.ljust(width)}    {slug}" for name, slug in rows)


def _date(epoch) -> str:
    """Epoch seconds as YYYY/MM/DD; with only two columns there is room for the full year."""
    if not isinstance(epoch, (int, float)):
        return "-"
    return datetime.fromtimestamp(epoch).strftime("%Y/%m/%d")


def format_openai_models(models: list[dict]) -> str:
    # sorted by ID and ID last, as in the OpenRouter table; the API gives no context,
    # price or capability fields. owned_by is left out: it is "system" or, for some
    # older public models, "openai-internal", which says nothing about availability,
    # and fine-tuned models are already marked by their "ft:" ID prefix. Non-chat
    # models (embeddings, audio, images) are kept: filtering them by name would drift
    # as OpenAI adds models.
    rows = [("CREATED", "ID")] + [
        (_date(m.get("created")), m["id"]) for m in sorted(models, key=lambda m: m["id"])
    ]
    width = max(len(created) for created, _ in rows)
    return "\n".join(f"{created.ljust(width)} {model_id}" for created, model_id in rows)


def _generates(model: dict) -> str:
    """Y if google: can call the model, which it does through generateContent.

    Live, embedding and other models that lack it are listed anyway (as with OpenAI's
    non-chat models) but marked, since a google: request to them fails.
    """
    actions = model.get("supported_actions")
    if actions is None:
        return "?"  # not reported
    return "Y" if "generateContent" in actions else "-"


def format_google_models(models: list[dict]) -> str:
    # sorted by ID and ID last, as in the other tables; the display name goes before it
    # because names contain spaces. The "models/" prefix is dropped: google:<id> takes
    # the bare ID.
    rows = [("CTX", "MAXO", "GEN", "NAME", "ID")] + [
        (
            _tokens(m.get("input_token_limit")),
            _tokens(m.get("output_token_limit")),
            _generates(m),
            m.get("display_name") or "-",
            m["name"].removeprefix("models/"),
        )
        for m in sorted(models, key=lambda m: m["name"])
    ]
    widths = [max(len(r[i]) for r in rows) for i in range(4)]
    return "\n".join(
        f"{r[0].rjust(widths[0])} {r[1].rjust(widths[1])} {r[2].ljust(widths[2])} {r[3].ljust(widths[3])} {r[4]}"
        for r in rows
    )


def main(argv: list[str] | None = None, prog: str | None = None) -> int:
    parser = argparse.ArgumentParser(prog=prog, description="List the models a provider offers")
    # one subparser per provider: listing options such as --free are provider-specific
    sub = parser.add_subparsers(dest="provider", required=True, metavar="<provider>")

    openrouter = sub.add_parser(
        "openrouter",
        help="List OpenRouter models sorted by ID",
        description="List OpenRouter models sorted by ID. Prices are USD per 1M tokens. "
                    "CTX: context length. MAXO: max output tokens. IN: non-text inputs (i=image f=file a=audio v=video). "
                    "RTJ: one letter each for reasoning (M=mandatory: always reasons, "
                    "D=default: reasons unless disabled, O=optional: reasons when enabled), "
                    "tools (T=tools) and JSON (S=schema: structured outputs, J=JSON mode "
                    "only); - means unsupported. "
                    "EXPIRE: retirement date as YYMMDD.",
    )
    openrouter.add_argument("--free", action="store_true", help="Only show models whose ID ends with ':free', or text-output models whose input and output prices are both 0")

    openai_parser = sub.add_parser(
        "openai",
        help="List OpenAI API models sorted by ID (needs OPENAI_API_KEY)",
        description="List the models OPENAI_API_KEY can use at api.openai.com, sorted by ID; "
                    "pass the ID as openai:<id>. Includes non-chat models (embeddings, audio, "
                    "images) and the key's fine-tuned models. CREATED: creation date. "
                    "OPENAI_BASE_URL is ignored.",
    )

    google_parser = sub.add_parser(
        "google",
        help="List Gemini API models sorted by ID (needs GEMINI_API_KEY)",
        description="List the models GEMINI_API_KEY can use, sorted by ID; pass the ID as "
                    "google:<id>. Includes non-chat models (embeddings, images, video). "
                    "CTX: input token limit. MAXO: output token limit. GEN: Y if the model "
                    "supports generateContent, which google: requests use (- means it does "
                    "not, e.g. Live or embedding models; ? means not reported).",
    )

    chatgpt_parser = sub.add_parser(
        "chatgpt",
        help="List the models your ChatGPT plan offers (after 'llm7shi chatgpt login')",
        description="List the models your ChatGPT plan offers, in server order; pass the "
                    "slug as chatgpt:<slug>. Requires 'llm7shi chatgpt login'.",
    )

    refresh_help = f"Fetch the list even if the cached copy is less than {CACHE_TTL // 60} minutes old"
    for p in (openrouter, openai_parser, google_parser, chatgpt_parser):
        p.add_argument("--refresh", action="store_true", help=refresh_help)

    args = parser.parse_args(argv)

    if args.provider == "chatgpt":
        # the same filtered, server-ordered list that picks the default for an empty
        # "chatgpt:" model, so what is listed is what a request can use; the slugs
        # depend on the signed-in account, hence no static table (and the cache is
        # cleared on login/logout)
        try:
            from .. import chatgpt
            models, fetched_at, path = load_models("chatgpt", chatgpt.list_models, args.refresh)
        except Exception as e:  # ImportError (extra missing) or ChatGPTError: one line, not a traceback
            print(f"Error: {e}", file=sys.stderr)
            return 1
        print(_cache_header(fetched_at, path))
        print(format_chatgpt_models(models))
        return 0

    if args.provider == "google":
        try:
            models, fetched_at, path = load_models("google", fetch_google_models, args.refresh)
        except Exception as e:  # missing key, auth or network error: one line, not a traceback
            print(f"Error: {e}", file=sys.stderr)
            return 1
        print(_cache_header(fetched_at, path))
        print(format_google_models(models))
        return 0

    if args.provider == "openai":
        # the list depends on the key, which the cache does not record (that would mean
        # storing the key or a hash of it); after switching keys, --refresh shows the new one's
        try:
            models, fetched_at, path = load_models("openai", fetch_openai_models, args.refresh)
        except Exception as e:  # missing key, auth or network error: one line, not a traceback
            print(f"Error: {e}", file=sys.stderr)
            return 1
        print(_cache_header(fetched_at, path))
        print(format_openai_models(models))
        return 0

    if args.provider == "openrouter":
        try:
            models, fetched_at, path = load_models("openrouter", fetch_openrouter_models, args.refresh)
        except Exception as e:  # network or HTTP error: one line, not a traceback
            print(f"Error: {e}", file=sys.stderr)
            return 1
        print(_cache_header(fetched_at, path))
        print(format_openrouter_models(models, free=args.free))
        if args.free:
            # listed anyway (the suffix may be right and the price stale), but flagged
            # after the table so the inconsistency is not missed
            for model_id in priced_free_ids(models):
                print(f"warning: {model_id} ends with ':free' but its price is not 0", file=sys.stderr)
        return 0

    parser.error(f"unknown provider: {args.provider}")  # pragma: no cover


if __name__ == "__main__":
    raise SystemExit(main())
