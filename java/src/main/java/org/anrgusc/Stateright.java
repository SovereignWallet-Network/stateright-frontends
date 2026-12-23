package org.anrgusc;

import com.google.gson.*;
import java.io.*;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.function.*;

/** One immutable snapshot per reachable key. All callbacks run on the calling thread. */
public final class Stateright {
  private Stateright() {}

  private static final String VERSION = "stateright/2";
  private static final Gson JSON = new GsonBuilder().setStrictness(Strictness.STRICT).create();

  /** A block ends early at this many words, so large rows do not pile up. */
  private static final int BLOCK_WORDS = 1 << 18;

  public enum Backend {
    BOTH("both", "stateright-both"),
    UPSTREAM("stateright", "stateright-upstream"),
    TL("stateright-tl", "stateright-engine");
    public final String id, executable;

    Backend(String id, String executable) {
      this.id = id;
      this.executable = executable;
    }

    public static Backend parse(String id) {
      for (Backend b : values()) if (b.id.equals(id)) return b;
      throw new IllegalArgumentException("unknown backend " + id);
    }
  }

  public enum Mode {
    Terminal,
    Tlc
  }

  public enum Verdict {
    Verified,
    Violated,
    Witness,
    Unreachable,
    Inconclusive
  }

  public record Options(Backend backend, Mode mode, Map<String, Long> limits, String engine) {
    public Options {
      Objects.requireNonNull(mode);
      Objects.requireNonNull(backend);
      var copy = new HashMap<>(limits);
      for (var e : limits.entrySet()) {
        if (!Set.of("states", "edges", "depth", "product_nodes", "product_edges")
                .contains(e.getKey())
            || e.getValue() < 0) throw new IllegalArgumentException("invalid limit");
        if (e.getValue() == 0) copy.remove(e.getKey());
      }
      limits = Map.copyOf(copy);
      if (engine == null) engine = backend.executable;
    }

    public Options() {
      this(Backend.TL);
    }

    public Options(Backend backend) {
      this(backend, Mode.Terminal, Map.of(), null);
    }
  }

  public record Transition<S>(String action, S to) {
    public Transition {
      label(action);
      Objects.requireNonNull(to);
    }
  }

  public record Hop<S>(int slot, String action, S to) {}

  public record Trace<S>(S start, List<Hop<S>> prefix, List<Hop<S>> cycle) {}

  public record Result<S>(String name, Verdict verdict, String reason, Trace<S> trace) {}

  public record Stats(int states, long edges, int depth) {}

  public record Report<S>(String backend, Mode mode, Stats complete, List<Result<S>> results) {}

  @FunctionalInterface
  public interface Step<S> {
    boolean test(S from, String action, S to);
  }

  private static String label(String name) {
    if (name == null || name.isEmpty()) throw new IllegalArgumentException("empty name");
    return name;
  }

  public static final class Formula<S> {
    private final String op, name;
    private final Formula<S> left, right;
    private final Predicate<S> state;
    private final Step<S> step;
    private final boolean hasStep, quantified, path;

    private Formula(
        String op,
        String name,
        Formula<S> left,
        Formula<S> right,
        Predicate<S> state,
        Step<S> step) {
      this.op = op;
      this.name = name;
      this.left = left;
      this.right = right;
      this.state = state;
      this.step = step;
      hasStep = step != null || (left != null && left.hasStep) || (right != null && right.hasStep);
      quantified =
          op.equals("exists")
              || op.equals("forall")
              || (left != null && left.quantified)
              || (right != null && right.quantified);
      // Boolean combinations propagate unbound path operators. A quantifier binds its operand.
      path =
          switch (op) {
            case "state", "step", "exists", "forall" -> false;
            case "not" -> left.path;
            case "and", "or", "implies" -> left.path || right.path;
            default -> true;
          };
    }

    private Formula<S> unary(String op) {
      return new Formula<>(op, "", this, null, null, null);
    }

    private Formula<S> binary(String op, Formula<S> b) {
      return new Formula<>(op, "", this, Objects.requireNonNull(b), null, null);
    }

    public Formula<S> not() {
      return unary("not");
    }

    /** Some path from the current state satisfies this formula. */
    public Formula<S> exists() {
      return unary("exists");
    }

    /** Every path from the current state satisfies this formula. */
    public Formula<S> forAll() {
      return unary("forall");
    }

    public Formula<S> next() {
      return unary("next");
    }

    public Formula<S> always() {
      return unary("always");
    }

    public Formula<S> eventually() {
      return unary("eventually");
    }

    public Formula<S> and(Formula<S> b) {
      return binary("and", b);
    }

    public Formula<S> or(Formula<S> b) {
      return binary("or", b);
    }

    public Formula<S> implies(Formula<S> b) {
      return binary("implies", b);
    }

    public Formula<S> until(Formula<S> b) {
      return binary("until", b);
    }

    public Formula<S> weakUntil(Formula<S> b) {
      return binary("weak_until", b);
    }

    public Formula<S> release(Formula<S> b) {
      return binary("release", b);
    }

    public Formula<S> leadsTo(Formula<S> b) {
      return binary("leads_to", b);
    }
  }

  public static <S> Formula<S> atom(String name, Predicate<S> p) {
    return new Formula<>("state", label(name), null, null, Objects.requireNonNull(p), null);
  }

  public static <S> Formula<S> step(String name, Step<S> p) {
    return new Formula<>("step", label(name), null, null, null, Objects.requireNonNull(p));
  }

  public record Fairness<S>(Formula<S> taken, boolean strong) {
    public Fairness {
      if (taken.step == null) throw new IllegalArgumentException("expected step");
    }
  }

  public static <S> Fairness<S> weak(Formula<S> f) {
    return new Fairness<>(f, false);
  }

  public static <S> Fairness<S> strong(Formula<S> f) {
    return new Fairness<>(f, true);
  }

  public record Property<S>(String kind, String name, Formula<S> formula, List<Fairness<S>> fair) {
    public Property {
      label(name);
      Objects.requireNonNull(formula);
      fair = List.copyOf(fair);
      if ("ctlstar".equals(kind)) {
        if (formula.hasStep) throw new IllegalArgumentException("CTL* requires state atoms");
        if (formula.path)
          throw new IllegalArgumentException("CTL* paths require exists() or forAll()");
      } else if (formula.quantified) {
        throw new IllegalArgumentException("path quantifiers require ctlStar()");
      }
    }
  }

  public static <S> Property<S> invariant(String name, Predicate<S> p) {
    return new Property<>("invariant", name, atom(name, p), List.of());
  }

  public static <S> Property<S> reachable(String name, Predicate<S> p) {
    return new Property<>("reach", name, atom(name, p), List.of());
  }

  public static <S> Property<S> alwaysReachable(String name, Predicate<S> p) {
    return new Property<>("recover", name, atom(name, p), List.of());
  }

  /**
   * Check a CTL* state formula at every initial state. Every path quantifier ranges over the paths
   * that satisfy all the fairness assumptions.
   */
  @SafeVarargs
  public static <S> Property<S> ctlStar(String name, Formula<S> f, Fairness<S>... fair) {
    return new Property<>("ctlstar", name, f, List.of(fair));
  }

  @SafeVarargs
  public static <S> Property<S> ltl(String name, Formula<S> f, Fairness<S>... fair) {
    var list = new ArrayList<Fairness<S>>();
    for (var x : fair) list.add(x);
    return new Property<>("ltl", name, f, list);
  }

  /** The cast is erased, so {@code e} reaches the caller unchanged. */
  @SuppressWarnings("unchecked")
  private static <E extends Throwable> E unchecked(Throwable e) throws E {
    throw (E) e;
  }

  private record Node(String op, String name, int left, int right) {}

  private record Assumption(int id, boolean strong) {}

  private record ActionKind(String name, List<Integer> truth) {}

  private record Kinds(List<List<Integer>> states, List<ActionKind> actions) {}

  private record Query(String kind, int root, List<Assumption> fair) {}

  public static final class Model<S> {
    private final List<S> initial;
    private final Function<S, List<Transition<S>>> next;
    private final Function<S, ?> key;

    public Model(List<S> initial, Function<S, List<Transition<S>>> next) {
      this(initial, next, Function.identity());
    }

    public Model(List<S> initial, Function<S, List<Transition<S>>> next, Function<S, ?> key) {
      this.initial = List.copyOf(initial);
      this.next = Objects.requireNonNull(next);
      this.key = Objects.requireNonNull(key);
      if (initial.isEmpty()) throw new IllegalArgumentException("no initial states");
    }

    private Object identify(S s) {
      return Objects.requireNonNull(key.apply(s));
    }

    public void replay(Trace<S> t, Mode mode) {
      Objects.requireNonNull(mode);
      S s =
          initial.stream()
              .filter(v -> identify(v).equals(identify(t.start)))
              .findFirst()
              .orElseThrow(() -> new IllegalArgumentException("invalid start"));
      for (int part = 0; part < 2; part++) {
        Object entry = identify(s);
        for (var h : part == 0 ? t.prefix : t.cycle) {
          var row = next.apply(s);
          if (h.slot == -1 && h.action.isEmpty() && (mode == Mode.Tlc || row.isEmpty())) {
          } else if (h.slot >= 0 && h.slot < row.size() && row.get(h.slot).action.equals(h.action))
            s = row.get(h.slot).to;
          else throw new IllegalArgumentException("invalid action or slot");
          if (!identify(s).equals(identify(h.to)))
            throw new IllegalArgumentException("wrong target");
        }
        if (part == 1 && !identify(s).equals(entry))
          throw new IllegalArgumentException("open cycle");
      }
    }

    public Report<S> check(Options options, List<Property<S>> props)
        throws IOException, InterruptedException {
      return new Session().run(options, List.copyOf(props));
    }

    private final class Session {
      final Map<Object, Integer> keys = new HashMap<>();
      final List<S> states = new ArrayList<>();
      final Map<Formula<S>, Integer> ids = new IdentityHashMap<>();
      final List<Node> nodes = new ArrayList<>();
      final List<Formula<S>> formulas = new ArrayList<>();

      int intern(S s) {
        return keys.computeIfAbsent(
            identify(s),
            k -> {
              states.add(s);
              return states.size() - 1;
            });
      }

      int visit(Formula<S> f) {
        if (f == null) return 0;
        if (ids.containsKey(f)) return ids.get(f);
        int l = visit(f.left), r = visit(f.right), i = nodes.size();
        ids.put(f, i);
        nodes.add(new Node(f.op, f.name, l, r));
        formulas.add(f);
        return i;
      }

      Object request(Options o, List<Property<S>> props) {
        if (props.isEmpty()
            || props.stream().map(Property::name).distinct().count() != props.size())
          throw new IllegalArgumentException("supply distinct properties");
        var qs = new ArrayList<Query>();
        for (var p : props) {
          int root = visit(p.formula);
          var fair = new ArrayList<Assumption>();
          for (var a : p.fair) fair.add(new Assumption(visit(a.taken), a.strong));
          qs.add(new Query(p.kind, root, fair));
        }
        return Map.of(
            "version",
            VERSION,
            "mode",
            o.mode,
            "limits",
            o.limits,
            "initial",
            initial.stream().map(this::intern).toList(),
            "nodes",
            nodes,
            "queries",
            qs);
      }

      // Rows name an action with its truth values by number, and likewise a state.
      final Map<List<Integer>, Integer> stateKinds = new HashMap<>();
      final Map<ActionKind, Integer> actionKinds = new HashMap<>();
      // Kinds that the engine has not seen.
      Kinds added = new Kinds(new ArrayList<>(), new ArrayList<>());
      int[] words = new int[1024];
      int size;
      int failedRow = -1;
      Throwable failure;

      void put(int word) {
        if (size == words.length) words = Arrays.copyOf(words, 2 * size);
        words[size++] = word;
      }

      void expand(S s) {
        var labels = new ArrayList<Integer>();
        for (var f : formulas) if (f.state != null && f.state.test(s)) labels.add(ids.get(f));
        Integer kind = stateKinds.get(labels);
        if (kind == null) {
          kind = stateKinds.size();
          stateKinds.put(labels, kind);
          added.states.add(labels);
        }
        var row = next.apply(s);
        put(kind);
        put(row.size());
        for (var a : row) {
          var truth = new ArrayList<Integer>();
          for (var f : formulas)
            if (f.step != null && f.step.test(s, a.action, a.to)) truth.add(ids.get(f));
          var action = new ActionKind(a.action, truth);
          kind = actionKinds.get(action);
          if (kind == null) {
            kind = actionKinds.size();
            actionKinds.put(action, kind);
            added.actions.add(action);
          }
          put(kind);
          put(intern(a.to));
        }
      }

      /** Rows of {@code from} and of the known states after it, at most {@code count}. */
      byte[] rows(int from, int count) throws IOException {
        if (from < 0 || from >= states.size() || count < 1)
          throw new IOException("invalid request for " + count + " states from " + from);
        size = 0;
        int n = 0;
        for (; n < count && from + n < states.size() && size < BLOCK_WORDS; n++) {
          if (from + n == failedRow) {
            if (n != 0) break;
            throw Stateright.<RuntimeException>unchecked(failure);
          }
          int end = size;
          try {
            expand(states.get(from + n));
          } catch (Throwable e) {
            // Callbacks in Kotlin, for example, can throw checked exceptions.
            if (n == 0) throw e;
            // Only propagate this failure if the search reaches its row.
            failedRow = from + n;
            failure = e;
            size = end;
            break;
          }
        }
        byte[] kinds = {};
        if (!added.states.isEmpty() || !added.actions.isEmpty()) {
          kinds = JSON.toJson(added).getBytes(StandardCharsets.UTF_8);
          added = new Kinds(new ArrayList<>(), new ArrayList<>());
        }
        var block =
            ByteBuffer.allocate(12 + kinds.length + 4 * size).order(ByteOrder.LITTLE_ENDIAN);
        block.putInt(n).putInt(kinds.length).putInt(size).put(kinds);
        block.asIntBuffer().put(words, 0, size);
        return block.array();
      }

      List<Hop<S>> hops(JsonArray path) {
        var out = new ArrayList<Hop<S>>();
        for (var h : path) {
          var j = h.getAsJsonObject();
          out.add(
              new Hop<>(
                  j.get("slot").getAsInt(),
                  j.get("action").getAsString(),
                  states.get(j.get("to").getAsInt())));
        }
        return List.copyOf(out);
      }

      Report<S> decode(JsonObject msg, Options o, List<Property<S>> props) throws IOException {
        JsonArray results = msg.getAsJsonArray("results");
        if (!o.backend.id.equals(msg.get("backend").getAsString())
            || results.size() != props.size())
          throw new IOException("wrong backend or result count");
        Stats g = JSON.fromJson(msg.get("complete"), Stats.class);
        if (g != null
            && (g.states != states.size()
                || g.edges < g.states
                || g.depth < 0
                || g.depth >= g.states)) throw new IOException("invalid stats");
        var values = new ArrayList<Result<S>>();
        for (int i = 0; i < props.size(); i++) {
          var p = props.get(i);
          var x = results.get(i).getAsJsonObject();
          Verdict v = Verdict.valueOf(x.get("verdict").getAsString());
          String reason = x.has("reason") ? x.get("reason").getAsString() : "";
          Trace<S> t = null;
          if (x.has("trace")) {
            var a = x.getAsJsonObject("trace");
            t =
                new Trace<>(
                    states.get(a.get("start").getAsInt()),
                    hops(a.getAsJsonArray("prefix")),
                    hops(a.getAsJsonArray("cycle")));
            // A fair CTL* violation may include a path. Other branching ones do not.
            boolean optional = p.kind.equals("ctlstar") && !p.fair.isEmpty();
            if (!optional && t.cycle.isEmpty() == p.kind.equals("ltl"))
              throw new IOException("invalid cycle");
            replay(t, o.mode);
          }
          boolean reach = p.kind.equals("reach");
          if (v == Verdict.Inconclusive) {
            if (t != null || reason.isEmpty()) throw new IOException("invalid inconclusive");
          } else if (g == null
              || v
                  != (reach
                      ? (t == null ? Verdict.Unreachable : Verdict.Witness)
                      : (t == null ? Verdict.Verified : Verdict.Violated)))
            throw new IOException("invalid verdict");
          values.add(new Result<>(p.name, v, reason, t));
        }
        return new Report<>(o.backend.id, o.mode, g, List.copyOf(values));
      }

      Report<S> run(Options o, List<Property<S>> props) throws IOException, InterruptedException {
        byte[] reply = (JSON.toJson(request(o, props)) + "\n").getBytes(StandardCharsets.UTF_8);
        Process proc =
            new ProcessBuilder(o.engine).redirectError(ProcessBuilder.Redirect.INHERIT).start();
        try (var input = proc.inputReader(StandardCharsets.UTF_8);
            var output = proc.getOutputStream()) {
          while (true) {
            output.write(reply);
            output.flush();
            String line = input.readLine();
            if (line == null) throw new EOFException("engine closed without a report");
            var msg = JSON.fromJson(line, JsonObject.class);
            if (!VERSION.equals(msg.get("version").getAsString()))
              throw new IOException("protocol mismatch");
            if (!msg.has("expand")) {
              if (proc.waitFor() != 0) throw new IOException("checker failed");
              return decode(msg, o, props);
            }
            reply = rows(msg.get("expand").getAsInt(), msg.get("count").getAsInt());
          }
        } finally {
          if (proc.isAlive()) {
            proc.destroyForcibly();
            proc.waitFor();
          }
        }
      }
    }
  }
}
