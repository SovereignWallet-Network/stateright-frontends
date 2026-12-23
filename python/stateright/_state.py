"""Canonical fingerprints of suspended asyncio programs.

Only used with explicit merge=True. This reduction is an assumption, not
a decision procedure for observational equivalence of Python objects.
"""

from __future__ import annotations

import asyncio
import collections
import contextvars
import copyreg
import enum
import functools
import gc
import hashlib
import io
import logging
import sys
import threading
import types
import weakref

_ATOMS = (type(None), bool, int, float, complex, str, bytes)
_CONTAINERS = (list, tuple, dict, set, frozenset, str, bytes, int, float)
_OPAQUE_NAMES = (
    types.ModuleType,
    logging.Logger,
)
# C helpers whose references are visible to the garbage collector only.
_BY_REFERENTS = {
    "anext_awaitable",
    "async_generator_asend",
    "async_generator_athrow",
    "async_generator_wrapped_value",
    "coroutine_wrapper",
    "FutureIter",
}
_FUTURE = (
    "_state",
    "_result",
    "_exception",
    "_callbacks",
    "_asyncio_future_blocking",
    "_cancel_message",
)
_TASK = ("_coro", "_fut_waiter", "_must_cancel", "_num_cancels_requested")
_BOOKKEEPING = {
    "_loop",
    "_source_traceback",
    "_exception_tb",
    "_cancelled_exc",
    "_name",
    "_context",
    "_eager_start",
    "_log_destroy_pending",
}
_LOCKS = (type(threading.Lock()), type(threading.RLock()))
_FRAME_KINDS = (types.CoroutineType, types.GeneratorType, types.AsyncGeneratorType)


class Unsupported(TypeError):
    """The program holds state that cannot be fingerprinted or controlled."""


def _library(module):
    top = (module or "").partition(".")[0]
    return top in sys.stdlib_module_names or top in ("builtins", "stateright")


def _written_in_python(cls):
    """Whether all instance memory added by a class is visible from Python."""
    base = cls.__base__
    if not (vars(cls).keys() & {"__dict__", "__slots__"} or base.__dictoffset__):
        return False
    slots = vars(cls).get("__slots__", ())
    count = 1 if isinstance(slots, str) else len(tuple(slots))
    extra = 2 * tuple.__itemsize__  # A dictionary and a weak reference list.
    size = cls.__basicsize__ - base.__basicsize__
    return size <= count * tuple.__itemsize__ + extra


def _names(code):
    yield from code.co_names
    for const in code.co_consts:
        if isinstance(const, types.CodeType):
            yield from _names(const)


def global_slots(owner):
    """Module variables that a function or class can reach by name.

    Functions and classes themselves are assumed to stay fixed. Their mutable
    module data is read again for every fingerprint.
    """
    slots, seen, work = {}, set(), [owner]
    while work:
        item = work.pop()
        if isinstance(item, (staticmethod, classmethod)):
            item = item.__func__
        elif isinstance(item, property):
            work += [f for f in (item.fget, item.fset, item.fdel) if f]
            continue
        elif isinstance(item, functools.partial):
            item = item.func
        if id(item) in seen or _library(getattr(item, "__module__", None)):
            continue
        seen.add(id(item))
        if isinstance(item, type):
            work += item.__mro__[1:]
            for name, value in list(vars(item).items()):
                if isinstance(
                    value,
                    (types.FunctionType, staticmethod, classmethod, property, type),
                ):
                    work.append(value)
                elif not name.startswith(("__", "_abc_")) and not hasattr(
                    value, "__get__"
                ):
                    slots[id(item), name] = (item, name)
        elif isinstance(item, types.FunctionType):
            wrapped = getattr(item, "__wrapped__", None)
            if wrapped is not None:
                work.append(wrapped)
            for name in _names(item.__code__):
                if name not in item.__globals__:
                    continue
                value = item.__globals__[name]
                if isinstance(value, (types.FunctionType, type)):
                    work.append(value)
                    if isinstance(value, types.FunctionType) and not _library(
                        value.__module__
                    ):
                        slots[id(item.__globals__), name] = (item.__globals__, name)
                elif not isinstance(value, _OPAQUE_NAMES):
                    slots[id(item.__globals__), name] = (item.__globals__, name)
    return tuple(slots.values())


class Fingerprint:
    def __init__(self, loop, abstract, queue_counts=True):
        self.loop = loop
        self.abstract = abstract
        self.queue_counts = queue_counts
        self.memo = {}
        self.keep = []
        self.out = []
        self.slots = {}

    def digest(self, *roots):
        for root in roots:
            self.add(root)
        done = set()
        while len(done) < len(self.slots):
            for key, (space, name) in list(self.slots.items()):
                if key in done:
                    continue
                done.add(key)
                self.out.append(f"global {name}")
                missing = object()
                value = (
                    space.get(name, missing)
                    if isinstance(space, dict)
                    else vars(space).get(name, missing)
                )
                if value is not missing:
                    self.add(value)
        text = "\0".join(self.out)
        return hashlib.blake2b(
            text.encode("utf-8", "surrogatepass"), digest_size=16
        ).digest()

    def use(self, owner):
        for space, name in global_slots(owner):
            self.slots.setdefault((id(space), name), (space, name))

    def seq(self, tag, items):
        self.out.append(f"{tag}{len(items)}")
        for x in items:
            self.add(x)

    def fields(self, pairs):
        for name, value in pairs:
            self.out.append("." + str(name))
            self.add(value)

    def add(self, x):
        t = type(x)
        out = self.out
        if t in _ATOMS:
            out.append(f"{t.__name__}:{x!r}")
            return
        if t is tuple:
            self.seq("tuple", x)
            return
        if t is frozenset:
            self.seq("frozenset", x)
            return
        if x is self.loop:
            out.append("loop")
            return
        number = self.memo.get(id(x))
        if number is not None:
            out.append(f"@{number}")
            return
        self.memo[id(x)] = len(self.memo)
        self.keep.append(x)
        for kind, view in self.abstract.items():
            if isinstance(x, kind):
                out.append(f"abstract {t.__qualname__}")
                self.add(view(x))
                return
        self.compound(x, t)

    def compound(self, x, t):
        out = self.out
        if isinstance(x, enum.Enum):
            out.append(f"enum {t.__module__}.{t.__qualname__}.{x.name}")
        elif t is list:
            self.seq("list", x)
        elif t is dict:
            self.seq("dict", [v for pair in x.items() for v in pair])
        elif t is set:
            self.seq("set", x)
        elif t is collections.deque:
            out.append(f"deque{x.maxlen}")
            self.seq("", x)
        elif t is range or t is bytearray:
            out.append(repr(x))
        elif isinstance(x, type):
            out.append(f"type {x.__module__}.{x.__qualname__}")
            self.use(x)
        elif t in (io.BytesIO, io.StringIO):
            out.append(t.__name__)
            self.add(x.closed)
            if not x.closed:
                self.add(x.__getstate__())
        elif isinstance(x, (io.IOBase, logging.Logger)):
            raise Unsupported(f"opaque stream or logger: {t.__qualname__}")
        elif t is contextvars.ContextVar:
            out.append("contextvar " + x.name)
            try:
                default = contextvars.Context().run(x.get)
            except LookupError:
                out.append("unset")
            else:
                self.add(default)
        elif isinstance(x, _OPAQUE_NAMES):
            out.append(f"{t.__qualname__} {getattr(x, 'name', None)}")
        elif isinstance(x, _LOCKS):
            out.append(f"lock {'unlocked' not in repr(x)}")
        elif isinstance(x, types.FunctionType):
            out.append(f"function {x.__module__}.{x.__qualname__}")
            if not _library(x.__module__):
                self.use(x)
            self.add(x.__code__)
            self.add(x.__defaults__)
            self.add(x.__kwdefaults__)
            self.seq("closure", x.__closure__ or ())
        elif isinstance(x, types.CellType):
            out.append("cell")
            try:
                self.add(x.cell_contents)
            except ValueError:
                out.append("empty")
        elif isinstance(x, types.CodeType):
            out.append(f"code {id(x)}")  # Code objects stay fixed across replays.
        elif isinstance(x, types.MethodType):
            out.append("method")
            self.add(x.__self__)
            self.add(x.__func__)
        elif isinstance(x, (types.BuiltinFunctionType, types.MethodWrapperType)):
            out.append(f"builtin {x.__name__}")
            if not isinstance(x.__self__, types.ModuleType):
                self.add(x.__self__)
        elif isinstance(x, functools.partial):
            self.seq("partial", (x.func, x.args, x.keywords))
        elif isinstance(x, _FRAME_KINDS):
            self.frame(x)
        elif isinstance(x, weakref.ref):
            out.append("weak")
            self.add(x())
            self.add(x.__callback__)
        elif isinstance(x, contextvars.Context):
            pairs = sorted(x.items(), key=lambda p: p[0].name)
            self.seq("context", [v for pair in pairs for v in pair])
        elif isinstance(x, asyncio.Future):
            self.future(x, t)
        elif isinstance(x, asyncio.Handle):
            out.append(f"handle {t.__name__} {x._cancelled}")
            if isinstance(x, asyncio.TimerHandle):
                self.add(x.when())
            self.fields((k, getattr(x, k)) for k in ("_callback", "_args", "_context"))
            self.fields(
                (k, getattr(x, k)) for k in ("label", "classes") if hasattr(x, k)
            )
        elif isinstance(x, BaseException):
            out.append(f"raise {t.__module__}.{t.__qualname__}")
            self.fields(
                (k, getattr(x, k)) for k in ("args", "__cause__", "__context__")
            )
            if isinstance(x, OSError):
                self.add((x.filename, x.filename2, x.errno, x.strerror))
            self.fields(vars(x).items())
        elif t.__name__ in _BY_REFERENTS:
            self.seq(t.__name__, gc.get_referents(x))
        else:
            self.instance(x, t)

    def frame(self, x):
        kind = type(x)
        prefix = {
            types.CoroutineType: "cr",
            types.GeneratorType: "gi",
            types.AsyncGeneratorType: "ag",
        }[kind]
        frame = getattr(x, prefix + "_frame")
        code = getattr(x, prefix + "_code")
        self.out.append(f"{prefix} {id(code)}")
        if frame is None:
            self.out.append("finished")
            return
        if getattr(x, prefix + "_running"):
            raise Unsupported(f"{x.__qualname__} is running during a snapshot")
        self.out.append(f"at {frame.f_lasti}")
        local = frame.f_locals
        self.keep.append(local)
        # Before 3.13 the order depends on when this dictionary was first read.
        self.fields(sorted(local.items(), key=lambda pair: pair[0]))
        # Unlike f_locals, the collector also sees the evaluation stack, for
        # example a loop's iterator or a value read before an await.
        stack = [
            r
            for r in gc.get_referents(x)
            if r is not local
            and not isinstance(r, (types.FrameType, types.CodeType))
            and not (isinstance(r, types.FunctionType) and r.__code__ is code)
        ]
        self.seq("stack", stack)

    def future(self, x, t):
        self.out.append(f"future {t.__module__}.{t.__qualname__}")
        # Clearing or setting the log flag has no effect on the program.
        # Compare results directly, even if retrieving one is still pending.
        names = _FUTURE + (_TASK if isinstance(x, asyncio.Task) else ())
        self.fields((k, getattr(x, k, None)) for k in names)
        if isinstance(x, asyncio.Task):
            self.out.append(x.get_name())
            self.add(getattr(x, "_context", None))
        skip = _BOOKKEEPING.union(names)
        self.fields(
            (k, v)
            for k, v in getattr(x, "__dict__", {}).items()
            if k not in skip and not k.startswith("_Future__")
        )

    def instance(self, x, t):
        self.out.append(f"object {t.__module__}.{t.__qualname__}")
        self.use(t)
        # Read the memory of ordinary objects directly. A pickling hook may
        # leave something out.
        for base in _CONTAINERS:
            if isinstance(x, base):
                if base in (list, tuple, set, frozenset):
                    self.seq(base.__name__, list(base.__iter__(x)))
                elif base is dict:
                    self.add(dict(dict.items(x)))
                else:
                    self.add(base(x))
        if isinstance(x, collections.deque):
            self.seq(f"deque{x.maxlen}", list(x))
        names = {n for c in t.__mro__ for n in copyreg._slotnames(c)}
        self.fields((n, getattr(x, n)) for n in sorted(names) if hasattr(x, n))
        if hasattr(x, "__dict__"):
            fields = vars(x)
            if isinstance(x, asyncio.Queue) and not self.queue_counts:
                skip = ("_unfinished_tasks", "_finished")
                fields = {k: v for k, v in fields.items() if k not in skip}
            self.fields(fields.items())
        known = (object, types.SimpleNamespace, collections.deque, *_CONTAINERS)
        if all(c in known or _written_in_python(c) for c in t.__mro__):
            return
        if t in (
            type(iter({})),
            type(iter({}.items())),
            type(iter({}.values())),
            type(iter(set())),
        ):
            # Pickling retains remaining items but discards the source alias.
            self.add(gc.get_referents(x))
        elif t not in (
            type(iter([])),
            type(iter(())),
            type(iter(range(1))),
            type(iter("")),
            type(iter(b"")),
            type(reversed([])),
            type(iter(collections.deque())),
            enumerate,
            zip,
            map,
            filter,
        ):
            raise Unsupported(
                f"cannot snapshot {t.__module__}.{t.__qualname__}. "
                "Use tree exploration or supply an explicit abstraction."
            )
        try:
            parts = x.__reduce_ex__(4)
        except Exception as error:
            raise Unsupported(
                f"cannot read the state of {t.__module__}.{t.__qualname__}. "
                "Pass abstract={type: function} to describe it by a plain value."
            ) from error
        if isinstance(parts, str):
            self.out.append(parts)
            return
        self.keep.append(parts)
        for part in parts:
            if isinstance(part, types.GeneratorType) or hasattr(part, "__next__"):
                part = list(part)
                self.keep.append(part)
            self.add(part)
