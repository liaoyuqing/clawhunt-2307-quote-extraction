"""个人 IP 内容助手的金句抽取子模块。"""

from app.ip.quotes.extractor import PROMPT_VERSION, extract, load_prompt
from app.ip.quotes.validators import InsufficientQuotesError, validate_quotes

__all__ = ["PROMPT_VERSION", "extract", "load_prompt", "validate_quotes", "InsufficientQuotesError"]
