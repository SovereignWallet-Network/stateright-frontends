"""Deterministic negative tests of protocol decoding, evidence and re-expansion."""

import json
import os
import random
import struct
import subprocess
import tempfile
from copy import deepcopy
from pathlib import Path

from oracle import Blocks, case, build, require
from inspect_trace import html, validate


def malformed():
    req, rows, _ = build(case(1))
    req["queries"] = req["queries"][:1]
    data = json.dumps(req).encode()
    for i in range(100):
        j = random.Random(i).randrange(1, len(data) - 2)
        yield data[:j] + (b"\xff" if i % 2 else b"")
    for key, value in (
        ("mode", "bad"),
        ("version", "v3"),
        ("initial", [2]),
        ("queries", []),
        ("nodes", []),
        ("limits", {"ignored": 0}),
        ("limits", {"depth": -1}),
    ):
        yield json.dumps({**req, key: value}).encode()
    for i in range(25):
        bad = deepcopy(req)
        bad["queries"][0]["root"] = i + len(req["nodes"])
        yield json.dumps(bad).encode()
        bad = deepcopy(req)
        bad["queries"][0].update(
            kind="ltl", fair=[dict(id=i + len(req["nodes"]), strong=False)]
        )
        yield json.dumps(bad).encode()
        bad = deepcopy(req)
        bad["nodes"][0]["op"] = "op" + str(i)
        yield json.dumps(bad).encode()
        yield data + b"\n" + json.dumps(
            dict(actions=[], truth=[i + len(req["nodes"])])
        ).encode()


def malformed_blocks():
    """Damaged stateright/2 blocks after a valid request."""
    req, rows, _ = build(case(1))
    req = json.dumps(dict(req, version="stateright/2", queries=req["queries"][:1]))

    def block(text, *words, count=1, size=None):
        text = text if isinstance(text, bytes) else json.dumps(text).encode()
        size = len(words) if size is None else size
        head = struct.pack("<3I", count, len(text), size)
        return head + text + struct.pack(f"<{len(words)}I", *words)

    kinds = dict(states=[[]], actions=[dict(name="edge", truth=[])])
    good = Blocks(rows).encode(0, 1)
    cases = [good[:i] for i in range(len(good))]
    cases += [
        block(kinds, 0, 0, count=0),
        block(kinds, 0, 0, 0, 0, count=2),  # More rows than requested.
        block(kinds),
        block(kinds, 0),
        block(kinds, 0, 1),
        block(kinds, 0, 1, 0),
        block(kinds, 0, 2**32 - 1, 0, 0),
        block(kinds, 0, 0, 0),
        block(kinds, 1, 0),
        block(kinds, 0, 1, 1, 0),
        block(kinds, 0, 1, 0, 99),
        block(b"", 0, 0),
        block(b"{", 0, 0),
        block(b"\xff", 0, 0),
        block(dict(states=[[]]), 0, 0),
        block(dict(kinds, extra=0), 0, 0),
        block(dict(kinds, states=[[2]]), 0, 0),
        block(dict(kinds, states=[[99]]), 0, 0),
        block(dict(kinds, actions=[dict(name="", truth=[])]), 0, 0),
        block(dict(kinds, actions=[dict(name="edge", truth=[0])]), 0, 0),
        struct.pack("<3I", 1, 2**32 - 1, 2**32 - 1) + b"{}",
    ]
    for data in cases:
        yield req.encode() + b"\n" + data


def reject(fn, fragment):
    try:
        fn()
    except ValueError as e:
        require(fragment in str(e), str(e))
        return
    raise RuntimeError("accepted " + fragment)


def mutations(folder):
    path = folder / "loss.json"
    cmd = ["python3", "python/lab.py", "delivery", "both", "0"]

    def run(args=cmd, **options):
        return subprocess.run(
            args, env=dict(os.environ, **options), capture_output=True, timeout=10
        )

    run(SR_RECORD=str(path)).check_returncode()
    require(run(SR_RECORD=str(path)).returncode > 0, "clobbered evidence")
    run(SR_REPLAY=str(path)).check_returncode()
    require(run(cmd[:-1] + ["1"], SR_REPLAY=str(path)).returncode > 0, "stale model")
    # A limited search reads a few extra rows, depending on the block size.
    limited = folder / "limited.json"
    cmd_limited = ["python3", "python/channel.py", "both", "Terminal", "4", "6"]
    run(cmd_limited, SR_RECORD=str(limited)).check_returncode()
    for size in "1", "2", "4096":
        run(cmd_limited, SR_REPLAY=str(limited), SR_BATCH=size).check_returncode()
    d = json.loads(path.read_text())
    validate(d)
    for key in ("upstream", "tl"):
        for field, value, failure in [
            ("slot", 20, "slot"),
            ("to", 1, "hop mismatch"),
            ("action", "other", "hop mismatch"),
        ]:
            broken = deepcopy(d)
            broken[key]["results"][2]["trace"]["cycle"][0][field] = value
            reject(lambda: validate(broken), failure)
        for flag in [True, False]:
            broken = deepcopy(d)
            q = broken["request"]["queries"]
            q[2]["fair"] = q[3 + int(flag)]["fair"]
            reject(lambda: validate(broken), "unfair cycle")
        broken = deepcopy(d)
        broken[key]["complete"]["depth"] = 0
        reject(lambda: validate(broken), "graph mismatch")
        broken = deepcopy(d)
        broken[key]["results"][2]["trace"]["cycle"] = []
        reject(lambda: validate(broken), "missing loop")
    d["rows"][0]["actions"][0]["name"] = "</script><em>label</em>"
    require("</script><em>" not in html(d), "embedded markup")
    # A transition function changing on the second visit must be detected.
    changing = dict(
        mode="Terminal",
        initial=[0],
        limits={},
        nodes=[dict(name="ok", op="state", left=0, right=0)],
        queries=[dict(kind="invariant", root=0, fair=[])],
    )
    answers = [[dict(truth=[0], actions=[])], [dict(truth=[], actions=[])]]
    for version in ("stateright/1", "stateright/2"):
        data = json.dumps(dict(changing, version=version)).encode() + b"\n"
        blocks = Blocks(answers[0])
        for blocks.rows in answers:
            if version == "stateright/2":
                data += blocks.encode(0, 1)
            else:
                data += json.dumps(blocks.rows[0]).encode() + b"\n"
        p = subprocess.run(
            ["stateright-both"], input=data, capture_output=True, timeout=5
        )
        require(p.returncode > 0 and b"changed on re-expansion" in p.stderr, p)


if __name__ == "__main__":
    n = 0
    for exe in ("stateright-engine", "stateright-upstream"):
        for packet in [*(p + b"\n" for p in malformed()), *malformed_blocks()]:
            p = subprocess.run([exe], input=packet, capture_output=True, timeout=5)
            require(
                p.returncode == 1
                and p.stderr
                and b"panicked" not in p.stderr
                and b'"results"' not in p.stdout,
                (exe, packet, p),
            )
            n += 1
    with tempfile.TemporaryDirectory() as d:
        mutations(Path(d))
    print(
        n,
        "malformed requests rejected. Trace, fairness, stale replay and nondeterminism checks passed.",
    )
