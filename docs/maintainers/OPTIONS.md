# Runtime option contract and inventory

Issue #40 (stages 1–3). Original baseline: `cc3a085d681325dd26dd2c12bb3543edda6f45c4` (Validate #662).
This is a behavior-preserving read boundary, not a new persisted schema.

## Consumers and lifecycle

- `const.py`: 25 option keys; 22 explicit defaults. Three optional thresholds
  have no default and are disabled by absence. Config-entry data (name,
  source entity IDs and laundry tracking) remains separate.
- `config_flow.py`: selector schemas use existing raw defaults and suggestions;
  current selectors appear only for a configured current source. Normalization
  converts 18 integer keys, required and present optional floats, and the hybrid
  boolean; cross-field validation and reconfigure checks stay at the flow boundary.
  `OptionsFlowWithReload` recreates runtime; reconfiguration uses
  `async_update_reload_and_abort`. Do not normalize/validate twice.
- `runtime.py`: six detector instances constructed in `__post_init__`.
  Eight live properties read the current entry options on demand. The typed
  accessor is lazy and never replaces or writes the saved mappings; runtime
  obtains a fresh view for live reads, not a cached settings snapshot.
- `activity.py`, `spin.py`, `heating.py`, `finish.py`: receive typed constructor
  arguments; standalone defaults and policies remain independent and unchanged.
  `spin_decision.py` receives runtime policy inputs, not raw entry options.
- `diagnostics.py`: reads effective detector/runtime values and separately
  projects raw saved entry options through `diagnostic_privacy.py` allowlists.
  Do not substitute effective defaults for the raw projection (#37/#41).
- `runtime.py` snapshot creation and compatibility proof: use actual heating
  detector version, threshold, confirmation, observation and max source age.
  `storage.py` validates the persisted fingerprint (#38); no storage change.
- `__init__.py`: creates a runtime on setup and tears it down on unload.
  Other integration modules do not directly read entry options.

## Effective options

All keys below use the existing names. Default and conversion refer to runtime
reads, not selector bounds.

| Key | Default | Conversion | Read timing / consumer |
| --- | ---: | --- | --- |
| start_threshold | 10.0 | float | Activity constructor |
| activity_threshold | 5.0 | float | Activity constructor |
| current_activity_threshold | 0.1 | float / None without source | Activity constructor |
| spin_required_events | 3 | int | Spin constructor |
| spin_window | 180 | int | Spin constructor |
| spin_min_cycle_time | 600 | int | Spin constructor |
| spin_activity_max_age | 120 | int | Spin constructor |
| electrical_spin_window | 30 | int | Electrical constructor |
| electrical_spin_min_coverage | 20 | int | Electrical constructor |
| electrical_spin_max_source_age | 30 | int | Electrical and heating constructors |
| electrical_spin_power_threshold | absent | float if present | Electrical constructor |
| electrical_spin_current_threshold | absent | float if present and current configured | Electrical constructor |
| heating_power_threshold | absent | float if present | Heating constructor |
| heating_confirmation | 30 | int | Heating constructor |
| heating_observation | 300 | int | Heating constructor |
| finish_confirmation | 180 | int | Finish constructor |
| running_finish_confirmation | 600 | int | Running fallback constructor |
| start_confirmation | 30 | int | Live runtime property |
| arming_timeout | 1800 | int | Live runtime property |
| finished_retention | 300 | int | Live runtime property |
| power_unavailable_grace | 120 | int | Live runtime property |
| snapshot_max_age | 86400 | int | Live runtime property |
| hybrid_spin_enabled | false | bool | Live runtime property |
| hybrid_spin_required_events | 2 | int | Live runtime property |
| heated_cycle_min_time | 900 | int | Live runtime property |

Missing keys use existing defaults; present malformed values are not silently
replaced by defaults. Preserve Python float/int/bool conversion, including
legacy coercions and exceptions. Current options are not converted without a
truthy configured current source. No eager parsing, clamping, key renaming,
new option, or config-entry/storage migration.

## Shared freshness

`electrical_spin_max_source_age` is the same configured age limit for
electrical spin power/current samples and heating power observations.
It is not the vibration activity age, availability grace or snapshot age.
Each detector retains its own coverage and freshness calculations. The heating
fingerprint continues to include the effective age of the heating detector.
Changing that age via options reload must preserve the existing conservative
NOT_SEEN compatibility check. A separate heating setting would require field
evidence and a separate compatibility decision.

## Flow typing

The name selector uses Home Assistant's `TextSelectorType.TEXT`; supported Core tags 2026.6.0, 2026.10.4 and 2026.11.1 coerce the enum to its plain string value in selector configuration. The options schema uses an explicit `dict[vol.Marker, NumberSelector | BooleanSelector]` and inserts current-only fields conditionally in the original order. Required/optional markers, defaults, suggested values, bounds, units, validation and normalization remain unchanged. The shared age is documented in the canonical reference, both manuals and UI descriptions without renaming the setting.

## Staging

1. Inventory, typed lazy accessor, runtime wiring and characterization tests.
2. Flow typing (two advisory mypy findings), serialization/validation checks,
   canonical documentation and EN/RU user guidance for shared freshness.
3. Final differential/compatibility evidence and #40 acceptance after exact-head
   CI, independent review and post-merge CI. Keep #41, #57, #39, #44 and #45
   separate. No change to release 0.1.10 or field calibration.


## Consolidated compatibility evidence (stage 3)

### Accepted stages

- Stage 1: [PR #59](https://github.com/undel-gh/HA-Laundry-Monitor/pull/59),
  reviewed HEAD `82dbc546d1b4a46735bd1b9dc54df97b18ae2c46`,
  merged as `882799819f9bec581acfb542d8298d31daef11bd`;
  identical reviewed/merged tree `12af912d23e86b7ede9c1040acf1ee8c2f25015e`.
  [Validate #663](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/48556035347)
  and [post-merge #664](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/48564039930)
  succeeded 7/7. Independent reviewers reported 704 base/HEAD configurations
  (575 successful constructors, 129 exception cases), eight live-mutation
  cases, exact AST/key/conversion correspondence and no differences.
- Stage 2: [PR #60](https://github.com/undel-gh/HA-Laundry-Monitor/pull/60),
  reviewed HEAD `6ec91789537fee35de1237a4409b15af44646977`,
  merged as `948684c94e2d02c9ae06801b7dc71aaa239a4285`;
  identical reviewed/merged tree `6cd209d20063c58d3d07e545a70b7f325812598b`.
  [Validate #666](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/48566071702)
  and [post-merge #667](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/48573049743)
  succeeded 7/7. Independent reviewers reported identical schema outcomes
  across four hash seeds (84 schemas, 5,208 validation results and hundreds
  of normalization cases), and 34/34 schema checks in a second harness.
  These differential results are attributed to the independent reviews,
  not claimed as author reruns or committed replay harnesses.

| Accepted baseline | Tests (minimum Core) | Line | Branch | Advisory mypy |
| --- | ---: | ---: | ---: | ---: |
| Before #40, #662 | 499 | 97.04% | 88.75% | 16 |
| Stage 1, #664 | 528 | 97.17% | 88.95% | 16 |
| Stage 2, #667 | 533 | 97.18% | 89.02% | 14 |

Supported CI uses Python 3.14 and Core 2026.6.0 / 2026.10.4 / 2026.11.1.
The comparison of the supported minimum-Core logs #664 and #666 removed
exactly the two config-flow findings from #42; no new diagnostic strings.
The remaining 14 belong to #41 (seven) and #57 (seven); mypy stays advisory.
Stage 2 coverage is 2104/2165 statements and 527/592 branches, with the
same 61/65 missing statements/branches as before #40.

### Acceptance traceability

| Issue #40 criterion | Evidence |
| --- | --- |
| Inventory consumers, defaults, lifecycle | This document; #59 inventory and review |
| Typed options; legacy/default/presence/coercion semantics | `test_options.py` (25 keys plus absent-current and malformed values), #59 independent runtime differential |
| Preserve form and persisted keys/types/validation | `test_config_flow.py`, `test_options_flow.py`, #60 independent schema differential |
| Shared age without a new setting | Shared accessor, canonical architecture/specification, EN/RU guides and translation descriptions |
| Options reload | `test_options_flow.py`: new runtime, 30 to 47 seconds applied to both detectors and heating fingerprint |
| Actual source-age boundary | `test_source_freshness_runtime.py`: elapsed 25 s, configured 24/25/26 s, both detectors and current/power freshness |
| Legacy entries, effective vs raw diagnostics, actual storage recovery | `test_storage_integration.py`: valid stored NOT_SEEN or DETECTED; missing/explicit/legacy-string age 30, changed 47, bounds 1/600; real unload, mapping update and setup with a newly loaded HA Store |
| Policy and event compatibility | Existing spin/finish/state-machine/event tests and independent differential reports; new recovery test asserts no duplicate cycle/start/spin/finish/unload/state-change events and preserves cycle identity/statistics |
| Independent heating setting disposition | Deferred: no demonstrated need; separate research and compatibility assessment if field evidence arises |

Stage 3 adds characterization only. The new storage fixture supplies a valid
persisted heating conclusion, not physical telemetry. The test verifies
that matching *effective* fingerprints retain NOT_SEEN, changed ages return
to UNKNOWN, and a latched DETECTED fact survives either case. Cached source
freshness and electrical candidates are not restored. The raw option
projection retains legacy numeric strings and missing keys; detector and
checkpoint values remain numeric. Existing flow tests separately exercise
the OptionsFlowWithReload path; the new recovery test explicitly unloads,
updates the unloaded entry and sets it up with actual serialized storage.

No independent heating freshness setting is justified by the evidence
currently available. Do not equate this architecture acceptance with
detector accuracy across machines or #45 calibration acceptance. No public
event, storage schema, default, manifest, released tag, or installed
calibration change. Final acceptance requires the stage-3 exact-head
supported CI, independent review, maintainer merge and actual-main CI;
record those results in the PR and issue, not as pre-asserted successes here.
