# TLA+ frontend (experimental)

Check an existing TLA+ specification with [Stateright-TL](https://github.com/ANRGUSC/stateright-tl). The command reads the same `.tla` and `.cfg` files as TLC and reports invariants, deadlocks and temporal properties. It also answers a kind of question that TLC cannot: **what can still happen from every reachable state**, not only what always does.

The other frontends run your program as a model. This one is a standalone Rust command. The [tlx](https://github.com/tlaplus-x/tlx) crates parse the module and evaluate its expressions. Stateright-TL explores the states and decides every property.

## Quick start

Use Rust 1.90+ and Git, from the repository root.

```sh
cargo install --locked --path tla
stateright-tla --queries tla/specs/Service.ctl tla/specs/Service.tla
stateright-tla --config tla/specs/ServiceWedge.cfg --query 'AG EF Up' tla/specs/Service.tla
```

[Service.tla](specs/Service.tla) can degrade and be repaired. With `CanWedge`, a crash while degraded leaves it stuck. The first run confirms that recovery is always possible. The second prints the shortest way to lose it.

```text
Error: Query AG EF Up was violated.
State 1: Initial state
status = "reading"
State 2: Degrade
status = "degraded"
State 3: Crash
status = "wedged"
The formula after AG is false in this last state.
```

The closest TLA+ property is `[]<>Up`, *the service always comes back*. It fails for both versions, because a degraded service may keep retrying forever. It cannot tell a slow recovery from an impossible one.

## Queries

TLA+ has no path quantifiers, so queries are not part of the module. Pass each with `--query`, or list one per line in a file for `--queries`. Lines may contain `\*` comments.

| Write | Meaning |
|---|---|
| `Up`, `Inner!Ok` | A state predicate defined in the module |
| `{pc["a"] = "done"}` | Any TLA+ state expression over the module's names |
| `A f`, `E f` | On every behavior from here, on some behavior from here |
| `[]f` or `G f`, `<>f` or `F f` | Always, eventually |
| `f U g`, `f W g`, `f ~> g` | Until, weak until, leads to |
| `~f`, `f /\ g`, `f \/ g`, `f => g` | From tightest to loosest. `U` and `W` bind tighter than `/\`, and `~>` sits between `\/` and `=>` |

Path operators can be joined, as in `AG EF Up`. They can also be nested as in CTL\*. This asks whether one behavior can keep reading and writing while recovery stays possible throughout.

```text
E ([]<>Reading /\ []<>Writing /\ [] EF Up)
```

**Queries respect `WF` and `SF`.** Every `A` and `E` ranges over the behaviors allowed by the `SPECIFICATION`, including its fairness. With `INIT` and `NEXT` there is no fairness, and a behavior may stop at any time. There is no next operator because TLA+ behaviors may always stutter.

A violated `AG EF p` ends at the nearest state from which `p` is out of reach. A violated `A` property shows a behavior that ends in a repeated part. A violated `E` property has no single behavior to show, so only the state is printed.

## What is refused

These stop with an error, because the alternative is a misleading answer.

- Queries with `CONSTRAINT` or `ACTION_CONSTRAINT`. A constraint removes possible futures. Bound the model in `Next` or through constants.
- Queries and temporal properties with `SYMMETRY`, which loses track of which process a fairness condition is about.
- Queries with `VIEW`, which merges states whose futures may differ. Temporal properties are allowed with a warning, because TLC allows them and published specifications rely on it.
- Queries when the `SPECIFICATION` has temporal conditions other than `WF` and `SF`.
- `POSTCONDITION` and `_POSSIBLE`.

`ALIAS` does not change traces. `--max-states` gives **Inconclusive** when it is reached, even if a violation was already generated. Exploring an unbounded specification without it runs until memory is exhausted.

## How far to trust a result

- **Parsing and evaluation belong to tlx.** An error there affects the verdict, and Stateright-TL cannot detect it. The tlx crates are pinned to 0.3.0 because Stateright-TL pins one of them. Later fixes are not included.
- **State identity.** Without temporal properties or queries, states are identified by a 64-bit hash, so a collision could hide a state. TLC accepts the same risk. The graph used for temporal properties and queries compares the full values, unless `VIEW` says otherwise.
- **Temporal counterexamples** are replayed through the specification before they are printed.
- **Fair CTL\*** is new in Stateright-TL. It is tested against independent oracles on small graphs, not proved. See its [documentation](https://github.com/ANRGUSC/stateright-tl/blob/temporal/docs/ctl-star.md#fairness).

[compare_tlc.py](tests/compare_tlc.py) generates random specifications with random fairness. TLC decides a linear-time property, which must match this command's answer for the `PROPERTY` and for the query `A (property)`. `AG EF` answers must match a separate graph search. State counts must match TLC's. These are tests on graphs of up to six states, not a proof.

## Develop

```sh
make tla-check    # format, lint, unit and command-line tests
make tla-tlc      # 100 random specifications against TLC, needs Java 11+
```
