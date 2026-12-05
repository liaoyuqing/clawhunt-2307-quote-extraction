"""口语填充词处理。

只服务「逐字引用」校验：把候选文本与原文都做同一种归一化，
再比较是否为子串。归一化不改动交付文本的语义，也不做同义替换。
"""
from __future__ import annotations

import re

# 单字语气词：出现在任何位置都可以删除（它们不承载语义）。
INTERJECTIONS = ("嗯", "呃", "额", "哦", "唉", "啊")

# 只允许出现在句首的填充词。
LEAD_FILLERS = (
    "嗯", "呃", "额", "哦", "唉", "啊",
    "那个", "就是说", "然后呢", "这么说吧", "你懂我意思吧", "对",
)

# 只允许出现在句尾的填充词。
TAIL_FILLERS = ("对吧", "你知道吧", "你懂吧", "是吧", "好不好")

_SEPARATORS = "，,、 ；;"


def strip_fillers(text: str) -> str:
    """去掉句首/句尾填充词与单字语气词，返回交付文本。

    不做同义替换、不补字、不调序，因此结果仍是原文的子串（若原文本身合规）。
    """
    s = (text or "").strip()
    changed = True
    while changed:
        changed = False
        for token in LEAD_FILLERS:
            if s.startswith(token):
                s = s[len(token):].lstrip(_SEPARATORS + " ")
                changed = True
        for token in TAIL_FILLERS:
            if s.endswith(token):
                s = s[: -len(token)].rstrip(_SEPARATORS + " ")
                changed = True
    for ch in INTERJECTIONS:
        s = s.replace(ch, "")
    return s.strip().lstrip(_SEPARATORS).strip()


def canonical(text: str) -> str:
    """比较用的规范形：去填充词 + 去所有空白。"""
    return re.sub(r"\s+", "", strip_fillers(text))


def visible_length(text: str) -> int:
    """交付文本的可见字符数（不含空白），用于 12–40 字长度约束。"""
    return len(re.sub(r"\s+", "", text or ""))
