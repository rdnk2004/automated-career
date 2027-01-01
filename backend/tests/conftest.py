"""Tests use disposable storage and synthetic provider responses, never developer keys."""
import os
from unittest.mock import patch

import httpx
import pytest
from pydantic_settings import DotEnvSettingsSource

# Settings is constructed at import time, before pytest fixtures start.
os.environ.update(
    APP_SECRET_KEY="offline",
    DATABASE_URL="postgresql+asyncpg://offline@127.0.0.1:1/offline",
    GITHUB_PAT="", GITHUB_USERNAME="sample", GEMINI_API_KEY="offline",
    INDEED_API_KEY="", INDEED_PUBLISHER_ID="", API_AUTH_KEY="",
    N8N_WEBHOOK_URL="http://127.0.0.1:1",
)
with patch.object(DotEnvSettingsSource, "_read_env_files", return_value={}):
    import config  # noqa: F401


@pytest.fixture(autouse=True)
def offline_providers(monkeypatch):
    import google.generativeai as genai

    async def offline_http(*args, **kwargs):
        raise httpx.ConnectError("Offline test transport")

    async def offline_model(*args, **kwargs):
        raise RuntimeError("Offline test model")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", offline_http)
    monkeypatch.setattr(genai.GenerativeModel, "generate_content_async", offline_model)
