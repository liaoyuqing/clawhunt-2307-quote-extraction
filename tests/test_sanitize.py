"""脱敏门禁：手机号的各种写法都必须被拦下，干净文本必须放行。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.ip.quotes.models import Segment, Transcript  # noqa: E402
from app.ip.sanitize import (  # noqa: E402
    SANITIZER_VERSION,
    UnsanitizedTranscriptError,
    assert_sanitized,
    has_raw_pii,
)

PLAIN = "13800138000"
HYPHENATED = "138-0000-0000"
SPACED = "138 0000 0000"
MASKED = "138****0000"
CC_PREFIXED = "+86 138-0000-0000"


def _transcript(text: str, sanitizer_version: str = SANITIZER_VERSION) -> Transcript:
    return Transcript(
        episode_id="ep-sanitize",
        title="脱敏门禁用例",
        topic="脱敏",
        sanitizer_version=sanitizer_version,
        segments=(Segment(1, "guest", "guest", "00:00:01", 1000, text),),
    )


@pytest.mark.parametrize(
    "sample",
    [PLAIN, HYPHENATED, SPACED, MASKED, CC_PREFIXED],
    ids=["plain", "hyphen", "space", "masked", "cc"],
)
def test_phone_shapes_are_detected(sample):
    """五种写法走同一个判定，has_raw_pii 一律为真。"""
    assert has_raw_pii(f"会后可以打 {sample} 找我。") is True


def test_plain_mobile_is_rejected():
    assert has_raw_pii(f"我的号是 {PLAIN}") is True
    with pytest.raises(UnsanitizedTranscriptError):
        assert_sanitized(_transcript(f"我的号是 {PLAIN}"))


def test_hyphenated_mobile_is_rejected():
    with pytest.raises(UnsanitizedTranscriptError):
        assert_sanitized(_transcript(f"我的号是 {HYPHENATED}"))


def test_spaced_mobile_is_rejected():
    with pytest.raises(UnsanitizedTranscriptError):
        assert_sanitized(_transcript(f"我的号是 {SPACED}"))


def test_masked_mobile_is_rejected():
    with pytest.raises(UnsanitizedTranscriptError):
        assert_sanitized(_transcript(f"我的号是 {MASKED}"))


def test_country_code_prefixed_mobile_is_rejected():
    with pytest.raises(UnsanitizedTranscriptError):
        assert_sanitized(_transcript(f"我的号是 {CC_PREFIXED}"))


def test_clean_text_passes():
    transcript = _transcript("会员真正缺的不是工位，而是能对上话的人。")
    assert has_raw_pii("会员真正缺的不是工位，而是能对上话的人。") is False
    assert_sanitized(transcript) is None


def test_mask_token_is_not_treated_as_raw_phone():
    """脱敏入口的掩码标记不算裸号，交给候选校验层按 mask_token 处理。"""
    assert has_raw_pii("我的号是 [PHONE_1]") is False


def test_wrong_sanitizer_version_is_rejected():
    with pytest.raises(UnsanitizedTranscriptError):
        assert_sanitized(_transcript("正常的一句话，没有个人信息。", sanitizer_version="legacy.v0"))


def test_email_and_id_card_are_detected():
    assert has_raw_pii("邮箱是 guest@example.invalid") is True
    assert has_raw_pii("证件号 110101199001011234") is True
