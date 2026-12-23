"""Check asyncio.Semaphore as shipped in old CPython releases.

    python3 python/asyncio_history.py [DIRECTORY]

Downloads two small files per release from the python/cpython repository, or
reads DIRECTORY/<tag>/Lib/asyncio/ from local checkouts. Then the same two
scenarios run against each version and against the running interpreter.

* 3.10.2 lets a looping task starve another one forever (bpo-45997).
* 3.10.4 fixes that but can lose the semaphore if a waiter is cancelled just
  after it was woken (gh-90155).
"""

import asyncio
import sys
import types
import urllib.request
from pathlib import Path

import stateright as sr
from stateright import aio

URL = "https://raw.githubusercontent.com/python/cpython/{}/Lib/asyncio/{}.py"


def semaphore(tag, directory):
    """Load one release's class with the helper module of that release."""
    modules = {}
    for name in ("mixins", "locks"):
        if directory:
            path = str(Path(directory, tag, "Lib", "asyncio", f"{name}.py"))
            source = Path(path).read_text()
        else:
            path = URL.format(tag, name)
            with urllib.request.urlopen(path, timeout=30) as response:
                source = response.read().decode()
        module = types.ModuleType(f"asyncio.{name}_{tag}")
        module.__package__ = "asyncio"
        vars(module).update(modules)
        source = source.replace("from . import mixins\n", "\n")
        exec(compile(source, path, "exec"), vars(module))
        modules[name] = module
    return modules["locks"].Semaphore


def looping(Semaphore):
    async def scenario(w):
        sem = Semaphore(1)

        async def client(i):
            while True:
                async with sem:
                    w.holder = i
                    await aio.io()

        await asyncio.gather(client(1), client(2))

    return scenario


def cancelled(Semaphore):
    async def scenario(w):
        sem = Semaphore(1)

        async def holder():
            async with sem:
                await aio.io()

        async def impatient():
            try:
                async with asyncio.timeout(1):
                    async with sem:
                        pass
            except TimeoutError:
                pass

        await asyncio.gather(holder(), impatient())
        await sem.acquire()  # Everyone has released it.

    return scenario


def main(directory=None):
    second = sr.atom("client 2 holds it", lambda w: w.holder == 2)
    served = sr.ltl("client 2 is served again and again", second.eventually().always())
    outcomes = {}
    for tag in ("v3.10.2", "v3.10.4", "current"):
        cls = asyncio.Semaphore if tag == "current" else semaphore(tag, directory)
        reports = (
            aio.check(
                looping(cls), served, merge=True, setup=lambda: aio.World(holder=0)
            ),
            aio.check(cancelled(cls)),
        )
        outcomes[tag] = tuple(r.ok for r in reports)
        for title, report in zip(("two looping clients", "a timeout"), reports):
            print(f"\n=== {tag}, {title}\n{report}")
    assert outcomes == {
        "v3.10.2": (False, True),
        "v3.10.4": (True, False),
        "current": (True, True),
    }, outcomes


if __name__ == "__main__":
    main(*sys.argv[1:])
