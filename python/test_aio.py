"""Tests of stateright.aio. The last group needs the engines on PATH."""

import asyncio
import collections
import random
import shutil
import sys
import types
import unittest
from asyncio import base_events

if not (3, 11) <= sys.version_info < (3, 14):
    raise unittest.SkipTest("stateright.aio supports CPython 3.11 to 3.13")

import stateright as sr
from stateright import aio
from stateright._fair import Search
from stateright._state import Fingerprint

# Random programs over the usual primitives. Loops may be endless.
OPS = "io choose yield lock sem event queue spawn cancel shield mark".split()


def random_program(rng, timers=True):
    workers = [
        ([rng.choice(OPS) for _ in range(rng.randint(1, 3))], rng.choice([1, 2, None]))
        for _ in range(rng.randint(1, 3))
    ]
    if not timers:
        workers = [
            ([o for o in ops if o != "cancel"] or ["io"], n) for ops, n in workers
        ]

    async def scenario(w):
        lock, sem, event = asyncio.Lock(), asyncio.Semaphore(1), asyncio.Event()
        queue = asyncio.Queue(1)

        async def child(i):
            await asyncio.sleep(0)
            w.mark(i + 10)

        async def step(i, op):
            if op == "io":
                await aio.io()
            elif op == "choose":
                w.mark(i if await aio.choose(True, False) else -1)
            elif op == "yield":
                await asyncio.sleep(0)
            elif op == "lock":
                async with lock:
                    w.mark(i)
                    await aio.io(f"locked {i}")
            elif op == "sem":
                async with sem:
                    w.mark(i)
                    await asyncio.sleep(0)
            elif op == "event":
                if event.is_set():
                    event.clear()
                else:
                    event.set()
                    await event.wait()
            elif op == "queue":
                if queue.full():
                    w.mark(await queue.get())
                else:
                    await queue.put(i)
            elif op == "spawn":
                await asyncio.gather(child(i), child(i + 1))
            elif op == "cancel":
                try:
                    async with asyncio.timeout(1):
                        async with lock:
                            await aio.io(f"slow {i}")
                except TimeoutError:
                    w.mark(-2)
            elif op == "shield":
                await asyncio.shield(child(i))
            else:
                w.mark(i)

        async def worker(i, ops, rounds):
            while rounds is None or rounds:
                for op in ops:
                    await step(i, op)
                await aio.io(f"round {i}")
                rounds = rounds and rounds - 1

        await asyncio.gather(*(worker(i, *w_) for i, w_ in enumerate(workers)))

    return scenario


class Log(aio.World):
    """Remember the latest mark for properties and all marks for comparison."""

    def __init__(self):
        super().__init__(last=None)

    def mark(self, x):
        self.last = x


def last(x):
    return sr.atom(f"last is {x}", lambda w: w.last == x)


class RealLoop(base_events.BaseEventLoop):
    """CPython's own scheduler, with completions taken from a script."""

    def __init__(self, script):
        super().__init__()
        self.script = collections.deque(script)
        self.pending = []
        self.workers = 0
        self._selector = types.SimpleNamespace(select=lambda timeout: [])

    def _process_events(self, events):
        while self.script and self.script[0] != "run":
            action = self.script.popleft()
            entry = next(p for p in self.pending if p[0] == action)
            self.pending = [p for p in self.pending if p[1] is not entry[1]]
            self._ready.append(asyncio.Handle(aio._settle, entry[1:], self))
        self.script.popleft()
        if not self.script:
            self.stop()

    def _write_to_self(self):
        pass

    def create_task(self, coro, *, name=None, context=None):
        # Name workers as the simulated loop does.
        if coro.__name__ == "worker":
            self.workers += 1
            name = f"worker#{self.workers}"
        return asyncio.Task(coro, loop=self, name=name, context=context)

    def obligation(self, label):
        return label

    def owner(self):
        return asyncio.current_task(self).get_name()

    def external(self, label, choices):
        future = self.create_future()
        for name, value, _ in choices:
            action = f"{label} = {name}" if name else label
            self.pending.append((action, future, value))
        return future


class Semantics(unittest.TestCase):
    def test_same_order_as_cpython(self):
        """Replay random schedules on the real loop and compare every mark."""
        with aio._quiet():
            self.compare_with_cpython()

    def compare_with_cpython(self):
        rng, compared = random.Random(7), 0
        original = aio._loop
        self.addCleanup(setattr, aio, "_loop", original)
        for _ in range(300):
            scenario = random_program(rng, timers=False)
            program = types.SimpleNamespace(
                scenario=scenario,
                setup=Log,
                merge=True,
                ignore_queue_counts=True,
                abstract={},
            )
            run, script, seen = aio._Run(program), [], []
            run.world.mark = seen.append
            for _ in range(60):
                row = run.choices()
                if not row:
                    break
                k = rng.randrange(len(row))
                if row[k][0] == "run" and run.loop.batch == 0:
                    script.append("run")
                elif row[k][0] != "run":
                    script.append(row[k][0])
                run.step(k)
            while run.loop.batch and run.choices():
                run.step(0)
            while script[-1] != "run":
                script.pop()
            self.assertIsNone(run.error)
            run.close()

            marks, world = [], Log()
            world.mark = marks.append
            loop = RealLoop(script)
            aio._loop = lambda: loop
            try:
                main = loop.create_task(scenario(world))
                loop.run_forever()
            finally:
                aio._loop = original
                with aio._quiet():
                    for task in asyncio.all_tasks(loop):
                        task._log_destroy_pending = False
                    del main
                    loop.close()
            # The discarded last completions had not been handled yet.
            self.assertEqual(seen, marks)
            compared += len(marks)
        self.assertGreater(compared, 500)

    def test_merged_states_behave_alike(self):
        rng, steps, largest = random.Random(11), 0, 0
        for _ in range(60):
            p = aio.Program(
                random_program(rng),
                sr.ltl("l", last(1).eventually()),
                setup=Log,
                merge=True,
                ignore_queue_counts=True,
                max_states=800,
            )
            steps += p.audit(walks=10, length=80, seed=rng.random())
            largest = max(largest, len(p.rows))
        self.assertGreater(steps, 15_000)
        self.assertGreater(largest, 300)

    def test_unmerged_search_finds_the_same_observations(self):
        """Compare with an exhaustive search that never merges anything."""
        rng, compared = random.Random(5), 0
        for _ in range(25):
            scenario, depth = random_program(rng), 10
            p = aio.Program(
                scenario,
                setup=Log,
                merge=True,
                ignore_queue_counts=True,
                max_states=1500,
            )
            if not p.complete:
                continue
            compared += 1
            merged, frontier = set(), {(0, ())}
            for _ in range(depth):
                merged |= {w for _, w in frontier}
                frontier = {
                    (e.to, w + (e.action,))
                    for i, w in frontier
                    for e in p.rows[i] or ()
                }
            tree, work = set(), [()]
            while work:
                path = work.pop()
                run, word = aio._Run(p), ()
                for k in path:
                    word += (run.choices()[k][0],)
                    run.step(k)
                tree.add(word)
                if len(path) < depth - 1:
                    work += [path + (k,) for k in range(len(run.choices()))]
                run.close()
            self.assertEqual(merged, tree)
        self.assertGreater(compared, 15)

    def test_queue_counts_are_kept_when_needed(self):
        def program(join):
            async def scenario(w):
                queue = asyncio.Queue(1)

                async def consumer():
                    while True:
                        await queue.get()
                        if join:
                            queue.task_done()

                async with asyncio.TaskGroup() as group:
                    group.create_task(consumer())
                    while True:
                        await aio.io()
                        await queue.put(0)
                        if join:
                            await queue.join()

            return scenario

        for join in (False, True):
            p = aio.Program(
                program(join), merge=True, ignore_queue_counts=not join, max_states=500
            )
            self.assertTrue(p.complete)
            self.assertEqual(p.queue_counts, join)
            p.audit(walks=5)


class Checks(unittest.TestCase):
    def test_lost_update_and_replay(self):
        async def scenario(w):
            async def deposit():
                before = w.balance
                await aio.io()
                w.balance = before + 1

            await asyncio.gather(deposit(), deposit())
            assert w.balance == 2, "lost update"

        def setup():
            return aio.World(balance=0)

        with self.assertRaisesRegex(aio.Failure, "lost update") as caught:
            aio.verify(scenario, setup=setup)
        token = caught.exception.report[aio.CRASH].token
        with self.assertRaisesRegex(AssertionError, "lost update"):
            aio.replay(scenario, token, setup=setup)

    def test_deadlock_names_waiting_lines(self):
        async def scenario(w):
            a, b = asyncio.Lock(), asyncio.Lock()

            async def both(x, y):
                async with x:
                    await aio.io()
                    async with y:
                        pass

            await asyncio.gather(both(a, b), both(b, a))

        result = aio.check(scenario)[aio.DEADLOCK]
        self.assertEqual(result.verdict, "Violated")
        self.assertIn("both#2 waits at test_aio.py", result.text)

    def test_starvation_needs_no_step_limit(self):
        def program(fair):
            async def scenario(w):
                free, waiting = [True], []

                async def acquire():
                    # The unfair version lets a running task barge in.
                    while not free[0] or (fair and waiting):
                        turn = asyncio.get_running_loop().create_future()
                        waiting.append(turn)
                        await turn
                        if fair:
                            break
                    free[0] = False

                def release():
                    free[0] = True
                    if waiting:
                        waiting.pop(0).set_result(None)

                async def client(i):
                    while True:
                        await acquire()
                        w.holder = i
                        await aio.io()
                        release()

                await asyncio.gather(client(1), client(2))

            return scenario

        served = sr.ltl(
            "client 2 keeps being served",
            sr.atom("holds", lambda w: w.holder == 2).eventually().always(),
        )

        def world():
            return aio.World(holder=0)

        bad = aio.check(program(False), served, setup=world, merge=True)
        self.assertTrue(bad.complete)
        self.assertEqual(bad[served.name].verdict, "Violated")
        self.assertIn("repeats forever", bad[served.name].text)
        self.assertTrue(aio.check(program(True), served, setup=world, merge=True).ok)

    def test_lossy_link_with_and_without_fairness(self):
        done = sr.atom("done", lambda w: w.done)
        props = [
            sr.ltl("arrives", done.eventually()),
            sr.always_reachable("can arrive", lambda w: w.done),
        ]
        for fair, verdict in (((), "Violated"), (("ok",), "Verified")):

            async def scenario(w):
                while await aio.choose("lost", "ok", fair=fair) != "ok":
                    pass
                w.done = True

            r = aio.check(
                scenario, *props, setup=lambda: aio.World(done=False), merge=True
            )
            self.assertEqual(r["arrives"].verdict, verdict)
            self.assertEqual(r["can arrive"].verdict, "Verified")

    def test_incomplete_never_verifies(self):
        async def scenario(w):
            while True:
                w.n += 1
                await aio.io()

        p = sr.invariant("small", lambda w: w.n < 10**9)
        q = sr.invariant("tiny", lambda w: w.n < 5)
        r = aio.check(scenario, p, q, setup=lambda: aio.World(n=0), max_states=60)
        self.assertFalse(r.complete or r.ok)
        self.assertEqual(r["small"].verdict, "Inconclusive")
        self.assertEqual(r["tiny"].verdict, "Violated")

    def test_threads_and_timeouts(self):
        async def scenario(w):
            try:
                async with asyncio.timeout(5):
                    w.value = await asyncio.to_thread(lambda: 3)
            except TimeoutError:
                w.value = "late"

        r = aio.check(
            scenario,
            sr.reachable("in time", lambda w: w.value == 3),
            sr.reachable("late", lambda w: w.value == "late"),
            setup=lambda: aio.World(value=None),
        )
        self.assertTrue(r.ok, r)

    def test_rejected_programs(self):
        async def rolls(w):
            random.random()

        async def connects(w):
            await asyncio.open_connection("localhost", 1)

        for scenario in (rolls, connects):
            with self.assertRaises(aio.Unsupported):
                aio.check(scenario)
        leak = []

        async def leaky(w):
            leak.append(1)
            await aio.io()
            await aio.choose(1, 2)

        with self.assertRaises(aio.NonDeterministic):
            aio.check(leaky, merge=True)

    def test_equal_labels_in_different_tasks_are_separate(self):
        async def scenario(w):
            async def client(name):
                while True:
                    w.active = name
                    await aio.io("query")

            await asyncio.gather(client("a"), client("b"))

        often = sr.atom("b", lambda w: w.active == "b").eventually().always()
        aio.verify(
            scenario, sr.ltl("b", often), setup=lambda: aio.World(active=""), merge=True
        )

    def test_outer_timeout_fires_despite_inner_sleeps(self):
        async def scenario(w):
            try:
                async with asyncio.timeout(10):
                    while True:
                        await asyncio.sleep(1)
            except TimeoutError:
                w.stopped = True

        stopped = sr.atom("stopped", lambda w: w.stopped).eventually()
        aio.verify(
            scenario,
            sr.ltl("s", stopped),
            setup=lambda: aio.World(stopped=False),
            merge=True,
        )

    def test_endless_server_reuses_task_names(self):
        async def scenario(w):
            async def handler():
                await aio.io("reply")

            async with asyncio.TaskGroup() as group:
                while True:
                    await aio.io("request")
                    if len(group._tasks) < 2:
                        group.create_task(handler())

        self.assertTrue(aio.check(scenario, merge=True).complete)


class State(unittest.TestCase):
    def key(self, *roots):
        return Fingerprint(object(), {}).digest(*roots)

    def test_sharing_and_order(self):
        a, b = [], []
        self.assertNotEqual(self.key([a, a]), self.key([a, b]))
        self.assertEqual(self.key({3, 1, 2}), self.key({2, 3, 1}))
        self.assertNotEqual(self.key({1: 0, 2: 0}), self.key({2: 0, 1: 0}))
        self.assertNotEqual(self.key(1), self.key(True))
        self.assertNotEqual(self.key(["a", "b"]), self.key(["ab"]))
        self.assertNotEqual(self.key("a\0str:'b'"), self.key("a"))

    def test_hidden_places(self):
        @types.coroutine
        def pause():
            yield

        async def on_stack(n):
            return n + (await pause() or 0)

        async def loops(items):
            for _ in items:
                await pause()

        def suspended(coro, sends=1):
            for _ in range(sends):
                coro.send(None)
            return coro

        def key(coro):
            result = self.key(coro)
            coro.close()
            return result

        async def computed(n):
            return (n * 1000) + (await pause() or 0)

        async def twice():
            await pause()
            await pause()

        # Only the program counter tells these apart.
        self.assertNotEqual(key(suspended(twice(), 1)), key(suspended(twice(), 2)))
        # Only the evaluation stack tells these apart.
        self.assertNotEqual(key(suspended(computed(1))), key(suspended(computed(2))))
        self.assertEqual(key(suspended(on_stack(1))), key(suspended(on_stack(1))))
        for items in ([0, 0, 0], (0, 0, 0), {5: 0, 6: 0, 7: 0}, range(3)):
            self.assertNotEqual(
                key(suspended(loops(items), 1)), key(suspended(loops(items), 2))
            )

        class Slots:
            __slots__ = ("x",)

        class Hides:
            def __getstate__(self):
                return None

        class Items(list):
            pass

        for make in (Slots, Hides, Items, aio.World):
            p, q = make(), make()
            if make is Items:
                q.append(1)
            else:
                p.x, q.x = 1, 2
            self.assertNotEqual(self.key(p), self.key(q), make)
        p, q = collections.deque([1]), collections.deque([1], 3)
        self.assertNotEqual(self.key(p), self.key(q))

        def counter(n):
            return lambda: n

        self.assertNotEqual(self.key(counter(1)), self.key(counter(2)))

    def test_unreadable_state_is_an_error(self):
        with self.assertRaises(aio.Unsupported):
            self.key(memoryview(b"x"))
        fp = Fingerprint(object(), {memoryview: bytes})
        self.assertTrue(fp.digest(memoryview(b"x")))


SHAPES = {
    "F": lambda p, q: p.eventually(),
    "G": lambda p, q: p.always(),
    "GF": lambda p, q: p.eventually().always(),
    "FG": lambda p, q: p.always().eventually(),
    "leads": lambda p, q: p.leads_to(q),
    "leads2": lambda p, q: p.implies((~q).eventually()).always(),
}


@unittest.skipUnless(shutil.which("stateright-engine"), "engines are not on PATH")
class Engines(unittest.TestCase):
    def test_random_graphs_agree(self):
        """The built-in search against Stateright-TL on 600 graphs."""
        rng, seen = random.Random(3), collections.Counter()
        for _ in range(600):
            n = rng.randint(1, 6)
            names = "abcd"
            rows = [
                [
                    aio.Edge(rng.choice(names), (), rng.randrange(n))
                    for _ in range(rng.choice([0, 1, 1, 2, 2, 3]))
                ]
                for _ in range(n)
            ]
            classes = {
                str(k): frozenset(rng.sample(names, rng.randint(1, 2)))
                for k in range(rng.randint(0, 3))
            }
            bits = [[rng.random() < 0.4 for _ in range(n)] for _ in range(2)]
            p, q = (sr.atom(s, lambda i, b=b: b[i]) for s, b in zip("pq", bits))
            truth = {p: bits[0], q: bits[1]}
            fair = [
                sr.strong(sr.step(k, lambda i, a, j, c=c: a in c))
                for k, c in classes.items()
            ]
            search = Search(rows, truth, classes)
            shapes = {k: f(p, q) for k, f in SHAPES.items()}
            model = sr.Model([0], lambda i: [(e.action, e.to) for e in rows[i]])
            report = model.check(*(sr.ltl(k, f, *fair) for k, f in shapes.items()))
            for r, (k, f) in zip(report.results, shapes.items()):
                prop = sr.ltl(k, f)
                self.assertTrue(search.supports(prop))
                found = search.run(prop)
                self.assertEqual(found is not None, r.verdict == "Violated", k)
                seen[k, r.verdict] += 1
                if found:
                    self.confirm(rows, classes, bits, k, *found)
        self.assertTrue(
            all(seen[k, v] > 30 for k in SHAPES for v in ("Verified", "Violated")), seen
        )

    def confirm(self, rows, classes, bits, kind, prefix, cycle):
        """Judge a counterexample directly from the definitions."""
        i, states, actions = 0, [0], []
        for k in prefix + cycle:
            if k < 0:
                self.assertEqual(rows[i], [])
                actions.append(None)
            else:
                actions.append(rows[i][k].action)
                i = rows[i][k].to
            states.append(i)
        self.assertTrue(cycle)
        turn = len(prefix)
        self.assertEqual(states[turn], states[-1])
        around, taken = set(states[turn:]), set(actions[turn:])
        for c in classes.values():
            on = any(e.action in c for s in around for e in rows[s])
            self.assertTrue(not on or taken & c)
        p, q = bits
        if kind == "leads2":
            q = [not x for x in q]
        word = states[:-1]
        if kind == "F":
            self.assertFalse(any(p[s] for s in word))
        elif kind == "G":
            self.assertFalse(all(p[s] for s in word))
        elif kind == "GF":
            self.assertFalse(any(p[s] for s in around))
        elif kind == "FG":
            self.assertFalse(all(p[s] for s in around))
        else:
            self.assertTrue(
                any(
                    p[s] and not any(q[t] for t in word[k:] + states[turn:])
                    for k, s in enumerate(word)
                )
            )

    def test_random_programs_agree(self):
        rng = random.Random(21)
        props = [
            sr.ltl("F", last(1).eventually()),
            sr.ltl("GF", last(0).eventually().always()),
            sr.ltl("leads", last(0).leads_to(last(1))),
            sr.always_reachable("recover", lambda w: w.last == 1),
        ]
        verdicts = collections.Counter()
        for _ in range(40):
            p = aio.Program(
                random_program(rng),
                *props,
                setup=Log,
                merge=True,
                ignore_queue_counts=True,
                max_states=800,
            )
            if not p.complete:
                continue
            answers = [
                [r.verdict for r in p.check(b).results]
                for b in ("builtin", "stateright-tl", "stateright")
            ]
            for a in answers[1:]:
                self.assertEqual([v for v in a], answers[0])
            verdicts.update(answers[0])
        self.assertGreater(min(verdicts["Verified"], verdicts["Violated"]), 20)

    def test_full_ltl_and_ctlstar_on_a_program(self):
        async def scenario(w):
            while True:
                w.up = await aio.choose(True, False, label="link")

        up = sr.atom("up", lambda w: w.up)
        report = aio.check(
            scenario,
            sr.ltl("nested", (up.next().until(~up)).eventually()),
            sr.ctlstar("can recover", up.eventually().exists().always().forall()),
            setup=lambda: aio.World(up=True),
            merge=True,
        )
        self.assertEqual(report.backend, "stateright-tl")
        self.assertEqual(report["can recover"].verdict, "Verified")


if __name__ == "__main__":
    unittest.main()
