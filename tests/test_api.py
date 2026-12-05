"""薄接口单测：只验证装配与错误语义，不依赖真实模型端点。"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client():
    return TestClient(app)


def test_healthz(client):
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json()["prompt_version"] == "ip.quotes.v1"


def test_extract_without_model_endpoint_returns_503(client, monkeypatch):
    for key in ("IP_QUOTES_LLM_ENDPOINT", "IP_QUOTES_LLM_API_KEY", "IP_QUOTES_LLM_MODEL"):
        monkeypatch.delenv(key, raising=False)
    resp = client.post(
        "/api/v1/ip/quotes/extract",
        json={
            "episode_id": "ep-x",
            "sanitizer_version": "ip.sanitize.v1",
            "segments": [{"seq": 1, "speaker_role": "guest", "text": "一句用来测试接口的话。"}],
        },
    )
    assert resp.status_code == 503
    assert "IP_QUOTES_LLM_ENDPOINT" in resp.json()["detail"]


def test_extract_rejects_unsanitized_transcript(client, monkeypatch):
    monkeypatch.setenv("IP_QUOTES_LLM_ENDPOINT", "https://llm.example.internal/v1/chat/completions")
    monkeypatch.setenv("IP_QUOTES_LLM_API_KEY", "test-key")
    monkeypatch.setenv("IP_QUOTES_LLM_MODEL", "internal-model")
    resp = client.post(
        "/api/v1/ip/quotes/extract",
        json={
            "episode_id": "ep-x",
            "sanitizer_version": "",
            "segments": [{"seq": 1, "speaker_role": "guest", "text": "一句用来测试接口的话。"}],
        },
    )
    assert resp.status_code == 422
    assert "脱敏" in resp.json()["detail"]
