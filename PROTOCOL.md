# Writing a client in another language

Both Rust executables accept `stateright/1` and `stateright/2`. They differ only in how successor rows travel. In `stateright/1` the engine asks for one state at a time and gets a JSON row, which is the easiest way to start. In [`stateright/2`](#blocks-of-rows) it asks for up to 4,096 states at a time and gets one binary block. The C# and Swift libraries use `stateright/1`. All others in this repository use `stateright/2`, which is [much faster](benchmarks/README.md#blocks-against-single-rows).

The next two sections describe `stateright/1`. Start one process for one model and one batch of queries. Use one UTF-8 JSON object per line on stdin and stdout. Flush each request and reply. Keep diagnostics on stderr.

The client owns the state representation, equality, transition generator and predicates. It assigns dense nonnegative state IDs in first-seen order, starting with all initial states. Callbacks must reproduce the same rows when the engine asks for them again during trace replay. The client must abort on a failed transition calculation. An empty action list is a legitimate dead end.

## A runnable Python example

Build with `make upstream` or `make engine`. Save the following as `retry.py`, then run `python3 retry.py engine-upstream/target/release/stateright-upstream` or `python3 retry.py engine/target/release/stateright-engine` from the checkout root. This example uses Python booleans as states and compares delivery with and without weak fairness.

```python
import json
import subprocess
import sys

def node(op, name=""):
    return dict(op=op, name=name, left=0, right=0)

def query(fair):
    return dict(kind="ltl", root=1, fair=[dict(id=2, strong=False)] if fair else [])

def successors(done):
    if not done:
        yield "lose", False
        yield "deliver", True

states = [False]
ids = {False: 0}

def intern(state):
    if state not in ids:
        ids[state] = len(states)
        states.append(state)
    return ids[state]

with subprocess.Popen([sys.argv[1]], text=True, stdin=subprocess.PIPE,
                      stdout=subprocess.PIPE) as engine:
    def send(obj):
        print(json.dumps(obj), file=engine.stdin, flush=True)

    send(dict(version="stateright/1", mode="Terminal", initial=[0], limits={},
              nodes=[node("state", "done"), node("eventually"), node("step", "delivery")],
              queries=[query(False), query(True)]))
    while True:
        msg = json.loads(engine.stdout.readline())
        if "expand" not in msg:
            break
        done = states[msg["expand"]]
        actions = [dict(name=name, to=intern(target), truth=[2] if name == "deliver" else [])
                   for name, target in successors(done)]
        send(dict(truth=[0] if done else [], actions=actions))
    engine.stdin.close()
    if engine.wait() != 0:
        raise RuntimeError("checker failed")
    assert [x["verdict"] for x in msg["results"]] == ["Violated", "Verified"]
    assert msg["results"][0]["trace"]["cycle"][0]["action"] == "lose"
    print(msg["backend"], msg["results"])
```

## Wire contract

- The first object includes `version`, `mode` (`Terminal` or `Tlc`), `initial`, `limits`, `nodes` and `queries`. Omit unrestricted limits from the object. Limit keys are `states`, `edges`, `depth`, `product_nodes` and `product_edges`. The last two apply to the TL checker.
- Nodes are in postorder. Each contains `op`, `name`, `left` and `right`. Operands are zero-based indices of earlier nodes. Use zero for an unused operand. Unary operators use `left`. Node identity is the array index. The [Go constructors](go/formula.go) define operator spellings.
- Each query supplies `kind` (`invariant`, `reach`, `recover`, `ltl` or `ctlstar`), `root` and `fair`. A fairness entry references a step atom through `id` and chooses strong or weak fairness through `strong`. The [backend table](engine-upstream/README.md) specifies supported expressions.
- An engine request contains `version` and `expand`. Reply with a source `truth` array of true state-atom indices and an ordered `actions` array. Each action has a nonempty `name`, a `to` state ID and a `truth` array of true step-atom indices. Only the engine adds synthetic stutters.
- The final response includes `backend`, `version`, `results` in query order and, when exploration finished, `complete` graph statistics. A trace starts at `start` and contains `prefix` and `cycle` arrays of hops with `slot`, `action` and `to`. A synthetic stutter uses slot −1 and an empty label. Treat an error, abnormal process exit, missing result or `Inconclusive` as a failure to establish the claim.

## Blocks of rows

Set `version` to `stateright/2` in the first object. Everything above stays the same except the engine's requests and the replies to them.

A request contains `version`, `expand` and `count`. Reply with the rows of states `expand`, `expand + 1` and so on, in order. Include at least one row and at most `count`. Stop when no further state is known. Interning successors makes new states known, so one block can span several BFS levels. A block may also end early for any other reason, such as its size. The engine then asks for the next row.

A reply has no newline or other framing. All numbers are unsigned 32-bit little-endian words.

| Part | Content |
|---|---|
| Header | Three words: the number of rows, the size of the definitions in bytes, and the size of the rows in words |
| Definitions | Empty, or a UTF-8 JSON object with the arrays `states` and `actions` |
| Rows | For each state: its state kind, its number of actions, then an action kind and a target state ID per action |

A **kind** stands for values that repeat across a graph. A state kind is a `truth` array of state atoms. An action kind is an object with the `name` of an action and its `truth` array of step atoms. Each array in the definitions continues its own numbering from zero in the order sent. A definition must arrive no later than the block that first uses it. Defining the same kind twice is allowed.

For the example above, this is the complete reply for state 0, where `lose` returns to state 0 and `deliver` reaches the new state 1. No atom holds in state 0, and step atom 2 holds on `deliver`.

```
words        1, 85, 6
definitions  {"states":[[]],"actions":[{"name":"lose","truth":[]},{"name":"deliver","truth":[2]}]}
words        0, 2,  0, 0,  1, 1
```

- **Limits.** The first request has `count` 1, and later ones double it up to 4,096. It never exceeds what a state bound still allows. A search that stops at a limit has therefore read at most about twice the rows it used. Set `SR_BATCH` to a smaller maximum if transitions are expensive.
- **Failed transitions.** A failure in the first row requested is an error. After a later failure, send the complete rows before it. The engine might stop at a limit before that state. Keep the failed row ID and original error for this check. If a request starts at that row, report the error without retrying the callback. If a repeated block encounters it later, return only the preceding rows again. Verdicts then do not depend on the block size.
- **Replay.** The engine requests rows again when it exports a trace. It rejects a row that differs from the first answer in truth values, action names, order or targets.

## Choosing a representation

For Python, immutable tuples or frozen dataclasses with immutable fields make practical state keys. For C, copy or serialize the logical fields of each snapshot explicitly. Heap addresses, padding bytes and process-local handles rarely describe logical identity. A protocol with private mutable state can instead restart from a checkpoint and replay the input history, as in [the Raft worker](go/examples/raft/worker/main.go). Include all relevant queues, timers, fault choices and durable state. Control time and randomness through model inputs.

A reusable client also needs operator validation, process cleanup, resource bounds, typed error handling and trace replay. The small example above only exercises the transport and two queries.

## Implementing a client

The [shared Rust definitions](common/protocol.rs) are authoritative. State and step predicates share a single namespace. Compile each distinct expression object once by identity. Duplicate readable names are valid. Parent indices follow child indices. The direct queries invariant, reach and recover require a state atom and no fairness. The optional CTL* extension requires updated engines. Existing queries retain the same encoding.

| Arity | Operators | Interpretation |
|---|---|---|
| Atom | state, step | Set the corresponding truth index on its source state or on a real action |
| Unary | not, next, always, eventually | ¬, X, G, F |
| Unary | exists, forall | Quantify one path in a ctlstar query |
| Binary | and, or, implies | ∧, ∨, → |
| Binary | until, weak_until, release, leads_to | U, W, R, G(left → F right) |

A `ctlstar` root must be a state formula. Each temporal operator must occur within a path quantifier. State atoms and Boolean connectives can appear inside or outside a quantifier. Step atoms are invalid in its formula. Fairness entries are allowed and restrict every quantifier to paths that satisfy all of them. Engines released up to v0.5.0 reject them. The LTL query rejects path quantifiers. Product limits apply per CTL* quantifier. The upstream engine returns Inconclusive for `ctlstar`. Use `recover` for AG EF on both engines.

A weak class requires infinitely many matching steps if eventually continuously enabled. A strong class requires them if enabled infinitely often. Use a separate step atom per class and attach assumptions only to their intended query. Actions satisfying several classes include all their indices. Keep the order of truth arrays and actions stable when rows are requested again.

### Response checks

1. Verify every version and every expansion ID. A missing action must never be inferred from an exception. Close the channel, stop the child and wait for it on failure. Reserve stdout for protocol objects.
2. Check the final backend ID, successful exit and exact query count. A complete graph supplies `states`, `edges` and `depth`. Additional statistics may be present. Unknown verdicts are errors. A graph limit yields no complete statistics. A TL product limit affects only the relevant temporal query.
3. Require a nonempty reason and no trace for Inconclusive. Require complete graph statistics for other verdicts. Reach queries allow Witness with a trace or Unreachable without one. Other queries allow Violated with a trace or Verified without one. LTL violations have a nonempty cycle. A CTL* violation without fairness entries identifies a failing initial state with an empty prefix and cycle. With them, it may instead carry a fair path with a nonempty cycle that refutes the outer universal quantifier. Other traces have an empty cycle. Rechecking a branching verdict requires the graph.
4. Map state IDs back to concrete snapshots before returning to the caller. Check the initial key, re-expand each state, check slot, label and exact successor, and verify cycle closure. For slot −1, verify the empty label, an unchanged state and either Tlc mode or a real dead end. Replay checks an execution. It does not establish nonexistence of a path or re-prove a temporal property.
5. Implement [the shared tests](tests/README.md) and keep package builds independent. See the [Python frontend](python/stateright/__init__.py) for a small self-contained implementation.

## Comparison and evidence

The optional stateright-both process implements the same interface with backend ID `both`. It runs TL and then upstream. It compares graph counts, rechecks the complete ordered successor rows by default and fails on conflicting decisive verdicts. If either query is unsupported or limited, the combined result is Inconclusive with each answer in its reason. A decisive agreement returns the TL trace when present. Different valid traces can establish the same result.

Evidence always stores plain `stateright/1` objects, whichever version the client used. Recordings therefore stay comparable between versions. If a limit stopped the search, only the rows present in both runs are compared.

Set `SR_RECORD` to a new file path for one comparison. The JSON object has `format` equal to `sr-evidence/1`, the `request`, ordered `rows` indexed by state ID, reports under `tl` and `upstream`, and a `differences` array. Actions and predicate names may include application data. Review the file before sharing it. No language-specific state snapshots are serialized automatically.

Set `SR_REPLAY` to a prior file to compare a new run against its request, graph and verdicts. Trace choice can change between equivalent runs. Use [inspect_trace.py](tools/inspect_trace.py) to check the saved paths themselves. This requires complete graphs and tests trace semantics against the saved valuations. Verified and Unreachable require a new check to establish their claims. Use `SR_CACHE_ROWS=1` only for deterministic models. It serves the second adapter from the first adapter's cached rows and skips the second callback comparison.
