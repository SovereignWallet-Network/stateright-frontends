# Time and memory

[linux.csv](linux.csv) contains a local reference run with 500 packets, 1,001 reachable states, 1,501 completed edges and three fresh processes per combination. The host was an x86-64 Debian 13 sandbox reporting an AMD EPYC 9V74. Toolchains were Rust 1.90 (release profile), Go 1.24.6, GCC/G++ 14.2 with -O2, OpenJDK 21, Python 3.12 and Node 24. The hosted CI run uploads its own CSV with two repetitions. The reference files in this directory predate the C#, Swift and Kotlin clients and have no rows for them. The CI run measures all nine.

To change the workload on Linux with procfs, run the following from the root.

```sh
make examples
export PATH="$PWD/engine/target/release:$PWD/engine-upstream/target/release:$PATH"
python3 benchmarks/run.py --packets 500 --repeat 5 > results.csv
```

Each trial starts a new client, which launches one Rust executable, evaluates [the 13 channel queries](../tests/README.md) with Terminal completion, replays returned traces and exits. A wrong verdict, incomplete run, missing child observation or nonzero exit invalidates the trial. Build and package installation time are excluded.

- Wall time uses a monotonic clock around the process lifetime. The CSV reports the median in milliseconds. Startup, JIT, IPC, model code, verification and replay are all included. Kernel page caches can persist between trials.
- The sampler reads resident pages from Linux procfs for the harness and its direct child. It sums their simultaneous RSS, sleeps two milliseconds between scans and reports the highest observation over all trials in KiB. Shared pages can be double counted. Short peaks can be missed, and polling perturbs timing. Use an allocation profiler for exact allocation counts.
- The two checkers support different subsets of the batch, including different numbers of unsupported queries. These figures characterize a user-visible workload. They do not isolate algorithms or predict a speed ranking on other protocols. JavaScript and TypeScript use one runtime. The benchmark exercises it once per backend.

## Scaling from 1,000 to 1,000,000 states

[Stateright-TL measurements](results/scaling.csv) and [upstream measurements](results/upstream.csv) cover four sizes and seven implementations per checker. Reproduce from a Linux checkout with `make controls`, add both engine directories to PATH as above, then run `python3 benchmarks/scale.py > tree.csv`. Set GSON to the absolute jar path if using a custom build. For a quick check pass `--sizes 1000 10000`.

The model numbers a binary tree in breadth-first order from zero. Each real branch visits a different child. All leaves stutter under Terminal completion. Each check must visit the requested number of states and verify that every index is in range. The direct Rust controls use Graph::explore on TL and one BFS thread upstream. They omit the separate process, protocol and foreign state storage. This is a single invariant, without an LTL product or replay.

| One million states | TL wall time | TL peak MiB | Upstream wall time | Upstream peak MiB |
|---|---:|---:|---:|---:|
| Native Rust | 0.64 s | 255 | 0.64 s | 216 |
| Go | 27.60 s | 680 | 26.14 s | 743 |
| C | 39.97 s | 811 | 33.92 s | 877 |
| C++ | 42.18 s | 883 | 39.61 s | 948 |
| Python | 32.53 s | 674 | 33.31 s | 740 |
| JavaScript | 29.61 s | 695 | 34.03 s | 758 |
| Java | 24.34 s | 844 | 28.97 s | 955 |

Each table entry comes from one cold run in the same Linux environment as the channel reference. Sampling uses a 5 ms sleep. Polling limits the resolution of short wall times. Runs shorter than 15 ms omit RSS. The million-state frontend runs spent roughly 38–66 times as long as the direct Rust controls on this cheap transition function. Protocol overhead matters most when the host does little work per successor row. Batch related properties and start with explicit limits. These measurements establish feasibility for this tree only.
