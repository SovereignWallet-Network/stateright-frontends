namespace Anrgusc.Stateright;

/// <summary>The checker process that answers a batch of queries.</summary>
public enum Backend
{
    /// <summary>Stateright-TL, started as <c>stateright-engine</c>.</summary>
    TL,

    /// <summary>Original Stateright, started as <c>stateright-upstream</c>.</summary>
    Upstream,

    /// <summary>Both checkers compared by <c>stateright-both</c>.</summary>
    Both,
}

public static class Backends
{
    /// <summary>The identifier that the checker reports in its final message.</summary>
    public static string Id(this Backend backend) => backend switch
    {
        Backend.TL => "stateright-tl",
        Backend.Upstream => "stateright",
        Backend.Both => "both",
        _ => throw new ArgumentOutOfRangeException(nameof(backend)),
    };

    /// <summary>The executable looked up on PATH when <see cref="Options.Engine"/> is null.</summary>
    public static string Executable(this Backend backend) => backend switch
    {
        Backend.TL => "stateright-engine",
        Backend.Upstream => "stateright-upstream",
        Backend.Both => "stateright-both",
        _ => throw new ArgumentOutOfRangeException(nameof(backend)),
    };

    public static Backend Parse(string id) => id switch
    {
        "stateright-tl" => Backend.TL,
        "stateright" => Backend.Upstream,
        "both" => Backend.Both,
        _ => throw new ArgumentException($"unknown backend {id}", nameof(id)),
    };
}

/// <summary>How dead ends are completed. Terminal adds one stutter at a dead end, Tlc at every state.</summary>
public enum Mode
{
    Terminal,
    Tlc,
}

public enum Verdict
{
    Verified,
    Violated,
    Witness,
    Unreachable,
    Inconclusive,
}

/// <summary>Exploration bounds. Zero leaves a bound unrestricted. The product bounds apply to Stateright-TL.</summary>
public sealed record Limits
{
    public long States { get; init; }
    public long Edges { get; init; }
    public long Depth { get; init; }
    public long ProductNodes { get; init; }
    public long ProductEdges { get; init; }
}

public sealed record Options
{
    public Backend Backend { get; init; } = Backend.TL;
    public Mode Mode { get; init; } = Mode.Terminal;
    public Limits Limits { get; init; } = new();

    /// <summary>Path or name of the checker executable. Null selects the backend's executable on PATH.</summary>
    public string? Engine { get; init; }
}

/// <summary>One labelled step to a successor. A tuple converts implicitly.</summary>
public readonly record struct Transition<TState>(string Action, TState To)
{
    public static implicit operator Transition<TState>((string Action, TState To) pair) =>
        new(pair.Action, pair.To);
}

/// <summary>One step of a trace. Slot is the index in the source row, or −1 for a synthetic stutter.</summary>
public sealed record Hop<TState>(int Slot, string Action, TState To);

public sealed record Trace<TState>(
    TState Start,
    IReadOnlyList<Hop<TState>> Prefix,
    IReadOnlyList<Hop<TState>> Cycle);

public sealed record Result<TState>(string Name, Verdict Verdict, string Reason, Trace<TState>? Trace);

public sealed record Stats(int States, long Edges, int Depth);

/// <summary>Results in property order. A null <see cref="Complete"/> indicates partial exploration.</summary>
public sealed record Report<TState>(
    Backend Backend,
    Mode Mode,
    Stats? Complete,
    IReadOnlyList<Result<TState>> Results);

/// <summary>Checker startup, execution or protocol failure. No claim was established.</summary>
public sealed class CheckerException : Exception
{
    public CheckerException(string message)
        : base(message) { }

    public CheckerException(string message, Exception inner)
        : base(message, inner) { }
}
