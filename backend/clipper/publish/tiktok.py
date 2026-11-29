"""TikTok Content Posting API adapter: direct post, inbox upload, metrics.

TikTok splits publishing into two paths. A Direct Post publishes immediately
and needs an audited developer app for any audience other than private. Before
approval, an app can still send the finished file to the user's TikTok inbox,
where they complete the post by hand. Both paths use the same init/upload/status
sequence, so the adapter keeps them in one place and reports the difference in
the result instead of pretending an inbox upload is a published post.
"""

from __future__ import annotations

import math
import time

import httpx

from .base import Progress, PublishError, PublishResult, RemotePost, UploadRequest

API = "https://open.tiktokapis.com/v2"
INIT_DIRECT = f"{API}/post/publish/video/init/"
INIT_INBOX = f"{API}/post/publish/inbox/video/init/"
STATUS = f"{API}/post/publish/status/fetch/"
VIDEO_LIST = f"{API}/video/list/"
VIDEO_QUERY = f"{API}/video/query/"
USER_INFO = f"{API}/user/info/"

CHUNK_SIZE = 10 * 1024 * 1024
MAX_CHUNKS = 1000
POLL_LIMIT = 60
POLL_INTERVAL = 3.0
FIELDS = (
    "id,title,video_description,duration,cover_image_url,share_url,create_time,"
    "like_count,comment_count,share_count,view_count"
)
PRIVACY = {
    "public": "PUBLIC_TO_EVERYONE",
    "friends": "MUTUAL_FOLLOW_FRIENDS",
    "private": "SELF_ONLY",
}


def _retryable(status: int) -> bool:
    return status in (408, 429, 500, 502, 503, 504)


def _body(response: httpx.Response) -> dict:
    try:
        data = response.json()
    except Exception:  # noqa: BLE001 - a gateway can return HTML
        return {}
    return data if isinstance(data, dict) else {}


def _error(response: httpx.Response, body: dict | None = None) -> PublishError:
    data = body if body is not None else _body(response)
    error = data.get("error") if isinstance(data.get("error"), dict) else {}
    message = str(error.get("message", "") or "")
    code = str(error.get("code", "") or "")
    if response.status_code == 401:
        message = "TikTok needs you to reconnect the account."
        code = "unauthorized"
    elif response.status_code == 403:
        message = message or "TikTok rejected this app permission."
        code = code or "forbidden"
    elif response.status_code == 429:
        message = message or "TikTok rate limit reached. The queue will retry later."
        code = "rate_limit"
    return PublishError(
        message or f"TikTok request failed ({response.status_code}).",
        code=code or f"http_{response.status_code}",
        status=response.status_code,
        retryable=_retryable(response.status_code),
    )


def _check(response: httpx.Response) -> dict:
    body = _body(response)
    error = body.get("error") if isinstance(body.get("error"), dict) else {}
    code = str(error.get("code", "") or "")
    if response.status_code >= 400 or (code and code != "ok"):
        raise _error(response, body)
    return body


def _caption(request: UploadRequest) -> str:
    text = request.description or request.title or ""
    tags = " ".join(
        str(tag) if str(tag).startswith("#") else f"#{tag}" for tag in request.tags
    )
    if tags:
        text = "\n\n".join(part for part in (text, tags) if part).strip()
    return text[:2200]


def _chunk_size(size: int) -> int:
    if size <= CHUNK_SIZE:
        return size
    chunks = math.ceil(size / CHUNK_SIZE)
    if chunks <= MAX_CHUNKS:
        return CHUNK_SIZE
    # Keep the chunk count legal while staying on a 64 KB boundary, which is
    # what TikTok requires for a multi-chunk upload.
    return max(5 * 1024 * 1024, math.ceil(size / MAX_CHUNKS / 65536) * 65536)


def _metrics(item: dict) -> dict:
    def number(key: str) -> int:
        try:
            return int(item.get(key) or 0)
        except (TypeError, ValueError):
            return 0

    return {
        "views": number("view_count"),
        "likes": number("like_count"),
        "comments": number("comment_count"),
        "shares": number("share_count"),
    }


class TikTokAdapter:
    platform = "tiktok"

    def __init__(
        self,
        client: httpx.Client | None = None,
        *,
        poll_interval: float = POLL_INTERVAL,
        poll_limit: int = POLL_LIMIT,
    ) -> None:
        self._client = client
        self._poll_interval = poll_interval
        self._poll_limit = poll_limit

    def _session(self, client: httpx.Client | None = None) -> httpx.Client:
        return client or self._client or httpx.Client(timeout=120.0)

    @staticmethod
    def _headers(token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    def _poll(self, session, headers: dict, publish_id: str, progress: Progress) -> dict:
        for index in range(self._poll_limit):
            response = session.post(
                STATUS,
                json={"publish_id": publish_id},
                headers=headers,
            )
            body = _check(response)
            data = body.get("data") if isinstance(body.get("data"), dict) else {}
            status = str(data.get("status", "") or "")
            if status in ("PUBLISH_COMPLETE", "SEND_TO_USER_INBOX"):
                return data
            if status == "FAILED":
                reason = str(data.get("fail_reason", "") or "unknown error")
                raise PublishError(
                    f"TikTok could not publish the video: {reason}",
                    code="publish_failed",
                )
            progress(
                "process",
                min(0.98, 0.9 + index * 0.002),
                f"TikTok is processing: {status or 'queued'}",
            )
            if index + 1 < self._poll_limit:
                time.sleep(self._poll_interval)
        raise PublishError(
            "TikTok did not finish processing the video in time.",
            code="publish_timeout",
            retryable=True,
        )

    def upload(
        self,
        request: UploadRequest,
        access_token: str,
        progress: Progress | None = None,
        client: httpx.Client | None = None,
    ) -> PublishResult:
        progress = progress or (lambda stage, pct, detail="": None)
        path = request.path
        if not path.exists() or not path.is_file():
            raise PublishError(f"Rendered file not found: {path}", code="missing_file")
        size = path.stat().st_size
        if size <= 0:
            raise PublishError("The rendered file is empty.", code="empty_file")

        session = self._session(client)
        owned = client is None and self._client is None
        headers = self._headers(access_token)
        inbox = bool(request.extra.get("inbox"))
        chunk = _chunk_size(size)
        chunks = math.ceil(size / chunk)
        source = {
            "source": "FILE_UPLOAD",
            "video_size": size,
            "chunk_size": chunk,
            "total_chunk_count": chunks,
        }
        init_body: dict = {"source_info": source}
        if not inbox:
            init_body["post_info"] = {
                "title": _caption(request),
                "privacy_level": PRIVACY.get(request.visibility, "SELF_ONLY"),
                "disable_duet": False,
                "disable_comment": False,
                "disable_stitch": False,
            }

        try:
            progress("prepare", 0.02, "creating a TikTok upload")
            init = session.post(
                INIT_INBOX if inbox else INIT_DIRECT,
                json=init_body,
                headers={**headers, "Content-Type": "application/json"},
            )
            init_data = _check(init).get("data") or {}
            publish_id = str(init_data.get("publish_id", "") or "")
            upload_url = str(init_data.get("upload_url", "") or "")
            if not publish_id or not upload_url:
                raise PublishError(
                    "TikTok did not return an upload session.",
                    code="no_upload_session",
                )

            with path.open("rb") as handle:
                for index in range(chunks):
                    offset = index * chunk
                    data = handle.read(chunk)
                    if not data:
                        break
                    end = offset + len(data) - 1
                    response = session.put(
                        upload_url,
                        headers={
                            "Content-Type": "video/mp4",
                            "Content-Length": str(len(data)),
                            "Content-Range": f"bytes {offset}-{end}/{size}",
                        },
                        content=data,
                        timeout=300.0,
                    )
                    if response.status_code >= 400:
                        raise _error(response)
                    progress(
                        "upload",
                        min(0.88, 0.1 + 0.78 * (index + 1) / chunks),
                        f"{(offset + len(data)) / size * 100:.0f}% uploaded",
                    )

            progress("process", 0.9, "waiting for TikTok to process the video")
            status = self._poll(session, headers, publish_id, progress)
            state = str(status.get("status", "") or "")
            if state == "SEND_TO_USER_INBOX":
                progress("done", 1.0, "sent to the TikTok inbox")
                return PublishResult(
                    platform_post_id=publish_id,
                    status="inbox",
                    creates_post=False,
                    raw={"publish_id": publish_id, "status": state},
                )

            ids = (
                status.get("publicaly_available_post_id")
                or status.get("publicly_available_post_id")
                or []
            )
            post_id = str(ids[0]) if isinstance(ids, list) and ids else ""
            post_id = post_id or str(status.get("post_id", "") or "") or publish_id
            progress("done", 1.0, "published")
            return PublishResult(
                platform_post_id=post_id,
                url=str(status.get("share_url", "") or ""),
                raw={"publish_id": publish_id, "status": state, "post_id": post_id},
            )
        finally:
            if owned:
                session.close()

    def fetch_posts(
        self,
        access_token: str,
        limit: int = 50,
        client: httpx.Client | None = None,
    ) -> list[RemotePost]:
        session = self._session(client)
        owned = client is None and self._client is None
        try:
            response = session.post(
                VIDEO_LIST,
                params={"fields": FIELDS},
                json={"max_count": max(1, min(limit, 20))},
                headers={**self._headers(access_token), "Content-Type": "application/json"},
            )
            body = _check(response)
            items = (body.get("data") or {}).get("videos") or []
            return [
                RemotePost(
                    platform_post_id=str(item.get("id", "")),
                    url=str(item.get("share_url", "") or ""),
                    published_at=float(item.get("create_time") or 0),
                    title=str(item.get("title", "") or ""),
                    caption=str(item.get("video_description", "") or ""),
                    duration_s=float(item.get("duration") or 0),
                    metrics=_metrics(item),
                    raw=item,
                )
                for item in items
                if item.get("id")
            ]
        finally:
            if owned:
                session.close()

    def fetch_metrics(
        self,
        access_token: str,
        post_id: str,
        client: httpx.Client | None = None,
    ) -> dict:
        session = self._session(client)
        owned = client is None and self._client is None
        try:
            response = session.post(
                VIDEO_QUERY,
                params={"fields": FIELDS},
                json={"filters": {"video_ids": [post_id]}},
                headers={**self._headers(access_token), "Content-Type": "application/json"},
            )
            body = _check(response)
            items = (body.get("data") or {}).get("videos") or []
            if not items:
                raise PublishError("TikTok did not return that video.", code="not_found")
            return _metrics(items[0])
        finally:
            if owned:
                session.close()

    def fetch_profile(
        self,
        access_token: str,
        client: httpx.Client | None = None,
    ) -> dict:
        session = self._session(client)
        owned = client is None and self._client is None
        try:
            response = session.get(
                USER_INFO,
                params={
                    "fields": (
                        "open_id,display_name,avatar_url,follower_count,"
                        "following_count,likes_count,video_count"
                    )
                },
                headers=self._headers(access_token),
            )
            body = _check(response)
            user = (body.get("data") or {}).get("user") or {}
            return {
                "followers": int(user.get("follower_count") or 0),
                "following": int(user.get("following_count") or 0),
                "posts": int(user.get("video_count") or 0),
                "likes": int(user.get("likes_count") or 0),
                "avatar_url": str(user.get("avatar_url", "") or ""),
            }
        finally:
            if owned:
                session.close()
