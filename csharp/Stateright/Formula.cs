namespace Anrgusc.Stateright;

/// <summary>An immutable temporal expression. Each distinct object is compiled once, by identity.</summary>
public sealed class Formula<TState>
{
    internal string Op { get; }
    internal string Name { get; }
    internal Formula<TState>? Left { get; }
    internal Formula<TState>? Right { get; }
    internal Func<TState, bool>? StateTest { get; }
    internal Func<TState, string, TState, bool>? StepTest { get; }
    internal bool HasStep { get; }
    internal bool Quantified { get; }
    internal bool Path { get; }

    internal Formula(
        string op,
        string name = "",
        Formula<TState>? left = null,
        Formula<TState>? right = null,
        Func<TState, bool>? stateTest = null,
        Func<TState, string, TState, bool>? stepTest = null)
    {
        (Op, Name, Left, Right, StateTest, StepTest) = (op, name, left, right, stateTest, stepTest);
        HasStep = stepTest is not null || left is { HasStep: true } || right is { HasStep: true };
        Quantified = op is "exists" or "forall"
            || left is { Quantified: true }
            || right is { Quantified: true };
        // Boolean combinations propagate unbound path operators. A quantifier binds its operand.
        Path = op switch
        {
            "state" or "step" or "exists" or "forall" => false,
            "not" => left!.Path,
            "and" or "or" or "implies" => left!.Path || right!.Path,
            _ => true,
        };
    }

    private Formula<TState> Unary(string op) => new(op, left: this);

    private Formula<TState> Binary(string op, Formula<TState> other)
    {
        ArgumentNullException.ThrowIfNull(other);
        return new(op, left: this, right: other);
    }

    public Formula<TState> Not() => Unary("not");

    public Formula<TState> Next() => Unary("next");

    public Formula<TState> Always() => Unary("always");

    public Formula<TState> Eventually() => Unary("eventually");

    /// <summary>Some path from the current state satisfies this formula.</summary>
    public Formula<TState> Exists() => Unary("exists");

    /// <summary>Every path from the current state satisfies this formula.</summary>
    public Formula<TState> ForAll() => Unary("forall");

    public Formula<TState> And(Formula<TState> other) => Binary("and", other);

    public Formula<TState> Or(Formula<TState> other) => Binary("or", other);

    public Formula<TState> Implies(Formula<TState> other) => Binary("implies", other);

    public Formula<TState> Until(Formula<TState> other) => Binary("until", other);

    public Formula<TState> WeakUntil(Formula<TState> other) => Binary("weak_until", other);

    public Formula<TState> Release(Formula<TState> other) => Binary("release", other);

    /// <summary>G(this → F other).</summary>
    public Formula<TState> LeadsTo(Formula<TState> other) => Binary("leads_to", other);

    public static Formula<TState> operator !(Formula<TState> a) => a.Not();

    public static Formula<TState> operator &(Formula<TState> a, Formula<TState> b) => a.And(b);

    public static Formula<TState> operator |(Formula<TState> a, Formula<TState> b) => a.Or(b);
}

public static class Formula
{
    /// <summary>A predicate on one state.</summary>
    public static Formula<TState> Atom<TState>(string name, Func<TState, bool> test)
    {
        ArgumentNullException.ThrowIfNull(test);
        return new("state", Names.Label(name), stateTest: test);
    }

    /// <summary>A predicate on one real transition: source, action and target.</summary>
    public static Formula<TState> Step<TState>(string name, Func<TState, string, TState, bool> test)
    {
        ArgumentNullException.ThrowIfNull(test);
        return new("step", Names.Label(name), stepTest: test);
    }
}

/// <summary>A fairness assumption on one class of real transitions.</summary>
public sealed class Fairness<TState>
{
    public Formula<TState> Taken { get; }
    public bool Strong { get; }

    internal Fairness(Formula<TState> taken, bool strong)
    {
        ArgumentNullException.ThrowIfNull(taken);
        if (taken.StepTest is null) throw new ArgumentException("fairness requires a step atom");
        (Taken, Strong) = (taken, strong);
    }
}

public static class Fairness
{
    /// <summary>The class is taken infinitely often if it is eventually continuously enabled.</summary>
    public static Fairness<TState> Weak<TState>(Formula<TState> step) => new(step, false);

    /// <summary>The class is taken infinitely often if it is enabled infinitely often.</summary>
    public static Fairness<TState> Strong<TState>(Formula<TState> step) => new(step, true);
}

/// <summary>One named query. Fairness assumptions apply to this query only.</summary>
public sealed class Property<TState>
{
    public string Name { get; }
    internal string Kind { get; }
    internal Formula<TState> Formula { get; }
    internal IReadOnlyList<Fairness<TState>> Fair { get; }

    internal Property(string kind, string name, Formula<TState> formula, IEnumerable<Fairness<TState>> fair)
    {
        ArgumentNullException.ThrowIfNull(formula);
        ArgumentNullException.ThrowIfNull(fair);
        (Kind, Name, Formula, Fair) = (kind, Names.Label(name), formula, fair.ToArray());
        if (Fair.Any(a => a is null)) throw new ArgumentNullException(nameof(fair));
        if (kind == "ctlstar")
        {
            if (formula.HasStep) throw new ArgumentException("CTL* requires state atoms");
            if (formula.Path) throw new ArgumentException("CTL* paths require Exists() or ForAll()");
        }
        else if (formula.Quantified)
        {
            throw new ArgumentException("path quantifiers require CtlStar()");
        }
    }
}

public static class Property
{
    /// <summary>The predicate holds in every reachable state.</summary>
    public static Property<TState> Invariant<TState>(string name, Func<TState, bool> test) =>
        new("invariant", name, Formula.Atom(name, test), []);

    /// <summary>Some reachable state satisfies the predicate.</summary>
    public static Property<TState> Reachable<TState>(string name, Func<TState, bool> test) =>
        new("reach", name, Formula.Atom(name, test), []);

    /// <summary>From every reachable state, some path reaches the predicate. This is AG EF.</summary>
    public static Property<TState> AlwaysReachable<TState>(string name, Func<TState, bool> test) =>
        new("recover", name, Formula.Atom(name, test), []);

    /// <summary>Every path satisfies the formula under the given fairness assumptions.</summary>
    public static Property<TState> Ltl<TState>(
        string name,
        Formula<TState> formula,
        params Fairness<TState>[] fair) => new("ltl", name, formula, fair);

    /// <summary>
    /// Check a CTL* state formula at every initial state. Every path quantifier ranges over the paths
    /// that satisfy all the fairness assumptions.
    /// </summary>
    public static Property<TState> CtlStar<TState>(
        string name,
        Formula<TState> formula,
        params Fairness<TState>[] fair) => new("ctlstar", name, formula, fair);
}
