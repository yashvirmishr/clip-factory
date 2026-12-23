"""The pre-flight runtime estimate.

These pin the properties that make the estimate trustworthy rather than the
exact seconds: it must scale with duration, respond to model size and thread
count, drop when the transcript is warm, and always report a band that contains
its own point estimate.

The band is the point. Measured throughput on one real VOD ranged from 6.5x to
31.8x realtime depending on speech density, so any single number is a lie; what
can be promised is the interval.
"""

from __future__ import annotations

import pytest

from clipper import estimate


def run(**kwargs):
    base = dict(cores=16, model_name="ggml-small.bin")
    base.update(kwargs)
    return estimate.estimate(base.pop("duration_s", 3600.0), **base)


def test_longer_sources_take_longer():
    short = run(duration_s=600)["seconds"]
    long = run(duration_s=7200)["seconds"]
    assert long > short * 6


def test_bigger_models_cost_more():
    base = run(model_name="ggml-base.bin")["seconds"]
    small = run(model_name="ggml-small.bin")["seconds"]
    medium = run(model_name="ggml-medium.bin")["seconds"]
    assert base < small < medium


def test_fewer_cores_are_slower():
    fast = run(cores=16)["seconds"]
    slow = run(cores=6)["seconds"]
    assert slow > fast


def test_cached_transcript_is_much_faster():
    cold = run()["seconds"]
    warm = run(transcript_cached=True)["seconds"]
    # Not free: audio extraction and windowing still run over the whole file.
    assert warm < cold / 2


def test_silent_source_skips_transcription():
    silent = run(has_audio=False)["seconds"]
    loud = run(has_audio=True)["seconds"]
    assert silent < loud


def test_band_contains_the_point_estimate():
    result = run(duration_s=10009.7)
    assert result["low"] <= result["seconds"] <= result["high"]


def test_band_spans_the_measured_density_range():
    """The high end must absorb the slowest chunk actually observed.

    On the reference VOD a dense 720 s chunk ran at 6.5x realtime. A two-hour
    source priced at the light-speed ceiling would under-promise by ~5x, which
    is the failure this band exists to prevent.
    """
    result = run(duration_s=7200)
    fastest = result["low"]
    slowest = result["high"]
    assert slowest > fastest * 2.5


def test_stub_backend_is_almost_free():
    stub = run(asr_backend="stub")["seconds"]
    real = run()["seconds"]
    assert stub < real / 2


def test_unknown_model_falls_back_to_small_not_zero():
    unknown = run(model_name="mystery.bin")["seconds"]
    small = run(model_name="ggml-small.bin")["seconds"]
    assert unknown == pytest.approx(small)


def test_zero_duration_does_not_divide_by_zero():
    result = estimate.estimate(0, cores=8)
    assert result["seconds"] >= 0
    assert result["low"] <= result["seconds"] <= result["high"]


def test_calibration_scales_the_whole_band():
    base = run(duration_s=7200)
    scaled = estimate.estimate(7200, cores=16, model_name="ggml-small.bin", calibration=2.0)
    assert scaled["seconds"] == pytest.approx(base["seconds"] * 2, rel=0.01)
    assert scaled["low"] == pytest.approx(base["low"] * 2, rel=0.01)
    assert scaled["high"] == pytest.approx(base["high"] * 2, rel=0.01)


def test_a_finished_run_corrects_future_estimates(clean_db):
    """The point of remembering: the next promise reflects measured reality."""
    estimate.remember_prediction("src1", 600.0)
    estimate.record_actual("src1", 1200.0)
    assert estimate.calibration_factor() == pytest.approx(2.0)


def test_a_run_in_line_with_the_prediction_does_not_shift_anything(clean_db):
    estimate.remember_prediction("src2", 600.0)
    estimate.record_actual("src2", 600.0)
    assert estimate.calibration_factor() == pytest.approx(1.0)


def test_the_median_ignores_a_single_wild_sample(clean_db):
    for i, actual in enumerate((600.0, 610.0, 605.0, 596.0, 60000.0)):
        estimate.remember_prediction(f"s{i}", 600.0)
        estimate.record_actual(f"s{i}", actual)
    # Four honest runs and one interrupted one; the median must ignore the latter.
    assert estimate.calibration_factor() < 1.2


def test_calibration_is_clamped(clean_db):
    estimate.remember_prediction("slow", 60.0)
    estimate.record_actual("slow", 600.0)
    assert estimate.calibration_factor() <= 4.0


def test_recording_without_a_prediction_is_a_no_op(clean_db):
    estimate.record_actual("never-estimated", 600.0)
    assert estimate.calibration_factor() == pytest.approx(1.0)

