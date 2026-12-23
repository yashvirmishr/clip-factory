"""The browsing copy: never serve or trust a half-written preview."""

import subprocess

import pytest

from clipper import demo, service
from clipper.config import SETTINGS


@pytest.fixture(scope="module")
def demo_file():
    return demo.generate(SETTINGS.media_dir() / "proxy", seconds=3)


def test_truncated_preview_is_not_playable(clean_db, demo_file):
    """A killed encode leaves frames but no index; the player must not get it."""
    source = service.ingest(demo_file, "Proxy")
    out = service.proxy_path_for(source)
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(demo_file),
         "-t", "1", "-c", "copy", "-movflags", "+faststart", "-f", "mp4", str(out)],
        check=False,
    )
    head = out.read_bytes()[:32]
    out.write_bytes(head + b"\x00" * 32_768)
    assert service.proxy_playable(out) is False


def test_build_proxy_replaces_a_broken_file(clean_db, demo_file):
    source = service.ingest(demo_file, "Proxy")
    out = service.proxy_path_for(source)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(b"\x00" * 40_000)
    built = service.build_proxy(source)
    assert service.proxy_playable(built) is True
    assert not out.with_suffix(".part.mp4").exists()
