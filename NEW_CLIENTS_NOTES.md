# Notes on the C#, Swift and Kotlin clients

Working notes for the branch `add-swift-kotlin-csharp`. They record what the branch adds, what was checked, and what remains before these three clients match the six original ones. The branch lives in a fork and has not been proposed upstream.

## What the branch adds

| Client | Location | Approach |
|---|---|---|
| C# | `csharp/` | Implements `stateright/1` with `System.Diagnostics.Process` and `System.Text.Json`. No NuGet dependencies. |
| Swift | `swift/` | SwiftPM package. Implements `stateright/1` with Foundation only. macOS and Linux. |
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

`ci.yml` and `platforms.yml` were each run once in the fork on the parity commit, `651fa58`. All four jobs stopped at their first C# build, so nothing after that build has run on a runner.

| Job | Passed before the stop | Stopped at |
|---|---|---|
| `check` on `ubuntu-24.04` | Toolchain setup, the `check` target and the examples of the six original clients. | `dotnet build csharp/Channel` in `make ci`. |
| `engines` on `ubuntu-24.04`, `macos-15` and `windows-2025` | Both engines, the C, C++ and Go labs, `mvn -f java/pom.xml install`, and compiling the Java and Kotlin labs. | `dotnet build csharp/Lab` in `tools/distribute.py`. |

The error was `MSB3644`: no reference assemblies for `.NETFramework,Version=v0.0`. `csharp/Directory.Build.props` set `TargetFramework` to `net$(BundledNETCoreAppTargetFrameworkVersion)`. The .NET 8 SDK defines that property in `Microsoft.NET.Sdk.DefaultItems.props`, which it reads after `Directory.Build.props`, so the value was `net`. SDK 11 defines it before that file is read, which is why the Mac built. The first runner job used the image's default SDK, whose version its log does not show. Each project file now sets `TargetFramework` itself, where the property is defined under both SDKs.

The fix was checked on the Mac with SDK 11.0.101: `make unit conformance lessons` from a clean C# build, and the C# lines of `tests/install.sh`. For the .NET 8 SDK it rests on reading that SDK's sources. It has not run on a runner.

The run did show three things:

- `actions/setup-dotnet@v6` installed SDK 8.0.428, and the `global.json` step selected it, on all three systems.
- kotlinc was 2.4.21 on `ubuntu-24.04` and 2.5.0 on `macos-15` and `windows-2025`.
- The Kotlin lab compiled through the argument file on all three systems, Windows included. It did not get to run.

## What was not run

Nothing below has run to the end since the parity work. All of it needs a hosted runner or a download.

| Item | Reason |
|---|---|
| The edited `ci.yml` and `platforms.yml` past the first C# build | The run above stopped there. The steps before it passed, `actions/setup-dotnet@v6` and the `global.json` step included. |
| C# under the .NET 8 SDK | The Mac has SDK 11.0.101 only. The runner builds under 8.0 failed on the target framework before compiling any source, and the fix has not run under 8.0. The sources hold to C# 12, which the compiler enforces. The framework calls were checked against .NET 8 by reading, not by a compiler. |
| `mvn -f kotlin/pom.xml install` | `kotlin-maven-plugin` is not in the local Maven cache and nothing was downloaded. CI now runs it, and `tests/install.sh` and `tools/packages.sh` depend on its output. The POM names Kotlin 2.5.0. The `ubuntu-24.04` image listed kotlinc 2.4.21 on 2026-12-18, so the smoke test there compiles the channel with an older compiler than the one that built the jar. |
| Markdown rendering and `tests/site.py` | Markdown and Playwright are not installed on the Mac. |
| The new clients on macOS and Windows runners | `platforms.yml` builds them there. On Windows `kotlinc` is a batch file, and `cmd.exe` splits bare arguments at `=` and `;`. `tools/distribute.py` therefore passes the compiler options in an argument file. The Kotlin lab compiled that way on all three runners. No new lab driver has run on a runner, and the C# and Swift labs have not been built on one. |
| The Swift lab on Linux | It needs the zlib headers. The existing C lab needs them too, and both workflows already provide them. |
| `make scale`, `make benchmark` | They need Linux procfs. `benchmarks/scale.py` picks up the new drivers from `tests/labs.py`. |
| `make check`, `make sanitize`, `make randomized`, `make tlc` | Not rerun. The parity work does not touch what they cover. They passed in the runner job above. |

## Remaining

1. **A passing CI run on the branch.** The one run so far stopped at the C# target framework. Run `ci.yml` and `platforms.yml` again in the fork with that fix and fix what they show next. The items in the table above are the likely places.
2. **Target framework.** The C# projects target the framework bundled with the SDK that builds them. With the CI change, `tools/packages.sh` builds the package with the .NET 8 SDK, so it targets `net8.0`. `tests/install.sh` runs outside the checkout, where `global.json` does not apply, so it packs and consumes with the newest SDK on the runner. An explicit `net8.0` in the projects would remove this dependence on the building SDK, at the cost of restoring a targeting pack on newer SDKs.
3. **Links in the guide pages.** `docs/build.py` rewrites relative links in a language README to `ANRGUSC/stateright-frontends` on `main`. For these three guides the targets exist there only once the branch is merged upstream.
4. **Timeouts and cancellation.** C# accepts a `CancellationToken`. Swift and Kotlin have neither, as Java has neither. `SR_TIMEOUT_MS` works for all.
5. **Kotlin failure types.** The layer inherits the Java client's failures: `IOException` for most, and `IndexOutOfBoundsException`, `IllegalArgumentException` or a Gson exception for some malformed reports.
6. **Windows.** The C# library uses no Unix-only API. Its scripted-peer checks skip on Windows. Swift supports macOS and Linux only.
7. **Benchmark reference files.** `benchmarks/linux.csv` and `benchmarks/results/` have no rows for the three clients. `benchmarks/README.md` now says so.

`RELEASE.md` was left unchanged. It holds the notes of release 0.3.0, which had six clients.

## Observations on existing files, left unchanged

- The Java client accepts graph statistics sent as JSON strings, for example `"edges":"1"`, because Gson converts them. The C# and Swift clients reject that report. The Kotlin checks therefore omit this one fault.
- `examples/prepare-vote/test.sh`, the Makefile and `tools/distribute.py` assume each crate's own `target/` directory. A host-wide Cargo `target-dir` breaks them. Here `CARGO_TARGET_DIR` was exported for the script, and `engine/target/release` and `engine-upstream/target/release` hold symbolic links to the built checkers.
- On macOS, `make -C c channel` and `make -C cpp channel` leave `channel.dSYM` directories that `.gitignore` does not cover.
- The `release` job of `ci.yml` uploads everything in `dist/`. After this branch that includes the NuGet package, the Kotlin jar and POM, and the Swift source archive.
