"""金句抽取的数据模型（纯标准库，便于单测与离线运行）。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Mapping, Sequence

ROLE_HOST = "host"
ROLE_GUEST = "guest"
ROLE_AUDIENCE = "audience"
TRANSCRIPT_ROLES = (ROLE_HOST, ROLE_GUEST, ROLE_AUDIENCE)


class TranscriptError(ValueError):
    """转写稿结构不符合约定。"""


@dataclass(frozen=True)
class Segment:
    seq: int
    speaker_role: str
    speaker_label: str
    timestamp: str
    start_ms: int
    text: str

    @classmethod
    def from_mapping(cls, raw: Mapping[str, object]) -> "Segment":
        try:
            seq = int(raw["seq"])  # type: ignore[arg-type]
            role = str(raw["speaker_role"])
            text = str(raw["text"])
        except KeyError as exc:  # pragma: no cover - 防御性分支
            raise TranscriptError(f"segment 缺少字段: {exc}") from exc
        return cls(
            seq=seq,
            speaker_role=role,
            speaker_label=str(raw.get("speaker_label", role)),
            timestamp=str(raw.get("timestamp", "")),
            start_ms=int(raw.get("start_ms", 0)),  # type: ignore[arg-type]
            text=text,
        )


@dataclass(frozen=True)
class Transcript:
    episode_id: str
    title: str
    topic: str
    sanitizer_version: str
    segments: Sequence[Segment]
    source_kind: str = "fictional_fixture"

    def by_seq(self) -> dict[int, Segment]:
        return {seg.seq: seg for seg in self.segments}

    @property
    def segment_count(self) -> int:
        return len(self.segments)


@dataclass
class QuoteCandidate:
    """模型返回的原始候选，字段可能缺失或非法，故全部为宽松类型。"""

    text: str = ""
    seq: object = None
    speaker_role: object = None
    theme: object = None
    reason: object = ""

    @classmethod
    def from_mapping(cls, raw: Mapping[str, object]) -> "QuoteCandidate":
        return cls(
            text=str(raw.get("text", "") or ""),
            seq=raw.get("seq"),
            speaker_role=raw.get("speaker_role"),
            theme=raw.get("theme"),
            reason=raw.get("reason", ""),
        )


@dataclass
class DroppedCandidate:
    text: str
    seq: object
    reason: str
    detail: str = ""

    def as_dict(self) -> dict:
        return {"text": self.text, "seq": self.seq, "reason": self.reason, "detail": self.detail}


@dataclass
class ValidationOutcome:
    quotes: list = field(default_factory=list)
    dropped: list = field(default_factory=list)
    candidates: int = 0

    def drop_reason_counts(self) -> dict:
        counts: dict = {}
        for item in self.dropped:
            counts[item.reason] = counts.get(item.reason, 0) + 1
        return dict(sorted(counts.items()))
