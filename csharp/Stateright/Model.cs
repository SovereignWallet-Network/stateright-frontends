using System.ComponentModel;
using System.Diagnostics;
using System.Runtime.ExceptionServices;
using System.Text;
using System.Text.Json;

namespace Anrgusc.Stateright;

/// <summary>
/// A finite transition system over immutable snapshots. One snapshot is kept per reachable key.
/// All callbacks run on the calling thread and must return the same rows when asked again.
/// </summary>
public sealed class Model<TState>
    where TState : notnull
{
    private const string Version = "stateright/2";

    // A block ends early at this many bytes, so large rows do not pile up.
    private const int BlockBytes = 1 << 20;
    private static readonly UTF8Encoding StrictUtf8 = new(false, true);

    private readonly TState[] _initial;
    private readonly Func<TState, IEnumerable<Transition<TState>>> _next;
    private readonly Func<TState, object> _key;

    /// <param name="initial">One or more initial states.</param>
    /// <param name="next">Ordered successors. An empty row is a dead end. An exception aborts the check.</param>
    /// <param name="key">Maps a snapshot to a value with stable Equals and GetHashCode. Defaults to the snapshot.</param>
    public Model(
        IEnumerable<TState> initial,
        Func<TState, IEnumerable<Transition<TState>>> next,
        Func<TState, object>? key = null)
    {
        ArgumentNullException.ThrowIfNull(initial);
        ArgumentNullException.ThrowIfNull(next);
        _initial = initial.ToArray();
        if (_initial.Length == 0) throw new ArgumentException("no initial states", nameof(initial));
        _next = next;
        _key = key ?? (static s => s);
    }

    private object Identify(TState state)
    {
        if (state is null) throw new ArgumentException("null state");
        return _key(state) ?? throw new ArgumentException("null state key");
    }

    private List<Transition<TState>> Row(TState state)
    {
        var row = _next(state) ?? throw new ArgumentException("transition callback returned null");
        var list = row.ToList();
        foreach (var t in list) Names.Label(t.Action);
        return list;
    }

    /// <summary>
    /// Re-run a trace against this model. Rejects the wrong initial state, action, slot or target,
    /// an illegal stutter and an open cycle. Replay checks an execution, not a temporal property.
    /// </summary>
    public void Replay(Trace<TState> trace, Mode mode = Mode.Terminal)
    {
        ArgumentNullException.ThrowIfNull(trace);
        if (!Enum.IsDefined(mode)) throw new ArgumentOutOfRangeException(nameof(mode));
        if (ReplayError(trace, mode) is { } why) throw new ArgumentException(why, nameof(trace));
    }

    // Returns the reason a trace fails, so that an exception from a callback is never mistaken for one.
    private string? ReplayError(Trace<TState> trace, Mode mode)
    {
        var start = Identify(trace.Start);
        var index = Array.FindIndex(_initial, s => Identify(s).Equals(start));
        if (index < 0) return "trace does not start in an initial state";
        var state = _initial[index];
        foreach (var (hops, closes) in new[] { (trace.Prefix, false), (trace.Cycle, true) })
        {
            var entry = Identify(state);
            foreach (var hop in hops)
            {
                var row = Row(state);
                if (hop.Slot == -1)
                {
                    if (hop.Action.Length != 0 || (mode != Mode.Tlc && row.Count != 0))
                        return "illegal stutter";
                }
                else if (hop.Slot >= 0 && hop.Slot < row.Count && row[hop.Slot].Action == hop.Action)
                {
                    state = row[hop.Slot].To;
                }
                else
                {
                    return "invalid action or slot";
                }
                if (!Identify(state).Equals(Identify(hop.To))) return "wrong target";
            }
            if (closes && !Identify(state).Equals(entry)) return "open cycle";
        }
        return null;
    }

    /// <summary>Check a batch of properties with Stateright-TL in Terminal mode and no bounds.</summary>
    public Report<TState> Check(params Property<TState>[] properties) =>
        Check(new Options(), properties, CancellationToken.None);

    public Report<TState> Check(Options options, params Property<TState>[] properties) =>
        Check(options, properties, CancellationToken.None);

    /// <summary>
    /// Start one checker process and answer all properties in a single batch. Cancellation kills the
    /// process. A running callback is not interrupted.
    /// </summary>
    /// <exception cref="CheckerException">The checker failed or broke the protocol.</exception>
    public Report<TState> Check(
        Options options,
        IEnumerable<Property<TState>> properties,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(options);
        ArgumentNullException.ThrowIfNull(properties);
        return new Session(this, options, properties.ToArray()).Run(cancellationToken);
    }

    // An action name with the step atoms that hold on it, or the state atoms alone.
    private readonly record struct Kind(string Name, int[] Truth)
    {
        public bool Equals(Kind other) => Name == other.Name && Truth.AsSpan().SequenceEqual(other.Truth);

        public override int GetHashCode()
        {
            var hash = new HashCode();
            hash.Add(Name);
            foreach (var id in Truth) hash.Add(id);
            return hash.ToHashCode();
        }
    }

    private sealed record WireHop(int Slot, string Action, int To);

    private sealed record WireTrace(int Start, List<WireHop> Prefix, List<WireHop> Cycle);

    private sealed record WireResult(string Verdict, string Reason, WireTrace? Trace);

    private sealed record WireReport(string Backend, Stats? Complete, List<WireResult> Results);

    private sealed class Session(Model<TState> model, Options options, Property<TState>[] properties)
    {
        private readonly Dictionary<object, int> _ids = new();
        private readonly List<TState> _states = new();
        private readonly Dictionary<Formula<TState>, int> _nodeIds = new(ReferenceEqualityComparer.Instance);
        private readonly List<(Formula<TState> Formula, int Left, int Right)> _nodes = new();

        // Rows name an action with its truth values by number, and likewise a state.
        private readonly Dictionary<Kind, uint> _stateKinds = new();
        private readonly Dictionary<Kind, uint> _actionKinds = new();

        // Kinds that the engine has not seen.
        private readonly List<int[]> _newStates = new();
        private readonly List<(JsonEncodedText Name, int[] Truth)> _newActions = new();
        private readonly MemoryStream _body = new();
        private readonly List<int> _truth = new();
        private (int Row, ExceptionDispatchInfo Error)? _failure;

        private int Intern(TState state)
        {
            var key = model.Identify(state);
            if (!_ids.TryGetValue(key, out var id))
            {
                id = _states.Count;
                _ids.Add(key, id);
                _states.Add(state);
            }
            return id;
        }

        private int Visit(Formula<TState>? formula)
        {
            if (formula is null) return 0;
            if (_nodeIds.TryGetValue(formula, out var known)) return known;
            int left = Visit(formula.Left), right = Visit(formula.Right), id = _nodes.Count;
            _nodeIds.Add(formula, id);
            _nodes.Add((formula, left, right));
            return id;
        }

        private static byte[] Json(Action<Utf8JsonWriter> write)
        {
            using var buffer = new MemoryStream();
            using (var writer = new Utf8JsonWriter(buffer)) write(writer);
            return buffer.ToArray();
        }

        private byte[] Request()
        {
            if (!Enum.IsDefined(options.Mode)) throw new ArgumentException("invalid mode");
            if (properties.Length == 0
                || properties.Any(p => p is null)
                || properties.Select(p => p.Name).Distinct(StringComparer.Ordinal).Count() != properties.Length)
                throw new ArgumentException("supply distinct named properties");
            var limits = new (string Name, long Value)[]
            {
                ("states", options.Limits.States),
                ("edges", options.Limits.Edges),
                ("depth", options.Limits.Depth),
                ("product_nodes", options.Limits.ProductNodes),
                ("product_edges", options.Limits.ProductEdges),
            };
            if (limits.Any(l => l.Value < 0)) throw new ArgumentException("invalid limit");
            var queries = properties
                .Select(p => (
                    p.Kind,
                    Root: Visit(p.Formula),
                    Fair: p.Fair.Select(a => (Id: Visit(a.Taken), a.Strong)).ToArray()))
                .ToArray();
            var initial = model._initial.Select(Intern).ToArray();
            return Json(w =>
            {
                w.WriteStartObject();
                w.WriteString("version", Version);
                w.WriteString("mode", options.Mode.ToString());
                w.WriteStartArray("initial");
                foreach (var id in initial) w.WriteNumberValue(id);
                w.WriteEndArray();
                w.WriteStartObject("limits");
                foreach (var (name, value) in limits)
                    if (value != 0) w.WriteNumber(name, value);
                w.WriteEndObject();
                w.WriteStartArray("nodes");
                foreach (var (formula, left, right) in _nodes)
                {
                    w.WriteStartObject();
                    w.WriteString("op", formula.Op);
                    w.WriteString("name", formula.Name);
                    w.WriteNumber("left", left);
                    w.WriteNumber("right", right);
                    w.WriteEndObject();
                }
                w.WriteEndArray();
                w.WriteStartArray("queries");
                foreach (var (kind, root, fair) in queries)
                {
                    w.WriteStartObject();
                    w.WriteString("kind", kind);
                    w.WriteNumber("root", root);
                    w.WriteStartArray("fair");
                    foreach (var (id, strong) in fair)
                    {
                        w.WriteStartObject();
                        w.WriteNumber("id", id);
                        w.WriteBoolean("strong", strong);
                        w.WriteEndObject();
                    }
                    w.WriteEndArray();
                    w.WriteEndObject();
                }
                w.WriteEndArray();
                w.WriteEndObject();
            });
        }

        // Appends the row of one state to the current block.
        private void Expand(TState source, BinaryWriter body)
        {
            _truth.Clear();
            for (var id = 0; id < _nodes.Count; id++)
                if (_nodes[id].Formula.StateTest is { } test && test(source)) _truth.Add(id);
            var state = new Kind("", _truth.ToArray());
            if (!_stateKinds.TryGetValue(state, out var kind))
            {
                _stateKinds.Add(state, kind = (uint)_stateKinds.Count);
                _newStates.Add(state.Truth);
            }
            var row = model.Row(source);
            body.Write(kind);
            body.Write((uint)row.Count);
            foreach (var t in row)
            {
                _truth.Clear();
                for (var id = 0; id < _nodes.Count; id++)
                    if (_nodes[id].Formula.StepTest is { } test && test(source, t.Action, t.To)) _truth.Add(id);
                var action = new Kind(t.Action, _truth.ToArray());
                if (!_actionKinds.TryGetValue(action, out kind))
                {
                    // Encoding rejects a name that is not valid Unicode, which is a failure of this row.
                    var name = JsonEncodedText.Encode(t.Action);
                    _actionKinds.Add(action, kind = (uint)_actionKinds.Count);
                    _newActions.Add((name, action.Truth));
                }
                body.Write(kind);
                body.Write((uint)Intern(t.To));
            }
        }

        private byte[] Definitions()
        {
            if (_newStates.Count + _newActions.Count == 0) return [];
            static void Truth(Utf8JsonWriter w, int[] truth)
            {
                w.WriteStartArray();
                foreach (var id in truth) w.WriteNumberValue(id);
                w.WriteEndArray();
            }
            var json = Json(w =>
            {
                w.WriteStartObject();
                w.WriteStartArray("states");
                foreach (var truth in _newStates) Truth(w, truth);
                w.WriteEndArray();
                w.WriteStartArray("actions");
                foreach (var (name, truth) in _newActions)
                {
                    w.WriteStartObject();
                    w.WriteString("name", name);
                    w.WritePropertyName("truth");
                    Truth(w, truth);
                    w.WriteEndObject();
                }
                w.WriteEndArray();
                w.WriteEndObject();
            });
            _newStates.Clear();
            _newActions.Clear();
            return json;
        }

        // Rows of `from` and of the known states after it, at most `count`.
        private byte[] Rows(int from, int count, CancellationToken cancellationToken)
        {
            _body.SetLength(0);
            // BinaryWriter is little-endian on every platform and writes integers without buffering.
            using var body = new BinaryWriter(_body, Encoding.UTF8, leaveOpen: true);
            var n = 0;
            for (; n < count && from + n < _states.Count && _body.Length < BlockBytes; n++)
            {
                // Nothing is written during a block, so a killed checker would go unnoticed.
                cancellationToken.ThrowIfCancellationRequested();
                if (_failure is { } failed && from + n == failed.Row)
                {
                    if (n != 0) break;
                    failed.Error.Throw();
                }
                var end = _body.Length;
                try
                {
                    Expand(_states[from + n], body);
                }
                catch (Exception e) when (n != 0 && !cancellationToken.IsCancellationRequested)
                {
                    // Only propagate this failure if the search reaches its row.
                    _failure = (from + n, ExceptionDispatchInfo.Capture(e));
                    _body.SetLength(end);
                    break;
                }
            }
            var kinds = Definitions();
            var block = new MemoryStream(12 + kinds.Length + (int)_body.Length);
            using var writer = new BinaryWriter(block);
            writer.Write((uint)n);
            writer.Write((uint)kinds.Length);
            writer.Write((uint)(_body.Length / 4));
            writer.Write(kinds);
            _body.WriteTo(block);
            return block.ToArray();
        }

        public Report<TState> Run(CancellationToken cancellationToken)
        {
            var request = Request();
            cancellationToken.ThrowIfCancellationRequested();
            var start = new ProcessStartInfo(options.Engine ?? options.Backend.Executable())
            {
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardInput = true,
                RedirectStandardOutput = true,
            };
            Process process;
            try
            {
                process = Process.Start(start) ?? throw new CheckerException("checker did not start");
            }
            catch (Exception e) when (e is Win32Exception or InvalidOperationException)
            {
                throw new CheckerException($"cannot start {start.FileName}: {e.Message}", e);
            }
            using (process)
            using (cancellationToken.Register(() => Kill(process)))
            {
                try
                {
                    return Decode(Converse(process, request, cancellationToken));
                }
                catch (CheckerException e) when (cancellationToken.IsCancellationRequested)
                {
                    throw new OperationCanceledException("check cancelled", e, cancellationToken);
                }
                finally
                {
                    Kill(process);
                    process.WaitForExit();
                }
            }
        }

        private static void Kill(Process process)
        {
            try
            {
                if (!process.HasExited) process.Kill(entireProcessTree: true);
            }
            catch (Exception e) when (e is InvalidOperationException or Win32Exception)
            {
                // The process has already exited.
            }
        }

        private WireReport Converse(Process process, byte[] request, CancellationToken cancellationToken)
        {
            // Raw byte streams keep the wire strictly UTF-8 without a byte order mark.
            var input = process.StandardInput.BaseStream;
            using var output = new StreamReader(process.StandardOutput.BaseStream, StrictUtf8);
            byte[] reply = [.. request, (byte)'\n'];
            while (true)
            {
                // Only the transport and the checker's own data are guarded. Rows runs callbacks
                // outside the guard, so their exceptions reach the caller unchanged.
                WireReport? report;
                int expand = 0, count = 0;
                try
                {
                    input.Write(reply);
                    input.Flush();
                    var line = output.ReadLine() ?? throw new CheckerException("checker exited without a report");
                    using var message = JsonDocument.Parse(line);
                    var root = message.RootElement;
                    if (root.GetProperty("version").GetString() != Version)
                        throw new CheckerException("protocol mismatch");
                    if (root.TryGetProperty("expand", out var id))
                    {
                        report = null;
                        expand = id.GetInt32();
                        count = root.GetProperty("count").GetInt32();
                    }
                    else
                    {
                        report = Parse(root);
                    }
                }
                catch (Exception e) when (e is IOException or DecoderFallbackException)
                {
                    throw new CheckerException("checker closed or corrupted the channel", e);
                }
                catch (Exception e)
                    when (e is JsonException or KeyNotFoundException or InvalidOperationException or FormatException)
                {
                    throw new CheckerException("malformed checker message", e);
                }
                if (report is null)
                {
                    if (expand < 0 || expand >= _states.Count || count < 1)
                        throw new CheckerException($"invalid request for {count} states from {expand}");
                    reply = Rows(expand, count, cancellationToken);
                    continue;
                }
                process.StandardInput.Close();
                process.WaitForExit();
                if (process.ExitCode != 0) throw new CheckerException($"checker exited with {process.ExitCode}");
                return report;
            }
        }

        // Reads only checker data. No callback runs here, so every failure is a protocol error.
        private static WireReport Parse(JsonElement root)
        {
            static string Text(JsonElement e) =>
                e.GetString() ?? throw new FormatException("string required");
            static List<WireHop> Hops(JsonElement path) =>
                path.EnumerateArray()
                    .Select(h => new WireHop(
                        h.GetProperty("slot").GetInt32(),
                        Text(h.GetProperty("action")),
                        h.GetProperty("to").GetInt32()))
                    .ToList();
            Stats? stats = null;
            if (root.TryGetProperty("complete", out var g) && g.ValueKind != JsonValueKind.Null)
                stats = new Stats(
                    g.GetProperty("states").GetInt32(),
                    g.GetProperty("edges").GetInt64(),
                    g.GetProperty("depth").GetInt32());
            var results = new List<WireResult>();
            foreach (var x in root.GetProperty("results").EnumerateArray())
            {
                WireTrace? trace = null;
                if (x.TryGetProperty("trace", out var t) && t.ValueKind != JsonValueKind.Null)
                    trace = new WireTrace(
                        t.GetProperty("start").GetInt32(),
                        Hops(t.GetProperty("prefix")),
                        Hops(t.GetProperty("cycle")));
                results.Add(new WireResult(
                    Text(x.GetProperty("verdict")),
                    x.TryGetProperty("reason", out var reason) ? Text(reason) : "",
                    trace));
            }
            return new WireReport(Text(root.GetProperty("backend")), stats, results);
        }

        private TState State(int id) =>
            id >= 0 && id < _states.Count ? _states[id] : throw new CheckerException("unknown state in trace");

        private Report<TState> Decode(WireReport wire)
        {
            if (wire.Backend != options.Backend.Id() || wire.Results.Count != properties.Length)
                throw new CheckerException("wrong backend or result count");
            var stats = wire.Complete;
            if (stats is not null
                && (stats.States != _states.Count
                    || stats.Edges < stats.States
                    || stats.Depth < 0
                    || stats.Depth >= stats.States))
                throw new CheckerException("invalid graph statistics");
            var results = new List<Result<TState>>();
            foreach (var (property, x) in properties.Zip(wire.Results))
            {
                Verdict verdict = x.Verdict switch
                {
                    "Verified" => Verdict.Verified,
                    "Violated" => Verdict.Violated,
                    "Witness" => Verdict.Witness,
                    "Unreachable" => Verdict.Unreachable,
                    "Inconclusive" => Verdict.Inconclusive,
                    _ => throw new CheckerException($"unknown verdict {x.Verdict}"),
                };
                Trace<TState>? trace = null;
                if (x.Trace is { } t)
                {
                    IReadOnlyList<Hop<TState>> Hops(List<WireHop> path) =>
                        path.Select(h => new Hop<TState>(h.Slot, h.Action, State(h.To))).ToArray();
                    trace = new Trace<TState>(State(t.Start), Hops(t.Prefix), Hops(t.Cycle));
                    // An LTL violation repeats. A CTL* violation names a failing initial state, and under
                    // fairness it may add a fair path that repeats.
                    var repeats = trace.Cycle.Count != 0;
                    var valid = property.Kind switch
                    {
                        "ltl" => repeats,
                        "ctlstar" => repeats ? property.Fair.Count != 0 : trace.Prefix.Count == 0,
                        _ => !repeats,
                    };
                    if (!valid) throw new CheckerException("invalid trace shape");
                    if (model.ReplayError(trace, options.Mode) is { } why)
                        throw new CheckerException($"trace for {property.Name} does not replay: {why}");
                }
                if (verdict == Verdict.Inconclusive)
                {
                    if (trace is not null || x.Reason.Length == 0)
                        throw new CheckerException("invalid inconclusive result");
                }
                else
                {
                    var expected = property.Kind == "reach"
                        ? (trace is null ? Verdict.Unreachable : Verdict.Witness)
                        : (trace is null ? Verdict.Verified : Verdict.Violated);
                    if (stats is null || verdict != expected) throw new CheckerException("invalid verdict");
                }
                results.Add(new Result<TState>(property.Name, verdict, x.Reason, trace));
            }
            return new Report<TState>(options.Backend, options.Mode, stats, results);
        }
    }
}

internal static class Names
{
    internal static string Label(string? name) =>
        string.IsNullOrEmpty(name) ? throw new ArgumentException("nonempty name required") : name;
}
