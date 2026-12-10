# Downloadable diagnostics contract

Issue #41. Baseline: `8f7777a0b42fa0c01a24ce949b5c47213af7e87b`, Validate #669.
This document records the existing integration-owned payload, not a new
wire-format version. Stage 1 covers the privacy projection boundary;
subsequent stages will complete the nested report schema, section builders,
contract tests and user guidance.

## Export boundaries and consumers

Both Home Assistant entry points call the same asynchronous report builder
in `diagnostics.py`. Device export appends the sanitized `device` section.
Home Assistant's surrounding diagnostic envelope is outside this integration's
control. Diagnostics are troubleshooting data, not a public entity mirror
or an automation event API. Preserve fields used for field investigations
(including #45), but never automatically export runtime attributes.

| Existing section | Content / source |
| --- | --- |
| config_entry | Entry version/minor_version, redacted title, allowlisted raw data/options |
| sources | Seven fixed source roles; configured/required, alias, available/entity_available, state, timestamps, technical attributes |
| required_sources_unavailable | Required source keys not usable by the runtime |
| runtime | State machine, transition/recovery reasons, timestamps, normalized readings, tracking, rejected transitions and statistics |
| detectors.activity | Thresholds, activity and source evidence, candidate and activity timestamps |
| detectors.spin | Vibration evidence, gate/confirmation path, hybrid, heating and electrical candidate sections |
| detectors.finish | Both finish confirmation paths and quiet/deadline/remaining values |
| detectors.lifecycle | Arming, retention, availability grace and snapshot age |
| storage_snapshot | Allowlisted persisted snapshot, or null if absent |
| device | Device export only: fixed metadata and redacted labels |

Source `available` means usable by runtime; `entity_available` is HA state
availability. Power/current must pass their respective unit/number validation;
energy uses separate numeric validation. Unconfigured and missing entities
retain the existing explicit null and false fields. Raw saved options are not
substituted with effective defaults or converted to numeric values in the
configuration section; effective detector settings belong in detector sections.
Both spin/heating use the same configured source age (#40).

## Sanitized projection contract (stage 1)

The projections in `diagnostic_privacy.py` remain the sole allowlist and
redaction boundary for user-controlled inputs. Type annotations describe
the output, not a promise that raw mappings are trustworthy.

| Projection | Output type | Key / absence contract |
| --- | --- | --- |
| SourceAliases.project | ConfigProjection: dict[str, DiagnosticScalar] | Only present known keys: 7 source keys, name, 2 flags and 24 numeric keys |
| safe_source_attributes | dict[str, str or null] | Only present device_class, state_class, unit_of_measurement |
| safe_snapshot | SnapshotProjection: dict[str, DiagnosticScalar or list[str or null]] | Fixed 21 fields, missing scalar fields become null; missing evidence list becomes empty list |
| safe_device_metadata | dict[str, str or null] | Fixed name, name_by_user, manufacturer, model |

`DiagnosticScalar` is bool, int, float, str or None. This is a closed scalar
union, not an unrestricted object or arbitrary JSON tree. Numeric projections
retain finite int/float values and valid numeric strings unchanged; booleans
are not accepted as numbers. Boolean projections retain actual bool or null,
not coerced truthiness. Labels retain null or recognized strings; invalid
present values become `**REDACTED**`. The unit allowlist is the existing HA
converter vocabulary plus explicit incompatible/wrong-case examples. A
read-only membership type permitting None models the actual converter sets;
None still follows the existing early return and does not widen accepted
string labels. Unknown keys are discarded rather than serialized.

Source aliases are local to the report; identical identifiers share an alias,
distinct identifiers do not collide, and aliases cannot equal reserved raw
identifiers. The source-domain prefix is restricted to the known domains
or the fallback source prefix. The allocation order remains unchanged.
Names and titles are redacted; known product metadata, reason codes and
transition endpoints retain the existing bounded vocabulary. The timestamp
projection accepts timezone-aware ISO strings, emits canonical ISO strings,
and redacts malformed or naive strings. An evidence list/tuple is projected
element by element; an invalid container is redacted as a whole. Snapshot
projection does not confer recovery validity; storage validates independently.

No arbitrary dataclass/attribute/dictionary serialization is permitted.
Do not mutate live entry mappings, source state, runtime, registry or storage.
Even a sanitized export can reveal activity schedules, timestamps and power
patterns; inspect the whole downloaded file before sharing. Only synthetic
fixtures are used for regression tests. No real household diagnostics belong
in public tests or issues.

## Staging and acceptance

1. Type the existing privacy projections and resolve seven advisory mypy
   diagnostics without changing accepted values, allowlists or redaction.
   Characterize scalar types, presence, collision behavior and snapshot shape.
2. Define explicit nested report types and extract section-specific builders.
   Preserve exact field names, order, values, nulls and entry/device parity;
   compare base and candidate exports with fixed time and synthetic sources.
3. Complete end-to-end report contract tests and canonical/EN-RU guidance,
   including idle/active/recovered states and optional/invalid sources.
   Final acceptance requires independent review and exact-head/post-merge
   supported CI. No schema migration, new report version field, detector,
   event, persistence or entity behavior change. Keep #37 privacy guarantees.

Baseline #669: 548 tests on minimum Core, line 2104/2165 (97.18%),
branch 527/592 (89.02%), advisory mypy 14 in four files. Stage 1 targets
removing only seven diagnostic_privacy.py diagnostics; #57 retains seven.
