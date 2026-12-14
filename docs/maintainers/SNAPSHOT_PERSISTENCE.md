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
