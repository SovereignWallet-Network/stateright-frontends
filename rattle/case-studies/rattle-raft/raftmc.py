"""Model check PraxisGrove/rattle-raft through the Rattle frontend in this repository."""
import hashlib, os, subprocess, sys
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
FRONT = HERE.parents[2]                                   # this repository
RAFT = Path(os.environ.get("RATTLE_RAFT", HERE / "build/rattle-raft"))   # checkout of the target
sys.path[:0] = [str(FRONT / "rattle"), str(FRONT / "python")]
import stateright as sr                                   # noqa: E402
from model import compile_model, decode, machine          # noqa: E402  (the Rattle front end)

SHA = "64d2cf05bce120c637c7aa70e52095a9ec31f31ffe0834a59e6fc440aef2bb28"
TARGETS = '#![targets("x86_64-linux")]\n'

# Candidate fixes, each an exact, single-occurrence replacement.
TIMER = [("""        self.known_leader = leader;
        self.election_elapsed = 0;
    }
""", """        self.known_leader = leader;
    }
""")]
SNAPSHOT = [
    # Follower: acknowledge the prefix it already has, not its own older snapshot index.
    ("""                        term: self.current_term,
                        last_included_index: self.snapshot_last_index,
                    },
                );
            }
""", """                        term: self.current_term,
                        last_included_index,
                    },
                );
            }
"""),
    # Leader: any success for this term proves the match point, so next_index may move past it.
    ("""                    if last_included_index > prev_m {
                        self.match_index.insert(msg.from, last_included_index);
                        self.next_index.insert(msg.from, last_included_index + 1);
                    }
""", """                    if last_included_index >= prev_m {
                        self.match_index.insert(msg.from, last_included_index);
                        self.next_index.insert(msg.from, last_included_index + 1);
                    }
"""),
    ("""                    if match_index > prev_match {
""", """                    if match_index >= prev_match {
"""),
]
FIXES = {"timer": TIMER, "snapshot": SNAPSHOT}


def source(fixes=()):
    text = (RAFT / "src/lib.rt").read_text()
    assert hashlib.sha256(text.encode()).hexdigest() == SHA, "rattle-raft changed"
    assert text.count(TARGETS) == 1
    text = text.replace(TARGETS, "")          # rattlec does not know this platform attribute
    for f in fixes:
        for old, new in FIXES[f]:
            assert text.count(old) == 1, (f, text.count(old), old)
            text = text.replace(old, new)
    return text + (HERE / "harness.rt").read_text()


KEYS = ("timed t1 t2 t3 heartbeat elections proposals compactions drops dups "
        "restarts keep stops isolations outage").split()


def params(**kw):
    base = dict(timed=0, t1=3, t2=3, t3=3, heartbeat=1, elections=0, proposals=0, compactions=0,
                drops=0, dups=0, restarts=0, keep=0, stops=0, isolations=0, outage=0)
    assert kw.keys() <= base.keys()
    base.update(kw)
    return [base[k] for k in KEYS]


@contextmanager
def serve(p, fixes=(), compiler=os.environ.get("RATTLE_COMPILER", "guarded"), stock=False):
    """stock=True uses the front end's machine() unchanged: one process per expansion."""
    with TemporaryDirectory(prefix="raftmc-") as d:
        src = Path(d) / "raft_mc.rt"
        src.write_text(source(fixes))
        if stock:
            with machine(src, *p, compiler=compiler) as m:
                yield m
            return
        exe = Path(d) / "machine"
        compile_model(src, exe, compiler)
        start = subprocess.run([str(exe), "start", *map(str, p)], check=True, capture_output=True, text=True)
        w = subprocess.Popen([str(exe), "serve", *map(str, p)], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, text=True, bufsize=1 << 20)

        def step(state):
            w.stdin.write(" ".join(map(str, state)) + "\n"); w.stdin.flush()
            head = w.stdout.readline()
            if not head:
                raise RuntimeError(f"worker died on {state}")
            return decode(head + "".join(w.stdout.readline() for _ in range(int(head))), False)
        try:
            yield sr.Model(decode(start.stdout, True), step)
        finally:
            w.stdin.close(); w.wait()


class Node: pass
class View:
    """Decode a state tuple. Mirrors World::words in harness.rt."""
    def __init__(self, w):
        it = iter(w); n = lambda: next(it); seq = lambda: [n() for _ in range(n())]
        self.faults, self.bad = n(), n()
        self.left = [n() for _ in range(8)]
        self.isolated, self.outage = n(), n()
        self.chosen = seq()
        self.nodes = []
        for i in range(3):
            x = Node(); x.id = i + 1
            x.alive, x.role, x.term, x.voted, x.commit, x.applied_to, x.elapsed, x.hb, x.votes = (n() for _ in range(9))
            x.next = [n() for _ in range(3)]; x.match = [n() for _ in range(3)]
            x.snap, x.snap_term = n(), n(); x.snap_data = seq()
            x.log = [(n(), n()) for _ in range(n())]
            x.applied = seq(); x.last = x.snap + len(x.log)
            self.nodes.append(x)
        self.inflight = n()

    @property
    def up(self): return [x for x in self.nodes if x.alive and x.id != self.isolated]
    @property
    def leader(self):
        """A leader its connected majority would follow, if any."""
        up = self.up
        if len(up) < 2: return None
        top = max(x.term for x in up)
        return next((x for x in up if x.role == 2 and x.term == top), None)

    def __str__(self):
        out = []
        for x in self.nodes:
            if not x.alive: out.append(f"n{x.id}:down"); continue
            tag = "FCL"[x.role] + ("!" if x.id == self.isolated else "")
            s = f"n{x.id}:{tag} t{x.term} last{x.last} ci{x.commit} snap{x.snap} el{x.elapsed}"
            if x.role == 2: s += f" next{x.next} match{x.match}"
            out.append(s)
        return " | ".join(out) + (f" | net {self.inflight}" if self.inflight else "")


from functools import lru_cache
view = lru_cache(maxsize=1 << 12)(View)

SAFETY = [
    sr.invariant("election safety: one leader per term", lambda s: s[0] & 1 == 0),
    sr.invariant("log matching", lambda s: s[0] & 2 == 0),
    sr.invariant("state machine safety: same value applied at each index", lambda s: s[0] & 4 == 0),
    sr.invariant("no gap in applied entries", lambda s: s[0] & 8 == 0),
    sr.invariant("leader completeness", lambda s: s[0] & 16 == 0),
]
has_leader = sr.atom("leader", lambda s: view(s).leader is not None)
def _replicated(s):
    """Every connected follower holds every entry in the leader's log.
    A stale, uncommitted extra tail is legal in Raft, so lengths may differ."""
    v = view(s); l = v.leader
    if l is None: return False
    for x in v.up:
        if x.last < l.last: return False
        for i, entry in enumerate(l.log, l.snap + 1):
            if i > x.snap and x.log[i - x.snap - 1] != entry: return False
    return True
replicated = sr.atom("connected followers hold every entry in the leader's log", _replicated)
def _current_stuck(s):
    v = view(s); l = v.leader
    return l is not None and l.commit < l.last and bool(l.log) and l.log[-1][0] == l.term
def _inherited_stuck(s):
    v = view(s); l = v.leader
    return l is not None and l.commit < l.last and bool(l.log) and l.log[-1][0] < l.term
current_commits = ~sr.atom("own-term entry uncommitted", _current_stuck)
inherited_commits = ~sr.atom("inherited entry uncommitted", _inherited_stuck)


def show(result, limit=60):
    t = result.trace
    print("      ", view(t.start))
    for h in t.prefix[:limit]: print(f"   {h.action:34}", view(h.to))
    if t.cycle:
        print("   -- repeats forever --")
        for h in t.cycle[:limit]: print(f"   {h.action:34}", view(h.to))


def check(title, p, props, backends=("stateright-tl", "stateright"), fixes=(), traces=True, stock=False, timeout=1500, limits=None):
    import time
    print(f"\n### {title}\n    params {dict((k,v) for k,v in zip(KEYS,p) if v)} fixes={list(fixes)}")
    seen = {}
    with serve(p, fixes, stock=stock) as m:
        for b in backends:
            t = time.time(); r = m.check(*props, backend=b, timeout=timeout, limits=limits)
            c = r.complete
            print(f"  [{b}] {c.states if c else '?'} states, {c.edges if c else '?'} edges, {time.time()-t:.1f}s")
            for x in r.results:
                print(f"    {x.verdict:12} {x.name}" + (f"  ({x.reason})" if x.verdict == "Inconclusive" else ""))
                if x.trace: m.replay(x.trace, r.mode)
                assert seen.setdefault(x.name, x.verdict) == x.verdict, "engines disagree"
                if x.trace and traces and b == backends[0]: show(x)
            sys.stdout.flush()
    return seen
