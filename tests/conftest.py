"""Shared pytest fixtures."""

import pytest


@pytest.fixture(autouse=True)
def _isolated_cache(tmp_path_factory, monkeypatch):
    # CLI tests run `llm7shi models` with mocked fetches; keep their cache files out
    # of the real ~/.cache, where they would be shown as the actual model list
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path_factory.mktemp("cache")))


@pytest.fixture(autouse=True)
def _no_local_server_keys(monkeypatch):
    # set in a developer's shell, these would add "|ENV" to llama.cpp:/strata: requests
    # and change what the endpoint tests see
    monkeypatch.delenv("LLAMA_CPP_API_KEY", raising=False)
    monkeypatch.delenv("STRATA_API_KEY", raising=False)
