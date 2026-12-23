"""Tiny exact oracle. Enumerate every possible recurrent vertex subset, no Rust code."""

import itertools, json, random, struct, subprocess, sys, argparse
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from evidence import replay, require


def case(seed):
    r = random.Random(seed)
    n = r.randrange(1, 7)
    graph = []
    for i in range(n):
        graph.append(
            [(r.randrange(n), r.randrange(4)) for _ in range(r.randrange(n + 2))]
        )
    return dict(
        seed=seed,
        graph=graph,
        mode=r.choice(["Terminal", "Tlc"]),
        initial=[0] + ([1] if n > 1 and r.random() < 0.25 else []),
        p=r.randrange(1 << n),
        q=r.randrange(1 << n),
        fair=r.choice([[], [(2, False)], [(2, True)], [(2, True), (3, False)]]),
        neg=r.randrange(4),
    )


def closure(g, starts, allowed):
    todo = list(set(starts) & allowed)
    seen = set(todo)
    for s in todo:
        for t, _ in g[s]:
            if t in allowed and t not in seen:
                todo.append(t)
                seen.add(t)
    return seen


def recurrent_sets(g, order, fair):
    """Vertex sets that some fair execution can visit forever.

    Any subset admitting a strongly connected closed walk qualifies. Walk all
    its internal edges to satisfy every possible fairness obligation.
    """
    recurrent = []
    for size in range(1, len(order) + 1):
        for part in itertools.combinations(order, size):
            s = set(part)
            if size == 1 and not any(t in s for t, _ in g[part[0]]):
                continue
            if any(closure(g, [v], s) != s for v in part):
                continue
            for i, strong in fair:
                flag = 1 << (i - 2)
                enabled = [any(mask & flag for _, mask in g[v]) for v in s]
                if (any if strong else all)(enabled) and not any(
                    t in s and mask & flag for v in s for t, mask in g[v]
                ):
                    break
            else:
                recurrent.append(s)
    return recurrent


def build(c):
    graph = c["graph"]
    mode = c["mode"]
    initial = c["initial"]
    fair = c["fair"]
    allstates = set(range(len(graph)))
    p, q = ({s for s in allstates if (c[k] >> s) & 1} for k in ("p", "q"))
    nodes = []

    def add(op, l=0, r=0):
        nodes.append(dict(op=op, name=str(len(nodes)), left=l, right=r))
        return len(nodes) - 1

    P, Q, A, B = add("state"), add("state"), add("step"), add("step")
    # Vertex IDs on the wire are dense in discovery order.
    order = list(initial)
    for s in order:
        for t, _ in graph[s]:
            if t not in order:
                order.append(t)
    rows = [
        dict(
            truth=[i for i, x in enumerate((p, q)) if s in x],
            actions=[
                dict(
                    name="edge",
                    to=order.index(t),
                    truth=[i + 2 for i in range(2) if mask >> i & 1],
                )
                for t, mask in graph[s]
            ],
        )
        for s in order
    ]
    g = [
        list(row) + ([(s, 0)] if not row or mode == "Tlc" else [])
        for s, row in enumerate(graph)
    ]
    reachable = set(order)
    recurrent = recurrent_sets(g, order, fair)
    if c["neg"] & 1:
        P = add("not", P)
        p = allstates - p
    if c["neg"] & 2:
        Q = add("not", Q)
        q = allstates - q

    def bad(starts, allowed):
        accessible = closure(g, starts, allowed)
        return any(s <= accessible for s in recurrent)

    queries = []
    expected = []

    def query(root, ok, kind="ltl", assume=True):
        queries.append(
            dict(
                root=root,
                kind=kind,
                fair=[dict(id=i, strong=bool(b)) for i, b in fair] if assume else [],
            )
        )
        expected.append(
            ("Witness" if ok else "Unreachable")
            if kind == "reach"
            else ("Verified" if ok else "Violated")
        )

    query(0, all(0 in row["truth"] for row in rows), "invariant", False)
    query(1, any(1 in row["truth"] for row in rows), "reach", False)
    F = add("eventually", Q)
    G = add("always", Q)
    query(F, not bad(initial, allstates - q))
    query(G, reachable <= q)
    query(add("always", F), not any(s.isdisjoint(q) for s in recurrent))
    query(add("eventually", G), all(s <= q for s in recurrent))
    query(add("leads_to", P, Q), not bad(reachable & p, allstates - q))
    query(add("always", add("implies", P, F)), not bad(reachable & p, allstates - q))

    def weak(left, right):
        return closure(g, initial, allstates - right) <= left

    query(add("until", P, Q), weak(p, q) and not bad(initial, allstates - q))
    query(add("weak_until", P, Q), weak(p, q))
    query(add("release", P, Q), weak(q, p & q))
    query(add("next", Q), all(t in q for s in initial for t, _ in g[s]))
    query(
        add("always", add("implies", A, add("next", Q))),
        all(t in q for s in reachable for t, k in g[s] if k & 1),
    )
    query(add("always", add("or", P, add("not", Q))), reachable & q <= p)
    # Forward search independently from each vertex, ignoring fairness.
    goals = {s for s in reachable if (c["q"] >> s) & 1}
    query(
        1, all(closure(g, [s], reachable) & goals for s in reachable), "recover", False
    )
    req = dict(
        version="stateright/1",
        initial=initial,
        mode=mode,
        nodes=nodes,
        queries=queries,
        limits={},
    )
    return req, rows, expected


class Blocks:
    """An independent stateright/2 encoder. It ends some blocks early and
    defines some kinds twice, which the format allows."""

    def __init__(self, rows, seed=0):
        self.rows, self.random = rows, random.Random(seed)
        self.kinds, self.sizes = {}, [0, 0]

    def encode(self, first, count):
        new, words = ([], []), []

        def kind(which, value):
            key = which, json.dumps(value)
            if key not in self.kinds or self.random.random() < 0.2:
                self.kinds[key] = self.sizes[which]
                self.sizes[which] += 1
                new[which].append(value)
            return self.kinds[key]

        count = self.random.randint(1, min(count, len(self.rows) - first))
        for row in self.rows[first : first + count]:
            words += [kind(0, row["truth"]), len(row["actions"])]
            for a in row["actions"]:
                words += [kind(1, dict(name=a["name"], truth=a["truth"])), a["to"]]
        text = b""
        if new[0] or new[1]:
            text = json.dumps(dict(states=new[0], actions=new[1])).encode()
        head = count, len(text), len(words)
        return struct.pack("<3I", *head) + text + struct.pack(f"<{len(words)}I", *words)


def check(exe, req, rows, version="stateright/1"):
    blocks = Blocks(rows, len(rows))
    with subprocess.Popen([exe], stdin=-1, stdout=-1) as proc:
        try:

            def send(data):
                proc.stdin.write(data)
                proc.stdin.flush()

            send(json.dumps(dict(req, version=version)).encode() + b"\n")
            for line in proc.stdout:
                msg = json.loads(line)
                require(msg["version"] == version, "version")
                if "expand" not in msg:
                    break
                if version == "stateright/2":
                    send(blocks.encode(msg["expand"], msg["count"]))
                else:
                    send(json.dumps(rows[msg["expand"]]).encode() + b"\n")
            else:
                raise RuntimeError("missing report")
            require(proc.wait(timeout=10) == 0, "exit")
        finally:
            if proc.poll() is None:
                proc.kill()
    require(len(msg["results"]) == len(req["queries"]), "count")
    for query, x in zip(req["queries"], msg["results"]):
        replay(req, rows, query, x)
    return [x["verdict"] for x in msg["results"]]


def run(c):
    req, rows, want = build(c)
    for exe in ["stateright-engine", "stateright-upstream"]:
        try:
            actual = check(exe, req, rows)
            batched = check(exe, req, rows, "stateright/2")
            require(actual == batched, (actual, batched))
            expect = (
                want
                if exe == "stateright-engine"
                else want[:8] + ["Inconclusive"] * 5 + want[13:]
            )
            require(actual == expect, (actual, expect))
        except Exception as e:
            path = Path(__file__).parent / "corpus" / ("seed-%s.json" % c["seed"])
            path.write_text(json.dumps(c, indent=2) + "\n")
            raise RuntimeError((exe, path, str(e))) from e
    return len(want) + 10


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=100)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--jobs", type=int, default=4)
    a = ap.parse_args()
    for f in sorted((Path(__file__).parent / "corpus").glob("*.json")):
        run(json.loads(f.read_text()))
    with ThreadPoolExecutor(a.jobs) as pool:
        n = sum(pool.map(run, map(case, range(a.seed, a.seed + a.count))))
    print(
        a.count, "seeded models,", n, "decisive verdicts matched the independent oracle"
    )
