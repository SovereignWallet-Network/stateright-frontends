"""Check nested path quantifiers independently using finite graph reachability."""

import argparse
import subprocess
import json
from oracle import build, case, check, closure, recurrent_sets, require, run


def verify_fair(seed, fair, model=None):
    """Compare fair CTL* answers with an enumeration of recurrent sets."""
    c = dict(case(seed) if model is None else model, fair=fair)
    req, rows, _ = build(c)
    graph = c["graph"]
    every = set(range(len(graph)))
    p, q = ({i for i in every if c[key] >> i & 1} for key in ("p", "q"))
    g = [row + ([(i, 0)] if c["mode"] == "Tlc" or not row else [])
         for i, row in enumerate(graph)]
    reach = [closure(g, [i], every) for i in every]
    # build() numbers states by discovery. Only reachable ones can recur.
    order = sorted(set().union(*(reach[i] for i in c["initial"])))
    recurrent = recurrent_sets(g, order, fair)

    def some(s, allowed, wanted):
        # A fair path from s stays in allowed and recurs in a wanted set.
        inside = closure(g, [s], allowed)
        return any(r <= inside and wanted(r) for r in recurrent)

    nodes = req["nodes"]

    def node(op, left, right=0):
        nodes.append(dict(op=op, name="", left=left, right=right))
        return len(nodes) - 1

    def gf(index):
        return node("always", node("eventually", index))

    # Progress on p is inevitable from here under the assumptions.
    settled = {s for s in order if not some(s, every, lambda r: not r & p)}
    agfp = node("forall", gf(0))
    eg_not_q = {s for s in order if some(s, every - q, lambda r: True)}
    checks = [
        # A F p
        (node("forall", node("eventually", 0)),
         lambda s: not some(s, every - p, lambda r: True)),
        # E (GF p & GF q)
        (node("exists", node("and", gf(0), gf(1))),
         lambda s: some(s, every, lambda r: r & p and r & q)),
        # A (GF q -> GF p)
        (node("forall", node("implies", gf(1), gf(0))),
         lambda s: not some(s, every, lambda r: r & q and not r & p)),
        # A G (E F (A GF p)), which needs fairness in the inner quantifier only
        (node("forall", node("always", node("exists", node("eventually", agfp)))),
         lambda s: all(reach[t] & settled for t in reach[s])),
        # A G (p -> E G !q), a nested existential claim about fair paths
        (node("forall", node("always", node("implies", 0,
              node("exists", node("always", node("not", 1)))))),
         lambda s: reach[s] & p <= eg_not_q),
    ]
    req["queries"] = [
        dict(kind="ctlstar", root=i, fair=[dict(id=a, strong=b) for a, b in fair])
        for i, _ in checks
    ]
    want = ["Verified" if all(test(s) for s in c["initial"]) else "Violated"
            for _, test in checks]
    got = check("stateright-engine", req, rows)
    require(got == want, (seed, fair, got, want))
    return want


def verify(seed, model=None):
    c = case(seed) if model is None else model
    req, rows, _ = build(c)
    g = c["graph"]
    all_states = set(range(len(g)))
    p, q = ({i for i in all_states if c[key] >> i & 1} for key in ("p", "q"))
    # Add exactly the stutters admitted by the completion mode.
    g = [row + ([(i, 0)] if c["mode"] == "Tlc" or not row else [])
         for i, row in enumerate(g)]
    reach = [closure(g, [i], all_states) for i in all_states]
    can_p = {i for i in all_states if reach[i] & p}

    def recurring(s, allowed, left, right):
        # A path staying in allowed can visit both sets infinitely often
        # iff it can enter a nonempty closed walk through both sets.
        for a in closure(g, [s], allowed) & left:
            after = closure(g, [t for t, _ in g[a]], allowed)
            if a in after and any(a in closure(g, [b], allowed) for b in after & right):
                return True
        return False

    nodes = req["nodes"]
    def node(op, left, right=0):
        nodes.append(dict(op=op, name="", left=left, right=right))
        return len(nodes) - 1

    def gf(index):
        return node("always", node("eventually", index))

    efp = node("exists", node("eventually", 0))
    gfq = gf(1)
    checks = [
        # A G (E F p)
        (node("forall", node("always", efp)), lambda s: reach[s] <= can_p),
        # E (GF p & GF q), requiring the same path.
        (node("exists", node("and", gf(0), gfq)),
         lambda s: recurring(s, all_states, p, q)),
        # E (G (E F p) & GF q)
        (node("exists", node("and", node("always", efp), gfq)),
         lambda s: recurring(s, can_p, q, q)),
        # A (GF q -> GF p), dual to a reachable q-cycle avoiding p.
        (node("forall", node("implies", gfq, gf(0))),
         lambda s: not any(recurring(i, all_states - p, q, q) for i in reach[s])),
    ]
    req["queries"] = [dict(kind="ctlstar", root=i, fair=[]) for i, _ in checks]
    want = ["Verified" if all(test(s) for s in c["initial"]) else "Violated"
            for _, test in checks]
    got = check("stateright-engine", req, rows)
    require(got == want, (seed, got, want))


def malformed():
    req, _, _ = build(case(7))
    nodes = req["nodes"]
    nodes.append(dict(op="exists", name="", left=2, right=0))  # step atom
    nodes.append(dict(op="forall", name="", left=1, right=0))
    for kind, root, fair in [
        ("ctlstar", len(nodes) - 2, []),
        ("ctlstar", req["queries"][2]["root"], []),  # unbound eventually
        ("ctlstar", len(nodes) - 1, [dict(id=0, strong=True)]),  # state atom
        ("ltl", len(nodes) - 1, []),
    ]:
        req["queries"] = [dict(kind=kind, root=root, fair=fair)]
        for exe in ("stateright-engine", "stateright-upstream"):
            p = subprocess.run([exe], input=json.dumps(req) + "\n", text=True,
                               capture_output=True, timeout=5)
            require(p.returncode and not p.stdout, (kind, root, exe, p))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    malformed()
    if args.smoke:
        # From 0, stay at 0 or move irreversibly to 1. Both have self-loops.
        # AG EF p holds; E(GF p & GF q) fails because p/q never recur together.
        model = dict(seed=0, graph=[[(0, 0), (1, 1)], [(1, 0)]],
                     mode="Terminal", initial=[0], p=2, q=1, fair=[], neg=0)
        verify(0, model)
        # Leaving 0 is always enabled, so weak fairness makes 1 inevitable.
        moving = dict(model, graph=[[(0, 0), (1, 3)], [(1, 0)]])
        a = verify_fair(0, [], moving)
        b = verify_fair(0, [(2, False)], moving)
        require((a[0], b[0]) == ("Violated", "Verified"), "fairness had no effect")
        run(model)  # independent invariant/LTL controls on both backends
        print("Packaged engines passed nested and fair CTL*, invariant and LTL controls.")
        raise SystemExit(0)
    classes = [
        [(2, False)],
        [(2, True)],
        [(2, True), (3, False)],
        [(2, False), (3, True)],
    ]
    changed = 0
    for i in range(1000):
        verify(i)
        plain = verify_fair(i, [])
        changed += plain != verify_fair(i, classes[i % len(classes)])
    require(changed > 100, "fairness rarely mattered")
    print("4,000 CTL* verdicts matched the graph oracle. 8 malformed requests rejected.")
    print(f"10,000 further verdicts matched, half of them under fairness. "
          f"It changed an answer in {changed} of 1,000 models.")
