"""Test the standalone Spin Detector."""

from datetime import UTC, datetime, timedelta

import pytest

from custom_components.laundry_monitor.spin import (
    ElectricalSpinCandidateDetector,
    SpinDetector,
)


def _pulse(
    detector: SpinDetector,
    *,
    now: datetime,
    last_activity: datetime,
    cycle_started_at: datetime,
):
    """Create one OFF -> ON vibration pulse."""
    detector.evaluate(
        vibration_active=False,
        activity_detected=True,
        last_activity=last_activity,
        cycle_started_at=cycle_started_at,
        now=now,
    )
    return detector.evaluate(
        vibration_active=True,
        activity_detected=True,
        last_activity=last_activity,
        cycle_started_at=cycle_started_at,
        now=now,
    )


def test_detects_repeated_vibration_with_context() -> None:
    """Test final-spin detection after enough vibration evidence."""
    detector = SpinDetector(
        required_events=3,
        window_seconds=180,
        min_cycle_seconds=600,
        activity_max_age_seconds=120,
    )
    start = datetime(2026, 7, 13, 12, 0, tzinfo=UTC)
    now = start + timedelta(minutes=20)

    first = _pulse(
        detector,
        now=now,
        last_activity=now,
        cycle_started_at=start,
    )
    second = _pulse(
        detector,
        now=now + timedelta(seconds=20),
        last_activity=now,
        cycle_started_at=start,
    )
    third = _pulse(
        detector,
        now=now + timedelta(seconds=40),
        last_activity=now,
        cycle_started_at=start,
    )

    assert first.detected is False
    assert second.detected is False
    assert third.detected is True
    assert third.evidence_count == 3
    assert third.confidence == 1.0


def test_single_vibration_event_is_not_enough() -> None:
    """Test protection against an accidental vibration event."""
    detector = SpinDetector(
        required_events=3,
        window_seconds=180,
        min_cycle_seconds=0,
        activity_max_age_seconds=120,
    )
    now = datetime(2026, 7, 13, 12, 0, tzinfo=UTC)

    result = _pulse(
        detector,
        now=now,
        last_activity=now,
        cycle_started_at=now,
    )

    assert result.detected is False
    assert result.evidence_count == 1


def test_old_vibration_evidence_expires() -> None:
    """Test rolling-window pruning."""
    detector = SpinDetector(
        required_events=2,
        window_seconds=60,
        min_cycle_seconds=0,
        activity_max_age_seconds=120,
    )
    start = datetime(2026, 7, 13, 12, 0, tzinfo=UTC)

    _pulse(
        detector,
        now=start,
        last_activity=start,
        cycle_started_at=start,
    )
    result = _pulse(
        detector,
        now=start + timedelta(seconds=61),
        last_activity=start + timedelta(seconds=61),
        cycle_started_at=start,
    )

    assert result.detected is False
    assert result.evidence_count == 1


def test_recent_activity_is_required() -> None:
    """Test that vibration alone cannot confirm a final spin."""
    detector = SpinDetector(
        required_events=1,
        window_seconds=180,
        min_cycle_seconds=0,
        activity_max_age_seconds=30,
    )
    now = datetime(2026, 7, 13, 12, 10, tzinfo=UTC)

    detector.evaluate(
        vibration_active=False,
        activity_detected=False,
        last_activity=now - timedelta(minutes=2),
        cycle_started_at=now - timedelta(minutes=10),
        now=now,
    )
    result = detector.evaluate(
        vibration_active=True,
        activity_detected=False,
        last_activity=now - timedelta(minutes=2),
        cycle_started_at=now - timedelta(minutes=10),
        now=now,
    )

    assert result.detected is False
    assert result.activity_recent is False
    assert result.confidence == 0.5


def test_minimum_cycle_time_is_required() -> None:
    """Test protection against vibration near the start of a cycle."""
    detector = SpinDetector(
        required_events=1,
        window_seconds=180,
        min_cycle_seconds=600,
        activity_max_age_seconds=120,
    )
    now = datetime(2026, 7, 13, 12, 5, tzinfo=UTC)

    result = _pulse(
        detector,
        now=now,
        last_activity=now,
        cycle_started_at=now - timedelta(minutes=5),
    )

    assert result.detected is False
    assert result.cycle_mature is False
    assert result.confidence == 0.5


def test_restore_evidence_prunes_window_and_avoids_synthetic_edge() -> None:
    """Persisted rising edges survive recovery without inventing a new one."""
    detector = SpinDetector(
        required_events=3,
        window_seconds=180,
        min_cycle_seconds=0,
        activity_max_age_seconds=120,
    )
    now = datetime(2026, 9, 22, 12, 0, tzinfo=UTC)
    recent = (
        now - timedelta(seconds=120),
        now - timedelta(seconds=60),
    )

    restored = detector.restore_evidence(
        (
            now - timedelta(seconds=181),
            *recent,
            recent[-1],
            now + timedelta(seconds=1),
        ),
        vibration_active=True,
        now=now,
    )

    assert restored == 2
    assert detector.snapshot_evidence(now=now) == recent

    result = detector.evaluate(
        vibration_active=True,
        activity_detected=True,
        last_activity=now,
        cycle_started_at=now - timedelta(minutes=20),
        now=now,
    )

    assert result.new_evidence is False
    assert result.evidence_count == 2


def test_electrical_candidate_requires_configured_power_threshold() -> None:
    """No universal power threshold means no electrical candidate."""
    detector = ElectricalSpinCandidateDetector(
        window_seconds=30,
        min_coverage_seconds=20,
    )
    start = datetime(2026, 8, 19, 10, 0, tzinfo=UTC)
    detector.reset(now=start, power=150.0)

    result = detector.evaluate(
        power=150.0,
        current=None,
        power_updated=False,
        current_updated=False,
        now=start + timedelta(seconds=30),
    )

    assert result.power_rolling_median == 150.0
    assert result.candidate is False


def test_electrical_candidate_detects_sustained_configured_power() -> None:
    """A configured sustained power signature becomes a candidate."""
    detector = ElectricalSpinCandidateDetector(
        window_seconds=30,
        min_coverage_seconds=20,
        power_threshold_w=100.0,
    )
    start = datetime(2026, 8, 19, 10, 0, tzinfo=UTC)
    detector.reset(now=start, power=150.0)

    result = detector.evaluate(
        power=150.0,
        current=None,
        power_updated=False,
        current_updated=False,
        now=start + timedelta(seconds=20),
    )

    assert result.candidate is True
    assert result.candidate_since == start + timedelta(seconds=20)
    assert result.power_rolling_median == 150.0


def test_electrical_candidate_uses_time_weighted_median() -> None:
    """Publication frequency cannot dominate the rolling median."""
    detector = ElectricalSpinCandidateDetector(
        window_seconds=30,
        min_coverage_seconds=20,
        power_threshold_w=100.0,
    )
    start = datetime(2026, 8, 19, 10, 0, tzinfo=UTC)
    detector.reset(now=start, power=20.0)
    detector.evaluate(
        power=150.0,
        current=None,
        power_updated=True,
        current_updated=False,
        now=start + timedelta(seconds=20),
    )
    for seconds in (21, 22, 23, 24, 25):
        detector.evaluate(
            power=150.0,
            current=None,
            power_updated=True,
            current_updated=False,
            now=start + timedelta(seconds=seconds),
        )

    result = detector.evaluate(
        power=150.0,
        current=None,
        power_updated=False,
        current_updated=False,
        now=start + timedelta(seconds=30),
    )

    assert result.power_rolling_median == 20.0
    assert result.candidate is False


def test_current_is_corroborating_only() -> None:
    """Current cannot create an electrical candidate when power is low."""
    detector = ElectricalSpinCandidateDetector(
        window_seconds=30,
        min_coverage_seconds=20,
        power_threshold_w=100.0,
        current_threshold_a=0.7,
    )
    start = datetime(2026, 8, 19, 10, 0, tzinfo=UTC)
    detector.reset(now=start, power=30.0, current=1.1)

    result = detector.evaluate(
        power=30.0,
        current=1.1,
        power_updated=False,
        current_updated=False,
        now=start + timedelta(seconds=20),
    )

    assert result.candidate is False
    assert result.current_corroborated is True


@pytest.mark.parametrize(
    ("threshold", "current", "elapsed", "expected"),
    [
        pytest.param(None, 1.1, 20, None, id="threshold-disabled"),
        pytest.param(0.7, 1.1, 31, None, id="source-stale"),
        pytest.param(0.7, 1.1, 0, None, id="median-unavailable"),
        pytest.param(0.7, 1.1, 19, None, id="coverage-insufficient"),
        pytest.param(0.7, None, 20, None, id="source-unavailable"),
        pytest.param(0.7, 0.6, 20, False, id="below-threshold"),
        pytest.param(0.7, 0.7, 20, True, id="at-threshold"),
    ],
)
def test_current_corroboration_readiness(
    threshold: float | None,
    current: float | None,
    elapsed: int,
    expected: bool | None,
) -> None:
    """Preserve tri-state corroboration and independent power candidacy."""
    detector = ElectricalSpinCandidateDetector(
        window_seconds=30,
        min_coverage_seconds=20,
        max_source_age_seconds=30,
        power_threshold_w=100.0,
        current_threshold_a=threshold,
    )
    start = datetime(2026, 8, 19, 10, 0, tzinfo=UTC)
    detector.reset(now=start, power=150.0, current=current)

    result = detector.evaluate(
        power=150.0,
        current=current,
        power_updated=False,
        current_updated=False,
        now=start + timedelta(seconds=elapsed),
    )

    assert result.current_corroborated is expected
    assert result.candidate is (20 <= elapsed <= 30)


def test_electrical_candidate_expires_when_power_source_is_stale() -> None:
    """A stale high-power anchor cannot keep the candidate active."""
    detector = ElectricalSpinCandidateDetector(
        window_seconds=30,
        min_coverage_seconds=20,
        max_source_age_seconds=30,
        power_threshold_w=100.0,
    )
    start = datetime(2026, 8, 19, 10, 0, tzinfo=UTC)
    detector.reset(now=start, power=150.0)

    fresh = detector.evaluate(
        power=150.0,
        current=None,
        power_updated=False,
        current_updated=False,
        now=start + timedelta(seconds=20),
    )
    stale = detector.evaluate(
        power=150.0,
        current=None,
        power_updated=False,
        current_updated=False,
        now=start + timedelta(seconds=31),
    )

    assert fresh.candidate is True
    assert fresh.power_source_fresh is True
    assert stale.candidate is False
    assert stale.candidate_since is None
    assert stale.power_source_fresh is False


def test_same_value_update_refreshes_electrical_source() -> None:
    """A real same-value update refreshes source age without median bias."""
    detector = ElectricalSpinCandidateDetector(
        window_seconds=30,
        min_coverage_seconds=20,
        max_source_age_seconds=30,
        power_threshold_w=100.0,
    )
    start = datetime(2026, 8, 19, 10, 0, tzinfo=UTC)
    detector.reset(now=start, power=150.0)
    detector.evaluate(
        power=150.0,
        current=None,
        power_updated=True,
        current_updated=False,
        now=start + timedelta(seconds=25),
    )
    result = detector.evaluate(
        power=150.0,
        current=None,
        power_updated=False,
        current_updated=False,
        now=start + timedelta(seconds=50),
    )

    assert result.power_source_fresh is True
    assert result.power_rolling_median == 150.0
    assert result.power_coverage_seconds == 30.0
    assert result.candidate is True


@pytest.mark.parametrize(
    ("threshold", "power", "elapsed", "fresh", "coverage", "candidate"),
    [
        pytest.param(None, 150.0, 20, True, 20.0, False, id="disabled"),
        pytest.param(100.0, None, 20, False, 0.0, False, id="missing"),
        pytest.param(100.0, 150.0, 0, True, 0.0, False, id="no-median"),
        pytest.param(100.0, 150.0, 19, True, 19.0, False, id="low-coverage"),
        pytest.param(100.0, 150.0, 31, False, 29.0, False, id="stale"),
        pytest.param(100.0, 0.0, 20, True, 20.0, False, id="zero-power"),
        pytest.param(100.0, 99.9, 20, True, 20.0, False, id="below"),
        pytest.param(100.0, 100.0, 20, True, 20.0, True, id="equal"),
        pytest.param(100.0, 100.1, 30, True, 30.0, True, id="fresh-boundary"),
        pytest.param(0.0, 0.0, 20, True, 20.0, True, id="zero-threshold"),
    ],
)
def test_power_candidate_readiness(
    threshold: float | None,
    power: float | None,
    elapsed: int,
    fresh: bool,
    coverage: float,
    candidate: bool,
) -> None:
    """Pin each guard and preserve zero as a configured numeric value."""
    detector = ElectricalSpinCandidateDetector(
        window_seconds=30,
        min_coverage_seconds=20,
        max_source_age_seconds=30,
        power_threshold_w=threshold,
        current_threshold_a=0.7,
    )
    start = datetime(2026, 8, 19, 10, 0, tzinfo=UTC)
    detector.reset(now=start, power=power, current=1.1)
    now = start + timedelta(seconds=elapsed)
    result = detector.evaluate(
        power=power,
        current=1.1,
        power_updated=False,
        current_updated=False,
        now=now,
    )

    assert result.power_source_fresh is fresh
    assert result.power_coverage_seconds == coverage
    assert result.power_rolling_median == (power if coverage else None)
    assert result.candidate is candidate
    assert result.candidate_since == (now if candidate else None)
    assert result.current_corroborated is (True if 20 <= elapsed <= 30 else None)


def test_power_candidate_repeated_evaluation_and_recovery() -> None:
    """Keep candidate age on repeated reports, clear on loss, rearm on recovery."""
    detector = ElectricalSpinCandidateDetector(
        window_seconds=30,
        min_coverage_seconds=20,
        max_source_age_seconds=30,
        power_threshold_w=119.9,
        current_threshold_a=0.7,
    )
    start = datetime(2026, 8, 19, 10, 0, tzinfo=UTC)
    detector.reset(now=start, power=119.9, current=0.0)
    # elapsed, power, power updated, current, current updated, expected
    # candidate age (seconds from start, or None), corroboration.
    sequence = [
        (19, 119.9, False, 0.0, False, None, None),
        (20, 119.9, False, 0.0, False, 20, False),
        (20, 119.9, False, 0.0, False, 20, False),
        (25, 119.9, True, None, True, 20, None),
        (30, 119.9, False, None, False, 20, None),
        (31, None, True, 1.1, True, None, None),
        (32, 119.9, True, 1.1, False, None, None),
        (51, 119.9, False, 1.1, False, None, True),
        (52, 119.9, False, 1.1, False, 52, True),
        (62, 119.9, False, 1.1, False, 52, None),
        (63, 119.9, False, 1.1, False, None, None),
        (64, 119.9, True, None, True, 64, None),
    ]
    for (
        elapsed,
        power,
        power_updated,
        current,
        current_updated,
        since,
        corroborated,
    ) in sequence:
        now = start + timedelta(seconds=elapsed)
        result = detector.evaluate(
            power=power,
            current=current,
            power_updated=power_updated,
            current_updated=current_updated,
            now=now,
        )
        assert result.candidate is (since is not None)
        assert result.candidate_since == (
            start + timedelta(seconds=since) if since is not None else None
        )
        assert result.current_corroborated is corroborated
