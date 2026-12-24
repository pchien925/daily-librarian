"""Safety rails for every test: no internet, no .env, no real waiting, no repo files touched."""
import socket
import sys
from pathlib import Path

import pytest

# Lets the tests import the modules in the repo root when you just type `pytest`.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import main
import store
from fakes import FakeGemini


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # articles/ and out/ are relative paths
    monkeypatch.setattr(main, "load_dotenv", lambda: None)
    for name in ("API_KEY", "STORE_NAME", "MAX_ARTICLES", "TRIGGER"):
        monkeypatch.delenv(name, raising=False)

    real_getaddrinfo = socket.getaddrinfo

    def localhost_only(host, *args, **kwargs):
        assert host == "127.0.0.1", f"a test tried to reach {host}"
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", localhost_only)


@pytest.fixture(autouse=True)
def sleeps(monkeypatch):
    """Replace time.sleep. The list holds the seconds the code wanted to wait."""
    waits = []
    monkeypatch.setattr("time.sleep", waits.append)
    return waits


@pytest.fixture
def gemini(monkeypatch):
    """An in-memory Gemini that store.Store uses instead of the real client."""
    fake = FakeGemini()
    monkeypatch.setattr(store.genai, "Client", lambda **kwargs: fake)
    return fake
