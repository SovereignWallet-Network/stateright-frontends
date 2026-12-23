# Rattle frontend (experimental)

Write explicit transitions in Rattle and reuse the Python frontend for
predicates, exploration, fairness and replay. Both Stateright and Stateright-TL
can drive the worker. The default compiler is the official `build --unproved`
command. It needs no rattlec installation. The optional [rattlec](https://github.com/ANRGUSC/rattlec) path adds runtime
checks for supported contracts. This setup runs trusted native code on x86-64
Linux. Upstream provides no memory safety guarantee in this
mode. Neither compiler option here produces a proof.

## Quick start

Use Python 3.11+, Rust 1.90+ and a prepared [official compiler](https://github.com/anthropics/rattle/tree/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle).
From the frontend repository root, set the workspace to the directory
containing `build/rattle`. Use a path without commas.

```sh
export RATTLE_WORKSPACE=/absolute/path/to/rattle/rattle
(cd "$RATTLE_WORKSPACE" && bazel build --output_groups=code //library/{core,os,access,heap,global,alloc,std})
make engines
export PATH="$PWD/engine/target/release:$PWD/engine-upstream/target/release:$PATH"
export PYTHONPATH="$PWD/python"
python3 rattle/channel.py stateright-tl Terminal 4 0
python3 rattle/channel.py stateright Tlc 4 8
python3 rattle/check.py
python3 rattle/mailbox.py
```

For a guarded preview with a separately installed `rattlec` executable, set
`RATTLE_COMPILER=guarded` before running these Python commands. This invokes
`rattlec build --strict` without the upstream workspace. A compiler or worker
failure aborts the run. There is no fallback. The dedicated
[workflow](../.github/workflows/rattle.yml) runs the same tests with both compilers.
To reproduce the guarded half, keep the checker PATH and Python settings above
and run in an activated virtual environment.

```sh
python3 -m pip install git+https://github.com/ANRGUSC/rattlec.git@94e1d9476ae4896a72cad2aee9425feb05a25826
export RATTLE_COMPILER=guarded
python3 rattle/check.py
python3 rattle/mailbox.py
```

With both compilers prepared, run `python3 rattle/compare_guards.py`.
It tightens the mailbox precondition so the very first send violates it.
The unproved executable emits a successor. The guarded executable must stop
with a precondition diagnostic. This distinction matters during exploration
because accepting an invalid successor can change the graph and its verdicts.

## What the checks mean

* [Channel](channel.rt) implements the standard retry protocol. Four packets
  give nine states and thirteen completed edges in Terminal mode. Loss and
  retry can alternate forever under weak fairness. Strong fairness for delivery
  forces progress there. The [matrix](check.py) uses the shared validator for
  13 properties × two engines × two completion modes × three bounds and sizes.
  Unsupported upstream properties and cutoff cases must be inconclusive. There
  are 156 verdict checks per compiler, 312 across both compiler paths.
* [Mailbox](mailbox.rt) sends three numbered messages through two slots.
  Taking the newest message first can deliver 2 before 1 after two sends.
  The [harness](mailbox.py) checks both implementations, replays each
  counterexample and requires witnesses for filling and draining the queue.
  The FIFO variant must satisfy ordering in this finite model.

## Choose a checker

The Python driver uses `stateright-tl` by default. Choose `stateright` for the original engine, or use `backend="both"` on `model.check` for a comparison with both installed. See the [backend support table](../README.md#what-each-backend-can-establish) for temporal properties and limitations.

The two compiler choices are independent of the chosen checker. `unproved` is the default and requires the prepared upstream workspace. `guarded` requires a separately installed rattlec and enables its strict subset and runtime checks. A guard violation is a worker error that stops the check. It is different from a checker verdict of `Violated`, which has a replayable trace over the modeled transitions. The separate official proof build remains available outside the frontend.

## Bring a model

Use `with machine(path, *integer_parameters) as model:` from [model.py](model.py)
and call [Python checks](../python/README.md) inside the block. The executable
takes `start PARAMS...` for initial states or `step PARAMS... WORDS...` for
a single state. Return a decimal row count followed by that many lines on
stdout. Each line is one action token and a nonempty tuple of signed 64-bit
decimal integers, separated by spaces. Initial rows use `@` instead of an
action. A terminal state emits just `0`. At least one initial state is required.

The worker is compiled once. Each expansion and replay launches a fresh
process with a five-second default timeout. This favors repeatability on
small examples and can be slow on large graphs. Keep every persistent value
in the state tuple and use deterministic action ordering. This interface
does not extract interleavings from arbitrary Rattle code.

## Case studies

* [rattle-raft](case-studies/rattle-raft/README.md) checks a third-party Raft library and
  replays two liveness failures and a log fork after a restart. Results are bounded.
* [rattle-http1](case-studies/rattle-http1/README.md) checks a proved HTTP/1.1 engine and
  replays a lost server answer when the caller closes the socket too early.
