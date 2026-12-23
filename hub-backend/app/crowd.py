"""开放众审的匿名身份、审单记录及信誉结算。写操作由调用方持有 db.write()。"""
from __future__ import annotations

import ipaddress
import secrets
import sqlite3

from fastapi import HTTPException, Request, Response

from app.config import Settings
from app.ratelimit import get_client_ip
from app.security import generate_token, iso_after_seconds, salted_hmac, sha256_hex

SCHEMA = """
-- 每条投稿的每一轮只有一条众审记录。人工复核不重新派单。
CREATE TABLE IF NOT EXISTS crowd_cases (
    item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    review_epoch INTEGER NOT NULL,
    author_hash TEXT NOT NULL,
    network_hash TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'voting' CHECK (state IN ('voting', 'arbitration', 'resolved')),
    outcome TEXT CHECK (outcome IN ('approve', 'reject', 'takedown')),
    created_at TEXT NOT NULL,
    closed_at TEXT,
    PRIMARY KEY (item_id, review_epoch)
);
CREATE INDEX IF NOT EXISTS idx_crowd_cases_state ON crowd_cases(state, created_at);
CREATE INDEX IF NOT EXISTS idx_crowd_author ON crowd_cases(author_hash, created_at);
CREATE TABLE IF NOT EXISTS crowd_members (
    member_hash TEXT PRIMARY KEY,
    alias TEXT NOT NULL UNIQUE,
    votes INTEGER NOT NULL DEFAULT 0,
    matched INTEGER NOT NULL DEFAULT 0,
    missed INTEGER NOT NULL DEFAULT 0,
    banned INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_crowd_leaders
    ON crowd_members((matched*2-missed) DESC, votes DESC, alias) WHERE banned=0 AND matched*2>missed;
-- decision 为 NULL 时是有时限的派单。表中不保存原始 cookie、IP 或任何原稿副本。
CREATE TABLE IF NOT EXISTS crowd_ballots (
    ticket TEXT PRIMARY KEY,
    item_id TEXT NOT NULL,
    review_epoch INTEGER NOT NULL,
    member_hash TEXT NOT NULL,
    network_hash TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    decision TEXT CHECK (decision IN ('approve', 'reject', 'risk', 'skip')),
    weight INTEGER,
    voted_at TEXT,
    FOREIGN KEY(item_id, review_epoch) REFERENCES crowd_cases(item_id, review_epoch) ON DELETE CASCADE,
    UNIQUE(item_id, review_epoch, member_hash),
    UNIQUE(item_id, review_epoch, network_hash)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_crowd_lease_member ON crowd_ballots(member_hash) WHERE decision IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS idx_crowd_lease_network ON crowd_ballots(network_hash) WHERE decision IS NULL;
CREATE INDEX IF NOT EXISTS idx_crowd_expires ON crowd_ballots(expires_at) WHERE decision IS NULL;
CREATE INDEX IF NOT EXISTS idx_crowd_member_history ON crowd_ballots(member_hash, decision);
CREATE TABLE IF NOT EXISTS crowd_previews (
    ticket TEXT NOT NULL REFERENCES crowd_ballots(ticket) ON DELETE CASCADE,
    slot INTEGER NOT NULL,
    PRIMARY KEY(ticket, slot)
);
"""


def assert_origin(request: Request, settings: Settings) -> None:
    """限定携带凭据的请求来源；普通命令行客户端可能没有 Origin。"""
    allowed = settings.crowd_origins
    origins = request.headers.getlist("origin")
    if origins:
        if len(origins) == 1 and origins[0] in allowed and origins[0] not in ("", "null", "*"):
            return
    elif request.headers.get("sec-fetch-site") in (None, "same-origin"):
        return
    raise HTTPException(status_code=403, detail="Untrusted review origin")


def _cookie(settings: Settings) -> str:
    return "__Host-hub_review" if settings.is_production else "hub_review"


def member_hash(request: Request, settings: Settings) -> str | None:
    token = request.cookies.get(_cookie(settings), "")
    raw, _, sig = token.partition(".")
    if len(raw) != 43 or not token.isascii() or not secrets.compare_digest(
        sig, salted_hmac(raw, settings, "crowd-cookie")
    ):
        return None
    return salted_hmac(raw, settings, "crowd-member")


def ensure_member(request: Request, response: Response, settings: Settings) -> str:
    key = member_hash(request, settings)
    if key is not None:
        return key
    raw = generate_token()
    response.set_cookie(
        key=_cookie(settings),
        value=f"{raw}.{salted_hmac(raw, settings, 'crowd-cookie')}",
        max_age=365 * 86400,
        httponly=True,
        secure=settings.is_production,
        samesite="lax",
        path="/",
    )
    return salted_hmac(raw, settings, "crowd-member")


def network_hash(request: Request, settings: Settings) -> str:
    host = get_client_ip(request)
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:  # TestClient、Unix socket 等场景统一按单一来源处理。
        network = host
    else:
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        network = str(ipaddress.ip_network((ip, 64 if ip.version == 6 else 32), strict=False))
    return salted_hmac(network, settings, "crowd-network")


def enroll_pending(
    conn: sqlite3.Connection, settings: Settings, item_id: str | None = None,
    *, author: str = "", network: str = "",
) -> bool:
    """启动时补齐历史初审稿，或在新稿入库事务中登记。已有票和仲裁状态保持不变。"""
    from app.crowd_policy import eligible

    if not (settings.capability_crowd_review and settings.crowd_all_submissions):
        return False
    sql = """SELECT i.* FROM items i WHERE i.status='pending' AND i.review_epoch=0
             AND i.published_at IS NULL AND NOT EXISTS (
                 SELECT 1 FROM crowd_cases c WHERE c.item_id=i.id AND c.review_epoch=i.review_epoch)"""
    if item_id is not None:
        sql += " AND i.id=?"
    voting = False
    for row in conn.execute(sql, (item_id,) if item_id is not None else ()):
        voting = eligible(row, settings)
        conn.execute(
            """INSERT INTO crowd_cases(item_id,review_epoch,author_hash,network_hash,state,created_at)
               VALUES (?,0,?,?,?,?)""",
            (row["id"], author, network, "voting" if voting else "arbitration", row["created_at"]),
        )
    return voting


def record_submission(
    conn: sqlite3.Connection, request: Request, response: Response, settings: Settings, item_id: str,
) -> bool:
    assert_origin(request, settings)
    author = ensure_member(request, response, settings)
    if settings.crowd_all_submissions:
        return enroll_pending(conn, settings, item_id, author=author, network=network_hash(request, settings))
    conn.execute(
        """INSERT INTO crowd_cases(item_id,review_epoch,author_hash,network_hash,created_at)
           SELECT id,review_epoch,?,?,created_at FROM items WHERE id=? AND status='pending'""",
        (author, network_hash(request, settings), item_id),
    )
    return True


def alias_for(member: str) -> str:
    return "审史员-" + sha256_hex("alias:" + member)[:12].upper()


def weight_tenths(matched: int, missed: int) -> int:
    # 以十分之一为单位存储投票时的信誉快照，避免浮点误差和事后权重漂移。
    return min(15, max(5, 10 + matched - missed))


def quorum(conn: sqlite3.Connection, item_id: str, review_epoch: int) -> str | None:
    """风险立即停止派单，其余案件必须由三个独立来源投完才能决议。"""
    rows = conn.execute(
        """SELECT b.decision,b.weight,m.banned
           FROM crowd_ballots b JOIN crowd_members m USING(member_hash)
           JOIN crowd_cases c USING(item_id,review_epoch)
           WHERE b.item_id=? AND b.review_epoch=? AND c.state='voting' AND b.decision!='skip'""",
        (item_id, review_epoch),
    ).fetchall()
    if any(r["decision"] == "risk" or r["banned"] for r in rows):
        return "arbitration"
    if len(rows) < 3:
        return None
    decisions = {r["decision"] for r in rows}
    if len(rows) == 3 and len(decisions) == 1 and sum(r["weight"] for r in rows) >= 30:
        return rows[0]["decision"]
    return "arbitration"


def review_summary(conn: sqlite3.Connection, item_id: str, review_epoch: int) -> dict | None:
    row = conn.execute(
        """SELECT c.state, COUNT(*) FILTER (WHERE b.decision='approve') AS approve,
                  COUNT(*) FILTER (WHERE b.decision='reject') AS reject,
                  COUNT(*) FILTER (WHERE b.decision='risk') AS risk
           FROM crowd_cases c LEFT JOIN crowd_ballots b USING(item_id,review_epoch)
           WHERE c.item_id=? AND c.review_epoch=? GROUP BY c.item_id,c.review_epoch""",
        (item_id, review_epoch),
    ).fetchone()
    return dict(row) if row else None


def _score(conn: sqlite3.Connection, item_id: str, epoch: int, outcome: str, delta: int) -> None:
    # 无法判断对错的下架、风险转交、跳过都不计入信誉。
    if outcome == "takedown":
        return
    rows = conn.execute(
        """SELECT member_hash,decision FROM crowd_ballots
           WHERE item_id=? AND review_epoch=? AND decision IN ('approve','reject')""",
        (item_id, epoch),
    ).fetchall()
    for vote in rows:
        match = vote["decision"] == outcome
        conn.execute(
            "UPDATE crowd_members SET matched=matched+?, missed=missed+? WHERE member_hash=?",
            (delta if match else 0, 0 if match else delta, vote["member_hash"]),
        )


def finish_review(conn: sqlite3.Connection, item_id: str, review_epoch: int, decision: str) -> None:
    """和管理员/自动审结论一起提交。重复调用、非众审案件不重复计分。"""
    changed = conn.execute(
        """UPDATE crowd_cases SET state='resolved', outcome=?, closed_at=?
           WHERE item_id=? AND review_epoch=? AND state!='resolved'""",
        (decision, iso_after_seconds(0), item_id, review_epoch),
    ).rowcount
    if changed:
        conn.execute(
            "DELETE FROM crowd_ballots WHERE item_id=? AND review_epoch=? AND decision IS NULL",
            (item_id, review_epoch),
        )
        _score(conn, item_id, review_epoch, decision, 1)


def revise_review(conn: sqlite3.Connection, item_id: str, review_epoch: int, decision: str) -> None:
    """申诉改判时先回退原积分，再按新结论重新结算同一轮的投票。"""
    row = conn.execute(
        "SELECT outcome FROM crowd_cases WHERE item_id=? AND review_epoch=? AND state='resolved'",
        (item_id, review_epoch),
    ).fetchone()
    if row and row["outcome"] != decision:
        _score(conn, item_id, review_epoch, row["outcome"], -1)
        _score(conn, item_id, review_epoch, decision, 1)
        conn.execute(
            "UPDATE crowd_cases SET outcome=?, closed_at=? WHERE item_id=? AND review_epoch=?",
            (decision, iso_after_seconds(0), item_id, review_epoch),
        )
