"""统一脱敏入口（gate）。

本单不实现脱敏算法本身（由上游脱敏工单提供），只做两件事：
1. 约束提示词调用必须经过本入口，拒绝未标记脱敏版本的转写稿；
2. 兜底检查：转写稿里若仍出现原始手机号/邮箱等裸数据，直接拒绝，避免把裸数据送进模型。
"""
from __future__ import annotations

import re

SANITIZER_VERSION = "ip.sanitize.v1"

RAW_PII_PATTERNS = (
    re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"),
    re.compile(r"[\w.+-]+@[\w-]+\.[A-Za-z]{2,}"),
    re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)"),
)

PLACEHOLDER_PATTERN = re.compile(r"\[[A-Z_]+_\d+\]")


class UnsanitizedTranscriptError(ValueError):
    """转写稿未通过脱敏入口。"""


def has_raw_pii(text: str) -> bool:
    return any(p.search(text or "") for p in RAW_PII_PATTERNS)


def assert_sanitized(transcript) -> None:
    """调用模型前必须通过此检查；不通过则抛异常，绝不降级放行。"""
    version = getattr(transcript, "sanitizer_version", "")
    if version != SANITIZER_VERSION:
        raise UnsanitizedTranscriptError(
            f"转写稿缺少脱敏标记 {SANITIZER_VERSION}，当前为 {version!r}；请先经统一脱敏入口处理"
        )
    for seg in transcript.segments:
        if has_raw_pii(seg.text):
            raise UnsanitizedTranscriptError(
                f"转写稿 seq={seg.seq} 仍含疑似原始个人数据，拒绝送入模型"
            )
