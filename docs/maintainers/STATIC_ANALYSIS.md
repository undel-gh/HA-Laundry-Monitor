# Static analysis and coverage

This maintainer workflow supports [issue #42](https://github.com/undel-gh/HA-Laundry-Monitor/issues/42). It is independent of the installed integration and does not change the detector calibration or runtime behavior.

## Environment and required checks

Use Python 3.14 and the same pinned tooling as the Validate workflow. Keep separate environments for each supported Core and fixture combination (minimum 2026.6.0, legacy 2026.10.4, current 2026.11.1). Never install both Home Assistant pytest fixture distributions in one environment. The required lint families E/W/F/I/UP and selected rules SIM102, SIM114, TRY004 are configured in `ruff.toml`; the workflow uses Ruff 0.16.8. Both lint and formatting are required within the existing `Ruff check` job. No CI step writes fixes back to the repository.

```sh
python -m pip install ruff==0.16.8 markdown-it-py==4.0.0
ruff check custom_components tests scripts
ruff format --check custom_components tests scripts
python -m unittest discover -s scripts -p test_check_doc_links.py
python scripts/check_doc_links.py
```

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

After the minimum regression and coverage checks, CI attempts installation of mypy 1.19.1 into that environment, checks dependencies and analyzes only the integration package with Python 3.14 targeting. Imported modules are followed silently (their own diagnostics are not the target); missing imports are not globally ignored. The initial evaluation is advisory, including installation or tool failures; distinguish those failures from actual type findings. Do not interpret a green aggregate check as a successful mypy evaluation.

```sh
python -m pip install mypy==1.19.1
python -m pip check
python -m mypy --version
python -m mypy --python-version 3.14 --follow-imports=silent --no-incremental --show-error-codes custom_components/laundry_monitor
```

Record the exact tool/environment, findings, and justified exceptions before considering a required type gate. Strict mypy is not assumed to pass.

## Review and disposition

Keep the baseline measurement separate from lint fixes, formatting changes and gate promotion. Capture results on the exact PR HEAD, review against the issue acceptance criteria, preserve stable required check names, and confirm the full supported matrix and independent review before merging. Record post-merge CI on the actual merge SHA. No runtime or release change is required for baseline measurement.
