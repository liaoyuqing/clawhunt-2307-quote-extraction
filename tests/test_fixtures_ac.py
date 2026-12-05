"""AC1/AC2/AC3 的端到端检查：真跑 5 期，用 jsonschema 真校验结果。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from app.ip.quotes.extractor import StubModelClient, extract, load_transcript
from app.ip.quotes.fillers import canonical
from app.ip.quotes.validators import MAX_QUOTES, MIN_QUOTES, MASK_TOKEN_PATTERN

EPISODES = ["ep01", "ep02", "ep03", "ep04", "ep05"]
PROJECT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def run_all():
    fixtures = {
        ep: (PROJECT / "data" / "model_outputs" / f"{ep}.json").read_text(encoding="utf-8")
        for ep in EPISODES
    }
    client = StubModelClient(fixtures)
    out = {}
    for ep in EPISODES:
        transcript = load_transcript(PROJECT / "data" / "transcripts" / f"{ep}.json")
        out[ep] = (transcript, extract(transcript, client))
    return out


@pytest.mark.parametrize("episode", EPISODES)
def test_each_episode_returns_5_to_10_schema_valid(episode, run_all, schema):
    """AC1：每期 5–10 条，且整体通过 JSON Schema 校验。"""
    _, result = run_all[episode]
    payload = result.draft.to_payload()
    assert payload["version"] == "ip.quotes.v1"
    assert MIN_QUOTES <= len(payload["quotes"]) <= MAX_QUOTES
    errors = sorted(Draft202012Validator(schema).iter_errors(payload), key=lambda e: list(e.path))
    assert errors == [], [e.message for e in errors]


@pytest.mark.parametrize("episode", EPISODES)
def test_no_mask_token_quote(episode, run_all):
    """AC2：含 [PHONE_1] 等掩码标记的句子没有入选。"""
    _, result = run_all[episode]
    assert [q for q in result.draft.quotes if MASK_TOKEN_PATTERN.search(q["text"])] == []


@pytest.mark.parametrize("episode", EPISODES)
def test_no_audience_quote(episode, run_all):
    """AC3：speaker_role 为 audience 的句子没有入选（字段与原文双重检查）。"""
    transcript, result = run_all[episode]
    by_seq = {seg.seq: seg for seg in transcript.segments}
    hits = [
        q for q in result.draft.quotes
        if q["speaker_role"] == "audience" or by_seq[q["seq"]].speaker_role == "audience"
    ]
    assert hits == []


@pytest.mark.parametrize("episode", EPISODES)
def test_every_quote_is_verbatim_from_single_segment(episode, run_all):
    transcript, result = run_all[episode]
    by_seq = {seg.seq: seg for seg in transcript.segments}
    for q in result.draft.quotes:
        assert canonical(q["text"]) in canonical(by_seq[q["seq"]].text), q


@pytest.mark.parametrize("episode", EPISODES)
def test_fixtures_contain_trap_sentences(episode):
    """样例数据必须真的含陷阱句，否则 AC2/AC3 的通过没有说服力。"""
    raw = json.loads((PROJECT / "data" / "transcripts" / f"{episode}.json").read_text(encoding="utf-8"))
    texts = [seg["text"] for seg in raw["segments"]]
    assert any(MASK_TOKEN_PATTERN.search(t) for t in texts)
    assert any(seg["speaker_role"] == "audience" for seg in raw["segments"])
    assert len(raw["segments"]) >= 20
    assert raw["source_kind"] == "fictional_fixture"


def test_drop_ledger_reports_reasons(run_all):
    """丢弃项必须带原因码，供验收与调参。"""
    _, result = run_all["ep01"]
    reasons = {d.reason for d in result.dropped}
    assert {"mask_token", "speaker_role_not_allowed", "cross_segment", "rewrite"} <= reasons
