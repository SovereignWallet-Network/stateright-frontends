# Choosing properties and faults for a bounded protocol model

This checklist accompanies [Property Scout issue 2](https://github.com/ANRGUSC/property-scout/issues/2). It applies to manually written harnesses and generated drivers. Record each assumption, the property, a positive witness and a way the property could fail.

## 1. Audit the deployed contract

Pin the target revision and record the public guarantee with its source. List the actual defaults for acknowledgment, durability, isolation, retries, timeout, leases and membership changes. Include client configuration. Run the same schedules first under those defaults, then under each proposed stricter setting. Identify behavior the contract permits. A harness-specific storage policy cannot establish what a production deployment does.

## 2. Observe progress at the moment it matters

Keep invocation, response, send, delivery, volatile update, flush, quorum commitment and application distinct. Name clients, requests, attempts, replicas, versions, terms and indexes. Preserve the request ID across ambiguous retries and change the incarnation on restart. Use a second concurrent identity or a second election. Record point-in-time quorum and reads before healing. A final converged snapshot can hide an invalid earlier result.

## 3. Select a fault campaign

Start with a clean concurrent run. Add faults separately and then combine them within stated bounds. Require a reachability witness for each intended injection and for successful work after recovery. The [fault harness](faults.md) provides reusable environment transitions. The protocol supplies their meaning.

| Choice | Compare |
|---|---|
| Network | Both directions and each one-way cut, heal versus persist, drop, reorder and duplicate |
| Process and time | Pause a holder, expire its lease, elect a replacement, wake the old holder with and without fencing. Include logical clock offsets if used. |
| Storage | Crash before and after acknowledgment and flush. Discard volatile writes and separately corrupt one durable replica. |
| Client | Lose a request or its response, then retry a non-idempotent operation with the same logical ID. |
| Topology | Add or remove voters during active work, move a shard with reads in flight, and mix old and new versions during rollout. |
| Consensus | Run competing campaigns and a second proposal. Check whether a minority can commit and whether an available majority can progress. |

The [Raft driver](../go/examples/raftfaults/README.md) and [prepare/vote driver](../examples/prepare-vote/README.md) document their individual schedule restrictions.

## 4. Choose the correctness check

| Question | Evidence |
|---|---|
| Was a decision fabricated, applied twice or made without a quorum? | Observe the triggering step and its prior evidence, keyed by logical operation. Check agreement, validity and bounded count. |
| Can a former leader answer a stale read? | Check a completed write followed by a read. For overlapping operations record intervals and test register linearizability. |
| Can a client go backward? | Compare reads against prior writes and reads within each session using version order. |
| Can transactions see inconsistent versions? | Supply known per-item versions and aborts. Check G1a, G1c, G-single, P4, G2-item and Long Fork against the promised isolation level. |
| Can the system become permanently stuck? | Use direct recovery for AG EF healthy. To restrict starting states use A G (healed → E F healthy). |
| Must all executions recover? | Check progress separately with LTL and justify each fairness assumption. |
| Can the system always reach a point after which progress is inevitable? | Use CTL* with justified fairness, for example A G E F A G F decided. Neither recovery nor LTL alone distinguishes this. |
| Can one execution keep making progress while retaining a choice? | Use CTL* with one outer path and nested alternatives, for example E (GF served ∧ G EF reset). |

A bounded monitor can carry a small amount of ghost state, such as the last acknowledged version. Use the [history exporter](histories.md) when overlapping operations or dependencies require more context. Report pending operations and omitted paths. A bounded pass applies only to the selected observation contract.

## 5. Check the evidence

Turn an identified target assertion into an explicit terminal hazard and verify that it is unreachable. A broken callback, invalid snapshot or failed transport must still fail the run. Replay the exact action slots and check the observation that justified the result. In a recovery violation, confirm that no path leaves the trap for a healthy state. A general CTL* violation identifies the initial state to investigate and may need several branches to explain it. Under fairness it may also include one path that refutes a universal claim.

Compare Terminal and Tlc completion. State the graph, product and history bounds. Record incomplete searches separately. Audit any symmetry reduction against all predicates and step observations, including fairness. Renaming a replica that a property singles out can invalidate a reduction.

## 6. Freeze a regression case

Save the graph or reproducible harness, target hash, settings, observation mapping, bounds, query and expected result. Compare a known good implementation, one permitted alternative and one deliberately broken variant. Identify whether a miss came from an absent schedule, unobserved behavior, insufficient property, unsupported checker or exhausted search.
