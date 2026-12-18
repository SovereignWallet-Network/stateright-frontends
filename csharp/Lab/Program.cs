// The eight lessons of the documentation, the sweep over small graphs and the tree stress run.
using System.Buffers.Binary;
using System.Globalization;
using System.IO.Compression;
using System.Numerics;
using System.Text;
using Anrgusc.Stateright;
using static Anrgusc.Stateright.Fairness;
using static Anrgusc.Stateright.Formula;
using static Anrgusc.Stateright.Property;

try
{
    var lesson = args.Length > 0 ? args[0] : "counter";
    var backend = args.Length > 1 ? Backends.Parse(args[1]) : Backend.Both;
    var n = args.Length > 2 ? int.Parse(args[2], CultureInfo.InvariantCulture) : 0;
    if (lesson == "graph")
    {
        for (var i = 0; i < (n == 0 ? 512 : n); i++)
        {
            foreach (var mode in Enum.GetValues<Mode>()) new Lab(lesson, i, false).Run(backend, mode);
        }
    }
    else
    {
        new Lab(lesson, n, n == 1).Run(backend, Mode.Terminal);
    }
    return 0;
}
catch (Exception e)
{
    // An unhandled exception would end the process with a signal instead of an exit status.
    Console.Error.WriteLine(e);
    return 1;
}

internal sealed record Lab(string Lesson, int N, bool Bug)
{
    private static bool Majority(int bits) => BitOperations.PopCount((uint)(bits & 7)) >= 2;

    private static uint Checksum(bool damaged)
    {
        // The base library computes CRC-32 only inside its gzip framing. The trailer starts with it.
        using var buffer = new MemoryStream();
        using (var gzip = new GZipStream(buffer, CompressionLevel.NoCompression, leaveOpen: true))
        {
            gzip.Write(Encoding.ASCII.GetBytes(damaged ? "commiu" : "commit"));
        }
        var framed = buffer.ToArray();
        return BinaryPrimitives.ReadUInt32LittleEndian(framed.AsSpan(framed.Length - 8));
    }

    private bool Safe(int s)
    {
        switch (Lesson)
        {
            case "counter":
                return s <= 3;
            case "mutex":
                return s != 3;
            case "delivery":
                return s != 2;
            case "election":
                return !(Majority(s) && Majority(s >> 3));
            case "commit":
                return ((s & 48) == 0 || (s & 192) == 0) && ((s & 48) == 0 || (s & 3) == 3);
            case "consensus":
                return !((s & 64) != 0 && (s & 128) != 0);
            case "framing":
                return (s & 32) == 0;
            case "repair":
                return s != 3;
            case "graph":
                return s != 2;
            case "stress":
                return s < N;
            default:
                throw new ArgumentException(Lesson);
        }
    }

    private bool Goal(int s)
    {
        switch (Lesson)
        {
            case "counter":
                return s == 3;
            case "mutex":
                return s == 2;
            case "delivery":
                return s == 1;
            case "election":
                return Majority(s) || Majority(s >> 3);
            case "commit":
                return (s & 48) == 48 || (s & 192) == 192;
            case "consensus":
                return (s & 192) != 0;
            case "framing":
                return (s & 16) != 0;
            case "repair":
                return s == 2;
            case "graph":
                return s == 2;
            case "stress":
                return s == N - 1;
            default:
                throw new ArgumentException(Lesson);
        }
    }

    private List<Transition<int>> Successors(int s)
    {
        var row = new List<Transition<int>>();
        void Emit(string action, int to) => row.Add(new Transition<int>(action, to));
        switch (Lesson)
        {
            case "counter":
                // A fourth increment is an off-by-one fault.
                if (s < 3 || (Bug && s == 3))
                {
                    Emit("+increment", s + 1);
                }
                break;
            case "mutex":
                // Bits 0 and 1 are the critical-section occupants.
                if (s == 0 || (Bug && s == 2))
                {
                    Emit("enter A", s | 1);
                }
                if (s == 0 || (Bug && s == 1))
                {
                    Emit("+enter B", s | 2);
                }
                if ((s & 1) != 0)
                {
                    Emit("+leave A", s ^ 1);
                }
                if ((s & 2) != 0)
                {
                    Emit("leave B", s ^ 2);
                }
                break;
            case "delivery":
                // Lost packets leave the sender ready to retry.
                if (s == 0)
                {
                    Emit("drop", 0);
                    Emit("+deliver", 1);
                    if (Bug)
                    {
                        Emit("accept stale ack", 2);
                    }
                }
                break;
            case "election":
                // A and B have one vote bit per voter. A double vote can elect both.
                for (var i = 0; i < 3; i++)
                {
                    if ((s & (9 << i)) == 0 || Bug)
                    {
                        if ((s & (1 << i)) == 0)
                        {
                            Emit("+vote A", s | (1 << i));
                        }
                        if ((s & (8 << i)) == 0)
                        {
                            Emit("+vote B", s | (8 << i));
                        }
                    }
                }
                break;
            case "commit":
                // Two-phase commit. Ready bits 1/2, durable decision 4/8.
                // Participants log commit at 16/32 or abort at 64/128.
                // The coordinator may crash once (256), then recover (512).
                if ((s & 256) != 0)
                {
                    if (Bug && (s & 4) != 0)
                    {
                        Emit("+forget decision", (s ^ 260) | 520);
                    }
                    else
                    {
                        Emit("+recover log", (s ^ 256) | 512);
                    }
                }
                else
                {
                    if ((s & 512) == 0)
                    {
                        Emit("crash", s | 256);
                    }
                    if ((s & 12) == 0)
                    {
                        for (var i = 0; i < 2; i++)
                        {
                            if ((s & (1 << i)) == 0)
                            {
                                Emit("+prepare", s | (1 << i));
                            }
                        }
                        if ((s & 3) == 3)
                        {
                            Emit("+log commit", s | 4);
                        }
                        Emit("+log abort", s | 8);
                    }
                    else
                    {
                        for (var i = 0; i < 2; i++)
                        {
                            if ((s & (80 << i)) == 0)
                            {
                                Emit("lose decision", s);
                                if ((s & 4) != 0)
                                {
                                    Emit("+commit", s | (16 << i));
                                }
                                else
                                {
                                    Emit("+abort", s | (64 << i));
                                }
                            }
                        }
                    }
                }
                break;
            case "consensus":
                // Single-decree consensus. Two ballots, three acceptors.
                // Ballot 1 proposes zero. Ballot 2 reads one of three quorums,
                // then proposes one only if that quorum saw no accepted zero.
                // Low 3 bits retain ballot 1 history. Bits 3..5 count ballot 2.
                // Bits 6/7 are learned values, 8/9 identify the new proposal.
                if ((s & 768) == 0)
                {
                    for (var i = 0; i < 3; i++)
                    {
                        if ((s & (1 << i)) == 0)
                        {
                            Emit("+accept zero", s | (1 << i));
                        }
                        if ((s & (7 ^ (1 << i))) == 0 || Bug)
                        {
                            Emit("+prepare one", s | 512);
                        }
                        else
                        {
                            Emit("+inherit zero", s | 256);
                        }
                    }
                }
                else
                {
                    for (var i = 0; i < 3; i++)
                    {
                        if ((s & (8 << i)) == 0)
                        {
                            Emit("+accept second", s | (8 << i));
                        }
                    }
                }
                if (Majority(s) && (s & 64) == 0)
                {
                    Emit("+learn first", s | 64);
                }
                if (Majority(s >> 3) && (s & 192) != 192)
                {
                    if ((s & 256) != 0 && (s & 64) == 0)
                    {
                        Emit("+learn zero", s | 64);
                    }
                    if ((s & 512) != 0 && (s & 128) == 0)
                    {
                        Emit("+learn one", s | 128);
                    }
                }
                break;
            case "framing":
                // Stop-and-wait over a lossy link with a real CRC32 implementation.
                // Frame in flight 1, damaged 2, received 4, ack in flight 8, done 16,
                // wrong bytes delivered 32, partition 64, healed 128.
                if ((s & 16) == 0)
                {
                    if ((s & 64) != 0)
                    {
                        Emit("+heal link", (s ^ 64) | 128);
                    }
                    else
                    {
                        if ((s & 128) == 0)
                        {
                            Emit("partition", s | 64);
                        }
                        if ((s & 8) != 0)
                        {
                            Emit("drop ack", s ^ 8);
                            Emit("+receive ack", (s ^ 8) | 16);
                        }
                        else if ((s & 1) == 0)
                        {
                            Emit("+send frame", s | 1);
                        }
                        else
                        {
                            Emit("lose frame", s & 252);
                            if ((s & 2) == 0)
                            {
                                Emit("flip bit", s | 2);
                            }
                            if (Bug || Checksum((s & 2) != 0) == Checksum(false))
                            {
                                if ((s & 2) != 0)
                                {
                                    Emit("+deliver corrupt", (s & 252) | 44);
                                }
                                else
                                {
                                    Emit("+deliver and ack", (s & 252) | 12);
                                }
                            }
                            else
                            {
                                Emit("+reject CRC", s & 252);
                            }
                        }
                    }
                }
                break;
            case "repair":
                // The receiver must acknowledge retries without applying a write twice.
                if (s == 0)
                {
                    Emit("+apply", 1);
                }
                if (s == 1)
                {
                    Emit("+ack", 2);
                    if (Bug)
                    {
                        Emit("apply duplicate", 3);
                    }
                    else
                    {
                        Emit("resend ack", 1);
                    }
                }
                break;
            case "graph":
                for (var i = 0; i < 3; i++)
                {
                    if ((N & (1 << (3 * s + i))) != 0)
                    {
                        Emit(i == 2 ? "+goal" : "move", i);
                    }
                }
                break;
            case "stress":
                // A bounded binary tree avoids deep recursion in the host.
                for (var i = 0; i < 2; i++)
                {
                    if (2 * s + i + 1 < N)
                    {
                        Emit("branch", 2 * s + i + 1);
                    }
                }
                break;
        }
        return row;
    }

    public void Run(Backend backend, Mode mode)
    {
        var model = new Model<int>([0], Successors);
        var properties = new List<Property<int>> { Invariant<int>("safe", Safe) };
        if (Lesson != "stress")
        {
            var finish = Atom<int>("goal", Goal).Eventually();
            var work = Step<int>("work", (_, action, _) => action.StartsWith('+'));
            properties.AddRange([
                Reachable<int>("possible", Goal),
                Ltl("live", finish),
                Ltl("weak", finish, Weak(work)),
                Ltl("strong", finish, Strong(work)),
            ]);
        }
        var report = model.Check(new Options { Backend = backend, Mode = mode }, properties.ToArray());
        var graph = report.Complete ?? throw new InvalidOperationException("the exploration did not complete");
        var line = new StringBuilder($"{N} {mode} {graph.States} {graph.Edges} {graph.Depth}");
        foreach (var result in report.Results)
        {
            if (result.Trace is not null) model.Replay(result.Trace, mode);
            line.Append(CultureInfo.InvariantCulture, $" {result.Name}={result.Verdict}");
        }
        Console.WriteLine(line);
    }
}
