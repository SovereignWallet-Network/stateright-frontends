// Client regressions against the installed checkers. Run by `make unit`. Exits nonzero on failure.
using Anrgusc.Stateright;
using static Anrgusc.Stateright.Fairness;
using static Anrgusc.Stateright.Formula;
using static Anrgusc.Stateright.Property;

var passed = 0;

void Expect(bool condition, string what)
{
    if (!condition) throw new InvalidOperationException("failed: " + what);
    passed++;
}

void Throws<TException>(Action action, string what)
    where TException : Exception
{
    try
    {
        action();
    }
    catch (TException)
    {
        passed++;
        return;
    }
    throw new InvalidOperationException("accepted: " + what);
}

Backend[] backends = [Backend.TL, Backend.Upstream, Backend.Both];

// Duplicate labels, equal-but-distinct objects, several initial states and every replay rejection.
void KeysParallelEdgesAndReplay()
{
    Node[] initial = [new(0), new(0), new(1)];
    var model = new Model<Node>(
        initial,
        s => s.Id == 0 ? [("send Δ", new Node(1)), ("send Δ", new Node(2))] : [],
        s => s.Id);
    foreach (var backend in backends)
    {
        var report = model.Check(
            new Options { Backend = backend },
            Reachable<Node>("target", s => s.Id == 2),
            Reachable<Node>("missing", s => s.Id == 3));
        Expect(report.Complete == new Stats(3, 4, 1), $"{backend} graph of three keys");
        Expect(report.Results[1].Verdict == Verdict.Unreachable && report.Results[1].Trace is null, "missing");
        var trace = report.Results[0].Trace!;
        Expect(report.Results[0].Verdict == Verdict.Witness, "witness");
        Expect(ReferenceEquals(trace.Start, initial[0]), "the first snapshot of a key is the one kept");
        Expect(trace.Prefix.Count == 1 && trace.Cycle.Count == 0, "shortest witness");
        Expect(trace.Prefix[0] is { Slot: 1, Action: "send Δ", To.Id: 2 }, "second of two equal labels");

        model.Replay(trace);
        var end = new Hop<Node>(-1, "", new Node(2));
        model.Replay(trace with { Prefix = [.. trace.Prefix, end] });
        model.Replay(trace with { Cycle = [end] });
        model.Replay(trace with { Prefix = [new(-1, "", new Node(0)), .. trace.Prefix] }, Mode.Tlc);
        Trace<Node> With(params Hop<Node>[] prefix) => trace with { Prefix = prefix };
        Throws<ArgumentException>(() => model.Replay(trace with { Start = new Node(9) }), "initial state");
        Throws<ArgumentException>(() => model.Replay(With(new Hop<Node>(1, "send", new Node(2)))), "action");
        Throws<ArgumentException>(() => model.Replay(With(new Hop<Node>(0, "send Δ", new Node(2)))), "slot");
        Throws<ArgumentException>(() => model.Replay(With(new Hop<Node>(2, "send Δ", new Node(2)))), "slot range");
        Throws<ArgumentException>(() => model.Replay(With(new Hop<Node>(1, "send Δ", new Node(1)))), "target");
        Throws<ArgumentException>(() => model.Replay(With(new Hop<Node>(-1, "", new Node(0)))), "stutter");
        Throws<ArgumentException>(
            () => model.Replay(With(new Hop<Node>(-1, "send Δ", new Node(0))), Mode.Tlc),
            "labelled stutter");
        Throws<ArgumentException>(() => model.Replay(trace with { Prefix = [], Cycle = trace.Prefix }), "open cycle");
    }
}

// Records compare by value, so newly allocated equal snapshots are one state without a key function.
void StructuralEquality()
{
    var model = new Model<Pair>(
        [new Pair(0, 0), new Pair(0, 0)],
        s => s.Left < 2 ? [("left", s with { Left = s.Left + 1 }), ("both", new Pair(s.Left + 1, 0))] : []);
    var report = model.Check(Invariant<Pair>("bounded", s => s.Left <= 2));
    Expect(report.Complete == new Stats(3, 5, 2), "equal records are interned once");
    Expect(report.Results[0].Verdict == Verdict.Verified, "bounded");
}

// One batch, three queries, three different fairness assumptions on the same formula.
void FairnessIsIsolated()
{
    var model = new Model<bool>([false], s => s ? [] : [("drop", false), ("ack", true)]);
    var done = Atom<bool>("done", s => s);
    var ack = Step<bool>("ack", (_, action, _) => action == "ack");
    foreach (var backend in backends)
    {
        var report = model.Check(
            new Options { Backend = backend },
            Ltl("weakly fair", done.Eventually(), Weak(ack)),
            Ltl("unfair", done.Eventually()),
            Ltl("strongly fair", done.Eventually(), Strong(ack)),
            Ltl("duplicate atom name", Atom<bool>("done", s => !s).Eventually()));
        Expect(
            report.Results.Select(r => r.Verdict).SequenceEqual(
                [Verdict.Verified, Verdict.Violated, Verdict.Verified, Verdict.Verified]),
            $"{backend} keeps assumptions with their query");
        Expect(report.Results[1].Trace!.Cycle[0].Action == "drop", "the loss repeats");
    }
}

// CTL* is decided at every initial state. The second one fails AF done.
void BranchingAndInitialStates()
{
    var model = new Model<int>([1, 0], s => s == 0 ? [("wait", 0), ("ack", 1)] : []);
    var done = Atom<int>("done", s => s == 1);
    var recovery = done.Eventually().Exists().Always().ForAll();
    foreach (var backend in backends)
    {
        var report = model.Check(
            new Options { Backend = backend },
            CtlStar("AG EF done", recovery),
            CtlStar("AF done", done.Eventually().ForAll()),
            CtlStar("E GF done", done.Eventually().Always().Exists()),
            AlwaysReachable<int>("direct", s => s == 1));
        Verdict[] expected = backend == Backend.TL
            ? [Verdict.Verified, Verdict.Violated, Verdict.Verified, Verdict.Verified]
            : [Verdict.Inconclusive, Verdict.Inconclusive, Verdict.Inconclusive, Verdict.Verified];
        Expect(report.Results.Select(r => r.Verdict).SequenceEqual(expected), $"{backend} branching verdicts");
        Expect(report.Complete == new Stats(2, 3, 0), "both initial states are explored at depth zero");
        if (backend == Backend.TL)
            Expect(
                report.Results[1].Trace is { Start: 0, Prefix.Count: 0, Cycle.Count: 0 },
                "the failing initial state");
    }
    var wait = Step<int>("wait", (_, action, _) => action == "wait");
    var certain = done.Eventually().ForAll();
    var fair = model.Check(
        CtlStar("unfair", certain),
        CtlStar("fair", certain, Weak(Step<int>("ack", (_, action, _) => action == "ack"))),
        CtlStar("irrelevant", certain, Weak(wait))).Results;
    Expect(
        fair.Select(r => r.Verdict).SequenceEqual([Verdict.Violated, Verdict.Verified, Verdict.Violated]),
        "fairness restricts the path quantifier");
    Expect(fair[0].Trace is { Prefix.Count: 0, Cycle.Count: 0 }, "no path without fairness");
    Expect(fair[2].Trace is { Start: 0, Cycle.Count: > 0 }, "a fair path refutes the claim");
    Throws<ArgumentException>(() => CtlStar("unbound", recovery & done.Eventually()), "unbound path");
    Throws<ArgumentException>(() => CtlStar("step", wait.Next().Exists()), "step atom in CTL*");
    Throws<ArgumentException>(() => Ltl("quantified", recovery), "quantifier in LTL");
    Throws<ArgumentException>(() => Weak(done), "fairness on a state atom");
}

void Bounds()
{
    var model = new Model<int>([0], s => s < 3 ? [("step", s + 1)] : []);
    var eventual = Ltl("eventual", Atom<int>("done", s => s == 3).Eventually());
    Limits[] bounds =
    [
        new() { States = 1 },
        new() { Edges = 1 },
        new() { Depth = 1 },
        new() { ProductNodes = 1 },
        new() { ProductEdges = 1 },
    ];
    for (var i = 0; i < bounds.Length; i++)
    {
        var report = model.Check(new Options { Limits = bounds[i] }, eventual);
        Expect(report.Results[0] is { Verdict: Verdict.Inconclusive, Trace: null, Reason.Length: > 0 }, "bounded");
        Expect((report.Complete is not null) == (i >= 3), "only a product bound keeps the graph statistics");
    }
    Expect(model.Check(new Options { Limits = new() { States = 4 } }, eventual).Complete!.States == 4, "exact");
}

// A failing callback aborts the check with its own exception. A dead end is an empty row instead.
void FailuresAreNotDeadEnds()
{
    var ok = Invariant<int>("ok", _ => true);
    var model = new Model<int>([0], _ => []);
    Expect(model.Check(ok).Complete == new Stats(1, 1, 0), "a dead end is a legitimate row");
    Throws<DivideByZeroException>(
        () => new Model<int>([0], _ => throw new DivideByZeroException()).Check(ok),
        "failing transition callback");
    Throws<IOException>(
        () => new Model<int>([0], s => s == 0 ? [("go", 1)] : throw new IOException("disk")).Check(ok),
        "failure after the first row keeps its type");
    Throws<FormatException>(
        () => model.Check(Invariant<int>("bad", _ => throw new FormatException())),
        "failing predicate");
    Throws<ArgumentException>(() => new Model<int>([0], _ => [("", 0)]).Check(ok), "empty action label");
    Throws<ArgumentException>(() => new Model<int>([], _ => []), "no initial state");
    Throws<ArgumentException>(() => model.Check(ok, ok), "duplicate property names");
    Throws<ArgumentException>(() => model.Check(), "no property");
    Throws<ArgumentException>(() => model.Check(new Options { Limits = new() { States = -1 } }, ok), "limit");
    Throws<CheckerException>(() => model.Check(new Options { Engine = "missing-checker-7fd1" }, ok), "engine");
    Throws<CheckerException>(
        () => model.Check(new Options { Backend = Backend.Upstream, Engine = "stateright-engine" }, ok),
        "a checker other than the selected backend");
    using var cancelled = new CancellationTokenSource();
    cancelled.Cancel();
    Throws<OperationCanceledException>(() => model.Check(new Options(), [ok], cancelled.Token), "cancellation");
}

// A block may reach past the state where the search stops. A failure there counts only if the search
// gets to its row, and the callback is not asked twice.
void FailuresWaitForTheirRow()
{
    var ok = Invariant<int>("ok", _ => true);
    var batch = Environment.GetEnvironmentVariable("SR_BATCH");
    try
    {
        foreach (var size in new[] { "1", "2", "3", "4096" })
        {
            Environment.SetEnvironmentVariable("SR_BATCH", size);
            var endless = new Model<int>(
                [0],
                s => s == 6 ? throw new DivideByZeroException() : [($"go {s}", s + 1), ("stay", s)]);
            // An unpaired surrogate has no UTF-8 form, so this name fails like a callback.
            var unnamed = new Model<int>(
                [0],
                s => s < 8 ? [(s == 6 ? "\ud800" : $"go {s}", s + 1), ("stay", s)] : []);
            foreach (var backend in new[] { Backend.TL, Backend.Upstream })
            {
                foreach (var limits in new Limits[] { new() { States = 5 }, new() { Depth = 5 }, new() { Edges = 11 } })
                    foreach (var model in new[] { endless, unnamed })
                        Expect(
                            model.Check(new Options { Backend = backend, Limits = limits }, ok)
                                .Results[0].Verdict == Verdict.Inconclusive,
                            $"failure beyond a limit, blocks of {size}");
                Throws<DivideByZeroException>(
                    () => endless.Check(new Options { Backend = backend }, ok),
                    $"failure within the search, blocks of {size}");
                Throws<ArgumentException>(
                    () => unnamed.Check(new Options { Backend = backend }, ok),
                    $"invalid name within the search, blocks of {size}");

                var attempts = 0;
                var error = new IOException("once");
                var flaky = new Model<int>([0], s =>
                {
                    if (s == 2 && ++attempts == 1) throw error;
                    return s < 4 ? [("step", s + 1)] : [];
                });
                try
                {
                    flaky.Check(new Options { Backend = backend }, ok);
                    throw new InvalidOperationException("retried a failed callback");
                }
                catch (IOException e)
                {
                    Expect(ReferenceEquals(e, error) && attempts == 1, "the original exception of the only attempt");
                }
                Expect(
                    flaky.Check(new Options { Backend = backend }, ok).Results[0].Verdict == Verdict.Verified,
                    "a failure does not outlive its check");
            }
        }
    }
    finally
    {
        Environment.SetEnvironmentVariable("SR_BATCH", batch);
    }

    // Nothing is written while a block is computed, so cancellation must be noticed between rows.
    using var cancelled = new CancellationTokenSource();
    var last = 0;
    var chain = new Model<int>([0], s =>
    {
        last = Math.Max(last, s);
        if (s == 50) cancelled.Cancel();
        return s < 1000 ? [("step", s + 1)] : [];
    });
    Throws<OperationCanceledException>(() => chain.Check(new Options(), [ok], cancelled.Token), "cancelled block");
    Expect(last == 50, "no row after the cancellation");
}

// Each row exceeds the size of a block, so every block ends after one row.
void WideRows()
{
    const int Width = 140_000;
    var model = new Model<int>(
        [0],
        s => s < 3 ? Enumerable.Range(0, Width).Select(i => new Transition<int>("go", s + 1)) : []);
    foreach (var backend in new[] { Backend.TL, Backend.Upstream })
        Expect(
            model.Check(new Options { Backend = backend }, Invariant<int>("ok", _ => true)).Complete
                == new Stats(4, 3 * Width + 1, 3),
            $"{backend} counts every parallel edge");
}

// A scripted peer answers one request with one line. Every fault must surface as a CheckerException.
void MalformedReports()
{
    if (OperatingSystem.IsWindows()) return;
    const string Good =
        """{"version":"stateright/2","backend":"stateright-tl","complete":{"states":1,"edges":1,"depth":0},"results":[{"verdict":"Verified"}]}""";
    const string Stutter = """{"start":0,"prefix":[{"slot":-1,"action":"","to":0}],"cycle":[]}""";
    var model = new Model<int>([0], _ => [("tick", 0)]);
    var ok = Invariant<int>("ok", _ => true);
    var directory = Directory.CreateTempSubdirectory("stateright-checks");
    try
    {
        Report<int> Run(string script, Property<int>? property = null)
        {
            var path = Path.Combine(directory.FullName, "peer.sh");
            File.WriteAllText(path, "#!/bin/sh\nIFS= read -r request\n" + script + "\n");
            if (!OperatingSystem.IsWindows())
                File.SetUnixFileMode(path, UnixFileMode.UserRead | UnixFileMode.UserWrite | UnixFileMode.UserExecute);
            return model.Check(new Options { Engine = path }, property ?? ok);
        }
        string Say(string reply) => $"printf '%s\\n' '{reply}'";
        // A client that answers the request instead of refusing it goes on to accept the report. The peer
        // stays until the answer arrives, so that writing it cannot fail.
        string Ask(string request) =>
            Say($$"""{"version":"stateright/2",{{request}}}""") + "\n" + Say(Good) + "\nhead -c 1 >/dev/null";
        string Result(string result) => Say(Good.Replace("""{"verdict":"Verified"}""", result));

        Expect(Run(Say(Good)).Results[0].Verdict == Verdict.Verified, "the unmodified peer is accepted");
        Expect(
            Run(Ask("\"expand\":0,\"count\":1")).Results[0].Verdict == Verdict.Verified,
            "so is one that asks for the only row");
        (string Name, string Script)[] faults =
        [
            ("early exit", "exit 3"),
            ("late exit", Say(Good) + "\nexit 5"),
            ("not JSON", Say("stateright")),
            ("not an object", Say("[]")),
            ("version", Say(Good.Replace("stateright/2", "stateright/1"))),
            ("missing version", Say(Good.Replace("\"version\":\"stateright/2\",", ""))),
            ("backend", Say(Good.Replace("stateright-tl", "stateright"))),
            ("unknown expansion", Ask("\"expand\":999,\"count\":1")),
            ("negative expansion", Ask("\"expand\":-1,\"count\":1")),
            ("fractional expansion", Ask("\"expand\":0.5,\"count\":1")),
            ("empty expansion", Ask("\"expand\":0,\"count\":0")),
            ("expansion without a count", Ask("\"expand\":0")),
            ("state count", Say(Good.Replace("\"states\":1", "\"states\":77"))),
            ("typed statistics", Say(Good.Replace("\"edges\":1", "\"edges\":\"1\""))),
            ("depth", Say(Good.Replace("\"depth\":0", "\"depth\":1"))),
            ("result count", Say(Good.Replace("""{"verdict":"Verified"}""", ""))),
            ("missing results", Say(Good.Replace("\"results\"", "\"result\""))),
            ("unknown verdict", Result("""{"verdict":"Maybe"}""")),
            ("violation without a trace", Result("""{"verdict":"Violated"}""")),
            ("verdict of another query kind", Result("""{"verdict":"Unreachable"}""")),
            ("inconclusive without a reason", Result("""{"verdict":"Inconclusive"}""")),
            ("inconclusive with a trace", Result($$"""{"verdict":"Inconclusive","reason":"x","trace":{{Stutter}}}""")),
            ("decisive without statistics", Say(Good.Replace("\"complete\":{\"states\":1,\"edges\":1,\"depth\":0},", ""))),
            ("illegal stutter", Result($$"""{"verdict":"Violated","trace":{{Stutter}}}""")),
            ("cycle on an invariant", Result(
                """{"verdict":"Violated","trace":{"start":0,"prefix":[],"cycle":[{"slot":0,"action":"tick","to":0}]}}""")),
            ("unknown trace state", Result(
                """{"verdict":"Violated","trace":{"start":0,"prefix":[{"slot":0,"action":"tick","to":4}],"cycle":[]}}""")),
            ("wrong trace label", Result(
                """{"verdict":"Violated","trace":{"start":0,"prefix":[{"slot":0,"action":"tock","to":0}],"cycle":[]}}""")),
        ];
        foreach (var (name, script) in faults) Throws<CheckerException>(() => Run(script), name);

        // Only a CTL* violation under fairness may come with a path, and that path must repeat.
        var never = Atom<int>("never", _ => false).Eventually().ForAll();
        var plain = CtlStar("plain", never);
        var fair = CtlStar("fair", never, Weak(Step<int>("tick", (_, _, _) => true)));
        const string Tick = """{"slot":0,"action":"tick","to":0}""";
        string Violated(string prefix, string cycle) => Result(
            $$$"""{"verdict":"Violated","trace":{"start":0,"prefix":[{{{prefix}}}],"cycle":[{{{cycle}}}]}}""");
        foreach (var property in new[] { plain, fair })
        {
            Expect(Run(Violated("", ""), property).Results[0].Verdict == Verdict.Violated, "a failing initial state");
            Throws<CheckerException>(() => Run(Violated(Tick, ""), property), "CTL* path that ends");
        }
        Throws<CheckerException>(() => Run(Violated("", Tick), plain), "CTL* path without fairness");
        Expect(Run(Violated(Tick, Tick), fair).Results[0].Trace is { Cycle.Count: 1 }, "a fair path");
    }
    finally
    {
        directory.Delete(true);
    }
}

try
{
    KeysParallelEdgesAndReplay();
    StructuralEquality();
    FairnessIsIsolated();
    BranchingAndInitialStates();
    Bounds();
    FailuresAreNotDeadEnds();
    FailuresWaitForTheirRow();
    WideRows();
    MalformedReports();
    Console.WriteLine($"{passed} C# checks passed");
    return 0;
}
catch (Exception e)
{
    Console.Error.WriteLine(e);
    return 1;
}

// A class has reference equality, so equal nodes need the key function.
sealed class Node(int id)
{
    public int Id => id;
}

sealed record Pair(int Left, int Right);
