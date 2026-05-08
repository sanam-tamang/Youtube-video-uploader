import os
import logging
import tempfile
from pathlib import Path

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from googleapiclient.errors import HttpError

logger = logging.getLogger(__name__)

# Scopes required to upload videos
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]

TOKEN_FILE = os.getenv("YOUTUBE_TOKEN_FILE", "token.json")
CLIENT_SECRETS_FILE = os.getenv("YOUTUBE_CLIENT_SECRETS_FILE", "client_secrets.json")


def get_authenticated_service():
    """
    Returns an authenticated YouTube service object.
    On first run it will open a browser for OAuth consent.
    After that the token is cached in token.json.
    """
    creds = None

    if os.path.exists(TOKEN_FILE):
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)

    # Refresh or re-authorise if needed
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(CLIENT_SECRETS_FILE, SCOPES)
            # Port 8090 avoids collision with uvicorn on 8080.
            # open_browser=True works on macOS/Linux desktop; set False on headless servers.
            creds = flow.run_local_server(port=8090, open_browser=True)

        # Save token for next run
        with open(TOKEN_FILE, "w") as token:
            token.write(creds.to_json())

    return build("youtube", "v3", credentials=creds)


def upload_video_to_youtube(
    file_path: str,
    title: str,
    description: str = "",
    tags: list[str] = None,
    category_id: str = "22",        # 22 = People & Blogs (change as needed)
    privacy_status: str = "private", # "private" | "unlisted" | "public"
) -> dict:
    """
    Uploads a video file to YouTube and returns the full API response.

    Args:
        file_path:      Absolute path to the video file on disk.
        title:          Video title.
        description:    Video description.
        tags:           List of tag strings.
        category_id:    YouTube category ID (default: People & Blogs).
        privacy_status: "private", "unlisted", or "public".

    Returns:
        dict with at minimum:
            {
                "video_id":  "abc123",
                "video_url": "https://www.youtube.com/watch?v=abc123",
                "raw":       { ...full YouTube API response... }
            }
    """
    if tags is None:
        tags = []

    youtube = get_authenticated_service()

    body = {
        "snippet": {
            "title": title,
            "description": description,
            "tags": tags,
            "categoryId": category_id,
        },
        "status": {
            "privacyStatus": privacy_status,
        },
    }

    media = MediaFileUpload(
        file_path,
        chunksize=10 * 1024 * 1024,  # 10 MB chunks
        resumable=True,
    )

    logger.info(f"Starting YouTube upload | title={title!r} | file={file_path}")

    try:
        request = youtube.videos().insert(
            part=",".join(body.keys()),
            body=body,
            media_body=media,
        )

        response = None
        while response is None:
            status, response = request.next_chunk()
            if status:
                pct = int(status.progress() * 100)
                logger.info(f"Upload progress: {pct}%")

        video_id = response["id"]
        video_url = f"https://www.youtube.com/watch?v={video_id}"

        result = {
            "video_id": video_id,
            "video_url": video_url,
            "raw": response,
        }

        logger.info(f"Upload complete | video_id={video_id} | url={video_url}")
        return result

    except HttpError as e:
        logger.error(f"YouTube API error: {e.status_code} – {e.error_details}")
        raise