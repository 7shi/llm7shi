"""Shared pytest fixtures."""

import pytest


@pytest.fixture(autouse=True)
def _isolated_cache(tmp_path_factory, monkeypatch):
    # CLI tests run `llm7shi models` with mocked fetches; keep their cache files out
    # of the real ~/.cache, where they would be shown as the actual model list
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path_factory.mktemp("cache")))
