import static org.anrgusc.Stateright.*;

import java.util.List;
import java.util.Map;
import org.anrgusc.Stateright;

public class Checks {
  record State(int id) {}

  static void expectFailure(Runnable f) {
    try {
      f.run();
      throw new AssertionError("invalid input accepted");
    } catch (IllegalArgumentException expected) {
    }
  }

  static void branching() throws Exception {
    var m =
        new Model<Integer>(
            List.of(1, 0),
            s ->
                s == 0
                    ? List.of(new Transition<>("wait", 0), new Transition<>("ack", 1))
                    : List.of());
    var done = atom("done", (Integer s) -> s == 1);
    var recovery = done.eventually().exists().always().forAll();
    var props =
        List.of(
            ctlStar("AG EF done", recovery),
            ctlStar("AF done", done.eventually().forAll()),
            ctlStar("E GF done", done.eventually().always().exists()),
            alwaysReachable("direct", (Integer s) -> s == 1));
    for (var b : Backend.values()) {
      var r = m.check(new Options(b), props);
      var expected =
          b == Backend.TL
              ? List.of(Verdict.Verified, Verdict.Violated, Verdict.Verified, Verdict.Verified)
              : List.of(
                  Verdict.Inconclusive, Verdict.Inconclusive, Verdict.Inconclusive, Verdict.Verified);
      if (!r.results().stream().map(Result::verdict).toList().equals(expected))
        throw new AssertionError(r);
      if (b == Backend.TL
          && !new Trace<>(0, List.of(), List.of()).equals(r.results().get(1).trace()))
        throw new AssertionError("expected the failing initial state");
    }
    var wait = step("wait", (Integer s, String a, Integer t) -> a.equals("wait"));
    var ack = step("ack", (Integer s, String a, Integer t) -> a.equals("ack"));
    var certain = done.eventually().forAll();
    var fair =
        m.check(
                new Options(Backend.TL),
                List.of(
                    ctlStar("unfair", certain),
                    ctlStar("fair", certain, weak(ack)),
                    ctlStar("irrelevant", certain, weak(wait))))
            .results();
    if (!fair.stream()
            .map(Result::verdict)
            .toList()
            .equals(List.of(Verdict.Violated, Verdict.Verified, Verdict.Violated))
        || !fair.get(0).trace().cycle().isEmpty()
        || fair.get(2).trace().cycle().isEmpty()) throw new AssertionError(fair);
    expectFailure(() -> ctlStar("unbound", recovery.and(done.eventually())));
    expectFailure(() -> ctlStar("step", wait.next().exists()));
    expectFailure(() -> ltl("quantified", recovery));
  }

  /** A block may reach past the state where a limit stops the search. */
  static void oneTimeFailure() throws Exception {
    for (var backend : List.of(Backend.TL, Backend.UPSTREAM)) {
      int[] attempts = {0};
      var error = new ArithmeticException("once");
      var m = new Model<Integer>(
          List.of(0),
          s -> {
            if (s == 2 && ++attempts[0] == 1) throw error;
            return s < 4 ? List.of(new Transition<>("step", s + 1)) : List.of();
          });
      var ok = List.of(Stateright.<Integer>invariant("ok", s -> true));
      try {
        m.check(new Options(backend), ok);
        throw new AssertionError("retried a failed callback");
      } catch (ArithmeticException e) {
        if (e != error || attempts[0] != 1) throw new AssertionError(e);
      }
      if (m.check(new Options(backend), ok).results().get(0).verdict() != Verdict.Verified)
        throw new AssertionError("failure leaked across checks");
    }
  }

  static void errorBeyondLimit() throws Exception {
    var m =
        new Model<Integer>(
            List.of(0),
            s -> {
              if (s == 6) throw new ArithmeticException();
              return List.of(new Transition<>("go " + s, s + 1), new Transition<>("stay", s));
            });
    var ok = List.of(Stateright.<Integer>invariant("ok", s -> true));
    for (var backend : List.of(Backend.TL, Backend.UPSTREAM)) {
      for (var limit : List.of(Map.of("states", 5L), Map.of("depth", 5L), Map.of("edges", 11L))) {
        var r = m.check(new Options(backend, Mode.Terminal, limit, null), ok);
        if (r.results().get(0).verdict() != Verdict.Inconclusive) throw new AssertionError(r);
      }
      try {
        m.check(new Options(backend), ok);
        throw new AssertionError("missed a failed transition");
      } catch (ArithmeticException expected) {
      }
    }
  }

  public static void main(String[] args) throws Exception {
    branching();
    oneTimeFailure();
    errorBeyondLimit();
    var m =
        new Model<State>(
            List.of(new State(0), new State(0), new State(1)),
            s ->
                s.id == 0
                    ? List.of(
                        new Transition<>("send Δ", new State(1)),
                        new Transition<>("send Δ", new State(2)))
                    : List.of(),
            State::id);
    for (var backend : Backend.values()) {
      var r =
          m.check(
              new Options(backend),
              List.of(reachable("target", s -> s.id == 2), reachable("missing", s -> s.id == 3)));
      var t = r.results().get(0).trace();
      if (r.complete().states() != 3
          || t.prefix().get(0).slot() != 1
          || r.results().get(1).verdict() != Verdict.Unreachable) throw new AssertionError();
      expectFailure(
          () -> m.replay(new Trace<>(new State(9), t.prefix(), List.of()), Mode.Terminal));
      expectFailure(() -> m.replay(new Trace<>(t.start(), List.of(), t.prefix()), Mode.Terminal));
      expectFailure(
          () ->
              m.replay(
                  new Trace<>(t.start(), List.of(new Hop<>(0, "send Δ", new State(2))), List.of()),
                  Mode.Terminal));
    }
    try {
      new Model<Integer>(
              List.of(0),
              s -> {
                throw new ArithmeticException();
              })
          .check(new Options(Backend.TL), List.of(invariant("ok", s -> true)));
      throw new AssertionError();
    } catch (ArithmeticException expected) {
    }
  }
}
