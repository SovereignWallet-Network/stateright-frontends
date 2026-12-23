#!/usr/bin/env python3
"""Compare stateright-tla with TLC and a graph oracle on random specifications.

Usage: compare_tlc.py CHECKER TLA2TOOLS_JAR [CASES] [SEED]

Each case is a random transition system split into named actions, with random
WF and SF conditions on them. TLC decides a linear-time property. The checker
must give the same verdict twice, once for the PROPERTY and once for the query
A(property). TLC cannot decide AG EF p, so plain graph search does. Fairness of
actions in Next never makes a reachable state unreachable, so it cannot change
that answer. State counts must match TLC's too.
"""
import collections
import os
import pathlib
import random
import re
import subprocess
import sys
import tempfile

LINEAR = ["[]<>P", "<>[]P", "P ~> Q", "<>P", "[]<>P => []<>Q", "<>[]P \\/ []<>Q", "[](P => <>Q)"]


def generate(rng):
    n = rng.randint(2, 6)
    actions = []
    for _ in range(rng.randint(1, 3)):
        density = rng.choice([0.15, 0.3, 0.5])
        edges = [(s, t) for s in range(n) for t in range(n) if rng.random() < density]
        actions.append(edges or [(0, rng.randrange(n))])
    subset = lambda: sorted(s for s in range(n) if rng.random() < 0.4)
    fairness = [rng.choice(["", "", "WF", "SF"]) for _ in actions]
    return actions, fairness, subset(), subset()


def write(folder, case, formula):
    actions, fairness, p, q = case
    pairs = lambda edges: "{" + ", ".join(f"<<{s}, {t}>>" for s, t in edges) + "}"
    values = lambda xs: "{" + ", ".join(map(str, xs)) + "}"
    text = ["---- MODULE Case ----", "EXTENDS Naturals", "VARIABLE x"]
    for i, edges in enumerate(actions):
        text.append(f"A{i} == \\E e \\in {pairs(edges)} : x = e[1] /\\ x' = e[2]")
    fair = "".join(f" /\\ {kind}_x(A{i})" for i, kind in enumerate(fairness) if kind)
    text += [
        "Next == " + " \\/ ".join(f"A{i}" for i in range(len(actions))),
        f"Spec == x = 0 /\\ [][Next]_x{fair}",
        f"P == x \\in {values(p)}",
        f"Q == x \\in {values(q)}",
        f"Live == {formula}",
        "====",
    ]
    (folder / "Case.tla").write_text("\n".join(text) + "\n")
    head = "SPECIFICATION Spec\nCHECK_DEADLOCK FALSE\n"
    (folder / "Case.cfg").write_text(head)
    (folder / "Live.cfg").write_text(head + "PROPERTY Live\n")


def possible(case):
    """AG EF P by graph search."""
    actions, _, p, _ = case
    out = collections.defaultdict(set)
    for edges in actions:
        for s, t in edges:
            out[s].add(t)

    def reach(start):
        seen, work = {start}, [start]
        while work:
            for t in out[work.pop()] - seen:
                seen.add(t)
                work.append(t)
        return seen

    return all(reach(s) & set(p) for s in reach(0))


def run(folder, *command):
    r = subprocess.run(command, cwd=folder, capture_output=True, text=True, timeout=120)
    return r.returncode, r.stdout + r.stderr


def counts(text):
    found = re.findall(r"^(\d+) states generated, (\d+) distinct", text, re.M)
    return found[-1] if found else None


def main():
    checker = os.path.abspath(sys.argv[1])
    jar = os.path.abspath(sys.argv[2])
    cases = int(sys.argv[3]) if len(sys.argv) > 3 else 60
    seed = int(sys.argv[4]) if len(sys.argv) > 4 else 1
    java = ["java", "-XX:+UseSerialGC", "-XX:TieredStopAtLevel=1", "-cp", jar, "tlc2.TLC"]
    tally = collections.Counter()
    for k in range(cases):
        rng = random.Random(f"{seed}/{k}")
        case, formula = generate(rng), rng.choice(LINEAR)
        with tempfile.TemporaryDirectory() as name:
            folder = pathlib.Path(name)
            write(folder, case, formula)
            code, tlc = run(folder, *java, "-config", "Live.cfg", "Case.tla")
            assert code in (0, 13), f"case {k}: TLC failed\n{tlc}"
            expected = code == 0
            code, ours = run(folder, checker, "--config", "Live.cfg", "Case.tla")
            code2, linear = run(folder, checker, "--query", f"A ({formula})", "Case.tla")
            code3, branching = run(folder, checker, "--query", "AG EF P", "Case.tla")
            want = 0 if expected else 13
            reach = possible(case)
            problems = [
                what
                for what, ok in [
                    ("PROPERTY verdict", code == want),
                    ("query verdict", code2 == want),
                    ("AG EF verdict", code3 == (0 if reach else 13)),
                    ("state counts", counts(ours) == counts(tlc)),
                ]
                if not ok
            ]
            if problems:
                source = (folder / "Case.tla").read_text()
                sys.exit(f"case {seed}/{k}: {problems}\n{source}\nTLC:\n{tlc}\nOurs:\n{ours}\n{linear}\n{branching}")
        tally["linear holds" if expected else "linear fails"] += 1
        tally["AG EF holds" if reach else "AG EF fails"] += 1
        tally["with fairness" if any(case[1]) else "without fairness"] += 1
    print(f"{cases} specifications agree:", dict(sorted(tally.items())))


main()
