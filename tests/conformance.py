"""Run installed-language harnesses against both real checkers and a faulty peer."""

import itertools
import json
import os
import subprocess
import tempfile
from pathlib import Path

BACKENDS = ("stateright", "stateright-tl")
PROGRAMS = {
    "go": ["bin/channel"],
    "c": ["c/channel"],
    "cpp": ["cpp/channel"],
    "java": [
        "java",
        "-cp",
        "bin" + os.pathsep + os.environ.get("GSON", "bin/gson.jar"),
        "Channel",
    ],
    "python": ["python3", "python/channel.py"],
    "javascript": ["node", "javascript/channel.js"],
    "csharp": ["dotnet", "bin/csharp/bin/Channel/release/Channel.dll"],
    "swift": ["bin/swift/release/Channel"],
    "kotlin": [
        "java",
        "-cp",
        os.pathsep.join(
            ["bin/kotlin.jar", "bin", os.environ.get("GSON", "bin/gson.jar")]
        ),
        "ChannelKt",
    ],
}
NAMES = "safe backoff lossless live weak strong response stable recurs first until operators recover".split()


def validate(stdout, backend, mode, n, limit):
    header, *lines = stdout.splitlines()
    limited = 0 < limit < 2 * n + 1
    stats = (
        [0, 0, 0]
        if limited
        else [2 * n + 1, (5 * n if mode == "Tlc" else 3 * n) + 1, n]
    )
    assert header.split() == [backend, *map(str, stats)], header
    expected = [
        "Verified",
        "Witness",
        "Violated",
        "Violated",
        "Violated",
        "Verified" if mode == "Terminal" else "Violated",
        "Violated",
        "Violated",
        "Violated",
    ]
    expected += (
        ["Inconclusive"] * 3 + ["Verified"]
        if backend == "stateright"
        else ["Violated", "Violated", "Verified", "Verified"]
    )
    if limited:
        expected = ["Inconclusive"] * len(NAMES)
    assert len(lines) == len(NAMES), lines
    for name, v, line in zip(NAMES, expected, lines):
        fields = line.split(maxsplit=2)
        assert fields[:2] == [name, v], (line, name, v)
        if v == "Inconclusive":
            assert fields[2].startswith("States" if limited else "Unsupported"), line
        else:
            assert len(fields) == 2, line
    return tuple(line.split()[1] for line in lines)


def matrix():
    count = paired = 0
    # Limits, traces and verdicts must not depend on the block size.
    sizes = itertools.cycle([None, "1", "2", "3", "7"])
    for mode in ("Terminal", "Tlc"):
        for n, limit in [(1, 0), (4, 9), (4, 8)]:
            for language, cmd in PROGRAMS.items():
                outputs = []
                for backend in BACKENDS:
                    args = [*cmd, backend, mode, str(n), str(limit)]
                    env = dict(os.environ)
                    if size := next(sizes):
                        env["SR_BATCH"] = size
                    p = subprocess.run(
                        args, env=env, capture_output=True, text=True, timeout=45
                    )
                    assert not p.returncode, (args, p.stderr)
                    try:
                        outputs.append(validate(p.stdout, backend, mode, n, limit))
                    except Exception as e:
                        raise AssertionError((args, p.stdout)) from e
                    count += len(NAMES)
                if limit == 0 or limit >= 2 * n + 1:
                    assert outputs[0][:9] == outputs[1][:9]
                    paired += 9
    print(
        f"{count} verdict checks across {len(PROGRAMS)} frontends, {paired} shared pairs"
    )


def bad_peer():
    # Exercise process and protocol failures independently of the real Rust engines.
    count = 0
    with tempfile.TemporaryDirectory() as d:
        exe = Path(d) / "stateright-engine"
        exe.write_text("""#!/usr/bin/env python3
import json, os, sys
q=json.loads(input())
mode=os.environ["FAULT"]
if mode=='exit': sys.exit(3)
msg=dict(version="stateright/2",backend="stateright-tl",
         complete=dict(states=1,edges=1,depth=0),
         results=[dict(verdict="Inconclusive",reason="stub") for x in q["queries"]])
if mode=="version":msg["version"]="unknown"
if mode=="backend":msg["backend"]="stateright"
if mode=="expand":msg.update(expand=999,count=1)
if mode=="empty":msg.update(expand=0,count=0)
if mode=="stats":msg["complete"]["states"]=77
if mode=="count":msg["results"].pop()
if mode=="verdict":msg["results"][0]={"verdict":"Violated"}
if mode=="trace":msg["results"][0]=dict(verdict="Violated",trace=dict(start=0,prefix=[dict(slot=-1,action="",to=0)],cycle=[]))
print(json.dumps(msg),flush=True)
if mode=="late-exit":sys.exit(5)
""")
        exe.chmod(0o755)
        for name, cmd in PROGRAMS.items():
            for fault in [
                "exit",
                "version",
                "backend",
                "expand",
                "empty",
                "stats",
                "count",
                "verdict",
                "trace",
                "late-exit",
            ]:
                env = dict(
                    os.environ, PATH=d + os.pathsep + os.environ["PATH"], FAULT=fault
                )
                p = subprocess.run(cmd, env=env, capture_output=True, timeout=10)
                assert p.returncode > 0, (name, fault, p)
                count += 1
    print(f"{count} invalid engine responses rejected")


def malformed_requests():
    for exe in ["stateright-engine", "stateright-upstream"]:
        q = dict(
            version="stateright/1",
            initial=[0],
            mode="Terminal",
            limits={},
            nodes=[dict(op="not", name="", left=99, right=0)],
            queries=[dict(root=0, kind="ltl", fair=[])],
        )
        p = subprocess.run(
            [exe], input=json.dumps(q) + "\n", capture_output=True, text=True, timeout=5
        )
        assert p.returncode > 0 and "bad operator" in p.stderr and not p.stdout, p
        q["nodes"] = [dict(op="state", name="ok", left=0, right=0)]
        p = subprocess.run(
            [exe],
            input=json.dumps(q)
            + "\n"
            + json.dumps({"truth": [], "actions": [{"name": "", "to": 0, "truth": []}]})
            + "\n",
            capture_output=True,
            text=True,
            timeout=5,
        )
        assert p.returncode > 0 and "empty action" in p.stderr, p
        for row in [
            dict(truth=[1], actions=[]),
            dict(truth=[], actions=[dict(name="real", to=0, truth=[0])]),
        ]:
            p = subprocess.run(
                [exe],
                input=json.dumps(q) + "\n" + json.dumps(row) + "\n",
                capture_output=True,
                text=True,
                timeout=5,
            )
            assert p.returncode > 0 and "invalid proposition" in p.stderr, p
        with subprocess.Popen(
            [exe],
            env=dict(os.environ, SR_TIMEOUT_MS="100"),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        ) as proc:
            assert proc.wait(timeout=5) == 124
            assert b"deadline" in proc.stderr.read()


if __name__ == "__main__":
    matrix()
    bad_peer()
    malformed_requests()
