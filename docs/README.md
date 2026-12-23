# Learn Stateright Frontends

[Open the searchable documentation](https://anrgusc.github.io/stateright-frontends/) to switch languages within a lesson and replay example traces.

Start with [installation](install.md), then read [modeling a protocol](guide.md) and [replaying a failure](replay.md). For a worked integration, try [the mixed-version Raft upgrade](../go/examples/raft/). See also [troubleshooting](troubleshooting.md), [time and memory](../benchmarks/README.md), [validation](../tests/README.md) and the [client protocol](../PROTOCOL.md).

## Follow one lab in nine general-purpose clients

| Language | Setup and API | Tested source |
|---|---|---|
| Python | [Guide](../python/) | [lab.py](../python/lab.py) |
| C | [Guide](../c/) | [lab.c](../c/lab.c) |
| C++ | [Guide](../cpp/) | [lab.cpp](../cpp/lab.cpp) |
| Go | [Guide](../go/) | [main.go](../go/examples/lab/main.go) |
| Java | [Guide](../java/) | [Lab.java](../java/Lab.java) |
| JavaScript and TypeScript | [Guide](../javascript/) | [lab.js](../javascript/lab.js) and [retry.ts](../javascript/retry.ts) |
| C# | [Guide](../csharp/) | [Program.cs](../csharp/Lab/Program.cs) |
| Swift | [Guide](../swift/) | [main.swift](../swift/Examples/Lab/main.swift) |
| Kotlin | [Guide](../kotlin/) | [Lab.kt](../kotlin/Lab.kt) |

The [release](https://github.com/ANRGUSC/stateright-frontends/releases/latest) includes the searchable site. Extract the documentation ZIP and open index.html. Switch languages on any lesson to see the corresponding code. Each lesson includes a working program, a switch that introduces a fault and an interactive counterexample.

With the executables on PATH, try `python3 python/lab.py commit both 0`. Change the last argument to 1 for the faulty version. The other drivers have the same three positional arguments.

| Lesson | Question |
|---|---|
| counter | Can an increment cross the bound? |
| mutex | Can a safe lock starve a client? |
| delivery | Does fairness rule out infinite packet loss? |
| election | Why must a voter remember its choice? |
| commit | What if a coordinator forgets a decision on recovery? |
| consensus | Why inherit an accepted value from a quorum? |
| framing | What does the real CRC implementation reject? |
| repair | Can retrying a write apply it twice? |

## React components

The [React example](../examples/react/README.md) uses the JavaScript client to check a mounted component. It finds a slow response that overwrites newer data and verifies the fix.

## Rattle examples

The [Rattle frontend guide](../rattle/README.md) covers the experimental native-worker adapter with the official unproved compiler or optional rattlec. The nine-language eight-lab suite above is unchanged. Rattle has its own two examples and compiler-mode comparison:

- [Lossy channel](../rattle/channel.rt) and [temporal properties](../rattle/channel.py) explore delivery, weak and strong fairness, and bounds with both checkers.
- [Mailbox](../rattle/mailbox.rt) and [replay driver](../rattle/mailbox.py) find a newest-first ordering violation and check the FIFO variant.
- [Guard comparison](../rattle/compare_guards.py) demonstrates a transition accepted by the unproved compiler and stopped by the guarded preview.

On the searchable site, select Rattle under Languages for the dedicated walkthrough.

## TLA+ specifications

The [TLA+ frontend](../tla/README.md) checks existing `.tla` and `.cfg` files with Stateright-TL and answers CTL* queries about them. It is a standalone command and is not part of the lab suite.

## Build the offline site

From the root, install `python3 -m pip install -r docs/requirements.txt` into a virtual environment. Run `make docs` and open site/index.html. With Playwright and a Chrome installation, `python3 tests/site.py` tests mobile and desktop layout, search, navigation and replay. The build derives source excerpts from the runnable labs, verifies fresh sample traces against expected verdicts, and checks internal file links. GitHub Actions uploads the offline ZIP. The Pages job publishes only from a public main branch when GitHub Pages is configured for GitHub Actions.
