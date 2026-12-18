// The shared channel contract of tests/README.md: backend, mode, packet count and state bound.
import kotlin.math.abs
import org.anrgusc.stateright.*

fun main(args: Array<String>) {
    val backend = Backend.parse(args.getOrElse(0) { "stateright-tl" })
    val mode = Mode.valueOf(args.getOrElse(1) { "Terminal" })
    val n = args.getOrElse(2) { "1" }.toInt()
    require(n >= 1) { "invalid count" }
    val limit = args.getOrElse(3) { "0" }.toLong()

    val channel =
        Model(listOf(0)) { i ->
            when {
                i < 0 -> listOf("retry" to -i - 1)
                i < n -> listOf("loss" to -i - 1, "deliver" to i + 1)
                else -> emptyList()
            }
        }
    val report =
        channel.check(backend, mode, Limits(states = limit)) {
            val done = atom("done") { it == n }
            val send = step("send") { _, action, _ -> action == "deliver" }
            val either = done or !done
            invariant("safe") { abs(it) <= n }
            reachable("backoff") { it < 0 }
            invariant("lossless") { it >= 0 }
            ltl("live", eventually(done))
            ltl("weak", eventually(done), weak(send))
            ltl("strong", eventually(done), strong(send))
            ltl("response", !done leadsTo done)
            ltl("stable", eventually(always(done)))
            ltl("recurs", always(eventually(done)))
            ltl("first", next(send))
            ltl("until", !done until done)
            ltl("operators", always(((either weakUntil done) and (done release either)) implies either))
            alwaysReachable("recover") { it == n }
        }

    val graph = report.complete ?: Stats(0, 0, 0)
    println("${report.backend.id} ${graph.states} ${graph.edges} ${graph.depth}")
    for (result in report.results) {
        result.trace?.let { channel.replay(it, mode) }
        println("${result.name} ${result.verdict} ${result.reason}".trimEnd())
    }
}
