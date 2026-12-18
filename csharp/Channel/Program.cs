// The shared channel contract of tests/README.md: backend, mode, packet count and state bound.
using System.Globalization;
using Anrgusc.Stateright;
using static Anrgusc.Stateright.Fairness;
using static Anrgusc.Stateright.Formula;
using static Anrgusc.Stateright.Property;

try
{
    var backend = args.Length > 0 ? Backends.Parse(args[0]) : Backend.TL;
    var mode = args.Length > 1 ? Enum.Parse<Mode>(args[1]) : Mode.Terminal;
    var n = args.Length > 2 ? int.Parse(args[2], CultureInfo.InvariantCulture) : 1;
    if (n < 1) throw new ArgumentException("invalid count");
    var limit = args.Length > 3 ? long.Parse(args[3], CultureInfo.InvariantCulture) : 0;

    var channel = new Model<int>(
        [0],
        i => i < 0 ? [("retry", -i - 1)]
            : i < n ? [("loss", -i - 1), ("deliver", i + 1)]
            : []);
    var done = Atom<int>("done", i => i == n);
    var send = Step<int>("send", (_, action, _) => action == "deliver");
    var either = done | !done;
    var report = channel.Check(
        new Options { Backend = backend, Mode = mode, Limits = new Limits { States = limit } },
        Invariant<int>("safe", i => Math.Abs(i) <= n),
        Reachable<int>("backoff", i => i < 0),
        Invariant<int>("lossless", i => i >= 0),
        Ltl("live", done.Eventually()),
        Ltl("weak", done.Eventually(), Weak(send)),
        Ltl("strong", done.Eventually(), Strong(send)),
        Ltl("response", (!done).LeadsTo(done)),
        Ltl("stable", done.Always().Eventually()),
        Ltl("recurs", done.Eventually().Always()),
        Ltl("first", send.Next()),
        Ltl("until", (!done).Until(done)),
        Ltl("operators", (either.WeakUntil(done) & done.Release(either)).Implies(either).Always()),
        AlwaysReachable<int>("recover", i => i == n));

    var graph = report.Complete ?? new Stats(0, 0, 0);
    Console.WriteLine($"{report.Backend.Id()} {graph.States} {graph.Edges} {graph.Depth}");
    foreach (var result in report.Results)
    {
        if (result.Trace is not null) channel.Replay(result.Trace, mode);
        Console.WriteLine($"{result.Name} {result.Verdict} {result.Reason}".TrimEnd());
    }
    return 0;
}
catch (Exception e)
{
    // An unhandled exception would end the process with a signal instead of an exit status.
    Console.Error.WriteLine(e);
    return 1;
}
