# Static analysis and coverage

This maintainer workflow supports [issue #42](https://github.com/undel-gh/HA-Laundry-Monitor/issues/42). It is independent of the installed integration and does not change the detector calibration or runtime behavior.

## Environment and required checks

Use Python 3.14 and the same pinned tooling as the Validate workflow. Keep separate environments for each supported Core and fixture combination (minimum 2026.6.0, legacy 2026.10.4, current 2026.11.1). Never install both Home Assistant pytest fixture distributions in one environment. The required lint families E/W/F/I/UP are configured in `ruff.toml`; the workflow uses Ruff 0.16.8. No CI step writes fixes back to the repository.

```sh
python -m pip install ruff==0.16.8 markdown-it-py==4.0.0
ruff check custom_components tests scripts
python -m unittest discover -s scripts -p test_check_doc_links.py
python scripts/check_doc_links.py
```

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
ruff format --check custom_components tests scripts
```

The lint inventory runs in Bash. Its wrapper accepts only exit codes 0 (clean) and 1 (findings); any other nonzero status is propagated and terminates the inventory. No `--exit-zero` override is used. Formatter exit status 1 reports an unformatted baseline; other nonzero statuses fail the CI step. These commands do not fix files. I (import sorting) and UP (Python modernization) are required; SIM and TRY remain advisory. The inventory continues to show E/W/F, I and UP separately for comparability with the stage 1 baseline. The stage 3 UP017 cleanup replaces only test uses of `timezone.utc` with the equivalent `datetime.UTC` alias (available since Python 3.11); the supported test matrix uses Python 3.14. Review each proposed rule and change before expanding the required selection. Prefer isolated mechanical import/format commits and review semantic modernization separately; do not use blanket unsafe fixes. Add a required read-only format gate only after the full scoped tree is clean. Preserve fixture behavior and all existing checks.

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
