"""Fair-cycle search for common liveness shapes on an explicit graph.

Only strong fairness over action names is needed here. Everything else goes
to an engine. A missing row is an unexpanded state, which no cycle may use.
"""

from __future__ import annotations

from collections import deque


class Search:
    def __init__(self, rows, truth, classes):
        self.truth = truth
        # Terminal states repeat forever with a step that is in no class.
        self.rows = [
            None
            if r is None
            else [(e.to, k, e.action) for k, e in enumerate(r)] or [(i, -1, None)]
            for i, r in enumerate(rows)
        ]
        self.classes = list(classes.values())
        self.enabled = [
            {j for j, c in enumerate(self.classes) if any(a in c for _, _, a in r)}
            if r
            else set()
            for r in self.rows
        ]

    # Formulas
    def value(self, f):
        """Truth per state of a Boolean combination of state atoms, or None."""
        if f.op == "state":
            return self.truth[f]
        if f.op not in ("not", "and", "or", "implies"):
            return None
        args = [self.value(a) for a in f.args]
        if any(a is None for a in args):
            return None
        if f.op == "not":
            return [not x for x in args[0]]
        join = {
            "and": lambda x, y: x and y,
            "or": lambda x, y: x or y,
            "implies": lambda x, y: not x or y,
        }[f.op]
        return [join(x, y) for x, y in zip(*args)]

    def shape(self, f):
        """Trigger, goal and kind of a supported formula."""
        if f.op in ("eventually", "always"):
            inner = f.args[0]
            v = self.value(inner)
            if v is not None:
                return ("F" if f.op == "eventually" else "G"), None, v
            if inner.op in ("eventually", "always") and inner.op != f.op:
                v = self.value(inner.args[0])
                if v is not None:
                    return ("GF" if f.op == "always" else "FG"), None, v
            if f.op == "always" and inner.op == "implies":
                p, q = inner.args
                if q.op == "eventually":
                    p, q = self.value(p), self.value(q.args[0])
                    if p is not None and q is not None:
                        return "leads", p, q
        if f.op == "leads_to":
            p, q = map(self.value, f.args)
            if p is not None and q is not None:
                return "leads", p, q
        return None

    def supports(self, p):
        if p.kind in ("invariant", "reach", "recover"):
            return True
        return p.kind == "ltl" and not p.fair and self.shape(p.formula) is not None

    def run(self, p):
        """A pair (prefix, cycle) of choices, or None. For a reachability
        query it is a witness and otherwise a counterexample."""
        n = len(self.rows)
        if p.kind in ("invariant", "reach"):
            v = self.value(p.formula)
            return self.stem(lambda i: v[i] == (p.kind == "reach"))
        if p.kind == "recover":
            return self.trap(self.value(p.formula))
        kind, trigger, goal = self.shape(p.formula)
        bad = [not g for g in goal]
        if kind == "G":
            # Extend the finite prefix to a full fair execution.
            return self.lasso([bad[i] for i in range(n)], [True] * n, None)
        if kind == "F":
            return self.lasso(None, bad, None)
        if kind == "GF":
            return self.lasso([True] * n, bad, None, free=True)
        if kind == "FG":
            return self.lasso([True] * n, [True] * n, bad, free=True)
        return self.lasso([t and b for t, b in zip(trigger, bad)], bad, None)

    # Graph search
    def stem(self, target):
        """Shortest choices from the start to a state."""
        parent, queue = {0: None}, deque([0])
        while queue:
            i = queue.popleft()
            if target(i):
                return self.back(parent, i), []
            for to, k, _ in self.rows[i] or ():
                if to not in parent:
                    parent[to] = (i, k)
                    queue.append(to)
        return None

    @staticmethod
    def back(parent, i):
        out = []
        while parent[i] is not None:
            i, k = parent[i]
            out.append(k)
        return out[::-1]

    def trap(self, goal):
        """Shortest path to a state from which no path reaches the goal.
        An unexpanded state might reach it."""
        reverse = [[] for _ in self.rows]
        for i, r in enumerate(self.rows):
            for to, _, _ in r or ():
                reverse[to].append(i)
        good = {i for i, g in enumerate(goal) if g or self.rows[i] is None}
        work = list(good)
        while work:
            for i in reverse[work.pop()]:
                if i not in good:
                    good.add(i)
                    work.append(i)
        return self.stem(lambda i: i not in good)

    def lasso(self, switch, allowed, visit, free=False):
        """Reach a switch state on any path (None for the start), then stay
        in allowed states forever, on a fair cycle that includes a visit
        state. With free, only the cycle must stay in allowed states."""
        region = self.regions(allowed, visit)
        if not region:
            return None
        parent, queue = {}, deque()

        def push(node, via):
            if node not in parent:
                parent[node] = via
                queue.append(node)

        def enter(i, via):
            if switch is None:
                if allowed[i]:
                    push((i, True), via)
                return
            push((i, False), via)

        enter(0, None)
        while queue:
            node = queue.popleft()
            i, late = node
            if not late and switch is not None and switch[i]:
                if free or allowed[i]:
                    parent.setdefault((i, True), parent[node])
                    queue.append((i, True))
            if late and i in region:
                prefix = self.back(parent, node)
                return prefix, self.cycle(i, region[i], visit)
            for to, k, _ in self.rows[i] or ():
                if not late:
                    push((to, False), (node, k))
                elif free or allowed[to]:
                    push((to, True), (node, k))
        return None

    def components(self, nodes):
        """Tarjan's algorithm without recursion."""
        index, low, stack, on = {}, {}, [], set()
        for root in nodes:
            if root in index:
                continue
            work = [(root, 0)]
            while work:
                v, k = work.pop()
                if k == 0:
                    index[v] = low[v] = len(index)
                    stack.append(v)
                    on.add(v)
                row = self.rows[v] or ()
                descend = False
                while k < len(row):
                    t = row[k][0]
                    k += 1
                    if t not in nodes:
                        continue
                    if t not in index:
                        work += [(v, k), (t, 0)]
                        descend = True
                        break
                    if t in on:
                        low[v] = min(low[v], index[t])
                if descend:
                    continue
                if low[v] == index[v]:
                    part = set()
                    while True:
                        w = stack.pop()
                        on.discard(w)
                        part.add(w)
                        if w == v:
                            break
                    yield part
                if work:
                    u = work[-1][0]
                    low[u] = min(low[u], low[v])

    def regions(self, allowed, visit):
        """Each state on a fair cycle, with the largest set for such a cycle."""
        found = {}
        work = [{i for i, r in enumerate(self.rows) if r and allowed[i]}]
        while work:
            for part in self.components(work.pop()):
                inner = {a for i in part for to, _, a in self.rows[i] if to in part}
                if not inner or (visit and not any(visit[i] for i in part)):
                    continue
                on = set().union(*(self.enabled[i] for i in part))
                starved = {j for j in on if not self.classes[j] & inner}
                if starved:
                    # Such a class may only be enabled finitely often.
                    rest = {i for i in part if not self.enabled[i] & starved}
                    if rest:
                        work.append(rest)
                    continue
                for i in part:
                    found[i] = part
        return found

    def walk(self, start, part, accept):
        parent, queue = {start: None}, deque([start])
        while queue:
            i = queue.popleft()
            for to, k, a in self.rows[i]:
                if to not in part:
                    continue
                if accept(i, a, to):
                    return self.back(parent, i) + [k], i
                if to not in parent:
                    parent[to] = (i, k)
                    queue.append(to)
        raise AssertionError("broken region")

    def cycle(self, start, part, visit):
        """A closed walk that takes every enabled class and a visit state."""
        needs = []
        if visit:
            needs.append(lambda i, a, to: visit[i])
        on = set().union(*(self.enabled[i] for i in part))
        needs += [lambda i, a, to, c=self.classes[j]: a in c for j in sorted(on)]
        out, met, here = [], [], start
        for need in needs:
            if any(need(*m) for m in met):
                continue
            here = self.extend(out, met, here, part, need)
        if not out or here != start:
            self.extend(out, met, here, part, lambda i, a, to: to == start)
        return out

    def extend(self, out, met, here, part, need):
        choices, _ = self.walk(here, part, need)
        for k in choices:
            to, _, a = next(e for e in self.rows[here] if e[1] == k)
            met.append((here, a, to))
            here = to
        out += choices
        return here
