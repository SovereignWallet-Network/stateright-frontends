## Stateright Frontends 0.5.0

Write verification harnesses in Go, C, C++, Java, Python or JavaScript and TypeScript. Select Stateright-TL by default, original Stateright, or compare both in one run. The [Raft case study](https://anrgusc.github.io/stateright-frontends/raft.html) exercises two versions of etcd Raft.

**Upgrade the frontend and executables together.** This release uses the `stateright/1` protocol and the `stateright-engine`, `stateright-upstream`, `stateright-both`, and `stateright-history` executables. Frontends v0.3.0 and v0.4.0 also used `stateright/1`; pre-0.3.0 adapters and recordings are incompatible. Go users should use the `stateright` package name or an explicit import alias. The library is distributed under BSD-3-Clause.

### What's new

- **Check real asyncio code.** `stateright.aio` runs existing Python async functions and explores the orders in which I/O and timers complete. It finds deadlocks, lost updates and tasks that starve forever. Common properties need no checker executable. It supports CPython 3.11 to 3.13. See the [guide](https://github.com/ANRGUSC/stateright-frontends/blob/v0.5.0/docs/asyncio.md).
- **Drive promise-based JavaScript.** Transition callbacks may return a promise, and `Model.replayAsync` replays the traces. An abort signal or timeout interrupts a callback that hangs. The [React example](https://github.com/ANRGUSC/stateright-frontends/blob/v0.5.0/examples/react/README.md) finds a stale response in a mounted component.
- **Check TLA+ specifications (experimental).** The [TLA+ frontend](https://github.com/ANRGUSC/stateright-frontends/blob/v0.5.0/tla/README.md) reads `.tla` and `.cfg` files and adds CTL* queries under the specification's own fairness. Build it from source. It is not in the ZIP archives.

Models written for v0.4.0 need no changes. The protocol and the bundled checkers are the same as in v0.4.0.

[Browse the tutorials](https://anrgusc.github.io/stateright-frontends/) · [Replay a counterexample](https://anrgusc.github.io/stateright-frontends/explorer.html)

1. Download the engine ZIP matching your platform. Check the hash in SHA256SUMS, extract all four executables together and add that directory to PATH.
2. Choose a language package. The Python wheel and npm tarball install directly. Use the POM with the Java jar. Native bundles contain source and Makefiles. Go users can fetch the go/v0.5.0 module tag.
3. Extract the documentation ZIP and open site/index.html for the searchable guide, tested examples and interactive counterexamples.

[Installation](https://github.com/ANRGUSC/stateright-frontends/blob/v0.5.0/docs/install.md) · [Test coverage](https://github.com/ANRGUSC/stateright-frontends/blob/v0.5.0/tests/README.md) · [Measurements](https://github.com/ANRGUSC/stateright-frontends/blob/v0.5.0/benchmarks/README.md)

The full verification suite runs on Linux. Native distribution jobs exercise all six clients on a two-phase commit model with and without a recovery fault. Results apply to the declared model, bounds and fairness assumptions. The included protocol examples use bounded abstractions. The Raft experiment runs two real etcd Raft versions with an explicitly modeled controller.
