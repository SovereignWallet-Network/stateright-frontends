# Installation

Start with **one engine installation and one language package**. Both engines run locally, and the host library owns the protocol callbacks. Use the latest [GitHub release](https://github.com/ANRGUSC/stateright-frontends/releases/latest) for prebuilt engines and language packages or build a checkout.

Install the library and engine bundle from the same release. Version 0.5.0 uses `stateright/1`. Later libraries use `stateright/2` and need an engine built from the same revision. Newer engines still accept `stateright/1` clients. Rebuild local harnesses and generate fresh evidence when upgrading from an earlier version.

## Install checker executables

Extract the engine ZIP for your operating system and CPU into a single directory. The archive includes stateright-engine (TL), stateright-upstream (original Stateright), stateright-both (comparison), and stateright-history (history checking). Keep them together. Compare the archive's SHA-256 digest with SHA256SUMS from the release. On Unix, mark all four files executable and add the directory to PATH. For example, after extracting into $HOME/.local/bin run the following commands.

```sh
chmod +x "$HOME/.local/bin/stateright-engine" "$HOME/.local/bin/stateright-upstream" "$HOME/.local/bin/stateright-both" "$HOME/.local/bin/stateright-history"
export PATH="$HOME/.local/bin:$PATH"
command -v stateright-engine stateright-upstream stateright-both stateright-history
```

In Windows PowerShell, extract into a dedicated directory, then use `$env:Path = "$HOME\stateright;$env:Path"` if the executables are in that folder. Run `Get-Command stateright-engine,stateright-upstream,stateright-both,stateright-history` to confirm.

The prebuilt Linux executables are for x86-64 systems with glibc. `stateright-both` needs glibc 2.39 or newer, as in Ubuntu 24.04 and Debian 13. The others need 2.34. Run `ldd --version` to see the installed version. On an older system `stateright-both` stops because `GLIBC_2.39` is not found. Build the engines there from source as shown below, or use one checker at a time. In a container the glibc of the image counts, not that of the host.

The prebuilt Windows executables are for x86-64 and need the Microsoft Visual C++ runtime, which is not part of Windows. If Windows reports that `VCRUNTIME140.dll` is missing, install the x64 [Visual C++ Redistributable](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist).

## Get the examples

```sh
git clone https://github.com/ANRGUSC/stateright-frontends.git
cd stateright-frontends
```

For a source build use Rust 1.90, Cargo and Git. Skip this step if you installed the binaries above.

```sh
cargo install --locked --path engine
cargo install --locked --path engine-upstream
export PATH="$HOME/.cargo/bin:$PATH"
```

The v0.5.0 bundle includes Stateright-TL v0.4 and nested CTL* support through its `ctlstar` query. It accepts state predicates, without fairness on the CTL* query (that needs a current source build); original Stateright does not implement that query. The same bundle includes `stateright-history`. Keep all comparison executables at the same Frontends revision.

## Pick your language

| Library | Quick start from the checkout | What the examples need |
|---|---|---|
| [Python](python.html) | `python3 -m pip install ./python` inside a virtual environment | Python 3.10+ |
| [Go](go.html) | `go -C go run ./examples/lab delivery both 0` | Go 1.23+ |
| [C](c.html) | `make -C c install PREFIX="$HOME/.local"` | C11, json-c and zlib for the lab |
| [C++](cpp.html) | `make -C cpp install PREFIX="$HOME/.local"` | C++17, C11, json-c and zlib for the lab |
| [Java](java.html) | `mvn -f java/pom.xml install` | JDK 17+, Maven |
| [JavaScript or TypeScript](javascript.html) | `npm install ./javascript` in the consuming project | Node 22.2+ for the lab, TypeScript for typed examples |
| [C#](csharp.html) | `dotnet run --project csharp/Lab -- delivery both 0` | .NET SDK 8+ |
| [Swift](swift.html) | `swift run --package-path swift Lab delivery both 0` | Swift 5.9+ on macOS or Linux, zlib for the lab |
| [Kotlin](kotlin.html) | `mvn -f kotlin/pom.xml install` after the Java install | JDK 17+, Maven, kotlinc for the examples |
| [Rattle (experimental)](rattle.html) | Follow the Rattle worker setup from the current checkout | Linux x86-64, Python 3.11+, prepared official Rattle or optional rattlec |

The shell examples use a Unix-like terminal. On macOS install json-c through Homebrew. On Windows the native clients are tested under MSYS2 UCRT64 with GCC, json-c and zlib. Use a semicolon between Windows Java classpath entries. The Swift client supports macOS and Linux only.

## Install the Rattle worker adapter

The experimental Rattle frontend runs from a source checkout and is not one of the release packages. Use the [Rattle guide](rattle.html) for the exact upstream compiler revision, required interfaces, engine commands and the optional guarded preview. The adapter compiles a Rattle model once and invokes it via Python for each successor request. It needs the Python client on `PYTHONPATH` or installed in your environment.

## First comparison

With Python installed, run `python3 python/lab.py delivery both 0`. Expect two states, three completed edges, depth one, and the following results.

```text
safe=Verified possible=Witness live=Violated weak=Verified strong=Verified
```

The sender can keep losing its packet. The witness shows that delivery can happen. The liveness counterexample shows why delivery need not happen. Fairness on the continuously enabled delivery step removes the loss-only execution.

## Install from release files

Pass the downloaded wheel to `python3 -m pip install` or the npm tarball to `npm install`. The native source bundles contain Makefiles. Keep the sibling C directory in the C++ bundle when installing. For Java, save both the JAR and the POM in the current directory and use `mvn install:install-file -Dfile=stateright-0.5.0.jar -DpomFile=stateright-0.5.0.pom`. For Go, use `go get github.com/ANRGUSC/stateright-frontends/go@v0.5.0` from a consumer module. Release 0.5.0 predates the C#, Swift and Kotlin clients. Build those three from a checkout.
