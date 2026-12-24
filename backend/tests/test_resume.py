import time

import pytest

from clipper import demo, service
from clipper.config import SETTINGS
from clipper.render import RenderError


@pytest.fixture
def source(clean_db):
    path = demo.generate(SETTINGS.media_dir(), seconds=45)
    return service.ingest(path, "Resume fixture")


def test_analysis_resume_skips_completed_llm_judgements(source, monkeypatch):
    shortlists = {}

    original_build_shortlist = service.build_shortlist

    def tracking_build_shortlist(candidates, budget):
        result = original_build_shortlist(candidates, budget)
        shortlists["ids"] = [candidate.id for candidate in result]
        return result

    monkeypatch.setattr(service, "build_shortlist", tracking_build_shortlist)

    class BoomScorer:
        calls = 0

        @property
        def name(self):
            return "boom"

        def score(self, text, start, end, features, exemplars, profile):
            BoomScorer.calls += 1
            if BoomScorer.calls == 2:
                raise RuntimeError("boom")
            from clipper.llm.scorer import HeuristicScorer

            return HeuristicScorer().score(text, start, end, features, exemplars, profile)

    monkeypatch.setattr(service, "resolve_scorer", lambda url: BoomScorer())

    with pytest.raises(RuntimeError, match="boom"):
        service.analyze(source, limit=4, force=True, progress=lambda *args, **kwargs: None)

    checkpoint = service.artifacts_for(source.id) / "analysis-checkpoint.json"
    assert checkpoint.exists()
    assert BoomScorer.calls == 2

    class CountingScorer:
        calls = 0

        @property
        def name(self):
            return "counting"

        def score(self, text, start, end, features, exemplars, profile):
            CountingScorer.calls += 1
            from clipper.llm.scorer import HeuristicScorer

            return HeuristicScorer().score(text, start, end, features, exemplars, profile)

    monkeypatch.setattr(service, "resolve_scorer", lambda url: CountingScorer())
    result = service.analyze(source, limit=4, force=True, progress=lambda *args, **kwargs: None)

    assert result.candidates
    expected = len(shortlists["ids"]) - 1
    assert CountingScorer.calls == expected
    assert not checkpoint.exists()


def test_startup_resumes_interrupted_analyze_job(clean_db):
    import time

    from fastapi.testclient import TestClient

    from clipper import db
    from clipper.api import app

    path = demo.generate(SETTINGS.media_dir(), seconds=20)
    interrupted_source = service.ingest(path, "Interrupted analysis")
    job_id = "interrupted-analyze-job"
    db.save_job(
        {
            "id": job_id,
            "kind": "analyze",
            "status": "running",
            "stage": "score",
            "pct": 0.5,
            "detail": "interrupted",
            "error": "",
            "lane": "compute",
            "timings": {},
            "facts": [],
            "payload": {
                "kind": "analyze",
                "source_id": interrupted_source.id,
                "subtitle_path": None,
                "chat_path": None,
                "limit": 4,
                "force": True,
                "language": "auto",
                "translate": False,
            },
            "created_at": time.time(),
            "updated_at": time.time(),
        }
    )

    with TestClient(app) as client:
        for _ in range(200):
            response = client.get(f"/api/jobs/{job_id}")
            if response.status_code == 200 and response.json().get("status") in {
                "done",
                "error",
                "cancelled",
            }:
                break
            time.sleep(0.1)
        final = client.get(f"/api/jobs/{job_id}").json()

    assert final["status"] == "done", final.get("error")
    assert db.get_analysis(interrupted_source.id) is not None


def test_render_resume_skips_finished_segments(source, monkeypatch):
    from clipper import render as render_module
    from clipper.render import render_clip

    result = service.analyze(source, limit=1, force=True, progress=lambda *args, **kwargs: None)
    clip = next(candidate for candidate in result.candidates if candidate.rank)

    calls = {"count": 0}
    original_run = render_module._run_ffmpeg

    def failing_run(args, cwd):
        calls["count"] += 1
        if calls["count"] == 2:
            raise RuntimeError("boom")
        return original_run(args, cwd)

    monkeypatch.setattr(render_module, "_run_ffmpeg", failing_run)
    with pytest.raises(RuntimeError, match="boom"):
        render_clip(source, clip, preset_key="hormozi", framing="blur", force=True)

    work = SETTINGS.data_dir / "renders" / clip.id
    resume_dirs = list(work.glob(".resume-*"))
    assert resume_dirs
    assert (resume_dirs[0] / "seg-000.mp4").exists()

    calls["count"] = 0

    def counting_run(args, cwd):
        calls["count"] += 1
        return original_run(args, cwd)

    monkeypatch.setattr(render_module, "_run_ffmpeg", counting_run)
    output = render_clip(source, clip, preset_key="hormozi", framing="blur", force=True)

    rendered = SETTINGS.data_dir / "renders" / output["filename"]
    assert rendered.exists()
    assert rendered.stat().st_size > 10_000
    from clipper.render import _segments_for

    total_segments = len(_segments_for(clip.end - clip.start))
    # Every unfinished segment plus the final mux.
    assert calls["count"] == (total_segments - 1) + 1
