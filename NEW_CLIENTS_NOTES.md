# Notes on the C#, Swift and Kotlin clients

Working notes for the branch `add-swift-kotlin-csharp`. They record what the branch adds, what was checked, and what remains before these three clients match the six original ones. The branch lives in a fork and has not been proposed upstream.

## What the branch adds

| Client | Location | Approach |
|---|---|---|
| C# | `csharp/` | Implements `stateright/2` with `System.Diagnostics.Process` and `System.Text.Json`. No NuGet dependencies. |
| Swift | `swift/` | SwiftPM package. Implements `stateright/2` with Foundation only. macOS and Linux. |
| Kotlin | `kotlin/` | Kotlin/JVM layer over `java/`. No second protocol implementation. |

Each has a library, the channel example of `tests/README.md`, unit tests, a README and a lab driver. The work came in two parts.

**Clients.** The libraries, channel examples and unit tests. Shared files changed: `Makefile` (`examples`, `unit`), `tests/conformance.py` (`PROGRAMS`, a counted fault total), `.gitignore`, and the affected tables and counts in `README.md` and `tests/README.md`.

**Parity with the original six.**

| Area | Change |
|---|---|
| Lab drivers | `csharp/Lab/`, `swift/Examples/Lab/` and `kotlin/Lab.kt` hold the eight lessons and the `graph` and `stress` selectors. They follow `java/Lab.java` and emit successors in the same order, since `tests/labs.py` compares graphs slot by slot. `make labs` builds them and `tests/labs.py` runs them. The framing lesson needs CRC-32: C# reads it from a gzip trailer, which keeps the project free of NuGet packages. Swift calls the system zlib through a module map in `swift/Examples/CZlib/`. Kotlin uses `java.util.zip.CRC32`. |
| Documentation site | `docs/lessons.py` and `docs/build.py` list nine languages. Each new language gets a guide page and eight lesson pages. Language counts were updated in `README.md`, `docs/README.md`, `docs/install.md`, `tests/README.md` and `benchmarks/README.md`. |
| Install smoke test | `tests/install.sh` packs the C# library into a local feed and builds a consumer from it, builds a Swift consumer package, and compiles the Kotlin channel against the jars Maven installed. `tools/packages.sh` compares the three license copies and adds the NuGet package, the Kotlin jar and POM, and a Swift source archive to `dist/`. `kotlin/LICENSE` moved to `kotlin/src/main/resources/META-INF/LICENSE` so that the jar carries it, as the Java jar does. |
| CI | `ci.yml` and `platforms.yml` install the .NET 8 SDK with `actions/setup-dotnet@v6` and select it with a `global.json` written in the job. `ci.yml` prints the Swift and kotlinc versions and runs `mvn -f kotlin/pom.xml install`. `tools/distribute.py` builds and runs the three new lab drivers in the native jobs, except Swift on Windows. |

## What was run

### On the Mac

Host: Apple M1, macOS 26. Swift 6.4.4, .NET SDK 11.0.101, kotlinc 2.5.0, JDK 17, plus the toolchains of the six original clients. C and C++ needed Homebrew's json-c paths on the command line: `CPPFLAGS=-I/opt/homebrew/include LDFLAGS=-L/opt/homebrew/lib` and the same two flags inside `CC` and `CXX`.

| Command | Result |
|---|---|
| `make engines` | Both checkers and `stateright-both` built. |
| `make examples` | All nine examples built. |
| `make conformance` | 1,404 verdict checks across 9 frontends, 324 shared pairs. 81 invalid engine responses rejected. Malformed requests to both checkers rejected. |
| `make unit` | Existing suites passed. C#: 109 checks. Swift: 7 XCTest cases. Kotlin: 107 checks. |
| `make faults` | 414 malformed requests rejected. |
| `make lessons` | 8 lessons and 8 injected faults in each of the nine languages. 144 matching graphs, 6,912 cross-language trace validations. |
| `make exhaustive` | 5,120 graph verdict pairs in each of the nine languages, 46,080 in all. 144 matching graphs. |

`make unit conformance lessons faults` was rerun in one invocation after the parity work, from a clean build of the three new clients. `make exhaustive` ran once, before the documentation and CI edits, which do not touch the drivers. No client fails any conformance query, lesson or graph.

Before the lab drivers existed, the six original clients were run alone against the shared files of that time, by restricting `PROGRAMS` to them: 936 verdict checks, 216 pairs, 54 fault injections, the totals `tests/README.md` gave before this branch.

The fault injections only require a positive exit status. Each of the nine faults was also checked to fail for its intended reason in C# and Swift, for example `illegal stutter` for the bad trace and `checker exited with 5` for the late exit. Kotlin fails them through the Java client.

The README examples were compiled and run from projects outside the checkout: a C# project with a `ProjectReference`, a Swift package with `.package(path:)`, and a Kotlin file against the built jar. Compiling the Swift sources for an iOS target stops at the package's own `#error`.

Further checks of the parity work, each partial for the reason given:

| Check | Result | Limit |
|---|---|---|
| `stress` selector at 1,000 to 1,000,000 states, both checkers | The line `benchmarks/scale.py` expects, every time. At 1,000,000 states: C# 7 to 8 s, Kotlin 11 s, Swift 20 s, Java 12 s. | `make scale` itself needs Linux procfs. |
| `docs/build.py` | 96 pages and 8 viewers. Three excerpts and the batch excerpt found for every lesson in the three languages. Internal targets exist. Language tabs and home cards fit at 375 px in a browser. | Run with a stand-in for the Markdown package, which is not installed here. Markdown was not rendered, and `tests/site.py` did not run. |
| `tests/install.sh`, C# and Swift lines | Both consumers built and printed the channel results. The C# package came from the local feed, with a package cache of its own. | The earlier lines for the six original clients were not rerun here. |
| `tests/install.sh`, Kotlin lines | The channel compiled and ran against a library jar. | The jar came from `kotlinc`, not from Maven. |
| `tools/packages.sh` | License comparison, `dotnet pack` and the Swift archive ran. | The Kotlin jar copy needs the Maven build. The pip, npm and site lines were not rerun. |
| `tools/distribute.py` | All nine drivers built and gave matching lines for the intact and faulty two-phase commit, 18 lines. | The engine copy and the archive step were skipped, because this host keeps Cargo output in a shared directory. |

### On a Linux runner

The `check` job of `.github/workflows/ci.yml` was run on the first commit of this branch in the fork, on `ubuntu-24.04`, with the workflow file unchanged. **This run predates the parity work.** The image ships a .NET SDK, Swift and kotlinc, and the job used those. Its log does not show their versions.

| Step | Result |
|---|---|
| `make ci` | Passed. C#: 109 checks. Swift: 7 XCTest cases. Kotlin: 107 checks. 1,404 verdict checks, 324 shared pairs, 81 invalid engine responses rejected. |
| `make exhaustive randomized faults tlc` | Passed. At that commit these covered the six original clients and the engines. |
| `mvn -f java/pom.xml install`, `tests/install.sh` | Passed. Six original clients. |
| `benchmarks/run.py --repeat 2` | Passed, with rows for the three new programs on both checkers. |
| `make docs`, `tests/site.py` | Passed. 69 pages built, 78 tested. |
| `tools/packages.sh` | Passed. Six original clients. |

This was the second attempt. The first stopped at `mvn -f java/pom.xml install`, where Maven Central answered HTTP 429, before the benchmark, documentation and package steps. Both attempts ran the same commit.

### On runners after the parity work

`ci.yml` and `platforms.yml` were each run three times in the fork. The last run of each passed.

**First run, on `651fa58`.** All four jobs stopped at their first C# build with `MSB3644`: no reference assemblies for `.NETFramework,Version=v0.0`. `csharp/Directory.Build.props` set `TargetFramework` to `net$(BundledNETCoreAppTargetFrameworkVersion)`. The .NET 8 SDK defines that property in `Microsoft.NET.Sdk.DefaultItems.props`, which it reads after `Directory.Build.props`, so the value was `net`. SDK 11 defines it before that file is read, which is why the Mac built. Each project file now sets `TargetFramework` itself, where the property is defined under both SDKs.

**Second run, on `67b4ea2`, with that fix.** The `check` job passed every step on `ubuntu-24.04`, with .NET SDK 8.0.428, Swift 6.4.3 and kotlinc 2.4.21:

| Step | Result |
|---|---|
| `make ci` | Passed. C#: 109 checks. Swift: 7 XCTest cases. Kotlin: 107 checks. 1,404 verdict checks, 324 shared pairs, 81 invalid engine responses rejected. |
| `make exhaustive randomized faults tlc` | Passed. Each of the nine languages: 8 lessons, 8 injected faults, 5,120 graph verdict pairs. 144 matching graphs, 6,912 trace validations, 414 malformed requests rejected. |
| Both Maven installs, `tests/install.sh` | Passed. The C#, Swift and Kotlin consumers printed the channel results. kotlinc 2.4.21 compiled the Kotlin consumer against the jar that Maven built with Kotlin 2.5.0. |
| `benchmarks/run.py --repeat 2` | Passed, with rows for the three new programs on both checkers. |
| `make docs`, `tests/site.py` | Passed, with the real Markdown package. 96 pages built, 105 tested at desktop and mobile widths. |
| `tools/packages.sh` | Passed. 12 files in `dist/`. |

The three `engines` jobs failed at the last part of `tools/distribute.py`, after every driver had passed:

| Runner | Toolchains | Lab drivers |
|---|---|---|
| `ubuntu-24.04` | .NET SDK 8.0.428, Swift 6.4.3, kotlinc 2.4.21 | All nine gave matching lines for the intact and faulty two-phase commit. |
| `macos-15` | .NET SDK 8.0.428, Swift 6.1.2, kotlinc 2.5.0 | All nine, as above. |
| `windows-2025` | .NET SDK 8.0.428, kotlinc 2.5.0 | Eight, without Swift. The Kotlin options went through the argument file. |

The failure is `Missing license files for ... tlx-base@0.3.1`, raised by `tools/notices.py` while it writes the engine archive. It is not caused by this branch. The crate archives of `tlx-base` and `tlx-live` carry no license file, and the script substituted `tools/tlx-LICENSE` for version 0.3.0 only. Commit `732de4f` moved `engine/Cargo.lock` to `tlx-base` 0.3.1. The upstream run on `main` at `1e12dfc` fails in the same three jobs with the same message. The license at the commit that 0.3.1 was published from is byte for byte `tools/tlx-LICENSE`.

The script now accepts `tlx-base` 0.3.1 as well, by name and version, so any other version still stops it. Its `write_notices` was run on the Mac for the three runner targets, macOS arm64, Linux x86-64 and Windows x86-64. Each bundle holds a license file for every crate, and `tlx-base` 0.3.2 and `tlx-live` 0.3.1 are refused.

**Third run, on `b022446`, with the license fix.** Only `platforms.yml` was run, because the commit changes nothing but `tools/notices.py` and these notes. All three `engines` jobs passed every step, with the toolchains and the driver results of the table above. Each job wrote its engine archive and uploaded it.

### On the uploaded archives

The three archives of the third run were downloaded to the Mac on 2026-12-20. Their SHA-256 digests match the ones GitHub recorded. Each archive holds the four checkers, both lock files as on the branch, and a notice folder with a license for each of its 42 (macOS), 43 (Linux) or 44 (Windows) crates.

A fourth run then used the same uploaded archives on the three runners. It ran from a temporary branch of the fork whose `platforms.yml` held only these checks. The branch was deleted afterwards. Each job unpacked its archive, put only that directory on `PATH`, and passed:

| Runner | Python and JavaScript labs, three backends | C# unit checks | Kotlin unit checks | Swift unit checks |
|---|---|---|---|---|
| `ubuntu-24.04` | Expected lines | 109 | 107 | 7 |
| `macos-15` | Expected lines | 109 | 107 | 7 |
| `windows-2025` | Expected lines | 84 | 83 | Not supported |

Windows has fewer checks because the scripted peer is a shell script. The 25 checks of C# and 24 of Kotlin that use it skip there.

On the Mac, `tests/labs.py --graphs 512`, `tests/conformance.py`, `tests/faults.py` and `tests/test_histories.py` also pass on the macOS archive, with the counts of the `check` job.

**The Linux `stateright-both` needs glibc 2.39.** In a Debian 12 container with glibc 2.36 the other three checkers start, and the Python lab gives the expected lines on `stateright-engine` and `stateright-upstream`. `stateright-both` stops with ``version `GLIBC_2.39' not found``. It starts the other two checkers as child processes. The Rust standard library refers to `pidfd_spawnp` and `pidfd_getpid` for that, and a build on `ubuntu-24.04` records glibc 2.39 as required because of them. The same source and runner are on upstream `main`, so this is not caused by the branch.

In an `ubuntu:24.04` container under Docker Desktop on the Mac, with glibc 2.39, all four start. With the checkers in that container and the clients on the Mac, `tests/labs.py --graphs 64` passes for all nine languages and `tests/faults.py` rejects its 414 requests. The two engine crates built from source in a Debian 12 container, on arm64 with Rust 1.95, give a `stateright-both` that starts there. `docs/install.md` now names the glibc versions and the Windows runtime.

### The `check` job on `1f1ff17`

The fifth run was `ci.yml` on `1f1ff17`, after the license fix and the change to `docs/install.md`. Its `check` job passed every step on `ubuntu-24.04`, with the toolchains and the counts of the second run. `make docs` built 96 pages with the real Markdown package, and `tests/site.py` tested 105 at desktop and mobile widths, the changed installation page among them. The `native`, `pages` and `release` jobs run on `main` only and were skipped.

### `make scale`

The fourth run also ran `make scale` on `ubuntu-24.04`. All nine languages and the Rust control gave the expected line at 1,000, 10,000, 100,000 and 1,000,000 states on both checkers: 80 runs, no failure. Each figure below is one run on a shared runner, so small differences mean nothing.

| One million states | TL wall time | TL peak MiB | Upstream wall time | Upstream peak MiB |
|---|---:|---:|---:|---:|
| Rust control | 0.2 s | 245 | 0.3 s | 217 |
| Go | 9.4 s | 678 | 9.2 s | 740 |
| C | 12.5 s | 813 | 12.8 s | 880 |
| C++ | 14.0 s | 885 | 14.2 s | 953 |
| Python | 19.7 s | 676 | 18.5 s | 743 |
| JavaScript | 14.8 s | 700 | 15.4 s | 752 |
| Java | 9.6 s | 1206 | 9.5 s | 1311 |
| C# | 8.5 s | 762 | 7.9 s | 829 |
| Swift | 20.7 s | 622 | 20.7 s | 689 |
| Kotlin | 9.9 s | 1297 | 9.2 s | 1347 |

The same 80 runs passed on the Mac with the memory sample left out, because that sample reads Linux procfs.

## Merge of upstream `main` at `7a82946`

Upstream `main` moved 52 commits after `1e12dfc`: releases 0.4.0 and 0.5.0, the Rattle and TLA+ frontends, asyncio programs, `stateright/2` and fairness in CTL* queries. It was merged into this branch on 2026-12-23. The results above predate the merge.

Seven files conflicted. Most conflicts were language counts and tables, which now hold both sides. `tools/notices.py` is upstream's version, which contains the same `tlx-base` 0.3.1 exception. These files merged without a conflict but needed a change:

- The C# and Kotlin packages, the Kotlin POM's Java dependency and `tests/install.sh` moved from 0.3.0 to 0.5.0, like the other libraries.
- The Kotlin client runs over the Java client, so it now speaks `stateright/2` with no change to the library. The scripted peer of its checks answered with `stateright/1` and was updated. It also sends an empty expansion now, which makes 108 checks.
- The scripted peer of `tests/conformance.py` always answered with `stateright/2`. The C# and Swift clients, which still used `stateright/1`, would then have refused every fault for its version alone. The merge made the peer answer with the version it was asked in. The next section removes that change again.
- `PROTOCOL.md`, `README.md` and `CHANGELOG.md` named what the new clients did not have yet. The next section removes these statements.

These ran on the Mac after the merge and passed: `tests/conformance.py`, `tests/ctlstar.py`, `tests/test_histories.py`, `tests/faults.py`, `tests/labs.py --graphs 512`, `tests/oracle.py --count 10000`, the unit checks of all nine languages, `examples/prepare-vote/test.sh`, and the C# and Swift parts of `tests/install.sh`. `docs/build.py` built 101 pages with a stand-in for the Markdown package. The Maven, package, benchmark, sanitizer, lint, TLC, React, Rattle and TLA+ steps were not run on the merge.

## Blocks and CTL* fairness

This closes the gap that the merge left between the three new clients and the six original ones.

- **Blocks.** The C# and Swift clients implement `stateright/2`. As in the other clients, a block ends early at 1 MiB, and a callback failure after its first row is kept until the engine asks for that row. The callback is not asked again.
- **CTL* fairness.** `CtlStar` and `ctlStar` accept fairness assumptions in all three clients. A CTL* violation may carry a path only if the query has assumptions, and that path must repeat.
- **C# cancellation.** Nothing is written while a block is computed, so the client looks at the token before each row.
- **C# action names.** A name with an unpaired surrogate has no UTF-8 form. It fails in its own row and not when the block is encoded, so it follows the rule for callback failures.
- **Java client.** It kept only unchecked exceptions for later. Kotlin callbacks can throw checked ones, for example `IOException`, and such a failure beyond a limit aborted the check. The Java client now keeps every failure. This is the only change to one of the six original clients on this branch.
- **`tests/conformance.py`.** The scripted peer is upstream's again, because all nine clients use `stateright/2`.

The unit checks now cover failures beyond a limit and one-time failures. C# and Swift run them with `SR_BATCH` at 1, 2, 3 and 4096 and also check rows larger than a block. The scripted peers send a valid report after each invalid request, so a client that answers the request is caught. C# has 206 checks, Kotlin 154 and Swift 9 test cases. Eleven defects were put into copies of the C# and Swift clients one at a time, for example retrying a failed callback or keeping half a row. The checks caught each of them.

A tree of 1,000,001 states with one invariant, on the Mac with Stateright-TL. Before is one run, after is the median of three.

| Client | Single rows | Blocks | Client peak, single rows | Client peak, blocks |
|---|---:|---:|---:|---:|
| C# | 7.9 s | 0.5 s | 299 MiB | 304 MiB |
| Swift | 18.5 s | 1.8 s | 261 MiB | 304 MiB |

The channel example gains less, because replaying its long traces takes most of the time. At 100,001 states C# went from about 5 s to 4 s and Swift from about 17 s to 11 s.

The same checks as after the merge ran again on the Mac and passed. The same steps were not run.

### On Linux, `3bcdf92`

`ci.yml` ran on the fork at `3bcdf92` and did not pass ([run](https://github.com/SovereignWallet-Network/stateright-frontends/actions/runs/51519916792)). The Swift tests hung and the job reached its limit of 30 minutes. `make check` had passed, as had the CTL* and history checks, the unit checks of the six original clients and the 206 C# checks. The Kotlin checks, `make conformance`, the sanitizers and every later step did not run.

- **Cause.** The Swift client killed the checker, waited for it, and only then closed its input. Foundation on Linux reports an exit only once every process that inherited its status socket has ended. A checker that is a shell script leaves its child behind, and a child that reads input waits for the client. The scripted peer that waits with `head` was the first such checker in the tests. It hangs only if `head` has started before the client stops the script.
- **Effect.** The client has had this order since its first version. It concerns a wrapper script around a checker, on Linux, when a check stops early. The three checkers themselves do not hang: 40 checks with a failing callback took the same time with either order for each of them.
- **Fix.** The client closes its channels before it waits. A new case sends its request late, so the child is always running.
- **Checked** in a `swift:6.4.3-noble` container for arm64 on the Mac, with checkers built from this tree. The old client hangs in the new case and leaves the process list of the CI run. The fixed client passes it, 200 stops of the original peer, and all 9 test cases. On the Mac the 9 test cases and `make conformance` pass too.

`ci.yml` has not run on the fix.

## What was not run

| Item | Reason |
|---|---|
| The scripted-peer checks on Windows | They need a POSIX shell and skip there by design. The same faults are checked on Linux and macOS. |
| The Windows checkers without the Visual C++ runtime | All four import `VCRUNTIME140.dll`, which does not come with Windows. The runner has it. `docs/install.md` names it. |
| `stateright-both` on other systems with a glibc older than 2.39 | Only Debian 12 was tried. Ubuntu 22.04 and RHEL 9 have still older versions. |

## Remaining

1. **Target framework.** The C# projects target the framework bundled with the SDK that builds them. With the CI change, `tools/packages.sh` builds the package with the .NET 8 SDK, so it targets `net8.0`. `tests/install.sh` runs outside the checkout, where `global.json` does not apply, so it packs and consumes with the newest SDK on the runner. An explicit `net8.0` in the projects would remove this dependence on the building SDK, at the cost of restoring a targeting pack on newer SDKs.
2. **Links in the guide pages.** `docs/build.py` rewrites relative links in a language README to `ANRGUSC/stateright-frontends` on `main`. For these three guides the targets exist there only once the branch is merged upstream.
3. **Timeouts and cancellation.** C# accepts a `CancellationToken`. Swift and Kotlin have neither, as Java has neither. `SR_TIMEOUT_MS` works for all.
4. **Kotlin failure types.** The layer inherits the Java client's failures: `IOException` for most, and `IndexOutOfBoundsException`, `IllegalArgumentException` or a Gson exception for some malformed reports.
5. **Windows.** The C# library uses no Unix-only API. Its scripted-peer checks skip on Windows. Swift supports macOS and Linux only.
6. **Benchmark reference files.** `benchmarks/linux.csv` and `benchmarks/results/` have no rows for the three clients. `benchmarks/README.md` now says so.

`RELEASE.md` was left unchanged. It holds the notes of release 0.3.0, which had six clients.

## Observations on existing files, left unchanged

- The Java client accepts graph statistics sent as JSON strings, for example `"edges":"1"`, because Gson converts them. The C# and Swift clients reject that report. The Kotlin checks therefore omit this one fault.
- `examples/prepare-vote/test.sh`, the Makefile and `tools/distribute.py` assume each crate's own `target/` directory. A host-wide Cargo `target-dir` breaks them. Here `CARGO_TARGET_DIR` was exported for the script, and `engine/target/release` and `engine-upstream/target/release` hold symbolic links to the built checkers.
- After release 0.5.0, `java/README.md`, `go/README.md` and the Java command in `docs/lessons.py` still name version 0.3.0.
- `asyncio.yml`, `rattle.yml` and `tla.yml` run on a push to any branch, unlike the publishing jobs. A fork runs them too unless they are disabled.
- On macOS, `make -C c channel` and `make -C cpp channel` leave `channel.dSYM` directories that `.gitignore` does not cover.
- The Linux archive's `stateright-both` does not start on a glibc older than 2.39, as described above. `docs/install.md` now says so. Building the archive on an older image would remove the requirement.
- The `release` job of `ci.yml` uploads everything in `dist/`. After this branch that includes the NuGet package, the Kotlin jar and POM, and the Swift source archive.
