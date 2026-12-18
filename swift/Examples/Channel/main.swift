// The shared channel contract of tests/README.md: backend, mode, packet count and state bound.
import Foundation
import Stateright

struct Usage: Error, CustomStringConvertible {
    let description: String
}

do {
    let arguments = Array(CommandLine.arguments.dropFirst())
    guard let backend = Backend(rawValue: arguments.count > 0 ? arguments[0] : "stateright-tl") else {
        throw Usage(description: "unknown backend")
    }
    guard let mode = Mode(rawValue: arguments.count > 1 ? arguments[1] : "Terminal") else {
        throw Usage(description: "unknown mode")
    }
    guard let n = Int(arguments.count > 2 ? arguments[2] : "1"), n >= 1 else {
        throw Usage(description: "invalid count")
    }
    guard let limit = Int(arguments.count > 3 ? arguments[3] : "0") else {
        throw Usage(description: "invalid bound")
    }

    let channel = Model(initial: [0]) { i in
        if i < 0 { return [("retry", -i - 1)] }
        if i < n { return [("loss", -i - 1), ("deliver", i + 1)] }
        return []
    }
    let done = Formula<Int>.atom("done") { $0 == n }
    let send = Formula<Int>.step("send") { _, action, _ in action == "deliver" }
    let either = done || !done
    let report = try channel.check(
        [
            .invariant("safe") { abs($0) <= n },
            .reachable("backoff") { $0 < 0 },
            .invariant("lossless") { $0 >= 0 },
            .ltl("live", done.eventually()),
            .ltl("weak", done.eventually(), .weak(send)),
            .ltl("strong", done.eventually(), .strong(send)),
            .ltl("response", (!done).leadsTo(done)),
            .ltl("stable", done.always().eventually()),
            .ltl("recurs", done.eventually().always()),
            .ltl("first", send.next()),
            .ltl("until", (!done).until(done)),
            .ltl("operators", (either.weakUntil(done) && done.release(either)).implies(either).always()),
            .alwaysReachable("recover") { $0 == n },
        ],
        options: Options(backend: backend, mode: mode, limits: Limits(states: limit)))

    let graph = report.complete ?? Stats(states: 0, edges: 0, depth: 0)
    print(report.backend.rawValue, graph.states, graph.edges, graph.depth)
    for result in report.results {
        if let trace = result.trace { try channel.replay(trace, mode: mode) }
        print(([result.name, result.verdict.rawValue] + (result.reason.isEmpty ? [] : [result.reason])).joined(separator: " "))
    }
} catch {
    // An error thrown at the top level would end the process with a signal instead of an exit status.
    FileHandle.standardError.write(Data("\(error)\n".utf8))
    exit(1)
}
