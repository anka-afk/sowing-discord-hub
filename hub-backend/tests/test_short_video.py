import io
import shutil
from unittest.mock import Mock
import subprocess
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import pytest

from app.jobs import run_media_cleanup
from app.routers.playback import video_response
from app.video import MAX_VIDEO_BYTES
from app.storage import R2StorageBackend
from tests.conftest import login_admin, make_pattern_image_bytes


def upload(client, data):
    return client.post("/api/v1/submissions/media", files={"file": ("clip.mp4", data, "video/mp4")})


@pytest.fixture
def mp4(tmp_path):
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        pytest.skip("Requires FFmpeg and ffprobe")

    def make(seconds=1):
        path = tmp_path / "clip.mp4"
        subprocess.run([
            "ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=blue:size=96x96:rate=10",
            "-t", str(seconds), "-metadata", "title=secret-camera-label",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path),
        ], check=True)
        return path.read_bytes()
    return make


def test_closed_by_default_and_missing_tool(client, test_settings, monkeypatch):
    assert upload(client, b"fake").status_code == 422
    test_settings.capability_video_file = True
    monkeypatch.setattr(shutil, "which", lambda _: None)
    assert not client.get("/api/v1/meta").json()["capabilities"]["video_file"]
    assert upload(client, b"fake").status_code == 422


def test_shared_r2_bucket_disables_video(client, test_settings, monkeypatch):
    test_settings.capability_video_file = True
    test_settings.storage_backend = "r2"
    test_settings.r2_public_bucket_name = test_settings.r2_private_bucket_name = "same"
    monkeypatch.setattr(shutil, "which", lambda name: name)
    assert not client.get("/api/v1/meta").json()["capabilities"]["video_file"]
    test_settings.r2_private_bucket_name = "private"
    assert client.get("/api/v1/meta").json()["capabilities"]["video_file"]


def test_partial_playback_uses_private_r2_range():
    storage = object.__new__(R2StorageBackend)
    storage.private_bucket = "clips"
    storage.public_bucket = "public"
    storage.client = Mock()
    stream = io.BytesIO(b"ftyp")
    storage.client.get_object.return_value = {"Body": stream}
    response = video_response(storage, "private/sample.mp4", 8192, "bytes=4-7")
    assert response.body == b"ftyp" and stream.closed
    storage.client.get_object.assert_called_once_with(
        Bucket="clips", Key="private/sample.mp4", Range="bytes=4-7",
    )


def test_single_range_requests(client):
    storage = client.app.state.storage
    storage.put_bytes("private/test", b"01234", content_type="video/mp4", immutable=False)

    def read(value):
        return video_response(storage, "private/test", 5, value)

    assert read("bytes=-2").body == b"34"
    assert read("bytes=2-").body == b"234"
    for invalid in ("bytes=8-9", "bytes=2-1", "bytes=-", "bytes=-0", "bytes=0-1,3-4"):
        assert read(invalid).status_code == 416


def test_video_limits_and_binding(client, test_settings, mp4):
    test_settings.capability_video_file = True
    meta = client.get("/api/v1/meta").json()
    assert meta["capabilities"]["video_file"]
    assert meta["limits"]["max_video_bytes"] == MAX_VIDEO_BYTES
    assert upload(client, mp4(16)).status_code == 422
    assert upload(client, b"0000ftypisom" + bytes(MAX_VIDEO_BYTES)).status_code == 422
    assert upload(client, b"0000ftypisom" + bytes(32)).status_code == 422
    mid = upload(client, mp4()).json()["media_id"]
    png = make_pattern_image_bytes(width=96, height=96, seed=7)
    img = client.post("/api/v1/submissions/media", files={"file": ("a.png", png, "image/png")}).json()
    video = {"type": "video_file", "media_id": mid}
    for blocks in ([{"type": "image", "media_id": mid}],
                   [{"type": "video_file", "media_id": img["media_id"]}],
                   [video, video], [video, {"type": "image", "media_id": img["media_id"]}]):
        assert client.post("/api/v1/submissions", json={"blocks": blocks}).status_code == 422


@pytest.mark.parametrize("withdraw", ["manual", "cold"])
def test_clip_review_playback_and_withdrawal(client, test_settings, mp4, withdraw):
    test_settings.capability_video_file = True
    raw = mp4()
    media = upload(client, raw).json()
    assert media["mime"] == "video/mp4"
    assert client.get(media["preview_url"]).status_code in (401, 403)
    sub = client.post("/api/v1/submissions", json={"blocks": [
        {"type": "text", "text": "短片"},
        {"type": "video_file", "media_id": media["media_id"], "duration_sec": 100},
    ]})
    item = sub.json()["submission_id"]
    url = f"/api/v1/v/{item}"
    assert client.get(url).status_code == 404
    headers = {"Authorization": "Bearer " + login_admin(client)}
    card = client.get("/api/v1/admin/queue", headers=headers).json()["items"][0]
    preview = card["blocks"][1]["url"]
    assert client.get(preview, headers={"Range": "bytes=0-3"}).status_code == 206
    admin_path = f"/api/v1/admin/items/{item}"
    approved = client.post(admin_path + "/review", headers=headers, json={"action": "approve"})
    assert approved.status_code == 200
    assert upload(client, raw).json()["duplicate"]
    detail = client.get(f"/api/v1/items/{item}").json()["blocks"][1]
    assert detail["duration_sec"] == 1 and "media_id" not in detail
    assert urlsplit(detail["url"]).path == url and detail["play_page_url"].endswith(f"/m/{item}")
    whole = client.get(url)
    assert whole.status_code == 200 and b"secret-camera-label" not in whole.content
    assert "no-store" in whole.headers["cache-control"]
    part = client.get(url, headers={"Range": "bytes=4-7"})
    assert part.status_code == 206 and part.content == b"ftyp"
    db, storage = client.app.state.db, client.app.state.storage
    with db.read() as conn:
        asset = conn.execute("SELECT * FROM media_assets WHERE item_id=?", (item,)).fetchone()
    assert asset["last_played_at"] and asset["r2_key"].startswith("private/")
    if withdraw == "manual":
        assert client.post(admin_path + "/takedown", headers=headers, json={"reason": "test"}).status_code == 200
    else:
        now = datetime.now(timezone.utc)
        with db.write() as conn:
            conn.execute("UPDATE items SET reviewed_at='2020-01-01T00:00:00Z' WHERE id=?", (item,))
        for days, count in [(29, 0), (31, 1), (32, 0)]:
            result = run_media_cleanup(db, storage, test_settings, now=now + timedelta(days=days))
            assert result["expired_videos"] == count
    assert storage.get_bytes(asset["r2_key"]) is None
    assert client.get(url).status_code == 404
    assert client.get(f"/api/v1/items/{item}").status_code == 410
    assert item in client.get("/api/v1/feed?after_seq=0").json()["tombstones"]
