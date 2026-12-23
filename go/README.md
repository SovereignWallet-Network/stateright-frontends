# Stateright for Go

Write distributed models, failure scenarios and properties entirely in Go. This module runs the same Go code against [upstream Stateright](https://github.com/stateright/stateright/tree/82a0b9433b314999f80e02574ff8bef6229533e8) or [Stateright-TL](https://github.com/ANRGUSC/stateright-tl/tree/4542ae35e7bb785c661d6b23a88b645dae63da11). Both return concrete Go traces for replay. The upstream binary builds independently of the fork.

## Install in a Go module

Install the [Rust executable](../README.md#start-with-one-library) you want to use. From an existing Go module, fetch the library.

```sh
go get github.com/ANRGUSC/stateright-frontends/go@v0.3.0
```

For a local checkout, add `go mod edit -replace github.com/ANRGUSC/stateright-frontends/go=/absolute/path/to/stateright-frontends/go`, import the package as `sr` and run `go mod tidy`. Only the Raft example uses etcd dependencies.

## Try upstream Stateright

Use Go 1.23 or newer, Rust with Cargo, Git and Make. Tested on Linux with Go 1.24.6 and Rust 1.90.0. The first build downloads locked dependencies.

```sh
git clone https://github.com/ANRGUSC/stateright-frontends.git
cd stateright-frontends
make retry-upstream   # two states, weak fairness and a replayable loss cycle
make demo-upstream    # rolling upgrade with three real Raft voters
make test-upstream    # tests without building Stateright-TL
```

The [Raft case study](examples/raft/) drives **two unmodified releases of etcd Raft** from Go. Both checkers verified committed-prefix agreement and eventual write progress in the 494-state one-at-a-time upgrade from v3.5.20 to v3.6.0. Both found the injected overlapping-stop and storage migration failures. These results apply to the bounded harness. They provide no evidence of an upstream Raft defect.

Both engines also check whether **some route to completion remains from every reachable state**. `sr.AlwaysReachable("can still finish", complete)` finds the second early stop that makes recovery impossible under this controller, before the blocked write is even proposed. See [the upstream integration and results](../engine-upstream/README.md).

## Select the checker

| Command | Effect |
|---|---|
| `make upstream` | Build only the upstream adapter |
| `make engine` | Build only the Stateright-TL adapter |
| `make retry`, `make demo`, `make test` | Run the original examples and tests with Stateright-TL |
| `make compare` | Compare both binaries on 512 small graphs and three Raft scenarios |
| `make check` | Run both test suites, comparisons, Go vet, formatting checks and Clippy |

Select `sr.Options{Backend: sr.Upstream}` or `sr.Options{Backend: sr.TL}` to invoke the corresponding executable on PATH. An explicit `Engine` path takes precedence. If `Backend` is omitted, `SR_ENGINE` can select the executable. The make targets set the appropriate binary automatically. Otherwise the Go library looks for `stateright-engine` on PATH. `Report.Backend` identifies which checker answered. To install either executable from this checkout, run `cargo install --locked --path engine-upstream` or `cargo install --locked --path engine`. The [shared protocol](../PROTOCOL.md) uses ordinary pipes and needs no cgo.

## A first model

A sender retries until its message arrives. Losing a packet returns to the same state. That transition matters because it can repeat forever.

```go
package main

import (
    "context"
    "fmt"
    "log"

    sr "github.com/ANRGUSC/stateright-frontends/go"
)

func main() {
    m := sr.Model[bool]{
        Initial: []bool{false},
        Next: func(done bool) ([]sr.Transition[bool], error) {
            if done {
                return nil, nil
            }
            return []sr.Transition[bool]{
                {Action: "lose", To: false},
                {Action: "deliver", To: true},
            }, nil
        },
    }
    done := sr.Atom("done", func(v bool) bool { return v })
    delivery := sr.Weak("delivery", func(_ bool, a string, _ bool) bool {
        return a == "deliver"
    })
    r, err := sr.Check(context.Background(), m, sr.Options{},
        sr.LTL("eventual delivery", done.Eventually()),
        sr.LTL("with fair delivery", done.Eventually(), delivery))
    if err != nil {
        log.Fatal(err)
    }
    for _, x := range r.Results {
        fmt.Println(x.Name, x.Verdict)
        if x.Trace != nil {
            if err := m.Replay(r.Mode, *x.Trace); err != nil {
                log.Fatal(err)
            }
            fmt.Println("repeating transitions", x.Trace.Cycle)
        }
    }
}
```

The first result is `Violated`. The cycle contains `lose`. The second is `Verified` because the delivery step stays enabled until taken. [Run this example](examples/retry/main.go) with `make retry`.

## Express a property

Each call to `Check` evaluates properties in order on the same reachable graph. Both engines handle invariants, reachability, eventuality, response, recurrence and stabilization over state predicates. Use Stateright-TL for general LTL, including `Next`, `Until` and step formulas. Unsupported queries yield `Inconclusive` without switching engines. Use `Atom` for a state predicate and `Step` for a predicate on the source, action label and target. Step atoms are false on synthetic stutters.

| Question | Go expression |
|---|---|
| Does every reachable state satisfy a predicate? | `sr.Invariant("agreement", agree)` |
| Can a specific state occur? | `sr.Reachable("mixed quorum", mixed)` |
| Can recovery always be reached? | `sr.AlwaysReachable("recovery", recovered)` |
| Does every request eventually get a response? | `request.LeadsTo(response)` |
| Does progress recur infinitely often? | `progress.Eventually().Always()` |
| Does the cluster eventually stay healthy? | `healthy.Always().Eventually()` |
| Does a restart imply readiness on the next step? | `restart.Implies(ready.Next()).Always()` |
| Must a condition hold until recovery occurs? | `safe.Until(recovered)` |

Wrap temporal expressions in `sr.LTL(name, expression, assumptions...)`. The other operators are `Not`, `And`, `Or`, `WeakUntil` and `Release`. Reuse the same formula value to share a predicate. Labels are for readability. Two different predicates can have the same label.

- **Weak fairness** requires progress for a continuously enabled class of transitions. **Strong fairness** also requires progress for a class enabled infinitely often. Enabledness is computed from all real outgoing edges. Use separate assumptions per node if starvation of individual nodes matters.
- **Terminal** (default) adds an implicit self-loop only at a dead end. **TLC** adds one at every state. Both modes retain explicit self-loops. `Next` sees every step.
- **Bounds** in `Options.Limits` cover states, completed edges, depth and, for Stateright-TL, LTL product nodes and edges. Zero disables a bound. An exhausted limit gives `Inconclusive` with a reason. `Complete` is nil when graph exploration did not finish. A complete graph can still exhaust a product limit. Context cancellation, a failed callback or an engine failure returns a Go error.
- **Traces** contain an initial state, a finite prefix and, for LTL violations, a nonempty repeating cycle. Slots distinguish parallel edges. Slot −1 denotes an implicit stutter. A reachability query returns `Witness` or `Unreachable`. A universal query returns `Verified` or `Violated`. Only `Verified` establishes a universal property within the model.

## Design a sound model

Define all initial states and every allowed successor. Keep states immutable and return transitions in stable order. Express a crash, a dropped message, a timeout or a version change as an explicit model choice. Use a Go error to abort when a simulation fails. Returning no successors declares a terminal state.

The Go library uses Go equality for comparable states. For slices, maps or pointer-backed snapshots, supply a deterministic `Model.Key` that preserves every distinction relevant to future behavior, predicates and fairness. An incomplete projection or a hash collision can hide a counterexample. Include pending packets, persistent and volatile state, outstanding requests and any remaining fault budget when they matter. Replaying complete input histories is one way to handle an implementation with private mutable fields.

## How it works

1. The [Go frontend](check.go) assigns stable integer IDs to states and compiles formulas into a shared expression graph. Concrete state stays in Go.
2. The [upstream adapter](../engine-upstream/src/model.rs) caches successor rows from Go and calls Stateright’s `Model::checker().threads(1).spawn_bfs().join()` once per supported property. Each query gets its own fairness assumptions. The Go library checks the state count and re-requests trace rows before exporting them.
3. The [Stateright-TL adapter](../engine/src/main.rs) requests Go rows during `Graph::explore`. It reuses that graph across queries and independently evaluates LTL violations and fairness on the returned cycles. With either backend, `Model.Replay` re-executes a trace against the Go implementation.

This is an in-memory, single-process-per-check frontend. Its cost includes sending every transition to the checker in blocks, Go state storage, and the Rust graph and any LTL product. It checks explicitly modeled behaviors of Go code. It does not infer a state space from arbitrary goroutines or intercept a live deployment.

## Validation

[Frontend tests](check_test.go) cover every directed graph on two vertices for a fixed initial state and target, both stutter modes, weak versus strong fairness, formula operators, limits, rejected models and replay. [Raft regression tests](examples/raft/model_test.go) check graph sizes, expected verdicts, reachable mixed-version writes and fresh-worker replay. See the [experiment design and reproduction instructions](examples/raft/README.md) for the exact assumptions and remaining work.

## Compare the engines

The library defaults to Stateright-TL. Set `sr.Options{Backend: sr.Both}` to compare TL and original Stateright. Install all three executables for this mode. See the [capability table](../README.md#select-a-backend), the [eight example protocols](../docs/) and [recording and replay](../docs/replay.md).

## Branching paths

Using the sender above, check `sr.CTLStar("recoverable", done.Eventually().Exists().Always().ForAll())` with Stateright-TL. The sender can always recover, even when a path loses packets forever. To require infinitely many visits to a state on one path, use `done.Eventually().Always().Exists()`. CTL* accepts state atoms and explicit path quantifiers. Add `sr.Weak` or `sr.Strong` arguments, as for `LTL`, to restrict every quantifier to fair paths. A violation may then include a path. Fairness on CTL* needs a client and engine from this source revision. v0.5.0 rejects it. Upstream reports `Inconclusive` for these general queries. Use `AlwaysReachable` for AG EF with both engines.
