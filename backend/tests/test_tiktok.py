from pathlib import Path

import httpx
import pytest

from clipper.publish import tiktok
from clipper.publish.base import PublishError, UploadRequest
from clipper.publish.limits import MediaInfo


class FakeSession:
    def __init__(self, posts=None, puts=None, gets=None):
        self.posts = list(posts or [])
        self.puts = list(puts or [])
        self.gets = list(gets or [])
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append(("post", url, kwargs))
        return self.posts.pop(0)

    def put(self, url, **kwargs):
        self.calls.append(("put", url, kwargs))
        return self.puts.pop(0)

    def get(self, url, **kwargs):
        self.calls.append(("get", url, kwargs))
        return self.gets.pop(0)

    def close(self):
        pass


def request(tmp_path, *, inbox=False, visibility="public"):
    path = Path(tmp_path) / "clip.mp4"
    path.write_bytes(b"video-bytes")
    return UploadRequest(
        account_id="acct",
        media_path=str(path),
        title="A clip",
        description="Watch this",
        tags=["clip"],
        visibility=visibility,
        media=MediaInfo(duration=30, width=1080, height=1920, size_bytes=11, has_audio=True, format="mp4"),
        extra={"inbox": inbox},
    )


def test_direct_post_initialises_uploads_and_polls(tmp_path):
    session = FakeSession(
        posts=[
            httpx.Response(200, json={"data": {"publish_id": "pub1", "upload_url": "https://upload.example/1"}}),
            httpx.Response(200, json={"data": {"status": "PROCESSING_DOWNLOAD"}}),
            httpx.Response(200, json={"data": {
                "status": "PUBLISH_COMPLETE",
                "publicaly_available_post_id": ["video1"],
                "share_url": "https://www.tiktok.com/@one/video/1",
            }}),
        ],
        puts=[httpx.Response(201, json={})],
    )
    adapter = tiktok.TikTokAdapter(session, poll_interval=0)
    result = adapter.upload(request(tmp_path), "token")
    assert result.platform_post_id == "video1"
    assert result.url == "https://www.tiktok.com/@one/video/1"
    assert result.creates_post is True
    init = session.calls[0]
    assert init[1] == tiktok.INIT_DIRECT
    assert init[2]["json"]["post_info"]["privacy_level"] == "PUBLIC_TO_EVERYONE"
    assert init[2]["json"]["post_info"]["title"] == "Watch this\n\n#clip"
    assert init[2]["json"]["source_info"]["video_size"] == 11
    upload = session.calls[1]
    assert upload[1] == "https://upload.example/1"
    assert upload[2]["headers"]["Content-Range"] == "bytes 0-10/11"


def test_inbox_handoff_does_not_create_a_post(tmp_path):
    session = FakeSession(
        posts=[
            httpx.Response(200, json={"data": {"publish_id": "pub2", "upload_url": "https://upload.example/2"}}),
            httpx.Response(200, json={"data": {"status": "SEND_TO_USER_INBOX"}}),
        ],
        puts=[httpx.Response(200, json={})],
    )
    adapter = tiktok.TikTokAdapter(session, poll_interval=0)
    result = adapter.upload(request(tmp_path, inbox=True), "token")
    assert result.status == "inbox"
    assert result.creates_post is False
    init = session.calls[0]
    assert init[1] == tiktok.INIT_INBOX
    assert "post_info" not in init[2]["json"]


def test_tiktok_auth_error_names_reconnect(tmp_path):
    session = FakeSession(posts=[httpx.Response(401, json={"error": {"code": "access_token_invalid"}})])
    with pytest.raises(PublishError) as excinfo:
        tiktok.TikTokAdapter(session).upload(request(tmp_path), "bad")
    assert excinfo.value.code == "unauthorized"
    assert "reconnect" in str(excinfo.value).lower()


def test_fetch_posts_returns_normalized_metrics():
    session = FakeSession(posts=[httpx.Response(200, json={"data": {"videos": [{
        "id": "video1",
        "title": "A clip",
        "video_description": "Watch this",
        "duration": 30,
        "share_url": "https://www.tiktok.com/@one/video/1",
        "create_time": 1_767_225_600,
        "like_count": 20,
        "comment_count": 3,
        "share_count": 2,
        "view_count": 1000,
    }]}})])
    posts = tiktok.TikTokAdapter(session).fetch_posts("token", limit=10)
    assert len(posts) == 1
    assert posts[0].platform_post_id == "video1"
    assert posts[0].metrics == {"views": 1000, "likes": 20, "comments": 3, "shares": 2}


def test_fetch_profile_reads_public_counts():
    session = FakeSession(gets=[httpx.Response(200, json={"data": {"user": {
        "open_id": "open1",
        "follower_count": 42,
        "following_count": 7,
        "likes_count": 99,
        "video_count": 9,
    }}})])
    assert tiktok.TikTokAdapter(session).fetch_profile("token") == {
        "followers": 42,
        "following": 7,
        "posts": 9,
        "likes": 99,
        "avatar_url": "",
    }
