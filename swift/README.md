# Swift 5.9+

Install a [checker](../README.md#start-with-one-library). The `Stateright` library implements [stateright/2](../PROTOCOL.md#blocks-of-rows) with Foundation only and has no other dependencies. It runs on macOS 10.15.4+ and Linux. The [lab example](Examples/Lab/main.swift) alone links the system zlib, so building every target on Linux needs the zlib headers.

**It cannot run on an iOS device.** The library starts the checker as a child process, and iOS, iPadOS, tvOS, watchOS and visionOS do not let an app start one. The package stops the build for those platforms with an error. Check the model on a Mac or a Linux host, and share the state type and transition function with the app.

```sh
swift build --package-path swift -c release
swift/.build/release/Channel stateright Terminal 4
swift/.build/release/Channel stateright-tl Tlc 4
swift test --package-path swift
```

From a consuming package, add `.package(path: "/absolute/path/to/stateright-frontends/swift")` and depend on the `Stateright` product. The tests need all three executables on PATH.

Use a `Hashable` value type for state. For other types, pass `key:` to map a snapshot to a `Hashable` value. Include every relevant field. Class instances need a key unless they implement value equality. Never mutate interned states.

```swift
import Stateright

let model = Model(initial: [false]) { done in done ? [] : [("drop", false), ("ack", true)] }
let done = Formula<Bool>.atom("done") { $0 }
let ack = Formula<Bool>.step("ack") { _, action, _ in action == "ack" }
let report = try model.check([
    .ltl("progress", done.eventually()),
    .ltl("fair progress", done.eventually(), .weak(ack)),
])
for result in report.results {
    print(result.name, result.verdict.rawValue, result.reason)
    if let trace = result.trace {
        try model.replay(trace, mode: report.mode)
        print(trace.cycle.map(\.action))
    }
}
```

The verdicts are `Violated` (repeat `drop`) and `Verified`. A transition is an `(action, target)` tuple. An empty row is a dead end. See [Channel](Examples/Channel/main.swift) for `.upstream`, `.tlc`, bounds and per-query fairness.

Use `.invariant`, `.reachable` or `.alwaysReachable` with a state predicate. Compose `Formula.atom` and `Formula.step` using `!`, `&&`, `||`, `implies`, `next`, `always`, `eventually`, `until`, `weakUntil`, `release` and `leadsTo`. Pass the result to `.ltl` followed by optional `.weak` or `.strong` step assumptions. Each assumption applies to its own query.

`Options` selects `backend`, `mode`, [`limits`](../PROTOCOL.md#wire-contract) and an `engine` path. A nil engine selects the backend executable on PATH. Zero disables a bound. A nil `complete` indicates partial exploration. Check each verdict and the `reason` of an inconclusive result. The result type is `PropertyResult`, which leaves `Swift.Result` alone.

`check` is synchronous and callbacks run on the calling thread. Callbacks may throw. Their error ends the checker process and is rethrown unchanged. A checker that fails to start, exits abnormally or breaks the protocol throws `CheckerError`. Invalid properties, limits or labels throw `ModelError`. There is no timeout or cancellation yet. Set `SR_TIMEOUT_MS` to cap the engine's lifetime.

`replay` re-runs a trace against the model. It throws a `ReplayError` case for the wrong initial state, action, slot or target, an illegal stutter and an open cycle. `check` replays every returned trace before it returns.

A checker that exits early must not end the host with SIGPIPE. On macOS the library sets `F_SETNOSIGPIPE` on its own pipe. On Linux it sets the process-wide SIGPIPE disposition to ignore when a check starts.

## Compare the engines

The library defaults to Stateright-TL. Set `Options(backend: .both)` to compare TL and original Stateright. Install all three executables for this mode. See the [capability table](../README.md#select-a-backend) and [recording and replay](../docs/replay.md).

## Branching-time checks

For the retry model above, the client can always reach an acknowledgement, but one path drops every attempt. The following checks distinguish those claims.

```swift
let result = try model.check([
    .ctlStar("AG EF done", done.eventually().exists().always().forAll()),
    .ctlStar("AF done", done.eventually().forAll()),
    .ctlStar("E GF done", done.eventually().always().exists()),
])
```

The results are `verified`, `violated` and `verified`. Each `exists()` or `forAll()` binds the whole path formula to its left. Use only state atoms in the formula. A violation identifies a failing initial state in `trace.start` with an empty prefix and cycle.

Pass `.weak(step)` or `.strong(step)` after the formula to restrict every path quantifier to fair paths. A violated universal claim may then include a path with a repeating cycle. Fairness on CTL* needs an engine from this source revision. v0.5.0 rejects it.

Use `.alwaysReachable` for a direct AG EF check on both engines. General `.ctlStar` queries are inconclusive on the upstream and comparison backends.
