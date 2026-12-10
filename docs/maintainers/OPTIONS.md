# Runtime option contract and inventory

Issue #40, stage 1. Baseline: `cc3a085d681325dd26dd2c12bb3543edda6f45c4` (Validate #662).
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
