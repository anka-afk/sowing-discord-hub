"""Play a bounded, private MP4 only while its parent item is published."""
import re

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app.config import Settings
from app.db import Database, utc_now_iso
from app.deps import get_db, get_settings, get_storage
from app.ratelimit import enforce_rate_limit, get_client_ip
from app.storage import StorageBackend

router = APIRouter(prefix="/api/v1", tags=["media"])


def video_response(storage: StorageBackend, key: str, size: int, byte_range: str | None) -> Response:
    """Read only the requested bytes, including Safari's initial two-byte probe."""
    headers = {"Accept-Ranges": "bytes", "Cache-Control": "private, no-store"}
    start, end = 0, size - 1
    if byte_range:
        match = re.fullmatch(r"bytes=([0-9]{0,16})-([0-9]{0,16})", byte_range.strip())
        if match and any(match.groups()):
            first, last = match.groups()
            start = int(first) if first else max(0, size - int(last))
            end = min(int(last), size - 1) if first and last else size - 1
        else:
            start = size
        if start > end:
            headers["Content-Range"] = f"bytes */{size}"
            return Response(status_code=416, headers=headers)
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    data = storage.get_range(key, start, end)
    if not data or len(data) != end - start + 1:
        raise HTTPException(status_code=404, detail="Video unavailable")
    return Response(data, status_code=206 if byte_range else 200, media_type="video/mp4", headers=headers)


@router.get("/v/{item_id}")
def play_video(
    item_id: str,
    request: Request,
    settings: Settings = Depends(get_settings),
    db: Database = Depends(get_db),
    storage: StorageBackend = Depends(get_storage),
) -> Response:
    enforce_rate_limit(request, settings, scope="video", identity=get_client_ip(request),
                       limit=90, window_seconds=60)
    with db.read() as conn:
        asset = conn.execute(
            """SELECT m.id, m.r2_key, m.size_bytes, m.last_played_at FROM media_assets m
               JOIN items i ON i.id=m.item_id WHERE i.id=? AND i.status='approved'
               AND m.mime_type='video/mp4' AND m.is_deleted=0""", (item_id,),
        ).fetchone()
    if not settings.capability_video_file or not asset:
        raise HTTPException(status_code=404, detail="Video unavailable")
    response = video_response(storage, asset["r2_key"], asset["size_bytes"], request.headers.get("range"))
    now = utc_now_iso()
    # Limit writes during seeking. Only a successful public read counts as a play.
    if response.status_code < 300 and (asset["last_played_at"] or "")[:13] != now[:13]:
        with db.write() as conn:
            conn.execute("UPDATE media_assets SET last_played_at=? WHERE id=? AND is_deleted=0",
                         (now, asset["id"]))
    return response
