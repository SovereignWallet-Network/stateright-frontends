# C# and .NET

Install a [checker](../README.md#start-with-one-library) and a .NET SDK. The library implements [stateright/2](../PROTOCOL.md#blocks-of-rows) with `System.Diagnostics.Process` and `System.Text.Json`. It has no NuGet dependencies. The projects target the framework bundled with the installed SDK, so a build restores nothing. The sources stay within C# 12 for the .NET 8 SDK and later.

```sh
dotnet build csharp/Channel -c Release --artifacts-path bin/csharp
dotnet bin/csharp/bin/Channel/release/Channel.dll stateright Terminal 4
dotnet bin/csharp/bin/Channel/release/Channel.dll stateright-tl Tlc 4
```

From a consuming project, run `dotnet add reference /absolute/path/to/stateright-frontends/csharp/Stateright/Stateright.csproj`. Alternatively, `dotnet pack csharp/Stateright -c Release` produces the `Anrgusc.Stateright` package. The model checker runs in a subprocess, so the library needs a platform that can start one.

The [public API](Stateright/) lives in the `Anrgusc.Stateright` namespace. Use a record, a struct, a string or a tuple for state, since these compare by value. The optional third argument to `Model` maps a snapshot to a key with stable `Equals` and `GetHashCode`. Classes and arrays compare by reference, so give them a key. Never mutate interned states.

```csharp
using Anrgusc.Stateright;
using static Anrgusc.Stateright.Fairness;
using static Anrgusc.Stateright.Formula;
using static Anrgusc.Stateright.Property;

var model = new Model<bool>([false], s => s ? [] : [("drop", false), ("ack", true)]);
var done = Atom<bool>("done", s => s);
var ack = Step<bool>("ack", (_, action, _) => action == "ack");
var report = model.Check(
    Ltl("progress", done.Eventually()),
    Ltl("fair progress", done.Eventually(), Weak(ack)));
foreach (var result in report.Results)
{
    Console.WriteLine($"{result.Name} {result.Verdict} {result.Reason}");
    if (result.Trace is { } trace)
    {
        model.Replay(trace, report.Mode);
        Console.WriteLine(string.Join(" ", trace.Cycle.Select(hop => hop.Action)));
    }
}
```

The verdicts are `Violated` (repeat `drop`) and `Verified`. A transition is a `Transition<TState>` or an `(action, target)` tuple. An empty row is a dead end. See [Channel](Channel/Program.cs) for `Backend.Upstream`, `Mode.Tlc`, bounds and per-query fairness.

Use `Invariant`, `Reachable` or `AlwaysReachable` with a state predicate. Compose `Atom` and `Step` using `!`, `&`, `|`, `Implies`, `Next`, `Always`, `Eventually`, `Until`, `WeakUntil`, `Release` and `LeadsTo`. Pass the result to `Ltl` followed by optional `Weak` or `Strong` step assumptions. Each assumption applies to its own query.

`Options` selects `Backend`, `Mode`, [`Limits`](../PROTOCOL.md#wire-contract) and an `Engine` path. A null engine selects the backend executable on PATH. Zero disables a bound. A null `Complete` indicates partial exploration. Check each verdict and the `Reason` of an Inconclusive result.

`Check` is synchronous and callbacks run on the calling thread. An exception from a callback ends the checker process and propagates unchanged. A checker that fails to start, exits abnormally or breaks the protocol raises `CheckerException`. Invalid properties, limits or labels raise `ArgumentException`. The overload with a `CancellationToken` kills the process on cancellation. A running callback needs its own deadline.

`Replay` re-runs a trace against the model. It raises `ArgumentException` for the wrong initial state, action, slot or target, an illegal stutter and an open cycle. `Check` replays every returned trace before it returns.

```sh
dotnet build csharp/Checks -c Release --artifacts-path bin/csharp
dotnet bin/csharp/bin/Checks/release/Checks.dll
```

The [checks](Checks/Program.cs) need all three executables on PATH. They cover equal labels, keys, several initial states, isolated fairness, bounds, callback failures at several block sizes, cancellation, replay rejection and a scripted peer that sends malformed reports.

## Compare the engines

The library defaults to Stateright-TL. Set `new Options { Backend = Backend.Both }` to compare TL and original Stateright. Install all three executables for this mode. See the [capability table](../README.md#select-a-backend) and [recording and replay](../docs/replay.md).

## Branching-time checks

For the retry model above, the client can always reach an acknowledgement, but one path drops every attempt. The following checks distinguish those claims.

```csharp
var result = model.Check(
    CtlStar("AG EF done", done.Eventually().Exists().Always().ForAll()),
    CtlStar("AF done", done.Eventually().ForAll()),
    CtlStar("E GF done", done.Eventually().Always().Exists()));
```

The results are `Verified`, `Violated` and `Verified`. Each `Exists()` or `ForAll()` binds the whole path formula to its left. Use only state atoms in the formula. A violation identifies a failing initial state in `Trace.Start` with an empty prefix and cycle.

Pass `Weak(step)` or `Strong(step)` after the formula to restrict every path quantifier to fair paths. A violated universal claim may then include a path with a repeating cycle. Fairness on CTL* needs an engine from this source revision. v0.5.0 rejects it.

Use `AlwaysReachable` for a direct AG EF check on both engines. General `CtlStar` queries return `Inconclusive` on the upstream and comparison backends.
