"""Replay an ordering failure, then check FIFO under both engines."""
import os
from pathlib import Path

import stateright as sr
from model import machine


def run():
    source = Path(__file__).with_suffix(".rt")
    for reverse in (1, 0):
        with machine(source, reverse, compiler=os.getenv("RATTLE_COMPILER", "unproved")) as m:
            for backend in ("stateright", "stateright-tl"):
                report = m.check(
                    sr.invariant("ordered", lambda s: s[4] == 1),
                    sr.reachable("full", lambda s: s[3] != 0),
                    sr.reachable("drained", lambda s: s[1] == 3),
                    backend=backend,
                    timeout=30,
                )
                result, full, drained = report.results
                assert report.complete is not None
                assert full.verdict == drained.verdict == "Witness"
                assert result.verdict == ("Violated" if reverse else "Verified")
                print(backend, "newest-first" if reverse else "FIFO", result.verdict)
                if reverse:
                    m.replay(result.trace, report.mode)
                    assert result.trace.prefix[-1].to[4] == 0
                    for step in result.trace.prefix:
                        print(" ", step.action, step.to)


if __name__ == "__main__":
    run()
