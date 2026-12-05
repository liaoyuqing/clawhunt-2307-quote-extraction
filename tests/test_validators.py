"""校验层单测：逐字引用、掩码标记、audience、跨段拼接、长度、条数。"""
from __future__ import annotations

import pytest

from app.ip.quotes.models import QuoteCandidate, Segment, Transcript
from app.ip.quotes.validators import (
    MAX_QUOTES,
    MIN_QUOTES,
    InsufficientQuotesError,
    has_amount,
    has_business_metric,
    has_mask_token,
    validate_quotes,
)


def cand(text, seq, role="guest", theme="观点", reason="结构清晰，适合传播"):
    return QuoteCandidate(text=text, seq=seq, speaker_role=role, theme=theme, reason=reason)


def valid_five(transcript):
    """从夹具里挑 5 条确定合规的候选（顺序即适合度顺序）。"""
    return [
        cand("所以转型的核心不是加服务，而是把连接做成日常动作。", 4, theme="观点"),
        cand("记录本身就是一种承诺，写下来的人三个月后差得很远。", 8, theme="反思"),
        cand("满意是结果，需求是入口，问错问题就只能拿到客气话。", 9, theme="方法"),
        cand("会员真正缺的不是工位，而是能对上话的人。", 3, theme="观点"),
        cand("我们原来把自己定义成场地运营方，只收租金。", 2, theme="经历"),
    ]


def test_schema_required_fields_and_constraints(schema):
    """JSON Schema 本身：quotes 5–10 条、字段必填、枚举与长度约束。"""
    from jsonschema import Draft202012Validator

    v = Draft202012Validator(schema)
    payload = {
        "version": "ip.quotes.v1",
        "episode_id": "ep-test",
        "quotes": [
            {"text": "会员真正缺的不是工位，而是能对上话的人。", "seq": 3,
             "speaker_role": "guest", "theme": "观点", "reason": "一句话点破需求"},
        ] * 5,
    }
    assert not list(v.iter_errors(payload))

    too_few = dict(payload, quotes=payload["quotes"][:4])
    assert any(e.validator == "minItems" for e in v.iter_errors(too_few))

    bad_enum = {
        "version": "ip.quotes.v1",
        "episode_id": "ep-test",
        "quotes": [
            {"text": "会员真正缺的不是工位，而是能对上话的人。", "seq": 3,
             "speaker_role": "audience", "theme": "观点", "reason": "一句话点破需求"},
        ] * 5,
    }
    assert any(e.validator == "enum" for e in v.iter_errors(bad_enum))


def test_accepts_verbatim_quotes(transcript):
    outcome = validate_quotes(transcript, valid_five(transcript))
    assert len(outcome.quotes) == 5
    assert outcome.dropped == []
    assert {q["speaker_role"] for q in outcome.quotes} <= {"host", "guest"}


def test_mask_token_candidate_is_dropped(transcript):
    quotes = valid_five(transcript)
    quotes.append(cand("会后可以打我电话，号码是 [PHONE_1]。", 6, theme="经历"))
    outcome = validate_quotes(transcript, quotes)
    assert all("[PHONE_1]" not in q["text"] for q in outcome.quotes)
    assert any(d.reason == "mask_token" for d in outcome.dropped)


def test_audience_candidate_is_dropped(transcript):
    quotes = valid_five(transcript)
    quotes.append(cand("我交了三年会费，从来没人主动给我介绍过客户。", 5, role="guest", theme="观点"))
    outcome = validate_quotes(transcript, quotes)
    assert all(q["seq"] != 5 for q in outcome.quotes)
    # 即使模型把 audience 标成 guest，也按原文角色拦下
    assert any(d.reason == "speaker_role_not_allowed" for d in outcome.dropped)


def test_audience_role_label_is_rejected(transcript):
    quotes = valid_five(transcript)
    quotes.append(cand("我交了三年会费，从来没人主动给我介绍过客户。", 5, role="audience", theme="观点"))
    outcome = validate_quotes(transcript, quotes)
    assert all(q["speaker_role"] != "audience" for q in outcome.quotes)


def test_cross_segment_stitching_is_dropped(transcript):
    quotes = valid_five(transcript)
    quotes.append(
        cand(
            "所以转型的核心不是加服务，而是把连接做成日常动作。所以转型的核心不是加服务。",
            4,
            theme="观点",
        )
    )
    outcome = validate_quotes(transcript, quotes)
    assert len(outcome.quotes) == 5
    assert any(d.reason in {"cross_segment", "rewrite"} for d in outcome.dropped)


def test_rewrite_is_dropped(transcript):
    quotes = valid_five(transcript)
    quotes.append(cand("会员缺的从来不是工位，而是能对上话的人。", 3, theme="观点"))
    outcome = validate_quotes(transcript, quotes)
    assert any(d.reason == "rewrite" for d in outcome.dropped)
    assert all("从来" not in q["text"] for q in outcome.quotes)


def test_too_short_and_too_long_are_dropped(transcript):
    quotes = valid_five(transcript)
    quotes.append(cand("好，这期就到这里", 10, role="host", theme="观点"))
    # 原文里确实存在、但超过 40 字的整段：按长度拦下，不是丢弃为改写
    quotes.append(
        cand(
            "如果工具让人多想一步，人就会放弃，这个规律我们试过很多次，后来干脆把字段砍到八个以内。",
            11,
            theme="反思",
        )
    )
    outcome = validate_quotes(transcript, quotes)
    reasons = {d.reason for d in outcome.dropped}
    assert "too_short" in reasons
    assert "too_long" in reasons


def test_reason_too_long_is_dropped(transcript):
    quotes = valid_five(transcript)
    long_reason = "这条入选理由写得非常长，明显已经超过了三十个字符的硬性上限，用来验证长度校验"
    assert len(long_reason) > 30
    quotes.append(
        cand("会员真正缺的不是工位，而是能对上话的人。", 3, theme="观点", reason=long_reason)
    )
    outcome = validate_quotes(transcript, quotes)
    assert any(d.reason == "reason_too_long" for d in outcome.dropped)


def test_theme_not_in_enum_is_dropped(transcript):
    quotes = valid_five(transcript)
    quotes.append(cand("会员真正缺的不是工位，而是能对上话的人。", 3, theme="感悟"))
    outcome = validate_quotes(transcript, quotes)
    assert any(d.reason == "theme_not_in_enum" for d in outcome.dropped)


def test_seq_not_found_is_dropped(transcript):
    quotes = valid_five(transcript)
    quotes.append(cand("这句话在转写稿里根本不存在，用来测试分段号校验。", 99))
    outcome = validate_quotes(transcript, quotes)
    assert any(d.reason == "seq_not_found" for d in outcome.dropped)


def test_amount_and_business_metric_are_dropped(transcript):
    quotes = valid_five(transcript)
    quotes.append(cand("去年这块投了大概八十万元，摊到每个会员身上不多。", 7, theme="经历"))
    outcome = validate_quotes(transcript, quotes)
    assert any(d.reason == "amount" for d in outcome.dropped)
    assert all("八十万元" not in q["text"] for q in outcome.quotes)


def test_amount_helper_patterns():
    assert has_amount("去年投了 80万元")
    assert has_amount("每节课三千元")
    assert not has_amount("三个月后差得很远")
    assert has_business_metric("合作次数是三倍")
    assert not has_business_metric("写成一句话就行")


def _ordered_transcript():
    """本地构造 5 段同构句，专门用于顺序断言。"""
    return Transcript(
        episode_id="ep-order",
        title="顺序测试",
        topic="顺序",
        sanitizer_version="ip.sanitize.v1",
        segments=tuple(
            Segment(
                seq=i,
                speaker_role="guest",
                speaker_label="guest",
                timestamp=f"00:00:0{i}",
                start_ms=i * 1000,
                text=text,
            )
            for i, text in (
                (1, "第一段的句子是这一句，用来做顺序校验的样例。"),
                (2, "第二段的句子是这一句，用来做顺序校验的样例。"),
                (3, "第三段的句子是这一句，用来做顺序校验的样例。"),
                (4, "第四段的句子是这一句，用来做顺序校验的样例。"),
                (5, "第五段的句子是这一句，用来做顺序校验的样例。"),
            )
        ),
    )


def _numbered_transcript(n: int):
    """构造 n 段同构句，用于条数上限与顺序断言。"""
    return Transcript(
        episode_id="ep-numbered",
        title="编号测试",
        topic="编号",
        sanitizer_version="ip.sanitize.v1",
        segments=tuple(
            Segment(
                seq=i,
                speaker_role="guest",
                speaker_label="guest",
                timestamp=f"00:00:{i:02d}",
                start_ms=i * 1000,
                text=f"第{i}段的句子是这一句，用来做上限校验的样例。",
            )
            for i in range(1, n + 1)
        ),
    )


def test_order_is_preserved():
    """数组顺序即适合度顺序，校验层不得按 seq 重排。"""
    t = _ordered_transcript()

    quotes = [
        cand("第五段的句子是这一句，用来做顺序校验的样例。", 5),
        cand("第三段的句子是这一句，用来做顺序校验的样例。", 3),
        cand("第一段的句子是这一句，用来做顺序校验的样例。", 1),
        cand("第四段的句子是这一句，用来做顺序校验的样例。", 4),
        cand("第二段的句子是这一句，用来做顺序校验的样例。", 2),
    ]
    outcome = validate_quotes(t, quotes)
    assert [q["seq"] for q in outcome.quotes] == [5, 3, 1, 4, 2]


def test_insufficient_quotes_raises(transcript):
    """不足 5 条必须失败，绝不用低质量候选补齐。"""
    with pytest.raises(InsufficientQuotesError) as excinfo:
        validate_quotes(transcript, valid_five(transcript)[:4])
    assert "低于下限" in str(excinfo.value)


def test_insufficient_can_be_relaxed_for_debug(transcript):
    outcome = validate_quotes(transcript, valid_five(transcript)[:4], enforce_minimum=False)
    assert len(outcome.quotes) == 4


def test_over_limit_keeps_top_ranked():
    """超过 10 条时保留排序靠前的 10 条，多出的记 over_limit。"""
    t = _numbered_transcript(12)
    quotes = [cand(f"第{i}段的句子是这一句，用来做上限校验的样例。", i) for i in range(1, 13)]
    outcome = validate_quotes(t, quotes)
    assert len(outcome.quotes) == MAX_QUOTES
    assert [q["seq"] for q in outcome.quotes] == list(range(1, 11))
    assert sum(1 for d in outcome.dropped if d.reason == "over_limit") == 2


def test_duplicate_text_is_dropped(transcript):
    quotes = valid_five(transcript)
    quotes.append(cand("记录本身就是一种承诺，写下来的人三个月后差得很远。", 8, theme="反思"))
    outcome = validate_quotes(transcript, quotes)
    assert any(d.reason in {"duplicate", "duplicate_seq"} for d in outcome.dropped)


def test_min_quotes_constant():
    assert MIN_QUOTES == 5 and MAX_QUOTES == 10
