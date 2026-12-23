import os
import unittest
from dataclasses import replace
from unittest import mock
import stateright as sr


class Checks(unittest.TestCase):
    def test_keys_parallel_and_replay(self):
        def successors(s):
            if s[0] == 0:
                yield "send Δ", [1]
                yield "send Δ", [2]

        model = sr.Model([[0], [0], [1]], successors, key=tuple)
        for b in sr.ENGINES:
            r = model.check(
                sr.reachable("found", lambda s: s == [2]),
                sr.reachable("missing", lambda s: s == [3]),
                backend=b,
            )
            self.assertEqual(r.complete, sr.Stats(3, 4, 1))
            self.assertEqual(r.results[1].verdict, "Unreachable")
            trace = r.results[0].trace
            self.assertEqual(trace.prefix[0].slot, 1)
            for bad in [
                replace(trace, start=[9]),
                replace(trace, prefix=(sr.Hop(0, "send Δ", [2]),)),
                sr.Trace([0], (), trace.prefix),
            ]:
                with self.assertRaises(ValueError):
                    model.replay(bad)

    def test_failures(self):
        prop = sr.invariant("ok", lambda s: True)

        def broken(_):
            raise ArithmeticError()

        with self.assertRaises(ArithmeticError):
            sr.Model([0], broken).check(prop)
        model = sr.Model([0], lambda _: [])
        with self.assertRaises(ValueError):
            model.check(prop, prop)
        with self.assertRaises(ValueError):
            model.check(prop, limits={"states": -1})
        with self.assertRaises(TypeError):
            model.check(sr.invariant("bad", lambda _: None))
        with self.assertRaises(sr.CheckerError):
            model.check(prop, engine="missing-checker-7fd1")
        with self.assertRaises(sr.CheckerError):
            model.check(prop, timeout=0)

    def test_one_time_failure(self):
        for backend in ("stateright", "stateright-tl"):
            for size in ("1", "4096"):
                calls = []
                error = RuntimeError("once")

                def successors(s):
                    calls.append(s)
                    if s == 2 and calls.count(2) == 1:
                        raise error
                    return [("step", s + 1)] if s < 4 else []

                m = sr.Model([0], successors)
                p = sr.invariant("ok", lambda s: True)
                with mock.patch.dict(os.environ, SR_BATCH=size):
                    with self.assertRaises(RuntimeError) as raised:
                        m.check(p, backend=backend)
                    self.assertIs(raised.exception, error)
                    self.assertEqual(calls.count(2), 1)
                    self.assertEqual(m.check(p, backend=backend).results[0].verdict, "Verified")

    def test_error_beyond_limit(self):
        # A block may reach past the state where a limit stops the search.
        def successors(s):
            if s == 6:
                raise ArithmeticError()
            return [(f"go {s}", s + 1), ("stay", s)]

        m = sr.Model([0], successors)
        p = sr.invariant("ok", lambda s: True)
        for size in ("1", "2", "3", "4096"):
            with mock.patch.dict(os.environ, SR_BATCH=size):
                for b in ("stateright", "stateright-tl"):
                    for limit in (dict(states=5), dict(depth=5), dict(edges=11)):
                        r = m.check(p, backend=b, limits=limit)
                        self.assertEqual(r.results[0].verdict, "Inconclusive")
                    with self.assertRaises(ArithmeticError):
                        m.check(p, backend=b)

    def test_limits(self):
        m = sr.Model([0], lambda s: [("step", s + 1)] if s < 3 else [])
        q = sr.ltl("eventual", sr.atom("done", lambda s: s == 3).eventually())
        for name in ("states", "edges", "depth", "product_nodes", "product_edges"):
            r = m.check(q, limits={name: 1})
            self.assertEqual(r.results[0].verdict, "Inconclusive")
            self.assertEqual(r.complete is not None, name.startswith("product"))


if __name__ == "__main__":
    unittest.main()
