"""投稿人的申诉与站长对匿名投票资格的管理。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.config import Settings
from app.crowd import assert_origin, member_hash
from app.db import Database, utc_now_iso
from app.deps import AuthenticatedAdmin, get_db, get_settings, require_super_admin
from app.ratelimit import enforce_rate_limit, get_client_ip
from app.routers.admin import _write_audit_log
from app.security import iso_after_seconds

router = APIRouter(prefix="/api/v1", tags=["crowd"])
_APPEAL_WINDOW = 7 * 86400


def _author(request: Request, settings: Settings = Depends(get_settings)) -> str:
    assert_origin(request, settings)
    enforce_rate_limit(
        request, settings, scope="crowd_author", identity=get_client_ip(request),
        limit=30, window_seconds=60,
    )
    author = member_hash(request, settings)
    if not author or not settings.capability_crowd_review:
        raise HTTPException(404, "未找到本浏览器的众审记录")
    return author


@router.get("/crowd/submissions")
def my_submissions(
    author: str = Depends(_author), db: Database = Depends(get_db),
    offset: int = Query(default=0, ge=0, le=100_000),
) -> dict:
    with db.read() as conn:
        rows = conn.execute(
            """SELECT i.id, i.title, i.status, i.created_at,
               (i.status='rejected' AND i.reviewer_id='system:crowd' AND i.review_epoch=0
                AND i.reviewed_at>=? AND c.outcome='reject') AS can_appeal
               FROM crowd_cases c JOIN items i ON i.id=c.item_id
               WHERE c.author_hash=? AND c.review_epoch=0
               ORDER BY c.created_at DESC, c.item_id DESC LIMIT 11 OFFSET ?""",
            (iso_after_seconds(-_APPEAL_WINDOW), author, offset),
        ).fetchall()
    return {"items": [dict(r) | {"can_appeal": bool(r["can_appeal"])} for r in rows[:10]],
            "has_more": len(rows) > 10}


@router.post("/crowd/submissions/{item_id}/appeal")
def appeal(item_id: str, author: str = Depends(_author), db: Database = Depends(get_db)) -> dict:
    # 申诉仅将第一次众审自动拒绝的投稿转给人工。不重新派单，不公开原稿。
    with db.write() as conn:
        row = conn.execute(
            """SELECT i.* FROM items i JOIN crowd_cases c ON i.id=c.item_id
               WHERE c.author_hash=? AND c.item_id=? AND c.review_epoch=0 AND c.outcome='reject'""",
            (author, item_id),
        ).fetchone()
        if row is None:
            raise HTTPException(404, "未找到可申诉的投稿")
        if (row["status"] != "rejected" or row["reviewer_id"] != "system:crowd"
                or row["review_epoch"] != 0 or not row["reviewed_at"]
                or row["reviewed_at"] < iso_after_seconds(-_APPEAL_WINDOW)):
            raise HTTPException(409, "该投稿已处理或已超过七天申诉期")
        if conn.execute(
            """SELECT 1 FROM items WHERE content_hash=? AND id!=?
               AND status IN ('pending','pending_recheck','approved')""",
            (row["content_hash"], item_id),
        ).fetchone():
            raise HTTPException(409, "相同投稿已在审核或已经发布")
        conn.execute(
            """UPDATE items SET status='pending_recheck', review_epoch=review_epoch+1,
               updated_at=?,reviewer_id=NULL,reviewed_at=NULL,reject_reason=NULL WHERE id=?""",
            (utc_now_iso(), item_id),
        )
        conn.execute(
            """UPDATE submitter_reputation SET rejected_cnt=MAX(0,rejected_cnt-1)
               WHERE submitter_hash=?""", (row["submitter_hash"],),
        )
        _write_audit_log(conn, "system:author", "crowd_appeal", "item", item_id, {})
    return {"ok": True}


@router.get("/admin/crowd/members")
def members(
    _: AuthenticatedAdmin = Depends(require_super_admin), db: Database = Depends(get_db),
    item_id: str | None = Query(default=None, min_length=1, max_length=64),
    offset: int = Query(default=0, ge=0, le=1_000_000),
) -> dict:
    # 超管只看匿名代号和已投出的票。绝不返回派单密钥、设备或网络标识。
    with db.read() as conn:
        if item_id:
            rows = conn.execute(
                """SELECT m.alias,m.votes,m.matched,m.missed,m.banned,b.decision
                   FROM crowd_ballots b JOIN crowd_members m USING(member_hash)
                   WHERE b.item_id=? AND b.decision IN ('approve','reject','risk')
                   ORDER BY b.voted_at,m.alias LIMIT 21 OFFSET ?""", (item_id, offset),
            ).fetchall()
        else:
            rows = conn.execute(
                """SELECT alias,votes,matched,missed,banned,NULL AS decision FROM crowd_members
                   WHERE votes>0 OR banned=1 ORDER BY banned DESC,missed DESC,votes DESC,alias
                   LIMIT 21 OFFSET ?""", (offset,),
            ).fetchall()
    return {"items": [dict(r) | {"banned": bool(r["banned"])} for r in rows[:20]],
            "has_more": len(rows) > 20}


class Restriction(BaseModel):
    banned: bool = Field(strict=True)


@router.post("/admin/crowd/members/{alias}")
def restrict(
    alias: str, body: Restriction,
    admin: AuthenticatedAdmin = Depends(require_super_admin), db: Database = Depends(get_db),
) -> dict:
    with db.write() as conn:
        member = conn.execute("SELECT member_hash,banned FROM crowd_members WHERE alias=?", (alias,)).fetchone()
        if not member:
            raise HTTPException(404, "未找到该审史员")
        if bool(member["banned"]) == body.banned:
            return {"ok": True}
        key = member["member_hash"]
        conn.execute("UPDATE crowd_members SET banned=? WHERE member_hash=?", (body.banned, key))
        if body.banned:
            conn.execute(
                """UPDATE crowd_cases SET state='arbitration' WHERE state='voting'
                   AND (item_id,review_epoch) IN
                   (SELECT item_id,review_epoch FROM crowd_ballots WHERE member_hash=?
                    AND decision IN ('approve','reject','risk'))""", (key,),
            )
            conn.execute(
                """DELETE FROM crowd_ballots WHERE decision IS NULL AND (member_hash=? OR
                   (item_id,review_epoch) IN (SELECT item_id,review_epoch FROM crowd_cases
                    WHERE state='arbitration'))""", (key,),
            )
        _write_audit_log(conn, admin.id, "crowd_ban" if body.banned else "crowd_unban",
                         "crowd_member", alias, {})
    return {"ok": True}
