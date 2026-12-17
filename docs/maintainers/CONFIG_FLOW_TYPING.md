# Config flow cross-version typing research

## Stage 1 — upstream API and typing baseline (candidate)

Scope: [Issue #77](https://github.com/undel-gh/HA-Laundry-Monitor/issues/77),
after accepted [Issue #57](https://github.com/undel-gh/HA-Laundry-Monitor/issues/57).
This is a research-only disposition, not a proposed production fix.

Accepted main `8e14540c63d1bf758c8972e9dd85c0785c424137`, tree
`b74ac2c252d54518822911d41f2ec7bd4699ad48`, [Validate #717](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/49835738424)
8/8 SUCCESS; 674 tests per Core. Minimum coverage lines 2283/2332
(97.90%), branches 582/634 (91.80%), combined 2865/2966 (96.59%);
49 uncovered statements and 52 uncovered branches. Minimum mypy
clean (21 source files). Both Stage 3 #57 reviewers independently
identified four identical pre-existing config_flow diagnostics on
each newer pin. Stage 1 reproduces the full messages on accepted
main before considering changes.

### Exact-main measurement

Dedicated, unmerged evidence branch
`research/config-flow-typing-77-probe`, commit
`34abfe28847ec2d266b47218c9d20d37fde7aa45`, tree
`dbe605d3d5d0ce7890d9e2875d07346fb7753211`.
Its [temporary workflow](https://github.com/undel-gh/HA-Laundry-Monitor/blob/34abfe28847ec2d266b47218c9d20d37fde7aa45/.github/workflows/research-config-flow-77.yml)
triggers only on its named evidence branch, explicitly checks out the
accepted main SHA rather than the evidence commit, verifies tracked
source identity before and after the probes, and does not change
required gates or the production workflow. **Do not merge the
evidence branch.** The Stage 1 review candidate contains only
documentation. [Research run #1](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/49837515666)
completed all four research jobs successfully; this is successful
measurement, not clean mypy on every pin.

Python 3.14.10, mypy 1.19.1 (compiled), successful pip check on all
four jobs. Existing Core/fixture requirement files unchanged.
Distribution versions below were measured, not inferred from a
runtime module's name or from a package declaration. Transitive
environment dependencies are those resolved by the existing pinned
requirements in this run; this is not a new fully hash-locked
dependency set.

| Core | Fixture | Pytest | Voluptuous dist. | Probatio dist. | Voluptuous-serialize dist. | Mypy | Job |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2026.6.0 | PHACC 0.13.336 | 9.0.3 | 0.15.2 | absent | 2.7.0 | 0 | [minimum](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/49837515666/job/153561864293) |
| 2026.10.4 | PHACC 0.13.375 | 9.0.3 | 0.16.0 | 0.13.0 | absent | 4 | [legacy](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/49837515666/job/153561864832) |
| 2026.11.1 | pytest-homeassistant 2026.11.1 | 9.0.3 | 0.16.0 | 0.13.0 | absent | 4 | [previous](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/49837515666/job/153561864464) |
| 2026.12.2 | pytest-homeassistant 2026.12.2 | 9.2.0 | 0.16.0 | 0.13.0 | absent | 4 | [current](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/49837515666/job/153561863544) |

PHACC = pytest-homeassistant-custom-component. Imported Core and
installed fixture versions confirmed; opposite fixture distribution
absent on each pin. The probe imported Home Assistant before
voluptuous, matching its application startup contract. The minimum
mypy command exited 0 with:

```text
Success: no issues found in 21 source files
```

All three newer pins exited 1 with the same four complete diagnostic
messages (timestamps removed; no other diagnostics):

```text
custom_components/laundry_monitor/config_flow.py:151: error: Incompatible types (expression has type "EntityFilterSelectorConfig", TypedDict item "filter" has type "EntityWithDeviceFilterSelectorConfig | list[EntityWithDeviceFilterSelectorConfig]")  [typeddict-item]
custom_components/laundry_monitor/config_flow.py:646: error: Argument "data_schema" to "async_show_form" of "ConfigFlow" has incompatible type "voluptuous.schema_builder.Schema"; expected "probatio.schema.Schema | None"  [arg-type]
custom_components/laundry_monitor/config_flow.py:679: error: Argument "data_schema" to "async_show_form" of "ConfigFlow" has incompatible type "voluptuous.schema_builder.Schema"; expected "probatio.schema.Schema | None"  [arg-type]
custom_components/laundry_monitor/config_flow.py:769: error: Argument "data_schema" to "async_show_form" of "FlowHandler" has incompatible type "voluptuous.schema_builder.Schema"; expected "probatio.schema.Schema | None"  [arg-type]
Found 4 errors in 1 file (checked 21 source files)
```

These are four distinct diagnostics across three pins, not twelve
different defects. No evidence of runtime incompatibility is implied
by these messages. The actual selector diagnostic is at construction
of EntitySelectorConfig(filter=entity_filter), not the preceding
device_class assignment (line 148).

### Source investigation — two independent boundaries

Official tag source inspection locates changes at stable-release
boundaries. It does not claim the first introducing commit or
prerelease.

| Core | EntitySelectorConfig.filter type | HA installs voluptuous alias | FlowHandler.async_show_form data_schema |
| --- | --- | --- | --- |
| [2026.6.0](https://github.com/home-assistant/core/blob/2026.6.0/homeassistant/helpers/selector.py) | EntityFilterSelectorConfig or list thereof | no | vol.Schema or None |
| [2026.7.0](https://github.com/home-assistant/core/blob/2026.7.0/homeassistant/helpers/selector.py) | same | no | vol.Schema or None |
| [2026.8.0](https://github.com/home-assistant/core/blob/2026.8.0/homeassistant/helpers/selector.py) | EntityWithDeviceFilterSelectorConfig or list thereof | no | vol.Schema or None |
| [2026.9.0](https://github.com/home-assistant/core/blob/2026.9.0/homeassistant/helpers/selector.py) | expanded filter type | yes | vol.Schema or None |
| [2026.10.0](https://github.com/home-assistant/core/blob/2026.10.0/homeassistant/helpers/selector.py) | expanded filter type | yes | probatio.Schema or None |
| [2026.10.4](https://github.com/home-assistant/core/blob/2026.10.4/homeassistant/helpers/selector.py) | expanded filter type | yes | probatio.Schema or None |
| [2026.11.1](https://github.com/home-assistant/core/blob/2026.11.1/homeassistant/helpers/selector.py) | expanded filter type | yes | probatio.Schema or None |
| [2026.12.2](https://github.com/home-assistant/core/blob/2026.12.2/homeassistant/helpers/selector.py) | expanded filter type | yes | probatio.Schema or None |

Source witness paths:

- Selector type boundary: 2026.7.0 and 2026.8.0 selector.py
  (blobs `5936aadf2cd00214cf1a12e1ef871ed3b05d8454` and
  `268cc67e849028ab3858902e9c6866f53192f118`).
- Package initialization: [2026.8.0](https://github.com/home-assistant/core/blob/2026.8.0/homeassistant/__init__.py),
  [2026.9.0](https://github.com/home-assistant/core/blob/2026.9.0/homeassistant/__init__.py),
  [2026.10.0](https://github.com/home-assistant/core/blob/2026.10.0/homeassistant/__init__.py),
  [2026.12.2](https://github.com/home-assistant/core/blob/2026.12.2/homeassistant/__init__.py).
- Flow annotations: [2026.9.0](https://github.com/home-assistant/core/blob/2026.9.0/homeassistant/data_entry_flow.py)
  (`deb8d5ae2226c8f0550debef784315f5aa5087b2`) and
  [2026.10.0](https://github.com/home-assistant/core/blob/2026.10.0/homeassistant/data_entry_flow.py)
  (`adcc791fb0714db74362c2500b621d9d8ac7468c`).
- Declared dependency versions: [2026.6.0 pyproject](https://github.com/home-assistant/core/blob/2026.6.0/pyproject.toml),
  [2026.9.0 pyproject](https://github.com/home-assistant/core/blob/2026.9.0/pyproject.toml),
  [2026.10.4 pyproject](https://github.com/home-assistant/core/blob/2026.10.4/pyproject.toml),
  [2026.11.1 pyproject](https://github.com/home-assistant/core/blob/2026.11.1/pyproject.toml),
  [2026.12.2 pyproject](https://github.com/home-assistant/core/blob/2026.12.2/pyproject.toml).
  2026.9.0 declares probatio 0.11.4; 2026.10.4 and newer pinned
  tags declare probatio 0.13.0. The installed voluptuous 0.16.0
  distribution on newer pins is distinct from the actual import
  shim; do not infer direct upstream dependency declarations from
  installed distribution metadata alone.

#### Entity selector: typed dictionary expansion, not a device_class type change

Before 2026.8, the filter accepts EntityFilterSelectorConfig or its
list; from 2026.8 it accepts EntityWithDeviceFilterSelectorConfig
or its list. The latter is a total=False TypedDict subclass adding
optional device filtering. The original filter's domain and
device_class remain str or list[str] on the inspected tags.
2026.12.2 additionally supports capabilities in the common filter,
which this integration does not use.

Laundry Monitor constructs a separately typed base filter with domain
and optional device_class, then passes it into EntitySelectorConfig.
The base TypedDict is not statically interchangeable with its
expanded subtype (the extra optional key affects structural TypedDict
compatibility); the actual keys we provide remain valid on both.
The newer runtime filter schema extends the old filter schema with
optional device filtering. Both normalize filter/domain/device_class
through list handling. The selector's call validation reads legacy
top-level domain and include/exclude fields; do not overstate nested
filter metadata as backend entity/device-class enforcement. Preserve
the serialized nested filter used by the frontend and the existing
actual runtime validation, not a new restriction policy.

Stage 2 first candidate to evaluate: construct the common-key nested
dictionary directly in the contextual EntitySelectorConfig filter
type, avoiding a pre-typed old EntityFilterSelectorConfig variable
or a static import of a class absent on minimum Core. Keep domain
and device_class values unchanged, omit device_class only for None;
do not normalize strings or lists manually. Whether contextual mypy
inference works on both pinned type definitions remains to be tested
on exact environments. A typed compatibility helper is a secondary
option only if genuinely needed. Do not silently cast the old
TypedDict to the new subtype or add device keys.

#### Form schema: static module resolution vs runtime alias

The two schema builders in config_flow.py:176 and :250 (check
current line anchors on the implementation candidate) return
vol.Schema objects. Three calls to async_show_form pass these
schemas directly. On minimum Core the runtime and static
annotation both resolve to voluptuous.schema_builder.Schema.
Starting 2026.9, HA's package initializer calls
probatio.compat.install_as_voluptuous before integrations import
voluptuous, installing the compatibility module in sys.modules.
The direct FlowHandler annotation changes to probatio.Schema in
2026.10.

Actual runtime introspection in run #1 established:

| Pin | Imported vol module | vol.Schema | Resolved data_schema annotation |
| --- | --- | --- | --- |
| minimum | voluptuous | voluptuous.schema_builder.Schema | same class or None |
| legacy | probatio._vol_shim | probatio.schema.Schema | same class or None |
| previous | probatio._vol_shim | probatio.schema.Schema | same class or None |
| current | probatio._vol_shim | probatio.schema.Schema | same class or None |

On all three newer pins, `vol.Schema is probatio.Schema` returned
True. In all four pins _config_schema(), _options_schema() and
_options_schema(current_sensor_configured=True) return instances
of the actual imported vol.Schema, with 9, 23 and 25 fields
respectively. This is measured runtime type identity, not merely
similar method names. It explains why static analysis of the
installed voluptuous package and newer HA annotation produces
three arg-type reports while runtime accepts the same object.
Existing accepted full Core suites also pass. The run did not
exercise every schema value or compare complete serialization;
that remains implementation acceptance.

Core form serialization uses
[voluptuous_serialize.convert on 2026.6.0](https://github.com/home-assistant/core/blob/2026.6.0/homeassistant/helpers/data_entry_flow.py)
and [probatio.to_field_list on 2026.10.4](https://github.com/home-assistant/core/blob/2026.10.4/homeassistant/helpers/data_entry_flow.py),
both with HA custom_serializer. Current
[2026.12.2 helper](https://github.com/home-assistant/core/blob/2026.12.2/homeassistant/helpers/data_entry_flow.py)
adds visible conditions to serialized fields; current
[data_entry_flow.py](https://github.com/home-assistant/core/blob/2026.12.2/homeassistant/data_entry_flow.py)
validates via the supplied schema and strips hidden fields as
appropriate. The integration does not introduce visibility markers.
Different upstream serializers or normalization across versions are
not proof of a candidate regression: compare exact base/head within
each actual pin, including the actual HA flow serialization path.

Stage 3 should assess narrow ways to express the true runtime
schema compatibility at the call boundary. Preserve the existing
vol imports/builders/markers, schema object and HA's own shim;
avoid installing or forcing an alias, unconditional probatio
imports on minimum, TYPE_CHECKING imports that cannot resolve on
minimum, broad Any or global mypy suppression. A strictly scoped
line-local arg-type disposition may be more accurate than a
fictional common static class if a genuinely typed cross-version
solution cannot be justified. Require evidence before choosing
that exception; do not preapprove a suppression or alter the
validation contract to manufacture clean typing. No migration to
probatio solely for static analysis. A future HA minimum-version
change or native schema migration is a separate project decision.

### Characterization and acceptance design

Existing [config-flow tests](../../tests/components/laundry_monitor/test_config_flow.py)
cover user creation, power-only configuration, duplicate power,
mandatory/optional markers, reconfigure hybrid vibration rejection,
and text selector serialization/defaults.
[Options-flow tests](../../tests/components/laundry_monitor/test_options_flow.py)
cover defaults and saved values, cross-option constraints,
hybrid/heating requirements, saving/reload, conditional current
fields and option schema contract. These pass on accepted main,
but neither suite alone constitutes a complete cross-version
differential of all fields.

Stage 2 characterization should capture serialized nested filter
for string, list and absent device_class, optional power/current/
door/vibration/leak/energy/switch selectors, exact normalized domain/
device-class metadata and existing selector validation results.
Use actual HA selector APIs. Negative controls: remove filter
or omit device_class from a configured selector, move nested
filter to legacy top-level keys, replace the list of door/opening
classes with one value. Check that the added tests fail for actual
contract regressions, not for incidental representation differences.

Stage 3 compare all schema keys/ordering, marker class/requiredness,
defaults, suggested values, selector metadata, validation output or
exception details and serialized HA form field lists on the same
base/head pin. Include initial and saved user/reconfigure/options
forms, missing/invalid input, current configured/unconfigured,
duplicate power, hybrid/heating constraints, actual entry data/
options and update/reload/abort behavior. Compare wrapper behavior
and schema identity where applicable. Use existing flow manager
tests, not solely direct function calls. Choose negative controls
against the actual candidate (e.g. losing suggested values,
requiredness or error behavior). Preserve #40 option defaults,
#45 calibration policy and #39 persistence architecture.

Relevant upstream tests were located in
[minimum selector tests](https://github.com/home-assistant/core/blob/2026.6.0/tests/helpers/test_selector.py),
[current selector tests](https://github.com/home-assistant/core/blob/2026.12.2/tests/helpers/test_selector.py)
and [current flow tests](https://github.com/home-assistant/core/blob/2026.12.2/tests/test_data_entry_flow.py);
entity selector schema tests, form display/suggested values,
serialization and hidden-field behavior. These are source witnesses,
not upstream test executions.

### Reproduction and stage disposition

Use disposable exact main or candidate worktrees and independent
Python 3.14 environments for each existing requirements file:

```sh
python -m pip install -r requirements_test_min.txt
python -m pip install mypy==1.19.1
python -m pip check
python -m mypy --version
python -m mypy --python-version 3.14 --follow-imports=silent --no-incremental --show-error-codes custom_components/laundry_monitor
```

Repeat separately with requirements_test_legacy.txt,
requirements_test_previous.txt and requirements_test.txt; verify
imported Core and fixture versions and both installed distributions
and runtime schema identity, as in the evidence workflow. A mypy
exit status 1 is recorded as diagnostics, not clean success; any
tool/install failure must be distinguished. Never install both
fixture distributions in the same environment. Existing full CI
continues to measure minimum mypy advisory only.

Stage 1 candidate is source and baseline research, documentation
only. No production or test modification, no changed permanent
workflow/requirements, no type suppressions. Expected exact-head
existing CI 674 tests on each Core, same minimum coverage and
advisory findings. Require two independent reviews, including
reproduction of the precise baseline and source boundary findings,
maintainer merge and actual-main verification before checking the
first #77 criterion. Stage 2 selector and Stage 3 schema
implementation candidates remain independent; Stage 4 final
matrix-wide verification and disposition. No release signoff,
minimum-version change or mypy promotion. A clean minimum is
not yet a clean four-pin typing matrix.

## Stage 1 — accepted baseline

[PR #78](https://github.com/undel-gh/HA-Laundry-Monitor/pull/78) merged at
`2e09f71ef2a79c4a4529fae563373bee940dd40c`. [Validate #719](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/49838502160)
and [actual-main #721](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/50041489891)
8/8 SUCCESS, 674 tests per pin, minimum coverage and advisory unchanged.
Both independent reviewers reproduced exact diagnostic messages,
distribution versions, runtime schema identity and stable-tag source
boundaries. Research-only first criterion accepted. Probe branch not
merged. Python 3.14.10 was measured, not a hard patch-version pin.

## Stage 2 — contextual entity filter typing (candidate)

Remove the standalone EntityFilterSelectorConfig constructor and
import. In each branch construct the common-key dictionary directly
under EntitySelectorConfig(filter=...), giving mypy the actual
installed Core's contextual TypedDict type. The None branch omits
device_class, the other supplies the original str or list[str] value.
No new compatibility type, version check, cast, suppression or
normalization. The same ordinary dict keys and insertion order reach
EntitySelector, which still performs HA's own normalization.
No change to the selector's call validation, legacy top-level fields,
schema builders, flow behavior or options. Do not equate nested
frontend filtering with backend domain enforcement.

Add three direct characterization cases (omitted, single, multiple
device classes), including exact serialized nested metadata,
cross-domain selection behavior and malformed entity-id rejection,
and two actual HA user/reconfigure flow cases comparing all seven
entity selectors, required/optional markers, suggested values,
serialized field order and actual HA form serializer output.
Expected 679 tests per Core. The actual private HA serialization
helper is used only in characterization tests, not production;
its observed contract is the same across the four pinned versions.

Required independent verification: copy only the candidate
test_config_flow.py into an exact base checkout and run it on base
and candidate in each of the four actual Core environments.
Compare full ordered serialized config form field lists and
validation outputs/errors on same-pin base/head, including default
and saved data. Existing options schemas and flow logic remain
unchanged; broader form differential belongs to Stage 3/4.
Negative controls: remove filter, omit device_class, move filter
keys to legacy top-level, collapse door/opening to one class.
The new tests must detect each change. Record full mypy messages
on every pin, minimum remains 0 and expected newer delta 4 to 3
(only typeddict-item removed, three arg-type messages preserved
with any line shifts). Verify actual coverage/advisory delta;
no required gate or schema migration. Exact-head full CI, separate
four-pin evidence run and independent reviews required, then
maintainer merge and actual-main verification before criterion 2.

## Stage 2 — accepted baseline

[PR #79](https://github.com/undel-gh/HA-Laundry-Monitor/pull/79) merged at
`4ddc741ee3041e181dc0db4232005fb7fc6e9805`. [Validate #723](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/50042791369)
and [actual-main #724](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/50057796258)
8/8 SUCCESS, 679 tests per pin, coverage and advisory unchanged.
Both independent reviews reproduced exact final base/head differential,
negative controls and mypy 0/4/4/4 to 0/3/3/3. Review 2 additionally
verified raw key order and production enum values. Only three
schema arg-type diagnostics at 645/678/768 remain. Selector criterion
accepted. Preserve dictionary insertion order explicitly in later probes.

## Stage 3 — form schema typing disposition (candidate)

The actual runtime objects already satisfy HA's form annotation on
all four supported pins, as measured in Stage 1. No need to migrate
schema builders or import probatio directly. The static installed
voluptuous package is distinct from HA's runtime alias. The nominal
types exposed to mypy are different despite actual class identity.

Alternatives to evaluate in the evidence run:

- Direct probatio import (including TYPE_CHECKING) cannot be resolved
  on minimum, where the distribution is absent. A try/import fallback
  does not give mypy version-dependent import resolution.
- HA's public VolSchemaType from helpers.typing is a union, not the
  exact Schema accepted by async_show_form: vol.Schema/All/Any on
  minimum, probatio.Schema/All/Any on legacy/previous, additionally
  Union on current. Broadening builders to this alias would not
  express the actual required nominal class.
- A generic callable adapter, unchecked Any, fabricated common
  class, or cast of a partial FlowResult would conceal a larger
  contract and add complexity solely for the checker.
- add_suggested_values_to_schema also has the changed nominal
  signature and constructs a new schema; do not call it merely
  to obtain a static type or lose original object identity.

The proposed bounded disposition is exactly three line-local
type: ignore[arg-type] comments on data_schema builder arguments
to async_show_form (user, reconfigure, options). Retain typed
vol.Schema builders and all other argument checks. No global
suppression, no unchecked Any or cast introduced. This is an
explicit exception to the static nominal mismatch, not elimination
of the underlying upstream annotation divergence. On minimum the
comments are redundant; current advisory command does not enable
warn-unused-ignores. If a stricter future gate enables that rule,
revisit this compatibility exception rather than blanket-ignore
unused diagnostics. Remove the exceptions when the supported
static API is unified or the minimum changes in a separate decision.

Require actual evidence of alternative failures before accepting
the exception. Strip the three comments in a disposable copy and
verify the precise original diagnostics return on newer pins.
Compare production ASTs with type_comments disabled; no executable
change is intended. Negative control: wrapping/copying the schema
before passing it to HA must be detected by schema identity tests.

Four new characterization cases exercise user, saved reconfigure,
options without and with current. Capture original builders,
then assert the real HA form returns that exact schema object and
its type is the actual imported vol.Schema and a member of the
resolved FlowHandler.async_show_form data_schema annotation.
Verify complete ordered field names through actual HA serializer.
Same tests must pass on exact base and candidate. Expected 683
tests per Core.

Compare full ordered records, preserving nested dictionary key
order, marker class/default/suggested values, selector types and
serialization, actual configuration/options validation outputs or
exception classes/messages, and existing flow manager tests for
create/reconfigure/error/update/reload behavior. Include both
current configurations and saved/default forms. No claim that a
clean output with bounded exceptions is a suppression-free typing
baseline. Record actual complete diagnostics, exception inventory,
coverage and advisory deltas. Keep mypy advisory; Stage 4 final
verification separate. No runtime, schema, requirements, HA
minimum, permanent workflow or release change.

## Stage 3 — accepted baseline

[PR #80](https://github.com/undel-gh/HA-Laundry-Monitor/pull/80) merged at
`ac96e6028fe6217e72ee1a094d2318390ca6d420`. [Validate #725](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/50059312010)
and [actual-main #726](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/50078789445)
8/8 SUCCESS, 683 tests per pin. Two independent reviews and
[corrected research run #2](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/50060088706)
confirmed executable AST parity and same-pin ordered equivalence
of six schemas and 1,086 validation outcomes per pin; exact schema
object identity; all tested alternative static approaches failed
at least one supported pin. Three explicitly bounded arg-type
exceptions accepted at config_flow.py:647/680/770. Stage 3 criterion
satisfied. Review 1 additionally measured warn-unused-ignores on
minimum (three unused-ignore findings) and current (zero).
No stricter gate change. Initial evidence run #1 excluded from final
matrix due to probe-only JSON serialization of a voluptuous marker
in the error path, corrected on the separate evidence branch.

## Stage 4 — cumulative verification (candidate)

Original Issue #77 production baseline
`8e14540c63d1bf758c8972e9dd85c0785c424137`
(accepted #57, before research-only #78); Stage 4 base
`ac96e6028fe6217e72ee1a094d2318390ca6d420` (accepted #80). Candidate changes tests
and maintainer documentation only, no production or permanent
workflow/requirements changes. Compare cumulative production delta:
contextual entity filter constructor from #79, and comments only
from #80. All other production paths unchanged.

Six additional real flow characterization cases: changed/unchanged
reconfigure and duplicate-then-correct reconfigure (loaded runtime,
entry data/title/options, successful abort reason, no reload when
unchanged or rejected, actual replacement when changed), malformed
user input rejected by HA before entry creation and successful retry,
options rejection/correction without and with current sensor (saved
values on error, entry/runtime unchanged on rejection, new options
and actual reload on correction). Expected 689 tests per Core.
Existing config/options/identity tests remain untouched. Re-run
all candidate flow tests on exact original baseline in disposable
worktrees, including the Stage 2/3 characterization files. Compare
complete test-ID inventory and full suites on both sides. Check
ordered cumulative form/validation differential as in Stage 3,
plus selector metadata and validation from Stage 2. Compare within
each actual pin, not across upstream versions. Preserve raw key
order, marker defaults/suggestions, error paths and field order.
Negative controls include forced reload on unchanged reconfigure
and loss of own-entry exclusion; restore all temporary mutations.

### Final exception inventory (candidate)

Under existing advisory mypy 1.19.1 invocation, original minimum
0 and newer 4 each; Stage 2 minimum 0/newer 3 each; Stage 3
reported 0 on each pin. One diagnostic removed by contextual typing;
three nominal mismatches explicitly dispositioned, not eliminated.
Exactly three `type: ignore[arg-type]` comments, at the three
`async_show_form(data_schema=...)` boundaries. No new broad
suppression, cast or unchecked bridge. On minimum the comments are
redundant. Removing all three must recover exact original Stage 2
arg-type messages (line anchors may shift if rationale remains).
Measure warn-unused-ignores separately on every pin; expected
three on minimum, zero on newer. This is advisory research only,
not a new gate. Re-check each expression when edited (ignore also
covers other arg-type diagnostics on that line), on Core pin bumps,
minimum-version changes, upstream alias/annotation changes or
stricter mypy policy. Remove only when justified by actual cross-pin
evidence. Private HA serializer remains test-only; revisit at pin
bumps. Preserve intentional B009, existing PYI025 and expanded TRY
advisory inventories. No suppression-free clearance claim.

Stage 4 acceptance requires full cumulative same-pin measurement,
existing CI on exact candidate, independent review of two reports,
maintainer merge and actual-main verification before checking the
remaining two criteria and closing #77. Record actual measured
Python patch versions; existing requirements are not a fully
hash-locked transitive environment. Evidence workflows remain
separate and not for merge. No release signoff or mypy promotion.

### Measured cumulative result — 2026-12-17

[Validate #727](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/50080714581)
8/8 SUCCESS on initial verification candidate
`74a76f0edcf0adffd9ef2d8a7eff344d3566d549`, 689 passed per pin. Minimum
coverage: lines 2285/2332 (97.98%), branches 584/634 (92.11%),
combined 2869/2966 (96.73%); 47 missed statements and 50 missed
branches. Newly covered config_flow.py:664/671 and two branch
paths; :588 remains uncovered. No production change or exclusion.
Advisory B009/PYI025, TRY003 x6, TRY400 x2 and two existing TRY004
exceptions unchanged. Required Ruff/format clean (62 Python files).

[Corrected cumulative research run #2](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/50081283815)
4/4 SUCCESS. Temporary evidence commit
`8adef472b7064a546532aabbda636fcdbd13b939`, tree
`3ab020e2b75166fb0848dd0c90ee357b890690b3`, checks out the
above initial verification candidate and exact original baseline.
Evidence branch is not for merge. Python 3.14.10 on minimum/previous,
3.14.11 on legacy/current; mypy 1.19.1, pip check successful on all.
The [initial run #1](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/50080871728)
passed all eight full suites but failed raw test collection output
comparison. Corrected probe fixes hash seed and compares sorted,
unique exact test IDs, not collection order. This does not sort
schema/selector dictionaries. Initial run excluded from final
full-matrix evidence; no candidate code or test correction.

All four original-baseline and candidate full suites, with candidate
characterization files copied to the disposable baseline, passed
689 each; 689 unique test IDs identical per pin. Relative to the
original suite of 674 tests, the added cases are 5 + 4 + 6 = 15.
Only config_flow.py differs in the cumulative production tree:
Stage 2 contextual filter and Stage 3 typing comments. Whole
remaining production file bytes/AST unchanged. Direct comparison
of exact source across stages verified the approved transformations.
All six new flow cases pass on original baseline and candidate.
They exercise actual HA flow manager and loaded runtime rather than
mocking reload; do not claim a separate serialized end-to-end
trace comparison.

Per pin 21 ordered records (six schemas and fifteen selectors,
not 21 forms), 1,206 validation outcomes (126 config, 960 options,
120 selector). Same-pin JSON byte-identical with raw nested
key/field order, marker types/defaults/suggestions and error paths.
SHA256 minimum
`de8623a614873673b8d0f32e3bd8c9d689f44c697ff8d23f806f73f2ee4f30dc`,
each newer pin
`90963e0ff3145845cd391f1f71195e049fb31820e346cc1bd149330fd0973c4f`.
Both disposable reconfigure negative controls (force reload on
unchanged entry, lose own-entry exclusion) each trigger one failure
on minimum/current, restored clean. Stage 2 selector and Stage 3
schema identity negative controls remain separately recorded and
reviewed; cumulative production unchanged since accepted Stage 3.

| Core | Original mypy | Stage 2 | Final advisory | Final with warn-unused-ignores |
| --- | --- | --- | --- | --- |
| 2026.6.0 | 0 | 0 | 0 | 3 unused-ignore |
| 2026.10.4 | 4 | 3 | 0 | 0 |
| 2026.11.1 | 4 | 3 | 0 | 0 |
| 2026.12.2 | 4 | 3 | 0 | 0 |

Original newer-pin diagnostics match the full Stage 1 messages.
Stage 3 strip/restore witness remains applicable to the unchanged
production file: exactly three local arg-type exceptions at
647/680/770, necessary only on newer pins. The strict additional
command measures three unused-ignore messages on minimum at those
exact lines, no findings on the other pins. This is measured debt,
not an enabled policy. Preserve the existing advisory invocation.
All four original issues dispositioned (one actual typing refactor,
three bounded exceptions), no unexplained findings under the
current command. No suppression-free or strict-gate clearance.

This documentation-only evidence update does not modify measured
production or tests. Exact final documentation HEAD CI, two
independent reviews and maintainer merge/actual-main acceptance
remain required before closing Issue #77. No release signoff.
