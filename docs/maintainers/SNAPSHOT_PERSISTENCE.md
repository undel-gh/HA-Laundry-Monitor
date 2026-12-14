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

These are **test hypotheses**, not measured results until exact-HEAD
CI passes. _async_write_data dispatch counts are a logical backend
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
