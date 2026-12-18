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

// A scripted peer answers one request with one line. Every fault must surface as a CheckerException.
void MalformedReports()
{
    if (OperatingSystem.IsWindows()) return;
    const string Good =
        """{"version":"stateright/1","backend":"stateright-tl","complete":{"states":1,"edges":1,"depth":0},"results":[{"verdict":"Verified"}]}""";
    const string Stutter = """{"start":0,"prefix":[{"slot":-1,"action":"","to":0}],"cycle":[]}""";
    var model = new Model<int>([0], _ => [("tick", 0)]);
    var ok = Invariant<int>("ok", _ => true);
    var directory = Directory.CreateTempSubdirectory("stateright-checks");
    try
    {
        Report<int> Run(string script)
        {
            var path = Path.Combine(directory.FullName, "peer.sh");
            File.WriteAllText(path, "#!/bin/sh\nIFS= read -r request\n" + script + "\n");
            if (!OperatingSystem.IsWindows())
                File.SetUnixFileMode(path, UnixFileMode.UserRead | UnixFileMode.UserWrite | UnixFileMode.UserExecute);
            return model.Check(new Options { Engine = path }, ok);
        }
        string Say(string reply) => $"printf '%s\\n' '{reply}'";
        string Result(string result) => Say(Good.Replace("""{"verdict":"Verified"}""", result));

        Expect(Run(Say(Good)).Results[0].Verdict == Verdict.Verified, "the unmodified peer is accepted");
        (string Name, string Script)[] faults =
        [
            ("early exit", "exit 3"),
            ("late exit", Say(Good) + "\nexit 5"),
            ("not JSON", Say("stateright")),
            ("not an object", Say("[]")),
            ("version", Say(Good.Replace("stateright/1", "stateright/2"))),
            ("missing version", Say(Good.Replace("\"version\":\"stateright/1\",", ""))),
            ("backend", Say(Good.Replace("stateright-tl", "stateright"))),
            ("unknown expansion", Say("""{"version":"stateright/1","expand":999}""")),
            ("fractional expansion", Say("""{"version":"stateright/1","expand":0.5}""")),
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
