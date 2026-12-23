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

These figures predate blocks of rows. The [next section](#blocks-against-single-rows) compares the two.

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

## Blocks against single rows

[blocks.csv](results/blocks.csv) compares [`stateright/2`](../PROTOCOL.md#blocks-of-rows) with `stateright/1` on the million-state tree above. Each entry is the median of three cold runs, alternating between the revision before the change (54efe13) and the one after it. This table shows Stateright-TL.

| Client | Idle, single rows | Idle, blocks | Speedup | Busy core, single rows | Busy core, blocks | Speedup | Peak, single rows | Peak, blocks |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Go | 29.6 s | 1.2 s | 25x | 10.5 s | 1.3 s | 8x | 710 MiB | 385 MiB |
| C | 49.7 s | 1.0 s | 52x | 16.5 s | 0.9 s | 18x | 819 MiB | 341 MiB |
| C++ | 55.6 s | 2.5 s | 23x | 18.1 s | 2.2 s | 8x | 889 MiB | 415 MiB |
| Python | 49.3 s | 2.9 s | 17x | 17.2 s | 2.6 s | 7x | 714 MiB | 436 MiB |
| JavaScript | 35.9 s | 1.7 s | 21x | 22.1 s | 1.9 s | 11x | 700 MiB | 429 MiB |
| Java | 29.1 s | 1.4 s | 21x | 13.2 s | 1.4 s | 9x | 1125 MiB | 559 MiB |

With original Stateright and a busy core, blocks are 6 to 12 times as fast.

**Why there are two sets of times.** With single rows, most of the time goes into the two processes waking each other a million times. That costs more when the other core is asleep. The memory sampler of this benchmark keeps a core busy, which makes the old protocol 2 to 3 times as fast. The idle runs have no sampler. Blocks need only a few hundred exchanges, so their time hardly changes.

**Expect less on other models.** The tree has few transitions per state and one invariant, which favors blocks.

| Workload (Stateright-TL) | Client | Single rows | Blocks | Speedup |
|---|---|---:|---:|---:|
| Two-phase commit, 296,448 states, 2,744,705 edges, one invariant and one fair LTL query | Go | 13.8 s | 1.8 s | 7.5x |
| | Python | 23.8 s | 5.1 s | 4.7x |
| Two-phase commit, 8,832 states | Go | 0.38 s | 0.04 s | 8.9x |
| | Python | 0.77 s | 0.16 s | 4.9x |

The larger model spends most of its remaining time in the client and in the checker's LTL product. On the 1,001-state channel workload above, startup dominates and blocks are 1.0 to 1.6 times as fast. The Rattle adapter starts one process per state, so blocks do not help it. A stand-in worker took 2.4 to 2.6 seconds for 1,001 states with both.

The host was a virtual machine with two cores, Ubuntu 24.04, Rust 1.97, Go 1.27.5, GCC 13, OpenJDK 21, Python 3.13 and Node 22.
