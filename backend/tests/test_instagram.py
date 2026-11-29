from pathlib import Path

import httpx
import pytest

from clipper.publish import instagram
from clipper.publish.base import PublishError, UploadRequest
from clipper.publish.limits import MediaInfo


class FakeSession:
    def __init__(self, posts=None, gets=None):
        self.posts = list(posts or [])
        self.gets = list(gets or [])
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append(("post", url, kwargs))
        return self.posts.pop(0)

    def get(self, url, **kwargs):
        self.calls.append(("get", url, kwargs))
        return self.gets.pop(0)

    def close(self):
        pass


def request(tmp_path, *, public_url=""):
    path = Path(tmp_path) / "clip.mp4"
    path.write_bytes(b"video-bytes")
    return UploadRequest(
        account_id="acct",
        media_path=str(path),
        title="A clip",
        description="Watch this",
        tags=["clip"],
        visibility="public",
        public_url=public_url,
        media=MediaInfo(duration=30, width=1080, height=1920, size_bytes=11, has_audio=True, format="mp4"),
    )


def test_reel_is_uploaded_resumably_and_published(tmp_path):
    session = FakeSession(
        posts=[
            httpx.Response(200, json={"id": "container1"}),
            httpx.Response(200, json={"success": True}),
            httpx.Response(200, json={"id": "media1"}),
        ],
        gets=[
            httpx.Response(200, json={"user_id": "ig1", "username": "one"}),
            httpx.Response(200, json={"status_code": "IN_PROGRESS"}),
            httpx.Response(200, json={"status_code": "FINISHED"}),
            httpx.Response(200, json={"permalink": "https://www.instagram.com/reel/x"}),
        ],
    )
    adapter = instagram.InstagramAdapter(session, poll_interval=0)
    result = adapter.upload(request(tmp_path), "token")
    assert result.platform_post_id == "media1"
    assert result.url == "https://www.instagram.com/reel/x"
    assert result.creates_post is True
    assert session.calls[1][1].endswith("/ig1/media")
    assert session.calls[1][2]["data"]["upload_type"] == "resumable"
    upload = session.calls[2]
    assert upload[1].endswith("/container1")
    assert upload[2]["headers"]["Authorization"] == "OAuth token"
    assert upload[2]["headers"]["file_size"] == "11"
    publish = next(call for call in session.calls if call[1].endswith("/ig1/media_publish"))
    assert publish[2]["data"]["creation_id"] == "container1"


def test_public_url_skips_the_resumable_upload(tmp_path):
    session = FakeSession(
        posts=[
            httpx.Response(200, json={"id": "container1"}),
            httpx.Response(200, json={"id": "media1"}),
        ],
        gets=[
            httpx.Response(200, json={"user_id": "ig1"}),
            httpx.Response(200, json={"status_code": "FINISHED"}),
            httpx.Response(200, json={"permalink": "https://www.instagram.com/reel/x"}),
        ],
    )
    adapter = instagram.InstagramAdapter(session, poll_interval=0)
    result = adapter.upload(request(tmp_path, public_url="https://cdn.example/clip.mp4"), "token")
    assert result.platform_post_id == "media1"
    assert session.calls[1][2]["data"]["video_url"] == "https://cdn.example/clip.mp4"
    assert "upload_type" not in session.calls[1][2]["data"]
    assert not any(call[0] == "post" and "ig-api-upload" in call[1] for call in session.calls)


def test_media_processing_error_stops_the_job(tmp_path):
    session = FakeSession(
        posts=[
            httpx.Response(200, json={"id": "container1"}),
            httpx.Response(200, json={"success": True}),
        ],
        gets=[
            httpx.Response(200, json={"user_id": "ig1"}),
            httpx.Response(200, json={"status_code": "ERROR", "status": "Unsupported video"}),
        ],
    )
    adapter = instagram.InstagramAdapter(session, poll_interval=0)
    with pytest.raises(PublishError) as excinfo:
        adapter.upload(request(tmp_path), "token")
    assert excinfo.value.code == "media_processing"
    assert excinfo.value.retryable is False


def test_fetch_posts_skips_images_and_reads_insights():
    session = FakeSession(gets=[
        httpx.Response(200, json={"user_id": "ig1"}),
        httpx.Response(200, json={"data": [
            {
                "id": "media1",
                "caption": "A clip",
                "permalink": "https://www.instagram.com/reel/x",
                "timestamp": "2026-01-01T00:00:00+0000",
                "media_type": "VIDEO",
                "media_product_type": "REELS",
                "like_count": 20,
                "comments_count": 3,
            },
            {"id": "photo1", "media_type": "IMAGE", "like_count": 5},
        ]}),
        httpx.Response(200, json={"data": [
            {"name": "plays", "values": [{"value": 1000}]},
            {"name": "shares", "values": [{"value": 2}]},
            {"name": "saved", "values": [{"value": 4}]},
        ]}),
    ])
    posts = instagram.InstagramAdapter(session).fetch_posts("token", limit=10)
    assert len(posts) == 1
    assert posts[0].platform_post_id == "media1"
    assert posts[0].metrics == {"views": 1000, "likes": 20, "comments": 3, "shares": 2, "saves": 4}


def test_fetch_profile_reads_public_counts():
    session = FakeSession(gets=[httpx.Response(200, json={
        "user_id": "ig1",
        "username": "one",
        "followers_count": 42,
        "follows_count": 7,
        "media_count": 9,
    })])
    assert instagram.InstagramAdapter(session).fetch_profile("token") == {
        "followers": 42,
        "following": 7,
        "posts": 9,
        "avatar_url": "",
        "handle": "one",
    }
