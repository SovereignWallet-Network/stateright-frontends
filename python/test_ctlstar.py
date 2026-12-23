import unittest

import stateright as sr


class BranchingTime(unittest.TestCase):
    def setUp(self):
        def actions(done):
            if not done:
                yield "wait", False
                yield "recover", True

        self.model = sr.Model([False], actions)
        self.p = sr.atom("done", bool)
        self.can_recover = self.p.eventually().exists().always().forall()

    def test_mixed_queries(self):
        for mode in ("Terminal", "Tlc"):
            r = self.model.check(
                sr.ctlstar("AG EF", self.can_recover),
                sr.ctlstar("AF", self.p.eventually().forall()),
                sr.ctlstar("E GF", self.p.eventually().always().exists()),
                sr.ctlstar("E G !p", (~self.p).always().exists()),
                sr.ctlstar("choice", ~self.p & self.p.next().exists()),
                sr.always_reachable("recovery", bool),
                sr.ltl("linear", self.p.eventually()),
                mode=mode,
            )
            self.assertEqual(
                [x.verdict for x in r.results],
                ["Verified", "Violated", "Verified", "Verified", "Verified",
                 "Verified", "Violated"],
            )
            self.assertEqual(r.results[1].trace, sr.Trace(False, (), ()))
            self.assertTrue(r.results[-1].trace.cycle)

    def test_multiple_initials_and_limits(self):
        model = sr.Model([True, False], lambda _: [])
        q = sr.ctlstar("initially done", self.p)
        r = model.check(q)
        self.assertEqual(r.results[0].verdict, "Violated")
        self.assertEqual(r.results[0].trace, sr.Trace(False, (), ()))
        self.assertEqual(
            model.check(q, limits={"states": 1}).results[0].verdict,
            "Inconclusive",
        )

    def test_unsupported_backend(self):
        q = sr.ctlstar("recovery", self.can_recover)
        direct = sr.always_reachable("direct", bool)
        for backend in ("stateright", "both"):
            r = self.model.check(q, direct, backend=backend)
            self.assertEqual(
                [x.verdict for x in r.results], ["Inconclusive", "Verified"]
            )

    def test_fairness(self):
        recover = sr.step("recover", lambda s, a, t: a == "recover")
        wait = sr.step("wait", lambda s, a, t: a == "wait")
        certain = self.p.eventually().forall()
        r = self.model.check(
            sr.ctlstar("unfair", certain),
            sr.ctlstar("fair", certain, sr.weak(recover)),
            sr.ctlstar("nested", certain.always().forall(), sr.strong(recover)),
            sr.ctlstar("irrelevant", certain, sr.weak(wait)),
            sr.ctlstar("existential", (~self.p).always().exists(), sr.weak(recover)),
        )
        self.assertEqual(
            [x.verdict for x in r.results],
            ["Violated", "Verified", "Verified", "Violated", "Violated"],
        )
        # Only a refuted universal claim has a path, and only under fairness.
        self.assertEqual(r.results[0].trace, sr.Trace(False, (), ()))
        path = r.results[3].trace
        self.assertEqual({h.action for h in path.cycle}, {"wait"})
        self.model.replay(path)
        self.assertEqual(r.results[4].trace, sr.Trace(False, (), ()))
        both = self.model.check(
            sr.ctlstar("fair", certain, sr.weak(recover)), backend="both"
        )
        self.assertEqual(both.results[0].verdict, "Inconclusive")

    def test_malformed(self):
        step = sr.step("wait", lambda s, a, t: a == "wait")
        for invalid in (
            sr.ctlstar("unbound", self.p.eventually() | self.can_recover),
            sr.ctlstar("step", step.next().forall()),
            sr.ltl("quantified", self.can_recover),
        ):
            with self.assertRaises(ValueError):
                self.model.check(invalid)
