# Diagnose a surprising result

| Symptom | What to inspect |
|---|---|
| Executable missing | Run `command -v stateright-engine stateright-upstream stateright-both` in the same shell. On Windows use `where.exe` for each file. Restart the IDE after changing PATH. |
| Comparison returns Inconclusive | Read both reasons. A TL-only formula cannot get agreement. Run the supporting backend explicitly. |
| States, Edges or Depth exceeded | Lower the protocol size first. Check for an unbounded sequence number or a queue in which duplicates accumulate. Then raise the corresponding limit deliberately. |
| Product limit reached | The base graph may be complete. Split the temporal formula into independently meaningful queries and examine product node and edge limits. |
| Unexpected dead end | Inspect the final state's enabled actions. A swallowed callback exception or omitted restart can accidentally terminate the protocol. |
| No witness for the workload | Check initialization, guards and identity keys. A universal response property may be vacuous. |
| Step or action changed during replay | Replace wall-clock time and random draws with explicit choices. Sort outgoing messages deterministically and copy mutable state. |
| Exhaustion or timeout | Set a positive `SR_TIMEOUT_MS` for each native engine. Exit 124 means its deadline expired. Add independent deadlines around blocking host callbacks and workers. |
| High memory in comparison mode | Both reports and the replay table are retained. Establish small-case agreement first, then run the desired engine alone at scale. |
| Native link errors | Install json-c development files and zlib for the labs. Use the same target architecture and C runtime for the library and program. On macOS pass flags from `pkg-config --cflags --libs json-c`. |
| Node cannot import crc32 | Run the protocol lab on Node 22.2 or later. The base ESM package and channel support Node 18+. |
| `next returned a promise, use replayAsync` | The model has asynchronous transitions. Await `replayAsync` in place of `replay`. |
| React warns about overlapping `act()` calls | Compute successors one at a time and run checks one after another. See the [React example](react.html). |
| Rattle compiler or workspace missing | For the default unproved mode, set `RATTLE_WORKSPACE` and prepare the pinned interfaces. For `RATTLE_COMPILER=guarded`, install rattlec and verify it is on PATH. See the [Rattle guide](rattle.html). |
| Rattle worker exits or reports a failed contract | Treat this as a model/worker error. Inspect stderr, confirm the state tuple and explicit successor rows, and use the guard comparison to understand the compiler-mode difference. |
| Java cannot locate Gson | Install with Maven and include the Gson jar on the command line. Windows uses a semicolon between classpath entries. |

When reporting a discrepancy include the smallest reproducer, the selected mode and backend, exact property, fairness classes, limits and expected verdict. Include a recording only if the labels and graph are suitable for sharing.
