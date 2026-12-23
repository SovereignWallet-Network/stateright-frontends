// Client regressions against the installed checkers. Run by `make unit`. Exits nonzero on failure.
import java.io.IOException
import java.nio.file.Files
import java.nio.file.attribute.PosixFilePermissions
import kotlin.io.path.deleteRecursively
import kotlin.io.path.writeText
import org.anrgusc.stateright.*

private var passed = 0

private fun expect(condition: Boolean, what: () -> String) {
    check(condition) { "failed: ${what()}" }
    passed++
}

private inline fun <reified E : Throwable> throws(what: String, block: () -> Unit) {
    try {
        block()
    } catch (e: Throwable) {
        if (e !is E) throw IllegalStateException("$what: expected ${E::class.simpleName}", e)
        passed++
        return
    }
    error("accepted: $what")
}

/** A class has reference identity, so equal nodes need the key function. */
private class Node(val id: Int)

private data class Pair2(val left: Int, val right: Int)

private val backends = Backend.values()

/** Duplicate labels, equal-but-distinct objects, several initial states and every replay rejection. */
private fun keysParallelEdgesAndReplay() {
    val initial = listOf(Node(0), Node(0), Node(1))
    val model =
        Model(initial, key = { it.id }) { state ->
            if (state.id == 0) listOf("send Δ" to Node(1), "send Δ" to Node(2)) else emptyList()
        }
    for (backend in backends) {
        val report =
            model.check(backend) {
                reachable("target") { it.id == 2 }
                reachable("missing") { it.id == 3 }
            }
        expect(report.complete == Stats(3, 4, 1)) { "$backend graph of three keys" }
        expect(report.results.map { it.verdict } == listOf(Verdict.Witness, Verdict.Unreachable)) { "verdicts" }
        expect(report.results[1].trace == null) { "no trace for an unreachable state" }
        val trace = checkNotNull(report.results[0].trace)
        expect(trace.start === initial[0]) { "the first snapshot of a key is the one kept" }
        expect(trace.prefix.size == 1 && trace.cycle.isEmpty()) { "shortest witness" }
        val hop = trace.prefix[0]
        expect(hop.slot == 1 && hop.action == "send Δ" && hop.to.id == 2) { "second of two equal labels" }

        val end = Hop(-1, "", Node(2))
        val wait = Hop(-1, "", Node(0))
        fun with(hop: Hop<Node>) = trace.copy(prefix = listOf(hop))
        model.replay(trace)
        model.replay(trace.copy(prefix = trace.prefix + end))
        model.replay(trace.copy(cycle = listOf(end)))
        model.replay(trace.copy(prefix = listOf(wait) + trace.prefix), Mode.Tlc)
        throws<IllegalArgumentException>("initial state") { model.replay(trace.copy(start = Node(9))) }
        throws<IllegalArgumentException>("action") { model.replay(with(Hop(1, "send", Node(2)))) }
        throws<IllegalArgumentException>("slot") { model.replay(with(Hop(0, "send Δ", Node(2)))) }
        throws<IllegalArgumentException>("slot range") { model.replay(with(Hop(2, "send Δ", Node(2)))) }
        throws<IllegalArgumentException>("target") { model.replay(with(Hop(1, "send Δ", Node(1)))) }
        throws<IllegalArgumentException>("stutter") { model.replay(with(wait)) }
        throws<IllegalArgumentException>("labelled stutter") {
            model.replay(with(Hop(-1, "send Δ", Node(0))), Mode.Tlc)
        }
        throws<IllegalArgumentException>("open cycle") {
            model.replay(trace.copy(prefix = emptyList(), cycle = trace.prefix))
        }
    }
}

/** Data classes compare by value, so newly made equal snapshots are one state without a key. */
private fun structuralEquality() {
    val model =
        Model(listOf(Pair2(0, 0), Pair2(0, 0))) { state ->
            if (state.left < 2) {
                listOf("left" to state.copy(left = state.left + 1), "both" to Pair2(state.left + 1, 0))
            } else {
                emptyList()
            }
        }
    val report = model.check { invariant("bounded") { it.left <= 2 } }
    expect(report.complete == Stats(3, 5, 2)) { "equal data objects are interned once" }
    expect(report.results[0].verdict == Verdict.Verified) { "bounded" }
}

/** One batch, three queries, three different fairness assumptions on the same formula. */
private fun fairnessIsIsolated() {
    val model = Model(listOf(false)) { done -> if (done) emptyList() else listOf("drop" to false, "ack" to true) }
    for (backend in backends) {
        val report =
            model.check(backend) {
                val done = atom("done") { it }
                val ack = step("ack") { _, action, _ -> action == "ack" }
                ltl("weakly fair", eventually(done), weak(ack))
                ltl("unfair", eventually(done))
                ltl("strongly fair", eventually(done), strong(ack))
                ltl("duplicate atom name", eventually(atom("done") { !it }))
            }
        expect(
            report.results.map { it.verdict } ==
                listOf(Verdict.Verified, Verdict.Violated, Verdict.Verified, Verdict.Verified)
        ) { "$backend keeps assumptions with their query" }
        expect(report.results[1].trace?.cycle?.first()?.action == "drop") { "the loss repeats" }
    }
}

/** CTL* is decided at every initial state. The second one fails AF done. */
private fun branchingAndInitialStates() {
    val model = Model(listOf(1, 0)) { state -> if (state == 0) listOf("wait" to 0, "ack" to 1) else emptyList() }
    val done = atom<Int>("done") { it == 1 }
    val recovery = forAll(always(exists(eventually(done))))
    for (backend in backends) {
        val report =
            model.check(backend) {
                ctlStar("AG EF done", recovery)
                ctlStar("AF done", forAll(eventually(done)))
                ctlStar("E GF done", exists(always(eventually(done))))
                alwaysReachable("direct") { it == 1 }
            }
        val expected =
            if (backend == Backend.TL) {
                listOf(Verdict.Verified, Verdict.Violated, Verdict.Verified, Verdict.Verified)
            } else {
                listOf(Verdict.Inconclusive, Verdict.Inconclusive, Verdict.Inconclusive, Verdict.Verified)
            }
        expect(report.results.map { it.verdict } == expected) { "$backend branching verdicts" }
        expect(report.complete == Stats(2, 3, 0)) { "both initial states, depth zero" }
        if (backend == Backend.TL) {
            expect(report.results[1].trace == Trace(0, emptyList(), emptyList())) { "the failing initial state" }
        }
    }
    val wait = step<Int>("wait") { _, action, _ -> action == "wait" }
    val certain = forAll(eventually(done))
    val fair =
        model.check {
                ctlStar("unfair", certain)
                ctlStar("fair", certain, weak(step("ack") { _, action, _ -> action == "ack" }))
                ctlStar("irrelevant", certain, weak(wait))
            }
            .results
    expect(fair.map { it.verdict } == listOf(Verdict.Violated, Verdict.Verified, Verdict.Violated)) {
        "fairness restricts the path quantifier"
    }
    expect(fair[0].trace == Trace(0, emptyList(), emptyList())) { "no path without fairness" }
    expect(fair[2].trace?.cycle?.isNotEmpty() == true) { "a fair path refutes the claim" }
    throws<IllegalArgumentException>("unbound path") { model.check { ctlStar("unbound", recovery and eventually(done)) } }
    throws<IllegalArgumentException>("step atom in CTL*") { model.check { ctlStar("step", exists(next(wait))) } }
    throws<IllegalArgumentException>("quantifier in LTL") { model.check { ltl("quantified", recovery) } }
    throws<IllegalArgumentException>("fairness on a state atom") { weak(done) }
}

private fun limits() {
    val model = Model(listOf(0)) { state -> if (state < 3) listOf("step" to state + 1) else emptyList() }
    val bounds =
        listOf(
            Limits(states = 1),
            Limits(edges = 1),
            Limits(depth = 1),
            Limits(productNodes = 1),
            Limits(productEdges = 1),
        )
    bounds.forEachIndexed { index, limit ->
        val report = model.check(limits = limit) { ltl("eventual", eventually(atom("done") { it == 3 })) }
        val result = report.results[0]
        expect(result.verdict == Verdict.Inconclusive && result.trace == null && result.reason.isNotEmpty()) { "bounded" }
        expect((report.complete != null) == (index >= 3)) { "only a product bound keeps the graph statistics" }
    }
    val exact = model.check(limits = Limits(states = 4)) { invariant("ok") { true } }
    expect(exact.complete?.states == 4) { "a bound equal to the graph is not a limit" }
}

/** A failing callback aborts the check with its own exception. A dead end is an empty row instead. */
private fun failuresAreNotDeadEnds() {
    val model = Model(listOf(0)) { emptyList() }
    expect(model.check { invariant("ok") { true } }.complete == Stats(1, 1, 0)) { "a dead end is a legitimate row" }
    throws<ArithmeticException>("failing transition callback") {
        Model(listOf(0)) { throw ArithmeticException() }.check { invariant("ok") { true } }
    }
    throws<IOException>("a checked exception after the first row keeps its type") {
        Model(listOf(0)) { state -> if (state == 0) listOf("go" to 1) else throw IOException("disk") }
            .check { invariant("ok") { true } }
    }
    throws<NumberFormatException>("failing predicate") { model.check { invariant("bad") { "x".toInt() == it } } }
    throws<IllegalArgumentException>("empty action label") {
        Model(listOf(0)) { listOf("" to 0) }.check { invariant("ok") { true } }
    }
    throws<IllegalArgumentException>("no initial state") { Model(emptyList<Int>()) { emptyList() } }
    throws<IllegalArgumentException>("duplicate property names") {
        model.check {
            invariant("ok") { true }
            invariant("ok") { true }
        }
    }
    throws<IllegalArgumentException>("no property") { model.check {} }
    throws<IllegalArgumentException>("limit") { model.check(limits = Limits(states = -1)) { invariant("ok") { true } } }
    throws<IOException>("engine") { model.check(engine = "missing-checker-7fd1") { invariant("ok") { true } } }
    throws<IOException>("a checker other than the selected backend") {
        model.check(Backend.UPSTREAM, engine = "stateright-engine") { invariant("ok") { true } }
    }
}

/**
 * A block may reach past the state where the search stops. A failure there counts only if the search
 * gets to its row, and the callback is not asked twice. Kotlin callbacks can throw checked exceptions.
 */
private fun failuresWaitForTheirRow() {
    for (error in listOf(ArithmeticException("late"), IOException("late"), AssertionError("late"))) {
        for (backend in listOf(Backend.TL, Backend.UPSTREAM)) {
            val endless =
                Model(listOf(0)) { state ->
                    if (state == 6) throw error
                    listOf("go $state" to state + 1, "stay" to state)
                }
            for (limit in listOf(Limits(states = 5), Limits(edges = 11), Limits(depth = 5))) {
                val report = endless.check(backend, limits = limit) { invariant("ok") { true } }
                expect(report.results[0].verdict == Verdict.Inconclusive) { "$error beyond a limit" }
            }
            var attempts = 0
            val flaky =
                Model(listOf(0)) { state ->
                    if (state == 2 && ++attempts == 1) throw error
                    if (state < 4) listOf("step" to state + 1) else emptyList()
                }
            for (model in listOf(endless, flaky)) {
                val thrown = runCatching { model.check(backend) { invariant("ok") { true } } }.exceptionOrNull()
                expect(thrown === error) { "the original $error, not $thrown" }
            }
            expect(attempts == 1) { "a failed callback is not retried" }
            val again = flaky.check(backend) { invariant("ok") { true } }
            expect(again.results[0].verdict == Verdict.Verified) { "a failure does not outlive its check" }
        }
    }
}

/**
 * A scripted peer answers one request with one line. The Java client rejects every fault, most with
 * IOException and some with an unchecked exception, so only rejection itself is asserted.
 */
@OptIn(kotlin.io.path.ExperimentalPathApi::class)
private fun malformedReports() {
    if (System.getProperty("os.name").startsWith("Windows")) return
    val good =
        """{"version":"stateright/2","backend":"stateright-tl","complete":{"states":1,"edges":1,"depth":0},"results":[{"verdict":"Verified"}]}"""
    val stutter = """{"start":0,"prefix":[{"slot":-1,"action":"","to":0}],"cycle":[]}"""
    val model = Model(listOf(0)) { listOf("tick" to 0) }
    val directory = Files.createTempDirectory("stateright-checks")
    try {
        fun run(script: String): Report<Int> {
            val peer = directory.resolve("peer.sh")
            peer.writeText("#!/bin/sh\nIFS= read -r request\n$script\n")
            Files.setPosixFilePermissions(peer, PosixFilePermissions.fromString("rwx------"))
            return model.check(engine = peer.toString()) { invariant("ok") { true } }
        }
        fun say(reply: String) = "printf '%s\\n' '$reply'"
        // A client that answers the request instead of refusing it goes on to accept the report. The peer
        // stays until the answer arrives, so that writing it cannot fail.
        fun ask(request: String) =
            say("""{"version":"stateright/2",$request}""") + "\n" + say(good) + "\nhead -c 1 >/dev/null"
        fun change(old: String, new: String) = say(good.replace(old, new))
        fun result(answer: String) = change("""{"verdict":"Verified"}""", answer)

        expect(run(say(good)).results[0].verdict == Verdict.Verified) { "the unmodified peer is accepted" }
        expect(run(ask(""""expand":0,"count":1""")).results[0].verdict == Verdict.Verified) { "so is one that asks for a row" }
        val faults =
            listOf(
                "early exit" to "exit 3",
                "late exit" to say(good) + "\nexit 5",
                "killed by a signal" to say(good) + "\nkill -9 $$",
                "not JSON" to say("stateright"),
                "not an object" to say("[]"),
                "version" to change("stateright/2", "stateright/1"),
                "missing version" to change(""""version":"stateright/2",""", ""),
                "backend" to change("stateright-tl", "stateright"),
                "unknown expansion" to ask(""""expand":999,"count":1"""),
                "empty expansion" to ask(""""expand":0,"count":0"""),
                "state count" to change(""""states":1""", """"states":77"""),
                "depth" to change(""""depth":0""", """"depth":1"""),
                "result count" to change("""{"verdict":"Verified"}""", ""),
                "missing results" to change(""""results"""", """"result""""),
                "unknown verdict" to result("""{"verdict":"Maybe"}"""),
                "violation without a trace" to result("""{"verdict":"Violated"}"""),
                "verdict of another query kind" to result("""{"verdict":"Unreachable"}"""),
                "inconclusive without a reason" to result("""{"verdict":"Inconclusive"}"""),
                "inconclusive with a trace" to result("""{"verdict":"Inconclusive","reason":"x","trace":$stutter}"""),
                "decisive without statistics" to change(""""complete":{"states":1,"edges":1,"depth":0},""", ""),
                "illegal stutter" to result("""{"verdict":"Violated","trace":$stutter}"""),
                "cycle on an invariant" to
                    result("""{"verdict":"Violated","trace":{"start":0,"prefix":[],"cycle":[{"slot":0,"action":"tick","to":0}]}}"""),
                "unknown trace state" to
                    result("""{"verdict":"Violated","trace":{"start":0,"prefix":[{"slot":0,"action":"tick","to":4}],"cycle":[]}}"""),
                "wrong trace label" to
                    result("""{"verdict":"Violated","trace":{"start":0,"prefix":[{"slot":0,"action":"tock","to":0}],"cycle":[]}}"""),
            )
        for ((name, script) in faults) throws<Exception>(name) { run(script) }
    } finally {
        directory.deleteRecursively()
    }
}

fun main() {
    keysParallelEdgesAndReplay()
    structuralEquality()
    fairnessIsIsolated()
    branchingAndInitialStates()
    limits()
    failuresAreNotDeadEnds()
    failuresWaitForTheirRow()
    malformedReports()
    println("$passed Kotlin checks passed")
}
