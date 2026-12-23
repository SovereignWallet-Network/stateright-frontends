# Validation and new frontend checklist

All commands run from the repository root. The [CI workflow](../.github/workflows/ci.yml) installs compilers, runs `make ci`, builds packages, then runs the [installation smoke tests](install.sh) in a temporary directory. Run the latter with `mvn -f java/pom.xml install && mvn -f kotlin/pom.xml install && bash tests/install.sh` after building both engines. The Java step uses an empty Maven repository unless `SMOKE_MAVEN_REPO` names one to reuse, as CI does to avoid repeated downloads.

## Shared channel contract

[conformance.py](conformance.py) starts the real example from each language with four positional arguments. In order, supply a backend ID (`stateright` or `stateright-tl`), completion mode (`Terminal` or `Tlc`), positive packet count N, and state bound (zero disables). With no arguments, choose TL, Terminal, one packet and no bound.

Begin at zero. For every i from zero through N−1, emit loss to −i−1 then deliver to i+1. From a negative j emit retry to −j−1. N is terminal. Completion creates one stutter at N or one everywhere. Hence the exact reachable graph has 2N+1 states, shortest-path depth N and 3N+1 or 5N+1 completed edges. After the header `backend states edges depth`, print one `name verdict [reason]` line per query. Print zeros for unavailable stats and replay every returned trace before reporting success.

Let d mean i=N and a denote a real deliver step. Let e be d or its negation.

| Query | Semantics | Expected outcome without bounds |
|---|---|---|
| safe | Invariant −N ≤ i ≤ N | Verified |
| backoff | Can i be negative? | Witness |
| lossless | Invariant i ≥ 0 | Violated |
| live | F d | Violated |
| weak | F d with weak fairness on a | Violated |
| strong | F d with strong fairness on a | Verified under Terminal, Violated under Tlc |
| response | G(¬d → F d) | Violated |
| stable | F G d | Violated |
| recurs | G F d | Violated |
| first | X a | Violated on TL, unsupported upstream |
| until | ¬d U d | Violated on TL, unsupported upstream |
| operators | G(((e W d) ∧ (d R e)) → e) | Verified on TL, unsupported upstream |
| recover | AG EF d | Verified on both engines |

The suite runs N=1 unrestricted and N=4 with limits 9 and 8. At 8, exploration must stop with a States reason on every query. The independent expectations catch common-mode errors that mere agreement between backends would miss. This yields 1,404 checks of individual verdicts including 324 direct pairs on shared supported queries with complete graphs. The harnesses need not choose identical counterexamples.

## Rattle conformance

The [experimental Rattle adapter](../rattle/README.md) reuses the same channel oracle with the Rattle worker as the transition provider. Its [dedicated workflow](../.github/workflows/rattle.yml) prepares the official unproved compiler and the pinned guarded rattlec compiler. Each compiler runs the 156 channel verdict checks across both engines, completion modes and graph bounds. Both run the mailbox ordering counterexample and FIFO control, and the guard comparison requires a rejected invalid send in guarded mode. These checks are separate from the six-client matrices, installation smoke tests and benchmark counts below.

## Additional coverage

- `make compare` runs [the Go graph comparison](../go/compare_test.go) on 512 directed graphs under both completions and [the Raft comparison](../go/examples/raft/model_test.go) on three scenarios. It checks 11,264 and 21 paired verdicts, respectively, graph statistics and concrete replay. The Go suite separately checks the two-vertex graph oracle, cancellation, stuttering, property and key errors, graph limits and TL product limits.
- `make unit` runs language-specific parallel-edge, Unicode, custom key, multiple-initial-state, callback failure and replay regressions. The suite also checks 4,000 CTL* answers against an independent graph oracle and 10,000 more, half of them under fairness, against an enumeration of recurrent vertex sets, bounded history export and the Rust prepare/vote driver. The typed Node example must compile in strict mode. `make sanitize` instruments C and C++ tests with address and undefined-behavior sanitizers. Leak detection defaults to enabled. Environments that prohibit LeakSanitizer's process inspection can use `make sanitize DETECT_LEAKS=0`.
- `make react` installs the locked [React example](../examples/react/README.md) and checks a component with and without its stale-response fix on both engines. The assertions require a witness, the two violations and their absence after the fix. CI runs it separately because it downloads React and jsdom.
- `make conformance` also injects a fake checker via a temporary PATH, one process per failure. Wrong versions, unexpected backends, unknown or empty expansions, invalid stats, wrong result counts, bad verdicts, illegal stutters, and early and late nonzero exits must all fail. The 90 fault injections cover all nine harnesses. The suite feeds malformed formulas, reserved labels and invalid proposition IDs directly into both Rust backends and tests their watchdogs.
- `make benchmark` runs the validated channel workload and collects [timing and memory](../benchmarks/README.md). A performance run must satisfy the same verdict oracle.

## Adding a frontend

1. Create its own installable package, including a minimal example. Reuse [the native library](../c/stateright.h) if appropriate, or implement [stateright/2](../PROTOCOL.md#blocks-of-rows). The simpler `stateright/1` also works. No Rust compiler is needed on a host with the chosen checker installed.
2. Intern exact snapshots, compile formulas by identity, evaluate Boolean predicates, and distinguish errors from terminal states. Keep all queries in a single batch and isolate their fairness assumptions. Reject wrong versions, incompatible backends, malformed reports and failed processes.
3. Decode concrete traces and re-run each against the original harness. Reject the wrong initial state, action, slot, target, illegal stutter and an open cycle. Test duplicate labels and equal-but-distinct state objects.
4. Implement the channel contract above. Register the program in `PROGRAMS` and include its build in `make examples`. That adds it to both the comparison suite and benchmarks. Add package and toolchain setup, an installation smoke test, unit tests and the language guide.

## Independent checks and regression corpus

Use `make verify` for the full Linux gate, including the tests below. The tutorial and graph drivers need Node 22.2+ for CRC32 and C zlib headers. The Swift driver uses the same zlib headers. All tests exercise the installed process boundary.

- `make lessons` checks the graph counts and five verdicts on eight working and eight deliberately faulty protocol models in each language. Every injected fault must cause the intended invariant to fail. The clients replay concrete traces. The suite compares every ordered action, target, goal, safety value and fairness class in the 144 recorded graphs. It evaluates each abstract trace against the other eight languages’ recorded rows and queries. It accounts for different formula ID assignments across languages. A separate Python evaluator replays both native reports on the recorded graph, evaluates LTL by least and greatest fixed points and checks the cycle against each fairness class.
- `make exhaustive` includes the lessons and enumerates all 512 directed three-vertex graphs, including loops, from vertex zero in both modes. For each language it compares both backends and a separate graph oracle on safety, reachability, eventuality, weak and strong fairness. This yields 46,080 paired verdicts over nine clients.
- `make randomized` exercises both adapters on 10,000 deterministic one-to-six-vertex models, over `stateright/1` and over `stateright/2` with irregular blocks. The [oracle](oracle.py) enumerates recurrent subsets and checks fairness and reachability directly. It expects 14 decisive answers per TL run, nine upstream, and five explicit unsupported answers upstream. It covers multiple starts, parallel steps and overlapping fairness classes. Reproduce a single case with `python3 tests/oracle.py --seed 161 --count 1`. Any mismatch saves the input in [corpus](corpus/) for replay before the next seeded run. Keep reduced failing cases there. The original fixture covers parallel edges and two fairness classes.
- `make tlc` downloads a checksum-pinned TLC 1.7.4 jar or accepts `TLC_JAR=/absolute/path/to/tla2tools.jar`. The [TLA+ generator](tlc.py) tests all 16 two-vertex graphs, four properties each. It compares the two Rust results against a fresh TLC invocation. The action in the fairness assumption must change state to match TLA+ non-stuttering action semantics. The suite uses Tlc completion. This checks a small shared fragment.
- `make faults` includes 560 malformed wire inputs, including truncated and inconsistent blocks, across both checkers, damaged traces, false fairness assumptions, changed requests, accidental overwrites and inconsistent expansions. It requires a controlled failure without a panic.

For another language also add a driver to [labs.py](labs.py), implement the graph, stress and lesson selectors, and run the native distribution smoke test on all three operating systems. CI runs the full suite on Linux. The macOS and Windows jobs cover compilation, startup and comparison of the intact and faulty two-phase commit example in all nine languages, except Swift on Windows, which the Swift client does not support.
