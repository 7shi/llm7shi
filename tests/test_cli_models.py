"""
Tests for the `llm7shi models` CLI (no network: the fetches are mocked).
"""

import json
from unittest.mock import Mock, patch

from llm7shi.cli import main
from datetime import datetime

from llm7shi.cli.models import (
    CACHE_TTL, cache_path, fetch_endpoint_models, fetch_google_models, fetch_openai_models, parse_endpoint, format_chatgpt_models, format_google_models,
    format_endpoint_models, format_openai_models,
    format_openrouter_models, load_models,
)

MODELS = [
    {
        "id": "z/paid", "context_length": 1048576, "pricing": {"prompt": "0.000003", "completion": "0.000015"},
        "architecture": {"input_modalities": ["text", "video", "image"]},
        "top_provider": {"max_completion_tokens": 128000},
        "supported_parameters": ["reasoning", "tools", "structured_outputs", "response_format"],
        "reasoning": {"mandatory": True}, "expiration_date": "2026-12-31",
    },
    {
        "id": "a/model:free", "context_length": 32768, "pricing": {"prompt": "0", "completion": "0"},
        "architecture": {"input_modalities": ["text"]},
        "top_provider": {"max_completion_tokens": None},
        "supported_parameters": ["reasoning", "response_format"],
        "reasoning": {"mandatory": False, "default_enabled": True}, "expiration_date": None,
    },
    {
        "id": "openrouter/auto", "context_length": 2000000, "pricing": {"prompt": "-1", "completion": "-1"},
        "architecture": {"input_modalities": ["text"]}, "top_provider": {},
        "supported_parameters": [], "expiration_date": None,
    },
]


def _rows(text):
    return [line.split() for line in text.splitlines()[1:] if not line.startswith("#")]


def test_sorted_and_formatted():
    rows = _rows(format_openrouter_models(MODELS))
    assert [r[-1] for r in rows] == ["a/model:free", "openrouter/auto", "z/paid"]
    assert rows[0] == ["32K", "-", "0", "0", "-", "D-J", "-", "a/model:free"]
    assert rows[1] == ["2M", "-", "var", "var", "-", "---", "-", "openrouter/auto"]
    assert rows[2] == ["1M", "128K", "3.00", "15.00", "iv", "MTS", "2026/12/31", "z/paid"]


def test_free_filter():
    assert [r[-1] for r in _rows(format_openrouter_models(MODELS, free=True))] == ["a/model:free"]


EXTRA = [
    {"id": "b/zero", "pricing": {"prompt": "0", "completion": "0"}},
    {"id": "c/priced:free", "pricing": {"prompt": "0", "completion": "0.000001"}},
    {"id": "d/no-pricing"},
    {
        "id": "e/audio", "pricing": {"prompt": "0", "completion": "0"},
        "architecture": {"output_modalities": ["text", "audio"]},
    },
]


def test_free_filter_suffix_or_price():
    # a ":free" suffix or zero prices is enough; models without pricing or with
    # non-text output (billed outside the token prices) are excluded
    rows = _rows(format_openrouter_models(MODELS + EXTRA, free=True))
    assert [r[-1] for r in rows] == ["a/model:free", "b/zero", "c/priced:free"]


def test_free_warns_on_priced_suffix(capsys):
    with patch("llm7shi.cli.models.fetch_openrouter_models", return_value=MODELS + EXTRA):
        assert main(["models", "openrouter", "--free"]) == 0
    err = capsys.readouterr().err
    assert "c/priced:free" in err and "a/model:free" not in err


def test_cli_dispatch(capsys):
    with patch("llm7shi.cli.models.fetch_openrouter_models", return_value=MODELS):
        assert main(["models", "openrouter", "--free"]) == 0
    out = capsys.readouterr().out
    assert "a/model:free" in out and "z/paid" not in out


def test_chatgpt_format():
    # server order is kept; the name column is padded so IDs line up, a missing name shows "-"
    text = format_chatgpt_models([{"slug": "m-1", "display_name": "M One"}, {"slug": "m-2"}])
    assert text.splitlines() == ["NAME     ID", "M One    m-1", "-        m-2"]


def test_openai_format():
    # sorted by ID with the ID last; created is local-time YYYY/MM/DD
    created = datetime(2024, 5, 13, 12).timestamp()
    text = format_openai_models([
        {"id": "gpt-z", "created": created, "owned_by": "system", "shutdown_date": "2026-12-11"},
        {"id": "ft:gpt-a:org", "created": None, "owned_by": "user-org", "shutdown_date": None},
    ])
    assert text.splitlines() == [
        "CREATED    EXPIRED    ID",
        "-          -          ft:gpt-a:org",
        "2024/05/13 2026/12/11 gpt-z",
    ]


def test_openai_requires_key_and_ignores_base_url(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    try:
        fetch_openai_models()
        assert False, "expected ValueError"
    except ValueError as e:
        assert "OPENAI_API_KEY" in str(e)

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://localhost:1/v1")
    model = Mock()
    model.model_dump.return_value = {"id": "gpt-x"}
    with patch("openai.OpenAI") as client_cls:
        client_cls.return_value.models.list.return_value = [model]
        assert fetch_openai_models() == [{"id": "gpt-x"}]
    assert client_cls.call_args.kwargs == {"api_key": "sk-test", "base_url": "https://api.openai.com/v1"}


def test_openai_cli(capsys):
    with patch("llm7shi.cli.models.fetch_openai_models", return_value=[{"id": "gpt-x", "created": 0, "owned_by": "system"}]):
        assert main(["models", "openai"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].endswith(f"| {cache_path('openai')}") and lines[-1].endswith(" gpt-x")


def test_google_format():
    # sorted by ID with the ID last and "models/" dropped; missing limits/names show "-"
    text = format_google_models([
        {"name": "models/gemini-z", "display_name": "Gemini Z", "input_token_limit": 1048576,
         "output_token_limit": 65536, "supported_actions": ["generateContent", "countTokens"]},
        {"name": "models/embed-a", "supported_actions": ["embedContent"]},
        {"name": "models/live-b", "input_token_limit": 131072, "output_token_limit": 8192},
    ])
    assert text.splitlines() == [
        " CTX MAXO GEN NAME     ID",
        "   -    - -   -        embed-a",
        "  1M  64K Y   Gemini Z gemini-z",
        "128K   8K ?   -        live-b",
    ]


def test_tokens_decimal_and_binary():
    from llm7shi.cli.models import _tokens
    assert [_tokens(n) for n in (None, 1, 1000, 1024, 7168, 32768, 128000, 131072, 200000, 1048576, 2000000, 12345)] == \
        ["-", "1", "1K", "1K", "7K", "32K", "128K", "128K", "200K", "1M", "2M", "12K"]


def test_google_fetch_uses_gemini_client():
    model = Mock()
    model.model_dump.return_value = {"name": "models/gemini-x"}
    with patch("llm7shi.gemini._get_client") as get_client:
        get_client.return_value.models.list.return_value = [model]
        assert fetch_google_models() == [{"name": "models/gemini-x"}]
    model.model_dump.assert_called_once_with(mode="json", exclude_none=True)


def test_google_cli(capsys):
    with patch("llm7shi.cli.models.fetch_google_models", return_value=[{"name": "models/gemini-x"}]):
        assert main(["models", "google"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].endswith(f"| {cache_path('google')}") and lines[-1].endswith(" gemini-x")


def test_cache_location(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    assert cache_path("openrouter") == tmp_path / "llm7shi" / "models-openrouter.json"


def test_cache_reused_until_ttl_or_refresh():
    fetch = Mock(return_value=MODELS)
    models, fetched_at, path = load_models("openrouter", fetch)
    assert models == MODELS and fetch.call_count == 1 and path.exists()

    assert load_models("openrouter", fetch)[1] == fetched_at  # fresh: no fetch
    assert fetch.call_count == 1

    load_models("openrouter", fetch, refresh=True)
    assert fetch.call_count == 2

    # the stored fetch time decides, not the file's mtime
    data = json.loads(path.read_text())
    data["fetched_at"] -= CACHE_TTL + 1
    path.write_text(json.dumps(data))
    load_models("openrouter", fetch)
    assert fetch.call_count == 3


def test_broken_cache_is_refetched():
    path = cache_path("openrouter")
    path.parent.mkdir(parents=True)
    path.write_text("{not json")
    fetch = Mock(return_value=MODELS)
    assert load_models("openrouter", fetch)[0] == MODELS
    assert fetch.call_count == 1


def test_fetch_error_is_one_line_and_keeps_cache(capsys):
    with patch("llm7shi.cli.models.fetch_openrouter_models", side_effect=OSError("offline")):
        assert main(["models", "openrouter"]) == 1
    assert capsys.readouterr().err == "Error: offline\n"
    assert not cache_path("openrouter").exists()


def test_cli_prints_cache_header(capsys):
    with patch("llm7shi.cli.models.fetch_openrouter_models", return_value=MODELS) as fetch:
        assert main(["models", "openrouter"]) == 0
        assert main(["models", "openrouter"]) == 0
    assert fetch.call_count == 1
    first = capsys.readouterr().out.splitlines()[0]
    assert first.startswith("# ") and first.endswith(f"| {cache_path('openrouter')}")


def test_chatgpt_login_logout_clear_cache():
    # the list depends on the signed-in account; login is stopped right away by an error
    from llm7shi import chatgpt

    path = cache_path("chatgpt")
    for command in ("login", "logout"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}")
        with patch("llm7shi.chatgpt.logout", return_value=True), \
             patch("llm7shi.chatgpt.login", side_effect=chatgpt.ChatGPTError("stop")):
            main(["chatgpt", command])
        assert not path.exists()


def _mock_models(client_cls, ids):
    models = []
    for model_id in ids:
        m = Mock()
        m.model_dump.return_value = {"id": model_id, "created": None}
        models.append(m)
    client_cls.return_value.models.list.return_value = models


def test_endpoint_parse():
    assert parse_endpoint("http://h:1/v1") == ("http://h:1/v1", None)
    assert parse_endpoint("@http://h:1/v1|MY_KEY") == ("http://h:1/v1", "MY_KEY")


def test_endpoint_key(monkeypatch):
    # a placeholder unless a key variable is named; OPENAI_API_KEY is never sent
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    with patch("openai.OpenAI") as client_cls:
        _mock_models(client_cls, ["m"])
        assert fetch_endpoint_models("http://h:1/v1") == [{"id": "m", "created": None}]
        kwargs = client_cls.call_args.kwargs
        assert (kwargs["api_key"], kwargs["base_url"], kwargs["max_retries"]) == ("not-needed", "http://h:1/v1", 0)
        assert kwargs["timeout"].connect == 3.0

        monkeypatch.setenv("MY_KEY", "secret")
        fetch_endpoint_models("http://h:1/v1", "MY_KEY")
        assert client_cls.call_args.kwargs["api_key"] == "secret"

    monkeypatch.delenv("MY_KEY")
    try:
        fetch_endpoint_models("http://h:1/v1", "MY_KEY")
        assert False, "expected ValueError"
    except ValueError as e:
        assert "MY_KEY" in str(e)


def test_openai_cli_base_url(monkeypatch, capsys):
    # OPENAI_BASE_URL lists that server, without the key and without a cache file
    monkeypatch.setenv("OPENAI_BASE_URL", "http://h:1/v1")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with patch("openai.OpenAI") as client_cls:
        _mock_models(client_cls, ["b", "a"])
        assert main(["models", "openai"]) == 0
        assert client_cls.call_args.kwargs["base_url"] == "http://h:1/v1"
        # an endpoint argument wins over the variable
        assert main(["models", "openai", "http://other:2/v1"]) == 0
        assert client_cls.call_args.kwargs["base_url"] == "http://other:2/v1"
    out = capsys.readouterr().out.splitlines()
    assert out[:4] == ["# http://h:1/v1", "ID", "a", "b"]
    assert out[4] == "# http://other:2/v1"
    assert not cache_path("openai").exists()


def test_local_server_cli(monkeypatch, capsys):
    # same endpoint order as requests: host variable, then OPENAI_BASE_URL, then default
    monkeypatch.delenv("STRATA_HOST", raising=False)
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    with patch("openai.OpenAI") as client_cls:
        _mock_models(client_cls, ["m"])
        assert main(["models", "strata"]) == 0
        assert client_cls.call_args.kwargs["base_url"] == "http://127.0.0.1:47831/v1"

        monkeypatch.setenv("OPENAI_BASE_URL", "http://h:1/v1")
        assert main(["models", "strata"]) == 0
        assert client_cls.call_args.kwargs["base_url"] == "http://h:1/v1"

        monkeypatch.setenv("STRATA_HOST", "192.168.0.8")
        assert main(["models", "strata"]) == 0
        assert client_cls.call_args.kwargs["base_url"] == "http://192.168.0.8:47832/v1"

        monkeypatch.setenv("LLAMA_CPP_HOST", "box")
        assert main(["models", "llama.cpp"]) == 0
        assert client_cls.call_args.kwargs["base_url"] == "http://box:9931/v1"


def test_endpoint_cli_error(capsys):
    with patch("openai.OpenAI") as client_cls:
        client_cls.return_value.models.list.side_effect = RuntimeError("Connection error.")
        assert main(["models", "llama.cpp", "http://h:1/v1"]) == 1
    assert capsys.readouterr().err == "Error: http://h:1/v1: Connection error.\n"


def test_endpoint_format():
    # Strata: the columns it reports, CREATED left out since no model has it
    strata = [{
        "id": "ling", "object": "model", "owned_by": "strata", "status": {"value": "loaded"},
        "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["text"]},
        "context_length": 131072, "meta": {"label": "Ling Air", "n_ctx": 131072},
    }]
    assert format_endpoint_models(strata).splitlines() == [
        " CTX IN STATUS NAME     ID",
        "128K i  loaded Ling Air ling",
    ]
    # llama-server: CTX from meta.n_ctx (not n_ctx_train), PARAMS and QUANT; "created"
    # is the request time there, so it is never a column
    llama = [
        {"id": "b", "created": 1796793075, "architecture": {"input_modalities": ["text"]},
         "meta": {"n_ctx": 32768, "n_ctx_train": 262144, "n_params": 2878595584, "ftype": "Q4_K - Medium"}},
        {"id": "a", "created": 1796793075, "shutdown_date": "2027-01-14",
         "meta": {"n_params": 27_000_000_000}},
    ]
    assert format_endpoint_models(llama).splitlines() == [
        "CTX IN PARAMS QUANT         EXPIRED    ID",
        "  - -     27B -             2027/01/14 a",
        "32K -    2.9B Q4_K - Medium -          b",
    ]


def test_local_server_cli_api_key(monkeypatch):
    # the vendor's key variable is used when set, as in requests
    monkeypatch.setenv("STRATA_HOST", "192.168.0.8")
    monkeypatch.setenv("STRATA_API_KEY", "secret")
    with patch("openai.OpenAI") as client_cls:
        _mock_models(client_cls, ["m"])
        assert main(["models", "strata"]) == 0
        kwargs = client_cls.call_args.kwargs
        assert (kwargs["api_key"], kwargs["base_url"]) == ("secret", "http://192.168.0.8:47832/v1")
        # an explicit endpoint names its own key
        assert main(["models", "strata", "http://other:1/v1"]) == 0
        assert client_cls.call_args.kwargs["api_key"] == "not-needed"
