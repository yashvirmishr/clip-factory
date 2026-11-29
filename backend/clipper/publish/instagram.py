"""Instagram Reels adapter for the Instagram API with Instagram Login.

Publishing is a container flow: create a Reels container, upload the file (or
point at a public URL), wait for Meta to finish processing, then publish the
container. The adapter prefers the resumable upload endpoint so a local render
never needs to be hosted first; a public URL remains a fallback for accounts
whose app has the older permission setup.
"""

from __future__ import annotations

import time
from datetime import datetime
from typing import Any

import httpx

from .base import Progress, PublishError, PublishResult, RemotePost, UploadRequest

VERSION = "v23.0"
GRAPH = f"https://graph.instagram.com/{VERSION}"
RUPLOAD = f"https://rupload.facebook.com/ig-api-upload/{VERSION}"
POLL_LIMIT = 60
POLL_INTERVAL = 3.0
MEDIA_FIELDS = (
    "id,caption,permalink,timestamp,media_type,media_product_type,"
    "like_count,comments_count"
)
INSIGHT_METRICS = "plays,shares,saved"


def _retryable(status: int) -> bool:
    return status in (408, 429, 500, 502, 503, 504)


def _body(response: httpx.Response) -> dict:
    try:
        data = response.json()
    except Exception:  # noqa: BLE001
        return {}
    return data if isinstance(data, dict) else {}


def _error(response: httpx.Response, body: dict | None = None) -> PublishError:
    data = body if body is not None else _body(response)
    error = data.get("error") if isinstance(data.get("error"), dict) else {}
    message = str(error.get("error_user_msg") or error.get("message") or "")
    code = str(error.get("code", "") or "")
    if response.status_code == 401:
        message = "Instagram needs you to reconnect the account."
        code = "unauthorized"
    elif response.status_code == 403:
        message = message or "Instagram rejected this app permission."
        code = code or "forbidden"
    elif response.status_code == 429:
        message = message or "Instagram rate limit reached. The queue will retry later."
        code = "rate_limit"
    return PublishError(
        message or f"Instagram request failed ({response.status_code}).",
        code=code or f"http_{response.status_code}",
        status=response.status_code,
        retryable=_retryable(response.status_code),
    )


def _check(response: httpx.Response) -> dict:
    body = _body(response)
    if response.status_code >= 400 or body.get("error"):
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


def _epoch(value: Any) -> float:
    text = str(value or "").replace("Z", "+00:00")
    if not text:
        return 0.0
    try:
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        return 0.0


def _number(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _insight_value(item: dict) -> int:
    values = item.get("values")
    if isinstance(values, list) and values:
        first = values[0]
        if isinstance(first, dict):
            return _number(first.get("value"))
    total = item.get("total_value")
    if isinstance(total, dict):
        return _number(total.get("value"))
    return 0


class InstagramAdapter:
    platform = "instagram"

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

    def _ig_user(self, session, token: str) -> str:
        response = session.get(
            f"{GRAPH}/me",
            params={"fields": "user_id,username"},
            headers=self._headers(token),
        )
        body = _check(response)
        user_id = str(body.get("user_id") or body.get("id") or "")
        if not user_id:
            raise PublishError(
                "Instagram did not return a professional account id.",
                code="no_account_id",
            )
        return user_id

    def _poll(self, session, token: str, container: str, progress: Progress) -> None:
        for index in range(self._poll_limit):
            response = session.get(
                f"{GRAPH}/{container}",
                params={"fields": "status_code,status"},
                headers=self._headers(token),
            )
            body = _check(response)
            status = str(body.get("status_code", "") or "")
            if status in ("FINISHED", "PUBLISHED"):
                return
            if status in ("ERROR", "EXPIRED"):
                detail = str(body.get("status", "") or status)
                raise PublishError(
                    f"Instagram could not process the video: {detail}",
                    code="media_processing",
                )
            progress(
                "process",
                min(0.92, 0.8 + index * 0.005),
                f"Instagram is processing: {status or 'queued'}",
            )
            if index + 1 < self._poll_limit:
                time.sleep(self._poll_interval)
        raise PublishError(
            "Instagram did not finish processing the video in time.",
            code="media_timeout",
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
        try:
            progress("prepare", 0.03, "finding the Instagram account")
            ig_user = self._ig_user(session, access_token)
            data = {
                "media_type": "REELS",
                "caption": _caption(request),
                "share_to_feed": "true",
                "access_token": access_token,
            }
            public_url = str(request.public_url or "").strip()
            if public_url:
                data["video_url"] = public_url
            else:
                data["upload_type"] = "resumable"
            progress("prepare", 0.08, "creating an Instagram media container")
            response = session.post(f"{GRAPH}/{ig_user}/media", data=data)
            container = str(_check(response).get("id", "") or "")
            if not container:
                raise PublishError(
                    "Instagram did not return a container id.",
                    code="no_container",
                )

            if not public_url:
                progress("upload", 0.12, "uploading the rendered file")
                with path.open("rb") as handle:
                    response = session.post(
                        f"{RUPLOAD}/{container}",
                        headers={
                            "Authorization": f"OAuth {access_token}",
                            "offset": "0",
                            "file_size": str(size),
                            "Content-Type": "video/mp4",
                            "Content-Length": str(size),
                        },
                        content=handle,
                        timeout=300.0,
                    )
                if response.status_code >= 400:
                    raise _error(response)
                progress("upload", 0.72, "upload finished")

            progress("process", 0.8, "waiting for Instagram to process the video")
            self._poll(session, access_token, container, progress)

            progress("publish", 0.94, "publishing the Reel")
            response = session.post(
                f"{GRAPH}/{ig_user}/media_publish",
                data={"creation_id": container, "access_token": access_token},
            )
            media_id = str(_check(response).get("id", "") or "")
            if not media_id:
                raise PublishError(
                    "Instagram published the Reel but returned no media id.",
                    code="no_media_id",
                )

            url = ""
            try:
                detail = _check(
                    session.get(
                        f"{GRAPH}/{media_id}",
                        params={"fields": "permalink", "access_token": access_token},
                    )
                )
                url = str(detail.get("permalink", "") or "")
            except PublishError:
                # The Reel is live; a missing permalink is not a publish failure.
                url = ""
            progress("done", 1.0, "published")
            return PublishResult(
                platform_post_id=media_id,
                url=url,
                raw={"container_id": container},
            )
        finally:
            if owned:
                session.close()

    def _insights(self, session, token: str, media_id: str) -> dict:
        response = session.get(
            f"{GRAPH}/{media_id}/insights",
            params={
                "metric": INSIGHT_METRICS,
                "period": "lifetime",
                "access_token": token,
            },
        )
        if response.status_code >= 400:
            return {}
        body = _body(response)
        out: dict[str, int] = {}
        for item in body.get("data") or []:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name", "") or "")
            if name:
                out[name] = _insight_value(item)
        return out

    def fetch_posts(
        self,
        access_token: str,
        limit: int = 50,
        client: httpx.Client | None = None,
    ) -> list[RemotePost]:
        session = self._session(client)
        owned = client is None and self._client is None
        try:
            ig_user = self._ig_user(session, access_token)
            response = session.get(
                f"{GRAPH}/{ig_user}/media",
                params={
                    "fields": MEDIA_FIELDS,
                    "limit": max(1, min(limit, 50)),
                    "access_token": access_token,
                },
            )
            body = _check(response)
            result: list[RemotePost] = []
            for item in body.get("data") or []:
                if not isinstance(item, dict):
                    continue
                media_id = str(item.get("id", "") or "")
                if not media_id:
                    continue
                media_type = str(item.get("media_type", "") or "")
                product = str(item.get("media_product_type", "") or "")
                if media_type and media_type != "VIDEO" and product != "REELS":
                    continue
                metrics = self._insights(session, access_token, media_id)
                result.append(
                    RemotePost(
                        platform_post_id=media_id,
                        url=str(item.get("permalink", "") or ""),
                        published_at=_epoch(item.get("timestamp")),
                        caption=str(item.get("caption", "") or ""),
                        metrics={
                            "views": metrics.get("plays", 0),
                            "likes": _number(item.get("like_count")),
                            "comments": _number(item.get("comments_count")),
                            "shares": metrics.get("shares", 0),
                            "saves": metrics.get("saved", 0),
                        },
                        raw=item,
                    )
                )
            return result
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
            response = session.get(
                f"{GRAPH}/{post_id}",
                params={
                    "fields": "like_count,comments_count,permalink,timestamp,caption",
                    "access_token": access_token,
                },
            )
            item = _check(response)
            insights = self._insights(session, access_token, post_id)
            return {
                "views": insights.get("plays", 0),
                "likes": _number(item.get("like_count")),
                "comments": _number(item.get("comments_count")),
                "shares": insights.get("shares", 0),
                "saves": insights.get("saved", 0),
            }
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
                f"{GRAPH}/me",
                params={
                    "fields": "user_id,username,followers_count,follows_count,media_count,profile_picture_url",
                    "access_token": access_token,
                },
            )
            body = _check(response)
            return {
                "followers": _number(body.get("followers_count")),
                "following": _number(body.get("follows_count")),
                "posts": _number(body.get("media_count")),
                "avatar_url": str(body.get("profile_picture_url", "") or ""),
                "handle": str(body.get("username", "") or ""),
            }
        finally:
            if owned:
                session.close()
