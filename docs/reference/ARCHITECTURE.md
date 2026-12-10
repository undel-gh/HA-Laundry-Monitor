# ARCHITECTURE.md

# Laundry Monitor Architecture

Status: Draft

Revision basis: current `main` implementation

---

# 1. Overview

Laundry Monitor is built around a modular analysis pipeline.

Each module has a single responsibility and communicates with the next module using well-defined data structures.

The architecture intentionally separates:

* source normalization;
* electrical activity detection;
* spin detection;
* finish detection;
* cycle state management;
* laundry tracking;
* leak detection;
* statistics and diagnostics;
* Home Assistant entities and events.

This separation allows detector algorithms to evolve without breaking the public API.

---

# 2. High-Level Architecture

```text
Required source
┌──────────────────────┐
│ Power sensor         │
└──────────┬───────────┘
           │
Optional electrical source
┌──────────▼───────────┐
│ Current sensor       │
└──────────┬───────────┘
           │
           ▼
┌──────────────────────┐
│ Source normalization │
└──────────┬───────────┘
           │
           ▼
┌──────────────────────┐
│ Activity Detector    │
└───────┬──────────────┘
        │ normalized electrical activity
        ├──────────────────────────┐
        ▼                          ▼
┌──────────────────────┐  ┌──────────────────────┐
│ Spin Detector        │  │ Finish Detector      │
│ + vibration evidence │  │ + inactivity timing  │
└──────────┬───────────┘  └──────────┬───────────┘
           └─────────────┬───────────┘
                         ▼
              ┌──────────────────────┐
              │ State Machine        │
              └──────────┬───────────┘
                         │
         ┌───────────────┼────────────────┐
         ▼               ▼                ▼
      Entities         Events        Diagnostics

Door sensor ───────────────► arming context and access diagnostics
Vibration sensor ──────────► Spin Detector
Energy sensor ─────────────► cycle statistics
Plug switch state ─────────► diagnostics
Leak sensor ───────────────► independent Leak Detector
State Machine ─────────────► independent Laundry Tracking
User interaction ──────────► Laundry Tracking
 ```
 
Power remains the only required electrical source. Current is optional and supplements, but does not replace, power-based cycle-start detection.

---

# 3. Components

## 3.1 Source Normalization

Purpose:

Convert raw Home Assistant source states into validated, unit-aware observations.

Responsibilities:

* validate the required power value;
* validate the optional current value when configured;
* reject unavailable, unknown, non-numeric and non-finite source states;
* normalize valid power/current inputs into W/A with Home Assistant's installed unit converters before downstream threshold evaluation;
* accept canonical, case-sensitive HA unit symbols; assume W/A only when `unit_of_measurement` is absent for backward compatibility;
* treat explicit unsupported units or non-finite conversion results as unusable data, not as raw W/A values or zero;
* preserve source timestamps and availability;
* preserve valid numeric zero values as observations and keep them distinct from missing or unavailable source data;
* prevent missing data from being interpreted as zero;
* expose normalized observations to detector components.

Normalized observations may include:

```text
power_w
current_a
power_available
current_available
observed_at
```

Normalization must preserve the distinction between value and availability. A valid `0 W` or `0 A` observation remains available data with a numeric value of zero. Only unavailable, unknown, invalid, or absent observations are treated as missing telemetry; they must never be replaced with a synthetic zero.

Loss of the optional current source, including an incompatible declared unit, must degrade to power-only operation without a Repairs issue. A required power reading that cannot be normalized must follow the existing power-unavailability path and required-source Repairs warning; runtime and Repairs use the shared `source_units.py` validation. An invalid required source is distinct from a valid zero-power observation.

The supported unit list is determined by the installed Home Assistant Core version (`PowerConverter` / `ElectricCurrentConverter`). Unit conversion does not change source reporting/freshness semantics, the electrical detectors' thresholds, or the separate energy-source statistics.

For FR-063/064, **new observation** and **value change** must be tracked independently. Runtime listens for both `state_changed` and `state_reported` for power/current; a same-value or attribute-only electrical report updates the activity, heating and rolling electrical evidence without a generic entity-publication broadcast. Invalid/unavailable repeated values cannot refresh evidence. Vibration/door/leak remain change/edge driven and must never gain synthetic events from identical re-reports. The report listener is removed on unload, and periodic detector evaluations must not impersonate new sensor reports.

Recorder/write amplification is handled at the entity publication boundary,
not by changing detector input processing or persistence. The per-entry
runtime dispatcher may still notify all registered entities, but each enabled
entity compares its own observable value and (for sensors) dynamic unit before
calling `async_write_ha_state()`. High-churn debug entities are disabled in
new installations unless explicitly enabled. The default-enabled
`cycle_started_at` timestamp is emitted on active-cycle start and becomes
unknown after the active cycle ends; it is stable through terminal-phase
transitions and valid restarts. A frontend should compute live elapsed time
locally from this timestamp. The legacy `current_cycle_duration` entity is
disabled on new registrations and, when enabled, publishes a point-in-time
duration on lifecycle/phase changes only, never by elapsed-time buckets.
The internal detector tick remains every 30 seconds. Entity Registry
preferences on existing installations are not overwritten. Downloadable
diagnostics and recovery snapshot persistence are unaffected.

The physical-sampling guarantee ends at the Home Assistant source boundary: `state_reported` identifies a new HA entity publication, not necessarily a new hardware sample. Upstream cached-value republishing must be avoided or accounted for when selecting sources and configuring freshness limits.

---


## 3.2 Activity Detector

Purpose:

Determine whether meaningful machine activity has occurred.

Responsibilities:

* evaluate required power measurements;
* evaluate optional current measurements;
* ignore standby consumption and sensor noise;
* maintain source-specific activity evidence;
* update the internal `last_activity` timestamp.

The initial current-assisted activity model is:

```text
meaningful_activity = power_activity OR current_activity
```

The power activity signal remains authoritative for cycle-start detection. Current activity may keep an active cycle alive and cancel a pending finish confirmation when low active-power motor or pump operation is observed.

The Activity Detector does **not** directly change the public cycle state.

It answers only one question:

> Was there meaningful activity since the previous evaluation?

---

## 3.3 Spin Detector

Purpose:

Detect that the washing machine has probably entered its **terminal spin sequence**, which is treated as the entry marker for the broader **terminal phase**.

Primary inputs:

* vibration events;
* normalized activity information;
* cycle age;
* power observations and derived electrical statistics;
* optional current observations and derived electrical statistics.

Current activity may increase spin confidence by supporting the conclusion that a motor is operating during a vibration window.

Current activity must not independently confirm final spin. The implemented runtime provides a full-evidence vibration path and an experimental, opt-in **hybrid spin confirmation path**. The full-evidence vibration path remains independently usable except when hybrid confirmation is enabled and heating has been latched as `detected`; in that heated-cycle case FR-058 requires fresh electrical corroboration even when the full vibration pattern is present.

The electrical-corroboration stage and heating context are implemented as separate internal detector concerns:
```text
Power history ───────────────┬──► Electrical spin candidate ──┐
                             │                                │
                             └──► Heating context ─────────────┤
Optional current history ───────► corroboration               │
                                                              ├──► Spin Detector
Vibration evidence ───────────────────────────────────────────┤
Cycle age / timing gates ─────────────────────────────────────┘
```

The mechanical `SpinDetector` maintains vibration edges and reports the
frozen `SpinEvaluation`; the electrical and heating detectors maintain their
own state. The pure `spin_decision.py` policy combines immutable evidence and
explicit current-time/configuration facts into a `SpinDecision` containing
the confirmation path, hybrid variant and gate reason. It neither accesses
Home Assistant nor mutates detector or runtime state. `runtime.py` continues
to own source guards, detector invocation, diagnostics, persistence, state-machine
transitions (including rejection), HA events and notifications.
The exact first-match gate order is recorded in
`docs/reference/STATE_MACHINE.md` §8.4; the policy extraction does not alter it.

The electrical stage uses time-weighted rolling medians and minimum observed coverage rather than instantaneous samples. Piecewise-constant source values are valid only for a bounded maximum source age so an old available-but-not-updating value cannot provide indefinite coverage.

Power remains the primary electrical signal. Current is optional corroboration. When both are measured by the same smart plug or meter, the implementation should treat them as correlated observations of the same electrical load rather than as two independent votes.

The hybrid path reduces the amount of vibration evidence required for confirmation only when the electrical candidate, heating context, and all applicable timing gates are simultaneously satisfied. Electrical evidence alone must not produce a final-spin result.

Vibration evidence is based on observable OFF-to-ON source events. The detector must not synthesize missing mechanical events when a battery-powered vibration sensor rate-limits reports or keeps its state latched. A rate-limited source can therefore make the full-evidence fast non-heated path unavailable for a short cycle; the state machine must then continue through the ordinary `running` path and retain the conservative finish fallback.

Heating context is deliberately small and cycle-local:

* `unknown` — insufficient reliable early-cycle power observation exists to classify heating;
* `not_seen` — sufficient reliable observation coverage has accumulated without a heater signature;
* `detected` — sustained heater-level power has been confirmed and the fact is latched for the cycle.

The Heating Context Detector consumes the same normalized required power source but answers a different question from the Electrical Spin Candidate Detector. It must distinguish **heater-level sustained load** from **spin-level motor load** by using a separate machine-specific heating threshold and confirmation duration.

`not_seen` is an evidence statement, not a default. It may be reached only after sufficient valid source coverage. Missing, unavailable, invalid, or stale power cannot advance the no-heating observation coverage.

While heater-level operation is actively confirmed, the Spin Detector must reject every terminal-spin confirmation path. Once heating has been detected, reduced-evidence hybrid confirmation uses a stricter minimum cycle age. When hybrid confirmation is enabled for such a heated cycle, full vibration evidence must not bypass the electrical-corroboration stage: the electrical spin candidate remains required even when the ordinary vibration-only detector would otherwise report a complete pattern. If heating is confidently `not_seen`, a fast non-heated hybrid path may bypass the normal minimum age, but only with the full vibration requirement plus the sustained electrical spin candidate. Hybrid-disabled configurations retain the existing vibration-only behavior.

For heated hybrid confirmation, the electrical candidate is not usable immediately when it becomes active. It must survive an experimental 45-second maturity gate, and at least one retained vibration rising edge must belong temporally to the same candidate episode by occurring at or after its start. This temporal correlation is intended to reject short intermediate spins without introducing a second machine-specific power threshold.

Window, coverage, freshness, electrical thresholds, heating threshold, and heating timing values are configurable. The existing `electrical_spin_max_source_age` option (default 30 s) supplies the same maximum observation age to electrical spin (power/current) and heating (power). Each detector retains its own coverage and freshness calculations. This shared setting is distinct from vibration activity age, source availability grace and snapshot age; the effective heating age remains part of the persisted NOT_SEEN compatibility fingerprint. Architecture must not encode machine-specific field values as universal power/current/heating defaults.

The detector must not assume that the terminal spin sequence has a fixed duration or contains one uninterrupted spin. A validated terminal spin sequence may contain multiple spin stages and short pauses, and its duration may vary with program and load. Draining may begin while the drum is still rotating and may continue after the drum has fully stopped.

A confirmed terminal-spin-sequence result is a terminal-phase marker. Subsequent meaningful activity is expected during overlapping spin-and-drain operation, drain-only operation after drum stop, drum positioning, additional terminal spinning, electronics activity, or end-of-program signalling and must not automatically invalidate the result.

The runtime exposes evidence, the confirmation path used, and a confidence level. Diagnostics distinguish `vibration_only` from `hybrid` confirmation and include supporting electrical and heating-context statistics. The fast non-heated path remains diagnostically a hybrid confirmation; additional evidence should indicate that the non-heated fast timing gate was used. Confirmation-path metadata is diagnostic and is not required to survive restart recovery.

Heating context that affects future safety decisions is different from confirmation-path metadata. A latched `heating_detected` fact survives safe restart recovery. A confirmed `not_seen` conclusion may also be restored when the persisted detector persistence version and all heating-detector parameters exactly match the current detector. Source freshness, `heating_active`, and partial heater-confirmation coverage are never restored. If that compatibility proof is unavailable, recovery is conservative: heating returns to `unknown`.

The runtime also persists timestamps of vibration rising-edge evidence from the active spin window. On recovery, the Spin Detector re-prunes those timestamps against the current configured window and seeds its edge baseline from the current vibration state, preventing an already-ON startup state from becoming synthetic evidence. Electrical rolling-window samples remain non-persistent and must reacquire freshness from real post-restart updates.
 
Configuration invariants are enforced before runtime evaluation: hybrid confirmation requires a vibration sensor, an explicit electrical spin power threshold, and an explicit heating power threshold. The heating threshold must exceed the spin threshold, the reduced hybrid vibration requirement must be lower than the full vibration-only requirement, electrical minimum coverage must not exceed the rolling window, and heated-cycle minimum age must not be lower than the normal spin minimum age. Reconfigure must not remove the vibration source while hybrid confirmation remains enabled.
 
---

## 3.4 Finish Detector

Purpose:

Determine whether the washing cycle has finished.

Inputs:

* last meaningful activity;
* spin detection;
* configurable timeout
* source availability.

When a current sensor is configured and available, either power activity or current activity counts as meaningful activity and resets or cancels finish confirmation.

In `final_spin`, meaningful activity after terminal-spin-sequence confirmation is treated as terminal-phase activity. The finish timer is anchored to the last such activity. The Finish Detector does not request a return to `running` merely because activity resumes after a short quiet interval.
 
The Finish Detector must:

* avoid relying on exact standby power values;
* avoid treating missing source data as inactivity;
* fall back to power-only evaluation when the optional current source is unavailable;
* never use current alone as proof that a cycle has finished.

---

## 3.5 Leak Detector

Purpose:

Monitor optional leak sensors.

Responsibilities:

* detect leak conditions;
* publish leak state;
* generate diagnostic events.

Leak detection must not modify the cycle state.

---

## 3.6 State Machine

Purpose:

Maintain the current washing cycle state.

The State Machine is the only component allowed to change the public cycle state.

Inputs:

* Activity Detector;
* Spin Detector;
* Finish Detector.

Outputs:

* public state;
* state transition reason;
* diagnostic information;
* Home Assistant events.

The addition or removal of an optional current sensor must not change the public state model.
The State Machine must distinguish normal terminal-phase activity from a confirmed continuation of the ordinary program. A `final_spin → running` transition may occur only on an explicit `cycle_continuation_confirmed` detector decision, never on raw or normalized activity alone.

The public `error` state is a **Laundry Monitor monitoring-reliability state**, not a washing-machine fault diagnosis. In the current runtime it follows unusable required power telemetry beyond the grace period; usable power recovers it to `idle`. The integration has no appliance fault-code input. The independent Leak Detector does not trigger cycle-state `error`.

---

## 3.7 Laundry Tracking

Laundry Tracking is an optional module.

Laundry Tracking is independent from cycle detection.

Responsibilities:

* determine whether laundry is believed to still be inside the machine;
* maintain laundry presence status;
* record unload timestamps.

Laundry Tracking does not influence the cycle state.

---

## 3.8 Cycle Statistics

Cycle Statistics is independent from state transitions except for lifecycle timestamps.

Responsibilities:

* track current and last cycle duration;
* calculate last-cycle energy when an energy sensor is configured;
* preserve completed-cycle statistics across restarts.

Current measurements are not an energy source and must not be integrated as energy unless a separate, explicitly defined calculation is introduced.

---

# 4. Data Flow

```text
Source update
    ↓
Validation and normalization
    ↓
Source-specific evidence
    ├──► Heating context ───────┐
    └──► Meaningful activity   │
             ├──► Spin evaluation ◄──┘
             └──► Finish evaluation
                       ↓
                  State Machine
                       ↓
      Entities + Events + Diagnostics
```

Laundry Tracking receives lifecycle notifications from the State Machine but operates independently.

Leak detection operates in parallel and does not modify the cycle state.

---

# 5. Current-Assisted Evidence Model

The optional current sensor is a supplemental source.

The initial implementation should use it conservatively:

* power remains required;
* start confirmation remains power-based;
* current activity may refresh `last_activity`;
* current activity may cancel or reset finish confirmation;
* current activity may add spin evidence;
* current alone must not produce `final_spin` or `finished`;
* current unavailability must be diagnostic, not fatal.

Load-type or detailed washing-phase classification is not part of the public state model. Such classification may be introduced later as diagnostic evidence after validation across multiple machines and programs.

---

# 6. Public API

Laundry Monitor exposes only:

* Home Assistant entities;
* Home Assistant events;
* Button entities;
* Configuration options.

Internal implementation details must remain private.

Adding an optional current source must not require new public cycle states.

---

# 7. Diagnostics

The downloadable integration-owned payload follows the [diagnostics contract](DIAGNOSTICS.md). Entry and device exports share an explicit typed section builder and the same privacy boundary. The report includes live and persisted context independently of diagnostic entity enablement and publication cadence; it is not derived from entity descriptions or arbitrary runtime attributes.

Every state transition should include:

* previous state;
* new state;
* transition reason;
* confidence;
* timestamp.

When a current sensor is configured, diagnostics should also include:

* raw and normalized current;
* current source availability;
* current activity state;
* last current activity timestamp;
* whether current evidence affected activity, spin, or finish evaluation.

The confidence value is intended for diagnostics only.

Confidence calculation is implementation-specific and may change between releases without affecting the public API.

---

# 8. Design Rules

* Each component has a single responsibility.
* Components communicate only through defined interfaces.
* Internal algorithms may evolve without changing the public API.
* Power remains the only required electrical source.
* Optional current evidence must degrade cleanly to power-only operation.
* Missing current data must not be interpreted as zero or inactivity.
* Current alone must not confirm final spin or cycle completion.
* Laundry Tracking must remain independent from cycle detection.
* Leak detection must remain independent from cycle detection.
* Native Home Assistant entity types should be preferred over custom APIs whenever possible.
