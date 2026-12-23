# When correct components fail to recover together

*Compositional model checking of Kafka producer recovery through Envoy.*

**TL;DR:** Kafka can correctly elect a new leader, and a producer can correctly refresh its metadata, yet a write may still fail to complete if the surrounding networking infrastructure has not recovered. Using Stateright-TL and Stateright Frontends alongside experiments with real Kafka and Envoy binaries, we explored how routing consistency, retry behavior, broker identity checking and recovery assumptions interact to determine end-to-end reliability.

## Reliability is a system-level property

Consider a messaging application that writes records to Apache Kafka through an Envoy proxy. Kafka manages replicated partitions, elects leaders and supports producer retries. Envoy provides the network connectivity between clients and brokers.

Each component has its own responsibilities. But the application ultimately cares about a property spanning all of them:

> When a broker fails, can a pending write eventually complete successfully?

Answering that question requires understanding the interaction between Kafka's replication protocol, producer state, proxy routing and the mechanisms responsible for restoring network connectivity.

We investigated this interaction using [Stateright-TL](https://github.com/ANRGUSC/stateright-tl) and Stateright Frontends.

## What we observed

Our experiments examined three aspects of producer reliability: duplicate suppression, recovery following a broker failure, and the newer broker identity checking introduced by Kafka's [KIP-1242](https://cwiki.apache.org/confluence/spaces/KAFKA/pages/399278683/KIP-1242%2BDetection%2Band%2Bhandling%2Bof%2Bmisrouted%2Bconnections).

| Scenario | Observed result |
|---|---|
| Lost acknowledgment with idempotence enabled | One record stored |
| Lost acknowledgment with idempotence disabled | Two records stored, as expected |
| Broker failover with correct routing | Write completed successfully |
| Failover under an injected configuration fault | Write timed out |
| Recovery of correct routing in time | Pending write completed |
| Kafka 4.4 broker identity checking | Routing inconsistency detected; successful recovery remained dependent on the networking environment |

The Kafka 3.x failover results were observed across four Kafka–Envoy version combinations. The Kafka 4.4 experiments extended the study to consider the additional guarantees provided by broker identity checking.

These results illustrate the difference between detecting an inconsistency and restoring the conditions needed for successful operation.

## Safety and liveness address different questions

The lost-acknowledgment experiment concerns a **safety property**: whether a retried operation can introduce an unintended duplicate. Kafka's idempotent producer mechanism protects against duplicates in the producer session examined.

Recovery following failure, however, concerns a **liveness property**: whether the system eventually accomplishes something useful.

Kafka's newer identity-checking mechanism helps ensure that clients communicate with their intended brokers. Our experiments corroborated that behavior. Successful delivery additionally requires that clients can reach the appropriate infrastructure and that recovery occurs within the application's delivery constraints.

A useful distinction emerges between two questions:

- Does every pending operation eventually reach a definitive outcome?
- Does every pending operation eventually succeed?

In our model with a delivery deadline, assuming time advances, a pending operation eventually resolves through acknowledgment or timeout. Establishing eventual success requires stronger assumptions about the availability and recovery of the composed system.

## Combining executable observations with temporal model checking

We used actual Kafka and Envoy executions to obtain observations about broker election, producer behavior, message delivery and network routing. These observations informed a finite-state model analyzed using Stateright-TL.

Stateright Frontends provides an interface through which externally implemented models and executable components can participate in state exploration. Stateright-TL supplies temporal property checking and produces witnesses for behaviors that satisfy or violate the properties under consideration.

The model let us investigate how recovery assumptions change the guarantees of the system. With no delivery deadline, and assuming reachable discovery infrastructure, eventual leader readiness, eventual stable routing repair and completing protocol steps, the recovery model established eventual acknowledgment. In the separate deadline model, eventual resolution relied on time advancing and could include a timeout.

The experiments exercise real implementations under controlled conditions. The models abstract internal scheduling and networking behavior and examine a collection of possible executions within their stated assumptions. The live traces provide a consistency check against the abstractions informed by those observations. A general implementation-level guarantee would require establishing that the real system conforms to the model.

## What this means for system designers

The case study suggests a practical way to think about resilient distributed systems:

- Specify recovery properties at the application boundary, where successful completion matters.
- Treat networking infrastructure and service discovery as part of the system being verified.
- Make assumptions about connectivity, readiness, recovery coordination and deadlines explicit.
- Combine controlled experiments with systematic exploration of possible recovery behaviors.

The deliberately introduced configuration faults in these experiments represent infrastructure reliability scenarios. The natural engineering contribution is better guidance and verification coverage for cross-component recovery.

## Looking ahead

Modern distributed applications frequently compose independently developed databases, message brokers, proxies, service meshes and orchestration systems. Each component may be extensively tested and satisfy its own formal specifications, while the overall application depends on guarantees that emerge only through their interaction.

This is where compositional model checking can be particularly valuable. By extending the verification boundary to include the surrounding environment, we can ask whether individually reasonable component behaviors are sufficient to establish the end-to-end guarantees that applications actually need.

**Further reading:** [Stateright Frontends](https://anrgusc.github.io/stateright-frontends/) · [Stateright-TL](https://github.com/ANRGUSC/stateright-tl) · [Apache Kafka KIP-1242](https://cwiki.apache.org/confluence/spaces/KAFKA/pages/399278683/KIP-1242%2BDetection%2Band%2Bhandling%2Bof%2Bmisrouted%2Bconnections)
