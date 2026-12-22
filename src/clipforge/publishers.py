"""Optional publishing through official platform APIs.

Manual publishing requires CLI confirmation; autopilot only publishes after explicit one-time configuration.
"""
from __future__ import annotations
import os
import time
from pathlib import Path
from urllib.parse import quote
from clipforge.instagram_auth import instagram_credentials

class SafeBeforePublishError(RuntimeError):
    """A failure where no remote platform publishing API was called.

    Do not use this for network timeouts after starting a YouTube upload or
    after creating an Instagram media container; those outcomes are ambiguous.
    """


YOUTUBE_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]


def _youtube_service(*, interactive: bool):
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
    except ImportError as exc:
        raise RuntimeError("Install: pip install -e '.[youtube]'") from exc
    client_file = Path(os.getenv("YOUTUBE_CLIENT_SECRETS", "client_secrets.json"))
    token_file = Path(os.getenv("YOUTUBE_TOKEN_FILE", ".youtube_token.json"))
    creds = None
    if token_file.is_file():
        creds = Credentials.from_authorized_user_file(str(token_file), scopes=YOUTUBE_SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not interactive:
                raise RuntimeError("YouTube OAuth missing or unauthorized; run clipforge youtube-auth")
            if not client_file.is_file():
                raise RuntimeError(f"Missing OAuth client file: {client_file}")
            creds = InstalledAppFlow.from_client_secrets_file(str(client_file), YOUTUBE_SCOPES).run_local_server(port=0)
        token_file.parent.mkdir(parents=True, exist_ok=True)
        token_file.write_text(creds.to_json(), encoding="utf-8")
        token_file.chmod(0o600)
    return build("youtube", "v3", credentials=creds)


def check_youtube_channel(service=None) -> dict[str, str]:
    """Return actual connected destination; never assume a Google login is the clipper channel."""
    service = service or _youtube_service(interactive=False)
    result = service.channels().list(part="id,snippet", mine=True).execute()
    items = result.get("items", [])
    if len(items) != 1:
        raise RuntimeError("Expected one connected YouTube channel; check Google OAuth authorization")
    channel_id = str(items[0]["id"])
    expected = os.getenv("YOUTUBE_TARGET_CHANNEL_ID", "").strip()
    if expected and expected != channel_id:
        raise RuntimeError(f"Wrong YouTube destination: authorized {channel_id}, configured target {expected}")
    return {"id": channel_id, "title": items[0].get("snippet", {}).get("title", "")}



def publish_youtube(video: Path, title: str, description: str, privacy: str = "private", *, interactive: bool = True) -> str:
    try:
        from googleapiclient.http import MediaFileUpload
    except ImportError as exc:
        raise RuntimeError("Install: pip install -e '.[youtube]'") from exc
    if privacy not in ("private", "unlisted", "public"):
        raise ValueError("Invalid privacy setting")
    service = _youtube_service(interactive=interactive)
    check_youtube_channel(service)  # Fail before upload if target mismatch.
    payload = {
        "snippet": {"title": title[:100], "description": description[:5000], "categoryId": "22"},
        "status": {"privacyStatus": privacy},
    }
    upload = MediaFileUpload(str(video), mimetype="video/mp4", chunksize=5*1024*1024, resumable=True)
    request = service.videos().insert(part="snippet,status", body=payload, media_body=upload)
    response = None
    while response is None:
        _, response = request.next_chunk()
    return str(response["id"])


def upload_public_s3(video: Path) -> str:
    """Upload to a configured S3/R2 bucket with a separately enabled public domain."""
    try:
        import boto3
    except ImportError as exc:
        raise RuntimeError("Install: pip install -e '.[instagram]'") from exc
    bucket = os.getenv("S3_BUCKET")
    base = os.getenv("S3_PUBLIC_BASE_URL", "").rstrip("/")
    endpoint = os.getenv("S3_ENDPOINT_URL")
    if not bucket or not base:
        raise RuntimeError("S3_BUCKET and S3_PUBLIC_BASE_URL must be configured")
    import uuid
    key = f"clipforge/{uuid.uuid4().hex}/{video.name}"
    client = boto3.client("s3", endpoint_url=endpoint or None)
    client.upload_file(str(video), bucket, key, ExtraArgs={"ContentType": "video/mp4"})
    return f"{base}/{quote(key, safe='/')}"


def publish_instagram(public_url: str, caption: str, *, wait_seconds: int = 240) -> str:
    """Instagram API with Instagram Login for professional accounts (Graph v27 default)."""
    try:
        import requests
    except ImportError as exc:
        raise RuntimeError("Install: pip install -e '.[instagram]'") from exc
    user_id, access_token = instagram_credentials(auto_refresh=True)
    target = os.getenv('INSTAGRAM_TARGET_USER_ID', '').strip()
    if target and target != user_id:
        raise RuntimeError(f'Wrong Instagram destination: connected ID {user_id}, configured target {target}')
    version = os.getenv("INSTAGRAM_GRAPH_VERSION", "v27.0")
    if not public_url.startswith("https://"):
        raise ValueError("Instagram must fetch a publicly accessible HTTPS video_url")
    base = f"https://graph.instagram.com/{version}"
    session = requests.Session()

    def req(method, path, **kwargs):
        try:
            response = session.request(method, f"{base}/{path}", timeout=35, **kwargs)
            response.raise_for_status()
            data = response.json()
            if "error" in data:
                raise RuntimeError(f"Instagram API error: {data['error'].get('message', 'Unknown error')}")
            return data
        except requests.HTTPError as exc:
            raise RuntimeError(f"Instagram API HTTP error: {exc.response.text[:600]}") from exc

    # Publish workflow: create container -> await FINISHED -> publish container.
    container = req("POST", f"{user_id}/media", data={
        "media_type": "REELS", "video_url": public_url,
        "caption": caption[:2200], "access_token": access_token,
    })
    container_id = container["id"]
    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        status = req("GET", container_id, params={
            "fields": "status_code,status", "access_token": access_token,
        })
        state = status.get("status_code", "")
        if state == "FINISHED":
            break
        if state in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram video processing failed: {status}")
        time.sleep(8)
    else:
        raise TimeoutError("Instagram is still processing. Container was created but NOT published; check its status before retrying.")
    post = req("POST", f"{user_id}/media_publish", data={
        "creation_id": container_id, "access_token": access_token,
    })
    return str(post["id"])


def authorize_youtube() -> str:
    """Interactive OAuth for both upload and identity verification scopes."""
    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError as exc:
        raise RuntimeError("Install: pip install -e '.[youtube]'") from exc
    client_file = Path(os.getenv("YOUTUBE_CLIENT_SECRETS", "client_secrets.json"))
    token_file = Path(os.getenv("YOUTUBE_TOKEN_FILE", ".youtube_token.json"))
    if not client_file.is_file():
        raise RuntimeError(f"Missing OAuth client secrets: {client_file}")
    creds = InstalledAppFlow.from_client_secrets_file(str(client_file), YOUTUBE_SCOPES).run_local_server(port=0)
    token_file.parent.mkdir(parents=True, exist_ok=True)
    token_file.write_text(creds.to_json(), encoding="utf-8")
    token_file.chmod(0o600)
    return str(token_file.resolve())
