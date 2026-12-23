"""只向获派者展示审核所需字段。媒体按序号在服务器内部解析。"""
from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from typing import Any
from urllib.parse import urlsplit

from app.config import Settings
from app.security import is_allowed_video_link


# 命中筛查的原稿必须人工复核，遮挡后的预览仅供投票参考。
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


def _text_preview(row: sqlite3.Row, settings: Settings) -> dict[str, Any] | None:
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


def build_preview(row: sqlite3.Row, settings: Settings) -> tuple[dict | None, list[str]]:
    """媒体标识仅供服务器查验。预览中没有原始 URL、投稿署名、群号或聊天者昵称。"""
    if not settings.crowd_all_submissions:
        return _text_preview(row, settings), []
    if (not settings.capability_crowd_review or row is None or row["status"] != "pending"
            or row["review_epoch"] != 0 or row["published_at"] or row["nsfw_level"] != 0):
        return None, []

    media: list[str] = []
    parts: list[dict] = []
    names: dict[str, str] = {}
    texts: list[str] = []
    manual = False

    def attachment(mid: str, kind: str) -> None:
        if not isinstance(mid, str) or not mid or len(media) > settings.max_images_per_submission:
            raise ValueError("Invalid attachment")
        parts.append({"kind": kind, "slot": len(media)})
        media.append(mid)

    def visit(blocks: list, depth: int = 0) -> None:
        nonlocal manual
        if not isinstance(blocks, list) or not blocks or depth > settings.max_chat_depth:
            raise ValueError("Invalid blocks")
        for b in blocks:
            kind = b["type"]
            if kind == "text":
                text = b["text"]
                if not isinstance(text, str) or not text.strip():
                    raise ValueError("Missing text")
                texts.append(text)
                parts.append({"kind": "text", "text": text})
            elif kind in ("image", "gif"):
                attachment(b["media_id"], "image")
            elif kind in ("chat_record", "forward_quote"):
                # 正式发布的聊天记录需要由管理员端生成可信切片。
                manual = True
                if not b["messages"]:
                    raise ValueError("Empty chat")
                for msg in b["messages"]:
                    alias = names.setdefault(msg["sender_alias"], f"群友{len(names) + 1}")
                    parts.append({"kind": "speaker", "text": ("引用 · " if depth else "") + alias})
                    visit(msg["content"], depth + 1)
            elif kind == "video_file" and settings.capability_video_file:
                attachment(b["media_id"], "video")
                manual = True
            elif kind == "video_link" and is_allowed_video_link(b["url"], settings):
                # 不将外部跟踪链接、查询串或用户标识发送给审稿人。
                manual = True
                title = b.get("title", "")
                texts.append(title)
                parts.append({"kind": "text", "text": f"外链视频 · {urlsplit(b['url']).hostname} {title}"})
                if b.get("cover_media_id"):
                    attachment(b["cover_media_id"], "image")
            else:
                raise ValueError("Unsupported block")

    try:
        payload = json.loads(row["payload_json"])
        tags = json.loads(row["tags_json"])
        if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
            return None, []
        visit(payload["blocks"])
        title = row["title"]
        masked = _needs_staff([title, *texts, *tags])
        if masked:
            # 只保留与命中片段无关的内容。跨字段命中时，不尝试拼出敏感信息的边界。
            manual = True
            title, tags = "", []
            draft = [p["text"] for p in parts if p["kind"] == "text"]
            if _needs_staff(draft) and not any(_needs_staff([s]) for s in draft):
                for p in parts:
                    if p["kind"] == "text":
                        text = re.sub(r"\d", "＊", unicodedata.normalize("NFKC", p["text"]))
                        p["text"] = text if any(c.isalnum() for c in text) else "[已隐藏]"
                if _needs_staff([p["text"] for p in parts if p["kind"] == "text" and p["text"] != "[已隐藏]"]):
                    for p in parts:
                        if p["kind"] == "text":
                            p["text"] = "[已隐藏]"
            else:
                for p in parts:
                    if p["kind"] == "text" and _needs_staff([p["text"]]):
                        p["text"] = "[已隐藏]"
            remaining = [p["text"] for p in parts if p["kind"] == "text" and p["text"] != "[已隐藏]"]
            if _needs_staff(remaining) or (not remaining and not media):
                return None, []
        # 署名不参加投票，疑似敏感署名需人工复核才能发布。
        attribution = payload.get("attribution") or {}
        manual |= _needs_staff([attribution.get("submitter_name", ""), attribution.get("origin_label", "")])
        result = {"title": title, "text": "\n\n".join(texts), "tags": tags}
        if media or manual:
            result.update(parts=parts, text="", staff_final=manual)
        if masked:
            result["masked"] = True
        return result, media
    except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
        return None, []


def preview(row: sqlite3.Row, settings: Settings) -> dict[str, Any] | None:
    return build_preview(row, settings)[0]


def eligible(row: sqlite3.Row, settings: Settings) -> bool:
    return preview(row, settings) is not None
