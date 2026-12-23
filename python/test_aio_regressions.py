"""Regression tests for missed exceptions, unsound merging and replay."""

import asyncio
import shutil
import sys
import unittest
import weakref

if not (3, 11) <= sys.version_info < (3, 14):
    raise unittest.SkipTest("asyncio checker requires CPython 3.11 through 3.13")
import stateright as sr
from stateright import aio


class OddError(Exception):
    def __bool__(self):
        return False


class Hidden(list):
    def __iter__(self):
        return iter(())


class Referent:
    pass


class CountingQueue(asyncio.Queue):
    def outstanding(self):
        return self._unfinished_tasks


class Soundness(unittest.TestCase):
    def check_failure(self, scenario, exc=AssertionError):
        for merge in (False, True):
            with self.subTest(merge=merge):
                report = aio.check(scenario, merge=merge)
                result = report[aio.CRASH]
                self.assertEqual(result.verdict, "Violated", report)
                with self.assertRaises(exc):
                    aio.replay(scenario, result.token)

    def test_code(self):
        async def run(w):
            f = (lambda: 1) if await aio.choose(0, 1) else (lambda: 0)
            await asyncio.sleep(0)
            assert f() == 0

        self.check_failure(run)

    def test_iterator_alias(self):
        async def run(w):
            d = {1: 2}
            it = iter(d if await aio.choose(0, 1) else d.copy())
            await asyncio.sleep(0)
            d[3] = 4
            next(it)

        self.check_failure(run, RuntimeError)

    def test_subclass(self):
        async def run(w):
            x = Hidden([await aio.choose(0, 1)])
            await asyncio.sleep(0)
            assert not x[0]

        self.check_failure(run)

    def test_weak_callback(self):
        async def run(w):
            obj = Referent()
            ref = weakref.ref(obj, lambda r, n=await aio.choose(0, 1): n)
            await asyncio.sleep(0)
            assert not ref.__callback__(None)

        self.check_failure(run)

    def test_queue(self):
        original = asyncio.Queue.join

        async def run(w):
            q = CountingQueue()
            if await aio.choose(0, 1):
                q.put_nowait(0)
                q.get_nowait()
            await asyncio.sleep(0)
            if asyncio.Queue.join is not original:
                raise RuntimeError("global patch")
            assert not q.outstanding()

        self.check_failure(run)

    def test_worker(self):
        def work():
            asyncio.get_running_loop()

        async def run(w):
            await asyncio.to_thread(work)

        self.check_failure(run, RuntimeError)

    def test_false_exception(self):
        async def run(w):
            raise OddError()

        self.check_failure(run, OddError)

    def test_background(self):
        async def fail():
            raise ValueError()

        async def run(w):
            asyncio.create_task(fail())
            await asyncio.sleep(0)

        self.check_failure(run, ValueError)

        async def handled(w):
            t = asyncio.create_task(fail())
            await asyncio.sleep(0)
            try:
                await t
            except ValueError:
                pass

        aio.verify(handled)

    def test_tree_avoids_snapshot_assumptions(self):
        async def run(w):
            value = memoryview(bytes([await aio.choose(0, 1)]))
            await asyncio.sleep(0)
            assert value[0] == 0

        self.assertFalse(aio.check(run).ok)
        with self.assertRaises(aio.Unsupported):
            aio.check(run, merge=True)

    def test_duplicate_names(self):
        async def run(w):
            async def client(i):
                while True:
                    await aio.io("read")
                    if i:
                        w.ok = True

            await asyncio.gather(
                *(asyncio.create_task(client(i), name="same") for i in range(2))
            )

        aio.verify(
            run,
            sr.ltl("progress", sr.atom("ok", lambda w: w.ok).eventually()),
            setup=lambda: aio.World(ok=False),
            merge=True,
        )

    def test_fairness_is_local(self):
        async def run(w):
            await aio.choose("ok", "lost", label="x", fair=["ok"])
            while await aio.choose("ok", "lost", label="x") != "ok":
                pass
            w.ok = True

        p = aio.Program(
            run,
            sr.ltl("progress", sr.atom("ok", lambda w: w.ok).eventually()),
            setup=lambda: aio.World(ok=False),
            merge=True,
        )
        for backend in ["builtin"] + (
            ["stateright-tl"] if shutil.which("stateright-engine") else []
        ):
            self.assertEqual(p.check(backend)["progress"].verdict, "Violated")

    def test_terminal(self):
        async def run(w):
            w.value = 2

        result = aio.check(
            run, sr.ltl("never", sr.atom("false", lambda w: False).eventually())
        )["never"]
        self.assertEqual(result.verdict, "Violated")
        self.assertEqual(aio.replay(run, result.token, rounds=3).value, 2)
        with self.assertRaises(aio.NonDeterministic):
            aio.replay(run, "-1")

    def test_native_types_in_tree(self):
        async def run(w):
            assert type(asyncio.current_task()) is asyncio.Task
            assert type(asyncio.get_running_loop().create_future()) is asyncio.Future

        aio.verify(run)

    def test_limit_stays_inconclusive(self):
        async def run(w):
            while True:
                await asyncio.sleep(0)

        r = aio.check(run, max_states=12)
        self.assertFalse(r.complete)
        self.assertFalse(r.ok)
        self.assertTrue(all(x.verdict == "Inconclusive" for x in r.results))
