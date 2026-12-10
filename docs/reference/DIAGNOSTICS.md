# Downloadable diagnostics contract

Issue #41. Baseline: `8f7777a0b42fa0c01a24ce949b5c47213af7e87b`, Validate #669.
This document records the existing integration-owned payload, not a new
wire-format version. Stage 1 types the privacy projection boundary. Stage 2
specifies the nested report and splits the builder without changing its
payload. Stage 3 pins end-to-end contracts and EN/RU user guidance.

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

## Typed report and section builders (stage 2)

The explicit field/type declarations live in
[`diagnostic_schema.py`](../../custom_components/laundry_monitor/diagnostic_schema.py).
They describe ordinary JSON-compatible dictionaries; no runtime validation,
new serialization layer, schema-version key or data migration is introduced.
Every declared field is required except the top-level `device` field, which
is present only for the device export. Nullable fields remain present with
null values when the corresponding observation, configuration or evidence
is absent. False and zero are valid values, not absence.

| Section / path | Declared type | Builder |
| --- | --- | --- |
| Root | DiagnosticsReport | _async_build_diagnostics |
| config_entry | ConfigEntryDiagnostics | _config_entry_diagnostics |
| sources (each of seven roles) | SourceDiagnostics | _source_diagnostics |
| required_sources_unavailable | list[str] | shared root builder |
| runtime | RuntimeDiagnostics | _runtime_diagnostics |
| runtime.statistics | RuntimeStatistics | _runtime_statistics |
| detectors | DetectorDiagnostics | _detector_diagnostics |
| detectors.activity | ActivityDiagnostics | _activity_diagnostics |
| detectors.spin | SpinDiagnostics | _spin_diagnostics |
| detectors.spin.hybrid | HybridDiagnostics | _hybrid_diagnostics |
| detectors.spin.heating | HeatingDiagnostics | _heating_diagnostics |
| detectors.spin.electrical_candidate | ElectricalCandidateDiagnostics | _electrical_candidate_diagnostics |
| detectors.finish | FinishDiagnostics | _finish_diagnostics |
| detectors.lifecycle | LifecycleDiagnostics | _lifecycle_diagnostics |
| storage_snapshot | SnapshotProjection or null | safe_snapshot |
| device | dict[str, str or null], device-only | safe_device_metadata |

The 13 TypedDict declarations specify fixed report sections. The source-role
mapping retains the existing seven-role definition in the builder, rather
than introducing a competing role inventory into its type. Raw config and
options maps remain presence-dependent sanitized ConfigProjection values;
source attributes and device metadata retain the bounded string/null
projections, and the 21-field snapshot retains the sanitized
SnapshotProjection contract from stage 1. Their fixed/allowlisted key sets
are pinned by tests, not inferred from arbitrary attributes.

The root builder still creates one SourceAliases object across entry data
and options, builds all source diagnostics in the existing order, awaits
one storage read, and only then reads the config/runtime/detector sections.
Section extraction adds no await, mutation, extra store access or caching
of live detector values; it preserves the original evaluation order,
including time-dependent property reads. Exporters share the same builder;
device metadata is appended after the common payload. Both continue to
return plain dict objects.

Effective thresholds, rolling medians and energy/power/current readings
retain numeric values or null. Count and configuration timing fields are
integers; elapsed durations, confidence and coverage retain their existing
floating-point values. Activity and freshness flags are booleans, with null
allowed where a current, door or vibration observation is absent or current
corroboration is not evaluable. State/gate/confirmation codes are existing
strings, with null for absent path or gate context. Timestamps remain ISO
strings or null. Source state strings are deliberately different from
normalized runtime readings. Both finish confirmation names are preserved
even where their current values coincide. See the field declarations for
per-field nullability.

The independent wire-key inventory in test_diagnostics.py pins the order
and membership of all fixed nested sections, including source roles,
source fields and storage snapshot fields, without deriving the inventory
from the declared types. It also checks the typed key inventory and device
export parity with a controlled live duration. Separate tests pin alias
allocation across multiple reserved identifiers and fallback domains.
Stage 3 extends this inventory with the end-to-end value/type matrix below.
Independent base/HEAD differential verification is recorded under stage 2
acceptance evidence.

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

Stage 1 accepted: [PR #62](https://github.com/undel-gh/HA-Laundry-Monitor/pull/62),
reviewed HEAD `e0118d6a99ebe3337571faf0f1b981d85b0aa032`, merged
`97d5e25368fdafb054fe79cc81cd4d5ea9491ee1`, reviewed/merged tree
`bc36caa060589305b1d42d86cbca05bb3d6d79e8`.
[Validate #671](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/48583957627)
and [post-merge #672](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/48591062584)
7/7 SUCCESS. Minimum Core: 571 passed, line 2111/2168 (97.37%), branch
530/592 (89.53%), advisory mypy 7 in three files (all #57). Independent
reviewers reported unchanged projection behavior; the [archived differential
report](https://github.com/undel-gh/HA-Laundry-Monitor/pull/62#issuecomment-7592479816)
records 12,126 scenario runs with no observed differences (reviewer evidence,
not an author rerun).


Stage 2 accepted: [PR #63](https://github.com/undel-gh/HA-Laundry-Monitor/pull/63),
reviewed HEAD `3326939a469859e5014598bde562002eba5895f2`, merged
`15e80c33ccd45e858005f840fdcee1ca94f98d18`, reviewed/merged tree
`36ad1ba4fd74b59d232f7d693eb8311078e5a185`.
[Validate #673](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/48592726147)
and [post-merge #674](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/48598711384)
7/7 SUCCESS. Minimum Core: 575 passed, line 2150/2206 (97.46%),
branch 531/592 (89.70%), advisory mypy 7 in three files (all #57).
The [archived first review](https://github.com/undel-gh/HA-Laundry-Monitor/pull/63#issuecomment-7593586979)
reports eight identical base/HEAD report pairs across four fixed-time
synthetic scenarios, 1,936 identical trace events per revision, recursive
schema validation and successful negative controls (changed value and
reordered runtime/detector reads).
The [second review](https://github.com/undel-gh/HA-Laundry-Monitor/pull/63#pullrequestreview-6284353965)
reports 52 scenarios across both exporters (104 identical base/HEAD pairs),
byte-identical JSON and evaluation traces, and AST identity after inlining
the eleven builders. Each exporter reads storage once, after source reads
and before runtime/detector evaluation. These are attributed independent
review results; the original harnesses/corpora are not committed artifacts
or author reruns.

## End-to-end contracts (stage 3)

The regression matrix in `test_diagnostics.py` exercises actual HA setup
and source state objects, both diagnostic entry points, synthetic active
runtime evidence and real serialized HA Storage recovery. It controls
elapsed-time reads for deterministic comparison. The following scenarios
pin value semantics independently of the schema declarations.

| Scenario | Runtime / evidence | Source / persisted context |
| --- | --- | --- |
| Idle, zero | Valid numeric 0.0, no active cycle or heating/electrical evidence | Raw state "0"; optional sources absent; no snapshot |
| Idle, missing required source | Power null | Configured, no state/timestamps, both availability flags false, required list contains power |
| Idle, unavailable required source | Power null | Raw unavailable token and timestamps retained; required list contains power |
| Idle, incompatible unit | Power/current null | Power reports 45 V and optional current reports 0.5 V; HA state available, readings unusable; configured plug missing; only power required |
| Idle, private malformed report | Power null | Source text/unit redacted; private/unknown keys omitted |
| Active | Running, normalized 120 W/0.5 A, 12 kWh, electrical candidate with 25 s coverage and no confirmed spin | Real source reports; raw legacy string thresholds and effective numeric thresholds; actual saved cycle snapshot |
| Recovered heating DETECTED | Running, heating detected timestamp retained, no cached electrical/heater-active freshness | Valid stored fingerprint and previous-cycle statistics; stored reason distinct from runtime recovery reason |
| Recovered heating NOT_SEEN | Running, compatible no-heating conclusion retained, no cached source freshness | Valid matching fingerprint; previous-cycle statistics and zero energy preserved |
| Expired active snapshot | Idle recovery fallback; active timing cleared; independent laundry/statistics retained | Fallback checkpoint, no restored transient evidence |

Every case serializes both reports with non-finite numbers disallowed and
checks the decoded JSON recursively against the declared types, including
the scalar/list projection unions. A bool is not an int; required nullable
keys cannot disappear. Negative controls mutate test copies to verify
these distinctions. The independent wire-key inventory checks order and
presence of all fixed nested sections and all seven source roles, including
the complete snapshot when present. Source availability/aliases, runtime
state/reason, detector settings/evidence, timing, statistics, raw/effective
options and persisted fields have explicit expected values. The device
export must match the common JSON byte-for-byte after removing only device
metadata. Privacy sentinels must not appear in either JSON export; entry
data/options and stored snapshot remain unchanged, and exporting emits
no public cycle events. Other existing diagnostics, privacy and storage
tests continue to cover unit conversions, corruption, and detector-specific
behavior. These synthetic contract tests are not field calibration or
accuracy evidence.

### Differences from entities and HA envelope

The downloadable payload is a point-in-time view of integration-owned
diagnostics, including live runtime properties, detector internals and the
latest decoded persisted snapshot. It is not necessarily an atomic
snapshot across HA sources and storage, and is not a complete history.
Disabled diagnostic entities and limited Recorder publication cadence do
not remove report fields. In particular, live elapsed time may differ
from a transition-time entity snapshot. Raw source state strings and
allowlisted saved options are not the same as normalized readings and
effective numeric detector settings. Persisted conclusions/statistics and
live diagnostic evidence have different lifetimes; a stored reason can
differ from the restored runtime reason. No new wire-format version field
is introduced.

See the user-facing guidance in the [English manual](../guides/USER_MANUAL.en.md)
and [Russian manual](../guides/USER_MANUAL.ru.md). The privacy warning applies
to the whole downloaded file, including its surrounding HA envelope and
filename, not just the integration-owned data. The [architecture](ARCHITECTURE.md)
links this contract; entity behavior remains independent.

## Acceptance traceability

| Issue 41 criterion | Evidence |
| --- | --- |
| Explicit documented section, type, null and availability contract | diagnostic_schema.py, this document, independent key inventory and recursive wire tests |
| Section-specific builders with clear responsibilities | PR #63, eleven extracted builders and unchanged source validation; structural and runtime differential reviews |
| Required keys/types and both exports; source faults, idle/active/recovered | test_diagnostics.py matrix and existing unit/recovery/diagnostic contracts |
| Explicit allowlists, pseudonymization, no arbitrary serialization | PR #62, test_diagnostic_privacy.py, existing entry/device privacy tests, multiple-reserved-alias case and end-to-end sentinel checks |
| Canonical documentation and EN/RU entity distinctions | This document, architecture and both manuals |
| Seven advisory privacy typing findings | PR #62 / Validate #671 and #672; zero diagnostic_privacy.py findings; seven residual diagnostics under #57 |

| Baseline | Minimum-Core tests | Line | Branch | Advisory mypy |
| --- | ---: | ---: | ---: | ---: |
| Before Issue 41, #669 | 548 | 97.18% | 89.02% | 14 |
| Stage 1, #672 | 571 | 97.37% | 89.53% | 7 |
| Stage 2, #674 | 575 | 97.46% | 89.70% | 7 |

Stage 3 changes tests and documentation only. Its exact-HEAD supported
CI, independent reviews, maintainer merge and actual-main CI must be
recorded before final issue acceptance. No new production behavior,
diagnostic wire key, migration, detector/entity/public event, release,
or installed calibration change. Issue #57 residual typing and #45
field experiments remain separate. This is not a release signoff.
