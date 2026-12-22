"""Short MP4 clips. Never decode or transcode uploads in the API worker."""
from __future__ import annotations

import hashlib
import json
import math
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from app.config import Settings
from app.media import MediaValidationError, ProcessedMedia

MAX_VIDEO_BYTES = 8 * 1024 * 1024
MAX_VIDEO_SECONDS = 15
_slots = threading.BoundedSemaphore(2)


def video_enabled(settings: Settings) -> bool:
    if not settings.capability_video_file:
        return False
    if (settings.storage_backend.lower() == "r2"
            and settings.effective_r2_private_bucket == settings.effective_r2_public_bucket):
        return False
    return bool(shutil.which("ffprobe") and shutil.which("ffmpeg"))


def _run(tool: str, *args: str) -> bytes:
    try:
        return subprocess.run(
            [tool, "-v", "error", "-max_alloc", "33554432", *args],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            check=True, timeout=6,
        ).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise MediaValidationError("无法校验 MP4 文件") from exc


# Force the MOV/MP4 demuxer. No network protocols or external data references.
_INPUT = ("-protocol_whitelist", "file", "-f", "mov", "-enable_drefs", "0", "-use_absolute_path", "0")


def _inspect(path: Path) -> tuple[int, int, float]:
    raw = _run(
        "ffprobe", "-show_entries",
        "format=duration:stream=codec_type,codec_name,width,height,duration:stream_disposition=attached_pic",
        "-of", "json", "-max_streams", "2", *_INPUT, str(path),
    )
    try:
        info = json.loads(raw)
        streams = info["streams"]
        video, = [s for s in streams if s["codec_type"] == "video"]
        if (video["codec_name"] != "h264" or video.get("disposition", {}).get("attached_pic")
                or any(s is not video and (s["codec_type"], s["codec_name"]) != ("audio", "aac")
                       for s in streams)):
            raise ValueError
        width, height = int(video["width"]), int(video["height"])
        durations = [float(s["duration"]) for s in [info["format"], *streams]]
        if not (0 < width <= 4096 and 0 < height <= 4096 and
                all(0 < d <= MAX_VIDEO_SECONDS for d in durations)):
            raise ValueError
        return width, height, max(durations)
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise MediaValidationError("只接受 15 秒以内的 H.264 MP4，可含一条 AAC 音轨") from exc


def process_video(data: bytes, settings: Settings) -> ProcessedMedia:
    if not video_enabled(settings):
        raise MediaValidationError("本站未启用短视频投稿")
    if len(data) > MAX_VIDEO_BYTES or data[4:8] != b"ftyp" or data[8:12] not in (
        b"isom", b"iso2", b"iso4", b"iso5", b"iso6", b"mp41", b"mp42", b"avc1", b"M4V ",
    ):
        raise MediaValidationError("只接受不超过 8 MiB 的 MP4 视频")
    if not _slots.acquire(blocking=False):
        raise MediaValidationError("视频处理繁忙，请稍后重试")
    try:
        with tempfile.TemporaryDirectory() as folder:
            src, dst = Path(folder) / "in.mp4", Path(folder) / "out.mp4"
            src.write_bytes(data)
            _inspect(src)
            # Drop container metadata, chapters, and unreferenced data. Stream copy only.
            _run("ffmpeg", "-nostdin", "-xerror", "-max_streams", "2", *_INPUT, "-i", str(src),
                 "-map", "0:v:0", "-map", "0:a:0?", "-map_metadata", "-1", "-map_metadata:s", "-1",
                 "-map_chapters", "-1", "-c", "copy", "-movflags", "+faststart",
                 "-fs", str(MAX_VIDEO_BYTES + 1), str(dst))
            if dst.stat().st_size > MAX_VIDEO_BYTES:
                raise MediaValidationError("封装后视频超过 8 MiB")
            w, h, duration = _inspect(dst)
            clean = dst.read_bytes()
            return ProcessedMedia(clean, "video/mp4", "mp4", w, h, len(clean),
                                  hashlib.sha256(clean).hexdigest(), "", math.ceil(duration))
    finally:
        _slots.release()
