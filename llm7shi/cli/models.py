"""List the models a provider offers, to pick a value for the `model` argument.

Run with: uv run llm7shi models openrouter [--free]
"""
import argparse
import json
import sys
import urllib.request

OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"

# Non-text input modalities, abbreviated to one letter each in a fixed order so
# the column lines up regardless of how the API happens to order the list.
_INPUT_ABBREV = [("image", "i"), ("file", "f"), ("audio", "a"), ("video", "v")]

# ID comes last: IDs vary widely in length (a few outliers are twice the median), so
# as the last column a long one only wraps its own row instead of widening every row
_OPENROUTER_HEADER = ("CTX", "MAXO", "IN$/M", "OUT$/M", "IN", "RTJ", "EXPIRE", "ID")


def fetch_openrouter_models(url: str = OPENROUTER_MODELS_URL) -> list[dict]:
    """Fetch the public model list (no API key needed)."""
    # fetched on every run: the free tier changes week to week, so a cached copy goes
    # stale; urllib rather than requests to avoid a dependency for a single GET
    with urllib.request.urlopen(url) as res:
        return json.load(res)["data"]


def _tokens(n) -> str:
    if n is None:
        return "-"
    for unit in (1_000_000, 1 << 20):  # providers use both 1M and 1MiB contexts
        if n >= unit and n % unit == 0:
            return f"{n // unit}M"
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

    sub.add_parser(
        "chatgpt",
        help="List the models your ChatGPT plan offers (after 'llm7shi chatgpt login')",
        description="List the models your ChatGPT plan offers, in server order; pass the "
                    "slug as chatgpt:<slug>. Requires 'llm7shi chatgpt login'.",
    )

    args = parser.parse_args(argv)

    if args.provider == "chatgpt":
        # the same filtered, server-ordered list that picks the default for an empty
        # "chatgpt:" model, so what is listed is what a request can use; the slugs
        # depend on the signed-in account, hence no static table
        try:
            from .. import chatgpt
            models = chatgpt.list_models()
        except Exception as e:  # ImportError (extra missing) or ChatGPTError: one line, not a traceback
            print(f"Error: {e}", file=sys.stderr)
            return 1
        print(format_chatgpt_models(models))
        return 0

    if args.provider == "openrouter":
        models = fetch_openrouter_models()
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
