# Notes on the C#, Swift and Kotlin clients

Working notes for the branch `add-swift-kotlin-csharp`. They record what the branch adds, what was checked, and what remains before these three clients match the six existing ones. The branch lives in a fork and has not been proposed upstream.

## What the branch adds

| Client | Location | Approach |
|---|---|---|
| C# | `csharp/` | Implements `stateright/1` with `System.Diagnostics.Process` and `System.Text.Json`. No NuGet dependencies. |
| Swift | `swift/` | SwiftPM package. Implements `stateright/1` with Foundation only. macOS and Linux. |
| Kotlin | `kotlin/` | Kotlin/JVM layer over `java/`. No second protocol implementation. |

Each has a library, the channel example of `tests/README.md`, unit tests and a README. Shared files changed: `Makefile` (`examples`, `unit`), `tests/conformance.py` (`PROGRAMS`, a counted fault total), `.gitignore`, and the affected tables and counts in `README.md` and `tests/README.md`.

## What was run

### On the Mac

Host: Apple M1, macOS 26. Swift 6.4.4, .NET SDK 11.0.101, kotlinc 2.5.0 on JDK 17, plus the toolchains of the six existing clients. C and C++ needed Homebrew's json-c paths on the command line: `CPPFLAGS=-I/opt/homebrew/include LDFLAGS=-L/opt/homebrew/lib` and the same two flags inside `CC` and `CXX`.

| Command | Result |
|---|---|
| `make engines` | Both checkers and `stateright-both` built. |
| `make examples` | All nine examples built. |
| `make conformance` | 1,404 verdict checks across 9 frontends, 324 shared pairs. 81 invalid engine responses rejected. Malformed requests to both checkers rejected. |
| `make unit` | Existing suites passed. C#: 109 checks. Swift: 7 XCTest cases. Kotlin: 107 checks. |
| `make faults` | 414 malformed requests rejected. Unaffected by this branch. |
| `make lessons` | 8 lessons and 8 faults in each of the six existing languages. Unaffected by this branch. |

The six existing clients were also run alone against the final shared files, by restricting `PROGRAMS` to them: 936 verdict checks, 216 pairs, 54 fault injections, the totals `tests/README.md` gave before this branch. No client fails any conformance query.

The fault injections only require a positive exit status. Each of the nine faults was also checked to fail for its intended reason in C# and Swift, for example `illegal stutter` for the bad trace and `checker exited with 5` for the late exit. Kotlin fails them through the Java client.

The README examples were compiled and run from projects outside the checkout: a C# project with a `ProjectReference`, a Swift package with `.package(path:)`, and a Kotlin file against the built jar. `dotnet pack` produced `Anrgusc.Stateright.0.3.0.nupkg` offline. Compiling the Swift sources for an iOS target stops at the package's own `#error`.

### On a Linux runner

The `check` job of `.github/workflows/ci.yml` was run on this branch in the fork, on `ubuntu-24.04`, with the workflow file unchanged. The image ships a .NET SDK, Swift and kotlinc, and the job used those. Its log does not show their versions.

| Step | Result |
|---|---|
| `make ci` | Passed. C#: 109 checks. Swift: 7 XCTest cases. Kotlin: 107 checks. 1,404 verdict checks, 324 shared pairs, 81 invalid engine responses rejected. |
| `make exhaustive randomized faults tlc` | Passed. These cover the six existing clients and the engines. |
| `mvn -f java/pom.xml install`, `tests/install.sh` | Passed. Six existing clients. |
| `benchmarks/run.py --repeat 2` | Passed, with rows for the three new programs on both checkers. |
| `make docs`, `tests/site.py` | Passed. 69 pages built, 78 tested. |
| `tools/packages.sh` | Passed. Six existing clients. |

This was the second attempt. The first stopped at `mvn -f java/pom.xml install`, where Maven Central answered HTTP 429, before the benchmark, documentation and package steps. Both attempts ran the same commit.

## What was not run

On the Mac, only the commands in its table ran. `make check`, `make sanitize`, `make exhaustive`, `make randomized`, `make tlc`, `make benchmark`, `make docs`, `tests/site.py`, `tests/install.sh` and `tools/packages.sh` ran on the Linux runner alone. `make sanitize` uses `-no-pie` and LeakSanitizer, which macOS does not support. `make benchmark` needs Linux procfs. The documentation build needs Markdown, Pygments and Playwright, which the Mac did not have.

Not run anywhere:

| Item | Reason |
|---|---|
| The `native` job (`platforms.yml`) on Linux, macOS and Windows | It runs only on `main`, and covers the six existing clients. |
| The new clients on Windows, and on a macOS runner | No job builds them there. Swift supports macOS and Linux only. |
| C# on a known .NET version other than 11.0.101 | The Mac had SDK 11.0.101. The runner log does not show which SDK it used. |
| `mvn -f kotlin/pom.xml install` | `kotlin-maven-plugin` is not in the local Maven cache and nothing was downloaded. Maven parsed the POM and stopped at plugin resolution. The runner installs only `java/pom.xml`. The verified Kotlin build is the `kotlinc` line in `make examples`. |

## Remaining for parity

1. **Lab drivers.** `tests/labs.py` has no driver for these clients. Each needs a `lab` program with the graph, stress and lesson selectors for the eight labs, so that `make lessons` and `make exhaustive` cover it.
2. **Documentation site.** `docs/lessons.py` and `docs/build.py` know six languages. The three READMEs are not rendered as site pages, and the eight lessons have no C#, Swift or Kotlin code.
3. **CI for three operating systems.** `.github/workflows/ci.yml` and `platforms.yml` do not install or pin a .NET SDK, Swift or kotlinc. `make examples` now needs all three. The `ubuntu-24.04` image ships them, so the `check` job passes there with whatever versions the image has. `macos-15` and `windows-2025` were not tried. The native distribution jobs do not build the two-phase commit example in these languages.
4. **Install smoke test.** `tests/install.sh` does not install or run the new packages outside the checkout, and `tools/packages.sh` does not bundle them or compare their `LICENSE` copies.

Also open:

- **Target framework.** The C# projects target the framework bundled with the installed SDK. This avoids restoring a targeting pack, but a package built that way targets whatever SDK built it. Pin a framework such as `net8.0` once CI fixes the SDK.
- **Timeouts and cancellation.** C# accepts a `CancellationToken`. Swift and Kotlin have neither, as Java has neither. `SR_TIMEOUT_MS` works for all.
- **Kotlin failure types.** The layer inherits the Java client's failures: `IOException` for most, and `IndexOutOfBoundsException`, `IllegalArgumentException` or a Gson exception for some malformed reports.
- **Windows.** The C# code uses no Unix-only API in the library. Its scripted-peer checks skip on Windows. Swift supports macOS and Linux only.
- **Benchmarks and release notes.** `benchmarks/README.md` and `RELEASE.md` describe six clients.

## Observations on existing files, left unchanged

- The Java client accepts graph statistics sent as JSON strings, for example `"edges":"1"`, because Gson converts them. The C# and Swift clients reject that report. The Kotlin checks therefore omit this one fault.
- `examples/prepare-vote/test.sh` and the Makefile assume each crate's own `target/` directory. A host-wide Cargo `target-dir` breaks both. Here `CARGO_TARGET_DIR` was exported for the script, and `engine/target/release` and `engine-upstream/target/release` hold symbolic links to the built checkers.
- On macOS, `make -C c channel` and `make -C cpp channel` leave `channel.dSYM` directories that `.gitignore` does not cover.
