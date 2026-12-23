"""Every check in the report, with its expected verdicts asserted on both engines. About 8 minutes on 2 cores.
Pass --quick to skip the large asynchronous graphs, or --largest to add the 378,311-state one."""
import sys
from raftmc import *
T = dict(timed=1, t1=5, t2=8, t3=11, heartbeat=2)       # timeouts from the crate's own test
gf = lambda n, f: sr.ltl(n, f.eventually().always())
LEAD = gf("leader always eventually exists", has_leader)
REPL = gf("followers always eventually hold the leader's log", replicated)
OWN = gf("no own-term entry stays uncommitted forever", current_commits)
INH = gf("no inherited entry stays uncommitted forever", inherited_commits)
BOTH = ["timer", "snapshot"]
S = [p.name for p in SAFETY]
summary = []

def expect(title, p, props, violated=(), fixes=(), **kw):
    got = check(title, p, props, fixes=fixes, **kw)
    bad = {k for k, v in got.items() if v != "Verified"}
    assert bad == {q.name if hasattr(q, "name") else q for q in violated} and \
        all(got[k] == "Violated" for k in bad), (title, got)
    summary.append((title, sorted(bad) or ["all verified"]))

a = params(**T, proposals=1, isolations=1, outage=16)
expect("1 partition heals / shipped", a, [LEAD] + SAFETY, [LEAD])
expect("1 partition heals / timer fix", a, [LEAD] + SAFETY, fixes=["timer"])
c = params(**T, proposals=2, compactions=1, drops=2)
expect("2 lost acks + compaction / shipped", c, [LEAD, REPL, OWN] + SAFETY, [REPL])
expect("2 lost acks + compaction / snapshot fix", c, [LEAD, REPL, OWN] + SAFETY, fixes=["snapshot"])
expect("2 with only one lossy moment / shipped", params(**T, proposals=2, compactions=1, drops=1), [LEAD, REPL, OWN] + SAFETY)
d = params(**T, proposals=2, compactions=1, drops=2, stops=1)
expect("2+4 then one node dies / timer fix only", d, [LEAD, REPL, OWN, INH] + SAFETY, [REPL, OWN, INH], ["timer"])
expect("2+4 then one node dies / both fixes", d, [LEAD, REPL, OWN, INH] + SAFETY, [INH], BOTH, traces=False)
for keep, bad in ((0, [S[1], S[2], S[4]]), (1, [])):
    expect(f"3 restart, {'state kept' if keep else 'RaftNode::new'}, lockstep",
           params(**T, proposals=2, restarts=1, isolations=1, outage=6, keep=keep), SAFETY, bad)
expect("5 identical timeouts, no faults / shipped", params(timed=1, t1=5, t2=5, t3=5, heartbeat=2), [LEAD], [LEAD])
if "--quick" not in sys.argv:
    expect("all faults except crashes, lockstep / both fixes",
           params(**T, proposals=2, compactions=1, drops=2, isolations=1, outage=12), [LEAD, REPL, OWN] + SAFETY, fixes=BOTH)
    expect("3 restart, state kept, async", params(elections=2, restarts=1, keep=1), SAFETY)
    expect("crash-free safety, async, 1 election, duplicate + drop + compaction / shipped",
           params(elections=1, proposals=1, compactions=1, dups=1, drops=1), SAFETY)
    expect("crash-free safety, async, 2 elections, 1 proposal / shipped", params(elections=2, proposals=1), SAFETY)
if "--largest" in sys.argv:
    expect("crash-free safety, async, 3 elections, no writes / shipped", params(elections=3), SAFETY)
print("\nSUMMARY (every verdict agreed between stateright-tl and stateright)")
for t, v in summary: print(f"  {t:82} {'; '.join(v)}")
