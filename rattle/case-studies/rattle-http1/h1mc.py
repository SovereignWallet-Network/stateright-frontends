"""Model check rattle-http1's Client and Server joined by a TCP model."""
import os, sys, tempfile, subprocess
from contextlib import contextmanager
from pathlib import Path
HERE = Path(__file__).resolve().parent
FRONT = HERE.parents[2]  # this repository
sys.path[:0] = [str(FRONT / "rattle"), str(FRONT / "python"), str(HERE)]
import stateright as sr
from model import decode
import flatten
KEYS = "right_host body extra chunk cap linger keep_reading purge".split()
NAMES = "a r fed seof resp t u ceof cw cs ss rst lost sphase cphase queued".split()
SP = "read body dispatched responding failed closed".split(); CP = "idle read body done failed closed".split()
def V(s): return dict(zip(NAMES, s))
def compile_pair(out):
    out = Path(out); flatten.lay(out, (HERE / "pair.rt").read_text()); (out / "src/tcp.rt").write_text((HERE / "tcp.rt").read_text())
    r = subprocess.run(["rattlec", "build", str(out), "-o", str(out / "pair"), "--out-dir", str(out / "gen")], capture_output=True, text=True)
    if r.returncode: raise SystemExit("\n".join(l for l in r.stderr.splitlines() if "error" in l or "-->" in l or l.startswith("rattlec"))[:3000])
    return out / "pair"
def model(exe, p):
    def req(cmd, words=()):
        r = subprocess.run([str(exe), cmd, *map(str, p), *map(str, words)], capture_output=True, text=True, timeout=5)
        if r.returncode: raise RuntimeError(r.stderr)
        return decode(r.stdout, cmd == "start")
    return sr.Model(req("start"), lambda s: req("step", s))
def lost(s):
    "The server wrote its whole answer, and the client ended without one."
    v = V(s); return v["queued"] > 0 and v["t"] == v["queued"] and v["cphase"] in (4, 5)
over = sr.atom("client finished", lambda s: V(s)["cphase"] >= 3)
closed = sr.atom("both sockets closed", lambda s: V(s)["cs"] == 1 and V(s)["ss"] == 2)
PROPS = [sr.invariant("a fully written answer is never lost", lambda s: not lost(s)),
         sr.ltl("the client always finishes", over.eventually()),
         sr.ltl("both sockets always close", closed.eventually()),
         sr.reachable("client delivered an answer", lambda s: V(s)["cphase"] == 3)]
def line(s):
    v = V(s); r = {0:"",1:" RST-in-flight",2:" RST"}[v["rst"]] + (" answer-discarded" if v["lost"] else "")
    return f"client {CP[v['cphase']]:7} wrote {v['a']:3} read {v['u']:3} | server {SP[v['sphase']]:10} read {v['r']:3} wrote {v['t']:3}/{v['queued']:3} socket {['open','write-shut','closed'][v['ss']]}{r}"
def check(exe, title, traces=True, **kw):
    base = dict(right_host=1, body=40, extra=0, chunk=48, cap=96, linger=0, keep_reading=1, purge=0); base.update(kw)
    m = model(exe, [base[k] for k in KEYS]); got = {}
    print(f"\n### {title}\n    {base}")
    for b in ("stateright-tl", "stateright"):
        r = m.check(*PROPS, backend=b, timeout=300); c = r.complete
        print(f"  [{b}] {c.states} states {c.edges} edges: " + ", ".join(x.verdict for x in r.results))
        for x in r.results:
            if x.trace: m.replay(x.trace, r.mode)
            assert got.setdefault(x.name, x.verdict) == x.verdict
            if traces and b == "stateright-tl" and x.verdict == "Violated":
                print(f"    {x.name}:")
                for h in x.trace.prefix: print(f"      {h.action:32} {line(h.to)}")
                if x.trace.cycle: print("      -- forever --", [h.action for h in x.trace.cycle])
    return [got[p.name] for p in PROPS]
