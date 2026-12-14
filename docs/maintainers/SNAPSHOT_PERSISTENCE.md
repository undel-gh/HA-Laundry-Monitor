# Snapshot persistence pressure and lifecycle safety

Issue [#39](https://github.com/undel-gh/HA-Laundry-Monitor/issues/39), S-03
(audit severity low). Stage 1 is investigation and executable baseline
characterization, not an optimization or a change to recovery policy.

Baseline `0e8122c4e1ff0d635e0336b01a616826ccb4db88`, tree
`0c478ff1cec663255cf998759c7c4d38227492a3`;
[Validate #677](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/48607700338)
7/7 SUCCESS: 584 tests per supported Core, minimum line 2151/2206
(97.51%), branch 532/592 (89.86%), seven advisory mypy findings (#57).
No private HA configuration or field history is included.

## Stage 1 — Call-site and upstream Store audit

The integration has one LaundryStateStore and one HA Store per HA
instance, shared by entries. Its mutable mapping is keyed by entry ID.
See [runtime.py](../../custom_components/laundry_monitor/runtime.py),
[storage.py](../../custom_components/laundry_monitor/storage.py) and
[entry lifecycle](../../custom_components/laundry_monitor/__init__.py).

| Trigger at the baseline | Runtime site | Persistence behavior |
| --- | --- | --- |
| Recovery policy fallback | runtime.py:682 | Checkpoint recovered state; normal compatible recovery does not itself schedule a save |
| Accepted state transition | runtime.py:1356 | Checkpoint after state-entry actions and laundry tracking updates |
| Mark unloaded without state change | runtime.py:1561 | Checkpoint tracking changes; FINISHED to IDLE uses transition path instead |
| Heating conclusion changes to NOT_SEEN or DETECTED | runtime.py:1598 | Prompt checkpoint of conclusion and settings fingerprint |
| Newly accepted vibration rising edge | runtime.py:1685 | Prompt checkpoint of retained evidence before confirmation decision |
| Successful entry unload / runtime stop | runtime.py:463 | Await final snapshot after removing subscriptions and cancelling timers |
| Entry removal | storage.py, async_remove | Remove entry from shared mapping and await Store save if present |

Five calls to the scheduling helper; one direct final save and a separate
remove path. Rejected/no-op transitions do not schedule a checkpoint.
An edge that also confirms FINAL_SPIN can schedule both the evidence
checkpoint and the accepted-transition checkpoint within one source
callback. Heating conclusion and edge/transition checkpoints can coincide.
Ordinary electrical reports, repeated vibration ON reports, rolling
median/candidate changes, duration ticks and routine entity publications
do not by themselves require a save. A report or tick can indirectly
cause a heating conclusion or lifecycle transition and thus a save.

The helper immediately captures a RuntimeSnapshot, then creates a task
via hass.async_create_task for each request. It does not retain the task
handle, compare snapshots, or bound pending requests. Snapshot capture
includes pruning the vibration evidence window at capture time; changing
capture timing is not necessarily a pure optimization. Each save awaits
the already-loaded integration mapping, replaces one entry's payload and
awaits Store.async_save with the entire shared mapping. A diagnostics
storage read sees the integration mapping, which is not an independent
durability confirmation.

### Supported upstream source comparison

Reviewed exact tagged source through the GitHub connector, resolved to
the following commits. No inference from current master or a generic
Store description.

| HA Core | Exact source commit | Store implementation |
| --- | --- | --- |
| 2026.6.0 | [836740c](https://github.com/home-assistant/core/tree/836740c247b334d11df3058850878d061168dc57) | [storage.py](https://github.com/home-assistant/core/blob/836740c247b334d11df3058850878d061168dc57/homeassistant/helpers/storage.py#L464-L618) |
| 2026.10.4 | [357cae5](https://github.com/home-assistant/core/tree/357cae5c598dfcd7a0ea7dc5b1facccd4ec6037b) | [storage.py](https://github.com/home-assistant/core/blob/357cae5c598dfcd7a0ea7dc5b1facccd4ec6037b/homeassistant/helpers/storage.py#L464-L618) |
| 2026.11.1 | [d8a0dc6](https://github.com/home-assistant/core/tree/d8a0dc698c8946b44e455d904000db563cfbf1ba) | [storage.py](https://github.com/home-assistant/core/blob/d8a0dc698c8946b44e455d904000db563cfbf1ba/homeassistant/helpers/storage.py#L517-L658) |

The retrieved minimum and legacy storage.py contents are identical.
Current Core moves file operations into _FileStoreIO and changes shared
load-future waiting to wait_shared_future, but the relevant save protocol
remains the same:

- async_save assigns a latest pending envelope in self._data before
  waiting on _write_lock. Each waiter can replace that pending envelope.
- The lock holder consumes the pending slot and clears it. Waiters
  finding no pending data return without writing. Thus N Store calls
  do not imply N physical write operations. All callers may still have
  allocated tasks/coroutines, snapshots and lock waiters.
- By default serialize_in_event_loop=True and atomic_writes=False;
  this integration does not override them. The default serializes
  before executor I/O. Minimum/legacy use _write_prepared_data;
  current uses _prepare_data then _io.async_write. No claim of fsync,
  atomic crash recovery or durable media write count is justified.
- Store handles SerializationError/WriteError by logging rather than
  reporting success/failure to the caller. A completed await does not
  establish durability. Unexpected exceptions/cancellation are separate.
- In CoreState.stopping, async_save installs a final-write listener and
  returns, rather than immediately dispatching a write. The final-write
  event drains pending data under the same lock. async_delay_save has
  timer/debounce semantics; this integration does not use it.

Core task creation defaults eager_start=True in all three versions
([minimum](https://github.com/home-assistant/core/blob/836740c247b334d11df3058850878d061168dc57/homeassistant/core.py#L764-L805),
[legacy](https://github.com/home-assistant/core/blob/357cae5c598dfcd7a0ea7dc5b1facccd4ec6037b/homeassistant/core.py#L788-L829),
[current](https://github.com/home-assistant/core/blob/d8a0dc698c8946b44e455d904000db563cfbf1ba/homeassistant/core.py#L850-L891)).
An eager save can update the shared mapping before the callback returns
when loaded, but may suspend on I/O or lock acquisition. Core owns the
tasks; the integration does not own an explicit per-entry drain barrier.

### Lifecycle constraints and open hypotheses

A successful unload awaits runtime.async_stop, after platform unload.
The final checkpoint captures current retained evidence, including
pruning. The integration currently does not subscribe to HA STOP
explicitly. Core config-entry shutdown calls async_shutdown (which
cancels retry setup), not an unconditional unload:
[minimum](https://github.com/home-assistant/core/blob/836740c247b334d11df3058850878d061168dc57/homeassistant/config_entries.py),
[legacy](https://github.com/home-assistant/core/blob/357cae5c598dfcd7a0ea7dc5b1facccd4ec6037b/homeassistant/config_entries.py),
[current](https://github.com/home-assistant/core/blob/d8a0dc698c8946b44e455d904000db563cfbf1ba/homeassistant/config_entries.py).
Core separates STOP and FINAL_WRITE; pre-existing tasks are not
automatically waited for as newly created STOP tasks
([minimum](https://github.com/home-assistant/core/blob/836740c247b334d11df3058850878d061168dc57/homeassistant/core.py#L1106-L1150),
[legacy](https://github.com/home-assistant/core/blob/357cae5c598dfcd7a0ea7dc5b1facccd4ec6037b/homeassistant/core.py#L1171-L1215),
[current](https://github.com/home-assistant/core/blob/d8a0dc698c8946b44e455d904000db563cfbf1ba/homeassistant/core.py#L1233-L1277)).

Do not assume that a normal unload test proves process shutdown
semantics. No stale overwrite or post-unload task leak is established
by the source audit alone. Investigate actual stop/unload ordering,
reload/removal isolation, changes during a save, concurrent entries,
cancellation and error paths before changing lifecycle ownership.
The shared Store serializes all entries, so a per-entry worker alone
does not bound total shared-store pressure. A single shared writer with
entry-keyed latest pending snapshots is an alternative; compare its
semantics, not just its task count. Preserve existing prompt evidence
capture, ordering and diagnostic visibility, and do not silently add
a fixed debounce/loss window. Do not equate Store final-write dispatch
with media durability. Avoid changing default atomic/serialization
options under this issue without separate evidence and review.

## Baseline executable probe

[tests/components/laundry_monitor/test_snapshot_pressure.py](../../tests/components/laundry_monitor/test_snapshot_pressure.py)
uses real HA setup and actual HA source-state events with immature
RUNNING cycle and unconfigured heating. It first submits 120 power and
120 current reports (changed and repeated) and checks that no checkpoint
is scheduled. It then generates either three drained vibration rising
edges or 64 edges while holding the first HA Store write lock.

The test wraps the original runtime scheduling helper, integration
async_save, HA Store.async_save and Store._async_write_data. It calls
through to the real methods. The pathological fixture gates after the
first write dispatch completes but before the Store lock is released;
this deterministically represents a backed-up writer, not a measured
disk latency. No sleeps representing artificial persistence delay
are added to production. A bounded timeout protects the test gate.
The test records distinct save task identities, peak outstanding tasks,
peak concurrent integration saves, Store calls and backend write
dispatches, and proves a loop turn remains possible with waiters present.
It retains task references for counting, so it is not a memory benchmark.
It compares the first and final submitted snapshots with the dispatched
data, and reads the final stored payload via a fresh Store object.

| Fixture | Expected scheduling requests / tasks / Store calls | Expected peak outstanding saves | Expected backend write dispatches |
| --- | --- | ---: | ---: |
| 240 electrical reports, no checkpoint-triggering conclusion | 0 / 0 / 0 | 0 | 0 |
| Three drained rising edges | 3 / 3 / 3 | 1 | 3 |
| 64 rising edges, first lock held | 64 / 64 / 64 | 64 | 2 |

These baseline hypotheses were confirmed by exact-HEAD CI and independent
reproduction; see the accepted stage 1 evidence below. _async_write_data dispatch counts are a logical backend
operation count under the test fixture, not a count of physical writes,
fsyncs or Recorder database transactions. A real filesystem/executor
measurement is a distinct follow-up if needed. No Recorder profiling,
wall-clock CPU or latency bound is claimed. The pathological workload
is a stress fixture, not an estimate of the user's machine's typical
vibration frequency.

## Disposition gates

1. Accept this source audit and probe only after the supported matrix,
   independent review and post-merge CI. Record measured counts from
   passing assertions, including any fixture limitations.
2. Establish realistic frequency, shared-store concurrency and lifecycle
   safety; distinguish prompt checkpoint requirements from intermediate
   redundant pending work. Decide whether optimization is justified,
   including a possible no-change disposition. No blanket claim of
   disk-write amplification.
3. If justified, implement the smallest bounded writer strategy with
   explicit latest-dirty ownership, no arbitrary time delay, and tests for
   updates during I/O, concurrent entries, unload/reload/remove/STOP/final
   write, cancellation and errors, snapshot ordering and evidence
   recovery. Compare the same baseline workloads, plus any new
   lifecycle fixtures, before/after. Record trade-offs and approval
   for any additional loss window.
4. Final acceptance only after reviewed exact-HEAD and actual-main CI.
   No schema, detector policy, entity/Recorder cadence, published tag or
   release changes. Keep #44 runtime decomposition and #57 typing
   separate. No field or release signoff.


## Stage 1 accepted baseline

[PR #65](https://github.com/undel-gh/HA-Laundry-Monitor/pull/65) reviewed
HEAD `8ecfa35ee4432a56f454f3059e08deccaf5983b8`, merged
`f9f29d1172a21222f4b0bc1a7fe8fcf512554bd1`, identical tree
`d2a00858ff3993d842afcf8b7be05fce6d4dd6dc`.
[Validate #682](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/49255131049)
and [actual-main #683](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/49279835531)
7/7 SUCCESS. Minimum 586 passed, line 2152/2206 (97.55%), branch 533/592
(90.03%), seven unchanged advisory mypy findings (#57).
[Archived reviewer report](https://github.com/undel-gh/HA-Laundry-Monitor/pull/65#issuecomment-7697542141)
and [independent GitHub review](https://github.com/undel-gh/HA-Laundry-Monitor/pull/65#pullrequestreview-6329810540)
reproduced the exact counts in the baseline table. CI asserts the counts;
pytest captures successful print output without showing it in passing CI
logs. The archived reviewer's doubled-save negative control detected six
submissions instead of three and 128 Store calls instead of 64. Reviewer experiments are attributed results,
not author reruns or committed mutation harnesses.

This establishes task backlog under a controlled blocked writer, not a
field workload or disk-wear problem. Recorder and physical-media
profiling are outside these probes. Recorder reacts to its own event and
entity-state pipeline, so no change in Recorder transaction count follows
from a Store dispatch count. No production change has been approved.

## Stage 2 — Concurrency, lifecycle and disposition candidate

Baseline is the accepted Stage 1 merge. The new
[test_snapshot_lifecycle.py](../../tests/components/laundry_monitor/test_snapshot_lifecycle.py)
characterizes seven scenarios using original integration and Store
methods. No writer implementation is included. The following are
**expected baseline observations pending exact-HEAD CI and review**.

| Probe | Expected behavior |
| --- | --- |
| Two entries, busy writer, reload | Four requests before unload (A edge, B edge, A edge, A tracking change); fifth submission is the final unload checkpoint. Five Store submissions, two dispatches, both entries' evidence retained, A restored with laundry absent; no pending save tasks after drain |
| Two entries, busy writer, remove | Same five submissions through final unload; sixth removes A, third dispatch persists removal. B intact; subsequent A source events do not resurrect A |
| Cancelled lock waiter | Latest mapping updated before waiting; cancelling sole waiter leaves pending envelope. First dispatch persists old value, memory holds latest; another entry's save carries latest shared mapping |
| Handled WriteError | Original Store catches injected WriteError at write boundary and logs it. Save returns; memory latest, fresh Store reads prior value. Next checkpoint for another entry persists latest mapping |
| STOP-state, free writer | Two submissions while stopping, zero immediate dispatches, one final-write dispatch with both entries |
| STOP-state, held writer | One preceding dispatch retains lock; two STOP submissions defer; final-write event waits for lock and dispatches latest shared mapping after release |
| Mixed checkpoint sequence | Controlled heater conclusion, one vibration edge, explicit FINAL_SPIN/FINISHED transitions, mark-unloaded: five drained submissions and five dispatches. Non-concluding power reports do not persist |

The gate calls through the real Store methods, pauses after a completed
dispatch and before lock release, and records the whole shared mapping at
submission and dispatch. The lifecycle tests exercise actual HA reload
and remove APIs, not a simulated runtime replacement. Their final
readback is through a new Store object. The cancellation probe cancels a
lock waiter, not an executing filesystem write; it does not demonstrate
rollback or safety of cancelling an executor operation. The WriteError
probe injects a handled exception before the original write, not disk
corruption or partial write recovery. The STOP-state probes use real
Store handling of CoreState.stopping and FINAL_WRITE, but manually
advance the Core state and fire FINAL_WRITE. They are **not full process
shutdown tests** and do not exercise Core's timeout/cancellation stages,
STOP listener ordering or power loss. Mixed checkpoints use a synthetic
detector clock and explicit accepted transitions; they are not a field
cycle replay or a measurement of real burst frequency. The test gate
retains references to tasks, not a memory measurement. The supported HA
pytest storage fixtures substitute the write backend (minimum/legacy
patch Store._async_write_data; current patches the file I/O layer).
Counts and readback therefore characterize Store protocol and fixture
storage, not physical filesystem I/O. Each WriteGate patch is scoped
within its test body through the final drain and assertions, and restored
before the HA storage fixture teardown. This avoids restoring a detached
autospec mock to the Store class in the legacy fixtures.

### Provisional design disposition

Source analysis and accepted Stage 1 justify evaluating a bounded writer
for task pressure and explicit lifecycle ownership, not claiming a
disk-write reduction. Stage 2 probes are intended to establish the
baseline invariants and failure boundaries before approving production
changes. A no-change disposition remains valid if a candidate cannot
preserve the important guarantees.

Prefer evaluating one shared-store writer rather than N independent
entry workers. The persisted file is shared, so the coalescing domain
should match the Store. A candidate design must satisfy these rules:

- Capture the existing RuntimeSnapshot at each checkpoint request
  (including its evidence pruning), before any asynchronous boundary.
  Do not defer capture to a timer. Preserve latest diagnostic mapping
  visibility while writes are pending; do not make diagnostics a
  durability indicator.
- Maintain latest dirty data by entry, or a shared latest mapping with
  monotonic revisions. At most one integration-owned writer in flight
  and bounded pending state by entry count, not number of reports.
  A newer checkpoint during I/O must remain dirty until handled. Preserve
  ordering and entry isolation, including removal/tombstone semantics.
- Start promptly when idle; while busy, replace redundant pending
  checkpoints with latest complete data. No fixed 30-second delay,
  intentional debounce or unapproved increase in loss window. Compare
  dispatch boundaries, not only final snapshots; coalescing may remove
  intermediate writes and must preserve retained heating/spin evidence.
- Make graceful unload wait for a final checkpoint/barrier, and make
  reload/removal safe against previous-entry-generation work. Do not
  cancel a writer in the middle of an executor write simply to stop a
  runtime. Establish explicit STOP/final-write behavior without assuming
  normal config-entry unload. A full shutdown/timeout test remains an
  implementation acceptance gate.
- On unexpected exception or cancellation, define ownership/retry and
  dirty-state disposition. Avoid tight retry loops and silent loss.
  HA Store logs and swallows expected write errors; its public await
  does not expose a durable-success result. Do not claim that a revision
  barrier guarantees disk persistence, or add a retry scheme based on
  private HA internals. Preserve existing behavior for handled errors
  unless a separate justified contract is approved.
- Keep storage schema, capture semantics, detector policy, entity
  publication cadence, and release metadata unchanged. Reuse the
  supported public Store API. Do not change atomic/serialization
  options or introduce an additional persistence file.

Compare candidate and baseline using identical workloads, including
the accepted 64-edge stress case, concurrent entries and lifecycle
fixtures. Separate requested checkpoints, allocated worker tasks,
Store submissions, backend dispatches, final payload and time/order
boundaries. The proposed bound is one shared writer plus latest pending
per-entry state; the actual task/dispatch counts must be demonstrated.
Full shutdown, interruption of active I/O, cancellation/error
ownership, real-world frequency and physical-media/Recorder profiling
remain explicitly unverified at this stage. No additional loss window,
implementation or final Issue #39 acceptance is granted by this design
assessment alone.


## Stage 2 accepted baseline

[PR #66](https://github.com/undel-gh/HA-Laundry-Monitor/pull/66) corrected
reviewed HEAD `b9b5e78d5ed7e5e783d54e5bff77e368e52657e7`, merged
`ca6731d7986550ba4f1bc0c6d325dcf4439ffe68`, identical tree
`9dac97c58ada295d9cf8306677303ba227d87104`.
[Validate #685](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/49286463979)
and [actual-main #686](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/49289830844)
7/7 SUCCESS. Minimum 593 passed, line 2157/2206 (97.78%), branch
534/592 (90.20%), seven unchanged advisory mypy findings (#57).
[Corrected independent GitHub review](https://github.com/undel-gh/HA-Laundry-Monitor/pull/66#pullrequestreview-6330771335)
reproduced 593 passed per Core and all seven new tests together.
Maintainer confirmed both corrected reviews and merged; the first
corrected review is maintainer-reported here. The original failed #684
is not acceptance evidence.

The stage-2 expected observations above were verified by the passing
baseline assertions and review. Together with Stage 1 they justify
bounding integration task pressure and taking explicit ownership of
lifecycle barriers. They do not demonstrate physical disk wear or
representative field burst frequency. The exact accepted before-version
probes are preserved in [pressure baseline](https://github.com/undel-gh/HA-Laundry-Monitor/blob/ca6731d7986550ba4f1bc0c6d325dcf4439ffe68/tests/components/laundry_monitor/test_snapshot_pressure.py)
and [lifecycle baseline](https://github.com/undel-gh/HA-Laundry-Monitor/blob/ca6731d7986550ba4f1bc0c6d325dcf4439ffe68/tests/components/laundry_monitor/test_snapshot_lifecycle.py).

## Stage 3 — Bounded writer implementation candidate

The shared LaundryStateStore owns one writer task. Runtime captures
each snapshot synchronously as before and publishes the serialized
entry mapping synchronously in async_schedule_save. The loaded mapping
is authoritative for diagnostics, not a durability signal. Each request
advances one global revision; no queue of checkpoint objects or
per-checkpoint tasks is retained. The writer copies the outer mapping
(entries are replaced, not mutated), submits it to the public
Store.async_save, and advances its submitted revision only after the
await returns. If the revision changed during I/O, it immediately
submits the latest mapping in the same writer. No debounce or sleep is
introduced. Concurrent late load completion cannot replace a mapping
already published by another loader.

A progress event is replaced and the previous event signalled at each
submission/failure. A revision barrier waits for its own revision,
not the entire potentially continuous writer loop. Cancelling a barrier
does not cancel the writer. Explicit async_save and async_remove await
their respective submission barriers; ordinary checkpoint requests do
not allocate waiters. Removal is a revision of the shared mapping,
not a separate competing write. A completed revision means HA Store
accepted the submission protocol, including its STOP deferral and
handled write errors; it is not an fsync or successful-disk-write receipt.

Runtime async_quiesce cancels subscriptions/timers and stops checkpoint
production. Unload captures a final checkpoint and awaits its revision;
repeated stop waits for that same revision, not a second capture. The
runtime registers a STOP listener to do this before HA FINAL_WRITE,
including when Core does not unload entries. Entry unload cleanup also
quiesces the runtime; the removal hook quiesces a retained runtime if
a failed unload left runtime_data present. A stale callback from that
runtime cannot reinsert the old entry. Normal reload constructs a new
runtime. This adds an explicit graceful STOP checkpoint, including
idle runtimes; such final work is intentional lifecycle work, not an
optimization of STOP write count.

### Failure and cancellation disposition

- Expected WriteError/SerializationError handling remains owned by HA
  Store. A logged/swallowed error may leave the latest mapping ahead
  of persisted data. A later checkpoint resubmits that mapping.
- Unexpected exceptions from Store stop the writer, keep the latest
  revision dirty, log the failure and fail unsatisfied barriers.
  A subsequent checkpoint may retry; there is no immediate retry loop.
- The integration does not cancel its writer on unload or removal.
  Direct external cancellation of the writer itself may interrupt the
  await while executor I/O is still active; the candidate conservatively
  disables further dispatch in this store instance, logs that a restart
  is required, preserves in-memory latest data, and fails outstanding
  barriers. It deliberately does not start competing I/O with unknown
  ordering. This rare failure-path policy is a **candidate trade-off
  requiring explicit acceptance**: dirty data can remain unsaved until
  restart. It is not a guarantee of persistence under forced shutdown
  or a measured additional crash-loss window. Direct cancellation
  probes hold a fixture gate after dispatch, not an executing disk I/O.
- No change to Store defaults, schema, detector decisions, entity
  publication or Recorder cadence. Full Core timeout behavior, actual
  executor interruption and physical-media durability remain separate
  verification/disposition requirements.

### Before/after verification targets

The two existing pressure scenarios and seven lifecycle scenarios now
exercise the candidate, rather than preserving assertions that require
the inefficient baseline. Their baseline IDs and counts are recorded
at the exact accepted commit above. The revised tests preserve the
same workloads and relevant payload/evidence checks, with request,
writer-task and Store-submission counts separated. Six additional cases
cover unexpected error/retry, direct writer cancellation, target revision
barrier independence, actual Core async_stop with an in-flight writer,
retained runtime removal-hook quiescence, and late load completion.
The actual Core shutdown test uses HA's full STOP/FINAL_WRITE/CLOSE
sequence in the pytest fixture (not an OS process termination or
physical disk benchmark). The retained runtime probe exercises the
integration hook directly, not Core's full failed-platform-unload path.
All class patches remain scoped within test bodies before fixture
teardown.

| Workload | Baseline requests / worker tasks / Store submissions / dispatches | Candidate target |
| --- | --- | --- |
| 240 non-concluding electrical reports | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 |
| 3 drained rising edges | 3 / 3 / 3 / 3 | 3 / 3 / 3 / 3 |
| 64 rising edges behind held writer lock | 64 / 64 / 64 / 2 | 64 / 1 / 2 / 2 |
| Two entries and reload | 5 / see baseline / 5 / 2 | 5 / 1 / 2 / 2 |
| Two entries and remove | 6 incl. removal / see baseline / 6 / 3 | 6 incl. removal / 2 / 3 / 3 |
| Five drained mixed checkpoints | 5 / see baseline / 5 / 5 | 5 / 5 / 5 / 5 |

Only the baseline numbers are accepted measurements. Candidate counts
are assertions pending exact-HEAD supported CI, independent review and
post-merge validation. A successful target run would reduce blocked-case
integration task pressure without reducing the two backend dispatches.
No promise of improved physical disk write count or wall-clock
performance. No issue completion or release signoff; Stage 4 must
record comparative evidence, scrutinize shutdown timeouts, error and
cancellation trade-offs and full recovery contracts before acceptance.


## Stage 3 accepted implementation

[PR #67](https://github.com/undel-gh/HA-Laundry-Monitor/pull/67) reviewed
HEAD `2e5628bf1714ab9a3516d95221bb9de592a42e7b`, merged
`b0ef0e784bd35e386dac5f09f7a169d960515975`, identical tree
`5c7597f7092372e79f7f1322e31ccd25f95b48af`.
[Validate #688](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/49293026948)
and [actual-main #689](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/49299068022)
7/7 SUCCESS. Minimum 599 passed, line 2231/2282 (97.77%), branch
556/616 (90.26%), seven unchanged advisory mypy findings (#57).
[Archived reviewer 1](https://github.com/undel-gh/HA-Laundry-Monitor/pull/67#issuecomment-7700631382)
and [independent reviewer 2](https://github.com/undel-gh/HA-Laundry-Monitor/pull/67#pullrequestreview-6331497758)
verified the exact candidate and reproduced the table's target counts.
The maintainer accepted the failure-path trade-off for Stage 3 and
merged; final persistence disposition remains open. Initial #687
format-only failure is not acceptance evidence.

The accepted 64-request workload reduces integration-owned tasks from
64 to one and Store submissions from 64 to two, with two fixture
dispatches before and after. The other workloads retain the expected
counts in the Stage 3 table. Both reviewers checked the corrected tree;
reviewer 1 also reports 48 revisions across four entries, multiple
waiters and detected negative controls (single-iteration writer and
missing late-load guard). Additional reviewer experiments are
attributed, not author reruns or committed harnesses. The new code
increases covered statements by 74 of 76 added and covered branches by
22 of 24 added; uncovered statements 49 to 51 and branches 58 to 60.
This is not a pure coverage increase.

## Stage 4a — Lifecycle hardening and failure characterization

This increment separates producer quiescence from permanent retirement.
A successfully started runtime may be quiesced before async_stop:
the first stop still captures and awaits a final revision, and concurrent
or repeated stops share that revision. Retirement is explicit and
prevents even a late async_stop from reinserting an entry removed
from the shared mapping. The integration removal hook retires any
retained runtime_data before deleting its mapping entry. Ordinary Core
unload still captures a final checkpoint before unload callbacks run.
A runtime that has not completed startup does not owe a final snapshot;
quiescence before or during restore prevents subsequent subscription
installation and avoids overwriting recovered data. These are lifecycle
guards, not a change to the detector or snapshot recovery policy.

Eight new test cases in the existing lifecycle suite exercise:

| Case | Expected invariant |
| --- | --- |
| Schedule before Store load | Reject without revision, task or mapping change |
| Absent-entry removal | Wait for existing dirty revision; no redundant revision/write |
| Quiesce then concurrent/repeated stop | Exactly one final checkpoint and submission |
| Quiesce before start | No startup subscriptions or final checkpoint; prior stored data intact |
| Quiesce during pending restore | Same invariant after the restore await resumes |
| Full Core removal after writer cancellation, last entry | Entry removed despite hook error; latest mapping no longer contains entry; fresh Store still reads old snapshot |
| Same removal, another configured but unloaded entry | Orphan remains; unrelated entry payload unchanged |
| Retire during in-flight final checkpoint | Removal wins; no late checkpoint resurrection |

The retained-runtime removal regression also explicitly invokes a late
async_stop. The new tests retain scoped class patches as in Stages 2–3.
Expected assertions are pending exact-HEAD CI and review.

### Removal and restart boundary

All three supported Core versions delete the config entry from the
collection before awaiting its remove hook, and catch/log ordinary
exceptions from that hook. See exact tagged config_entries.py sources:
[minimum](https://github.com/home-assistant/core/blob/836740c247b334d11df3058850878d061168dc57/homeassistant/config_entries.py),
[legacy](https://github.com/home-assistant/core/blob/357cae5c598dfcd7a0ea7dc5b1facccd4ec6037b/homeassistant/config_entries.py),
[current](https://github.com/home-assistant/core/blob/d8a0dc698c8946b44e455d904000db563cfbf1ba/homeassistant/config_entries.py).
Consequently a failed removal barrier is not a transaction rollback of
Core entry deletion. In the new probes, fail-closed also makes normal
unload return failure; the expected Core removal result requires
restart. The original stored snapshot can remain even when the
config entry and latest in-memory mapping are gone. The fresh
LaundryStateStore readback models loss of the singleton using fixture
storage, not a complete Core process restart or disk durability.

Do not automatically discard every payload lacking a currently loaded
runtime: disabled, failed-setup or unloaded entries can still be valid
owners. A cleanup policy must use the authoritative config-entry
registry at a proven safe lifecycle boundary, not the set of loaded
runtime objects. Last-entry removal is a special case: after restart
there may be no integration setup at all, so cleanup on next setup
cannot promise immediate removal of the orphan. Do not remove the
entire shared file in a cancellation handler or start a competing
writer while executor ordering is uncertain. Stage 4a deliberately
characterizes the orphan without authorizing a new deletion policy.
Stage 4b must evaluate safe cleanup on later healthy execution,
last-entry behavior, recovery and whether an explicit residual risk
is acceptable; any changed retention/deletion policy needs review.

### Static-analysis and remaining gates

The schedule-before-load and absent-entry branches are tested rather
than removed to improve coverage. The no-STOP-listener quiesce path is
also exercised. The existing advisory TRY003 sites from Stage 3 retain their
exception types/messages; Stage 4a adds no advisory TRY sites. TRY400 in the cancellation
handler is intentionally left as a fixed error message rather than
including an externally supplied cancellation payload/traceback.
No blanket suppression or lint gate change. This is a logging
disposition candidate, not an assertion that all unexpected exception
logs are free of sensitive data. The per-runtime graceful STOP
checkpoint (including idle entries) remains intentional; comparative
idle/multiple-entry STOP evidence is still required.

Stage 4a is not final Issue #39 acceptance. Stage 4b investigates actual
Core shutdown timeout and interruption of executor I/O, failure/recovery
and orphan-cleanup disposition. Stage 4c records the full comparative
and final acceptance evidence after those results. Neither a fresh
Store readback nor an awaited submission guarantees fsync, atomic
crash recovery or persistence of dirty memory after restart.
No additional persistence-loss window is approved by Stage 4a.


## Stage 4a accepted lifecycle hardening

[PR #68](https://github.com/undel-gh/HA-Laundry-Monitor/pull/68) reviewed
HEAD `d0fcd148aa10c0c684ba1a279ee34007d060cb03`, merged
`95c1e5032510a035644d955c8082ee8674a5c984`, identical tree
`82e8abe070ca367caf568f2d3b88dff3c4900b8b`.
[Validate #690](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/49300196206)
and [actual-main #691](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/49307626307)
7/7 SUCCESS. Minimum 607 passed, line 2245/2294 (97.86%), branch
565/620 (91.13%), combined 2810/2914 (96.43%). Seven identical
advisory mypy diagnostics, five existing advisory TRY sites, no new
TRY sites in Stage 4a. Uncovered statements 51 to 49 and arcs 60
to 55, with the prior defensive gaps exercised.
[Archived reviewer 1](https://github.com/undel-gh/HA-Laundry-Monitor/pull/68#issuecomment-7701968026)
and [independent reviewer 2](https://github.com/undel-gh/HA-Laundry-Monitor/pull/68#pullrequestreview-6332285728)
confirmed scoped lifecycle hardening and the full-Core removal orphan
risk. The first reviewer reports two detected negative controls
(retirement and post-restore guards) and a synthetic full-integration
startup interruption probe; these are attributed reviewer experiments,
not author reruns or committed harnesses.

## Stage 4b.1 — Startup completion at the integration boundary

Stage 4a prevents a quiesced runtime from installing late subscriptions
or publishing a final snapshot if startup is incomplete. Its
async_start method formerly returned None on both normal completion
and early return, so async_setup_entry could still forward platforms,
start Repairs and report successful setup for a stopped runtime.
Reviewer 1 reproduced this synthetic integration-boundary gap
(LOADED with _started=False and _stopping=True). Reachability through
ordinary Core unload, removal or STOP was not established.

The candidate makes async_start return a boolean completion result:
False at the existing pre-start and post-restore stopping guards,
True only after normal startup finishes. The integration checks this
result before forwarding platforms or constructing Repairs. An
interrupted startup raises ConfigEntryError with fixed explanatory
text; this uses Core's setup-error mechanism rather than a retry
or a falsely successful setup. The original async_on_unload quiesce
callback remains registered before startup. Exceptions and genuine
task cancellation are not caught or converted to boolean results by
the runtime or integration. The change does not add a new retry loop
or an interruption source.

For the three supported Core versions, the exact tagged
config_entries.py sources cited above handle ConfigEntryError,
process setup-failure unload callbacks, and set SETUP_ERROR rather
than LOADED for a failed setup. The current Core also normalizes
the component setup return contract, so an explicit ConfigEntryError
is preferable to depending on legacy False-return behavior.
A deliberate later reload can construct a fresh runtime through the
normal Core entry lifecycle.

The two existing runtime-level incomplete-startup cases now assert
the False completion result. Two additional cases use the actual
Core config-entry setup API, injecting quiescence before startup or
at a gated restore await, with a real seeded HA Store snapshot.
They assert setup False/SETUP_ERROR, no platform forwarding or Repairs
start, no new checkpoint/revision or listener, unchanged stored
payload, and successful explicit reload with a fresh running runtime
restoring the prior cycle start and laundry state. The injection is
controlled synthetic interruption, not evidence that normal Core
operations can cause the race. These assertions are pending exact-HEAD
CI and independent review. Expected regression suite: 609 tests.

No writer, storage schema, fail-closed policy, detector or entity
publication changes. Actual shutdown timeout and interruption of
executor I/O remain Stage 4b.2, orphan cleanup and final failure
policy Stage 4b.3, and comparative/idle STOP evidence and final
acceptance Stage 4c. No final Issue #39 or release signoff.


## Stage 4b.1 accepted startup completion

[PR #69](https://github.com/undel-gh/HA-Laundry-Monitor/pull/69) reviewed
HEAD `d1c6fd982f06f7804fc3fa353cdf7745403ade1e`, merged
`e166afc2db11bef91a47e1da831aef5fe111d021`, identical tree
`60b7b394857810ac0d0a21138cc1e4d5490ddf8e`.
[Validate #693](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/49311845912)
and [actual-main #694](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/49321582651)
7/7 SUCCESS. 609 tests, minimum line 2248/2297 (97.87%), branch
567/622 (91.16%), combined 2815/2919 (96.44%), seven identical
advisory mypy diagnostics; uncovered statements/arcs 49/55 unchanged.
Initial #692 failed only I001 and is excluded from final acceptance.
[Archived reviewer 1](https://github.com/undel-gh/HA-Laundry-Monitor/pull/69#issuecomment-7704029045)
and [independent reviewer 2](https://github.com/undel-gh/HA-Laundry-Monitor/pull/69#pullrequestreview-6333448992)
confirmed the two full-Core setup/reload tests and detected the
boundary-check negative control. Additional reviewer cancellation,
exception and mutation probes are attributed, not author reruns or
committed harnesses.

Advisory TRY inventory increased 5 to 6 (TRY003 4 to 5; TRY400
unchanged at one). The new site is __init__.py:46, the fixed-message
native ConfigEntryError. Retain the native HA exception and useful
explanatory text rather than introduce a custom class solely for
an advisory rule. No suppression or lint gate change.

## Stage 4b.2 — Shutdown timeout and live executor interruption

Research only; no change to production code or cancellation policy.
The accepted Stage 4b.1 tree is the before-version for these probes.

### Exact upstream shutdown and executor contracts

The three pinned Core commits cited above have the same relevant
shutdown, eager task creation and executor tracking semantics. See
core.py at
[minimum](https://github.com/home-assistant/core/blob/836740c247b334d11df3058850878d061168dc57/homeassistant/core.py),
[legacy](https://github.com/home-assistant/core/blob/357cae5c598dfcd7a0ea7dc5b1facccd4ec6037b/homeassistant/core.py)
and [current](https://github.com/home-assistant/core/blob/d8a0dc698c8946b44e455d904000db563cfbf1ba/homeassistant/core.py).
The named functions are async_stop, async_block_till_done,
async_create_task_internal and async_add_executor_job.

| Core phase | Default budget (seconds) | Relevant behavior |
| --- | ---: | --- |
| Shutdown jobs | 20 | Run registered shutdown jobs |
| STOP integrations | 100 | Preserve old foreground task set, replace current set, cancel background futures/tasks, fire STOP, wait for new work |
| FINAL_WRITE | 60 | Set final_write state, fire FINAL_WRITE, wait for new work |
| CLOSE | 30 | Fire CLOSE, cancel surviving pre-STOP foreground work (individual task await limited to 0.1 s), then drain current work |

These are phase wait budgets, not a measured total process-exit
deadline. async_block_till_done waits using asyncio.wait rather than
owning each child await: a timeout of the enclosing wait does not by
itself cancel all the underlying tasks. Core later explicitly cancels
survivors. Cancellation of an asyncio Future wrapping an already
running executor job does not stop that thread.

The default Store serialization and executor write paths were inspected
in Stage 1. In minimum/legacy, _async_write_data prepares the JSON
envelope and awaits async_add_executor_job(_write_prepared_data, ...).
Current prepares the envelope and calls _FileStoreIO.async_write,
which awaits async_add_executor_job(_write, ...). Both use
write_utf8_file when atomic_writes is False (the integration default),
which still writes a temporary file and renames it into place;
do not equate this with the optional fsync/atomic-writes contract.
The original Store async lock encloses the await, not the lifetime
of a thread after that await is cancelled. A new write could acquire
the lock while the previous thread is still alive.

A further source-derived risk deserves specific testing. The integration
starts its writer with hass.async_create_task's default eager_start=True.
Core registers a noncompleted eager task in its foreground set only
after the initial eager execution suspends. async_add_executor_job
classifies a Future by whether the current task is already in that
foreground set. If the first Store write reaches executor dispatch
without suspending earlier, its Future can be background-tracked.
STOP cancels background work before the STOP listeners run; the
integration writer awaiting that Future may therefore enter fail-closed
even without exhausting the STOP timeout. This is a source-derived
hypothesis about the accepted production path, not a field observation.
A preceding suspension can put the first executor Future in the
foreground set instead. Core also replaces its task set at STOP;
subsequent executor dispatch from a pre-STOP task can be classified
differently. Do not equate task and executor-Future ownership.

### Real-thread research probes

Five new parameterized cases in test_snapshot_lifecycle.py keep the
original integration writer, real Store.async_save/lock/FINAL_WRITE
protocol and actual Core shutdown mechanism. A scoped test adapter
replaces only the target Store._async_write_data, normally intercepted
by pytest storage fixtures. It freezes the submitted envelope as JSON
and uses the actual hass.async_add_executor_job and HA write_utf8_file
to write a separate file under pytest tmp_path. A threading.Event
holds the first live worker before file replacement; the event loop
observes thread start and completion independently of the cancelled
Future. The probe checks the worker thread identity and actual file
contents. It does not merely hold a mock coroutine after a completed
fixture dispatch.

| Scenario | Expected observations (pending CI/review) |
| --- | --- |
| Direct writer cancellation, normal policy | Future and writer cancelled, old worker still held, dirty latest mapping retained, barriers fail, no second submission, old payload reaches actual file after release |
| Deliberate unsafe bypass control | Same cancellation; explicitly call underlying Store.async_save only in the isolated test while old worker is held. New payload reaches file first; release old worker and observe stale overwrite despite Store async lock |
| Actual Core STOP, no pre-dispatch yield | Eager dispatch Future is background-tracked; STOP cancels it early, writer fails closed, no STOP/final-write timeout needed; old worker still alive until test release |
| Actual STOP timeout, release at FINAL_WRITE | Explicit test-only yield before first dispatch lets Core register the eager writer; first Future foreground-tracked, STOP wait times out without cancelling it. Release during FINAL_WRITE, both submissions finish and final revision reaches file |
| Actual STOP and FINAL_WRITE timeouts | Same foreground test seam, thread held across both shortened timeouts; Core cancels old work in close stage, latest dirty revision remains unsubmitted and barrier fails; old thread can finish later |

The shutdown tests call actual hass.async_stop(force=True) and shorten
only the named STOP and FINAL_WRITE budgets (0.2 s for forced expiry,
2 s for the non-expiring control). The deliberate pre-dispatch yield
in two cases is a test seam to distinguish foreground timeout behavior
from eager background cancellation. The eager case has no such yield.
We assert Core state, log messages, cancellation timing at FINAL_WRITE,
task/Future classification, revision/barrier status and actual file
payload. All patches are scoped; the worker is released and its
completion observed before exiting the scope, even after cancellation.
The unsafe bypass is a negative control, never production behavior.

Initial [Validate #695](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/49323366255)
reported 614 passed plus one teardown error on each Core. All five
research case bodies passed, including the eager classification and
stale overwrite assertions, but the eager STOP listener raised
RuntimeError("Snapshot writer failed") from the cancelled executor
Future and its task exception was not retrieved. The HA fixture
correctly reported this as an error. The timeout case also logged an
unretrieved STOP task exception. This is additional failure-path
evidence, not a production correction or a green suite. The corrected
research harness retains Core's actual STOP listener task by a scoped
observer registered during entry setup, calls the original listener
without catching its exception, and explicitly awaits that same task.
Success must return normally; both failure modes must raise the exact
RuntimeError chained to the writer's recorded CancelledError. Other
exceptions are not accepted. No global exception handler or fixture
error suppression is used. The existing thread/file/timeout assertions
remain in force. Production STOP listener exception handling remains
an explicit follow-up together with the eager scheduling risk.

Limitations: this is real executor work and real file replacement
on a temporary file, but the adapter substitutes native Store
serialization/dispatch and its output path; no claim to have exercised
every native storage backend or interrupted a filesystem syscall
mid-execution. The gate holds a running worker before the write,
not during a kernel write, fsync or hardware failure. A released worker
may finish after CoreState.stopped in the test; no operating-system
process exit, power loss, physical-media durability, actual default
timeout elapsed time or process-restart recovery is measured.
The current file is inspected directly, not via fixture readback.
No production payload, filesystem or config entry is touched.

### Provisional decision gates

If the eager/background hypothesis reproduces, it is materially more
reachable than the previously considered external writer.cancel only
scenario: normal STOP can cancel active executor work. Evaluate
ensuring foreground registration before dispatch (for example
eager_start=False) in a separately reviewed corrective increment.
This would retain synchronous capture/publication but move initial
dispatch to a scheduled loop turn; evaluate resulting coalescing,
first-checkpoint ordering and cancellation-before-task-body semantics.
Do not treat such a change as automatically sufficient for all STOP
and FINAL_WRITE timeouts. Do not suppress real cancellation or shield
a write indefinitely merely to obtain a successful barrier.

The unsafe bypass control is intended to establish why restarting the
writer immediately after cancelled executor await can be unsound.
A safe recovery policy needs ownership of confirmed completion, not
just release of the asyncio lock. Fail-closed remains interim until
the full failure disposition is accepted. No new automatic pruning,
restart/orphan retention policy or additional persistence-loss window
is approved here. Stage 4b.3 must address this evidence, any necessary
scheduling hardening, last-entry orphan handling and safe recovery;
Stage 4c must record comparative and idle/multi-entry STOP evidence.
Expected regression suite: 614 tests per Core. Counts and findings
above are research assertions pending exact-HEAD CI and independent
review, not measured candidate results. Issue #39 remains open.


## Stage 4b.2 accepted shutdown research

[PR #70](https://github.com/undel-gh/HA-Laundry-Monitor/pull/70) reviewed
HEAD `389bf661e0536e7899722230fb767aac2b27c794`, merged
`5692e8583f87ffc1c0eb665aa1d7be9eaa054c38`, identical tree
`666669553eb782bdb38efd24bed74fbed006451d`.
[Validate #696](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/49324591284)
and [actual-main #697](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/49330976100)
7/7 SUCCESS. 614 tests per Core, minimum line 2248/2297 (97.87%),
branch 567/622 (91.16%), combined 2815/2919 (96.44%), uncovered
49/55 and seven identical mypy diagnostics. Production tree unchanged.
Failed initial #695 is failure-path evidence, not acceptance evidence.

[Archived reviewer 1](https://github.com/undel-gh/HA-Laundry-Monitor/pull/70#issuecomment-7705341460)
reports independent native minimum-Core eager-STOP and unsafe-bypass
stale-overwrite probes and a detected eager_start=False negative
control. [Independent reviewer 2](https://github.com/undel-gh/HA-Laundry-Monitor/pull/70#pullrequestreview-6334340121)
reproduced the full suites and focused research cases in all three
pinned Cores and verified exact upstream source contracts. Reviewer 2
could not directly re-fetch #695 logs due to rate limiting; the
author's earlier log inspection and reviewer 1's differential
reproduction support that record. Extra reviewer probes are attributed
results, not author reruns or committed harnesses. Both reviews
accepted the research only and made a production corrective increment
mandatory. Eager/background cancellation is native-reachable during
normal STOP, not only external task cancellation; unsafe retry while
the old worker lives can overwrite the newer mapping. No field
incident or full durability claim.

## Stage 4b.2a — Foreground registration and STOP failure handling

This is a production corrective candidate, not final failure-policy
acceptance. It addresses the two defects identified by Stage 4b.2.
The writer remains shared and bounded to one active integration-owned
task. Capture, mapping replacement, monotonic revisions, Store defaults
and recovery schema are unchanged.

### Registration and initial dispatch

Use hass.async_create_task with explicit eager_start=False. Across the
three audited Core versions this registers the task in the foreground
set before its coroutine runs. Snapshot publication remains synchronous,
but the first Store submission is now scheduled on a subsequent loop
turn. There is no timer, artificial debounce or delay-save mechanism.
Several same-turn checkpoints can coalesce before the first dispatch;
the first submitted envelope may therefore contain later revisions
rather than the first individual checkpoint. A barrier for an earlier
revision is satisfied by submission of that revision or a newer
complete mapping. The new same-turn test expects three requests
(two updates to A, one to B), one writer and one Store submission /
dispatch containing the latest A and B. Existing drained and
held-in-flight workload contracts remain regression gates. The change
to the initial dispatch boundary is intentional and requires reviewer
and maintainer acceptance; no stronger crash-loss-window guarantee
is asserted.

### Cancellation before body entry versus in-flight cancellation

A non-eager task can be cancelled before the coroutine's try/except
executes. A task done callback observes this case and wakes revision
barriers with the recorded CancelledError. An already-done current
writer is also reconciled synchronously by the publication and barrier
paths, so a delayed done callback cannot leave a waiter hanging or
permit stale completion to affect a replacement task. The identity
check and existing error guard make observation idempotent.
In-body cancellation continues to record fail-closed before re-raising;
that path is never treated as pre-start cancellation.

Pre-start cancellation has not attempted Store submission, so it
does not permanently poison the store. A later checkpoint may start a
new writer and submit the latest mapping; no automatic retry is
scheduled. Unsatisfied barriers observe the recorded failure unless
a later successful submission satisfies their target, consistent with
the existing revision/error model. This deliberately distinguishes
known absence of I/O from ambiguous I/O ordering. Cancellation inside
the writer body still retains dirty data, notifies barriers, prevents
further dispatch for that store instance, and requires restart.
This conservative rule remains even if a test later observes worker
completion; safe in-process recovery of uncertain I/O is Stage 4b.3.

New tests pin two independent waiters, zero Store calls after pre-body
cancellation, retry only on a new checkpoint, and reconciliation
before the old done callback runs (both publication and barrier
paths). The old callback must not poison the replacement. No arbitrary
suppression of CancelledError.

### STOP event versus explicit lifecycle

SnapshotWriteError is a RuntimeError subtype for failed revision
submission; the barrier keeps the previous message and chained cause.
Only the runtime STOP event listener catches this type and logs a
fixed non-sensitive message that the final checkpoint failed during
shutdown. It neither claims success of persistence nor launches a
retry; Core can continue its shutdown without an unretrieved task
exception. Explicit async_stop, unload/remove and Store barriers still
propagate the typed failure. Genuine task cancellation and unrelated
exceptions remain transparent. No change to Core's handling of
WriteError/SerializationError internally swallowed by Store. Tests
exercise actual Core STOP with unexpected Store submission failure,
the same failed revision on explicit stop, cancellation of a listener
while the writer remains active, and propagation of unrelated error.
Existing failed unload/removal and orphan characterization remain
regression gates.

### Corrective real-executor evidence

The Stage 4b.2 adapter is retained, and the same cases are extended to
native dispatch. Native mode captures the original Store write method
at collection (before function-scoped storage mocks), invokes that
method for the target Store and redirects its output path under
tmp_path (including current Core's FileStoreIO). It gates the actual
executor job rather than substituting serialization. The dispatched
worker function name is checked against the pinned path. Both modes
preserve the Store save/lock/final-write protocol and use real HA
executor threads and real files. Track every dispatch's classification
and Core state, plus worker exceptions and independent per-worker
completion events; a cancelled Future must not hide a late worker
exception. All gates are released and completions awaited in cleanup.

Initial [Validate #698](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/49333260598)
reported 622 passed and six failed in every Core environment. All
adapter cases, new pre-start/coalescing/STOP error cases and existing
regressions passed. Only native cases failed: native Store write logs
were present, but the worker gate was never entered and no expected
executor job was observed. The class-level executor interception did
not intercept the fixture's concrete hass method. The correction
patches the actual hass instance instead, checks that the target
Store (and current Core's FileStoreIO) resolves that observer, forwards
unrelated jobs through the previous bound method, and invokes the
real Core executor for gated jobs as before. No production changes,
removed assertions, altered timeout budgets or fallback to adapter
mode. The failed run does not establish native corrective behavior
or final acceptance; the corrected matrix must establish it.

[Validate #699](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/49334479119)
confirmed the instance interception correction for minimum and legacy:
628 passed on each, including all six native cases. Current still
reported 622 passed and six native gate failures. The exact
[official pytest-homeassistant 2026.11.1 mock_storage implementation](https://github.com/home-assistant/core/blob/d8a0dc698c8946b44e455d904000db563cfbf1ba/packages/pytest-homeassistant/pytest_homeassistant/common.py#L1502-L1556)
replaces storage._FileStoreIO with MockStoreIO, whose async_write
only decodes the serialized envelope into the fixture dictionary.
Restoring Store._async_write_data alone therefore cannot exercise
native executor dispatch on this pin. The second correction captures
the original _FileStoreIO class before function-scoped patches,
restores its bound async_write on the target I/O instance only,
checks that its worker is the original _write, and retains the
concrete hass executor observer and isolated file path. Other
fixture stores and their mocks remain intact. No production code,
timeout budgets or previous assertions change. Current native proof
remains pending the new exact-HEAD run.

The old eager failure scenario is intentionally replaced by a corrected
normal-STOP scenario; historical failure evidence remains above and
in the accepted research tree. No pre-dispatch yield seam is used
for the corrected shutdown probes.

| Case (both adapter and native) | Expected observation, pending CI |
| --- | --- |
| Direct cancellation | First Future foreground, in-flight failure stays fail-closed; old worker can still complete; no second integration write |
| Unsafe bypass | Test-only bypass after cancellation still allows stale overwrite |
| Pre-STOP writer, release during STOP | Initial foreground Future survives STOP sweep; latest final checkpoint deferred to FINAL_WRITE, persisted |
| Pre-STOP writer, STOP timeout then release at FINAL_WRITE | Future not cancelled at FINAL_WRITE; both submissions complete; latest persisted |
| Pre-STOP writer, STOP and FINAL_WRITE timeout | Foreground Future cancelled only later; dirty revision not submitted; STOP logs failure; explicit barrier still raises; old worker can complete |
| Writer created by STOP checkpoint | No pre-STOP write; STOP submits deferred envelope, FINAL_WRITE writes it; correct final revision |

For the pre-STOP success cases, expect dispatch classifications
[foreground, background]: Core replaced its task set, so a later
dispatch from the old writer or eager FINAL_WRITE event task can be
background-classified. The initial STOP background cancellation
sweep has already passed. For a writer created during STOP, the
only actual backend dispatch is expected at FINAL_WRITE from the
eager Store listener (background). This is not a guarantee of
unlimited shutdown time. The timeout case holds the original thread
through both shortened budgets and retains fail-closed; the STOP
listener must complete normally after reporting the typed barrier
failure. Assertions pin cancellation status at FINAL_WRITE and the
dispatch stage, not nanosecond timing.

Limitations: actual file work is held before replacement, not inside
a kernel syscall. Only test timeout budgets shortened. No OS process
exit, fsync, power-loss, storage-media durability, actual default
timeout latency or full restart claim. The native mode exercises
pinned native serialization/dispatch with a controlled worker gate
and test output path; no production filesystem touched.

Stage 4b.2a expected test delta: five old research parameterizations
become twelve corrected adapter/native cases (+7); seven additional
coalescing, pre-start cancellation and STOP failure cases (+7).
Expected full suite 628 per Core. Production coverage and advisory
inventory must be measured, not presumed unchanged. A new fixed
error-level STOP log may add advisory TRY400; retain meaningful
fixed logging without attaching arbitrary underlying error text.
No new lint suppressions or gate changes. Stage 4b.3 must still decide
final failure/recovery and orphan retention/cleanup, including last
entry, and Stage 4c comparative/idle/multi-entry STOP acceptance.
No final Issue #39 or release signoff.

## Stage 4b.3 — Orphan cleanup and final failure policy candidate

### Accepted predecessor and current Core

PR #71 was maintainer-approved and merged at
`2909bb00a6529c23af63c7f636f4655065f77215`.
The four changed file blobs match reviewed HEAD
`372fad28a1c0e1f1d0052e8e62e0ed24d5e982f6`; the
[actual-main Validate #701](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/49343912463)
has seven successful jobs. The accepted first-dispatch scheduling interval,
same-turn coalescing, pre-start retry, fixed STOP error log and defensive
barrier guard are retained. The guard now has an invariant comment; no
suppression or artificial coverage test is added.

Core 2026.12.2 and matching official fixture package were published on
2026-12-10. The
[official fixture metadata](https://github.com/home-assistant/core/blob/2026.12.2/packages/pytest-homeassistant/pyproject.toml)
pins pytest 9.2.0. Advance current to 2026.12.2 and retain 2026.11.1
as the previous comparison environment, with minimum and legacy unchanged.
All four full suites must pass the existing aggregate Tests gate.
The prior official fixture's `MockStoreIO` seam is still present in
[2026.12.2](https://github.com/home-assistant/core/blob/2026.12.2/packages/pytest-homeassistant/pytest_homeassistant/common.py);
retain native interception and do not silently fall back to the adapter.

### Failure and uncertain-I/O disposition

The [2026.12.2 Store](https://github.com/home-assistant/core/blob/2026.12.2/homeassistant/helpers/storage.py)
still awaits a FileStoreIO executor job under its asyncio write lock and
catches SerializationError/WriteError. Cancellation of the awaiting Future
does not prove thread completion; release of that lock is not an I/O fence.
The public Store contract exposes neither a completion token for a cancelled
worker nor a success acknowledgement for internally caught errors.
Retain fail-closed for in-body cancellation for the lifetime of the shared
store; no timer, retry, replacement Store, private executor inspection,
file deletion or lock bypass is allowed as recovery. Only a genuine process
restart excludes an old process's live executor from the new instance;
dirty memory may be lost and previously submitted data may be stale.
Do not confuse reload, unload, new config entry or test-fixture replacement
with process restart. Pre-body cancellation and ordinary returned exceptions
retain the accepted next-checkpoint retry policy; no autonomous retry loop.
A barrier acknowledges a Store submission, never fsync or physical durability.
STOP-specific fixed failure logging and explicit lifecycle error propagation
remain unchanged. Core's swallowed errors remain a limitation, not success
of physical persistence.

### Registry-based orphan reconciliation

The [2026.12.2 ConfigEntries implementation](https://github.com/home-assistant/core/blob/2026.12.2/homeassistant/config_entries.py)
deletes a config entry before invoking its remove hook, whose ordinary
exceptions Core logs. A failed hook or a swallowed Store write error can
therefore leave a persisted orphan. A loaded runtime list is not the
authority for removal.

After successful runtime startup, inspect the complete domain registry
(including disabled, ignored and unloaded entries), on the event loop,
without an await between the registry snapshot and mapping mutation.
Only keys absent from the registry are removed, without decoding or
rewriting retained entries. An uninitialized or clean store is a no-op.
Publish at most one dirty revision through the same shared bounded writer;
do not block setup on its barrier or claim persistence success. If a
writer is already busy, normal latest-mapping coalescing applies. If it is
fail-closed, cleanup changes memory only and never dispatches competing I/O.
An ordinary failure is retried only by a subsequent checkpoint, as before.
Existing explicit removal quiesces/retires its runtime, removes the entry
and waits on its revision; normal last-entry removal submits an empty
mapping, not Store.async_remove. No change to snapshot format/version,
detector policy, checkpoint cadence, or retention for registered entries.

**Last-entry limitation / maintainer disposition:** when the final entry
was deleted and persistence failed, no remaining config entry may activate
this integration on restart. An orphan may therefore remain in the Store
until a later successful activation (including creation of a new entry).
A restart alone is not an automatic cleanup guarantee. Do not introduce
an always-loaded HA component, global startup listener, tombstone store,
private Core hook, or automatic deletion of the shared file to hide this
limitation. For urgent offline cleanup with no configured Laundry Monitor
entries, the administrator may stop HA completely, back up configuration,
verify no process or integration instance is using the file, and remove
only the integration's own `.storage/laundry_monitor.runtime` file before
starting HA. Never do this while HA is running or when valid entries remain;
do not modify the Core config entry registry. This manual procedure is
not an automated retention guarantee. Acceptance of conditional cleanup
and this last-entry limitation is required before merge. If immediate
guaranteed deletion after failed I/O is required, a separate persistence
architecture and durability assessment is necessary.

### Regression evidence required

New tests cover actual Core activation with an orphan alone or alongside
disabled/unloaded entries, opaque retained fields, no-op behavior, cleanup
during an in-flight checkpoint, adapter/native late-worker cancellation
without bypass, and last-entry swallowed WriteError followed by controlled
fresh activation. Seven additional parameterized cases are expected
(635 total per Core); the previous full-Core removal/cancellation tests
remain characterization gates. The fixture reactivation is not a process
restart; the native gates hold before replacement, not mid-syscall.
Exact candidate CI and two independent reviews must establish the results.
No claim of power-loss safety, physical disk writes, fsync, process-exit
recovery or guaranteed cleanup while the integration is absent.
Stage 4c comparative/idle/multi-entry STOP and final Issue #39 acceptance
remain required.

## Stage 4b.3 accepted policy

[PR #72](https://github.com/undel-gh/HA-Laundry-Monitor/pull/72) reviewed
HEAD `28057470def12e51d525befcd42669921efd859a`, merged
`7bddb330928df18f6ee953ac5940b8628a236844`; all nine changed blobs
match. [Exact-head #702](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/49347081992)
and [actual-main #703](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/49353060295)
8/8 SUCCESS, 635 tests per Core across 2026.6.0 / 2026.10.4 /
2026.11.1 / 2026.12.2. Minimum #703 line 2279/2328 (97.90%),
branch 582/634 (91.80%), combined 2861/2962 (96.59%);
seven exact advisory mypy diagnostics unchanged from #701.
[Review 1](https://github.com/undel-gh/HA-Laundry-Monitor/pull/72#issuecomment-7708417346)
and [review 2](https://github.com/undel-gh/HA-Laundry-Monitor/pull/72#pullrequestreview-6336261513)
accepted the architecture. Maintainer explicitly accepted registry-based
reconciliation, in-process fail-closed and conditional last-entry
retention/offline fallback and merged. The remaining limitation is an
accepted policy, not guaranteed physical deletion.

## Stage 4c — Comparative verification and final acceptance candidate

### Comparison methodology and evidence

Use the accepted Stage 1 and 2 baseline, not an inferred disk-write
count. For direct reproduction on the common minimum pin, check out
`f9f29d1172a21222f4b0bc1a7fe8fcf512554bd1` separately and run
the original pressure test with `requirements_test_min.txt`:

```sh
python -m pip install -r requirements_test_min.txt
python -m pip check
python -m pytest -vv -s tests/components/laundry_monitor/test_snapshot_pressure.py
```

Run the same command on the final candidate in a separate environment.
The baseline test is named test_baseline_snapshot_pressure and the
candidate is test_bounded_snapshot_pressure; the 240 electrical reports,
three drained edges, 64 held-lock edges, evidence ordering and readback
are retained. The final implementation observes the shared writer
rather than the old per-request integration save tasks. Distinguish
runtime checkpoint requests, distinct integration-owned writer/save
tasks, peak concurrent saves, Store calls and backend dispatches.
CI passing assertions are executable count evidence; independent
reproduction with -s also exposes the printed counts. This increment
does not rerun the historical checkout locally or report wall-clock
speedup. Accepted baseline is #682/#683 (and #685/#686 for lifecycle);
accepted final production is #702/#703. Exact candidate revalidation
and review are still required.

| Workload | Baseline requests / tasks / Store submissions / dispatches | Final accepted production assertions |
| --- | --- | --- |
| 240 non-concluding electrical reports | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 |
| Three drained edges | 3 / 3 / 3 / 3 | 3 / 3 / 3 / 3 |
| 64 held-lock edges | 64 / 64 / 64 / 2 | 64 / 1 / 2 / 2 |
| Two entries and reload | 5 / see Stage 2 / 5 / 2 | 5 / 1 / 2 / 2 |
| Two entries and remove | 6 incl. removal / see Stage 2 / 6 / 3 | 6 incl. removal / 2 / 3 / 3 |
| Five drained mixed checkpoints | 5 / see Stage 2 / 5 / 5 | 5 / 5 / 5 / 5 |

The 64 held-lock case reduces tasks and peak outstanding saves from
64 to 1 (98.4375%) and Store calls from 64 to 2 (96.875%); dispatches
stay at two. Peak integration saves and writers are bounded at one.
Sparse checkpoint cost is unchanged. No disk-wear, memory-use, CPU,
field event frequency or Recorder transaction claim follows. Event-loop
progress is observed in the gated workloads, not a measured latency bound.
The previous reviewer-only same-turn differential (64 requests, one
writer, 2->1 calls and dispatches across Stage 4b.2/4b.2a) remains
attributed evidence; the new 64 same-turn test pins one latest complete
mapping across two entries with zero dispatch before yielding.
It is a direct store publication workload, not a physical sensor burst.

### New closure evidence (expected, pending candidate CI)

- Idle runtime: 120 power + 120 current reports, zero revisions,
  writer tasks, submissions and backend dispatches; actual STOP
  still captures one final checkpoint, one writer, one Store call and
  one dispatch. Repeated stop/late scheduling is a no-op. No idle
  write-elision optimization or detector change is proposed.
- 64 same-turn publications over two keys: one writer, one submission,
  one dispatch; latest complete mapping contains both entries.
- Two loaded entries plus an unloaded retained entry, actual Core
  STOP/FINAL_WRITE/CLOSE, adapter and native paths. Preserve real
  heating evidence, vibration timestamps, laundry tracking and the
  unloaded entry's raw mapping. Both loaded STOP tasks complete and
  their distinct target revisions are either satisfied or explicitly
  failed. Stop-created case expects one shared writer/Store call/
  dispatch at FINAL_WRITE; held pre-STOP case expects one writer and
  two submissions/dispatches. Both timeouts case expects one writer,
  one dispatch, both unsatisfied barriers and two fixed STOP error
  reports; cancelled worker can finish late without competing I/O.
  No stale post-stop checkpoint. Gate holds real file work before
  replacement and retains shortened timeout budgets as in Stage 4b.2a.

Eight added parameterized cases are expected (643 per Core).
All existing pressure, mixed, reload/remove, cancellation and orphan
tests remain intact. Production files, schema, requirements, workflow,
detectors and release files are unchanged. Coverage may change through
new paths exercised by tests; report measured counts, not a target
increase. No artificial defensive-state injection solely for coverage.

### Final acceptance mapping and limits

| Issue #39 criterion | Evidence and final disposition |
| --- | --- |
| Audit supported Store and runtime semantics | Stage 1 source audit, 4b.2 executor source/native probes, 4b.3 current Core verification |
| Representative/pathological pressure | Stage 1 baseline, Stage 3 implementation, final retained pressure cases; bounded counts, not disk or CPU benchmarking |
| Decide whether coalescing is justified | Stage 2/3: reduce backlog and clarify ownership; no disk amplification premise |
| Bounded latest-dirty with prompt checkpoints and lifecycle | Stage 3/4a/4b.1/4b.2a; synchronous capture, one writer, no timer, accepted first dispatch scheduling interval |
| Concurrent updates, errors, lifecycle, evidence and ordering | Prior lifecycle and native cancellation/STOP tests, registry reconciliation and final idle/multi-entry probes; pending candidate verification |
| Before/after comparison and trade-offs | Accepted historical counts above, final assertions, explicitly accepted scheduling/cancellation/retention policies; pending final review |

A returned Store submission satisfies a revision barrier, not an fsync
or physical-write acknowledgement. A Core-handled SerializationError
or WriteError can leave older data on disk. A next checkpoint can retry
an ordinary returned error or pre-body cancellation; no autonomous
retry. In-body cancellation is permanently fail-closed in the shared
store for the current process; no competing writer even if the test
observes the old worker finish. Explicit lifecycle callers see failure,
STOP reports the fixed message and genuine cancellation remains
transparent. The non-eager initial dispatch shifts the submission
boundary by a scheduled turn, may coalesce intermediate checkpoints
and is not a crash-durability improvement. Orphans are pruned on
successful activation using the full registry; last-entry removal
failure can retain data indefinitely if no later activation occurs.
Offline procedure and its conditions remain as accepted in Stage 4b.3.
No actual process restart, process exit, mid-syscall interruption,
power-loss or physical-media durability proof. No issue closure or
1.0.0/release signoff before exact-head 8/8 CI, two independent final
reviews, maintainer merge and actual-main CI. #44, #57, #45 and #34
remain separate.

### Stage 4c review correction — direct writer creation evidence

Initial [Validate #704](https://github.com/undel-gh/HA-Laundry-Monitor/actions/runs/49354193446)
at `bd16a9477c31007b0d4882ea8f87568e1fbd9b59` was 7/8: all four
Core suites and aggregate Tests, HACS and Hassfest passed, but the
required Ruff format check failed; the subsequent documentation steps
were skipped. Both independent reports reproduced 643 tests on
minimum/current, and the GitHub reviewer reproduced all four suites.
Both independently repeated the historical pressure comparison at the
common minimum pin; counts agree with the table above. Coverage is
unchanged from #703 (2279/2328 lines, 582/634 branches), and no new
advisory findings were reported. These reviewer results are attributed,
not author reruns or acceptance of the failed exact-head run.

Review 1 additionally found a measurement blind spot: the Store-calling
task sets do not count a writer created but finishing without a Store
call. Its disposable negative control created a writer per revision;
initial same-turn and both STOP-created tests still passed. That is
an evidence defect, not an observed production writer defect. Add a
scoped synchronous wrapper of the target store's _async_write_pending
coroutine factory, which increments at construction, before execution
or cancellation, then returns the original coroutine unchanged. The
existing production call passes that coroutine to async_create_task.
Keep the independent Store-calling task, submission, backend, payload
and completion checks. Idle observes zero creations during reports and
one during STOP, including repeated STOP; 64 same-turn publications
observe one creation before yielding and still one after drain; each
of the six multi-entry STOP cases observes zero/one creations before
STOP (STOP-created/pre-existing writer respectively) and exactly one
across the entire measured interval, including late calls. This counts
factory invocations, not just writers reaching Store.async_save; no
async wrapper, new scheduling seam or modification to production.
The reviewer negative control should now fail on the creation count;
its corrected reproduction is pending review, not claimed executed.

Resolve the three formatter hunks in the same correction without
changing the shutdown assertions, apart from strengthening writer
creation evidence; add a comment to the timeout stale-file assertion.
No test cases added or removed, expected 643 per Core. Fresh exact-HEAD
CI 8/8 and renewed independent reviews remain required; #704 is not
final acceptance evidence. No changes to production, requirements,
workflow, schema, release or the accepted failure policy.
