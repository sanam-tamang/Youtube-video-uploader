import os
import json
import logging
import tempfile
from pathlib import Path

from fastapi import FastAPI, File, Form, UploadFile, HTTPException
from fastapi.responses import JSONResponse
from dotenv import load_dotenv

from youtube_uploader import upload_video_to_youtube

# ── Setup ──────────────────────────────────────────────────────────────────────
load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)

app = FastAPI(title="Danjo API", version="1.0.0")

# Allowed video MIME types
ALLOWED_VIDEO_TYPES = {
    "video/mp4",
    "video/quicktime",
    "video/x-msvideo",
    "video/x-matroska",
    "video/webm",
    "video/mpeg",
}

MAX_FILE_SIZE_MB = int(os.getenv("MAX_FILE_SIZE_MB", 500))


# ── Helper ─────────────────────────────────────────────────────────────────────
def validate_video(file: UploadFile):
    if file.content_type not in ALLOWED_VIDEO_TYPES:
        raise HTTPException(
            status_code=415,
            detail=f"Unsupported media type: {file.content_type}. "
                   f"Allowed: {', '.join(ALLOWED_VIDEO_TYPES)}",
        )


# ── Route ──────────────────────────────────────────────────────────────────────
@app.post("/api/upload")
async def upload_video(
    # ── Video file ──
    video: UploadFile = File(..., description="Video file to upload"),

    # ── Metadata ──
    title: str = Form(..., description="YouTube video title"),
    description: str = Form("", description="YouTube video description"),
    tags: str = Form("", description="Comma-separated list of tags"),
    category_id: str = Form("22", description="YouTube category ID"),
    privacy_status: str = Form(
        "private",
        description="Privacy status: private | unlisted | public",
    ),
):
    """
    Receives a video + metadata from the form UI, uploads it to YouTube,
    and returns the video ID and URL.

    TODO: persist video_id / video_url to the database.
    """
    # ── 1. Validate ────────────────────────────────────────────────────────────
    validate_video(video)

    if privacy_status not in {"private", "unlisted", "public"}:
        raise HTTPException(
            status_code=422,
            detail="privacy_status must be 'private', 'unlisted', or 'public'.",
        )

    tags_list = [t.strip() for t in tags.split(",") if t.strip()] if tags else []

    logger.info(
        f"Received upload request | "
        f"filename={video.filename!r} | "
        f"title={title!r} | "
        f"privacy={privacy_status}"
    )

    # ── 2. Save video to a temp file ───────────────────────────────────────────
    suffix = Path(video.filename).suffix or ".mp4"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp_path = tmp.name
        content = await video.read()

        # Guard against absurdly large uploads
        if len(content) > MAX_FILE_SIZE_MB * 1024 * 1024:
            os.unlink(tmp_path)
            raise HTTPException(
                status_code=413,
                detail=f"File exceeds maximum allowed size of {MAX_FILE_SIZE_MB} MB.",
            )

        tmp.write(content)

    # ── 3. Upload to YouTube ───────────────────────────────────────────────────
    try:
        result = upload_video_to_youtube(
            file_path=tmp_path,
            title=title,
            description=description,
            tags=tags_list,
            category_id=category_id,
            privacy_status=privacy_status,
        )
    except Exception as exc:
        logger.error(f"YouTube upload failed: {exc}", exc_info=True)
        raise HTTPException(status_code=502, detail=f"YouTube upload failed: {exc}")
    finally:
        # Always remove the temp file, even on error
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
            logger.debug(f"Temp file removed: {tmp_path}")

    # ── 4. Log the full YouTube response ───────────────────────────────────────
    logger.info("=== YouTube Upload Response ===")
    logger.info(json.dumps(result["raw"], indent=2))
    logger.info(f"video_id  : {result['video_id']}")
    logger.info(f"video_url : {result['video_url']}")
    logger.info("================================")

    # TODO: store result["video_id"] and result["video_url"] in the database here
    # e.g. await db.videos.insert_one({ "video_id": result["video_id"], ... })

    return JSONResponse(
        status_code=200,
        content={
            "success": True,
            "video_id": result["video_id"],
            "video_url": result["video_url"],
            # Remove "raw" from the client response to keep it clean;
            # the full payload is already logged above.
        },
    )


# ── Health check ───────────────────────────────────────────────────────────────
@app.get("/health")
def health():
    return {"status": "ok"}