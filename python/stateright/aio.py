"""Check every I/O timing of real asyncio code, including code that never ends.

See docs/asyncio.md. The scenario runs on a deterministic event loop that
follows asyncio's own first-in, first-out order. The only choices are when
each pending I/O or timer completes and with which outcome. By default each
prefix is distinct. Optional state merging assumes snapshot equivalence.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import linecache
import os
import random
import sys
import time
import types
import warnings
from asyncio import futures as _futures, tasks as _tasks
from collections import deque
from dataclasses import dataclass

if sys.implementation.name != "cpython" or not (3, 11) <= sys.version_info < (3, 14):
    # The fingerprint depends on how CPython exposes suspended frames.
    raise ImportError("stateright.aio is tested on CPython 3.11 to 3.13 only")

from . import CheckerError, Formula, Model, Property, _plan, atom, step, strong
from ._fair import Search
from ._state import Fingerprint, Unsupported, _library

__all__ = [
    "Failure",
    "NonDeterministic",
    "Program",
    "Result",
    "Report",
    "Unsupported",
    "World",
    "check",
    "choose",
    "io",
    "replay",
    "verify",
]


class World(types.SimpleNamespace):
    """Plain attributes shared by the scenario and the properties."""


class NonDeterministic(RuntimeError):
    """The same choices led to different states."""


class Failure(AssertionError):
    """A property failed. The message holds the replayed execution."""

    def __init__(self, report):
        super().__init__(str(report))
        self.report = report


class _Completion(asyncio.Handle):
    """A pending external event. Its callback runs when it completes."""

    def __init__(self, callback, args, loop, context, label, outcome, classes, group):
        super().__init__(callback, args, loop, context)
        self.label = label
        self.outcome = outcome
        self.classes = classes
        self.group = group


class _Timer(asyncio.TimerHandle):
    def __init__(self, when, callback, args, loop, context, label):
        super().__init__(when, callback, args, loop, context)
        self.label = label
        self.outcome = ""
        self.classes = (label,)
        self.group = self


class _Task(_tasks._PyTask):
    """A task with readable state and a hash that repeats in every run.

    Iterating a set of tasks, as TaskGroup does, depends on the hash. Take the
    least number that no live task has, so that it is bounded.
    """

    # Pass isinstance checks against the C implementation.
    __class__ = property(lambda self: asyncio.Task)

    def __init__(self, coro, *, loop, name, serial, **kwargs):
        self._serial = serial
        super().__init__(coro, loop=loop, name=name, **kwargs)
        self._log_destroy_pending = False

    def __hash__(self):
        return self._serial

    def __eq__(self, other):
        return self is other

    def __del__(self):
        pass


class _Future(_futures._PyFuture):
    __class__ = property(lambda self: asyncio.Future)

    def __del__(self):
        pass


def _settle(future, value):
    if not future.done():
        future.set_result(value)


class _Loop(asyncio.AbstractEventLoop):
    def __init__(self, merge=False):
        self.merge = merge
        self.ready = deque()
        self.batch = 0
        self.pending = []
        self.live = []
        self.unobserved = []

    def get_debug(self):
        return False

    def is_running(self):
        return True

    def is_closed(self):
        return False

    def time(self):
        return 0.0

    def call_soon(self, callback, *args, context=None):
        handle = asyncio.Handle(callback, args, self, context)
        self.ready.append(handle)
        return handle

    call_soon_threadsafe = call_soon

    def call_later(self, delay, callback, *args, context=None):
        return self.call_at(self.time() + delay, callback, *args, context=context)

    def call_at(self, when, callback, *args, context=None):
        # Number simultaneous timers of a task. An outer timeout must not count
        # as completed because a sleep inside it does.
        base = label = f"timer {self.owner()}"
        used = {c.label for c in self._live_pending()}
        k = 1
        while label in used:
            k += 1
            label = f"{base} ({k})"
        timer = _Timer(when, callback, args, self, context, label)
        timer.classes = (self.obligation(label),)
        self.wait(timer)
        return timer

    def _timer_handle_cancelled(self, handle):
        pass

    def owner(self):
        task = asyncio.current_task(self)
        return task.get_name() if task else "loop"

    def obligation(self, label):
        task = asyncio.current_task(self)
        return repr((getattr(task, "_serial", None), label))

    def wait(self, *completions):
        self.pending.extend(completions)
        # A canonical order lets states merge when labels are distinct.
        self.pending.sort(key=lambda c: c.label)

    def create_future(self):
        return _Future(loop=self) if self.merge else asyncio.Future(loop=self)

    def create_task(self, coro, *, name=None, **kwargs):
        if kwargs.pop("eager_start", False):
            raise Unsupported("eager tasks are not simulated")
        if name is None:
            # Reuse numbers, or an endless server would never revisit a state.
            base = getattr(coro, "__qualname__", type(coro).__name__)
            base = base.rpartition("<locals>.")[2]
            used = {t.get_name() for t in self.live}
            k = 1
            while f"{base}#{k}" in used:
                k += 1
            name = f"{base}#{k}"
        used = {t._serial for t in self.live}
        serial = next(k for k in range(1, len(used) + 2) if k not in used)
        if self.merge:
            task = _Task(coro, loop=self, name=str(name), serial=serial, **kwargs)
        else:
            task = asyncio.Task(coro, loop=self, name=str(name), **kwargs)
            task._serial = serial
            task._log_destroy_pending = False
        self.live.append(task)
        return task

    def external(self, label, choices):
        future = self.create_future()
        group = object()
        context = contextvars.Context()
        self.wait(
            *(
                _Completion(
                    _settle, (future, value), self, context, label, name, classes, group
                )
                for name, value, classes in choices
            )
        )
        return future

    def run_in_executor(self, executor, func, *args):
        """Run the function atomically at whatever moment it completes."""
        future = self.create_future()

        def work():
            if future.cancelled():
                return
            try:
                with _running(None):
                    result = func(*args)
            except (KeyboardInterrupt, SystemExit):
                raise
            except BaseException as error:
                future.set_exception(error)
            else:
                future.set_result(result)

        label = f"thread {self.owner()}"
        context = contextvars.Context()
        self.wait(
            _Completion(
                work, (), self, context, label, "", (self.obligation(label),), object()
            )
        )
        return future

    def call_exception_handler(self, context):
        if "never retrieved" in context.get("message", ""):
            return  # Reported from a finalizer, at an arbitrary moment.
        error = context.get("exception")
        raise error if error is not None else RuntimeError(context.get("message"))

    def _live_pending(self):
        def cancelled(c):
            if c._cancelled:
                return True
            return c._callback is _settle and c._args[0].done()

        self.pending = [c for c in self.pending if not cancelled(c)]
        return self.pending


def _loop():
    loop = asyncio.get_running_loop()
    if not isinstance(loop, _Loop):
        raise RuntimeError("use this inside a scenario run by stateright.aio")
    return loop


def _label(loop, label):
    # Include the task, or one task's completions would excuse another's.
    return f"io {loop.owner()}" + (f": {label}" if label is not None else "")


async def io(label=None, result=None):
    """Stand in for an external operation that finishes at any later moment.

    It eventually finishes, unless it is cancelled first. This is assumed for
    each task and label separately. Both appear in traces.
    """
    loop = _loop()
    label = _label(loop, label)
    return await loop.external(label, [("", result, (loop.obligation(label),))])


async def choose(*outcomes, label=None, fair=()):
    """Stand in for an external operation with several possible outcomes.

    It eventually finishes. Outcomes listed in ``fair`` also cannot be avoided
    forever if the operation is repeated forever. For example,
    ``await choose("ok", "lost", fair=["ok"])`` is a lossy but usable link.
    """
    if not outcomes or any(f not in outcomes for f in fair):
        raise ValueError("fair must be a subset of one or more outcomes")
    loop = _loop()
    label = _label(loop, label)
    choices = []
    for value in outcomes:
        name = repr(value)
        base = loop.obligation(label)
        classes = (base, repr((base, name))) if value in fair else (base,)
        choices.append((name, value, classes))
    return await loop.external(label, choices)


class _Run:
    """One live execution."""

    def __init__(self, program):
        self.program = program
        self.loop = _Loop(getattr(program, "merge", False))
        self.world = program.setup()
        self.error = None
        self.context = contextvars.Context()
        self.main = None
        self.last = None
        self.context.run(self._start)

    def _start(self):
        coro = self.program.scenario(self.world)
        with _running(self.loop):
            self.main = self.loop.create_task(coro, name="scenario")

    def choices(self):
        """Labels and fairness classes of the possible next steps."""
        loop = self.loop
        if self.error is not None or self.main.done():
            return []
        while loop.batch and loop.ready[0]._cancelled:
            loop.ready.popleft()
            loop.batch -= 1
        if loop.batch:
            return [("run", ())]
        while loop.ready and loop.ready[0]._cancelled:
            loop.ready.popleft()
        row = [
            (f"{c.label} = {c.outcome}" if c.outcome else c.label, c.classes)
            for c in loop._live_pending()
        ]
        if loop.ready:
            row.append(("run", ()))
        return row

    def step(self, k):
        """Take choice k of the row last returned by choices()."""
        loop = self.loop
        if not loop.batch and k < len(loop.pending):
            chosen = loop.pending[k]
            loop.pending = [c for c in loop.pending if c.group is not chosen.group]
            loop.ready.append(chosen)
            self.last = chosen
            return
        if not loop.batch:
            loop.batch = len(loop.ready)
        handle = loop.ready.popleft()
        loop.batch -= 1
        self.last = handle
        before = random.getstate()
        with _running(loop):
            try:
                handle._context.run(handle._callback, *handle._args)
            except (KeyboardInterrupt, SystemExit):
                raise
            except NotImplementedError as error:
                raise Unsupported(
                    "the scenario used an event loop operation that is not simulated"
                ) from error
            except BaseException as error:
                self.error = error
        if random.getstate() != before:
            raise Unsupported("use aio.choose instead of the random module")
        loop.unobserved.extend(
            t for t in loop.live if t is not self.main and t.done() and t._log_traceback
        )
        loop.unobserved = [t for t in loop.unobserved if t._log_traceback]
        loop.live = [t for t in loop.live if not t.done()]
        if self.main.done() and self.error is None:
            if self.main.cancelled():
                self.error = asyncio.CancelledError("the scenario was cancelled")
            else:
                self.error = self.main.exception()
                if self.error is None and loop.unobserved:
                    self.error = loop.unobserved[0].exception()
                if isinstance(self.error, Unsupported):
                    raise self.error
                if isinstance(self.error, NotImplementedError) and _from_loop(
                    self.error
                ):
                    raise Unsupported(
                        "the scenario used an event loop operation that is not simulated"
                    ) from self.error

    def close(self):
        """Destroy suspended coroutines now, not at some later collection.

        Their finally blocks run against this execution's own objects.
        """
        with _running(self.loop):
            for failed in self.loop.unobserved:
                failed.exception()
            for task in self.loop.live:
                try:
                    task.get_coro().close()
                except KeyboardInterrupt:
                    raise
                except BaseException:
                    pass  # Even GeneratorExit can return inside a group.

    def _fingerprint(self):
        p = self.program
        return Fingerprint(self.loop, p.abstract, p.queue_counts)

    def key(self):
        loop = self.loop
        loop._live_pending()
        if self.error is not None or self.main.done():
            # Nothing runs any more. Only the properties can tell these apart.
            phase = "failed" if self.error is not None else "finished"
            detail = f"{type(self.error).__qualname__}: {self.error}"
            return self._fingerprint().digest(phase, detail, self.world)
        fp = self._fingerprint()
        fp.use(self.program.scenario)
        return fp.digest(
            self.world,
            self.main,
            loop.batch,
            list(loop.ready),
            [(c, c.label, c.outcome) for c in loop.pending],
            list(loop.live),
            list(loop.unobserved),
        )


@contextlib.contextmanager
def _quiet():
    """Abandoning a run destroys suspended coroutines. Ignore the complaints."""
    hook, state = sys.unraisablehook, random.getstate()
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", r"coroutine .* was never awaited")
        sys.unraisablehook = lambda _: None
        try:
            yield
        finally:
            sys.unraisablehook = hook
            random.setstate(state)


def _from_loop(error):
    tb = error.__traceback__
    while tb and tb.tb_next:
        tb = tb.tb_next
    return bool(tb) and tb.tb_frame.f_code.co_filename == asyncio.events.__file__


class _running:
    def __init__(self, loop):
        self.loop = loop

    def __enter__(self):
        self.outer = asyncio._get_running_loop()
        asyncio._set_running_loop(self.loop)

    def __exit__(self, *_):
        asyncio._set_running_loop(self.outer)


@dataclass(frozen=True)
class Edge:
    action: str | tuple[int, int]
    classes: tuple[str, ...]
    to: int


@dataclass(frozen=True)
class Result:
    name: str
    verdict: str
    reason: str = ""
    #: Choices from the start, and the choices repeated forever
    prefix: tuple[int, ...] | None = None
    cycle: tuple[int, ...] = ()
    text: str = ""

    @property
    def token(self):
        """Text form of the execution, for replay()."""
        if self.prefix is None:
            return None
        parts = [_pack(self.prefix)] + ([_pack(self.cycle)] if self.cycle else [])
        return "/".join(parts)


@dataclass(frozen=True)
class Report:
    states: int
    edges: int
    complete: bool
    backend: str
    results: tuple[Result, ...]
    merged: bool = False

    @property
    def ok(self):
        return all(r.verdict in ("Verified", "Witness") for r in self.results)

    def __getitem__(self, name):
        return next(r for r in self.results if r.name == name)

    def __str__(self):
        scope = "every" if self.complete else "INCOMPLETE,"
        lines = [
            f"{scope} reachable state explored: {self.states} states, {self.edges} steps"
        ]
        if not self.complete:
            lines = [
                f"exploration incomplete: {self.states} states, {self.edges} steps"
            ]
        if self.merged:
            lines.append(
                "Conditional on the supplied state abstraction and fingerprint equivalence."
            )
        for r in self.results:
            reason = f" ({r.reason})" if r.reason else ""
            lines.append(f"  {r.verdict:<12} {r.name}{reason}")
        for r in self.results:
            if r.text and r.verdict == "Violated":
                lines += ["", f"{r.name} fails:", r.text, f"  replay token: {r.token}"]
        return "\n".join(lines)


def _pack(choices):
    # Most rows have one choice. Write runs of zeros as a count.
    out, zeros = [], 0
    for k in choices:
        if k == 0:
            zeros += 1
            continue
        out += ([f"z{zeros}"] if zeros else []) + [str(k)]
        zeros = 0
    return ".".join(out + ([f"z{zeros}"] if zeros else []))


def _unpack(text):
    out = []
    for part in filter(None, text.split(".")):
        if part.startswith("z") and part[1:].isdigit():
            n = int(part[1:])
            if n < 1:
                raise ValueError("invalid replay run length")
            out.extend([0] * n)
        elif part == "-1" or part.isdigit():
            out.append(int(part))
        else:
            raise ValueError("invalid replay choice")
    return out


DEADLOCK = "no deadlock"
CRASH = "no unhandled exception"


class Program:
    """The finite graph of every execution of a scenario.

    ``scenario`` is an async function of one argument, the fresh object
    returned by ``setup``. Create all other mutable state inside it. It runs
    many times.
    """

    def __init__(
        self,
        scenario,
        *properties: Property,
        setup=World,
        abstract=None,
        merge=False,
        ignore_queue_counts=False,
        max_states=50_000,
        max_seconds=None,
    ):
        self.scenario = scenario
        self.setup = setup
        self.abstract = dict(abstract or {})
        self.properties = properties
        for p in properties:
            if not isinstance(p, Property):
                raise TypeError("properties come from the stateright module")
        if {p.name for p in properties} & {DEADLOCK, CRASH}:
            raise ValueError("reserved property name")
        self.atoms = []
        self.moves = []
        if properties:
            for f in _plan(properties)[1]:
                if f.op == "state":
                    self.atoms.append(f)
                elif f.op == "step":
                    self.moves.append(f)
        self.merge = merge
        self.queue_counts = not ignore_queue_counts
        if not merge and (abstract or ignore_queue_counts):
            raise ValueError("abstractions require merge=True")
        with _quiet():
            self._explore(max_states, max_seconds)

    def _explore(self, max_states, max_seconds):
        self.truth = {f: [] for f in self.atoms}
        self.rows: list[list[Edge] | None] = []
        self.parent: list[tuple[int, int] | None] = []
        self.deadlocks, self.crashes = [], []
        self.keys = {}
        self.complete = False
        stop = time.monotonic() + max_seconds if max_seconds is not None else None
        backlog = deque()
        run = _Run(self)
        try:
            here = self._visit(run, None)
            while True:
                row = run.choices() if self.rows[here] is None else None
                if row:
                    self.rows[here] = [Edge(a, c, -1) for a, c in row]
                    backlog.extend((here, k) for k in range(1, len(row)))
                    source, k = here, 0
                else:
                    if row is not None:
                        self.rows[here] = []
                        if run.error is not None:
                            self.crashes.append(here)
                        elif not run.main.done():
                            self.deadlocks.append(here)
                    if not backlog:
                        self.complete = True
                        return
                    source, k = backlog.popleft()
                    run.close()
                    run = self._rerun(source)
                if len(self.rows) >= max_states or (stop and time.monotonic() > stop):
                    self._truncate()
                    return
                run.step(k)
                here = self._visit(run, (source, k))
                edge = self.rows[source][k]
                self.rows[source][k] = Edge(edge.action, edge.classes, here)

        finally:
            run.close()

    def _truncate(self):
        # Keep only fully expanded rows. Fairness needs all enabled steps.
        for i, row in enumerate(self.rows):
            if row is not None and any(e.to < 0 for e in row):
                self.rows[i] = None

    def _visit(self, run, parent):
        # In tree mode every prefix gets its own node, even when snapshots match.
        key = run.key() if self.merge else len(self.rows)
        i = self.keys.get(key)
        if i is None:
            i = self.keys[key] = len(self.rows)
            self.rows.append(None)
            self.parent.append(parent)
            for f in self.atoms:
                value = f.predicate(run.world)
                if type(value) is not bool:
                    raise TypeError(f"{f.name} must return bool")
                self.truth[f].append(value)
        return i

    def path(self, i):
        """Choices leading to a state."""
        out = []
        while self.parent[i] is not None:
            i, k = self.parent[i]
            out.append(k)
        return out[::-1]

    def _rerun(self, i):
        run = _Run(self)
        try:
            for k in self.path(i):
                if k >= len(run.choices()):
                    raise NonDeterministic(_ADVICE)
                run.step(k)
            if self.merge and self.keys.get(run.key()) != i:
                raise NonDeterministic(_ADVICE)
            if run.choices() != [(e.action, e.classes) for e in self.rows[i]]:
                raise NonDeterministic(_ADVICE)
            if any(f.predicate(run.world) != self.truth[f][i] for f in self.atoms):
                raise NonDeterministic(_ADVICE)
            return run

        except BaseException:
            run.close()
            raise

    # Checking
    def _translate(self, f):
        """The same formula over state numbers and action names."""
        if f.op == "state":
            truth = self.truth[f]
            return atom(f.name, lambda i: truth[i])
        if f.op == "step":
            return step(
                f.name,
                lambda i, a, j: f.predicate(None, self.rows[i][int(a)].action, None),
            )
        return Formula(f.op, tuple(map(self._translate, f.args)), f.name)

    def _fairness(self):
        """Every pending event completes, and fair outcomes keep occurring."""
        members = {}
        for i, row in enumerate(self.rows):
            for k, e in enumerate(row or ()):
                for c in e.classes:
                    members.setdefault(c, set()).add((i, k))
        return {c: frozenset(a) for c, a in sorted(members.items())}

    def model(self):
        """The graph as a stateright.Model with integer states."""
        if not self.complete:
            raise RuntimeError("the graph is incomplete")
        return Model([0], lambda i: [(e.action, e.to) for e in self.rows[i]])

    def check(self, backend="auto", **options) -> Report:
        results = []
        for name, bad in ((CRASH, self.crashes), (DEADLOCK, self.deadlocks)):
            if bad:
                at = min(bad, key=lambda i: len(self.path(i)))
                results.append(self._violated(name, self.path(at), []))
            else:
                results.append(self._passed(name, "Verified"))
        indexed = [
            (
                None
                if row is None
                else [Edge((i, k), e.classes, e.to) for k, e in enumerate(row)]
            )
            for i, row in enumerate(self.rows)
        ]
        search = Search(indexed, self.truth, self._fairness())
        native = [p for p in self.properties if search.supports(p)]
        if backend == "builtin" and len(native) < len(self.properties):
            p = next(p for p in self.properties if p not in native)
            raise ValueError(f"{p.name}: this formula needs backend='stateright-tl'")
        used = "builtin"
        answers = {}
        if self.properties and (
            backend not in ("auto", "builtin") or len(native) < len(self.properties)
        ):
            used = "stateright-tl" if backend == "auto" else backend
            answers = self._engine(used, options)
        for p in self.properties:
            if answers:
                results.append(answers[p.name])
                continue
            found = search.run(p)
            good, bad = (
                ("Witness", "Unreachable")
                if p.kind == "reach"
                else ("Verified", "Violated")
            )
            if p.kind == "reach":
                if found is None:
                    results.append(self._passed(p.name, bad))
                else:
                    text = self.show(*found)
                    results.append(Result(p.name, good, "", *map(tuple, found), text))
            elif found is None:
                results.append(self._passed(p.name, good))
            else:
                results.append(self._violated(p.name, *found, p=p))
        edges = sum(len(r) for r in self.rows if r)
        return Report(
            len(self.rows), edges, self.complete, used, tuple(results), self.merge
        )

    def _passed(self, name, verdict):
        if self.complete:
            return Result(name, verdict)
        return Result(name, "Inconclusive", "state or time limit reached")

    def _violated(self, name, prefix, cycle, p=None):
        text = self.show(prefix, cycle)
        return Result(name, "Violated", "", tuple(prefix), tuple(cycle), text)

    def _engine(self, backend, options):
        if not self.complete:
            reason = "state or time limit reached"
            return {
                p.name: Result(p.name, "Inconclusive", reason) for p in self.properties
            }
        fair = tuple(
            strong(step(c, lambda i, a, j, actions=actions: (i, int(a)) in actions))
            for c, actions in self._fairness().items()
        )
        translated = []
        for p in self.properties:
            extra = fair if p.kind == "ltl" else ()
            given = tuple(type(f)(self._translate(f.taken), f.strong) for f in p.fair)
            translated.append(
                Property(p.kind, p.name, self._translate(p.formula), extra + given)
            )
        try:
            indexed = Model(
                [0], lambda i: [(str(k), e.to) for k, e in enumerate(self.rows[i])]
            )
            report = indexed.check(*translated, backend=backend, **options)
        except CheckerError as error:
            if isinstance(error.__cause__, FileNotFoundError):
                raise CheckerError(
                    f"these properties need the {backend} engine on PATH. "
                    "See docs/install.md."
                ) from error
            raise
        out = {}
        for r in report.results:
            if r.trace is None:
                out[r.name] = Result(r.name, r.verdict, r.reason)
                continue
            hops = [[h.slot for h in part] for part in (r.trace.prefix, r.trace.cycle)]
            text = self.show(*hops)
            out[r.name] = Result(r.name, r.verdict, r.reason, *map(tuple, hops), text)
        return out

    def audit(self, walks=100, length=200, seed=0):
        """Compare random live executions with the graph at every step.

        Different histories can lead to one state of the graph. This checks
        that they then really offer the same choices, observations and
        successors. It is a test of the reduction, not a proof.
        """
        with _quiet():
            return self._audit(random.Random(seed), walks, length)

    def _audit(self, rng, walks, length):
        steps = 0
        for _ in range(walks):
            run, here = _Run(self), 0
            for _ in range(length):
                if self.merge and self.keys.get(run.key()) != here:
                    raise NonDeterministic(_ADVICE)
                if [f.predicate(run.world) for f in self.atoms] != [
                    self.truth[f][here] for f in self.atoms
                ]:
                    raise AssertionError("merged states differ in an observation")
                edges = self.rows[here]
                if edges is None:
                    break
                row = run.choices()
                if row != [(e.action, e.classes) for e in edges]:
                    raise AssertionError("merged states differ in their choices")
                if not row:
                    break
                k = rng.randrange(len(row))
                run.step(k)
                here, steps = edges[k].to, steps + 1
            run.close()
        return steps

    # Diagnostics
    def show(self, prefix, cycle=()):
        """Run the program again along an execution and describe each step."""
        with _quiet():
            run = _Run(self)
            try:
                return self._show(run, prefix, cycle)
            finally:
                run.close()

    def _show(self, run, prefix, cycle):
        lines, seen = [], _attributes(run.world)
        for part in (prefix, cycle):
            entry = run.key() if self.merge else None
            if part is cycle and cycle:
                lines.append("  -- then this repeats forever --")
            for k in part:
                if k < 0:
                    lines.append("  the scenario has finished")
                    continue
                row = run.choices()
                if k >= len(row):
                    raise NonDeterministic(_ADVICE)
                action = row[k][0]
                run.step(k)
                now = _attributes(run.world)
                lines.append("  " + _describe(run, action, seen, now))
                seen = now
            if self.merge and part is cycle and cycle and run.key() != entry:
                raise NonDeterministic(_ADVICE)
        if not cycle:
            row = run.choices()
            if run.error is not None:
                lines.append(f"  raised {type(run.error).__name__}: {run.error}")
                lines += _where(run.error)
            elif not row and not run.main.done():
                lines.append("  nothing can run and nothing is pending:")
                lines += [
                    f"    {t.get_name()} waits at {_place(t)}" for t in run.loop.live
                ]
        return "\n".join(lines)


_ADVICE = (
    "replaying the same choices gave a different state. Create all mutable "
    "state inside the scenario or setup, and do not read clocks, random "
    "numbers, or object ids"
)


def _attributes(world):
    try:
        items = vars(world).items()
    except TypeError:
        return {}
    simple = (int, float, str, bool, type(None), tuple, list, dict, set, deque)
    return {k: repr(v)[:60] for k, v in items if isinstance(v, simple)}


def _describe(run, action, before, after):
    handle = run.last
    changes = [f"{k}={v}" for k, v in after.items() if before.get(k) != v]
    note = f"   [{', '.join(changes)}]" if changes else ""
    if action != "run":
        return f"* {action} completes{note}"
    task = getattr(handle._callback, "__self__", None)
    if isinstance(task, asyncio.Task):
        if not task.done():
            return f"  {task.get_name()} runs to {_place(task)}{note}"
        if task.cancelled():
            return f"  {task.get_name()} is cancelled{note}"
        if task._exception is not None:
            error = type(task._exception).__name__
            return f"  {task.get_name()} raises {error}{note}"
        return f"  {task.get_name()} returns{note}"
    if isinstance(handle, (_Completion, _Timer)):
        return f"  {handle.label} is handled{note}"
    name = getattr(handle._callback, "__qualname__", repr(handle._callback))
    return f"  callback {name}{note}"


def _place(task):
    """Innermost suspended line outside the standard library."""
    best, x = None, task.get_coro()
    while x is not None:
        frame = getattr(x, "cr_frame", None) or getattr(x, "gi_frame", None)
        if frame is None:
            break
        module = frame.f_globals.get("__name__")
        if best is None or not _library(module):
            best = frame
        x = getattr(x, "cr_await", None) or getattr(x, "gi_yieldfrom", None)
    if best is None:
        return "its start"
    path, line = best.f_code.co_filename, best.f_lineno
    source = linecache.getline(path, line).strip()
    return f"{os.path.basename(path)}:{line}  {source}"


def _where(error):
    tb, best = error.__traceback__, None
    while tb:
        if not _library(tb.tb_frame.f_globals.get("__name__")):
            best = tb
        tb = tb.tb_next
    if best is None:
        return []
    path = best.tb_frame.f_code.co_filename
    source = linecache.getline(path, best.tb_lineno).strip()
    return [f"    at {os.path.basename(path)}:{best.tb_lineno}  {source}"]


def check(scenario, *properties, backend="auto", **options) -> Report:
    """Explore every completion order and check the properties.

    Properties are those of the stateright module. Their state predicates
    take the world object. Deadlocks and unhandled exceptions are always
    checked. Other options go to Program.
    """
    return Program(scenario, *properties, **options).check(backend)


def verify(scenario, *properties, **options) -> Report:
    """Like check, but raise Failure unless everything is established.

    An incomplete exploration raises too. Use this in any test framework.
    """
    report = check(scenario, *properties, **options)
    if not report.ok:
        raise Failure(report)
    return report


def replay(scenario, token, *, setup=World, rounds=1, merge=False):
    """Run one execution from a report on the real code, for a debugger.

    A repeating part runs ``rounds`` times. Returns the world. An exception
    that ends the scenario is raised.
    """
    prefix, _, cycle = token.partition("/")
    program = types.SimpleNamespace(
        scenario=scenario, setup=setup, abstract={}, merge=merge
    )
    run = _Run(program)
    with _quiet():
        try:
            for k in _unpack(prefix) + _unpack(cycle) * rounds:
                row = run.choices()
                if k == -1 and not row:
                    continue  # The synthetic terminal self-loop.
                if k < 0 or k >= len(row):
                    raise NonDeterministic(_ADVICE)
                run.step(k)
        finally:
            run.close()
    if run.error is not None:
        raise run.error
    return run.world
