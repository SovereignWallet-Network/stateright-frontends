#pragma once
#include <deque>
#include <exception>
#include <functional>
#include <memory>
#include <optional>
#include <stateright.h>
#include <stdexcept>
#include <string>
#include <unordered_map>
#include <utility>
#include <vector>

namespace stateright {
using std::string;
using std::vector;
template <class S> struct Transition {
  string action;
  S to;
};
template <class S> struct Hop {
  int slot;
  string action;
  S to;
};
template <class S> struct Trace {
  S start;
  vector<Hop<S>> prefix, cycle;
};
template <class S> struct Result {
  string name, verdict, reason;
  std::optional<Trace<S>> trace;
};
struct Stats {
  size_t states, edges, depth;
};
template <class S> struct Report {
  string backend;
  sr_mode mode;
  std::optional<Stats> complete;
  vector<Result<S>> results;
};

// A model owns its predicate closures and expression arena. Reports are values
// and can outlive the model. Only the caller's canonical key crosses the C ABI.
template <class S> class Model {
public:
  using Next = std::function<vector<Transition<S>>(const S &)>;
  using Key = std::function<string(const S &)>;
  using Pred = std::function<bool(const S &)>;
  using Step = std::function<bool(const S &, const string &, const S &)>;
  class Formula {
    friend class Model;
    Model *owner;
    int id;
    Formula(Model *m, int i) : owner(m), id(i) {
      if (i < 0)
        throw std::invalid_argument(sr_error(m->handle.get()));
    }
    Formula unary(sr_op op) const {
      return {owner, sr_apply(owner->handle.get(), op, id, 0)};
    }
    Formula binary(sr_op op, Formula b) const {
      return {owner, sr_apply(owner->handle.get(), op, id, owner->index(b))};
    }

  public:
    Formula operator!() const { return unary(SR_NOT); }
    Formula exists() const { return unary(SR_EXISTS); }
    Formula forall() const { return unary(SR_FORALL); }
    Formula next() const { return unary(SR_NEXT); }
    Formula always() const { return unary(SR_ALWAYS); }
    Formula eventually() const { return unary(SR_EVENTUALLY); }
    Formula operator&(Formula b) const { return binary(SR_AND, b); }
    Formula operator|(Formula b) const { return binary(SR_OR, b); }
    Formula implies(Formula b) const { return binary(SR_IMPLIES, b); }
    Formula until(Formula b) const { return binary(SR_UNTIL, b); }
    Formula weak_until(Formula b) const { return binary(SR_WEAK_UNTIL, b); }
    Formula release(Formula b) const { return binary(SR_RELEASE, b); }
    Formula leads_to(Formula b) const { return binary(SR_LEADS_TO, b); }
  };
  struct Fairness {
    Formula step;
    bool strong;
  };
  friend Fairness weak(Formula f) { return {f, false}; }
  friend Fairness strong(Formula f) { return {f, true}; }

private:
  struct Callback {
    Model *model;
    Pred pred;
    Step step;
  };
  std::deque<Callback> callbacks;
  std::unordered_map<string, S> states;
  vector<S> initial;
  Next next;
  Key key;
  std::exception_ptr failure;
  std::unique_ptr<sr_model, decltype(&sr_free)> handle;
  int index(Formula f) const {
    if (f.owner != this)
      throw std::invalid_argument("foreign formula");
    return f.id;
  }
  static const char *checked(const string &value) {
    if (value.find('\0') != string::npos)
      throw std::invalid_argument("embedded NUL");
    return value.c_str();
  }
  const char *intern(const S &s) {
    auto k = key(s);
    checked(k);
    return states.try_emplace(k, s).first->first.c_str();
  }
  template <class F> int guarded(F f) noexcept {
    try {
      return f();
    } catch (...) {
      failure = std::current_exception();
      return -1;
    }
  }
  static int expand(void *p, const char *s, sr_row *row) noexcept {
    auto &m = *static_cast<Model *>(p);
    return m.guarded([&] {
      for (auto &e : m.next(m.states.at(s)))
        if (sr_emit(row, checked(e.action), m.intern(e.to)))
          return -1;
      return 0;
    });
  }
  static int test(void *p, const char *s) noexcept {
    auto &c = *static_cast<Callback *>(p);
    return c.model->guarded([&] { return c.pred(c.model->states.at(s)); });
  }
  static int taken(void *p, const char *s, const char *a,
                   const char *t) noexcept {
    auto &c = *static_cast<Callback *>(p);
    return c.model->guarded([&] {
      return c.step(c.model->states.at(s), a, c.model->states.at(t));
    });
  }
  vector<Hop<S>> copy(const sr_hop *path, size_t n) const {
    vector<Hop<S>> out;
    for (size_t i = 0; i < n; i++)
      out.push_back({path[i].slot, path[i].action, states.at(path[i].to)});
    return out;
  }
  void require(bool ok) const {
    if (!ok)
      throw std::runtime_error(sr_error(handle.get()));
  }
  void add(const string &name, sr_kind k, Formula f,
           const vector<Fairness> &fair = {}) {
    vector<sr_fair> classes;
    for (auto &a : fair)
      classes.push_back({index(a.step), a.strong});
    require(sr_query(handle.get(), checked(name), k, index(f), classes.data(),
                     classes.size()) == 0);
  }

public:
  Model(vector<S> init, Next generate, Key identify)
      : initial(std::move(init)), next(std::move(generate)),
        key(std::move(identify)), handle(sr_new(expand, this), &sr_free) {
    require(bool(handle));
    for (const auto &s : initial)
      require(sr_initial(handle.get(), intern(s)) == 0);
  }
  Model(const Model &) = delete;
  Model &operator=(const Model &) = delete;
  Formula atom(const string &name, Pred f) {
    callbacks.push_back({this, std::move(f), {}});
    return {this,
            sr_atom(handle.get(), checked(name), test, &callbacks.back())};
  }
  Formula step(const string &name, Step f) {
    callbacks.push_back({this, {}, std::move(f)});
    return {this,
            sr_step(handle.get(), checked(name), taken, &callbacks.back())};
  }
  void invariant(const string &name, Pred f) {
    add(name, SR_INVARIANT, atom(name, std::move(f)));
  }
  void reachable(const string &name, Pred f) {
    add(name, SR_REACH, atom(name, std::move(f)));
  }
  void always_reachable(const string &name, Pred f) {
    add(name, SR_RECOVER, atom(name, std::move(f)));
  }
  void ctlstar(const string &name, Formula f,
               const vector<Fairness> &fair = {}) {
    add(name, SR_CTLSTAR, f, fair);
  }
  void ltl(const string &name, Formula f, const vector<Fairness> &fair = {}) {
    add(name, SR_LTL, f, fair);
  }
  Report<S> check(sr_options options = {}) {
    failure = nullptr;
    states.clear();
    for (auto &s : initial)
      intern(s);
    auto *r = sr_check(handle.get(), options);
    // A completed check may have met an error past the state where it stopped.
    if (!r && failure)
      std::rethrow_exception(failure);
    require(r != nullptr);
    Report<S> out{r->backend, r->mode, {}, {}};
    if (r->complete)
      out.complete = Stats{r->states, r->edges, r->depth};
    for (size_t i = 0; i < r->count; i++) {
      auto &x = r->results[i];
      Result<S> value{x.name, x.verdict, x.reason, {}};
      if (auto t = x.trace)
        value.trace =
            Trace<S>{states.at(t->start), copy(t->prefix, t->prefix_len),
                     copy(t->cycle, t->cycle_len)};
      out.results.push_back(std::move(value));
    }
    return out;
  }
  void replay(const Trace<S> &trace, sr_mode mode = SR_TERMINAL) {
    // Keep the supplied values alive while checking each canonical target.
    std::deque<string> storage;
    auto save = [&](const S &s) {
      storage.push_back(key(s));
      return checked(storage.back());
    };
    auto convert = [&](const vector<Hop<S>> &path) {
      vector<sr_hop> hops;
      for (auto &h : path)
        hops.push_back({h.slot, checked(h.action), save(h.to)});
      return hops;
    };
    auto prefix = convert(trace.prefix), cycle = convert(trace.cycle);
    sr_trace t{save(trace.start), prefix.data(), cycle.data(), prefix.size(),
               cycle.size()};
    failure = nullptr;
    int rc = sr_replay(handle.get(), mode, &t);
    if (failure)
      std::rethrow_exception(failure);
    require(rc == 0);
  }
};
} // namespace stateright
