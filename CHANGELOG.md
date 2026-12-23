# Changelog

## Unreleased

- Add [C#](csharp/README.md), [Swift](swift/README.md) and [Kotlin](kotlin/README.md) clients with the eight labs. The Kotlin client is a layer over the Java client. For it, the Java client now also keeps a checked exception from a callback until the engine asks for the row that failed.
- Send successor rows in binary blocks with the new [`stateright/2`](PROTOCOL.md#blocks-of-rows) protocol in all six libraries. A million-state model takes 1 to 3 seconds instead of 29 to 56, with about half the memory. [Denser models gain about 5 to 9 times](benchmarks/README.md#blocks-against-single-rows). **Upgrade libraries and engines together.** New libraries need an engine from the same revision. New engines still accept `stateright/1` clients, and saved evidence keeps its format.
- Update the engine to the current [Stateright-TL](https://github.com/ANRGUSC/stateright-tl/tree/745fecb263f17a43e65a6902ce5256d5dda312f0). CTL* queries in all six languages now accept weak and strong fairness, which restricts every path quantifier. A violated universal claim may then include a fair path. Queries without fairness are unchanged.
- Speed up liveness checking in the TLA+ frontend, about twofold on two tlabench models, and build it with full optimization.

## 0.5.0

- Add `stateright.aio` to explore finite asyncio scenarios and check liveness with optional, assumption-dependent state merging. Common properties need no engine. See [the guide](docs/asyncio.md).
- Accept promise-returning transitions in the JavaScript and TypeScript client and add `Model.replayAsync`. An abort signal or timeout interrupts a pending transition during exploration and trace replay. Synchronous models and `replay` are unchanged.
- Add a [React example](examples/react/README.md) that finds a stale response in a mounted component and verifies the fix.
- Add an experimental [TLA+ frontend](tla/README.md) that checks `.tla` specifications with Stateright-TL, including CTL* queries under the specification's own fairness.

## 0.4.0

- Bundle the released Stateright-TL v0.4 backend with nested CTL and CTL* through the `ctlstar` engine query (state predicates only; no query-level fairness). Keep original Stateright as a separate backend.
- Include the `stateright-history` companion checker and verified third-party notices in the native distributions.
- Exercise nested CTL* pass/fail cases, invariants, and LTL against binaries extracted from the Linux, macOS, and Windows ZIPs.
- Test Java consumers with the release JAR and POM in a new Maven local repository. See [release notes](RELEASE.md) and [installation instructions](docs/install.md).

## 0.3.0

- Ship independently installable libraries and paired TL/original backends using the `stateright/1` protocol. See the [0.3.0 release](https://github.com/ANRGUSC/stateright-frontends/releases/tag/v0.3.0).
