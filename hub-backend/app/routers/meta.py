from __future__ import annotations

from fastapi import APIRouter, Depends, Response

from app.config import Settings
from app.video import MAX_VIDEO_BYTES, MAX_VIDEO_SECONDS, video_enabled
from app.deps import get_settings
from app.schemas import MetaCapabilities, MetaLimits, MetaResponse

router = APIRouter(prefix="/api/v1", tags=["meta"])


@router.get("/meta", response_model=MetaResponse)
def get_meta(
    response: Response,
    settings: Settings = Depends(get_settings),
) -> MetaResponse:
    response.headers["Cache-Control"] = "public, max-age=300"
    return MetaResponse(
        hub_id=settings.hub_id,
        hub_name=settings.hub_name,
        schema_version=settings.schema_version,
        capabilities=MetaCapabilities(
            crowd_review=settings.capability_crowd_review,
            crowd_all_submissions=settings.capability_crowd_review and settings.crowd_all_submissions,
            crowd_auto_resolve=settings.capability_crowd_review and settings.crowd_auto_resolve,
            video_file=video_enabled(settings),
            feedback=settings.capability_feedback,
        ),
        limits=MetaLimits(
            max_video_bytes=MAX_VIDEO_BYTES,
            max_video_seconds=MAX_VIDEO_SECONDS,
            max_image_bytes=settings.max_image_bytes,
            max_gif_bytes=settings.max_gif_bytes,
            max_images_per_submission=settings.max_images_per_submission,
            max_chat_nodes=settings.max_chat_nodes,
            max_chat_depth=settings.max_chat_depth,
        ),
        tags=settings.default_tags,
    )
