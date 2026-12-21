# Static analysis and coverage

This maintainer workflow supports [issue #42](https://github.com/undel-gh/HA-Laundry-Monitor/issues/42). It is independent of the installed integration and does not change the detector calibration or runtime behavior.

## Environment and required checks

Use Python 3.14 and the same pinned tooling as the Validate workflow. Keep separate environments for each supported Core and fixture combination (minimum 2026.6.0, legacy 2026.10.4, previous 2026.11.1, current 2026.12.2). Never install both Home Assistant pytest fixture distributions in one environment. The required lint families E/W/F/I/UP and selected rules SIM102, SIM114, TRY004 are configured in `ruff.toml`; the workflow uses Ruff 0.16.8. Both lint and formatting are required within the existing `Ruff check` job. No CI step writes fixes back to the repository.

```sh
python -m pip install ruff==0.16.8 markdown-it-py==4.0.0
ruff check custom_components tests scripts
ruff format --check custom_components tests scripts
python -m unittest discover -s scripts -p test_check_doc_links.py
python scripts/check_doc_links.py
```

## Temporary test dependency constraint (Issue #82)

All four Core-specific requirements files include
`requirements_test_constraints.txt` via pip's `-c` option, for both
local development and CI. The shared constraint selects
`habluetooth==9.0.0` when the transitive dependency is required; it
does not add an integration runtime dependency. The CI pip cache
hash includes both the matrix requirements and the shared constraint.

Scheduled [Validate #732](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/50606490358)
(2026-12-20) passed 689 tests in each environment; scheduled
[Validate #733](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/50780299065)
(2026-12-21) produced 689 setup errors in each, on the same main
commit `7788ce8808d05ffc920ed202c12f2fdf7c29de95`.
In all four installed-package lists, the only version change was
`habluetooth` 9.0.0 to 10.0.1; `pip check` still passed.
The shared pytest Bluetooth fixture patches
`habluetooth.util.recover_adapter`, which is absent in 10.0.1.
This is a fixture compatibility failure, not a failing integration
test body. See [Issue #82](https://github.com/undel-gh/HA-Laundry-Monitor/issues/82).

Revisit the temporary constraint when upstream dependency/fixture
compatibility changes or a Core/fixture pin is updated. Before
removing it, replay clean unconstrained installs in separate Python
3.14 environments for every supported pin; record the resolved
habluetooth version, successful `pip check`, exact Core/fixture
version checks and full regression results, including the minimum
coverage and existing validation gates. If a supported older pin
still needs the constraint, scope it to that environment rather
than weakening verification. Do not remove it merely because one
newer Core passes. Whole-environment locking and floating-dependency
canaries are separate policy work.

## Required read-only formatting (stage 6)

Stage 5 applied the pinned Ruff 0.16.8 formatter mechanically in a separate PR (#55). The post-merge baseline is 54/54 Python files already formatted. The existing `Ruff check` job now runs `ruff format --check custom_components tests scripts` directly: exit 0 passes; any nonzero exit fails the job, including formatting differences (1) and tool failures. No exit-status override, `continue-on-error`, or write-mode formatter is used. The existing required check name is preserved; no new job or branch-protection change is needed.

To repair formatting locally, use the same pinned Ruff version and run `ruff format custom_components tests scripts`, inspect the diff, then rerun the read-only checks above. Separate mechanical formatting from semantic changes when reviewing.

The configured Python target is `py314`. Stage 5 formatting uses PEP 758 syntax for multiple exception types without an `as` clause (for example, `except ValueError, OverflowError:`). This syntax requires Python 3.14 or newer to parse. Use Python 3.14 for development, compilation and supported regression tests; do not assume the formatted source parses on Python 3.13 or older. The supported Home Assistant floor remains Core 2026.6.0; this is not a new supported-runtime requirement.

## Baseline and additional advisory inventory

The audit used Ruff 0.17.6 and reported 71 findings beyond the existing gate. Do not equate that reported selection with the actual default selection of the pinned version. Reproduce the pinned inventory separately for production, tests and scripts:

```sh
ruff_inventory() {
    local status=0
    ruff check "$@" || status=$?
    case "$status" in
        0|1) return 0 ;;
        *) return "$status" ;;
    esac
}

ruff --version
for scope in custom_components tests scripts; do
    ruff_inventory --isolated --target-version py314 --statistics "$scope" || exit $?
    for rules in E,W,F I UP SIM TRY; do
        ruff_inventory --select "$rules" --statistics "$scope" || exit $?
    done
    ruff_inventory --select I,UP,SIM,TRY --output-format concise "$scope" || exit $?
done
# Make documented TRY004 exceptions visible; findings here are advisory.
ruff_inventory --select TRY004 --ignore-noqa --output-format concise custom_components tests scripts || exit $?
```

The lint inventory runs in Bash. Its wrapper accepts only exit codes 0 (clean) and 1 (findings); any other nonzero status is propagated and terminates the inventory. No `--exit-zero` override is used. These inventory commands do not fix files. Formatting is checked separately by the required read-only step. I (import sorting), UP (Python modernization), SIM102, SIM114 and TRY004 are required. The rest of the SIM and TRY families remain advisory. The inventory continues to show E/W/F, I and UP separately for comparability with the stage 1 baseline. The stage 3 UP017 cleanup replaces only test uses of `timezone.utc` with the equivalent `datetime.UTC` alias (available since Python 3.11); the supported test matrix uses Python 3.14. Review each proposed rule and change before expanding the required selection. Prefer isolated mechanical import/format commits and review semantic modernization separately; do not use blanket unsafe fixes. The required read-only format gate was enabled only after the full scoped tree was clean in stage 5. Preserve fixture behavior and all existing checks.

## Selected SIM/TRY rules and exception disposition (stage 4)

The observed SIM102 (nested conditions) and SIM114 (identical branches) are required after behavior-preserving cleanup. In the link checker, the combined AND guard still reads anchors only for Markdown targets. In the spin detector, the combined OR guard preserves the condition order, short-circuit evaluation and the tri-state current corroboration result; power candidacy and all detector thresholds are unchanged.

TRY004 is required except at the two existing boolean-rejection raises in `_optional_finite_float` and `_optional_positive_int` in `storage.py`. Each has a line-local `# noqa: TRY004` and a reason. Booleans are invalid numeric storage values even though they are integer subclasses. Retain the existing ValueError contract rather than change exception types for style. Callers already handle both ValueError and TypeError; a change to TypeError is not established to break recovery, but offers no demonstrated benefit here. Safe wrappers continue to degrade invalid optional values to None. Tests pin both rejection and degradation. No global or per-file ignore, and no new blanket exception policy.

The separate read-only TRY004 inventory with `--ignore-noqa` keeps these two intentional exceptions visible in CI logs. Expect exactly two such findings in the current tree, both in the named helpers; normal required lint must be clean. This inventory is not an additional failure gate for findings, and is not permission to add further suppressions. Review any change in the exception inventory. Other SIM/TRY rules remain in the broader advisory inventory. Do not equate zero unsuppressed findings with zero raw diagnostics.

Coverage and test counts may change from stage 3 because equivalent branch consolidation changes coverage's source-level opportunities and this stage adds focused regression cases. Compare numerator and denominator, missing paths, and actual test counts before accepting the new baseline. Do not use a fixed percentage target.

## Coverage on supported minimum Core

Create a clean Python 3.14 environment using `requirements_test_min.txt`. The pinned legacy fixture dependency currently supplies coverage 7.14.0. CI asserts that version and verifies the exact Core and fixture versions before running the full suite.

```sh
python -m pip install -r requirements_test_min.txt
python -m pip check
python -m coverage --version
python -m coverage run --rcfile=.coveragerc -m pytest -vv --tb=short
python -m coverage report --rcfile=.coveragerc
python -m coverage json --rcfile=.coveragerc -o /tmp/laundry-coverage.json
```

The source scope includes the integration package, including unexecuted Python modules; tests, scripts, dependencies and Home Assistant itself are outside the measured source scope. No additional path or branch exclusions are configured; coverage's built-in exclusions still apply. CI prints separate statement and branch ratios from the JSON totals, as well as file-level missing-line/branch reporting and the pytest summary. Record actual passed/skipped counts and any omitted or excluded code when reviewing the baseline. Do not compare this directly to the historical audit's 97% line coverage on unsupported Core 2026.2.1 with omitted tests. No percentage threshold is imposed. The minimum regression suite runs once under coverage; legacy/current suites are unchanged.

## Advisory mypy evaluation

After the minimum regression and coverage checks, CI attempts installation of mypy 1.19.1 into that environment, checks dependencies and analyzes only the integration package with Python 3.14 targeting. Imported modules are followed silently (their own diagnostics are not the target); missing imports are not globally ignored. The initial evaluation is advisory, including installation or tool failures; distinguish those failures from actual type findings. Do not interpret a green aggregate check as a successful mypy evaluation. The advisory step can exit 1 for genuine type findings and display a GitHub Actions error annotation even when the containing minimum-test job and aggregate check succeed. Verify the step logs and job conclusion separately.

```sh
python -m pip install mypy==1.19.1
python -m pip check
python -m mypy --version
python -m mypy --python-version 3.14 --follow-imports=silent --no-incremental --show-error-codes custom_components/laundry_monitor
```

Record the exact tool/environment, findings, and justified exceptions before considering a required type gate. Strict mypy is not assumed to pass.

### Recorded advisory baseline and disposition (stage 7)

The verified stage 6 merge baseline is commit `3812cf4cdddc450a39a7d1b57e4e9490e3a93c9c`, [Validate #660 / 48352162235](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/48352162235), minimum job 148475392077. Python 3.14.10, Core 2026.6.0, pytest-homeassistant-custom-component 0.13.336, mypy 1.19.1, dependency check successful. The command above reported **16 errors in 5 files (19 source files checked)**. This is a genuine non-clean type-check result, not a mypy pass or an installation failure. The supported runtime regression suites passed on all three Cores.

The following disposition covers every diagnostic in that exact baseline. Line numbers identify the baseline and may move in later changes. Grouped rows account for all messages at the listed sites.

| Site and count | Diagnostic | Assessment and follow-up |
| --- | --- | --- |
| `spin.py:261` (3) | `operator`: float >= None; float <= None; None left operand for >= | Narrowing relationship lost through the separate power_ready boolean. Its guard checks threshold and median presence, freshness and coverage before comparison. Express the same short-circuit conditions in a way mypy can prove, preserving power candidacy and current corroboration. [#57](https://github.com/undel-gh/HA-Laundry-Monitor/issues/57), coordinate with #44. |
| `storage.py:258` (1) | `arg-type`: LaundryCycleState or None passed as cycle_state | Invalid enum values are recorded and rejected before construction; mypy cannot infer that an empty invalid set proves a valid enum. Typed validated identity boundary, preserving all collected corruption fields. #57 / #44. |
| `storage.py:259` (1) | `arg-type`: Any or None passed as last_transition_reason | Existing nonempty-string validation and aggregate invalid-field rejection are not reflected in the inferred type. Same validated boundary; no coercion of corrupt data. #57 / #44. |
| `storage.py:262` (1) | `arg-type`: Any or None passed as laundry_present | Existing boolean validation and aggregate rejection are not reflected in the inferred type. Preserve actual boolean-only mandatory field semantics, not truthiness coercion. #57 / #44. |
| `config_flow.py:187` (1) | `typeddict-item`: str instead of TextSelectorType | Runtime-accepted text selector literal is narrower in HA's declared API. Verify the supported typed enum value and equivalent selector serialization. [#40](https://github.com/undel-gh/HA-Laundry-Monitor/issues/40). |
| `config_flow.py:258` (1) | `misc`: cannot infer dictionary key type KT | Conditional schema dictionary unpack alongside Voluptuous markers needs an explicit schema mapping contract; preserve required/optional keys, defaults and conditional current options. #40. |
| `sensor.py:40` (1) | `attr-defined`: UnitOfRatio missing in homeassistant.const | Minimum-Core compatibility boundary: existing guarded import intentionally falls back to PERCENTAGE when UnitOfRatio is unavailable; newer Core uses the enum. Verify both supported API paths, not just string equality. Preserve minimum compatibility. #57. |
| `diagnostic_privacy.py:116` (1) | `arg-type`: set[str or None] instead of set[str] | HA converter unit vocabulary typing includes None; _allowed already returns for None before string membership. Model the bounded vocabulary accurately without broadening the accepted labels. [#41](https://github.com/undel-gh/HA-Laundry-Monitor/issues/41). |
| `diagnostic_privacy.py:188` (1) | `arg-type`: object instead of set[str] | Mixed allowlist sets cause overly broad inference of mapping values. Explicit attribute-to-allowlist type, preserving the fixed keys and membership checks. #41. |
| `diagnostic_privacy.py:235` (1) | `misc`: generator tuple contains bool, str or None | SourceAliases.project initially infers string-or-null dictionary values, then deliberately inserts sanitized flags. Declare the actual heterogeneous projection, including redaction/null. #41. |
| `diagnostic_privacy.py:238` (1) | `misc`: generator tuple contains int, float, str or None | Same projection inference for sanitized numeric values. Preserve numeric values, redaction and legacy numeric strings. #41. |
| `diagnostic_privacy.py:276` (1) | `assignment`: bool, str or None assigned to str or None | safe_snapshot initially infers string-or-null values then inserts sanitized flags. Explicit snapshot projection contract. #41. |
| `diagnostic_privacy.py:287` (1) | `assignment`: int, float, str or None assigned to str or None | Same snapshot projection inference for sanitized numeric values. #41. |
| `diagnostic_privacy.py:292` (1) | `assignment`: list[str or None] or str assigned to str or None | Same snapshot projection inference for sanitized timestamp list or redaction marker. Preserve list element nullability and redaction. #41. |

All 16 messages are retained in the advisory inventory; none are suppressed or declared fixed. Two flow diagnostics are tracked in #40, seven privacy/schema diagnostics in #41, and six detector/snapshot narrowing diagnostics plus one HA API compatibility diagnostic in #57 (seven total). #57 coordinates detector/snapshot work with #44, without making unrelated sensor compatibility part of runtime decomposition.

Source inspection identifies validation/type-inference boundaries, heterogeneous projection types and a supported-version import boundary. It does not establish an invalid detector comparison, corrupt snapshot acceptance, changed option validation, private data disclosure or unsupported minimum-Core import at runtime. Passing tests do not prove the absence of all type-related defects. Existing tests exercise missing thresholds and stale sources, corrupt and valid snapshots, config/options flows, both diagnostics exports and percentage sensor metadata; the follow-up issues specify additional narrowing/schema/compatibility checks as appropriate.

**Disposition:** retain the current advisory mypy command and continue-on-error policy. Do not mix detector, snapshot, flow or privacy contract refactors into the final CI acceptance PR. No new type ignores, global missing-import ignores, unchecked widening to Any or mandatory type gate. The 16-message baseline is a historical reference, not an accepted error-count budget or a fixed numerical threshold. Inspect actual mypy messages and tool/dependency success in reviews; investigate new or changed findings. Re-evaluate the residual findings in #40/#41/#57 and only propose promotion separately after a stable clean supported baseline and documented exceptions. Compatibility-sensitive typing must be checked on the relevant supported versions; the current automated mypy baseline is minimum Core only. A strict mandatory mypy gate is not required by #42.

## Issue #42 acceptance evidence (stages 1–7)

The staged PRs and their post-merge exact-SHA runs are the audit trail. Each of the first six stages was independently reviewed and validated before the next stage. The following runs succeeded on the actual squash-merge commit, not an earlier candidate:

| Stage | PR | Main SHA | Post-merge validation |
| --- | --- | --- | --- |
| 1 — explicit configuration and baseline | [#50](https://github.com/undel-gh/HA-Laundry-Monitor/pull/50) | `5ba954ed0841c16fa87d2cf470a0f3bd661c44a3` | [#646](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/48268227511), 7/7 |
| 2 — import sorting | [#51](https://github.com/undel-gh/HA-Laundry-Monitor/pull/51) | `85b764feace058a14d657d18741497fb8dc5d222` | [#649](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/48277407622), 7/7 |
| 3 — UP017 and UP gate | [#52](https://github.com/undel-gh/HA-Laundry-Monitor/pull/52) | `200d36faef13346b6a4e9596236bda2f835ad90f` | [#651](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/48289731375), 7/7 |
| 4 — selected SIM/TRY and justified exceptions | [#53](https://github.com/undel-gh/HA-Laundry-Monitor/pull/53) | `745219544fd6e0275e4657d1b22cd2aafb56bceb` | [#653](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/48322269085), 7/7 |
| 5 — mechanical formatting | [#55](https://github.com/undel-gh/HA-Laundry-Monitor/pull/55) | `d701847f62d9cbe036a61103324426bd66f47150` | [#657](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/48344812338), 7/7 |
| 6 — required format gate | [#56](https://github.com/undel-gh/HA-Laundry-Monitor/pull/56) | `3812cf4cdddc450a39a7d1b57e4e9490e3a93c9c` | [#660](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/48352162235), 7/7 |

The temporary formatter rehearsal PR #54 was closed without merge; it is not an accepted implementation stage. Stage 7 records the advisory type disposition and final acceptance evidence without changing Python source or workflow. Its own exact-HEAD CI, independent reviews, merge and post-merge validation must be recorded before closing #42.

| Pinned Ruff inventory | Stage 1 production | Stage 1 tests | Stage 1 scripts | Stage 6 unsuppressed |
| --- | ---: | ---: | ---: | ---: |
| E/W/F | 0 | 0 | 0 | 0 |
| I001 | 7 | 19 | 0 | 0 |
| UP017 | 0 | 42 | 0 | 0 |
| SIM114 | 1 | 0 | 0 | 0 |
| SIM102 | 0 | 0 | 1 | 0 |
| TRY004 | 2 | 0 | 0 | 0 |
| Total | 10 | 61 | 1 | 0 |

Ruff 0.16.8 isolated default inventory and named-family inventory were measured separately in #646; they happened to report the same counts on that tree, not a general equivalence of rule selection. 72 initial diagnostics: 70 resolved and two documented line-local TRY004 exceptions, visible at storage.py:289 and :309 in the stage 6 raw inventory. Required E/W/F/I/UP/SIM102/SIM114/TRY004 is clean. Broader SIM/TRY stays advisory. Stage 5 formatted 43 files (11 already clean); all 54 now pass the required read-only format step. The existing active [Ruff for main ruleset](https://github.com/undel-gh/HA-Laundry-Monitor/rules/27128005) requires Ruff check, HACS, Hassfest and aggregate Tests; its status-check policy is strict. No protection changes were needed.

| Supported regression baseline | Stage 1 (#646) | Stage 6 (#660) |
| --- | ---: | ---: |
| Pytest passed per Core | 488 | 499 |
| Covered statements / total | 1999/2061 (96.99%) | 1998/2059 (97.04%) |
| Covered branches / total | 514/580 (88.62%) | 513/578 (88.75%) |
| Measured integration files | 19 | 19 |
| Advisory mypy errors | 16 in 5 files | 16 in 5 files |

The 11 extra cases are from stage 4, whose equivalent guard consolidation changed source statement/branch denominators; the stage 4 coverage delta was explained in PR #53. Stage 5 per-file coverage counts and diagnostic messages were unchanged despite line shifts. Coverage 7.14.0 on minimum Core 2026.6.0 with Python 3.14.10 and fixture 0.13.336; only the integration is measured. Tests, scripts, dependencies and HA itself are outside the coverage source scope; no additional path or branch exclusions were introduced. Independent minimum-Core reviews reported zero excluded lines. All 499 tests passed on each supported Core in #660 with no skipped cases reported in the summaries; current Core reported five warnings. No arbitrary coverage target or coverage failure threshold.

The full matrix remains minimum 2026.6.0 / legacy 2026.10.4 / current 2026.11.1 with separate pinned fixture environments (0.13.336 / 0.13.375 / official 2026.11.1), compile checks and stable aggregate Tests. The release audit workflow, manifest, HA minimum and release versions remain unchanged across these stages; release verifier Python code received only the independently reproduced formatting changes in stage 5. Markdown checker tests and link validation remain required (stage 6: 9 tests, 21 files, 92 local links, zero errors). Newly documented external references are intentionally not fetched by the link checker.

The original #42 acceptance criteria are addressed by the explicit pinned configuration/inventory, reviewed rule and exception decisions, separate formatter-only change and required format gate, supported line/branch measurement, explicit advisory mypy evaluation and disposition, and preserved CI/review contracts. Closure is conditional on the stage 7 PR completing its own review and post-merge checks. Residual typing work remains open under the named follow-up issues; this is not a claim of clean mypy, complete architecture cleanup or overall 1.0.0 release readiness.

## Review and disposition

Keep the baseline measurement separate from lint fixes, formatting changes and gate promotion. Capture results on the exact PR HEAD, review against the issue acceptance criteria, preserve stable required check names, and confirm the full supported matrix and independent review before merging. Record post-merge CI on the actual merge SHA. No runtime or release change is required for baseline measurement.

## Issue #57 — residual typing dispositions

### Stage 1 — electrical candidate narrowing (candidate)

Accepted Issue #39 final baseline: main
`e59ea4f3a4124dd523eb55357d24cf1b94890c6d`,
[Validate #707](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/49365077911)
8/8 SUCCESS, 643 tests per Core across 2026.6.0 / 2026.10.4 /
2026.11.1 / 2026.12.2. Minimum coverage lines 2279/2328,
branches 582/634, combined 2861/2962. Seven exact mypy diagnostics:
three spin.py operator, three storage.py arg-type and one sensor.py
attr-defined. No new advisory findings after #39.

Use three independent narrow dispositions for #57: electrical
candidate, validated snapshot identities and HA unit compatibility.
Stage 1 removes the intermediate power_ready boolean and keeps the
threshold, freshness, median availability, coverage and comparison
in one short-circuit expression, in their original order. Mypy can
narrow the Optional values at the comparison. Both old and new
expressions return bool for the declared numeric inputs. No casts,
assertions, type ignores, threshold/default changes or modification to
current corroboration, candidate_since, detector history or spin policy.
The bool wrapper in the old expression is redundant for these boolean
operands. Storage and sensor typing remain separate stages.

Add ten power readiness cases (missing/disabled/stale/no median,
coverage and threshold boundaries, zero threshold and zero sample)
and one repeated evaluation/loss/recovery sequence with independent
current corroboration. Existing test_spin cases remain unchanged.
The new tests characterize the prior behavior as well as the candidate:
run the same test file against both exact base and candidate
spin.py on the common minimum pin. For an independent disposable
checkout of base, copy only the candidate test_spin.py into the
same test path, then run:

```sh
python -m pytest -q tests/components/laundry_monitor/test_spin.py
python -m mypy --python-version 3.14 --follow-imports=silent --no-incremental --show-error-codes custom_components/laundry_monitor
```

Record exact base/head IDs and results, including the seven original
diagnostics and the expected four remaining diagnostics at Stage 1.
For differential verification, compare the complete
ElectricalSpinEvaluation across identical time-ordered input
sequences on exact base/head implementations, not merely final
candidate booleans. Include absent thresholds, source loss, stale
boundaries, zero, repeated evaluations and current independence.
The additional tests are expected to pass on both implementations;
their results and the exact diagnostic/coverage delta are pending
pinned CI and independent reproduction. No new mandatory mypy gate.
Expected 654 tests per Core; no change to requirements, workflow,
schema, release or the accepted #39 persistence policy. Issue #57
remains open until all three dispositions complete review, merge and
actual-main verification.

### Stage 1 — accepted baseline

[PR #74](https://github.com/undel-gh/HA-Laundry-Monitor/pull/74) merged
at `d4756bf6eeaf5af5c6db1ad0c79d1c3fc0d5e16c`. Exact-head
[Validate #710](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/49790572218)
and actual-main
[Validate #711](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/49806481895)
8/8 SUCCESS, 654 tests per Core. Minimum lines 2278/2327,
branches 582/634, combined 2860/2961; one covered statement removed
and uncovered counts unchanged. Both independent reviews reproduced
30 spin tests on base and head and full-record equivalence with zero
divergence. Review 1's zero-threshold truthiness negative control was
caught. Four exact mypy findings remain: storage.py:259/260/263
arg-type and sensor.py:40 attr-defined. Stage 1 accepted; review
experiments attributed, not author local reruns.

### Stage 2 — validated snapshot narrowing (candidate)

The identity-validation boundary in RuntimeSnapshot.decode_storage_dict
already collects every invalid mandatory identity name before rejecting.
Keep the enum conversion/exception handling and both dictionary reads
in their original order. Use object-typed raw values and narrow each
to a validated str or bool, or None as the invalid sentinel. The
existing nonempty-string and strict bool predicates are preserved;
whitespace-only strings and False remain valid and unmodified. Keep
collecting the individual invalid names, then explicitly reject if any
validated identity is None. At that point the invalid set contains
only these three identity names, so this is equivalent to the prior
set-truthiness rejection and provides mypy with direct control-flow
narrowing. No cast, assert, ignore, new coercion or redundant decoder
pass. Optional decoding still starts only after identity acceptance,
including its existing error handling, partial degradation and sorted
invalid_fields result. No changes to recovery, warning/privacy,
storage version, serialization or the shared writer.

Add 14 rejection combinations (each nonempty subset of the three
mandatory identity fields, corrupt and missing variants), with an
optional decoder tripwire; four valid false/true and nonempty reason
cases including whitespace; one full partial-recovery witness with
exact expected snapshot and invalid_fields. Existing tests unchanged.
Expected 673 tests per Core. Review must replay the same candidate
test_storage.py against exact base and head on the common minimum pin,
and run the existing storage/HA Store integration and lifecycle tests.
For disposable base reproduction, copy only the candidate
test_storage.py into the exact base checkout, then run:

```sh
python -m pytest -q tests/components/laundry_monitor/test_storage.py
python -m pytest -q tests/components/laundry_monitor/test_snapshot_lifecycle.py
python -m mypy --python-version 3.14 --follow-imports=silent --no-incremental --show-error-codes custom_components/laundry_monitor
```

Compare complete SnapshotReadResult (snapshot including all fields
and exact ordered invalid_fields), wrapper result and recovery
disposition across identical valid/corrupt input batteries on actual
base/head implementations. Include missing, null, wrong types,
invalid enum, strict bool vs integer, empty/whitespace reason,
combined identity corruption, timing/energy/heating/evidence
corruption, legacy absence and decoder exceptions. Verify the
structural rejection still precedes optional decoding, no data
coercion or raw-value exposure and no changes to Store/lifecycle
contracts. Confirm the three storage diagnostics disappear and only
sensor.py:40 attr-defined remains, without suppressions. Record
actual coverage and advisory delta, not inferred success. CI and
independent reproduction pending. Stage 3 remains separate; no
schema, requirements, workflow, detector or release changes.

### Stage 2 — accepted baseline

[PR #75](https://github.com/undel-gh/HA-Laundry-Monitor/pull/75) merged
at `2c547c6ca53d991dd480ffaf0ba9582d82a79d6d`. Exact-head
[Validate #712](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/49809434889)
and actual-main
[Validate #714](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/49821953037)
8/8 SUCCESS, 673 tests per Core. Minimum lines 2280/2329,
branches 582/634, combined 2862/2963; two covered assignments added,
uncovered counts unchanged. Both independent reviews reproduced
168 storage/lifecycle cases on base and head and complete decode,
invalid_fields and recovery equivalence with zero divergence.
Review 1's False-truthiness and early-rejection negative controls
were caught. Only sensor.py:40 attr-defined remains; Stage 2 accepted.
Reviewer experiments attributed, not author local reruns.

### Stage 3 — HA ratio-unit compatibility (candidate)

Inspect the actual upstream const.py for all four pinned Core versions
and the 2026.7 introduction boundary:

| Core | UnitOfRatio | Legacy PERCENTAGE |
| --- | --- | --- |
| [2026.6.0](https://github.com/home-assistant/core/blob/2026.6.0/homeassistant/const.py) | absent | Final = "%" |
| [2026.7.0](https://github.com/home-assistant/core/blob/2026.7.0/homeassistant/const.py) | StrEnum, PERCENTAGE = "%" | Final = UnitOfRatio.PERCENTAGE.value |
| [2026.10.4](https://github.com/home-assistant/core/blob/2026.10.4/homeassistant/const.py) | same | same |
| [2026.11.1](https://github.com/home-assistant/core/blob/2026.11.1/homeassistant/const.py) | same | same |
| [2026.12.2](https://github.com/home-assistant/core/blob/2026.12.2/homeassistant/const.py) | same | same |

The existing import guard is necessary on the minimum Core. A plain
legacy string on newer Core would preserve equality but lose enum
identity. A direct static import or attribute access cannot be
resolved by mypy against 2026.6.0. Use a single private dynamic
module-attribute lookup, with a structural Protocol exposing only
PERCENTAGE: str. The dynamic lookup is an intentionally trusted
version-dependent boundary, based on the verified upstream API;
it is not a blanket widening to Any or a runtime protocol check.
Keep the member object unchanged (StrEnum is a str subclass).
Catch AttributeError only during lookup, which corresponds to the
missing-class import fallback on supported Core; member access
remains outside the handler. No fallback for a broken present
namespace, no version hard-coding in production, cast or ignore.
The minimum still uses the original PERCENTAGE object. No unit
conversion, descriptor metadata, sensor calculation, HA minimum,
release, schema, requirements, workflow or policy change.

Add one version-aware metadata characterization test: actual minimum
Core must lack UnitOfRatio and use the original legacy constant by
identity; all newer pinned Cores must use the exact enum member,
not just an equal string. Assert percent value on both branches.
Version is used only in the test as an independent expectation.
Do not simulate either branch by reloading the sensor module or
patching global HA constants. Expected 674 tests per Core.

For independent verification, copy only the candidate
test_sensor_metadata.py to a disposable exact base checkout and run
the same metadata tests on base and candidate in all four real Core
environments. Compare complete sensor description metadata including
unit type and identity relative to that environment, and verify
unchanged sensor calculations. A negative control selecting the legacy
constant unconditionally must fail the newer-Core identity test.
Verify the exact missing-attribute diagnostic disappears on the
minimum pin and run the same advisory mypy invocation on each newer
pin (install mypy 1.19.1 in the disposable pinned environment, pip
check before running). Record actual messages, including any
version-specific findings, not just counts.

```sh
python -m pytest -q tests/components/laundry_monitor/test_sensor_metadata.py
python -m mypy --python-version 3.14 --follow-imports=silent --no-incremental --show-error-codes custom_components/laundry_monitor
```

Required CI still uses the existing four-Core matrix; the automated
mypy baseline remains minimum Core only and advisory. The newer-pin
mypy assessment and base/head equivalence are independent review
requirements, not claimed executed here. Explain actual coverage
and advisory deltas (minimum covers the missing-attribute fallback,
not the enum branch); do not add coverage exclusions or promote
mypy. Final Issue #57 acceptance requires exact-head CI, two reviews,
maintainer merge, actual-main verification and all three criteria.
No release signoff or automatic 1.0.0 readiness claim.

### Stage 3 — accepted baseline and follow-up

[PR #76](https://github.com/undel-gh/HA-Laundry-Monitor/pull/76) merged at
`8e14540c63d1bf758c8972e9dd85c0785c424137`, [actual-main #717](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/49835738424)
8/8 SUCCESS, 674 tests per Core. All seven original minimum-pin
#57 diagnostics resolved; mypy 1.19.1 clean in 21 source files.
Two independent reviewers confirmed full metadata equivalence and
real legacy/enum identity in all four environments. Four pre-existing
newer-pin config_flow findings remain; see [Issue #77](https://github.com/undel-gh/HA-Laundry-Monitor/issues/77)
and [cross-version config flow typing research](CONFIG_FLOW_TYPING.md).
Advisory B009 at sensor.py:48:33 is intentional: static attribute
autofix at the optional UnitOfRatio lookup would recreate the
minimum-Core missing-attribute finding. Retain the single dynamic
lookup, no noqa or required-gate change. Existing PYI025 and expanded
TRY003 x6/TRY400 x2 and two TRY004 exceptions remain. Mypy stays
advisory; #57 closure is not all-pin typing clearance or release signoff.

### Issue #77 — final verification candidate

See [config flow typing research](CONFIG_FLOW_TYPING.md) for the
cumulative baseline, source witnesses and exception inventory.
Accepted #79 removes the selector typeddict-item by contextual
typing; accepted #80 retains three line-local arg-type exceptions
at config_flow.py:647/680/770, backed by actual runtime class
identity and same-pin behavior. Current advisory invocation
reports zero findings across the four pinned Core versions
(independently measured in Stage 3). The three exceptions are
redundant on minimum; warn-unused-ignores is not part of current
policy and produces three findings there. Do not equate reported
zero with suppression-free typing or stricter-policy clearance.
Revisit on upstream/minimum/policy changes and edits to those
expressions. Stage 4 verifies the cumulative result; no required
gate promotion, release signoff or automatic 1.0.0 readiness claim.

Stage 4 measured cumulative [research run #2](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/50081283815)
confirms original 0/4/4/4 to final advisory 0/0/0/0; separate
warn-unused-ignores inventory 3/0/0/0. Three exact local arg-type
exceptions remain; one selector finding resolved without suppression.
689 tests on each Core; line coverage 97.98%, branch 92.11% at
initial verification candidate, two additional covered statements
and two branch paths. See CONFIG_FLOW_TYPING.md for full measured
witnesses. Final acceptance awaits reviews/actual-main, not a
policy promotion.
