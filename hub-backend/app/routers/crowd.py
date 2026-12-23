"""开放众审。派单和投票都在 SQLite 写事务中复核身份、轮次与稿件状态。"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from app import crowd, crowd_policy
from app.config import Settings
from app.db import Database, utc_now_iso
from app.deps import get_db, get_settings, get_storage
from app.ratelimit import enforce_rate_limit, get_client_ip
from app.routers.admin import resolve_crowd
from app.security import generate_token, iso_after_seconds, salted_hmac
from app.storage import StorageBackend

router = APIRouter(prefix="/api/v1/crowd", tags=["crowd"])
LEASE_SECONDS = 600


class StrictRequest(BaseModel):
    # 不允许通过请求体点名稿件或指定身份。
    model_config = ConfigDict(extra="forbid")


class NextRequest(StrictRequest):
    rich: bool = Field(False, strict=True)


class MediaRequest(StrictRequest):
    ticket: str = Field(min_length=1, max_length=128)
    slot: int = Field(ge=0, strict=True)


class VoteRequest(StrictRequest):
    ticket: str = Field(min_length=1, max_length=128)
    decision: Literal["approve", "reject", "risk", "skip"]


def _identity(
    request: Request, response: Response, settings: Settings, scope: str, limit: int,
) -> tuple[str, str]:
    if not settings.capability_crowd_review:
        raise HTTPException(status_code=404, detail="Community review is disabled")
    crowd.assert_origin(request, settings)
    response.headers["Cache-Control"] = "private, no-store"
    network = crowd.network_hash(request, settings)
    enforce_rate_limit(
        request, settings, scope=f"crowd_{scope}", identity=network, limit=limit, window_seconds=60,
    )
    if scope in ("vote", "media") and crowd.member_hash(request, settings) is None:
        raise HTTPException(status_code=401, detail="Review session required")
    return crowd.ensure_member(request, response, settings), network


def _stats(conn: sqlite3.Connection, key: str, *, voting: bool = True) -> dict:
    row = conn.execute("SELECT * FROM crowd_members WHERE member_hash=?", (key,)).fetchone()
    if row is None:
        return {"alias": crowd.alias_for(key), "votes": 0, "matched": 0, "missed": 0, "banned": False}
    if voting and row["banned"]:
        raise HTTPException(status_code=403, detail="Review access suspended")
    return dict(row)


@router.get("/me")
def profile(
    request: Request, response: Response,
    settings: Settings = Depends(get_settings), db: Database = Depends(get_db),
) -> dict:
    key, _ = _identity(request, response, settings, "me", 60)
    with db.read() as conn:
        me = _stats(conn, key, voting=False)
        leaders = conn.execute(
            """SELECT alias,matched*2-missed AS points,votes FROM crowd_members
               WHERE banned=0 AND matched*2>missed ORDER BY points DESC,votes DESC,alias LIMIT 10"""
        ).fetchall()
    matched, missed = me["matched"], me["missed"]
    return {
        "alias": me["alias"],
        "banned": bool(me["banned"]),
        "points": max(0, matched * 2 - missed),
        "weight": crowd.weight_tenths(matched, missed) / 10,
        "votes": me["votes"],
        "accuracy": matched / (matched + missed) if matched + missed else None,
        "leaders": [dict(r) for r in leaders],
    }


def _arbitrate(conn: sqlite3.Connection, row: sqlite3.Row) -> None:
    params = (row["id"], row["review_epoch"])
    conn.execute(
        "UPDATE crowd_cases SET state='arbitration' WHERE item_id=? AND review_epoch=? AND state='voting'",
        params,
    )
    conn.execute(
        "DELETE FROM crowd_ballots WHERE item_id=? AND review_epoch=? AND decision IS NULL", params,
    )


def _lease(conn: sqlite3.Connection, key: str, network: str) -> sqlite3.Row | None:
    return conn.execute(
        """SELECT i.*,b.ticket,b.expires_at
           FROM crowd_ballots b JOIN crowd_cases c USING(item_id,review_epoch)
           JOIN items i ON i.id=c.item_id AND i.review_epoch=c.review_epoch
           WHERE b.member_hash=? AND b.network_hash=? AND b.decision IS NULL AND b.expires_at>?
             AND c.author_hash!=b.member_hash AND c.network_hash!=b.network_hash
             AND i.status='pending' AND c.state='voting'""",
        (key, network, utc_now_iso()),
    ).fetchone()


def _select_task(conn: sqlite3.Connection, key: str, network: str, settings: Settings,
                 legacy_author: str, rich: bool) -> dict | None:
    conn.execute("DELETE FROM crowd_ballots WHERE decision IS NULL AND expires_at<=?", (utc_now_iso(),))
    current = _lease(conn, key, network)
    if current:
        preview = crowd_policy.preview(current, settings)
        if preview is not None:
            if "parts" in preview and not rich:
                return None
            return {"ticket": current["ticket"], "expires_at": current["expires_at"], **preview}
        _arbitrate(conn, current)

    # 换网或案件已被管理员处理时，撤销该身份残留的派单。
    conn.execute("DELETE FROM crowd_ballots WHERE member_hash=? AND decision IS NULL", (key,))
    if conn.execute(
        "SELECT 1 FROM crowd_ballots WHERE network_hash=? AND decision IS NULL", (network,),
    ).fetchone():
        return None

    # 仅随机排序主键。已投票或已跳过的稿件不能再领，活跃派单和投票合计最多三个席位。
    candidates = conn.execute(
        """SELECT c.item_id FROM crowd_cases c
           JOIN items i ON i.id=c.item_id AND i.review_epoch=c.review_epoch
           WHERE c.state='voting' AND i.status='pending' AND c.author_hash!=? AND c.network_hash!=?
             AND (i.source_type!='web' OR i.submitter_hash!=?)
             AND (? OR i.content_type='text')
             AND NOT EXISTS (
                 SELECT 1 FROM crowd_ballots b WHERE b.item_id=c.item_id AND b.review_epoch=c.review_epoch
                 AND (b.member_hash=? OR b.network_hash=?)
             )
             AND (SELECT COUNT(*) FROM crowd_ballots b WHERE b.item_id=c.item_id
                  AND b.review_epoch=c.review_epoch AND (b.decision IS NULL OR b.decision!='skip')) < 3
           ORDER BY random() LIMIT 10""",
        (key, network, legacy_author, rich, key, network),
    ).fetchall()
    for candidate in candidates:
        row = conn.execute("SELECT * FROM items WHERE id=?", (candidate["item_id"],)).fetchone()
        preview = crowd_policy.preview(row, settings)
        if preview is None:
            _arbitrate(conn, row)
            continue
        if "parts" in preview and not rich:
            continue
        ticket, expires_at = generate_token(), iso_after_seconds(LEASE_SECONDS)
        conn.execute(
            """INSERT INTO crowd_ballots(ticket,item_id,review_epoch,member_hash,network_hash,expires_at)
               VALUES (?,?,?,?,?,?)""",
            (ticket, row["id"], row["review_epoch"], key, network, expires_at),
        )
        return {"ticket": ticket, "expires_at": expires_at, **preview}
    return None


@router.post("/next")
def next_task(
    body: NextRequest, request: Request, response: Response,
    settings: Settings = Depends(get_settings), db: Database = Depends(get_db),
) -> dict:
    key, network = _identity(request, response, settings, "next", 30)
    with db.write() as conn:
        _stats(conn, key)
        legacy_author = salted_hmac("ip:" + get_client_ip(request), settings, "submitter")
        return {"task": _select_task(conn, key, network, settings, legacy_author, body.rich)}


@router.post("/media")
def task_media(
    body: MediaRequest, request: Request, response: Response,
    settings: Settings = Depends(get_settings), db: Database = Depends(get_db),
    storage: StorageBackend = Depends(get_storage),
) -> Response:
    key, network = _identity(request, response, settings, "media", 120)

    def authorized_asset(conn: sqlite3.Connection) -> sqlite3.Row:
        _stats(conn, key)
        row = _lease(conn, key, network)
        if row is None or row["ticket"] != body.ticket:
            raise HTTPException(409, "Review ticket expired or unavailable")
        _, ids = crowd_policy.build_preview(row, settings)
        if body.slot >= len(ids):
            raise HTTPException(404, "Preview unavailable")
        asset = conn.execute(
            """SELECT id,r2_key,mime_type FROM media_assets WHERE id=? AND item_id=?
               AND visibility='private' AND is_deleted=0
               AND mime_type IN ('image/webp','image/gif','video/mp4')""",
            (ids[body.slot], row["id"]),
        ).fetchone()
        if not asset or not asset["r2_key"].startswith("private/"):
            raise HTTPException(404, "Preview unavailable")
        return asset

    with db.read() as conn:
        asset = authorized_asset(conn)
    data = storage.get_bytes(asset["r2_key"])
    if not data:
        raise HTTPException(404, "Preview unavailable")
    # 媒体读取期间可能发生投票、过期、封禁或管理员接管。
    with db.write() as conn:
        if authorized_asset(conn) != asset:
            raise HTTPException(409, "Preview changed")
        conn.execute("INSERT OR IGNORE INTO crowd_previews(ticket,slot) VALUES (?,?)",
                     (body.ticket, body.slot))
    return Response(data, media_type=asset["mime_type"], headers={
        "Cache-Control": "private, no-store", "Content-Security-Policy": "default-src 'none'; sandbox",
        "Cross-Origin-Resource-Policy": "same-site",
    })


@contextmanager
def _vote_transaction(db: Database, storage: StorageBackend):
    private_keys: list[str] = []
    public_keys: list[str] = []
    try:
        with db.write() as conn:
            yield conn, private_keys, public_keys
    except Exception:
        for name in public_keys:
            storage.delete(name)
        raise
    for name in private_keys:
        storage.delete(name)


@router.post("/vote")
def vote(
    body: VoteRequest, request: Request, response: Response,
    settings: Settings = Depends(get_settings), db: Database = Depends(get_db),
    storage: StorageBackend = Depends(get_storage),
) -> dict:
    key, network = _identity(request, response, settings, "vote", 30)
    with _vote_transaction(db, storage) as (conn, private_keys, public_keys):
        me = _stats(conn, key)
        row = _lease(conn, key, network)
        if row is None or row["ticket"] != body.ticket:
            raise HTTPException(status_code=409, detail="Review ticket expired or unavailable")
        preview, ids = crowd_policy.build_preview(row, settings)
        if preview is None:
            raise HTTPException(409, "Preview unavailable")
        if ids and body.decision in ("approve", "reject"):
            viewed = conn.execute("SELECT COUNT(*) FROM crowd_previews WHERE ticket=?", (body.ticket,)).fetchone()[0]
            if viewed != len(ids):
                raise HTTPException(422, "Preview all attachments before voting")
        conn.execute("DELETE FROM crowd_previews WHERE ticket=?", (body.ticket,))

        weight = crowd.weight_tenths(me["matched"], me["missed"])
        conn.execute(
            "UPDATE crowd_ballots SET decision=?,weight=?,voted_at=? WHERE ticket=?",
            (body.decision, weight, utc_now_iso(), body.ticket),
        )
        if body.decision != "skip":
            conn.execute(
                """INSERT INTO crowd_members(member_hash,alias,votes) VALUES (?,?,1)
                   ON CONFLICT(member_hash) DO UPDATE SET votes=votes+1""",
                (key, me["alias"]),
            )
            result = crowd.quorum(conn, row["id"], row["review_epoch"])
            if result == "arbitration" or (result and (not settings.crowd_auto_resolve or preview.get("staff_final"))):
                _arbitrate(conn, row)
            elif result in ("approve", "reject"):
                resolve_crowd(conn, row, result, settings, db, storage, private_keys, public_keys)

    # 不回显自己的顺序、他人的票数、意见或结案状态。
    return {"ok": True}
