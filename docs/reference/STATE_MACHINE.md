# Laundry Monitor State Machine

Status: Draft
Revision basis: current `main` implementation
Language: English
Project: HA-Laundry-Monitor

## 1. Purpose

This document defines the cycle state machine used by Laundry Monitor.

The state machine represents the integration's current understanding of the washing machine cycle. It consumes normalized detector results and produces:

* the public cycle state;
* state transition records;
* transition reasons;
* diagnostic evidence;
* Home Assistant events.

The state machine does not directly analyze raw sensor values. Raw power, optional current, door, vibration, and other sensor data must first be processed by the corresponding detectors.

The following modules are outside the cycle state machine:

* Laundry Tracking;
* Leak Detector;
* notification logic;
* external device control;
* user automations.

## 2. Design Goals

The state machine shall:

* provide a small and stable public state model;
* tolerate low-power pauses during a washing cycle;
* use optional current evidence without making it mandatory;
* avoid relying on exact standby power or current values;
* explain every public state transition;
* recover safely after Home Assistant restarts;
* avoid assuming that opening the door means laundry was removed;
* remain independent from leak detection and laundry tracking.

## 3. Public States

The public cycle state is exposed through:

```text
sensor.<device>_cycle_state
```

The state value must use stable, non-localized identifiers.

| State        | Description                                                                                                          |
| ------------ | -------------------------------------------------------------------------------------------------------------------- |
| `idle`       | No active or completed cycle is currently being tracked. The integration is ready to detect a new cycle.             |
| `armed`      | The door has been closed and the integration is waiting for meaningful activity indicating that a cycle has started. |
| `running`    | A washing cycle is believed to be active.                                                                            |
| `final_spin` | A probable terminal spin sequence / terminal phase has been detected; spinning and draining may overlap, and draining or other end-of-program activity may continue after the drum stops. |
| `finished`   | The cycle is believed to have finished. Laundry may still be inside the machine.                                     |
| `error`      | Laundry Monitor cannot reliably evaluate the cycle (currently due to prolonged unusable required power telemetry); this is not an appliance fault diagnosis. |

Public states form part of the integration's public API.

New public states should not be introduced without a clear use case and a compatibility review.

## 4. Internal States

The implementation may use more detailed internal states.

Possible internal states include:

| Internal state              | Public state              | Purpose                                                                         |
| --------------------------- | ------------------------- | ------------------------------------------------------------------------------- |
| `IDLE`                      | `idle`                    | Waiting for a new cycle.                                                        |
| `ARMED`                     | `armed`                   | Door closure observed; waiting for start confirmation.                          |
| `START_CONFIRMATION`        | `armed`                   | Start threshold exceeded, but confirmation duration has not elapsed.            |
| `RUNNING`                   | `running`                 | Active cycle confirmed.                                                         |
| `LOW_ACTIVITY_CONFIRMATION` | `running`                 | Meaningful activity has temporarily stopped; finish timeout is being evaluated. |
| `SPIN_CANDIDATE`            | `running`                 | Vibration pattern may represent final spin but is not yet confirmed.            |
| `FINAL_SPIN_CONFIRMED`      | `final_spin`              | Probable final spin confirmed.                                                  |
| `FINISH_CONFIRMATION`       | `final_spin` or `running` | Waiting for the configured period without meaningful activity.                  |
| `FINISHED`                  | `finished`                | Cycle completion confirmed.                                                     |
| `ERROR`                     | `error`                   | State evaluation cannot safely continue.                                        |

Internal states are implementation details and may change between compatible releases.

## 5. State Machine Inputs

The state machine receives normalized observations from other components.

### 5.1 Activity Detector inputs

The Activity Detector may provide:

* `power_activity`;
* `current_activity`, when a current sensor is configured;
* `activity_detected`;
* `start_candidate`;
* `start_confirmed`;
* `last_activity_at`;
* `last_power_activity_at`;
* `last_current_activity_at`, when configured;
* activity evidence;
* activity confidence.

The Activity Detector answers:

> Was there meaningful activity since the previous evaluation?

The initial current-assisted activity rule is:

```text
activity_detected = power_activity OR current_activity
```

where unavailable optional current data is excluded rather than treated as `false`.

Power remains the required source for cycle-start confirmation. Current activity may preserve `running`, reset finish timing, and support spin evidence, but must not independently confirm a cycle start.

The Activity Detector does not directly change the public cycle state.

### 5.2 Spin Detector inputs

The Spin Detector may provide:

* `spin_candidate`;
* `final_spin_detected`;
* `spin_started_at`;
* `spin_ended_at`;
* spin evidence;
* spin confidence.

A detected spin is not automatically assumed to be the final spin. Confirmation logic may use duration, event frequency, power activity, optional current activity, cycle age, and other available evidence.

### 5.3 Finish Detector inputs

The Finish Detector may provide:

* `finish_candidate`;
* `finish_confirmed`;
* `inactive_duration`;
* finish evidence;
* finish confidence.

Finish detection should primarily depend on the absence of meaningful activity for a configurable duration.

When an optional current sensor is configured and available, either power activity or current activity counts as meaningful activity. Any such activity must reset or cancel finish confirmation.

Current alone must not declare completion, and missing current data must not be interpreted as inactivity.

Finish detection must not depend on distinguishing small differences between:

* smart plug self-consumption;
* washing machine standby consumption;
* low-power pauses during a cycle.

### 5.4 Door observations

When configured, the door sensor may provide:

* `door_opened`;
* `door_closed`;
* `door_available`;
* `last_door_change_at`.

The door sensor may assist with arming and diagnostics.

Opening the door after cycle completion must not imply that laundry was removed.

### 5.5 System observations

The state machine may also receive:

* Home Assistant start or stop;
* source entity availability changes;
* configuration changes;
* restored state;
* manual reset requests, if such a feature is introduced.

## 6. Basic Transition Model

```mermaid
stateDiagram-v2
    [*] --> Idle

    Idle --> Armed: Door closed
    Idle --> Running: Start confirmed

    Armed --> Running: Start confirmed
    Armed --> Idle: Door opened before start
    Armed --> Idle: Arming timeout

    Running --> FinalSpin: Final spin confirmed
    Running --> Finished: Finish confirmed without final spin

    FinalSpin --> Running: Cycle continuation confirmed
    FinalSpin --> Finished: Finish confirmed

    Finished --> Running: New cycle start confirmed
    Finished --> Idle: Mark unloaded
    Finished --> Idle: Automatic reset when Laundry Tracking is disabled

    Idle --> Error: Required power unusable past grace
    Armed --> Error: Required power unusable past grace
    Running --> Error: Required power unusable past grace
    FinalSpin --> Error: Required power unusable past grace
    Finished --> Error: Required power unusable past grace

    Error --> Idle: Usable required power observed
```

The transition from `finished` to `idle` depends on the Laundry Tracking configuration and is described in Section 10.

## 7. Transition Table

| Current state    | Event or condition             | Next state       | Required behavior                                                                                |
| ---------------- | ------------------------------ | ---------------- | ------------------------------------------------------------------------------------------------ |
| `idle`           | Door closed                    | `armed`          | Applicable only when a door sensor is configured and arming by door is enabled.                  |
| `idle`           | Start confirmed                | `running`        | Supports operation without a door sensor and cycles started without an observed door transition. |
| `armed`          | Start confirmed                | `running`        | Record cycle start time and emit the cycle-start event.                                          |
| `armed`          | Door opened before start       | `idle`           | Cancel the pending start.                                                                        |
| `armed`          | Arming timeout                 | `idle`           | Prevent the integration from remaining armed indefinitely.                                       |
| `running`        | Final spin confirmed           | `final_spin`     | Record spin evidence and emit the final-spin event.                                              |
| `running`        | Finish confirmed               | `finished`       | Fallback path when final spin is unavailable or not detected.                                    |
| `final_spin`     | Meaningful activity            | `final_spin`     | Normal terminal-phase activity; refresh activity time and reset/cancel finish confirmation.      |
| `final_spin`     | Cycle continuation confirmed   | `running`        | Strong detector evidence shows that ordinary cycle execution continued after the spin candidate. |
| `final_spin`     | Finish confirmed               | `finished`       | Confirm normal cycle completion.                                                                 |
| `finished`       | Door opened                    | `finished`       | Diagnostic event only. Laundry removal must not be inferred.                                     |
| `finished`       | Mark unloaded                  | `idle`           | Available when Laundry Tracking is enabled. Laundry Tracking is updated separately.              |
| `finished`       | Automatic reset condition      | `idle`           | Used only when Laundry Tracking is disabled.                                                     |
| `finished`       | New cycle start confirmed      | `running`        | Start a new cycle even if the previous cycle was not explicitly reset.                           |
| Any normal state | Required power unusable beyond grace | `error` | Record a monitoring/input failure, not an appliance fault. |
| `error`          | Usable required power observed | `idle` | Resume monitoring from a conservative known state; this is not an appliance repair confirmation. |
| Any state        | Leak detected                  | Same cycle state | Leak detection is outside the cycle state machine.                                               |

## 8. State Definitions

### 8.1 `idle`

#### Meaning

The integration is not currently tracking an active or completed cycle.

#### Entry actions

On entry, the state machine should:

* clear transient cycle detection candidates;
* clear temporary spin and finish confirmation windows;
* preserve completed-cycle statistics;
* record the transition reason;
* expose `binary_sensor.<device>_running` as `off`;
* expose `binary_sensor.<device>_finished` as `off`.

Laundry presence is managed by Laundry Tracking and must not be cleared merely because the cycle state enters `idle`, except when the explicit unload operation requires both modules to be updated.

#### Valid exits

* `idle → armed`
* `idle → running`
* `idle → error`

### 8.2 `armed`

#### Meaning

The door has been closed and a possible new cycle is expected, but meaningful activity has not yet been confirmed.

The `armed` state is optional. Installations without a door sensor can transition directly from `idle` to `running`.

#### Entry actions

On entry, the state machine should:

* record the arming timestamp;
* begin the optional arming timeout;
* retain no assumption that a cycle has started.

#### Cancellation

Arming should be cancelled when:

* the door opens before cycle start;
* the arming timeout expires;
* relevant configuration changes invalidate the pending start.

#### Valid exits

* `armed → running`
* `armed → idle`
* `armed → error`

### 8.3 `running`

#### Meaning

A washing cycle has been confirmed.

Short periods of low or near-zero power do not cause an immediate state transition. Such periods are expected during normal washing programs.

When a current sensor is configured, current activity may show that a motor or pump is still operating while active power is below the configured power activity threshold. In that case, the state remains `running` and pending finish confirmation is reset or cancelled.

#### Entry actions for a new cycle

When entering `running` because a new cycle has started, the state machine should:

* assign a new cycle identifier;
* record `cycle_started_at`;
* clear data from incomplete start candidates;
* initialize heating context as `unknown` and reset heating observation/confirmation state;
* initialize cycle duration and energy tracking;
* notify Laundry Tracking that a cycle has started;
* emit `laundry_monitor.cycle_started`;
* record the transition reason and supporting evidence.

#### Re-entry from `final_spin`

Ordinary meaningful activity after `final_spin` does not cause re-entry to `running`. If a dedicated detector later confirms that ordinary cycle execution truly continued, the existing cycle must return to `running` without creating a new cycle identifier.

#### Valid exits

* `running → final_spin`
* `running → finished`
* `running → error`

### 8.4 `final_spin`

#### Meaning

The Spin Detector has identified evidence that probably represents the terminal spin sequence, which marks entry into the broader **terminal phase**. The implemented confirmation path may be vibration-only or, when explicitly enabled, experimental hybrid vibration-plus-electrical. Electrical evidence can corroborate mechanical evidence but cannot replace meaningful vibration evidence.

The terminal spin sequence is not assumed to be one uninterrupted mechanical spin. Depending on program, load size, load distribution, and machine behavior, it may contain several spin stages separated by short pauses and may vary substantially in duration. The drain pump may start before the drum has fully stopped, so spinning and draining may overlap. Draining may then continue after drum rotation has ended.

The public state is therefore a **terminal spin sequence / terminal phase** marker. It does not assert that the drum is currently spinning and does not assert that the cycle has already finished.

#### Detector evidence

The State Machine does not depend on the internal implementation of the Spin Detector. It consumes a confirmed terminal-spin result together with its evidence and diagnostic confidence.

The full-evidence vibration path normally requires the configured vibration evidence plus the applicable activity-recency and cycle-age gates. When confirmed heater operation is currently active, every terminal-spin confirmation path is blocked. In addition, when hybrid confirmation is enabled and heating has been latched as `detected`, full vibration evidence is no longer an independent confirmation path even after active heating ends: it must be corroborated by a fresh sustained electrical spin candidate and satisfy the heated-cycle timing gate. Hybrid-disabled configurations retain the ordinary vibration-only behavior.

For heated cycles using hybrid confirmation, the electrical candidate must also mature for the experimental 45-second minimum, and at least one retained vibration rising edge must occur at or after the start of that same electrical candidate. Old vibration evidence from before the current electrical episode cannot complete heated-cycle confirmation.

The experimental hybrid detector combines vibration and electrical evidence with heating-aware cycle context.

The normal reduced-evidence hybrid path requires:

* reduced but still meaningful vibration evidence;
* a fresh sustained electrical spin candidate derived primarily from power;
* optional current corroboration;
* recent meaningful activity;
* known heating context;
* no currently active heater signature;
* the effective heating-aware minimum cycle age.

If heating has been detected, the effective minimum age is at least the configured heated-cycle minimum and never less than the normal spin minimum age. If heating remains `unknown`, reduced-evidence hybrid confirmation is blocked.

The fast non-heated hybrid path is different. It may bypass the normal spin minimum age only when:
* heating has been classified as `not_seen` from sufficient valid power-observation coverage;
* the **full** vibration-only evidence requirement is satisfied;
* a fresh sustained electrical spin candidate is present;
* meaningful activity is recent;
* heater-level operation is not active.

The full vibration requirement refers to observed OFF-to-ON source events. A battery-powered vibration sensor may rate-limit reports or keep its binary state active long enough that fewer independent rising edges are observable than the physical motion would suggest. In that case the fast path must remain unconfirmed; the runtime stays in `running` and may later finish through the conservative running-state fallback.

The electrical candidate is based on time-weighted rolling statistics, minimum observed coverage and bounded source freshness.

If power and current are supplied by the same smart plug or measurement device, they are correlated measurements of one electrical load and must not be interpreted as two independent votes.

The runtime records `confirmation_path` as `vibration_only` or `hybrid` and exposes supporting evidence for diagnostics/event payloads. This value is diagnostic metadata rather than authoritative persisted cycle state and may be reset during restart recovery. Hybrid confirmation does not add or rename any public cycle state.

#### Decision precedence (behavioral baseline for issue #3)

The following **ordered first-match policy** documents the behavior of
`runtime._evaluate_spin()` **before** the pure decision-policy extraction.
Rows below the detector guards apply *after* the vibration detector has
updated evidence/confidence and the runtime has scheduled persistence of
any newly observed edge.

| Order | First matching condition | `gate_reason` / result |
| --- | --- | --- |
| G0 | Public state is not `running` | Return without evaluating or changing spin diagnostics |
| G1 | Vibration source not configured | `vibration_not_configured`; no detector evaluation |
| G2 | Required power unavailable | `power_unavailable`; no detector evaluation |
| 1 | Heating currently active | `heating_active` (blocks every confirmation path) |
| 2 | Full vibration detector reports `detected` **and not** (hybrid enabled **and** heating previously `detected`) | Confirm `vibration_only`, `confirmed_vibration_only` |
| 3 | Hybrid disabled | `hybrid_disabled` |
| 4 | Electrical spin threshold missing | `hybrid_spin_threshold_not_configured` |
| 5 | Heating threshold missing | `hybrid_heating_not_configured` |
| 6 | Electrical candidate inactive | `heated_cycle_requires_electrical_candidate` **only** if hybrid heated and full vibration was detected; otherwise `electrical_candidate_inactive` |
| 7 | Meaningful activity not recent | `activity_not_recent` |
| 8 | Heating state `unknown` | `heating_unknown` |
| 9 | Heating `not_seen` and normal vibration-cycle minimum age **not** reached | Confirm `hybrid` / `fast_non_heated` if **full** vibration count is met; otherwise `fast_path_requires_full_vibration` |
| 10 | Vibration count below reduced hybrid requirement | `hybrid_vibration_insufficient` |
| 11a | Heating `detected`, cycle start unknown | `cycle_age_unknown` |
| 11b | Heating `detected`, cycle age below max(normal, heated minimum) | `heated_cycle_too_young` |
| 11c | Heating `detected`, electrical candidate not continuously active for 45 seconds or missing candidate timestamp | `heated_electrical_candidate_immature` |
| 11d | Heating `detected`, no retained rising edge at/after electrical candidate start | `heated_cycle_requires_fresh_vibration_after_electrical_candidate` |
| 11e | Heating `detected`, all preceding gates passed | Confirm `hybrid` / `reduced`, `confirmed_hybrid_reduced` |
| 12 | Remaining eligible case (including mature `not_seen`) | Confirm `hybrid` / `reduced`, `confirmed_hybrid_reduced` |

In particular, row 2 intentionally permits the full vibration-only path
when heating state is `unknown` or when hybrid is disabled. Row 8 blocks
only **reduced hybrid** confirmation in unknown heating context. Row 9
intentionally precedes the reduced vibration gate; early fast-path
confirmation requires the full vibration count. Rows 11c and 11d are
cumulative (FR-059 and FR-060), with equality at the 45-second and
candidate-edge boundaries accepted.

The policy decision supplies only the path, variant and gate reason;
detector updates, evidence persistence, diagnostics, state-machine
transitions (including rejection), HA event payloads and entity
notifications remain the runtime's responsibility.
 
#### Entry actions

On entry, the state machine should:

* record the final-spin detection timestamp;
* preserve the detector evidence;
* emit `laundry_monitor.final_spin_detected`;
* start or continue finish evaluation.

#### Activity after final spin

Meaningful activity after final-spin confirmation is expected and must not by itself return the state machine to `running`.

Normal terminal-phase activity may include:
* additional spin stages;
* short stops followed by renewed drum movement;
* balancing or positioning movement;
* drain operation that begins while the drum is still spinning;
* drain-only operation after the drum has fully stopped;
* control-electronics activity;
* an end-of-program chime or other signalling load.

While such activity is present, the state remains `final_spin`, `last_activity` is refreshed, and pending finish confirmation is reset or cancelled. Once meaningful activity ceases, the shorter final-spin finish confirmation begins from the last meaningful activity timestamp.

A return to `running` is permitted only when a dedicated detector produces `cycle_continuation_confirmed`. This decision must require stronger evidence than a single activity edge and should represent a real continuation of ordinary program execution after a spin that was incorrectly classified as terminal.

The exact continuation-confirmation algorithm is implementation-specific until sufficient field data exists.

#### Valid exits

* `final_spin → running`
* `final_spin → finished`
* `final_spin → error`

### 8.5 `finished`

#### Meaning

The Finish Detector has confirmed that the washing cycle is complete.

The state means that the cycle has ended. It does not mean that the laundry has been removed.

#### Entry actions

On entry, the state machine should:

* record `cycle_finished_at`;
* finalize cycle duration;
* finalize cycle energy when an energy source is available;
* preserve completion evidence;
* notify Laundry Tracking that the cycle has finished;
* emit `laundry_monitor.cycle_finished`;
* expose `binary_sensor.<device>_finished` as `on`.

#### Door opening

Opening the door while in `finished`:

* must not change the cycle state;
* must not mark laundry as removed;
* may emit `laundry_monitor.door_opened_after_finish`;
* may update diagnostic timestamps.

#### Valid exits

* `finished → idle`
* `finished → running`
* `finished → error`

### 8.6 `error`

#### Meaning

`error` means **Laundry Monitor cannot reliably evaluate the washing cycle**. It describes the integration's monitoring/input status, **not** a washing-machine malfunction or manufacturer error code. Laundry Monitor does not read the appliance's internal fault codes and cannot determine whether its hardware is defective.

#### Implemented automatic trigger

The current runtime enters `error` after the **required power sensor** remains unusable beyond the configured power-unavailable grace period. This includes a missing, `unknown`, `unavailable`, non-numeric or non-finite reading, or a power reading with an unsupported unit. A valid numeric `0 W` is still a usable observation and is not an error.

A missing optional current/door/vibration/leak source does not independently cause `error`. Leak detection operates separately and does not change the cycle state. Malformed stored snapshots are handled by the recovery policy; they are not evidence of an appliance fault. Exceptions and internal invariant failures are **not** currently mapped automatically into this public cycle state.

#### Entry and recovery

When entering `error`, record the reason and do not fabricate cycle completion or infer that laundry was unloaded.

Upon receiving a usable required power observation, the current runtime transitions `error → idle` with the reason `power_sensor_recovered`. This conservative recovery does **not** restore the previous active cycle or imply that the washing machine was repaired. An `error` state set manually for testing while valid power is already cached can likewise return to `idle` on the next repeated power report; see Specification §4.7.

## 9. Start Detection

### 9.1 Start candidate

A single power reading above the start threshold should normally create a start candidate rather than immediately starting a cycle.

The candidate becomes confirmed after the configured start confirmation duration or another implementation-specific confirmation rule.

The optional current sensor must not independently create or confirm a start candidate in the initial current-assisted model. Current may be recorded as corroborating diagnostic evidence only.

### 9.2 Start from `idle`

A confirmed start must transition directly to `running`, even when:

* no door sensor is configured;
* no preceding `armed` state was observed;
* the door was already closed before Home Assistant started;
* the integration missed the door-closing event.

### 9.3 Start from `finished`

A new confirmed start while the state is `finished` must start a new cycle.

The integration must not fail to detect a new cycle merely because the previous load was not marked as unloaded.

When Laundry Tracking is enabled, the implementation should preserve that laundry is present and begin tracking the new cycle. It may also record a diagnostic condition indicating that a new cycle started before the previous load was explicitly marked as unloaded.

### 9.4 False start

If a start candidate disappears before confirmation:

* the public state should remain unchanged;
* no cycle-start event should be emitted;
* the candidate and reason should remain available in diagnostics when debug mode is enabled.

## 10. Interaction with Laundry Tracking

Laundry Tracking is independent from cycle detection.

The cycle state machine may notify Laundry Tracking about cycle lifecycle events, but Laundry Tracking must not influence activity, spin, finish, or cycle-state decisions.

### 10.1 Laundry Tracking enabled

When Laundry Tracking is enabled:

1. A confirmed cycle start sets `laundry_present` to `on`.
2. Entering `finished` leaves `laundry_present` as `on`.
3. Opening the door does not change `laundry_present`.
4. Pressing `button.<device>_mark_unloaded` sets `laundry_present` to `off`.
5. The explicit unload action transitions the cycle state from `finished` to `idle`.
6. The unload timestamp is recorded.
7. The integration emits `laundry_monitor.machine_unloaded`.

The Mark Unloaded button should normally be available only when marking laundry as unloaded is meaningful.

The implementation may expose it outside `finished`, but such behavior must be clearly defined. A press outside a valid context should either:

* perform no state change and record a diagnostic reason; or
* mark laundry as absent without modifying the cycle state.

The selected behavior must be consistent and tested.

### 10.2 Laundry Tracking disabled

When Laundry Tracking is disabled, explicit unload confirmation is not required.

The implementation must provide a deterministic transition from `finished` back to `idle`. This may be based on:

* a configurable completed-state retention period;
* the next confirmed cycle start;
* an explicit reset button, if introduced.

The default behavior should preserve `finished` long enough for Home Assistant automations and users to observe cycle completion.

The exact default retention duration is configurable and is not defined by this document.

### 10.3 Door sensor independence

Door state must not be used as proof of laundry presence or removal.

The door sensor may only provide:

* optional arming;
* start-context information;
* diagnostic events;
* evidence that the machine was accessed after completion.

## 11. Interaction with the Leak Detector

The Leak Detector is independent from the cycle state machine.

A leak may occur while the cycle state is:

* `idle`;
* `armed`;
* `running`;
* `final_spin`;
* `finished`;
* `error`.

Leak detection must not automatically change the cycle state.

For example, the following combination is valid:

```text
Cycle state: running
Leak state: leak_detected
```

The integration may:

* expose a leak binary sensor;
* expose a leak-state sensor;
* emit `laundry_monitor.leak_detected`;
* include the leak condition in diagnostics.

The integration must not automatically:

* turn off the smart plug;
* stop the washing machine;
* send a notification;
* change the cycle to `finished` or `error` solely because a leak was detected.

Those actions belong to user-configured Home Assistant automations.

## 12. Sensor Availability
### 12.0 Value versus availability

Availability is independent from the numeric value reported by a source.

* A valid `0 W` power observation means that zero power was measured; it is not a source failure.
* A valid `0 A` current observation means that zero current was measured; it is not a source failure.
* `unavailable`, `unknown`, invalid, or absent source data means that no reliable numeric observation is available and must not be interpreted as zero.

State-machine and detector logic must preserve this distinction. A reachable smart plug reporting `0 W`, including when its output is physically switched off, supplies valid electrical evidence. An unavailable power source does not.

### 12.1 Required power sensor unavailable

The power sensor is required for basic cycle detection.

A brief interruption should not immediately cause an incorrect transition.

While the required power sensor is temporarily unavailable:

* existing finish timers should not continue as if zero power had been observed;
* absence of data must not be interpreted as inactivity;
* the current public state should normally be preserved;
* the unavailable duration should be recorded.

If unavailability exceeds the configured tolerance, the implementation may enter `error`.

### 12.2 Current sensor unavailable

Loss of the optional current sensor must not stop cycle detection.

The state machine should:

* disable current-assisted activity and spin evidence;
* continue using power-based start, activity, and finish detection;
* preserve the current public state;
* cancel no lifecycle state solely because current became unavailable;
* expose the degraded mode in diagnostics.

Unavailable or invalid current data must not be interpreted as zero current or inactivity.

### 12.3 Door sensor unavailable

Loss of the door sensor must not stop cycle detection.

The state machine should:

* stop relying on door-based arming;
* permit direct `idle → running` transitions;
* preserve the current cycle state;
* expose the sensor problem in diagnostics.

### 12.4 Vibration sensor unavailable

Loss of the vibration sensor must not stop cycle detection.

The state machine should:

* disable or suspend final-spin detection;
* continue using power-based activity and finish detection;
* permit `running → finished`;
* expose the degraded mode in diagnostics.

### 12.5 Leak sensor unavailable

Loss of the leak sensor must not affect the cycle state.

Only leak-related diagnostics and leak reporting are affected.

### 12.6 Energy sensor unavailable

Loss of an optional energy sensor must not affect state transitions.

## 13. Home Assistant Restart and State Restoration

### 13.1 General rule

A Home Assistant restart must not by itself create false events such as:

* cycle started;
* final spin detected;
* cycle finished;
* laundry unloaded.

Restoration must distinguish between:

* restoring an existing known state;
* detecting a new transition after startup.

### 13.2 Restoring `idle`

The integration may safely restore `idle` when no active cycle context exists.

### 13.3 Restoring `armed`

The integration may restore `armed` only when:

* the previous state was persisted;
* the arming period has not expired;
* the configured door sensor remains closed or no contradictory evidence exists.

Otherwise, it should return to `idle`.

### 13.4 Restoring `running`

When restoring `running`, the integration should preserve:

* cycle identifier;
* cycle start timestamp;
* last meaningful activity timestamp;
* accumulated cycle energy, when available;
* a reliably known latched `heating_detected` fact and associated timing context;
* a confirmed `not_seen` fact together with the heating-detector persistence version and complete detector parameters;
* timestamps of vibration rising-edge evidence still relevant to the rolling spin window;
* detector context required for safe continuation.

A persisted `not_seen` conclusion is restored only when its detector version and parameter fingerprint still match the current configuration. Otherwise heating recovers as `unknown`; cycle age alone never recreates `not_seen`.

Persisted vibration evidence is re-pruned against the current spin window. The current vibration input seeds the post-restart edge baseline, so a sensor that is already ON at startup does not create a synthetic rising edge.

The integration must not immediately declare the cycle finished solely because the first power reading after restart is low.

### 13.5 Restoring `final_spin`

The integration may restore `final_spin` when sufficient detector and timing context is available.

Otherwise, it should conservatively restore `running` and continue finish evaluation.

### 13.6 Restoring `finished`

The `finished` state should be restored so that completion status survives a Home Assistant restart.

When Laundry Tracking is enabled, laundry presence and the last unload timestamp must be restored independently.

### 13.7 Restoring `error`

The integration should re-evaluate the error condition after startup.

It may remain in `error` or recover according to Section 8.6.

### 13.8 Partially corrupt persisted snapshots

The persisted `last_state_change` is **mandatory cycle-state timing**.
If it is missing, malformed or timezone-naive, recovery **always selects
`idle`**, even if the stored state is `armed`, `running`, `final_spin`,
`finished` or `error`. No saved cycle-start, heating, spin or finish
context is trusted in that case. This is a fallback, not a restored state:
the runtime assigns a fresh transition time, uses
`state_recovery_fallback`, resets active-cycle detectors and persists a
sanitized snapshot. Recovery itself does not fire cycle events.

In contrast, **independent history is recovered field-by-field** wherever
its own values are valid:

* `laundry_present` is retained, subject to the existing Laundry Tracking
  policy (including the disabled-tracking finished-state cleanup);
* a valid timezone-aware `last_unloaded_at` is retained; malformed,
  missing or timezone-naive optional unload timing becomes `None` only;
* valid completed `last_cycle_duration`, `last_cycle_energy` and
  `last_cycle_energy_unit` survive independent timing failures; corrupt
  non-finite optional numeric statistics are discarded individually;
* invalid optional `cycle_started_at` prevents active-cycle restoration,
  as before; `cycle_energy_start` and its unit are not carried into an
  idle fallback.

Missing or invalid **non-timing mandatory identity fields**
(`cycle_state`, `last_transition_reason`, `laundry_present`) still
invalidate the snapshot as a whole. Detector proof such as vibration
timestamps and heating fingerprint remains optional and is subject to
its existing independent validation rules.

Optional persisted statistics and heating-threshold metadata accept finite
numbers, including legacy numeric strings, but not booleans. Non-finite
numbers and numeric conversion failures (including overflow) degrade to
`None`. An invalid heating-threshold value invalidates persisted
`not_seen` proof without discarding unrelated history or a valid latched
`detected` fact.

Energy-unit fields accept only non-empty strings after trimming.
Non-string units degrade to `None`; no unit is invented by coercion.
A valid numeric energy amount is preserved even when its unit is missing
or corrupt, consistent with legacy unitless snapshots. Conversely, an
unusable energy amount clears its associated unit. A restored active
energy baseline with no known unit cannot produce a completed energy
delta: the existing runtime requires matching known units to finalize
energy consumption. This is a snapshot-decoding rule, not a change to
live source unit handling.

Snapshot storage format/version remains unchanged; older valid snapshots
continue to deserialize normally. Invalid optional-only fields are safely
ignored on load and are overwritten on the next ordinary snapshot save.

### 13.9 Snapshot corruption observability

Recovery reports one WARNING per entry recovery attempt when a snapshot
is structurally rejected or decoded with malformed fields. The warning
contains fixed schema field names and, for a recovered snapshot, the
selected public state and whether fallback was applied. It does not
contain raw values, entry IDs, device names, or source identifiers.
A malformed non-null shared-store payload is reported once at load.
Reading an already loaded snapshot for diagnostics does not repeat
entry-recovery warnings.

Missing snapshots, valid optional legacy nulls/omissions, accepted numeric
strings, ordinary expiration, live-source recovery guards, incompatible
but well-formed heating fingerprints and stale/duplicate/future vibration
evidence filtered by the detector are not classified as corruption.
Malformed non-null legacy flag types are reported without changing their
existing boolean coercion; absent optional proof remains conservative.

The HA Store layer is responsible for JSON syntax corruption, storage I/O
and version errors. It may return no data after handling a corrupt file;
Laundry Monitor does not duplicate its error or Repairs reporting.
The decoding report is transient, not a persisted field or public
diagnostics schema change. Recovery decisions and save scheduling are
unchanged for previously handled inputs.

## 14. Timing Rules

### 14.1 Monotonic evaluation

Durations used by detectors should be evaluated with a monotonic time source where practical.

Wall-clock timestamps may be stored for display and persistence.

### 14.2 Timer interruption

Configuration reloads, entity unavailability, and Home Assistant restarts must not silently convert interrupted timers into confirmed transitions.

### 14.3 Finish timeout

The finish timeout starts from the last meaningful activity, not merely from the latest low-power reading.

Any new meaningful activity must reset or cancel the pending finish confirmation. When a current sensor is configured and available, this includes current activity even if power remains below the power activity threshold.
 
### 14.4 Arming timeout

The `armed` state should have a configurable timeout to avoid remaining active indefinitely after an ordinary door closure.

### 14.5 Completed-state retention

When Laundry Tracking is disabled, the duration for which `finished` remains visible should be configurable.

### 14.6 Heating-aware terminal-spin timing

When heating-aware hybrid detection is configured, final-spin timing shall use cycle-local heating context.

* Heating starts as `unknown`.
* A sustained heater-level signature latches heating as `detected`.
* `not_seen` requires the configured amount of valid power-observation coverage without heating; elapsed wall-clock time alone is insufficient.
* Active heater-level operation blocks all `final_spin` confirmation.
* After heating is `detected`, reduced-evidence hybrid confirmation uses the stricter heated-cycle minimum age.
* When hybrid confirmation is enabled and heating is `detected`, full vibration evidence cannot independently confirm `final_spin`; a fresh sustained electrical spin candidate is still required.
* While heating remains `unknown`, reduced-evidence hybrid confirmation is blocked.
* After heating is `not_seen`, the fast non-heated hybrid path may bypass the normal minimum cycle age only with full vibration evidence and the sustained electrical spin candidate.

A later confirmed heater signature upgrades `not_seen` to `detected`. The reverse transition is not allowed within the same cycle.

## 15. Transition Records

Every public state transition should produce an internal transition record containing at least:

| Field        | Description                                        |
| ------------ | -------------------------------------------------- |
| `timestamp`  | Time of the transition.                            |
| `old_state`  | Previous public state.                             |
| `new_state`  | New public state.                                  |
| `reason`     | Stable or localizable explanation key.             |
| `confidence` | Diagnostic confidence, when available.             |
| `evidence`   | Detector evidence supporting the transition.       |
| `cycle_id`   | Identifier of the affected cycle, when applicable. |

Confidence calculation is implementation-specific and may change without affecting the public state model.

A transition reason should describe what caused the transition, not merely repeat the destination state.

Preferred:

```text
No meaningful activity for 10 minutes after final spin
```

Avoid:

```text
Cycle finished
```

## 16. Home Assistant Events

The state machine may emit the following events:

| Transition or observation  | Event                                      |
| -------------------------- | ------------------------------------------ |
| New cycle confirmed        | `laundry_monitor.cycle_started`            |
| Final spin confirmed       | `laundry_monitor.final_spin_detected`      |
| Cycle completion confirmed | `laundry_monitor.cycle_finished`           |
| Door opened while finished | `laundry_monitor.door_opened_after_finish` |
| Explicit unload confirmed  | `laundry_monitor.machine_unloaded`         |
| Any public state change    | `laundry_monitor.state_changed`            |

For `laundry_monitor.final_spin_detected`, event-specific evidence should identify the confirmation path and include the relevant vibration/electrical support available at the time of confirmation.

State restoration after restart must not emit lifecycle events unless a genuinely new transition is detected.

## 17. State Invariants

The implementation must preserve the following invariants:

1. Only the state machine may change the public cycle state.
2. Laundry Tracking must not determine the cycle state.
3. Leak detection must not determine the cycle state.
4. Door opening must not imply laundry removal.
5. Missing optional sensors must not stop basic cycle detection.
6. Missing sensor data must not be interpreted as zero power, zero current or inactivity, and valid numeric zero values must not be interpreted as missing or unavailable data.
7. Power remains required for cycle-start confirmation.
8. Current activity alone must not confirm final spin or cycle completion.
9. A cycle-start event must be emitted no more than once per cycle.
10. A cycle-finished event must be emitted no more than once per cycle.
11. Meaningful activity after `final_spin` must not itself cause a return to `running`.
12. Returning from `final_spin` to `running` on `cycle_continuation_confirmed` must not create a new cycle.
13. Restoring state after restart must not create duplicate lifecycle events.
14. The `finished` state must not assert that laundry has been removed.
15. Electrical evidence alone must never confirm `final_spin`.
16. Stale electrical source values must not provide indefinite candidate coverage.
17. An enabled hybrid configuration must retain the vibration source required by its mechanical evidence path.
18. Public state values must not be localized.
19. Electrical evidence alone must not confirm `final_spin`.
20. Missing or stale power data must not advance a no-heating observation into `not_seen`.
21. Confirmed active heating must block terminal-spin confirmation.
22. Reduced-evidence hybrid confirmation must not run with `unknown` heating context.
23. A fast non-heated path must use the full vibration requirement, not the reduced hybrid requirement.
24. Restart recovery must not infer `not_seen` from heating history that was not observed or safely restored.
25. When hybrid confirmation is enabled and heating is `detected`, full vibration evidence must not bypass the required electrical spin candidate.
    
## 18. Edge Cases

### 18.1 Long low-power pause during a cycle

Expected behavior:

* remain in `running`;
* begin finish evaluation;
* cancel finish evaluation when meaningful activity resumes;
* do not emit a completion event unless the full finish rule is satisfied.

### 18.2 Low power while current remains active

Expected behavior when a current sensor is configured:

* remain in `running`;
* classify the observation as meaningful activity;
* reset or cancel pending finish confirmation;
* preserve source-specific evidence in diagnostics;
* do not create a new cycle-start event.

### 18.3 Final spin is not detected

Expected behavior:

* remain in `running`;
* allow direct transition to `finished` when the Finish Detector confirms completion;
* report that final-spin evidence was unavailable or absent.

### 18.4 Multiple spin periods

Expected behavior:

* early or intermediate spin evidence may remain an internal candidate while the public state stays `running`;
* a terminal sequence may contain several spin stages separated by short pauses;
* after `final_spin` is confirmed, additional spin, pump, drain, positioning, or signalling activity preserves `final_spin`;
* ordinary activity does not itself prove that the terminal-spin decision was false;
* only an explicit `cycle_continuation_confirmed` detector output may return the public state to `running`.

### 18.5 Door is opened during a running cycle

Expected behavior:

* preserve `running` unless other detector evidence establishes that the cycle stopped;
* record the door event diagnostically;
* do not mark laundry as removed.

### 18.6 Door is opened after finish

Expected behavior:

* preserve `finished`;
* optionally emit `laundry_monitor.door_opened_after_finish`;
* do not modify Laundry Tracking.

### 18.7 User forgets to mark laundry as unloaded

Expected behavior when Laundry Tracking is enabled:

* `laundry_present` remains `on`;
* `finished` remains observable until reset by the defined behavior;
* a new cycle may still be detected;
* no cycle detection functionality is blocked.

### 18.8 New cycle begins while state is `finished`

Expected behavior:

* create a new cycle;
* transition to `running`;
* emit one new cycle-start event;
* retain diagnostics showing that the previous completed load was not explicitly marked as unloaded, when Laundry Tracking is enabled.

### 18.9 Smart plug is switched off

If the plug switch entity is available, switching it off may be recorded as diagnostic evidence.

The state machine must not immediately interpret loss of power telemetry as normal cycle completion.

### 18.10 Home Assistant starts during an active cycle

Expected behavior:

* restore an active cycle when sufficient persisted context exists;
* otherwise wait for meaningful evidence before selecting a state;
* do not generate a false cycle-start event solely because current power is already above the threshold.

### 18.11 Configuration threshold changes during a cycle

Threshold changes should apply without corrupting the current cycle.

The implementation should:

* preserve the current state;
* clear incompatible unconfirmed candidates;
* record the configuration change;
* avoid retroactively generating transitions.

### 18.12 Heated wash produces spin-like electrical power

If heater operation overlaps vibration or otherwise satisfies the electrical spin threshold, expected behavior is:

* recognize the separate sustained heater-level signature;
* latch the cycle as heated;
* block `final_spin` while heater-level operation is active;
* when hybrid confirmation is enabled, prevent full vibration evidence from bypassing the electrical spin candidate after heating has been detected;
* apply the heated-cycle minimum age to hybrid confirmation;
* remain in `running` when the heating-aware electrical or timing gate is not satisfied.

### 18.13 Spin-only or rinse-and-spin program

When no heater signature has been observed, expected behavior is:

* keep heating context `unknown` until sufficient valid early-cycle power coverage exists;
* classify it as `not_seen` only after that coverage requirement is met;
* permit a fast non-heated hybrid confirmation before the normal minimum cycle age only when full vibration evidence and the electrical spin candidate are both present;
* preserve the normal conservative path when evidence is insufficient.

A cold wash is also a possible no-heating program. Therefore `not_seen` must never be treated as proof that the selected program is spin-only.

## 19. Invalid Transitions

The following transitions are not normally permitted:

| Invalid transition                                      | Reason                                                  |
| ------------------------------------------------------- | ------------------------------------------------------- |
| `idle → final_spin`                                     | Final spin requires an active tracked cycle.            |
| `idle → finished`                                       | Completion requires a tracked or safely restored cycle. |
| `armed → final_spin`                                    | A cycle must first be confirmed as running.             |
| `armed → finished`                                      | A pending start cannot finish.                          |
| `finished → final_spin`                                 | Final spin belongs to an active cycle.                  |
| `error → finished`                                      | Recovery must not fabricate completion.                 |
| Any state → `idle` because the door opened after finish | Door opening does not confirm unload.                   |

If an implementation encounters an invalid transition request, it should:

* reject the transition;
* preserve the current state;
* record a diagnostic error;
* enter `error` only if the condition indicates an internal invariant violation.

## 20. Reference Transition Scenarios

### 20.1 Cycle with door and vibration sensors

```text
idle
→ armed
  Reason: Door closed

armed
→ running
  Reason: Power remained above start threshold for start confirmation period

running
→ final_spin
  Reason: Final spin pattern confirmed by vibration and power activity

final_spin
→ finished
  Reason: No meaningful activity for finish timeout

finished
→ idle
  Reason: User pressed Mark Unloaded
```

### 20.2 Cycle without door or vibration sensors

```text
idle
→ running
  Reason: Power remained above start threshold for start confirmation period

running
→ finished
  Reason: No meaningful activity for finish timeout

finished
→ idle
  Reason: Completed-state retention period expired
```

### 20.3 Terminal spin sequence with terminal-phase activity

```text
running
→ final_spin
  Reason: Terminal spin sequence / terminal phase confirmed

final_spin
→ final_spin
  Evidence: Further spin, overlapping spin-and-drain, drain-only, positioning, or signalling activity
  Action: Refresh last activity and reset or cancel finish confirmation

final_spin
→ finished
  Reason: No meaningful activity for final-spin finish timeout
```

### 20.4 False terminal-spin-sequence classification

```text
running
→ final_spin
  Reason: Terminal spin sequence / terminal phase confirmed

final_spin
→ final_spin
  Evidence: Meaningful activity resumed
  Action: Preserve terminal phase while continuation is unconfirmed

final_spin
→ running
  Reason: Cycle continuation confirmed by dedicated detector evidence
 ```

### 20.5 Current activity prevents a false finish

```text
running
→ running
  Evidence: Power below activity threshold, current above current activity threshold
  Action: Pending finish confirmation is reset or cancelled

running
→ finished
  Reason: No meaningful power or current activity for finish timeout
```

### 20.6 Required power sensor becomes unavailable

```text
running
→ running
  Reason: Power sensor temporarily unavailable; state preserved

running
→ error
  Reason: Required power sensor unavailable beyond tolerance

error
→ idle
  Reason: Power sensor recovered; active cycle could not be safely reconstructed
```

## 21. Testing Requirements

The state machine should be testable independently from Home Assistant entities.

At minimum, automated tests should cover:

* every valid public transition;
* every invalid public transition;
* direct start without a door sensor;
* arming and arming cancellation;
* start confirmation;
* false start rejection;
* long low-power pauses;
* low power while optional current remains active;
* power-only operation without a current sensor;
* current-sensor unavailability during an active cycle;
* invalid current data not being interpreted as inactivity;
* current activity not independently confirming cycle start;
* current activity not independently confirming final spin or finish;
* electrical candidate requiring sustained, sufficiently covered power evidence;
* stale electrical data invalidating the candidate after the configured source-age limit;
* same-value source updates refreshing electrical-source freshness without publication-frequency bias;
* hybrid confirmation requiring reduced vibration evidence plus an active electrical candidate;
* optional current corroboration not becoming an independent hybrid confirmation vote;
* options-flow validation of hybrid/electrical invariants;
* reconfigure rejection when an enabled hybrid configuration would lose its vibration sensor;
* finish detection without final spin;
* final spin followed by normal terminal activity without returning to `running`;
* final spin followed by a dedicated `cycle_continuation_confirmed` return to `running`;
* final spin followed by completion;
* door opening during `running`;
* door opening during `finished`;
* explicit unload behavior;
* Laundry Tracking disabled behavior;
* new cycle beginning from `finished`;
* valid `0 W` / `0 A` observations remaining distinct from unavailable or invalid source states;
* optional sensor unavailability;
* required power sensor unavailability;
* Home Assistant restart in every public state;
* electrical candidate reset across lifecycle/recovery boundaries;
* diagnostic confirmation-path loss/reset across restart recovery when it is not persisted;
* duplicate event prevention;
* leak detection without cycle-state changes;
* configuration changes during an active cycle.

Tests should use deterministic timestamps and detector outputs.

## 22. Open Decisions

The following details remain implementation or configuration decisions:

* default arming timeout;
* default completed-state retention when Laundry Tracking is disabled;
* exact start confirmation algorithm;
* exact final-spin / terminal-sequence detection algorithm;
* exact `cycle_continuation_confirmed` algorithm and thresholds;
* exact finish confidence calculation;
* default current activity threshold;
* whether current may corroborate start confirmation in a future detector;
* whether load-type or detailed phase classification should remain diagnostic-only;
* whether Mark Unloaded is accepted outside `finished`;
* whether recovery from `error` may restore the previous active state;
* whether `error` should be exposed as a public cycle state or through a separate diagnostic entity in the stable release.

These decisions must not violate the invariants defined in this document.
