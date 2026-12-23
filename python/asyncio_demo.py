"""Two clients share a resource. Is each of them served again and again?

Run with ``python3 python/asyncio_demo.py``. No engine is needed.
"""

import asyncio

import stateright as sr
from stateright import aio


def clients(polling):
    async def scenario(w):
        lock = asyncio.Lock()

        async def acquire():
            if polling:
                while lock.locked():
                    await asyncio.sleep(0.1)
            await lock.acquire()

        async def client(name):
            while True:
                await acquire()
                w.holder = name
                await aio.io("query")
                w.holder = None
                lock.release()
                await aio.io("pause")

        async with asyncio.TaskGroup() as group:
            group.create_task(client("alice"), name="alice")
            group.create_task(client("bob"), name="bob")

    return scenario


def served(name):
    holds = sr.atom(f"{name} holds it", lambda w: w.holder == name)
    return sr.ltl(f"{name} is served again and again", holds.eventually().always())


def main():
    for polling in (True, False):
        print(f"\n=== {'poll until free' if polling else 'wait in the lock'}")
        report = aio.check(
            clients(polling),
            served("alice"),
            served("bob"),
            merge=True,
            setup=lambda: aio.World(holder=None),
        )
        print(report)
        assert report.complete and report.ok != polling


if __name__ == "__main__":
    main()
