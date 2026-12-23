# Evaluating a Rattle Raft implementation

Raft combines local rules about replicated state and leader election to provide distributed-system guarantees. Checking those guarantees requires reasoning about interactions among nodes and the environment, including the order in which events occur.

Our Rattle frontend study evaluates a third-party Raft library written in Rattle. A finite harness describes the modeled system, its transitions and properties, using the Rattle adapter and the optional guarded rattlec compiler. Both Stateright and Stateright-TL were used to check the supplied models; the two engines agreed on the reported verdicts.

The study illustrates the importance of separating safety from progress. A system can preserve local consistency while its environment and scheduling choices affect whether the system will become available again. Progress claims therefore need explicit assumptions about the environment and the events permitted by the model.

These results concern the scenarios represented by the finite harness. Extending guarantees to arbitrary deployments requires establishing correspondence between the harness and implementation, including the assumptions about connectivity, scheduling and time. The report's cross-engine agreement supplies evidence about the chosen model and properties; it does not establish that the model covers every deployment behavior.

**Further reading:** [Rattle frontend guide](https://anrgusc.github.io/stateright-frontends/rattle.html) · [Stateright-TL](https://github.com/ANRGUSC/stateright-tl)
