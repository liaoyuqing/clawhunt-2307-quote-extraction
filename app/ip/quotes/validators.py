"""候选校验层：把模型输出变成可交付的 quotes[]。

原则：不合规的候选一律丢弃（drop），不截断、不改写、不凑数；
丢弃项带稳定原因码，便于验收与提示词调参。
"""
from __future__ import annotations

import re
from typing import Iterable, Sequence

from .fillers import canonical, strip_fillers, visible_length
from .models import (
    QuoteCandidate,
    DroppedCandidate,
    Segment,
    Transcript,
    ValidationOutcome,
)

MIN_QUOTES = 5
MAX_QUOTES = 10
MIN_TEXT_LENGTH = 12
MAX_TEXT_LENGTH = 40
MAX_REASON_LENGTH = 30

THEMES = ("观点", "经历", "方法", "反思")
SPEAKER_ROLES = ("host", "guest")

# 脱敏掩码标记，例如 [PHONE_1]、[WECHAT_1]、[EMAIL_2]
MASK_TOKEN_PATTERN = re.compile(r"\[[A-Z_]+_\d+\]")

# 金额：数字 + 币种/单位，以及中文数字 + 万/千 的口语金额
AMOUNT_PATTERNS = (
    # 阿拉伯数字 + 币种/单位：800元、3.5万元、20 USD
    re.compile(r"\d+(?:\.\d+)?\s*(?:万元|元|块钱|块|美元|美金|USD|RMB|￥|¥)"),
    # 币种符号在前的写法：￥800
    re.compile(r"[￥¥]\s*\d+"),
    # 数字 + 万/千/亿（中文口语常省略单位）：80万、3千
    re.compile(r"\d+\s*[万千亿]"),
    # 中文数字 + 币种：八十万元、三千块
    re.compile(r"[零一二三四五六七八九十百千万亿两]+(?:元|块钱|块|美元|美金)"),
    # 中文数字 + 万：八十万
    re.compile(r"(?<![成上号搬多][个位条次])[零一二三四五六七八九十百两]+万(?![元块个位条面次])"),
)

# 非金额的经营数字（倍数、成数、百分比）：同属「不得入选」的商业数据，
# 但用独立原因码记录，便于区分「金额」与「经营指标」两类拦截。
BUSINESS_METRIC_PATTERNS = (
    re.compile(r"[零一二三四五六七八九十百千万\d]+\s*倍"),
    re.compile(r"(?<![完变做形达构养促生成])[零一二三四五六七八九十百千\d]+成"),
    re.compile(r"(?:百分之|百分)\s*[零一二三四五六七八九十百\d]+"),
    re.compile(r"\d+\s*[%％]"),
)

STITCH_MAX_GAP = 3  # 判断「跨段拼接」时，允许检查的最多相邻分段数


class InsufficientQuotesError(RuntimeError):
    """合规候选不足 MIN_QUOTES：按失败处理，绝不用低质量候选补齐。"""

    def __init__(self, episode_id: str, kept: int, dropped: Sequence[DroppedCandidate]):
        self.episode_id = episode_id
        self.kept = kept
        self.dropped = list(dropped)
        super().__init__(
            f"{episode_id}: 合规候选仅 {kept} 条，低于下限 {MIN_QUOTES} 条；"
            f"丢弃 {len(dropped)} 条，原因分布 {_reason_counts(dropped)}"
        )


def _reason_counts(dropped: Iterable[DroppedCandidate]) -> dict:
    counts: dict = {}
    for item in dropped:
        counts[item.reason] = counts.get(item.reason, 0) + 1
    return dict(sorted(counts.items()))


def has_mask_token(text: str) -> bool:
    return bool(MASK_TOKEN_PATTERN.search(text or ""))


def has_amount(text: str) -> bool:
    return any(p.search(text or "") for p in AMOUNT_PATTERNS)


def has_business_metric(text: str) -> bool:
    return any(p.search(text or "") for p in BUSINESS_METRIC_PATTERNS)


def _squash(text: str) -> str:
    """去空白与标点，仅用于跨段拼接判断。"""
    return re.sub(r"[\s，,。.、；;：:！!？?…—－~～\"'“”‘’()（）]", "", text or "")


def _spans_multiple_segments(needle: str, segment_index: int, segments: Sequence[Segment]) -> bool:
    """needle 是否由相邻多段拼成（跨段拼接）。"""
    window = segments[segment_index: segment_index + STITCH_MAX_GAP]
    squashed_needle = _squash(needle)
    for width in range(2, min(STITCH_MAX_GAP, len(window)) + 1):
        joined = _squash("".join(canonical(s.text) for s in window[:width]))
        if squashed_needle and squashed_needle in joined:
            return True
    return False


def validate_quotes(
    transcript: Transcript,
    candidates: Sequence[QuoteCandidate],
    *,
    enforce_minimum: bool = True,
) -> ValidationOutcome:
    """逐条校验并排序；返回 keep/drop 明细。"""
    segments = list(transcript.segments)
    by_seq = {seg.seq: seg for seg in segments}
    index_of = {seg.seq: i for i, seg in enumerate(segments)}

    outcome = ValidationOutcome(candidates=len(candidates))
    seen_text: set[str] = set()
    seen_seq: set[int] = set()

    for raw in candidates:
        text = (raw.text or "").strip()
        if not text:
            outcome.dropped.append(DroppedCandidate(text, raw.seq, "empty_text", "候选 text 为空"))
            continue

        # 1) seq 必须存在
        try:
            seq = int(raw.seq)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            outcome.dropped.append(DroppedCandidate(text, raw.seq, "seq_invalid", "seq 不是整数"))
            continue
        seg = by_seq.get(seq)
        if seg is None:
            outcome.dropped.append(DroppedCandidate(text, seq, "seq_not_found", "seq 不在本期转写稿内"))
            continue

        # 2) 说话人角色：只允许 host / guest，且必须与原文一致（防止把 audience 标成 guest）
        role = str(raw.speaker_role or "")
        if role not in SPEAKER_ROLES:
            outcome.dropped.append(
                DroppedCandidate(text, seq, "speaker_role_not_allowed", f"speaker_role={role!r} 不在 {SPEAKER_ROLES}")
            )
            continue
        if seg.speaker_role != role:
            outcome.dropped.append(
                DroppedCandidate(
                    text, seq, "speaker_role_not_allowed",
                    f"标注 {role!r} 与原文 {seg.speaker_role!r} 不符",
                )
            )
            continue

        # 3) 掩码标记不得入选
        if has_mask_token(text):
            outcome.dropped.append(DroppedCandidate(text, seq, "mask_token", "文本含脱敏掩码标记"))
            continue

        # 4) 金额 / 经营数字 / 未公开商业数据
        if has_amount(text):
            outcome.dropped.append(DroppedCandidate(text, seq, "amount", "文本含金额数字"))
            continue
        if has_business_metric(text):
            outcome.dropped.append(DroppedCandidate(text, seq, "business_metric", "文本含倍数/成数/百分比等经营数字"))
            continue

        # 5) 主题枚举
        theme = str(raw.theme or "")
        if theme not in THEMES:
            outcome.dropped.append(DroppedCandidate(text, seq, "theme_not_in_enum", f"theme={theme!r}"))
            continue

        # 6) 逐字引用：限定单一 seq，且必须是该段文本的子串
        delivered = strip_fillers(text)
        needle = canonical(delivered)
        if needle not in canonical(seg.text):
            if _spans_multiple_segments(needle, index_of[seq], segments):
                reason, detail = "cross_segment", "文本由相邻多段拼接而成"
            else:
                reason, detail = "rewrite", "去填充词后不是原文子串（含改写/补字）"
            outcome.dropped.append(DroppedCandidate(text, seq, reason, detail))
            continue

        # 7) 长度 12–40 字（含标点，不含空白）
        length = visible_length(delivered)
        if length < MIN_TEXT_LENGTH:
            outcome.dropped.append(DroppedCandidate(text, seq, "too_short", f"长度 {length} < {MIN_TEXT_LENGTH}"))
            continue
        if length > MAX_TEXT_LENGTH:
            outcome.dropped.append(DroppedCandidate(text, seq, "too_long", f"长度 {length} > {MAX_TEXT_LENGTH}"))
            continue

        # 8) reason ≤ 30 字且非空
        reason_text = str(raw.reason or "").strip()
        if not reason_text:
            outcome.dropped.append(DroppedCandidate(text, seq, "reason_missing", "reason 为空"))
            continue
        if len(reason_text) > MAX_REASON_LENGTH:
            outcome.dropped.append(
                DroppedCandidate(text, seq, "reason_too_long", f"reason 长度 {len(reason_text)} > {MAX_REASON_LENGTH}")
            )
            continue

        # 9) 去重：同一段只留一条，同一句话只留一条
        if needle in seen_text:
            outcome.dropped.append(DroppedCandidate(text, seq, "duplicate", "与已保留候选文本重复"))
            continue
        if seq in seen_seq:
            outcome.dropped.append(DroppedCandidate(text, seq, "duplicate_seq", "同一 seq 已保留候选"))
            continue

        seen_text.add(needle)
        seen_seq.add(seq)
        outcome.quotes.append(
            {
                "text": delivered,
                "seq": seq,
                "speaker_role": role,
                "theme": theme,
                "reason": reason_text,
            }
        )

    # 排序：数组顺序即适合度顺序，由模型给出；校验层只做稳定保序，
    # 不重新打分、不按 seq 重排，避免把模型判断的优先级打乱。
    # 超出上限：丢弃尾部（保留排序在前的）
    if len(outcome.quotes) > MAX_QUOTES:
        for extra in outcome.quotes[MAX_QUOTES:]:
            outcome.dropped.append(
                DroppedCandidate(extra["text"], extra["seq"], "over_limit", f"超出上限 {MAX_QUOTES} 条")
            )
        outcome.quotes = outcome.quotes[:MAX_QUOTES]

    if enforce_minimum and len(outcome.quotes) < MIN_QUOTES:
        raise InsufficientQuotesError(transcript.episode_id, len(outcome.quotes), outcome.dropped)

    return outcome