"""Fixed family split. Run from the root with PYTHONPATH=python.
Each family runs four workloads. Only the external input is scripted.
"""

import asyncio as a
import contextvars
import io
import sys
from collections import deque
from itertools import product
import stateright as sr
from stateright import aio

DEV = "lambda set bytesio iter exception local closure context queue deadline deque lock semaphore event gather shield sleep taskgroup cancel stream".split()
TEST = "condition timeout lifo barrier thread".split()
WORKLOADS = ("one", "twice", "guard", "reject")


async def transform(kind, x):
    if kind == "lambda":
        f = (lambda: 11) if x else (lambda: 3)
        await a.sleep(0)
        return f()
    if kind == "set":
        s = set([8, 0] if x else [0, 8])
        await a.sleep(0)
        return next(iter(s))
    if kind == "bytesio":
        b = io.BytesIO(bytes([x]))
        await a.sleep(0)
        return b.read()[0]
    if kind == "iter":
        it = iter([0, 1])
        if x:
            next(it)
        await a.sleep(0)
        return next(it)
    if kind == "exception":
        try:
            raise OSError(2, "missing", str(x))
        except OSError as exc:
            await a.sleep(0)
            return int(exc.filename)
    if kind == "local":
        return x + await a.sleep(0, result=4)
    if kind == "closure":

        def add(y):
            return x + y

        await a.sleep(0)
        return add(7)
    if kind == "context":
        v = contextvars.ContextVar("n", default=x)
        await a.sleep(0)
        return v.get()
    if kind == "queue":
        q = a.Queue()
        if x:
            q.put_nowait(1)
            q.get_nowait()
        await a.sleep(0)
        return int("tasks=" in repr(q))
    if kind == "deadline":
        h = a.get_running_loop().call_at(10 + x, lambda: None)
        await a.sleep(0)
        h.cancel()
        return int(h.when())
    if kind == "deque":
        d = deque([1, 2], maxlen=x + 1)
        await a.sleep(0)
        return d.popleft()
    if kind in ("lock", "semaphore"):
        gate = a.Lock() if kind == "lock" else a.Semaphore(1)
        order = []

        async def visit(n):
            async with gate:
                await a.sleep(0)
                order.append(n)

        await a.gather(visit(x), visit(1 - x))
        return order[0]
    if kind == "event":
        ev = a.Event()
        a.get_running_loop().call_soon(ev.set)
        await ev.wait()
        return x
    if kind == "gather":
        return sum(await a.gather(a.sleep(0, result=2), a.sleep(0, result=x)))
    if kind == "shield":
        t = a.create_task(a.sleep(0, result=x))
        a.shield(t).cancel()
        return await t
    if kind == "sleep":
        return await a.sleep(0.00001, result=x)
    if kind == "taskgroup":
        async with a.TaskGroup() as g:
            t = g.create_task(a.sleep(0, result=x))
        return t.result()
    if kind == "cancel":
        t = a.create_task(a.sleep(0))
        if x:
            t.cancel()
        try:
            await t
        except a.CancelledError:
            return 1
        return 0
    if kind == "stream":
        reader = a.StreamReader()
        a.get_running_loop().call_soon(reader.feed_data, bytes([x]))
        return (await reader.readexactly(1))[0]
    if kind == "condition":
        c = a.Condition()

        async def wake():
            async with c:
                c.notify()

        async with c:
            t = a.create_task(wake())
            await c.wait()
            assert c.locked()
        await t
        return x
    if kind == "timeout":
        try:
            async with a.timeout(0 if x else None):
                await a.sleep(0)
        except TimeoutError:
            return 1
        return 0
    if kind == "lifo":
        q = a.LifoQueue()
        for i in (1 - x, x):
            await q.put(i)
        await a.sleep(0)
        value = await q.get()
        q.task_done()
        await q.get()
        q.task_done()
        await q.join()
        return value
    if kind == "barrier":
        b = a.Barrier(2)
        indices = await a.gather(b.wait(), b.wait())
        return indices[x]
    if kind == "thread":
        return await a.to_thread(sum, [x, 5])
    raise ValueError(kind)


def program(kind, workload, read):
    async def run(w):
        n = await transform(kind, await read())
        if workload == "twice":
            n = 100 * n + await transform(kind, await read())
        if workload == "guard" and n % 2:
            n = -1
        if workload == "reject" and n == await transform(kind, 1):
            raise ValueError("rejected")
        w.output = n

    return run


async def choose():
    return await aio.choose(0, 1)


def setup():
    return aio.World(output=None)


def evaluate(kind, workload, merge):
    expected = set()
    crash = False
    for bits in product((0, 1), repeat=2 if workload == "twice" else 1):
        it = iter(bits)

        async def read():
            return next(it)

        w = setup()
        try:
            a.run(program(kind, workload, read)(w))
        except ValueError as e:
            if str(e) != "rejected":
                raise
            crash = True
        else:
            expected.add(w.output)
    props = [sr.reachable(str(n), lambda w, n=n: w.output == n) for n in expected]
    props.append(
        sr.invariant("range", lambda w: w.output is None or w.output in expected)
    )
    props.append(
        sr.ltl("finish", sr.atom("output", lambda w: w.output is not None).eventually())
    )
    report = aio.check(
        program(kind, workload, choose),
        *props,
        setup=setup,
        merge=merge,
        max_states=3000
    )
    oracle = [
        "Violated" if crash else "Verified",
        "Verified",
        *(["Witness"] * len(expected)),
        "Verified",
        "Violated" if crash else "Verified",
    ]
    actual = [r.verdict for r in report.results]
    if not report.complete or actual != oracle:
        print(kind, workload, oracle, actual)
        return False, any(
            v == "Verified" and o == "Violated" for v, o in zip(actual, oracle)
        )
    return True, False


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("split", choices=["dev", "test"])
    parser.add_argument("--merge", action="store_true")
    args = parser.parse_args()
    cases = list(product(DEV if args.split == "dev" else TEST, WORKLOADS))
    passed = wrong = 0
    for kind, workload in cases:
        try:
            ok, false_verified = evaluate(kind, workload, args.merge)
            passed += ok
            wrong += false_verified
        except Exception as e:
            print(kind, workload, type(e).__name__, e)
    print(args.split, passed, "/", len(cases), "matched,", wrong, "false Verified")
    sys.exit(passed != len(cases))
