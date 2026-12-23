"""Exercise the standard channel queries with Rattle as the transition provider."""
from pathlib import Path
import os
import sys
import runpy

from model import machine
import stateright as sr

here = Path(__file__).resolve().parent
properties = runpy.run_path(str(here.parent / "python/channel.py"))["properties"]


def run(backend="stateright-tl", mode="Terminal", packets="1", bound="0"):
    n = int(packets)
    with machine(here / "channel.rt", n,
                 compiler=os.environ.get("RATTLE_COMPILER", "unproved")) as raw:
        # Reuse the reference predicates, which consume one integer.
        def scalar(snapshot):
            (count,) = snapshot
            return count

        def expand(count):
            return [(name, scalar(target)) for name, target in raw.next((count,))]

        model = sr.Model([scalar(s) for s in raw.initial], expand)
        report = model.check(*properties(n), backend=backend, mode=mode,
                             limits={"states": int(bound)}, timeout=30)
        stats = report.complete
        print(report.backend, *((stats.states, stats.edges, stats.depth) if stats else (0, 0, 0)))
        for result in report.results:
            if result.trace:
                model.replay(result.trace, mode)
            print(result.name, result.verdict, result.reason)


if __name__ == "__main__":
    run(*sys.argv[1:])
