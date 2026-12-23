# C++17

Install a [checker](../README.md#start-with-one-library), C11 and C++17 compilers and json-c development headers. One install command builds and installs the shared C implementation alongside the C++ header. It needs no other frontend installed.

```sh
make -C cpp install PREFIX="$HOME/.local"
c++ -std=c++17 -I"$HOME/.local/include" cpp/channel.cpp -L"$HOME/.local/lib" -lstateright -ljson-c -o /tmp/channel-cpp
/tmp/channel-cpp stateright-tl Terminal 4
```

Use the [header](stateright.hpp) with an immutable, copyable state type. The last argument maps each state to an exact UTF-8 string key. Include all relevant fields. The model retains snapshots by key and owns its expression arena. Formulas belong to their creating model. Reports contain independent copies of snapshots.

```cpp
#include <stateright.hpp>
#include <iostream>
int main() {
    using namespace stateright;
    Model<int> m({0}, [](int s) -> vector<Transition<int>> {
        if (s == 1) return {};
        return {{"drop", 0}, {"ack", 1}};
    }, [](int s) { return std::to_string(s); });
    auto ack = m.step("ack", [](int, const string& a, int) { return a == "ack"; });
    auto done = m.atom("done", [](int s) { return s == 1; });
    m.ltl("progress", done.eventually());
    m.ltl("fair progress", done.eventually(), {weak(ack)});
    sr_options options{};
    options.backend = SR_UPSTREAM;
    auto r = m.check(options);
    for (const auto& x : r.results) {
        std::cout << x.name << " " << x.verdict << " " << x.reason << "\n";
        if (x.trace) m.replay(*x.trace, r.mode);
    }
}
```

The [batch channel](channel.cpp) uses `invariant`, `reachable`, `always_reachable` and `ltl`. Expressions support `!`, `&`, `|`, `implies`, `next`, `always`, `eventually`, `until`, `weak_until`, `release` and `leads_to`. Pass a vector of `weak` and `strong` step assumptions to each LTL query.

Use the [C options](../c/README.md) for bounds, engine and mode. Always zero-initialize options. Failures throw exceptions, including exceptions rethrown from callbacks after native cleanup. Replaying a saved trace requires the same canonical key function, initial states, mode and transition ordering.

## Compare the engines

The library defaults to Stateright-TL. Set `options.backend = SR_BOTH` to compare TL and original Stateright. Install all three executables for this mode. See the [capability table](../README.md#select-a-backend), the [eight example protocols](../docs/) and [recording and replay](../docs/replay.md).

## Branching time

Use `always_reachable` on either backend for recovery of one state atom.
For CTL* expressions on Stateright-TL, compose path quantifiers with the
existing temporal operators. With the channel above, every reachable state
can reach completion, but the channel can also drop indefinitely.

```cpp
m.ctlstar("recovery stays possible", done.eventually().exists().always().forall());
m.ctlstar("some path drops forever", (!done).always().exists());
```

Supply a state formula built from state atoms. Pass fairness as a third argument,
as for `ltl`, to restrict every path quantifier to fair paths. A violation
identifies a failing initial state, and under fairness may add a path with a
repeating cycle. Fairness on CTL* needs a library and engine from this
source revision. v0.5.0 rejects it. The upstream backend returns `Inconclusive` for CTL* queries.
