"""Check explicit Rattle state machines through the installed Python frontend.

The executable receives one command per process. It owns all transitions.
A fresh process for every expansion also makes replay independent of prior calls.
"""
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import subprocess

import stateright


def compile_model(source, output, compiler):
    source = Path(source).resolve(strict=True)
    if compiler == "guarded":
        subprocess.run(["rattlec", "build", str(source), "--strict", "-o", str(output),
                        "--out-dir", str(output.parent / "preview")],
                       check=True, stdout=subprocess.DEVNULL)
        return
    if compiler != "unproved":
        raise ValueError("choose unproved or guarded")
    workspace = os.getenv("RATTLE_WORKSPACE")
    if not workspace:
        raise RuntimeError("set RATTLE_WORKSPACE to the upstream rattle directory")
    if "," in str(source):
        raise ValueError("commas in crate paths are unsupported")
    # Follow anthropics/rattle's standalone bank example.
    crates = "core,os,access,heap,global,alloc,std"
    bindings = [f"{name}=bazel-bin/library/{name}/{name}.rti"
                for name in crates.split(",")]
    subprocess.run(["build/rattle", "build", "--unproved",
                    "--crate-name", "machine", "--output", str(output),
                    "--library-crates", crates, *bindings, f"machine={source},core,std"],
                   cwd=workspace, check=True, stdout=subprocess.DEVNULL)


def decode(output, initial):
    """Require a counted batch so an empty or truncated response fails closed."""
    lines = output.splitlines()
    if not lines or not lines[0].isascii() or not lines[0].isdigit():
        raise ValueError("missing row count")
    if int(lines[0]) != len(lines) - 1 or (initial and len(lines) < 2):
        raise ValueError("invalid row count")
    rows = []
    for line in lines[1:]:
        action, *words = line.split()
        if (action == "@") != initial or not words:
            raise ValueError("expected @ for initial rows and action names for steps")
        state = tuple(int(word) for word in words)
        if any(not -(2**63) <= v < 2**63 for v in state):
            raise ValueError("state word out of range")
        rows.append(state if initial else (action, state))
    return rows


@contextmanager
def machine(source, *parameters, compiler="unproved", timeout=5):
    """Yield a Python model keyed by full integer tuples, valid inside this block."""
    with TemporaryDirectory(prefix="sr-model-") as directory:
        binary = Path(directory).resolve() / "machine"
        compile_model(source, binary, compiler)

        def request(command, words=()):
            response = subprocess.run(
                [str(binary), command, *map(str, parameters), *map(str, words)],
                check=True, cwd=directory, stdin=subprocess.DEVNULL,
                capture_output=True, text=True, timeout=timeout,
            )
            return decode(response.stdout, command == "start")

        yield stateright.Model(request("start"), lambda state: request("step", state))
