/*
 * Idiomatic Kotlin over the Java client. The checker protocol is implemented once, in
 * org.anrgusc.Stateright. This file adds null-safe results, a property builder and operators.
 */
package org.anrgusc.stateright

import java.io.IOException
import org.anrgusc.Stateright

typealias Backend = Stateright.Backend
typealias Mode = Stateright.Mode
typealias Verdict = Stateright.Verdict
typealias Formula<S> = Stateright.Formula<S>
typealias Fairness<S> = Stateright.Fairness<S>
typealias Property<S> = Stateright.Property<S>

/** Exploration bounds. Zero leaves a bound unrestricted. The product bounds apply to Stateright-TL. */
data class Limits(
    val states: Long = 0,
    val edges: Long = 0,
    val depth: Long = 0,
    val productNodes: Long = 0,
    val productEdges: Long = 0,
) {
    internal fun toMap(): Map<String, Long> =
        mapOf(
            "states" to states,
            "edges" to edges,
            "depth" to depth,
            "product_nodes" to productNodes,
            "product_edges" to productEdges,
        )
}

/** One step of a trace. [slot] is the index in the source row, or −1 for a synthetic stutter. */
data class Hop<out S>(val slot: Int, val action: String, val to: S)

data class Trace<out S>(val start: S, val prefix: List<Hop<S>>, val cycle: List<Hop<S>>)

/** The answer to one property. Named to leave [kotlin.Result] alone. */
data class PropertyResult<out S>(
    val name: String,
    val verdict: Verdict,
    val reason: String,
    val trace: Trace<S>?,
)

data class Stats(val states: Int, val edges: Long, val depth: Int)

/** Results in property order. A null [complete] indicates partial exploration. */
data class Report<out S>(
    val backend: Backend,
    val mode: Mode,
    val complete: Stats?,
    val results: List<PropertyResult<S>>,
)

/** A predicate on one state. */
fun <S> atom(name: String, test: (S) -> Boolean): Formula<S> = Stateright.atom(name, test)

/** A predicate on one real transition: source, action and target. */
fun <S> step(name: String, test: (from: S, action: String, to: S) -> Boolean): Formula<S> =
    Stateright.step(name, test)

/** The class is taken infinitely often if it is eventually continuously enabled. */
fun <S> weak(step: Formula<S>): Fairness<S> = Stateright.weak(step)

/** The class is taken infinitely often if it is enabled infinitely often. */
fun <S> strong(step: Formula<S>): Fairness<S> = Stateright.strong(step)

// Prefix forms read in the order of the formula: always(eventually(p)) is G F p.
// Negation needs no declaration. Kotlin accepts the Java method `not` for the `!` operator.

fun <S> next(formula: Formula<S>): Formula<S> = formula.next()

fun <S> always(formula: Formula<S>): Formula<S> = formula.always()

fun <S> eventually(formula: Formula<S>): Formula<S> = formula.eventually()

/** Some path from the current state satisfies the formula. */
fun <S> exists(formula: Formula<S>): Formula<S> = formula.exists()

/** Every path from the current state satisfies the formula. */
fun <S> forAll(formula: Formula<S>): Formula<S> = formula.forAll()

// A Java method cannot be called infix, so these extensions are chosen for the infix form only.
// All infix functions share one precedence and associate to the left. Parenthesize mixed operators.

infix fun <S> Formula<S>.and(other: Formula<S>): Formula<S> = this.and(other)

infix fun <S> Formula<S>.or(other: Formula<S>): Formula<S> = this.or(other)

infix fun <S> Formula<S>.implies(other: Formula<S>): Formula<S> = this.implies(other)

infix fun <S> Formula<S>.until(other: Formula<S>): Formula<S> = this.until(other)

infix fun <S> Formula<S>.weakUntil(other: Formula<S>): Formula<S> = this.weakUntil(other)

infix fun <S> Formula<S>.release(other: Formula<S>): Formula<S> = this.release(other)

/** G(this → F other). */
infix fun <S> Formula<S>.leadsTo(other: Formula<S>): Formula<S> = this.leadsTo(other)

@DslMarker annotation class StaterightDsl

/** Collects the batch of properties for one check. The state type is fixed, so lambdas infer it. */
@StaterightDsl
class PropertyBatch<S : Any> internal constructor() {
    private val properties = mutableListOf<Property<S>>()

    internal fun build(): List<Property<S>> = properties.toList()

    fun atom(name: String, test: (S) -> Boolean): Formula<S> = Stateright.atom(name, test)

    fun step(name: String, test: (from: S, action: String, to: S) -> Boolean): Formula<S> =
        Stateright.step(name, test)

    /** The predicate holds in every reachable state. */
    fun invariant(name: String, test: (S) -> Boolean) {
        properties += Stateright.invariant(name, test)
    }

    /** Some reachable state satisfies the predicate. */
    fun reachable(name: String, test: (S) -> Boolean) {
        properties += Stateright.reachable(name, test)
    }

    /** From every reachable state, some path reaches the predicate. This is AG EF. */
    fun alwaysReachable(name: String, test: (S) -> Boolean) {
        properties += Stateright.alwaysReachable(name, test)
    }

    /** Every path satisfies the formula under these fairness assumptions, which apply to it alone. */
    fun ltl(name: String, formula: Formula<S>, vararg fair: Fairness<S>) {
        properties += Stateright.ltl(name, formula, *fair)
    }

    /**
     * Check a CTL* state formula at every initial state. Every path quantifier ranges over the paths
     * that satisfy all the fairness assumptions.
     */
    fun ctlStar(name: String, formula: Formula<S>, vararg fair: Fairness<S>) {
        properties += Stateright.ctlStar(name, formula, *fair)
    }

    /** Add a property that was built elsewhere. */
    operator fun Property<S>.unaryPlus() {
        properties += this
    }
}

/**
 * A finite transition system over immutable snapshots. One snapshot is kept per reachable key.
 * All callbacks run on the calling thread and must return the same rows when asked again.
 *
 * @param initial one or more initial states
 * @param key maps a snapshot to a value with stable `equals` and `hashCode`; defaults to the snapshot
 * @param next ordered successors as `action to target` pairs; an empty row is a dead end and an
 *   exception aborts the check
 */
class Model<S : Any>(
    initial: Iterable<S>,
    key: (S) -> Any = { it },
    next: (S) -> Iterable<Pair<String, S>>,
) {
    private val delegate =
        Stateright.Model<S>(
            initial.toList(),
            { state -> next(state).map { (action, to) -> Stateright.Transition(action, to) } },
            { state -> key(state) },
        )

    /**
     * Start one checker process and answer all properties in a single batch.
     *
     * @param engine path or name of the checker executable; null selects the backend's on PATH
     * @throws IOException if the checker cannot start, fails or breaks the protocol. Some malformed
     *   reports surface as the Java client's unchecked exceptions. An exception from a callback
     *   propagates unchanged.
     * @throws IllegalArgumentException for invalid properties or limits
     */
    @Throws(IOException::class, InterruptedException::class)
    fun check(
        backend: Backend = Backend.TL,
        mode: Mode = Mode.Terminal,
        limits: Limits = Limits(),
        engine: String? = null,
        properties: PropertyBatch<S>.() -> Unit,
    ): Report<S> {
        val batch = PropertyBatch<S>().apply(properties).build()
        val report = delegate.check(Stateright.Options(backend, mode, limits.toMap(), engine), batch)
        return Report(
            backend = Backend.parse(report.backend()),
            mode = report.mode(),
            complete = report.complete()?.let { Stats(it.states(), it.edges(), it.depth()) },
            results =
                report.results().map { result ->
                    PropertyResult(
                        result.name(),
                        result.verdict(),
                        result.reason(),
                        result.trace()?.let { trace ->
                            Trace(trace.start(), trace.prefix().map(::hop), trace.cycle().map(::hop))
                        },
                    )
                },
        )
    }

    /**
     * Re-run a trace against this model. Replay checks an execution, not a temporal property.
     *
     * @throws IllegalArgumentException for the wrong initial state, action, slot or target, an
     *   illegal stutter and an open cycle
     */
    fun replay(trace: Trace<S>, mode: Mode = Mode.Terminal) {
        fun hops(path: List<Hop<S>>) = path.map { Stateright.Hop(it.slot, it.action, it.to) }
        delegate.replay(Stateright.Trace(trace.start, hops(trace.prefix), hops(trace.cycle)), mode)
    }

    private fun hop(hop: Stateright.Hop<S>): Hop<S> = Hop(hop.slot(), hop.action(), hop.to())
}
