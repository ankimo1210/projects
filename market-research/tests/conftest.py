"""Isolated saved-data app with all provider access disabled."""

import socket
import urllib.request
from pathlib import Path

import pytest


@pytest.fixture
def crypto_app(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest

    def blocked(*args, **kwargs):
        raise AssertionError("Offline app attempted a network request")

    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(urllib.request, "urlopen", blocked)
    monkeypatch.setattr("market_research.fetch.HttpClient.get", blocked)
    monkeypatch.setattr("market_research.providers._history", blocked)
    monkeypatch.setenv("MARKET_RESEARCH_DATA_ROOT", str(tmp_path))

    def open_app():
        app = AppTest.from_file(
            str(Path(__file__).parents[1] / "app" / "main.py"), default_timeout=30
        ).run()
        app.sidebar.radio(key="data_mode").set_value("保存データ").run()
        app.sidebar.radio(key="saved_view").set_value("暗号資産").run()
        assert not app.exception
        return app

    return open_app
