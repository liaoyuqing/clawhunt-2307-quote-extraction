"""金句抽取调用层：提示词加载 + 模型解耦 + 校验 + L1 草稿。

调用顺序固定为：
    脱敏入口检查 -> 渲染提示词 -> ModelClient.complete -> 解析 JSON -> 校验层 -> L1 草稿
任何一步失败都向上抛错，不降级、不用默认值填充。
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Protocol, Sequence, runtime_checkable

from app.ip.quotes.models import QuoteCandidate, Segment, Transcript, TranscriptError
from app.ip.quotes.validators import validate_quotes
from app.ip.sanitize import assert_sanitized

PROMPT_VERSION = "ip.quotes.v1"
PROMPT_PATH = Path(__file__).resolve().parents[3] / "prompts" / "ip_quotes_v1.md"


class ModelError(RuntimeError):
    """模型调用失败或返回不可解析的内容。"""


@runtime_checkable
class ModelClient(Protocol):
    """模型客户端协议。实现者只需保证 complete(prompt) 返回字符串。"""

    name: str

    def complete(self, prompt: str) -> str:  # pragma: no cover - 协议声明
        ...


class StubModelClient:
    """测试/离线用客户端：按 episode_id 返回预置输出，不访问网络。"""

    name = "stub"

    def __init__(self, fixtures: dict[str, str] | None = None, *, default: str | None = None):
        self._fixtures = dict(fixtures or {})
        self._default = default
        self.calls: list[str] = []

    def complete(self, prompt: str) -> str:
        self.calls.append(prompt)
        episode_id = _episode_id_from_prompt(prompt)
        if episode_id in self._fixtures:
            return self._fixtures[episode_id]
        if self._default is not None:
            return self._default
        raise ModelError(f"StubModelClient 没有为 {episode_id!r} 预置输出")


class LocalModelClient:  # pragma: no cover - 需要真实端点
    """可选真实客户端占位：仅当环境变量齐全时才可用。

    硬约束：endpoint 必须指向境内自建或私有部署的推理服务，
    **不得把转写稿发送到境外服务**。因此这里不设任何默认公网地址，
    也不引入第三方 SDK，只用标准库 urllib。
    """

    name = "local-openai-compatible"

    def __init__(self, endpoint: str, api_key: str, model: str, timeout: float = 60.0):
        if not endpoint.startswith(("http://", "https://")):
            raise ValueError("endpoint 必须是 http(s) 地址")
        self._endpoint = endpoint
        self._api_key = api_key
        self._model = model
        self._timeout = timeout

    @classmethod
    def from_env(cls) -> "LocalModelClient | None":
        """三个变量缺一不可；缺失时返回 None，绝不回退到公网服务。"""
        endpoint = os.environ.get("IP_QUOTES_LLM_ENDPOINT", "").strip()
        api_key = os.environ.get("IP_QUOTES_LLM_API_KEY", "").strip()
        model = os.environ.get("IP_QUOTES_LLM_MODEL", "").strip()
        if not (endpoint and api_key and model):
            return None
        return cls(endpoint=endpoint, api_key=api_key, model=model)

    def complete(self, prompt: str) -> str:  # pragma: no cover - 需要真实端点
        import urllib.request

        body = json.dumps(
            {
                "model": self._model,
                "temperature": 0.2,
                "messages": [{"role": "user", "content": prompt}],
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            self._endpoint,
            data=body,
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + self._api_key},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self._timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        return payload["choices"][0]["message"]["content"]


class AIReviewDraft:
    """L1 草稿：只进复核队列，不对外发送。"""

    def __init__(self, episode_id: str, quotes: list, dropped: list, prompt_version: str = PROMPT_VERSION):
        self.episode_id = episode_id
        self.quotes = quotes
        self.dropped = dropped
        self.prompt_version = prompt_version
        self.stage = "L1"
        self.requires_human_review = True
        self.sendable = False

    def to_payload(self) -> dict:
        return {"version": self.prompt_version, "episode_id": self.episode_id, "quotes": self.quotes}

    def review_task(self) -> dict:
        """交给复核队列的任务体，显式标注不可直接发送。"""
        return {
            "queue": "content_review",
            "stage": "L1",
            "prompt_version": self.prompt_version,
            "episode_id": self.episode_id,
            "requires_human_review": True,
            "sendable": False,
            "candidate_count": len(self.quotes),
            "quotes": self.quotes,
            "dropped_summary": _reason_counts(self.dropped),
        }


def _reason_counts(dropped: Sequence) -> dict:
    counts: dict = {}
    for item in dropped:
        reason = getattr(item, "reason", "unknown")
        counts[reason] = counts.get(reason, 0) + 1
    return dict(sorted(counts.items()))


def load_prompt(path: Path | str | None = None) -> str:
    target = Path(path) if path else PROMPT_PATH
    text = target.read_text(encoding="utf-8")
    if not text.startswith("version: " + PROMPT_VERSION):
        raise ValueError(f"{target} 首行缺少版本号 {PROMPT_VERSION}")
    return text


def render_prompt(transcript: Transcript, template: str | None = None) -> str:
    """把转写稿渲染进提示词；只送 seq/speaker_role/timestamp/text 四个字段。"""
    tpl = template if template is not None else load_prompt()
    payload = {
        "episode_id": transcript.episode_id,
        "topic": transcript.topic,
        "segments": [
            {
                "seq": seg.seq,
                "speaker_role": seg.speaker_role,
                "timestamp": seg.timestamp,
                "text": seg.text,
            }
            for seg in transcript.segments
        ],
    }
    body = json.dumps(payload, ensure_ascii=False, indent=2)
    return tpl.rstrip() + "\n\n" + "```json\n" + body + "\n" + "```\n"


def _strip_fence(text: str) -> str:
    s = (text or "").strip()
    if s.startswith("```"):
        s = s[3:]
        if s.lstrip().startswith("json"):
            s = s.lstrip()[4:]
    if s.rstrip().endswith("```"):
        s = s.rstrip()[:-3]
    return s.strip()


def parse_model_output(raw: str) -> list:
    """解析模型输出：容忍 Markdown 代码围栏，不容忍非法 JSON。"""
    text = _strip_fence(raw)
    if not text:
        raise ModelError("模型返回空字符串")
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ModelError(f"模型输出不是合法 JSON: {exc}") from exc
    if not isinstance(payload, dict) or "quotes" not in payload:
        raise ModelError("模型输出缺少 quotes 字段")
    quotes = payload["quotes"]
    if not isinstance(quotes, list):
        raise ModelError("quotes 必须是数组")
    return [QuoteCandidate.from_mapping(item) for item in quotes if isinstance(item, dict)]


def _episode_id_from_prompt(prompt: str) -> str:
    """取提示词里最后一个 episode_id：模板正文里的占位示例在前，真实输入在后。"""
    matches = re.findall(r'"episode_id"\s*:\s*"([^"]+)"', prompt)
    return matches[-1] if matches else ""


def extract(
    transcript: Transcript,
    client: ModelClient,
    *,
    template: str | None = None,
    enforce_minimum: bool = True,
) -> "ExtractionResult":
    """单期抽取主流程：脱敏门 -> 渲染 -> 调用 -> 解析 -> 校验 -> L1 草稿。"""
    assert_sanitized(transcript)
    prompt = render_prompt(transcript, template)
    raw = client.complete(prompt)
    candidates = parse_model_output(raw)
    outcome = validate_quotes(transcript, candidates, enforce_minimum=enforce_minimum)
    draft = AIReviewDraft(transcript.episode_id, outcome.quotes, outcome.dropped)
    return ExtractionResult(
        draft=draft,
        prompt=prompt,
        raw_output=raw,
        candidates=len(candidates),
        dropped=outcome.dropped,
    )


class ExtractionResult:
    def __init__(self, draft: AIReviewDraft, prompt: str, raw_output: str, candidates: int, dropped: list):
        self.draft = draft
        self.prompt = prompt
        self.raw_output = raw_output
        self.candidates = candidates
        self.dropped = dropped


def load_transcript(path: Path | str) -> Transcript:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    segments = []
    for item in raw.get("segments", []):
        if not isinstance(item, dict):
            raise TranscriptError(f"segments 项必须是对象，实际 {type(item).__name__}")
        segments.append(Segment.from_mapping(item))
    return Transcript(
        episode_id=str(raw["episode_id"]),
        title=str(raw.get("title", "")),
        topic=str(raw.get("topic", "")),
        sanitizer_version=str(raw.get("sanitizer_version", "")),
        segments=tuple(segments),
        source_kind=str(raw.get("source_kind", "fictional_fixture")),
    )
