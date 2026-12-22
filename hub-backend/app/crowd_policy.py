"""众审只看投稿人同意展示的低风险文本。不能确认的内容一律留给管理员。"""
from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from typing import Any

from app.config import Settings


# 不尝试剪掉疑似敏感内容后继续投票，避免审史员看到的内容与最终发布版本不一致。
_CONTACT = re.compile(
    r"[@<>]|(?:https?|ftp):|www\.|[a-z0-9][.。](?:[a-z]{2,}|中国|公司|网络)"
    r"|(?:qq号?|微信|加群|群号|手机号|电话|住址|身份证|银行卡|真实姓名|收件人|家庭地址|密码|验证码)"
    r"|(?:vx|wx|wechat|weixin|tel)(?:[:：=]|[a-z][a-z0-9]{5,})|(?:[0-9零〇一二三四五六七八九幺]{5,})"
    r"|(?:裸照|开盒|人肉搜索|色情|血腥|自杀|约炮|未成年|强奸)",
    re.IGNORECASE,
)
_ANONYMOUS = {"submitter_name": "匿名网友", "origin_label": "Web 投稿"}


def _needs_staff(parts: list[str]) -> bool:
    text = unicodedata.normalize("NFKC", "".join(parts))
    if any(unicodedata.category(ch) in ("Cc", "Cf", "Cs") and ch not in "\t\n\r" for ch in text):
        return True
    compact = re.sub(r"[\s_\-()+·]+", "", text)
    # 检测跨标题、标签、文本块拆开的数字，以及散布分隔符的联系方式。
    return bool(_CONTACT.search(compact) or sum(c.isdecimal() for c in compact) >= 5)


def preview(row: sqlite3.Row, settings: Settings) -> dict[str, Any] | None:
    """返回公开投票允许展示的字段。调用方额外验证同意记录、派单凭证和轮次。"""
    if not settings.capability_crowd_review or row is None:
        return None
    if (
        row["source_type"] != "web" or row["status"] != "pending"
        or row["content_type"] != "text" or row["nsfw_level"] != 0
        or row["review_epoch"] != 0 or row["published_at"] is not None
        or row["summary"] or not row["submitter_hash"]
    ):
        return None
    try:
        payload = json.loads(row["payload_json"])
        tags = json.loads(row["tags_json"])
        if (not isinstance(payload, dict) or set(payload) != {"blocks", "attribution"}
                or payload.get("attribution") != _ANONYMOUS):
            return None
        blocks = payload.get("blocks")
        if not isinstance(blocks, list) or not 1 <= len(blocks) <= 30:
            return None
        if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
            return None
        texts = []
        for block in blocks:
            if not isinstance(block, dict) or set(block) != {"type", "text"}:
                return None
            if block["type"] != "text" or not isinstance(block["text"], str) or not block["text"].strip():
                return None
            texts.append(block["text"])
        content = "\n\n".join(texts)
        title = row["title"]
        if len(content) > 5000 or _needs_staff([title, content, *tags]):
            return None
        return {"title": title, "text": content, "tags": tags}
    except (TypeError, ValueError, RecursionError):
        return None


def eligible(row: sqlite3.Row, settings: Settings) -> bool:
    return preview(row, settings) is not None
