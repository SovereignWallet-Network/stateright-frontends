# Kotlin on the JVM

Install a [checker](../README.md#start-with-one-library) and JDK 17+. This is a Kotlin layer over the [Java library](../java/). It adds null-safe results, a property builder and operators. The protocol is implemented once, in Java, and both artifacts must be on the class path.

**Kotlin/Native is not covered**, and neither are Kotlin/JS and Kotlin/Wasm. The layer calls the Java client, which starts the checker with `ProcessBuilder` and parses with Gson.

```sh
mvn -f java/pom.xml install
mvn -f kotlin/pom.xml install
```

Then declare `org.anrgusc:stateright-kotlin:0.5.0` as a dependency. The Java library, Gson and the Kotlin standard library are transitive. From the repository root, `make examples` compiles the layer and the [channel](Channel.kt) with `kotlinc` instead.

```sh
make examples
java -cp "bin/kotlin.jar:bin:bin/gson.jar" ChannelKt stateright Terminal 4
java -cp "bin/kotlin.jar:bin:bin/gson.jar" ChannelKt stateright-tl Tlc 4
```

Use a data class with immutable fields for state. The optional `key` argument to `Model` maps a snapshot to a value with stable `equals` and `hashCode`. Classes without `equals` and arrays compare by identity, so give them a key.

```kotlin
import org.anrgusc.stateright.*

fun main() {
    val model = Model(listOf(false)) { done -> if (done) emptyList() else listOf("drop" to false, "ack" to true) }
    val report =
        model.check {
            val done = atom("done") { it }
            val ack = step("ack") { _, action, _ -> action == "ack" }
            ltl("progress", eventually(done))
            ltl("fair progress", eventually(done), weak(ack))
        }
    for (result in report.results) {
        println("${result.name} ${result.verdict} ${result.reason}")
        result.trace?.let { trace ->
            model.replay(trace, report.mode)
            println(trace.cycle.map { it.action })
        }
    }
}
```

The verdicts are `Violated` (repeat `drop`) and `Verified`. A transition is an `action to target` pair. An empty row is a dead end. See [Channel.kt](Channel.kt) for `Backend.UPSTREAM`, `Mode.Tlc`, bounds and per-query fairness.

The block passed to `check` collects one batch. Inside it, `atom`, `step`, `invariant`, `reachable` and `alwaysReachable` infer the state type. Write temporal operators in formula order with `next`, `always`, `eventually`, `exists` and `forAll`. Combine formulas with `!` and the infix `and`, `or`, `implies`, `until`, `weakUntil`, `release` and `leadsTo`. All infix functions share one precedence, so parenthesize mixed operators. `ltl` accepts optional `weak` or `strong` step assumptions, which apply to that query alone. Use `+property` to add one built elsewhere.

`check` takes `backend`, `mode`, [`limits`](../PROTOCOL.md#wire-contract) and `engine`. A null engine selects the backend executable on PATH. Zero disables a bound. `complete` and `trace` are nullable. A null `complete` indicates partial exploration. The result type is `PropertyResult`, which leaves `kotlin.Result` alone.

Failures are those of the Java client. A checker that fails to start, exits abnormally or breaks the protocol throws `IOException`. Some malformed reports surface as unchecked exceptions instead. Invalid properties or limits and a rejected `replay` throw `IllegalArgumentException`. An exception from a callback ends the checker process and propagates unchanged.

## Compare the engines

The library defaults to Stateright-TL. Pass `Backend.BOTH` to compare TL and original Stateright. Install all three executables for this mode. See the [capability table](../README.md#select-a-backend) and [recording and replay](../docs/replay.md).

## Branching-time checks

For the retry model above, the client can always reach an acknowledgement, but one path drops every attempt. The following checks distinguish those claims.

```kotlin
val result =
    model.check {
        val done = atom("done") { it }
        ctlStar("AG EF done", forAll(always(exists(eventually(done)))))
        ctlStar("AF done", forAll(eventually(done)))
        ctlStar("E GF done", exists(always(eventually(done))))
    }
```

The results are `Verified`, `Violated` and `Verified`. Use only state atoms in the formula. A violation identifies a failing initial state in `trace.start` with an empty prefix and cycle.

Pass `weak(step)` or `strong(step)` after the formula to restrict every path quantifier to fair paths. A violated universal claim may then include a path with a repeating cycle. Fairness on CTL* needs an engine from this source revision. v0.5.0 rejects it.

Use `alwaysReachable` for a direct AG EF check on both engines. General `ctlStar` queries return `Inconclusive` on the upstream and comparison backends.
