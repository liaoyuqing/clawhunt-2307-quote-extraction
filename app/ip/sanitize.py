"""统一脱敏入口（gate）。

本单不实现脱敏算法本身（由上游脱敏工单提供），只做两件事：
1. 约束提示词调用必须经过本入口，拒绝未标记脱敏版本的转写稿；
2. 兜底检查：转写稿里若仍出现原始手机号/邮箱等裸数据，直接拒绝，避免把裸数据送进模型。

手机号判定不依赖单一字面形态：先把分隔符与掩码字符剥掉再判断，
因此 13800000000、138-0000-0000、138 0000 0000、138****0000、+86 138-0000-0000
这些写法都会被同一条规则拦下。拦不住就拒绝调用，绝不降级放行。
"""
from __future__ import annotations

import re

SANITIZER_VERSION = "ip.sanitize.v1"

# 手机号：先剥掉分隔符与 +86 前缀，再分别用裸号、掩码两条正则判定（见 _has_phone）。
_PHONE_SEPARATORS = re.compile(r"[\s\-－—()（）]")
_PHONE_DIGITS = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
_PHONE_MASKED = re.compile(r"(?<!\d)1[3-9]\d[\d*＊]{4}\d{4}(?!\d)")
_PHONE_CC_PREFIX = re.compile(r"(?<!\d)(?:\+?86)(?=1[3-9])")

# 其余裸数据：邮箱、身份证。
RAW_PII_PATTERNS = (
    re.compile(r"[\w.+-]+@[\w-]+\.[A-Za-z]{2,}"),
    re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)"),
)

MASK_TOKEN_PATTERN = re.compile(r"\[[A-Z_]+_\d+\]")


class UnsanitizedTranscriptError(ValueError):
    """转写稿未通过脱敏入口。"""


def _has_phone(text: str) -> bool:
    """带分隔符、掩码或 +86 前缀的手机号也判为裸号。"""
    compact = _PHONE_SEPARATORS.sub("", text or "")
    compact = _PHONE_CC_PREFIX.sub("", compact)
    return bool(_PHONE_DIGITS.search(compact) or _PHONE_MASKED.search(compact))


def has_raw_pii(text: str) -> bool:
    return any(p.search(text or "") for p in RAW_PII_PATTERNS) or _has_phone(text)


def assert_sanitized(transcript) -> None:
    """调用模型前必须通过此检查；不通过则抛异常，绝不降级放行。

    判定顺序：脱敏版本标记 -> 裸手机号（含分隔符/掩码/+86）-> 邮箱 -> 身份证。
    任何一步命中即抛 UnsanitizedTranscriptError，调用链不再继续。
    """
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
