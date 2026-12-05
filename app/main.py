"""FastAPI 挂载点（最小可运行）。

本单只交付「提示词 + 调用代码 + 校验层」，不需要数据库；
这里给出一个薄接口，说明后续工作台如何接入：
    客户端 -> POST /api/v1/ip/quotes/extract -> 脱敏门 -> 模型 -> 校验 -> L1 草稿
转写稿由上游脱敏工单提供，本服务只接受已标记 sanitizer_version 的输入。
"""
from __future__ import annotations

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from app.ip.quotes.extractor import PROMPT_VERSION, LocalModelClient, ModelError, StubModelClient, extract
from app.ip.quotes.models import Segment, Transcript
from app.ip.quotes.validators import InsufficientQuotesError
from app.ip.sanitize import UnsanitizedTranscriptError

app = FastAPI(title="会员空间平台 · 个人 IP 内容助手（金句抽取）", version="1.0.0")


class SegmentIn(BaseModel):
    seq: int = Field(ge=1)
    speaker_role: str
    timestamp: str = ""
    text: str


class TranscriptIn(BaseModel):
    episode_id: str
    topic: str = ""
    sanitizer_version: str
    segments: list[SegmentIn]


class ExtractionOut(BaseModel):
    version: str
    episode_id: str
    stage: str
    requires_human_review: bool
    sendable: bool
    quotes: list[dict]
    dropped_summary: dict


def build_client(offline: bool = False):
    """模型客户端装配点。

    - offline=True 时用离线桩（测试、演示）；
    - 否则读环境变量 IP_QUOTES_LLM_ENDPOINT / IP_QUOTES_LLM_API_KEY / IP_QUOTES_LLM_MODEL，
      三者缺一即 503，绝不回退到任何公网服务。
    """
    if offline:
        return StubModelClient(default='{"quotes": []}')
    client = LocalModelClient.from_env()
    if client is None:
        raise HTTPException(
            status_code=503,
            detail="未配置模型端点：需同时设置 IP_QUOTES_LLM_ENDPOINT、IP_QUOTES_LLM_API_KEY、IP_QUOTES_LLM_MODEL",
        )
    return client


@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok", "prompt_version": PROMPT_VERSION}


@app.post("/api/v1/ip/quotes/extract", response_model=ExtractionOut)
def extract_quotes(payload: TranscriptIn) -> ExtractionOut:
    transcript = Transcript(
        episode_id=payload.episode_id,
        title="",
        topic=payload.topic,
        sanitizer_version=payload.sanitizer_version,
        segments=tuple(
            Segment(
                seq=seg.seq,
                speaker_role=seg.speaker_role,
                speaker_label=seg.speaker_role,
                timestamp=seg.timestamp,
                start_ms=0,
                text=seg.text,
            )
            for seg in payload.segments
        ),
    )
    try:
        result = extract(transcript, build_client())
    except UnsanitizedTranscriptError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except InsufficientQuotesError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ModelError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    task = result.draft.review_task()
    return ExtractionOut(
        version=task["prompt_version"],
        episode_id=task["episode_id"],
        stage=task["stage"],
        requires_human_review=task["requires_human_review"],
        sendable=task["sendable"],
        quotes=task["quotes"],
        dropped_summary=task["dropped_summary"],
    )
