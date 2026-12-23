"""Run the crate's own test plus the regressions, on shipped and patched source."""
import subprocess, sys, tempfile, re
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import raftmc
def go(fixes):
    text = raftmc.source(fixes).split("\n// ======")[0] + (Path(__file__).parent/"tests.rt").read_text()
    with tempfile.TemporaryDirectory() as d:
        f = Path(d)/"raft_tests.rt"; f.write_text(text)
        r = subprocess.run(["rattlec","test",str(f),"--release","--out-dir",d+"/out"],capture_output=True,text=True)
    print(f"\n--- fixes={fixes}")
    for l in (r.stdout+r.stderr).splitlines():
        if re.match(r"test |error|  *(left|right):|assertion|no leader|node 2|leader and|committed|index 1|\d+/200|skew", l): print(l)
go([]); go(["timer","snapshot"])
