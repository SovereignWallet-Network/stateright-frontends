# Check real asyncio code

`stateright.aio` runs **your existing async functions** on a simulated loop that explores orders of modeled I/O and timer completions. You do not write a model. It finds lost updates, deadlocks and crashes. It also finds what a test run cannot show, because no finite run can: a client that waits **forever**, or a retry loop that never succeeds.

```sh
python3 -m pip install ./python     # From a checkout. CPython 3.11 to 3.13.
python3 python/asyncio_demo.py
```

No checker executable is needed for the properties on this page unless stated.

## A lock that starves

Two clients poll until a lock is free. The code never deadlocks and each critical section is safe.

```python
import asyncio
import stateright as sr
from stateright import aio

async def scenario(w):
    lock = asyncio.Lock()

    async def client(name):
        while True:
            while lock.locked():
                await asyncio.sleep(0.1)
            async with lock:
                w.holder = name
                await aio.io("query")          # Stands in for the database.
            await aio.io("pause")

    async with asyncio.TaskGroup() as group:
        group.create_task(client("alice"))
        group.create_task(client("bob"))

def test_bob_is_served():
    holds = sr.atom("bob holds it", lambda w: w.holder == "bob")
    aio.verify(
        scenario,
        sr.ltl("bob is served again and again", holds.eventually().always()),
        setup=lambda: aio.World(holder=None),
        merge=True,  # This example loops forever. See the assumptions below.
    )
```

The test fails with an execution and the part of it that repeats forever. Every query, pause and timer in it completes, and Bob always wakes up at the wrong moment. Delete the polling loop and the same test passes, under the timing and state-equivalence assumptions below.

## Two bugs that shipped in CPython

`python3 python/asyncio_history.py` downloads `asyncio.Semaphore` from old releases and checks the original source.

| Release | Two looping clients | A waiter that times out |
|---|---|---|
| 3.10.2 | **Client 2 starves** in 9 states ([bpo-45997](https://bugs.python.org/issue45997)) | passes |
| 3.10.4 | passes | **Deadlock.** The semaphore stays taken ([gh-90155](https://github.com/python/cpython/issues/90155)) |
| 3.13 | passes | passes |

The fix for the first bug introduced the second one.

## Write a scenario

* A scenario is an async function of one argument, the *world*. Create locks, queues and tasks inside it. It runs many times, so it must not depend on anything left over from an earlier run.
* `setup` returns a fresh world. Store what the properties need as attributes. The default is an empty `aio.World()`.
* Replace external operations with `await aio.io("name", result=value)`. Use `await aio.choose("ok", "lost")` when the outcome varies. Pass them in where your code takes a client or a connection.
* Tasks, task groups, `gather`, `shield`, locks, semaphores, conditions, events, queues, `sleep`, timeouts and cancellation run unmodified. A function given to `asyncio.to_thread` runs atomically at completion with the running loop cleared. It stays on the same OS thread. Cancellation before completion suppresses the simulated work, so only use side-effect-free functions that do not depend on thread identity or thread-local state.
* Real sockets, subprocesses and the `random` module are rejected.

| Call | Use |
|---|---|
| `aio.verify(scenario, *properties)` | In a test. Raises `aio.Failure` unless everything is established. |
| `aio.check(scenario, *properties)` | Returns a report. Print it or read `report["name"].verdict`. |
| `aio.replay(scenario, token)` | Run one reported execution under a debugger. |
| `aio.Program(scenario, *properties)` | Keep the graph. Use `model()` for a `stateright.Model` and `audit()` for a self-test. |

The checker detects deadlocks and exceptions that end the scenario. It also flags a completed child task with an unretrieved exception when the main coroutine returns normally. It stops at main completion. Use a TaskGroup to ensure that pending children finish. Exceptions in detached tasks after that point, or inside a nonterminating parent, need explicit supervision. Properties come from the [usual vocabulary](guide.md), with predicates over the world.

| Question | Property |
|---|---|
| Is something always true? | `sr.invariant(name, p)` |
| Can it happen at all? | `sr.reachable(name, p)` |
| Is recovery always still possible? | `sr.always_reachable(name, p)` |
| Does it happen eventually, or again and again? | `sr.ltl(name, p.eventually())`, `sr.ltl(name, p.eventually().always())` |
| Is every request answered? | `sr.ltl(name, request.leads_to(answer))` |
| Any other LTL or CTL* formula | The same calls. These need a [checker executable](install.md) and use it automatically. |

## What is assumed

**Order.** Callbacks run in asyncio's own first-in, first-out order. The only choices are when each pending event completes and with which outcome. Completions are picked up between iterations of the loop, as in CPython.

**Progress.** Fair outcomes apply only on edges that explicitly request them. Two live tasks with identical display names have separate obligations. Task slots can be reused after termination. Repeated cancellations and retries with the same label can enable a fairness class infinitely often. Check that strong fairness for such a class is appropriate.

 Each pending event completes eventually, unless it is cancelled. This is assumed separately for each task and label. `aio.choose` makes no promise about outcomes. Use `fair=["ok"]` to say that repeating it forever cannot always avoid that outcome. These assumptions apply to LTL formulas. CTL* formulas have none.

**Time.** The loop's clock stands still and a timer may fire at any moment, whatever its duration. A one-second timeout can beat a one-millisecond sleep, as on a stalled machine. A failure that relies on such an order may be too pessimistic for you. Read the steps marked `timer`.

## Choosing an exploration mode

**Default tree search** uses native asyncio tasks and futures. It visits each distinct schedule prefix without using fingerprints. This avoids hidden-state collisions and permits objects that cannot be serialized. Use it for finite scenarios. The number of prefixes can grow exponentially. Endless runs reach a limit and give **Inconclusive**.

**Optional graph search** with `merge=True` uses Python task and future implementations and a fingerprint of the suspended program to close cycles. The report marks this mode with `report.merged`. Every conclusion in this mode assumes equal fingerprints give equal observations and future behavior. This is an unproved modeling assumption. Prefer tree search when possible. Pass the same `merge` setting to replay.

* Graph search tracks queue accounting by default. Set `ignore_queue_counts=True` only if accounting is irrelevant, including to subclasses, diagnostics and properties. Never use it with `join` or `task_done`.
* `abstract={Metrics: lambda m: None}` similarly assumes the discarded data cannot influence behavior. Both options require graph search.
* Many opaque types raise `aio.Unsupported`. Fingerprinting cannot recognize every hidden dependency. Avoid reflective code, identity tests, custom descriptors, weak-reference lifetimes, traceback inspection, dynamically generated code, mutable module state, and exact task or future type checks in graph search. Iteration order may depend on the process hash seed.
* Both modes require deterministic replay, fresh setup, pure predicates and controlled external operations. Never use wall clocks, nondeterministic inputs or thread-local state. The checker temporarily changes process-wide warning and random state. Run explorations in isolated processes.
* Search stops at `max_states` (50,000 by default) or `max_seconds`. Limits are checked between steps and cannot interrupt a synchronous infinite loop. A limit cannot establish a universal property. A witnessed failure may still be reported. `verify` rejects inconclusive results.

## Evidence and limits

The [tests](../python/test_aio.py) run on CPython 3.11, 3.12 and 3.13.

* 300 random programs with random completion orders produced the same sequence of events on CPython's own `BaseEventLoop`.
* Random walks of live programs matched the merged graph at every step. An exhaustive search without merging gave the same behavior on small programs.
* The built-in liveness search agreed with Stateright-TL on 3,600 queries over random graphs, and with both engines on random programs.

This is testing, not a proof of the tool. A **Verified** result covers the scenario you wrote, with its number of tasks and its stand-ins for I/O. It says nothing about other scenarios, uvloop, or code that runs in threads between awaits. The number of states grows quickly with the number of independent tasks. See the [differential benchmark](../benchmarks/asyncio_cases.py) for the fixed workload split and oracle.

## Reproducing the 80/20 evaluation

Run these commands in the checkout, once with each supported Python version.

```sh
export PYTHONPATH="$PWD/python"
for split in dev test; do
    python3 benchmarks/asyncio_cases.py "$split"
    python3 benchmarks/asyncio_cases.py "$split" --merge
done
```

The development split has 20 families. The evaluation split reserves Condition, timeout, LIFO queue, Barrier and to_thread. Each family has four workloads covering a single input, two inputs, a guard and a deliberate exception. The oracle runs asyncio.run on every binary input combination and compares the reachable outputs, range invariant, crash and deadlock verdicts and eventual output. Unsupported cases, incomplete runs and mismatches count as misses.

On CPython 3.11.18, 3.12.16 and 3.13.5 the initial run matched 80/80 development and 20/20 evaluation workloads in each mode, with zero false Verified results. These are synthetic workloads using real library primitives. The oracle enumerates input choices, not every CPython schedule. The four variants share code. This is a regression baseline, not a statistical bound on correctness or coverage of arbitrary applications. Use new unseen families for future generalization measurements.
