# Python 3.10+

**To check existing `asyncio` code without writing a model, see [stateright.aio](../docs/asyncio.md).** It needs CPython 3.11 to 3.13 and no checker executable. The rest of this page covers explicit models.

Install one [checker](../README.md#start-with-one-library). From the repository root, use a virtual environment.

```sh
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install ./python
python3 python/channel.py stateright-tl Terminal 4
python3 python/channel.py stateright Tlc 4
```

The package has no runtime dependencies. Import it as `stateright`. The [channel harness](channel.py) demonstrates all operators and the two fairness strengths. The [short example](../README.md#start-with-one-library) prints a loss cycle.

```python
from dataclasses import dataclass
import stateright as sr

@dataclass(frozen=True)
class Replica:
    up: bool
    committed: bool

def successors(s):
    if not s.up:
        yield "restart", Replica(True, s.committed)
    else:
        yield "crash", Replica(False, s.committed)
        if not s.committed:
            yield "commit", Replica(True, True)

m = sr.Model([Replica(True, False)], successors)
committed = sr.atom("committed", lambda s: s.committed)
commit = sr.step("write", lambda s, a, t: a == "commit")
restart = sr.step("boot", lambda s, a, t: a == "restart")
report = m.check(
    sr.reachable("write can persist", lambda s: s.committed and not s.up),
    sr.ltl("durability", committed.implies(committed.next()).always()),
    sr.ltl("progress", committed.eventually(), sr.strong(commit), sr.weak(restart)),
    backend="stateright-tl", limits={"states": 4}, timeout=10,
)
for r in report.results:
    print(r.name, r.verdict, r.reason)
    if r.trace is not None:
        m.replay(r.trace, report.mode)
```

The expected results are Witness, Verified and Verified. Changing restart to discard the commit makes durability fail.

- `Model(initial, next, key=...)` accepts an iterable of initial states and a callback yielding ordered `(action, target)` pairs. Use exact hashable keys. Dictionaries and lists need a canonical key. A frozen dataclass with immutable fields is a good default.
- Direct queries are `invariant`, `reachable` and `always_reachable`. Supply predicates returning a Python bool. Formulas use `atom`, `step`, `~`, `&`, `|`, `implies`, `next`, `always`, `eventually`, `until`, `weak_until`, `release` and `leads_to`. Parenthesize Boolean operations. Python's short-circuit operators cannot construct formulas.
- `check(*properties, backend=..., mode=..., limits=..., engine=..., timeout=...)` uses seconds for the optional process timeout. A custom executable must match the selected backend. The [common limits](../PROTOCOL.md#wire-contract) are dictionary keys. A missing `complete` value means the graph could not be closed.
- `Trace` and `Hop` are frozen dataclasses. Replay raises on an invalid path. A failing callback aborts the check. Protocol and process failures raise exceptions. Run `python3 -m unittest discover -s python` with both executables on PATH.

## Compare the engines

The library defaults to Stateright-TL. Set `backend="both"` to compare TL and original Stateright. Install all three executables for this mode. See the [capability table](../README.md#select-a-backend), the [eight example protocols](../docs/) and [recording and replay](../docs/replay.md).

## Interchangeable replicas

`Symmetry` canonicalizes initial states and targets before either checker sees
them. Four independent one-way writes have sixteen labelled configurations
and just five distinct counts of completed writes.

```python
import stateright as sr
from stateright.symmetry import Symmetry

def writes(s):
    for i, bit in enumerate(s):
        if not bit:
            yield f"write {i}", s[:i] + (True,) + s[i + 1:]

model = sr.Model([(False,) * 4], writes)
quotient = Symmetry(model, lambda s: tuple(sorted(s)))
result = quotient.check(sr.reachable("all written", all))
assert result.complete.states == 5
quotient.replay(result.results[0].trace)
```

The default audit examines the concrete model before each check. It requires
each reachable state to match its representative on all query atoms and on
the set of successor classes paired with step observations, including fairness
classes. Sorting while ignoring references to specific clients, pending messages
or named-replica predicates can violate this condition. Canonicalization must
be deterministic and idempotent. Trace slots refer to the quotient, where
replica identities can change meaning between steps.

The audit has its own `audit_states=10_000` and `audit_edges=100_000` budgets
and runs before the engine's process timeout. A mismatch or exhausted audit
budget raises `ValueError`. Use `assume_equivariant=True` to skip full
enumeration **only** after establishing these conditions independently for
the instance and properties being checked.

For [fault campaigns](../docs/faults.md), `canonical_world(world, (1, 2, 3))`
from `stateright.symmetry` enumerates permutations of the selected peers
(up to six), keeping other IDs fixed. It renames queued endpoints, cuts,
ownership, migration and lease references together. The helper treats
payloads and application state as opaque. Use it only if those fields have
no references to the permuted peers and all stage choices respect the
symmetry. See [test_symmetry.py](test_symmetry.py) for an audited campaign.

## Branching paths with CTL*

`exists()` and `forall()` quantify a path formula from the current state.
The result is a state formula and can occur inside another path formula.
Here the service can always recover, but the scheduler can also wait forever.

```python
import stateright as sr

def successors(done):
    if not done:
        yield "wait", False
        yield "recover", True

model = sr.Model([False], successors)
done = sr.atom("done", bool)
report = model.check(
    sr.ctlstar("AG EF done", done.eventually().exists().always().forall()),
    sr.ctlstar("AF done", done.eventually().forall()),
    sr.ctlstar("E GF done", done.eventually().always().exists()),
)
assert [r.verdict for r in report.results] == ["Verified", "Violated", "Verified"]
```

`ctlstar` checks the state formula at every initial state. A violation identifies
a failing initial state. A single path generally cannot explain all branching
choices. Use `always_reachable` for a shortest path to an unrecoverable state.
CTL* formulas use state atoms. The upstream and comparison backends
report unsupported CTL* queries as Inconclusive.

Add `sr.weak(step)` or `sr.strong(step)` to restrict **every** path quantifier to
fair paths. The scheduler above can then no longer wait forever.

```python
recover = sr.step("recover", lambda s, action, t: action == "recover")
fair = model.check(sr.ctlstar("AF done", done.eventually().forall(), sr.weak(recover)))
assert fair.results[0].verdict == "Verified"
```

This makes it possible to ask whether the system can always reach a point after
which progress is inevitable, written `AG EF A GF p`. A violated universal claim
may include a fair path with a repeating cycle. Fairness on CTL* needs a client and engine
 from this source revision. v0.5.0 rejects it.
