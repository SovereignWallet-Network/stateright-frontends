#include "stateright.hpp"
#include <cassert>
using namespace stateright;
static void fair_branching() {
  Model<int> m(
      {0},
      [](int i) -> vector<Transition<int>> {
        if (i)
          return {};
        return {{"wait", 0}, {"recover", 1}};
      },
      [](int i) { return std::to_string(i); });
  auto took = [&](string name) {
    return m.step(name, [name](int, const string &a, int) { return a == name; });
  };
  auto certain =
      m.atom("done", [](int i) { return i == 1; }).eventually().forall();
  m.ctlstar("unfair", certain);
  m.ctlstar("fair", certain, {weak(took("recover"))});
  m.ctlstar("irrelevant", certain, {weak(took("wait"))});
  auto r = m.check();
  assert(r.results[0].verdict == "Violated" &&
         r.results[0].trace->cycle.empty());
  assert(r.results[1].verdict == "Verified");
  assert(r.results[2].verdict == "Violated" &&
         r.results[2].trace->cycle.size() == 1);
}
int main() {
  fair_branching();
  bool broken = false;
  Model<int> m(
      {0, 0, 1},
      [&](int i) -> vector<Transition<int>> {
        if (broken)
          throw std::logic_error("callback");
        if (i)
          return {};
        return {{"send Δ", 1}, {"send Δ", 2}};
      },
      [](int i) { return std::to_string(i); });
  m.reachable("target", [](int i) { return i == 2; });
  m.reachable("missing", [](int i) { return i == 3; });
  auto one = m.atom("one", [](int i) { return i == 1; });
  m.ctlstar("can reach one", one.eventually().exists());
  m.ctlstar("always recover one", one.eventually().exists().always().forall());
  m.ctlstar("stay one on some path", one.always().eventually().exists());
  for (auto b : {SR_TL, SR_UPSTREAM}) {
    sr_options o{};
    o.backend = b;
    auto r = m.check(o);
    auto t = *r.results[0].trace;
    assert(r.complete->states == 3 && r.results[1].verdict == "Unreachable" &&
           t.prefix[0].slot == 1);
    if (b == SR_TL) {
      assert(r.results[2].verdict == "Verified");
      assert(r.results[3].verdict == "Violated");
      m.replay(*r.results[3].trace);
      assert(r.results[4].verdict == "Verified");
    } else {
      for (unsigned i = 2; i < 5; ++i)
        assert(r.results[i].verdict == "Inconclusive");
    }
    m.replay(t);
    t.prefix[0].slot = 0;
    try {
      m.replay(t);
      assert(false);
    } catch (const std::runtime_error &) {
    }
  }
  for (auto b : {SR_TL, SR_UPSTREAM}) {
    int attempts = 0;
    Model<int> once(
        {0},
        [&](int i) -> vector<Transition<int>> {
          if (i == 2 && ++attempts == 1)
            throw std::range_error("once");
          if (i == 4)
            return {};
          return {{"step", i + 1}};
        },
        [](int i) { return std::to_string(i); });
    once.invariant("ok", [](int) { return true; });
    sr_options o{};
    o.backend = b;
    try {
      once.check(o);
      assert(false);
    } catch (const std::range_error &e) {
      assert(attempts == 1 && std::string(e.what()) == "once");
    }
    assert(once.check(o).results[0].verdict == "Verified");
  }
  // An error past the state where a limit stops the search is not reported.
  Model<int> chain(
      {0},
      [](int i) -> vector<Transition<int>> {
        if (i == 6)
          throw std::range_error("callback");
        return {{"go", i + 1}, {"stay", i}};
      },
      [](int i) { return std::to_string(i); });
  chain.invariant("ok", [](int) { return true; });
  for (auto b : {SR_TL, SR_UPSTREAM}) {
    sr_options o{};
    o.backend = b;
    o.states = 5;
    assert(chain.check(o).results[0].verdict == "Inconclusive");
    o.states = 0;
    try {
      chain.check(o);
      assert(false);
    } catch (const std::range_error &) {
    }
  }
  broken = true;
  try {
    m.check();
    assert(false);
  } catch (const std::logic_error &) {
  }
}
