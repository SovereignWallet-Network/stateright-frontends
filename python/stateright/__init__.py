"""Finite-state verification over immutable Python values."""

from __future__ import annotations
import json
import struct
import subprocess
from dataclasses import dataclass
from threading import Timer
from typing import Callable, Generic, Iterable, Hashable, TypeVar

S = TypeVar("S")
ENGINES = {
    "both": "stateright-both",
    "stateright": "stateright-upstream",
    "stateright-tl": "stateright-engine",
}
VERSION = "stateright/2"


# A block ends early at this many words, so large rows do not pile up.
BLOCK_WORDS = 1 << 18


class CheckerError(RuntimeError):
    """Engine startup, execution or protocol failure."""


@dataclass(frozen=True, eq=False)
class Formula:
    op: str
    args: tuple[Formula, ...] = ()
    name: str = ""
    predicate: Callable | None = None

    def __invert__(self):
        return Formula("not", (self,))

    def __and__(self, b):
        return Formula("and", (self, b))

    def __or__(self, b):
        return Formula("or", (self, b))

    def next(self):
        return Formula("next", (self,))

    def always(self):
        return Formula("always", (self,))

    def eventually(self):
        return Formula("eventually", (self,))

    def exists(self):
        """A path exists from the current state satisfying this formula."""
        return Formula("exists", (self,))

    def forall(self):
        """All paths from the current state satisfy this formula."""
        return Formula("forall", (self,))

    def implies(self, b):
        return Formula("implies", (self, b))

    def until(self, b):
        return Formula("until", (self, b))

    def weak_until(self, b):
        return Formula("weak_until", (self, b))

    def release(self, b):
        return Formula("release", (self, b))

    def leads_to(self, b):
        return Formula("leads_to", (self, b))

    def __bool__(self):
        raise TypeError("use &, | and ~ on formulas")


def atom(name, predicate):
    return Formula("state", (), name, predicate)


def step(name, predicate):
    return Formula("step", (), name, predicate)


@dataclass(frozen=True)
class Fairness:
    taken: Formula
    strong: bool


def weak(taken):
    return Fairness(taken, False)


def strong(taken):
    return Fairness(taken, True)


@dataclass(frozen=True)
class Property:
    kind: str
    name: str
    formula: Formula
    fair: tuple[Fairness, ...] = ()


def invariant(name, p):
    return Property("invariant", name, atom(name, p))


def reachable(name, p):
    return Property("reach", name, atom(name, p))


def always_reachable(name, p):
    return Property("recover", name, atom(name, p))


def ltl(name, f, *fair):
    return Property("ltl", name, f, fair)


def ctlstar(name, f, *fair):
    """Check a CTL* state formula at every initial state.

    Every path quantifier ranges over the paths that satisfy all the fairness
    assumptions.
    """
    return Property("ctlstar", name, f, fair)


@dataclass(frozen=True)
class Hop(Generic[S]):
    slot: int
    action: str
    to: S


@dataclass(frozen=True)
class Trace(Generic[S]):
    start: S
    prefix: tuple[Hop[S], ...]
    cycle: tuple[Hop[S], ...]


@dataclass(frozen=True)
class Result(Generic[S]):
    name: str
    verdict: str
    reason: str
    trace: Trace[S] | None


@dataclass(frozen=True)
class Stats:
    states: int
    edges: int
    depth: int


@dataclass(frozen=True)
class Report(Generic[S]):
    backend: str
    mode: str
    complete: Stats | None
    results: tuple[Result[S], ...]


def _name(s):
    if not isinstance(s, str) or not s:
        raise ValueError("nonempty string required")
    return s


def _plan(props):
    nodes, ids, queries = [], {}, []
    paths, quantified, with_steps = set(), set(), set()

    def visit(f):
        if f in ids:
            return ids[f]
        if f.op in ("state", "step"):
            if not callable(f.predicate):
                raise ValueError("missing predicate")
            _name(f.name)
        args = [visit(a) for a in f.args] + [0, 0]
        if f.op == "step" or any(a in with_steps for a in f.args):
            with_steps.add(f)
        if f.op in ("exists", "forall") or any(a in quantified for a in f.args):
            quantified.add(f)
        # A quantifier turns its whole path operand into a state formula.
        if f.op in ("not", "and", "or", "implies"):
            if any(a in paths for a in f.args):
                paths.add(f)
        elif f.op not in ("state", "step", "exists", "forall"):
            paths.add(f)
        ids[f] = len(nodes)
        nodes.append(dict(op=f.op, name=f.name, left=args[0], right=args[1]))
        return ids[f]

    if not props or len({_name(p.name) for p in props}) != len(props):
        raise ValueError("supply distinct named properties")
    for p in props:
        root = visit(p.formula)
        if p.kind == "ctlstar":
            if p.formula in with_steps:
                raise ValueError("CTL* requires state atoms")
            if p.formula in paths:
                raise ValueError("CTL* paths require exists() or forall()")
        elif p.formula in quantified:
            raise ValueError("path quantifiers require ctlstar()")
        queries.append(
            dict(
                kind=p.kind,
                root=root,
                fair=[dict(id=visit(a.taken), strong=a.strong) for a in p.fair],
            )
        )
    return nodes, ids, queries


class _Rows:
    """Encodes blocks of rows. Rows name each distinct action and truth list by number."""

    def __init__(self, model, states, intern, ids):
        self.model, self.states, self.intern = model, states, intern
        self.on_state = [x for x in ids.items() if x[0].op == "state"]
        self.on_step = [x for x in ids.items() if x[0].op == "step"]
        self.state_kinds, self.action_kinds = {}, {}
        self.added = [], []  # Kinds the engine has not seen.
        self.words = []
        self.failed = None

    def expand(self, s):
        truth = _truth(self.on_state, s)
        kind = self.state_kinds.get(truth)
        if kind is None:
            kind = self.state_kinds[truth] = len(self.state_kinds)
            self.added[0].append(truth)
        words, kinds, on_step = self.words, self.action_kinds, self.on_step
        start = len(words)
        words += (kind, 0)
        for a, t in self.model.next(s):
            to = self.intern(t)
            action = a, _truth(on_step, s, a, t) if on_step else ()
            kind = kinds.get(action)
            if kind is None:
                _name(a)
                kind = kinds[action] = len(kinds)
                self.added[1].append(action)
            words += (kind, to)
        words[start + 1] = (len(words) - start) // 2 - 1

    def block(self, first, count):
        """Rows of the first state and of the known states after it, at most count."""
        if any(type(i) is not int for i in (first, count)) or not (
            0 <= first < len(self.states) and count > 0
        ):
            raise CheckerError("invalid expansion request")
        words = self.words
        words.clear()
        n = 0
        while n < count and first + n < len(self.states) and len(words) < BLOCK_WORDS:
            if self.failed and first + n == self.failed[0]:
                if n:
                    break
                raise self.failed[1]
            end = len(words)
            try:
                self.expand(self.states[first + n])
            except Exception as error:
                if not n:
                    raise
                # The engine may stop at a bound before it needs this row.
                self.failed = (first + n, error)
                del words[end:]
                break
            n += 1
        states, actions = self.added
        text = b""
        if states or actions:
            new = dict(
                states=states, actions=[dict(name=a, truth=t) for a, t in actions]
            )
            text = json.dumps(new, ensure_ascii=False, allow_nan=False).encode()
            self.added = [], []
        head = struct.pack("<3I", n, len(text), len(words))
        return head + text + struct.pack(f"<{len(words)}I", *words)


def _truth(atoms, *args):
    out = []
    for f, i in atoms:
        value = f.predicate(*args)
        if type(value) is not bool:
            raise TypeError(f"{f.name} must return bool")
        if value:
            out.append(i)
    return tuple(out)


class Model(Generic[S]):
    def __init__(
        self,
        initial: Iterable[S],
        next: Callable[[S], Iterable[tuple[str, S]]],
        *,
        key: Callable[[S], Hashable] = lambda s: s,
    ):
        self.initial = tuple(initial)
        self.next = next
        self.key = key
        if not self.initial or not callable(next):
            raise ValueError("invalid model")

    def replay(self, trace: Trace[S], mode="Terminal") -> None:
        if mode not in ("Terminal", "Tlc"):
            raise ValueError("invalid mode")
        for state in self.initial:
            if self.key(state) == self.key(trace.start):
                break
        else:
            raise ValueError("invalid start")
        for part in (trace.prefix, trace.cycle):
            entry = self.key(state)
            for h in part:
                row = list(self.next(state))
                if h.slot == -1 and h.action == "" and (mode == "Tlc" or not row):
                    pass
                elif 0 <= h.slot < len(row) and h.action and row[h.slot][0] == h.action:
                    state = row[h.slot][1]
                else:
                    raise ValueError("invalid action or slot")
                if self.key(state) != self.key(h.to):
                    raise ValueError("wrong target")
        if self.key(state) != entry:
            raise ValueError("open cycle")

    def check(
        self,
        *props: Property,
        backend="stateright-tl",
        mode="Terminal",
        limits=None,
        engine=None,
        timeout=None,
    ) -> Report[S]:
        if backend not in ENGINES or mode not in ("Terminal", "Tlc"):
            raise ValueError("invalid backend or mode")
        if timeout is not None and timeout <= 0:
            raise CheckerError("deadline already expired")
        nodes, ids, queries = _plan(props)
        states, keys = [], {}

        def intern(s):
            k = self.key(s)
            if k != k:
                raise ValueError("non-reflexive state key")
            if k not in keys:
                keys[k] = len(states)
                states.append(s)
            return keys[k]

        def state(i):
            if type(i) is not int or not 0 <= i < len(states):
                raise CheckerError("unknown state")
            return states[i]

        rows = _Rows(self, states, intern, ids)
        bounds = dict(limits or {})
        if bounds.keys() - {
            "states",
            "edges",
            "depth",
            "product_nodes",
            "product_edges",
        } or any(type(v) != int or v < 0 for v in bounds.values()):
            raise ValueError("invalid limit")
        request = dict(
            version=VERSION,
            mode=mode,
            initial=[intern(s) for s in self.initial],
            limits={k: v for k, v in bounds.items() if v},
            nodes=nodes,
            queries=queries,
        )
        try:
            proc = subprocess.Popen(
                [engine or ENGINES[backend]],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
            )
        except OSError as e:
            raise CheckerError(str(e)) from e
        timer = Timer(timeout, proc.kill) if timeout is not None else None

        def send(data):
            proc.stdin.write(data)
            proc.stdin.flush()

        try:
            if timer:
                timer.start()
            try:
                text = json.dumps(request, ensure_ascii=False, allow_nan=False)
                send(text.encode() + b"\n")
                for line in proc.stdout:
                    msg = json.loads(line)
                    if msg.get("version") != VERSION:
                        raise CheckerError("protocol mismatch")
                    if "expand" not in msg:
                        break
                    send(rows.block(msg["expand"], msg.get("count")))
                else:
                    raise CheckerError("engine exited without a report")
                proc.stdin.close()
                if proc.wait():
                    raise CheckerError(f"engine exited with {proc.returncode}")
            finally:
                if timer:
                    timer.cancel()
                if proc.poll() is None:
                    proc.kill()
        except BrokenPipeError as exc:
            raise CheckerError("engine closed its input") from exc
        finally:
            proc.stdout.close()
            try:
                proc.stdin.close()
            except BrokenPipeError:
                pass
            proc.wait()

        if msg.get("backend") != backend or len(msg.get("results", [])) != len(props):
            raise CheckerError("wrong backend or result count")
        stats = msg.get("complete")
        if stats is not None:
            stats = Stats(stats["states"], stats["edges"], stats["depth"])
            if (
                any(
                    type(v) is not int for v in (stats.states, stats.edges, stats.depth)
                )
                or stats.states != len(states)
                or stats.depth >= stats.states
                or stats.edges < stats.states
                or stats.depth < 0
            ):
                raise CheckerError("invalid graph stats")

        def hops(path):
            return tuple(Hop(h["slot"], h["action"], state(h["to"])) for h in path)

        results = []
        for p, x in zip(props, msg["results"]):
            v = x["verdict"]
            reason = x.get("reason", "")
            t = x.get("trace")
            reach = p.kind == "reach"
            if v == "Inconclusive":
                if not reason or t is not None:
                    raise CheckerError("invalid inconclusive")
            elif (
                stats is None
                or v
                not in (
                    ("Witness", "Unreachable") if reach else ("Verified", "Violated")
                )
                or (t is not None) != (v in ("Witness", "Violated"))
            ):
                raise CheckerError("invalid verdict")
            if t is not None:
                t = Trace(state(t["start"]), hops(t["prefix"]), hops(t["cycle"]))
                # A fair CTL* violation may include a path. Other branching
                # violations only name the failing state.
                optional = p.kind == "ctlstar" and p.fair
                if not optional and bool(t.cycle) != (p.kind == "ltl"):
                    raise CheckerError("invalid cycle")
                self.replay(t, mode)
            results.append(Result(p.name, v, reason, t))
        return Report(backend, mode, stats, tuple(results))
