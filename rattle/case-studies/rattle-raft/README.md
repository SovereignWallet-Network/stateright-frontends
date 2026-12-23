# Case study: rattle-raft

**Target:** [PraxisGrove/rattle-raft](https://github.com/PraxisGrove/rattle-raft) at `e9d3f17a24355cee772c0168453068aeffed73f4`, a third-party Raft library in Rattle (685 lines without tests, Apache-2.0). Its source is fetched, not copied here.
**Checker:** the [Rattle frontend](../../README.md) in this repository, with Stateright and Stateright-TL. They agreed on every verdict.
**Compiler:** [ANRGUSC/rattlec](https://github.com/ANRGUSC/rattlec) at `62f67bf`, the front end's `guarded` option.

## Findings

Line numbers refer to `src/lib.rt`. All need 3 nodes. Timeouts are 5/8/11 ticks, as in the crate's own test, unless stated.

### 1. The cluster can stay leaderless after a partition heals (liveness)
`become_follower` (line 583) resets the election timer on any message with a higher term, including a vote request the node then refuses.
A node with the shortest timeout and a stale log can never win, but each attempt resets everyone who could.

- Trigger: isolate node 1, commit or append one entry elsewhere, reconnect. Every node is up and no message is lost.
- In lockstep it lasts forever. A plain test saw no leader for 100,000 ticks while the term rose past 20,000.
- With each node randomly missing 10% of ticks it escapes eventually: 158 of 200 runs had no leader for over 100 ticks, worst 2,964.
- Candidate fix: delete line 583. Granting a vote and hearing from a current leader already reset the timer.

### 2. A follower can be stuck on snapshots forever (liveness)
If the leader sends a snapshot the follower has already committed past, the follower replies with its own older snapshot index (line 502).
The leader ignores that (line 513) and sends the same snapshot at every heartbeat. Those heartbeats also stop the follower from calling an election.

- Trigger: two consecutive acks from one follower are lost, then the leader compacts. One lost ack is not enough.
- If the third node then dies, there is a leader and a live majority, but nothing new can commit.
- Candidate fix: acknowledge the offered index, and accept `>=` instead of `>` at lines 439 and 513.

### 3. Restarting a node can commit two values at one index (safety, API gap)
The term, vote and log are commented "Persistent Raft state", but there is no way to export or restore them. `RaftNode::new` is the only constructor.

- Trigger: a leader commits an entry with one follower, restarts through `new`, then helps elect the node that missed the entry.
- With the persistent fields kept across the restart, all safety properties hold in the same model.
- Needs an API change (persist output plus a restore constructor), so no patch is included.

### 4. A new leader does not finish inherited entries until someone writes (liveness, by design in basic Raft)
An entry the old leader committed can stay unapplied under the new one indefinitely. Raft's usual remedy is a no-op entry at the start of each term. The crate neither adds one nor documents the need.

### 5. Timeouts are fixed for the life of a node (configuration hazard)
With identical timeouts and lockstep ticks, no leader is ever elected, even without faults. Raft randomises timeouts, but the crate does not and offers no setter.

## What held
With no restarts, no safety violation was found: one leader per term, log matching, same value at each index, no gaps, leader completeness.
The largest passing asynchronous graph had 378,311 states (three elections, no writes; `run_all.py --largest`).
With both candidate fixes, partition, loss and compaction combined also pass (181,350 states).

## About the proofs
There are no Raft proofs to complement here. The library builds with `proved = False`. `formal/src/Lib.antt` proves facts about `max` and subtraction, and `specs/Lib.antt` is about IPv6 prefix lengths.

## Limits
- "Verified" covers only these bounds: 3 nodes, at most 2 writes, 1 compaction and a few faults. It is not a proof for Raft in general.
- The code ran through `rattlec`, which lowers Rattle to Rust. It was not built with Anthropic's compiler, whose bootstrap needs 32 GB.
- One line was removed for `rattlec`: `#![targets("x86_64-linux")]`. The rest of the implementation is unchanged and hash-checked.
- The harness is a child module so it can save and restore private fields. Two models: asynchronous (any delivery order, no clocks) and lockstep (real timers, instant network).
- Terms are shifted down when that cannot change behaviour, so terms inside a repeating cycle look constant. The real ones keep rising.

## Run it
From the repository root, with Python 3.11+ and Rust 1.90+, in an activated virtual environment:

```sh
make engines
python3 -m pip install git+https://github.com/ANRGUSC/rattlec.git@62f67bf402c0b71d0a179f10e79082ab59daa78b
export PATH="$PWD/engine/target/release:$PWD/engine-upstream/target/release:$PATH"
export RATTLE_COMPILER=guarded
cd rattle/case-studies/rattle-raft
git clone https://github.com/PraxisGrove/rattle-raft build/rattle-raft
git -C build/rattle-raft checkout e9d3f17a24355cee772c0168453068aeffed73f4
python3 run_all.py --quick    # lockstep checks, asserts each expected verdict, under a minute
python3 run_all.py            # adds large graphs, about 8 minutes on 2 cores
python3 regress/run.py        # public-API tests on shipped and patched code
```

| File | Contents |
|---|---|
| `traces.txt` | Output of `run_all.py`, including every step of each counterexample |
| `regress/tests.rt` | Six tests using only the public API. All fail as shipped, two still fail when patched (findings 3 and 4) |
| `candidate-fixes.patch` | Fixes for findings 1 and 2, against the commit above |
| `harness.rt`, `raftmc.py`, `run_all.py` | Harness, properties, expected verdicts |
