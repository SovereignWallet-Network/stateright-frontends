# Stateright Frontends

[![Frontend verification](https://github.com/ANRGUSC/stateright-frontends/actions/workflows/ci.yml/badge.svg)](https://github.com/ANRGUSC/stateright-frontends/actions/workflows/ci.yml) [![Rattle conformance](https://github.com/ANRGUSC/stateright-frontends/actions/workflows/rattle.yml/badge.svg)](https://github.com/ANRGUSC/stateright-frontends/actions/workflows/rattle.yml)

Write a finite-state verification harness in your own language. Keep the implementation, state snapshots, failure choices, predicates and fairness assumptions in that language. Choose [Stateright](https://github.com/stateright/stateright/tree/82a0b9433b314999f80e02574ff8bef6229533e8) or [Stateright-TL](https://github.com/ANRGUSC/stateright-tl/tree/745fecb263f17a43e65a6902ce5256d5dda312f0) for exploration and verification. Both return concrete, replayable paths and cycles.

**[Documentation and interactive tutorials](https://anrgusc.github.io/stateright-frontends/) · [Installation](docs/install.md) · [Modeling guide](docs/guide.md) · [Replay a failure](docs/replay.md) · [Labs and Rattle examples](docs/) · [Downloads](https://github.com/ANRGUSC/stateright-frontends/releases/latest)**

Read the [Go](https://anrgusc.github.io/stateright-frontends/go.html), [C](https://anrgusc.github.io/stateright-frontends/c.html), [C++](https://anrgusc.github.io/stateright-frontends/cpp.html), [Java](https://anrgusc.github.io/stateright-frontends/java.html), [Python](https://anrgusc.github.io/stateright-frontends/python.html), [JavaScript and TypeScript](https://anrgusc.github.io/stateright-frontends/javascript.html), or [Rattle](https://anrgusc.github.io/stateright-frontends/rattle.html) guide. Explore the [mixed-version Raft case study](https://anrgusc.github.io/stateright-frontends/raft.html) or [step through a counterexample](https://anrgusc.github.io/stateright-frontends/explorer.html). See how model checking found a [lost server answer in a proved HTTP/1.1 engine](rattle/case-studies/rattle-http1/README.md).

The nine general-purpose client libraries include Go, C, C++, Java, Python, JavaScript/TypeScript, C#, Swift and Kotlin. The [experimental Rattle frontend](rattle/README.md) runs explicit Rattle transition functions as native workers through the Python client and supports both checkers. Use the official `rattle build --unproved` compiler or the optional [rattlec](https://github.com/ANRGUSC/rattlec) guarded preview. Neither mode produces a Rattle proof.

## Python: check real asyncio code, without a model

Point `stateright.aio` at existing async functions. It explores simulated I/O and timer completions. Finite scenarios use an unmerged tree by default. For endless scenarios, optional state merging assumes that matching fingerprints preserve behavior. Common properties need only Python.

```python
served = sr.ltl("bob is served again and again", bob_holds_lock.eventually().always())
aio.verify(scenario, served, merge=True)     # In any test. Fails with a loop that repeats forever.
```

It finds two bugs that shipped in CPython's own `asyncio.Semaphore`, a starvation in 3.10.2 after exploring 9 states and a deadlock in 3.10.4. [Start here](docs/asyncio.md), or run `python3 python/asyncio_demo.py` from a checkout.

Already have a TLA+ specification? The [experimental TLA+ frontend](tla/README.md) checks it with Stateright-TL as it stands. It adds branching-time queries that TLC cannot express, such as whether recovery always remains possible.

## Start with one library

From a checkout, install either or both checker executables with Rust 1.90, Cargo and Git. These commands install locally into Cargo's bin directory.

```sh
git clone https://github.com/ANRGUSC/stateright-frontends.git
cd stateright-frontends
cargo install --locked --path engine             # stateright-engine (TL), stateright-both, stateright-history
cargo install --locked --path engine-upstream    # stateright-upstream
export PATH="$HOME/.cargo/bin:$PATH"
```

Alternatively, run `make engines` and put `$PWD/engine/target/release` and `$PWD/engine-upstream/target/release` on PATH. Each library has its own installation and examples. The source packages below can be used directly from this checkout.

| Library | Requirements | Installation or use | Lossy channel example |
|---|---|---|---|
| [Go](go/) | Go 1.23+ | Import `github.com/ANRGUSC/stateright-frontends/go` as `sr` | [Go](go/examples/channel/main.go) |
| [C](c/) | C11, json-c | `make -C c install PREFIX="$HOME/.local"` | [C](c/channel.c) |
| [C++](cpp/) | C++17, C11, json-c | `make -C cpp install PREFIX="$HOME/.local"` includes native library | [C++](cpp/channel.cpp) |
| [Java](java/) | JDK 17+, Maven | `mvn -f java/pom.xml install` | [Java](java/Channel.java) |
| [Python](python/) | Python 3.10+ | `python3 -m pip install ./python` in a virtual environment | [Python](python/channel.py) |
| [JavaScript and TypeScript](javascript/) | Node 18+, ESM | `npm install ./javascript` | [JavaScript](javascript/channel.js) and [typed retry](javascript/retry.ts) |
| [C#](csharp/) | .NET SDK 8+ | `dotnet add reference csharp/Stateright/Stateright.csproj` | [C#](csharp/Channel/Program.cs) |
| [Swift](swift/) | Swift 5.9+ on macOS or Linux | `.package(path: "swift")` in a SwiftPM manifest | [Swift](swift/Examples/Channel/main.swift) |
| [Kotlin](kotlin/) | JDK 17+, Maven, the Java library | `mvn -f kotlin/pom.xml install` after the Java install | [Kotlin](kotlin/Channel.kt) |
| [Rattle (experimental)](rattle/) | Linux x86-64, Python 3.11+, official Rattle or rattlec | [Prepare the compiler and set up the worker](rattle/README.md) | [Rattle](rattle/channel.rt) and [driver](rattle/channel.py) |

For example, with the Python package and TL executable installed, a sender can drop the same packet forever. Weak fairness rules this out if delivery stays enabled.

```python
import stateright as sr

sender = sr.Model([False], lambda done: [] if done else [
    ("lose", False), ("deliver", True)
])
done = sr.atom("received", lambda s: s)
send = sr.step("delivery", lambda s, a, t: a == "deliver")
report = sender.check(
    sr.invariant("delivery is final", lambda s: not s or not sender.next(s)),
    sr.ltl("always arrives", done.eventually()),
    sr.ltl("fair delivery", done.eventually(), sr.weak(send)),
    backend="stateright-tl",
)
for result in report.results:
    print(result.name, result.verdict, result.reason)
    if result.trace is not None:
        sender.replay(result.trace, report.mode)
        print(result.trace.prefix, result.trace.cycle)
```

The three verdicts are **Verified**, **Violated** (repeat `lose`) and **Verified**. Change the backend to `stateright` to run the same queries upstream.

## Model checking a Rattle program

Follow the [Rattle quick start](rattle/README.md) to prepare the official compiler and both engines. From the repository root, with the engines on `PATH`:

```sh
export PYTHONPATH="$PWD/python"
python3 rattle/channel.py stateright-tl Terminal 4 0
python3 rattle/channel.py stateright Terminal 4 0
python3 rattle/mailbox.py
```

The lossy channel exposes nine reachable states and thirteen completed edges in Terminal mode. Strong fairness forces eventual delivery in that finite model. The mailbox deliberately takes the newest queued message first, allowing message 2 to arrive before message 1. Both engines replay the ordering violation and check the FIFO variant.

To exercise contracts during exploration, install [rattlec](https://github.com/ANRGUSC/rattlec) and select `RATTLE_COMPILER=guarded`. A supported precondition failure stops exploration before the invalid successor is accepted. Use `python3 rattle/compare_guards.py` with both compilers prepared for a comparison. The worker must explicitly describe its finite states and successor choices. The frontend does not extract arbitrary Rattle programs or prove their contracts.

## Faults, histories and branching time

All nine general-purpose clients (and the Python client used by the Rattle adapter) can ask whether one execution visits two checkpoints infinitely often while a route to recovery remains open at every step. In CTL* this is `E (GF a ∧ GF b ∧ G EF recovered)`. The two progress requirements share a path. Each recovery check can choose its own future. Except in C#, Swift and Kotlin, fairness assumptions can be added, which restricts every quantifier to fair paths. For example, `AG EF A GF decided` asks whether the system can always reach a point after which progress is inevitable. Use the TL backend and build matching engines from this revision.

- [Choose a contract, faults and observations](docs/discovery.md) and [inject bounded failures](docs/faults.md).
- [Run competing Raft elections and reads](go/examples/raftfaults/README.md) or [crash and retry prepare/vote](examples/prepare-vote/README.md).
- [Find a stale response in a React component](examples/react/README.md) with the JavaScript client.
- [Export histories](docs/histories.md) from recordings or Property Scout graphs and check register, session and isolation guarantees.
- [Audit symmetry and write CTL* queries in Python](python/README.md). Use the direct recovery query for a replayable path into a trap. General CTL* failures identify a failing initial state, and under fairness may add a path.

## Select a backend

**Stateright-TL is the library default.** Change one option to use original Stateright or run both on the same model. The lab drivers explicitly default to comparison mode. For Go, an executable override or SR_ENGINE can override automatic selection when no backend is specified.

| Language | TL | Upstream | Compare |
|---|---|---|---|
| Go | `sr.TL` | `sr.Upstream` | `sr.Both` in `sr.Options.Backend` |
| C and C++ | `SR_TL` | `SR_UPSTREAM` | `SR_BOTH` in `sr_options.backend` |
| Java | `Backend.TL` | `Backend.UPSTREAM` | `new Options(Backend.BOTH)` |
| Python | `backend="stateright-tl"` | `backend="stateright"` | `backend="both"` |
| JavaScript and TypeScript | `{backend: "stateright-tl"}` | `{backend: "stateright"}` | `{backend: "both"}` |
| C# | `Backend.TL` | `Backend.Upstream` | `new Options { Backend = Backend.Both }` |
| Swift | `.tl` | `.upstream` | `Options(backend: .both)` |
| Kotlin | `Backend.TL` | `Backend.UPSTREAM` | `check(Backend.BOTH) { … }` |
| Rattle | Python `model.check(..., backend="stateright-tl")` | `backend="stateright"` | `backend="both"` through the Python API |

Install all three executables for comparison. A disagreement between decisive verdicts, different graph statistics or a changed successor row fails the run. A query unsupported by one backend yields Inconclusive with both answers. The dual report uses TL traces for agreed results. The separate reports are available by recording a comparison.

```sh
python3 python/lab.py delivery stateright-tl 0
python3 python/lab.py delivery stateright 0
SR_RECORD=commit.json python3 python/lab.py commit both 1
python3 tools/inspect_trace.py commit.json --html replay.html --dot model.dot
SR_REPLAY=commit.json python3 python/lab.py commit both 1
```

## What each backend can establish

| Property | Upstream | TL |
|---|---|---|
| State invariant, existential reachability | Yes | Yes |
| Recovery from every state, CTL AG EF p | Yes | Yes |
| Nested CTL and CTL* through the ctlstar query, state predicates only | Inconclusive | Yes, with optional fairness over real transitions |
| F p, G p, GF p, FG p, G(p → F q) for Boolean state predicates | Yes | Yes |
| General LTL including X, U, W, R and transition atoms | Inconclusive outside the supported fragment | Yes |
| Weak and strong fairness on classes of real transitions | Up to 16 classes per LTL query | Yes |
| State, completed-edge and depth bounds | Yes | Yes |
| LTL and CTL* product node and edge bounds | No product is built | Yes |

There is no automatic fallback. An unsupported query returns **Inconclusive** with a reason. A graph bound stops exploration and makes every query inconclusive. A product bound can affect one TL formula while leaving other results intact. Zero disables a bound in the public APIs. `complete` is absent on incomplete exploration. Inspect each result even when the graph is complete. The [upstream notes](engine-upstream/README.md) detail the reductions and coverage check.

- **Verified** and **Violated** answer universal queries. **Witness** and **Unreachable** answer existential reachability. A witness establishes possibility. An invariant violation needs only a finite prefix. A temporal violation includes a nonempty cycle that can repeat forever.
- Replay starts from a declared initial state, re-runs transitions and checks the slot, action, target, synthetic steps and cycle closure. Replay checks the execution. Re-run verification to establish a verdict after changing properties or fairness.
- **Terminal** adds a stutter only at dead ends. **Tlc** adds one everywhere. Explicit self-loops always remain. Synthetic steps have slot −1 and an empty label and satisfy no user step predicate.
- A fairness class is enabled when any matching outgoing edge exists. Weak fairness requires progress on continuous enablement. Strong fairness requires progress on infinitely repeated enablement. These are assumptions local to a query. Use separate classes to exclude starvation of individual nodes.

## Design the harness

List all possible initial states. Return every enabled transition in stable order. Represent packet loss, timer expiry, crashes, partitions, restarts, damaged storage and workload choices as explicit transitions. Return an empty list only for a genuine dead end. Raise an exception or use your language's error return if simulation fails.

Keep snapshots immutable and equality exact. Include queued messages, durable and volatile state, timers, fault budgets and outstanding requests whenever they affect future behavior. Two states may share a key only when indistinguishable for future transitions, properties and fairness. A lossy key can hide violations. For private implementation state, the [Raft workers](go/examples/raft/worker/) reconstruct each node from its boot image and input history.

One check uses one child process and a batch of properties. A [versioned protocol](PROTOCOL.md) carries state IDs, actions and proposition valuations in blocks of up to 4,096 states. State interning stays in the library. The upstream adapter freezes the graph and runs native BFS per supported query. TL reuses its explored graph and independently evaluates violating cycles. Both request rows again during replay. The harness must define scheduling and the finite abstraction explicitly. The tools do not extract states or interleavings from arbitrary live code.

Use small bounds first. The client retains snapshots and the checker retains its graph. A TL product can be much larger. Set `SR_TIMEOUT_MS` to a positive integer to cap the engine's lifetime. The engine exits with status 124 on expiry. Startup errors, invalid messages, callback failures and abnormal exits are errors. A running host callback needs its own deadline. Only run trusted executables and harnesses.

## Reproduce the tests

Use Linux with Rust 1.90 (Clippy and rustfmt), Go 1.23+, GCC and G++, libjson-c-dev, Java 17+, Python 3.10+, Node 22.2+, zlib headers, TypeScript 5.9, a .NET SDK, Swift 5.9+, kotlinc, curl and Make. The full install check also uses Maven, npm and pip. The [workflow](.github/workflows/ci.yml) records a complete setup. Make downloads a checksum-pinned Gson jar or accepts `GSON=/absolute/path/to/gson.jar`.

| Command | Evidence |
|---|---|
| `make retry`, `make retry-upstream` | Minimal loss cycle and weak fairness in Go |
| `make demo`, `make demo-upstream` | Three real etcd Raft voters, two worker versions, three upgrade scenarios |
| `make compare` | 512 three-vertex graphs × two completion modes × eleven common properties and 21 paired Raft verdicts |
| `make conformance` | All nine clients × both checkers, two modes, exact and exhausted bounds, invalid peer tests |
| `make unit`, `make sanitize` | Client regressions, TypeScript compilation, ASan and UBSan on C and C++ |
| `make react` | Stale-response race and its fix in a mounted React component, on both checkers (needs npm) |
| `make ci` | Go and Raft tests, comparisons, client suites, sanitizers, vet, formatting and Clippy |
| `make verify` | Full Linux gate including CI, 30,720 cross-language graph pairs, 10,000 seeded graphs, 64 TLC cases and malformed inputs |
| `make lessons` | Eight protocols and eight injected faults per frontend |
| `make scale` | Both engines on trees of 1,000 to 1,000,000 states with native Rust controls |
| `make benchmark` | Cold-process wall time and sampled memory for the 18 general-purpose client/backend combinations |

The channel example encodes a batch of N packets. State i ≥ 0 counts successful deliveries. A loss enters −i−1, where a retry returns to i. Delivery is enabled on alternate steps of this cycle. Under Terminal completion, weak fairness still permits perpetual loss while strong fairness forces completion. Under Tlc completion, a run can stutter forever in backoff. This distinction is tested independently in each of the six client libraries and in the Rattle channel conformance suite. See [validation and extending the suite](tests/README.md) and [benchmark methodology](benchmarks/README.md).

For Rattle, run `python3 rattle/check.py` and `python3 rattle/mailbox.py` after following the Rattle setup. The dedicated [Rattle CI workflow](.github/workflows/rattle.yml) runs 156 channel verdict checks per compiler (312 in total), exercises both engines, replay, bounds and fairness, and compares the two compilers on a deliberately false precondition. The eight shared labs, randomized graph suite and benchmark counts above refer to the six general-purpose clients.

The Raft model verifies agreement and progress in a bounded 494-state rolling upgrade. Allowing overlapping stops yields a progress counterexample. Corrupting a committed entry during migration yields an agreement counterexample. These failures are injected by the controller and storage harness. They establish no defect in etcd.

## Add a language

Follow [the protocol guide](PROTOCOL.md), implement the channel and replay tests, add the driver's command to [the conformance matrix](tests/conformance.py), and add its package smoke test to [the installation script](tests/install.sh). Both backends remain unchanged. For languages with native bindings, the [C API](c/stateright.h) already handles transport and process lifecycle.

## License

Stateright Frontends is available under the [BSD 3-Clause License](LICENSE). Third-party dependencies retain their own licenses.

## Contributing

We welcome contributions, including AI-assisted work. See [CONTRIBUTING.md](CONTRIBUTING.md) for project-specific starting points and review guidelines.
