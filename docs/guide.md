# From protocol code to a finite model

A harness makes the operating assumptions executable. Start with one request, a small set of peers and an explicit failure budget. The checker explores every reachable choice you expose. If the scheduler always delivers the first packet, it cannot find a failure that depends on delivering the second packet first.

## Choose what counts as a state

Use immutable snapshots. Include the state of the network, every outstanding timer, durable and volatile storage, protocol versions and the remaining failure budget. Include a history variable when the property refers to something that happened in the past. For instance, a single bit recording whether a write was acknowledged makes a later loss detectable.

Two equal keys must imply identical predicate values and equivalent labeled successors, including step predicates. A digest alone can collide. Reusing a mutable buffer can change a state after the checker has already visited it. Prefer full values until the model is stable.

**Check an abstraction.** Run a small case with the full snapshot first. Compare its verdicts and reachable observations with the projected model. Re-expand the same states in a different order. In comparison mode, changes to a previously requested row are errors. A collision that hides a second snapshot before expansion can still pass this test.

## Turn uncertainty into choices

| Failure | Add to the state | Enable these alternatives |
|---|---|---|
| Loss and duplication | Ordered or unordered packet collection, send identities | Deliver, remove, delay or copy one selected packet within the budget |
| Crash during a write | Durable log, volatile cache, crash counter | Persist, crash before persistence, crash after persistence, restore |
| Partition | Connectivity matrix, remaining repairs | Isolate one link, drop messages while isolated, heal |
| Timer races | Set of pending timers, generation of each request | Expire each enabled timer separately, cancel or receive first |
| Upgrade | Binary version and persisted schema per replica | Stop, migrate, start, serve a request between phases |

Use deterministic code inside each branch. Enumerate every possible random draw or timer ordering you choose to model. Keep action order stable to replay parallel edges. Return an error if a worker fails or an internal limit is hit. Returning zero actions declares a dead end.

## Ask questions that can fail

Start with a witness for a meaningful event, such as making a mixed-version write. Then check safety and progress separately. A response formula can pass vacuously when the request is never submitted. An existential witness for submission catches that modeling error.

| Intent | Formula | Read it as |
|---|---|---|
| Safety | G safe | Every state is safe |
| Eventuality | F done | Every run eventually visits done |
| Response | G (request → F reply) | Every request has a reply now or later |
| Recurrence | G F healthy | Healthy states occur infinitely often |
| Stabilization | F G healthy | Eventually health persists forever |
| Next step | G (restart → X ready) | The state after each restart is ready |
| Strong until | pending U done | Pending holds until done, and done occurs |
| Weak until | pending W done | Pending may hold forever without done |
| Release | reset R safe | Safe holds through the first reset, or forever if there is none |
| Recovery | AG EF done | From every reachable state some route to done remains |

A step predicate observes the source, action and target. Synthetic stutters satisfy no step predicates. In Terminal mode only dead ends get synthetic stutters. Tlc mode permits one everywhere. Tlc mode specifies completion of the graph. It does not invoke the external TLA+ checker.

## Read a fairness counterexample

Suppose a sender can drop a packet, enter backoff, and then retry. Delivery is enabled at the sender and disabled in backoff. An execution alternating loss and retry forever satisfies weak fairness on delivery. Strong fairness excludes that execution because delivery is enabled infinitely often. Adding an implicit stutter at backoff permits a different infinite execution with delivery permanently disabled.

Each fairness class describes a set of real outgoing transitions. Weak fairness requires an action from the class if it remains enabled continuously. Strong fairness requires one if it is enabled infinitely often. One shared class for every node permits one busy node to hide another node's starvation. Use one assumption per independently scheduled resource when the system actually provides that guarantee.

## Integrate existing implementations

Choose a callback boundary where state can be copied faithfully. Invoke the production transition function on a fresh copy, then freeze both the updated state and emitted messages. If opaque internal state cannot be copied, recreate the worker from a boot image and replay its deterministic input history. The [Raft example](raft.html) does this for two etcd versions. The [CRC lesson](python-framing.html) demonstrates the smaller boundary of a pure library function.

For [Rattle models](rattle.html), write the finite transition function in Rattle and use the Python adapter to define propositions, queries and fairness. Encode all persistent state as integer tuples and enumerate each enabled action explicitly. The official unproved compiler or the optional guarded rattlec compiler builds the worker. This adapter checks the supplied transition model and does not infer schedules from arbitrary concurrent code.

Test the harness itself. Deliberately remove a guard and require the corresponding property to fail. Replay the path with the unmodified implementation. Compare the sequence of observations with an integration test before treating a model failure as an implementation defect.
