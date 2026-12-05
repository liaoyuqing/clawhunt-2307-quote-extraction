"""测试夹具：构造最小可用的虚构转写稿与提示词模板。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.ip.quotes.extractor import load_transcript  # noqa: E402
from app.ip.quotes.models import Segment, Transcript  # noqa: E402


def make_transcript(segments, episode_id="ep-test", sanitizer_version="ip.sanitize.v1"):
    return Transcript(
        episode_id=episode_id,
        title="测试期",
        topic="测试话题",
        sanitizer_version=sanitizer_version,
        segments=tuple(
            Segment(
                seq=seq,
                speaker_role=role,
                speaker_label=role,
                timestamp=f"00:00:{seq:02d}",
                start_ms=seq * 1000,
                text=text,
            )
            for seq, role, text in segments
        ),
    )


@pytest.fixture
def transcript():
    """10 段，覆盖 host / guest / audience、掩码标记、金额、可引用句。"""
    return make_transcript(
        [
            (1, "host", "欢迎回到节目，今天聊一个正在发生的变化。"),
            (2, "guest", "我们原来把自己定义成场地运营方，只收租金。"),
            (3, "guest", "嗯，会员真正缺的不是工位，而是能对上话的人。"),
            (4, "guest", "所以转型的核心不是加服务，而是把连接做成日常动作。"),
            (5, "audience", "我交了三年会费，从来没人主动给我介绍过客户。"),
            (6, "guest", "会后可以打我电话，号码是 [PHONE_1]。"),
            (7, "guest", "去年这块投了大概八十万元，摊到每个会员身上不多。"),
            (8, "guest", "记录本身就是一种承诺，写下来的人三个月后差得很远。"),
            (9, "guest", "满意是结果，需求是入口，问错问题就只能拿到客气话。"),
            (10, "host", "好，这期就到这里，我们下期再见。"),
            (11, "guest", "如果工具让人多想一步，人就会放弃，这个规律我们试过很多次，后来干脆把字段砍到八个以内。"),
        ]
    )


@pytest.fixture
def real_transcript_path():
    return ROOT / "data" / "transcripts" / "ep01.json"


@pytest.fixture
def ep01(real_transcript_path):
    return load_transcript(real_transcript_path)


@pytest.fixture
def prompt_text():
    return (ROOT / "prompts" / "ip_quotes_v1.md").read_text(encoding="utf-8")


@pytest.fixture
def schema():
    import json

    return json.loads((ROOT / "schema" / "quotes.schema.json").read_text(encoding="utf-8"))
