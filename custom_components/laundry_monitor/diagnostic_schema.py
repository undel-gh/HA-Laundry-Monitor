"""Typed contract for the integration-owned diagnostic report.

These types describe sanitized output, not raw HA or storage data.
They do not change the JSON format or replace privacy projections.
"""

from typing import NotRequired, TypedDict

from .diagnostic_privacy import ConfigProjection, SnapshotProjection


class ConfigEntryDiagnostics(TypedDict):
    """Allowlisted saved configuration, not effective detector settings."""

    version: int
    minor_version: int
    title: str | None
    data: ConfigProjection
    options: ConfigProjection


class SourceDiagnostics(TypedDict):
    """One configured or absent source role."""

    configured: bool
    required: bool
    entity_id: str | None
    available: bool
    entity_available: bool
    state: str | None
    last_changed: str | None
    last_updated: str | None
    attributes: dict[str, str | None]


class RuntimeStatistics(TypedDict):
    """Current and last cycle statistics."""

    current_cycle_duration: float | None
    last_cycle_duration: float | None
    cycle_energy_start: float | None
    cycle_energy_unit: str | None
    last_cycle_energy: float | None
    last_cycle_energy_unit: str | None
    final_spin_detected: bool


class RuntimeDiagnostics(TypedDict):
    """Current state, normalized measurements and recovery context."""

    cycle_state: str
    state_machine_state: str
    last_transition_reason: str | None
    last_state_change: str | None
    cycle_started_at: str | None
    laundry_present: bool
    last_unloaded_at: str | None
    tracking_enabled: bool
    power: float | None
    current: float | None
    door_open: bool | None
    vibration_active: bool | None
    leak_detected: bool
    energy: float | None
    energy_unit: str | None
    rejected_transition_count: int
    last_rejected_transition: str | None
    statistics: RuntimeStatistics


class ActivityDiagnostics(TypedDict):
    """Activity thresholds and evidence."""

    start_threshold: float
    activity_threshold: float
    current_activity_threshold: float | None
    start_confirmation_seconds: int
    activity_detected: bool
    power_activity_detected: bool
    current_activity_detected: bool | None
    active_sources: list[str]
    start_candidate: bool
    last_activity: str | None
    last_power_activity: str | None
    last_current_activity: str | None


class HybridDiagnostics(TypedDict):
    """Hybrid spin settings and confirmation metadata."""

    enabled: bool
    required_events: int
    variant: str | None
    effective_min_cycle_seconds: int | None


class HeatingDiagnostics(TypedDict):
    """Heating conclusion, calibration and observed coverage."""

    state: str
    active: bool
    detected_at: str | None
    power_threshold_w: float | None
    confirmation_seconds: int
    observation_seconds: int
    heated_cycle_min_seconds: int
    max_source_age_seconds: int
    observation_coverage_seconds: float
    confirmation_coverage_seconds: float
    power_source_fresh: bool


class ElectricalCandidateDiagnostics(TypedDict):
    """Electrical candidate, settings and per-channel evidence."""

    experimental: bool
    candidate: bool
    candidate_since: str | None
    candidate_age_seconds: float | None
    heated_min_duration_seconds: int
    window_seconds: int
    min_coverage_seconds: int
    max_source_age_seconds: int
    power_threshold_w: float | None
    current_threshold_a: float | None
    power_rolling_median: float | None
    current_rolling_median: float | None
    current_corroborated: bool | None
    power_source_fresh: bool
    current_source_fresh: bool
    power_coverage_seconds: float
    current_coverage_seconds: float


class SpinDiagnostics(TypedDict):
    """Spin evidence and confirmation context."""

    required_events: int
    window_seconds: int
    min_cycle_seconds: int
    activity_max_age_seconds: int
    confidence: float
    evidence_count: int
    latest_vibration_evidence_at: str | None
    confirmation_path: str | None
    gate_reason: str | None
    hybrid: HybridDiagnostics
    heating: HeatingDiagnostics
    electrical_candidate: ElectricalCandidateDiagnostics


class FinishDiagnostics(TypedDict):
    """Both finish confirmation paths and live timer context."""

    confirmation_seconds: int
    final_spin_confirmation_seconds: int
    running_fallback_confirmation_seconds: int
    quiet_since: str | None
    deadline: str | None
    remaining_seconds: float | None


class LifecycleDiagnostics(TypedDict):
    """Lifecycle and recovery time limits."""

    arming_timeout_seconds: int
    finished_retention_seconds: int
    power_unavailable_grace_seconds: int
    snapshot_max_age_seconds: int


class DetectorDiagnostics(TypedDict):
    """Detector sections in the exported report."""

    activity: ActivityDiagnostics
    spin: SpinDiagnostics
    finish: FinishDiagnostics
    lifecycle: LifecycleDiagnostics


class DiagnosticsReport(TypedDict):
    """Common report; only the device exporter adds device metadata."""

    config_entry: ConfigEntryDiagnostics
    sources: dict[str, SourceDiagnostics]
    required_sources_unavailable: list[str]
    runtime: RuntimeDiagnostics
    detectors: DetectorDiagnostics
    storage_snapshot: SnapshotProjection | None
    device: NotRequired[dict[str, str | None]]
