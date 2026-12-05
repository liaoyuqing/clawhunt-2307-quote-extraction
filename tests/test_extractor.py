"""提示词文件与调用层单测：版本号、few-shot、脱敏门、模型解耦、L1 草稿语义。"""
from __future__ import annotations

import json
import re

import pytest

from app.ip.quotes.extractor import (
    LocalModelClient,
    ModelError,
    StubModelClient,
    extract,
    load_prompt,
    parse_model_output,
    render_prompt,
)
from app.ip.sanitize import UnsanitizedTranscriptError

FEW_SHOT_HEADING = re.compile(r"^## 示例\s*\d")
FENCE = "```"


def test_prompt_has_version_and_three_few_shots(prompt_text):
    """AC4：提示词含版本号与 3 条虚构 few-shot 示例。"""
    assert prompt_text.startswith("version: ip.quotes.v1")
    headings = [line for line in prompt_text.splitlines() if FEW_SHOT_HEADING.match(line)]
    assert len(headings) == 3, headings
    assert prompt_text.count("期望输出：") == 3
    assert "（全部虚构）" in prompt_text


def test_prompt_declares_forbidden_items(prompt_text):
    for token in ("金额", "隐私", "掩码标记", "audience", "拼在一起", "5–10"):
        assert token in prompt_text, token


def test_load_prompt_rejects_wrong_version(tmp_path):
    p = tmp_path / "bad.md"
    p.write_text("version: ip.quotes.v0\n内容", encoding="utf-8")
    with pytest.raises(ValueError):
        load_prompt(p)


def test_render_prompt_injects_only_needed_fields(ep01):
    text = render_prompt(ep01)
    assert '"episode_id": "ep01"' in text
    assert '"seq": 1' in text
    tail = text.split(FENCE + "json", 1)[1]
    payload = json.loads(tail.rsplit(FENCE, 1)[0])
    assert len(payload["segments"]) == len(ep01.segments)
    assert set(payload["segments"][0]) == {"seq", "speaker_role", "timestamp", "text"}


def _five_quote_payload():
    return {
        "version": "ip.quotes.v1",
        "episode_id": "ep01",
        "quotes": [
            {"text": "先把连接写进流程，再谈平台，不然平台只是一个更贵的会议室。", "seq": 24,
             "speaker_role": "guest", "theme": "观点", "reason": "收尾金句，反差强"},
            {"text": "满意是结果，需求是入口，问错问题就只能拿到客气话。", "seq": 22,
             "speaker_role": "guest", "theme": "方法", "reason": "对仗结构，适合做封面"},
            {"text": "记录本身就是一种承诺，写下来的人和没写下来的人，三个月后差得很远。", "seq": 15,
             "speaker_role": "guest", "theme": "反思", "reason": "把记录提到承诺层面"},
            {"text": "所以我们把招商业务员的考核改了，从签约数改成撮合数。", "seq": 11,
             "speaker_role": "guest", "theme": "方法", "reason": "考核改动，可直接抄"},
            {"text": "因为会员真正缺的不是工位，而是能对上话的人。", "seq": 4,
             "speaker_role": "guest", "theme": "观点", "reason": "点破真实需求"},
        ],
    }


def test_extract_happy_path(ep01):
    raw = json.dumps(_five_quote_payload(), ensure_ascii=False)
    result = extract(ep01, StubModelClient({"ep01": raw}))
    assert len(result.draft.quotes) == 5
    assert result.draft.stage == "L1"
    assert result.draft.sendable is False
    assert result.draft.requires_human_review is True
    task = result.draft.review_task()
    assert task["queue"] == "content_review"
    assert task["sendable"] is False and task["requires_human_review"] is True


def test_extract_requires_sanitized_transcript(transcript):
    """未标记脱敏版本的转写稿必须被拒绝，而不是降级放行。"""
    from app.ip.quotes.models import Transcript

    dirty = Transcript(
        episode_id=transcript.episode_id,
        title=transcript.title,
        topic=transcript.topic,
        sanitizer_version="",
        segments=transcript.segments,
    )
    with pytest.raises(UnsanitizedTranscriptError):
        extract(dirty, StubModelClient(default="{}"))


def test_extract_rejects_raw_pii_in_transcript():
    from app.ip.quotes.models import Segment, Transcript

    leaky = Transcript(
        episode_id="ep-leak",
        title="泄露测试",
        topic="泄露",
        sanitizer_version="ip.sanitize.v1",
        segments=(Segment(1, "guest", "guest", "00:00:01", 1000, "有事打我电话 13800001111 就行。"),),
    )
    with pytest.raises(UnsanitizedTranscriptError):
        extract(leaky, StubModelClient(default="{}"))


def test_parse_model_output_tolerates_fence():
    raw = FENCE + "json\n" + '{"quotes": []}' + "\n" + FENCE
    assert parse_model_output(raw) == []


def test_parse_model_output_rejects_bad_json():
    with pytest.raises(ModelError):
        parse_model_output("{not json")
    with pytest.raises(ModelError):
        parse_model_output("")
    with pytest.raises(ModelError):
        parse_model_output('{"items": []}')


def test_stub_client_is_offline_and_records_prompt(ep01):
    client = StubModelClient(default='{"quotes": []}')
    extract(ep01, client, enforce_minimum=False)
    assert len(client.calls) == 1
    assert "ip.quotes.v1" in client.calls[0]


def test_local_client_requires_env(monkeypatch):
    for key in ("IP_QUOTES_LLM_ENDPOINT", "IP_QUOTES_LLM_API_KEY", "IP_QUOTES_LLM_MODEL"):
        monkeypatch.delenv(key, raising=False)
    assert LocalModelClient.from_env() is None
    monkeypatch.setenv("IP_QUOTES_LLM_ENDPOINT", "https://llm.example.internal/v1/chat/completions")
    monkeypatch.setenv("IP_QUOTES_LLM_API_KEY", "test-key")
    monkeypatch.setenv("IP_QUOTES_LLM_MODEL", "internal-model")
    client = LocalModelClient.from_env()
    assert client is not None and client.name == "local-openai-compatible"


def test_extract_fails_when_fewer_than_five(ep01):
    from app.ip.quotes.validators import InsufficientQuotesError

    raw = json.dumps(
        {
            "version": "ip.quotes.v1",
            "episode_id": "ep01",
            "quotes": [
                {"text": "因为会员真正缺的不是工位，而是能对上话的人。", "seq": 4,
                 "speaker_role": "guest", "theme": "观点", "reason": "点破真实需求"},
            ],
        },
        ensure_ascii=False,
    )
    with pytest.raises(InsufficientQuotesError):
        extract(ep01, StubModelClient({"ep01": raw}))
