// Client regressions against the installed checkers. Run by `make unit` with both checkers on PATH.
import Foundation
import Stateright
import XCTest

/// A class has reference identity, so equal nodes need the key function.
private final class Node {
    let id: Int

    init(_ id: Int) { self.id = id }
}

private struct Pair: Hashable {
    var left: Int
    var right: Int
}

private struct Broken: Error {}

final class StaterightTests: XCTestCase {
    private func assertRejects<State>(
        _ model: Model<State>,
        _ trace: Trace<State>,
        mode: Mode = .terminal,
        as expected: ReplayError,
        line: UInt = #line
    ) {
        XCTAssertThrowsError(try model.replay(trace, mode: mode), line: line) {
            XCTAssertEqual($0 as? ReplayError, expected, line: line)
        }
    }

    private func assertModelError<T>(_ body: @autoclosure () throws -> T, line: UInt = #line) {
        XCTAssertThrowsError(try body(), line: line) { XCTAssertTrue($0 is ModelError, "\($0)", line: line) }
    }

    private func assertCheckerError<T>(_ body: @autoclosure () throws -> T, _ what: String = "", line: UInt = #line) {
        XCTAssertThrowsError(try body(), what, line: line) { XCTAssertTrue($0 is CheckerError, "\(what): \($0)", line: line) }
    }

    /// Duplicate labels, equal-but-distinct objects, several initial states and every replay rejection.
    func testKeysParallelEdgesAndReplay() throws {
        let initial = [Node(0), Node(0), Node(1)]
        let model = Model(initial: initial, key: { $0.id }) { state in
            state.id == 0 ? [("send Δ", Node(1)), ("send Δ", Node(2))] : []
        }
        for backend in Backend.allCases {
            let report = try model.check(
                [.reachable("target") { $0.id == 2 }, .reachable("missing") { $0.id == 3 }],
                options: Options(backend: backend))
            XCTAssertEqual(report.complete, Stats(states: 3, edges: 4, depth: 1), "\(backend)")
            XCTAssertEqual(report.results.map(\.verdict), [.witness, .unreachable])
            XCTAssertNil(report.results[1].trace)
            let trace = try XCTUnwrap(report.results[0].trace)
            XCTAssertTrue(trace.start === initial[0], "the first snapshot of a key is the one kept")
            XCTAssertEqual(trace.prefix.count, 1)
            XCTAssertTrue(trace.cycle.isEmpty)
            XCTAssertEqual(trace.prefix[0].slot, 1, "second of two equal labels")
            XCTAssertEqual(trace.prefix[0].action, "send Δ")
            XCTAssertEqual(trace.prefix[0].to.id, 2)

            let end = Hop(slot: -1, action: "", to: Node(2))
            let wait = Hop(slot: -1, action: "", to: Node(0))
            func with(_ hop: Hop<Node>) -> Trace<Node> { Trace(start: trace.start, prefix: [hop], cycle: []) }
            try model.replay(trace)
            try model.replay(Trace(start: trace.start, prefix: trace.prefix + [end], cycle: []))
            try model.replay(Trace(start: trace.start, prefix: trace.prefix, cycle: [end]))
            try model.replay(Trace(start: trace.start, prefix: [wait] + trace.prefix, cycle: []), mode: .tlc)
            assertRejects(model, Trace(start: Node(9), prefix: trace.prefix, cycle: []), as: .invalidStart)
            assertRejects(model, with(Hop(slot: 1, action: "send", to: Node(2))), as: .invalidActionOrSlot)
            assertRejects(model, with(Hop(slot: 2, action: "send Δ", to: Node(2))), as: .invalidActionOrSlot)
            assertRejects(model, with(Hop(slot: 0, action: "send Δ", to: Node(2))), as: .wrongTarget)
            assertRejects(model, with(Hop(slot: 1, action: "send Δ", to: Node(1))), as: .wrongTarget)
            assertRejects(model, with(wait), as: .illegalStutter)
            assertRejects(model, with(Hop(slot: -1, action: "send Δ", to: Node(0))), mode: .tlc, as: .illegalStutter)
            assertRejects(model, Trace(start: trace.start, prefix: [], cycle: trace.prefix), as: .openCycle)
        }
    }

    /// Hashable values are their own keys, so newly made equal snapshots are one state.
    func testStructuralEquality() throws {
        let model = Model(initial: [Pair(left: 0, right: 0), Pair(left: 0, right: 0)]) { state in
            state.left < 2
                ? [("left", Pair(left: state.left + 1, right: state.right)), ("both", Pair(left: state.left + 1, right: 0))]
                : []
        }
        let report = try model.check([.invariant("bounded") { $0.left <= 2 }])
        XCTAssertEqual(report.complete, Stats(states: 3, edges: 5, depth: 2))
        XCTAssertEqual(report.results[0].verdict, .verified)
        assertModelError(try Model(initial: [Double.nan]) { _ in [] }.check([.invariant("ok") { _ in true }]))
    }

    /// One batch, three queries, three different fairness assumptions on the same formula.
    func testFairnessIsIsolated() throws {
        let model = Model(initial: [false]) { done in done ? [] : [("drop", false), ("ack", true)] }
        let done = Formula<Bool>.atom("done") { $0 }
        let ack = Formula<Bool>.step("ack") { _, action, _ in action == "ack" }
        for backend in Backend.allCases {
            let report = try model.check(
                [
                    .ltl("weakly fair", done.eventually(), .weak(ack)),
                    .ltl("unfair", done.eventually()),
                    .ltl("strongly fair", done.eventually(), .strong(ack)),
                    .ltl("duplicate atom name", Formula.atom("done") { !$0 }.eventually()),
                ],
                options: Options(backend: backend))
            XCTAssertEqual(report.results.map(\.verdict), [.verified, .violated, .verified, .verified], "\(backend)")
            XCTAssertEqual(report.results[1].trace?.cycle.first?.action, "drop")
        }
    }

    /// CTL* is decided at every initial state. The second one fails AF done.
    func testBranchingAndInitialStates() throws {
        let model = Model(initial: [1, 0]) { state in state == 0 ? [("wait", 0), ("ack", 1)] : [] }
        let done = Formula<Int>.atom("done") { $0 == 1 }
        let recovery = done.eventually().exists().always().forAll()
        for backend in Backend.allCases {
            let report = try model.check(
                [
                    .ctlStar("AG EF done", recovery),
                    .ctlStar("AF done", done.eventually().forAll()),
                    .ctlStar("E GF done", done.eventually().always().exists()),
                    .alwaysReachable("direct") { $0 == 1 },
                ],
                options: Options(backend: backend))
            XCTAssertEqual(
                report.results.map(\.verdict),
                backend == .tl
                    ? [.verified, .violated, .verified, .verified]
                    : [.inconclusive, .inconclusive, .inconclusive, .verified],
                "\(backend)")
            XCTAssertEqual(report.complete, Stats(states: 2, edges: 3, depth: 0), "both initial states, depth zero")
            if backend == .tl {
                XCTAssertEqual(report.results[1].trace, Trace(start: 0, prefix: [], cycle: []), "the failing initial state")
            }
        }
        let wait = Formula<Int>.step("wait") { _, action, _ in action == "wait" }
        assertModelError(try model.check([.ctlStar("unbound", recovery && done.eventually())]))
        assertModelError(try model.check([.ctlStar("step", wait.next().exists())]))
        assertModelError(try model.check([.ltl("quantified", recovery)]))
        assertModelError(try model.check([.ltl("fair", done.eventually(), .weak(done))]))
    }

    func testLimits() throws {
        let model = Model(initial: [0]) { state in state < 3 ? [("step", state + 1)] : [] }
        let eventual = Property<Int>.ltl("eventual", Formula.atom("done") { $0 == 3 }.eventually())
        let bounds = [
            Limits(states: 1), Limits(edges: 1), Limits(depth: 1), Limits(productNodes: 1), Limits(productEdges: 1),
        ]
        for (index, limits) in bounds.enumerated() {
            let report = try model.check([eventual], options: Options(limits: limits))
            XCTAssertEqual(report.results[0].verdict, .inconclusive)
            XCTAssertNil(report.results[0].trace)
            XCTAssertFalse(report.results[0].reason.isEmpty)
            XCTAssertEqual(report.complete != nil, index >= 3, "only a product bound keeps the graph statistics")
        }
        XCTAssertEqual(try model.check([eventual], options: Options(limits: Limits(states: 4))).complete?.states, 4)
    }

    /// A failing callback aborts the check with its own error. A dead end is an empty row instead.
    func testFailuresAreNotDeadEnds() throws {
        let ok = Property<Int>.invariant("ok") { _ in true }
        let model = Model(initial: [0]) { _ in [] }
        XCTAssertEqual(try model.check([ok]).complete, Stats(states: 1, edges: 1, depth: 0), "a dead end is a legitimate row")

        let failing = Model(initial: [0]) { _ in throw Broken() }
        XCTAssertThrowsError(try failing.check([ok])) { XCTAssertTrue($0 is Broken, "\($0)") }
        let later = Model(initial: [0]) { state in
            if state == 0 { return [("go", 1)] }
            throw Broken()
        }
        XCTAssertThrowsError(try later.check([ok])) { XCTAssertTrue($0 is Broken, "\($0)") }
        XCTAssertThrowsError(try model.check([.invariant("bad") { _ in throw Broken() }])) {
            XCTAssertTrue($0 is Broken, "\($0)")
        }

        assertModelError(try Model(initial: [0]) { _ in [("", 0)] }.check([ok]))
        assertModelError(try Model<Int>(initial: []) { _ in [] }.check([ok]))
        assertModelError(try model.check([ok, ok]))
        assertModelError(try model.check([]))
        assertModelError(try model.check([.invariant("") { _ in true }]))
        assertModelError(try model.check([.ltl("unnamed atom", Formula.atom("") { _ in true }.always())]))
        assertModelError(try model.check([ok], options: Options(limits: Limits(states: -1))))
        assertCheckerError(try model.check([ok], options: Options(engine: "missing-checker-7fd1")))
        assertCheckerError(try model.check([ok], options: Options(engine: "/nonexistent/checker")))
        assertCheckerError(
            try model.check([ok], options: Options(backend: .upstream, engine: "stateright-engine")),
            "a checker other than the selected backend")
    }

    /// A scripted peer answers one request with one line. Every fault must surface as a CheckerError.
    func testMalformedReports() throws {
        let good =
            #"{"version":"stateright/1","backend":"stateright-tl","complete":{"states":1,"edges":1,"depth":0},"results":[{"verdict":"Verified"}]}"#
        let stutter = #"{"start":0,"prefix":[{"slot":-1,"action":"","to":0}],"cycle":[]}"#
        let files = FileManager.default
        let directory = files.temporaryDirectory.appendingPathComponent("stateright-\(UUID().uuidString)")
        try files.createDirectory(at: directory, withIntermediateDirectories: true)
        defer { try? files.removeItem(at: directory) }
        let model = Model(initial: [0]) { _ in [("tick", 0)] }

        func run(_ script: String) throws -> Report<Int> {
            let peer = directory.appendingPathComponent("peer.sh")
            try Data("#!/bin/sh\nIFS= read -r request\n\(script)\n".utf8).write(to: peer)
            try files.setAttributes([.posixPermissions: 0o755], ofItemAtPath: peer.path)
            return try model.check([.invariant("ok") { _ in true }], options: Options(engine: peer.path))
        }
        func say(_ reply: String) -> String { "printf '%s\\n' '\(reply)'" }
        func change(_ old: String, _ new: String) -> String { say(good.replacingOccurrences(of: old, with: new)) }
        func result(_ answer: String) -> String { change(#"{"verdict":"Verified"}"#, answer) }

        XCTAssertEqual(try run(say(good)).results[0].verdict, .verified, "the unmodified peer is accepted")
        let faults: [(String, String)] = [
            ("early exit", "exit 3"),
            ("late exit", say(good) + "\nexit 5"),
            ("killed by a signal", say(good) + "\nkill -9 $$"),
            ("not JSON", say("stateright")),
            ("not an object", say("[]")),
            ("version", change("stateright/1", "stateright/2")),
            ("missing version", change(#""version":"stateright/1","#, "")),
            ("backend", change("stateright-tl", "stateright")),
            ("unknown expansion", say(#"{"version":"stateright/1","expand":999}"#)),
            ("fractional expansion", say(#"{"version":"stateright/1","expand":0.5}"#)),
            ("state count", change(#""states":1"#, #""states":77"#)),
            ("typed statistics", change(#""edges":1"#, #""edges":"1""#)),
            ("depth", change(#""depth":0"#, #""depth":1"#)),
            ("result count", change(#"{"verdict":"Verified"}"#, "")),
            ("missing results", change(#""results""#, #""result""#)),
            ("unknown verdict", result(#"{"verdict":"Maybe"}"#)),
            ("violation without a trace", result(#"{"verdict":"Violated"}"#)),
            ("verdict of another query kind", result(#"{"verdict":"Unreachable"}"#)),
            ("inconclusive without a reason", result(#"{"verdict":"Inconclusive"}"#)),
            ("inconclusive with a trace", result(#"{"verdict":"Inconclusive","reason":"x","trace":\#(stutter)}"#)),
            ("decisive without statistics", change(#""complete":{"states":1,"edges":1,"depth":0},"#, "")),
            ("illegal stutter", result(#"{"verdict":"Violated","trace":\#(stutter)}"#)),
            (
                "cycle on an invariant",
                result(#"{"verdict":"Violated","trace":{"start":0,"prefix":[],"cycle":[{"slot":0,"action":"tick","to":0}]}}"#)
            ),
            (
                "unknown trace state",
                result(#"{"verdict":"Violated","trace":{"start":0,"prefix":[{"slot":0,"action":"tick","to":4}],"cycle":[]}}"#)
            ),
            (
                "wrong trace label",
                result(#"{"verdict":"Violated","trace":{"start":0,"prefix":[{"slot":0,"action":"tock","to":0}],"cycle":[]}}"#)
            ),
        ]
        for (name, script) in faults { assertCheckerError(try run(script), name) }
    }
}
