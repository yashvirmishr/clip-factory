"""Final selection: greedy top-N with overlap and near-duplicate rejection.

Overlap and dedupe are *selection* concerns, not window concerns - a window is
not bad because a better one covered it, so these failures are recorded on the
candidate as warnings rather than blanket-blocking it.

Segment balance is the third rule: when the candidates span more than one
five-minute region, picks are first drawn at most ``max_per_segment`` from each
region. Remaining slots then take the best overflow, so a long stream with one
hot opening spreads across the rest of the tape instead of filling the reel
from the same ten minutes.
"""

from __future__ import annotations

import numpy as np

from ..config import GateConfig
from ..domain import ClipCandidate, GateResult
from ..textvec import cosine, vector


def _overlap_ratio(a: ClipCandidate, b: ClipCandidate) -> float:
    inter = max(0.0, min(a.end, b.end) - max(a.start, b.start))
    shorter = min(a.duration, b.duration)
    return inter / shorter if shorter > 0 else 0.0


def _segment(candidate: ClipCandidate, cfg: GateConfig) -> int:
    if cfg.segment_s <= 0:
        return 0
    return int(candidate.start // cfg.segment_s)


def _rejection(
    candidate: ClipCandidate,
    selected: list[ClipCandidate],
    vectors: dict[str, np.ndarray],
    cfg: GateConfig,
    segments: dict[int, int] | None = None,
) -> GateResult | None:
    conflict = next(
        (s for s in selected if _overlap_ratio(candidate, s) > cfg.max_overlap_ratio),
        None,
    )
    if conflict is not None:
        return GateResult(
            id="no_overlap",
            passed=False,
            severity="warn",
            detail=f"overlaps rank {conflict.rank}",
        )
    duplicate = next(
        (
            s
            for s in selected
            if cosine(vectors[candidate.id], vectors[s.id]) >= cfg.dedupe_cosine
        ),
        None,
    )
    if duplicate is not None:
        return GateResult(
            id="not_duplicate",
            passed=False,
            severity="warn",
            detail=f"near-duplicate of rank {duplicate.rank}",
        )
    if segments is not None and cfg.max_per_segment > 0:
        bucket = _segment(candidate, cfg)
        if segments.get(bucket, 0) >= cfg.max_per_segment:
            return GateResult(
                id="segment_balance",
                passed=False,
                severity="warn",
                detail=f"segment {bucket + 1} already has {cfg.max_per_segment} picks",
            )
    return None


def select_clips(
    candidates: list[ClipCandidate],
    cfg: GateConfig,
    limit: int = 10,
) -> tuple[list[ClipCandidate], list[ClipCandidate]]:
    """Return (selected, dropped). Selected carry ``rank``; dropped carry a gate."""
    viable = [c for c in candidates if not c.blocked]
    viable.sort(key=lambda c: c.final, reverse=True)

    vectors = {c.id: vector(c.text) for c in viable}
    selected: list[ClipCandidate] = []
    dropped: list[ClipCandidate] = []

    # Segment balance only means something when the tape has several regions;
    # on a short source every candidate shares one bucket and the cap would
    # just defer the same picks to the overflow pass.
    segments_present = {_segment(c, cfg) for c in viable}
    balanced = cfg.max_per_segment > 0 and len(segments_present) > 1
    counts: dict[int, int] = {}

    def take(candidate: ClipCandidate) -> None:
        selected.append(
            candidate.model_copy(
                update={
                    "rank": len(selected) + 1,
                    "gates": candidate.gates
                    + [
                        GateResult(id="no_overlap", passed=True),
                        GateResult(id="not_duplicate", passed=True),
                    ],
                }
            )
        )
        bucket = _segment(candidate, cfg)
        counts[bucket] = counts.get(bucket, 0) + 1

    def balanced_pass() -> list[ClipCandidate]:
        overflow: list[ClipCandidate] = []
        for candidate in viable:
            if len(selected) >= limit:
                overflow.append(candidate)
                continue
            reason = _rejection(candidate, selected, vectors, cfg, counts if balanced else None)
            if reason is None:
                take(candidate)
            elif reason.id == "segment_balance":
                overflow.append(candidate)
            else:
                dropped.append(candidate.model_copy(update={"blocked": True, "gates": candidate.gates + [reason]}))
        return overflow

    remaining = balanced_pass()
    # Overflow fills the rest of the reel in score order, ignoring the segment
    # cap but never overlap or near-duplicate.
    for candidate in remaining:
        if len(selected) >= limit:
            dropped.append(
                candidate.model_copy(
                    update={
                        "blocked": True,
                        "gates": candidate.gates
                        + [GateResult(id="beyond_limit", passed=False, severity="warn", detail="rank below cut")],
                    }
                )
            )
            continue
        reason = _rejection(candidate, selected, vectors, cfg, None)
        if reason is not None:
            dropped.append(candidate.model_copy(update={"blocked": True, "gates": candidate.gates + [reason]}))
            continue
        take(candidate)

    return selected, dropped


def diversify_order(candidates: list[ClipCandidate], window_s: float = 1800.0, max_per_window: int = 2) -> list[ClipCandidate]:
    """Cap how many clips come from the same half-hour region.

    A four-hour stream has dead regions; without this the top ten clips are
    frequently all from the same hot streak.
    """
    buckets: dict[int, int] = {}
    out: list[ClipCandidate] = []
    overflow: list[ClipCandidate] = []
    for candidate in sorted(candidates, key=lambda c: c.final, reverse=True):
        bucket = int(candidate.start // window_s)
        if buckets.get(bucket, 0) >= max_per_window:
            overflow.append(candidate)
            continue
        buckets[bucket] = buckets.get(bucket, 0) + 1
        out.append(candidate)
    return out + overflow


def as_matrix(candidates: list[ClipCandidate]) -> np.ndarray:
    """Feature matrix for the learner (stable column order)."""
    from ..learn.features import to_vector

    return np.stack([to_vector(c) for c in candidates]) if candidates else np.zeros((0, 0))
