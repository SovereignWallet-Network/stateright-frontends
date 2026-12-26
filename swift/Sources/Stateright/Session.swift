import Foundation

private let version = "stateright/2"

// A block ends early at this many bytes, so large rows do not pile up.
private let blockBytes = 1 << 20

private struct WireNode: Encodable {
    let op: String
    let name: String
    let left: Int
    let right: Int
}

private struct WireAssumption: Encodable {
    let id: Int
    let strong: Bool
}

private struct WireQuery: Encodable {
    let kind: String
    let root: Int
    let fair: [WireAssumption]
}

private struct WireRequest: Encodable {
    let version: String
    let mode: String
    let initial: [Int]
    let limits: [String: Int]
    let nodes: [WireNode]
    let queries: [WireQuery]
}

/// An action name with the step atoms that hold on it.
private struct ActionKind: Hashable, Encodable {
    let name: String
    let truth: [Int]
}

/// Kinds that the engine has not seen. They take the next free numbers in each list.
private struct WireDefinitions: Encodable {
    var states: [[Int]] = []
    var actions: [ActionKind] = []
}

private struct WireHop: Decodable {
    let slot: Int
    let action: String
    let to: Int
}

private struct WireTrace: Decodable {
    let start: Int
    let prefix: [WireHop]
    let cycle: [WireHop]
}

private struct WireResult: Decodable {
    let verdict: String
    let reason: String?
    let trace: WireTrace?
}

private struct WireStats: Decodable {
    let states: Int
    let edges: Int
    let depth: Int
}

// Either a request for the rows of consecutive states or the final report.
private struct WireMessage: Decodable {
    let version: String
    let expand: Int?
    let count: Int?
    let backend: String?
    let complete: WireStats?
    let results: [WireResult]?
}

private func json<Message: Encodable>(_ message: Message) throws -> [UInt8] {
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.withoutEscapingSlashes]
    return [UInt8](try encoder.encode(message))
}

private func append(_ word: Int, to block: inout [UInt8]) {
    withUnsafeBytes(of: UInt32(word).littleEndian) { block.append(contentsOf: $0) }
}

/// One checker process. It writes lines of JSON. After the first line it reads binary blocks.
private final class Engine {
    private let process = Process()
    private let input: FileHandle
    private let output: FileHandle
    private var pending: [UInt8] = []

    init(_ engine: String) throws {
        let toChecker = Pipe()
        let fromChecker = Pipe()
        input = toChecker.fileHandleForWriting
        output = fromChecker.fileHandleForReading
        process.executableURL = try Engine.locate(engine)
        process.standardInput = toChecker
        process.standardOutput = fromChecker
        // A checker that exits early must surface as a failed write, not as a signal to the host.
        #if canImport(Darwin)
        _ = fcntl(input.fileDescriptor, F_SETNOSIGPIPE, 1)
        #else
        signal(SIGPIPE, SIG_IGN)
        #endif
        do {
            try process.run()
        } catch {
            throw CheckerError("cannot start \(engine): \(error.localizedDescription)")
        }
    }

    deinit {
        stop()
    }

    // `Process` does not search PATH, so a bare name is resolved here.
    private static func locate(_ engine: String) throws -> URL {
        if engine.contains("/") { return URL(fileURLWithPath: engine) }
        let files = FileManager.default
        let path = ProcessInfo.processInfo.environment["PATH"] ?? "/usr/local/bin:/usr/bin:/bin"
        for directory in path.split(separator: ":") {
            let candidate = URL(fileURLWithPath: String(directory)).appendingPathComponent(engine)
            var isDirectory: ObjCBool = false
            if files.fileExists(atPath: candidate.path, isDirectory: &isDirectory), !isDirectory.boolValue,
                files.isExecutableFile(atPath: candidate.path)
            {
                return candidate
            }
        }
        throw CheckerError("\(engine) not found on PATH")
    }

    func send(_ bytes: [UInt8]) throws {
        var offset = 0
        while offset < bytes.count {
            let written = bytes.withUnsafeBytes { write(input.fileDescriptor, $0.baseAddress! + offset, $0.count - offset) }
            if written < 0 {
                if errno == EINTR { continue }
                throw CheckerError("checker closed its input")
            }
            offset += written
        }
    }

    // Plain read(2) returns as soon as one reply is available. FileHandle may wait for a full buffer.
    private func line() throws -> [UInt8]? {
        var scanned = 0
        while true {
            if let end = pending[scanned...].firstIndex(of: 0x0A) {
                let line = Array(pending[..<end])
                pending.removeSubrange(...end)
                return line
            }
            scanned = pending.count
            var chunk = [UInt8](repeating: 0, count: 1 << 16)
            let count = chunk.withUnsafeMutableBytes { read(output.fileDescriptor, $0.baseAddress, $0.count) }
            if count < 0 {
                if errno == EINTR { continue }
                throw CheckerError("cannot read from the checker")
            }
            if count == 0 { return nil }
            pending.append(contentsOf: chunk[..<count])
        }
    }

    fileprivate func receive() throws -> WireMessage {
        guard let line = try line() else { throw CheckerError("checker exited without a report") }
        do {
            return try JSONDecoder().decode(WireMessage.self, from: Data(line))
        } catch {
            throw CheckerError("malformed checker message: \(error)")
        }
    }

    /// Close the request channel and require a successful exit.
    func finish() throws {
        try? input.close()
        process.waitUntilExit()
        guard process.terminationReason == .exit, process.terminationStatus == 0 else {
            throw CheckerError("checker exited with \(process.terminationStatus)")
        }
    }

    func stop() {
        let running = process.isRunning
        if running { kill(process.processIdentifier, SIGKILL) }
        // Close the channels before waiting. On Linux, Foundation reports an exit only after the children
        // of the checker have ended as well, and a child may be waiting for more input.
        try? input.close()
        try? output.close()
        if running { process.waitUntilExit() }
    }
}

final class Session<State> {
    private let model: Model<State>
    private let options: Options
    private let properties: [Property<State>]
    private let lookup: (State, Int) throws -> Int
    private var states: [State] = []
    private var formulas: [Formula<State>] = []
    private var nodes: [WireNode] = []
    private var nodeIDs: [ObjectIdentifier: Int] = [:]
    // Rows name an action with its truth values by number, and likewise a state.
    private var stateKinds: [[Int]: Int] = [:]
    private var actionKinds: [ActionKind: Int] = [:]
    private var added = WireDefinitions()
    private var body: [UInt8] = []
    private var failure: (row: Int, error: Error)?

    init(model: Model<State>, options: Options, properties: [Property<State>]) {
        self.model = model
        self.options = options
        self.properties = properties
        lookup = model.table()
    }

    private func intern(_ state: State) throws -> Int {
        let id = try lookup(state, states.count)
        if id == states.count { states.append(state) }
        return id
    }

    private func visit(_ formula: Formula<State>?) throws -> Int {
        guard let formula else { return 0 }
        if let id = nodeIDs[ObjectIdentifier(formula)] { return id }
        if formula.stateTest != nil || formula.stepTest != nil, formula.name.isEmpty {
            throw ModelError("nonempty atom name required")
        }
        let left = try visit(formula.left)
        let right = try visit(formula.right)
        let id = nodes.count
        nodeIDs[ObjectIdentifier(formula)] = id
        formulas.append(formula)
        nodes.append(WireNode(op: formula.op, name: formula.name, left: left, right: right))
        return id
    }

    private func request() throws -> WireRequest {
        guard !model.initial.isEmpty else { throw ModelError("no initial states") }
        guard !properties.isEmpty, Set(properties.map(\.name)).count == properties.count else {
            throw ModelError("supply distinct named properties")
        }
        let bounds = [
            "states": options.limits.states,
            "edges": options.limits.edges,
            "depth": options.limits.depth,
            "product_nodes": options.limits.productNodes,
            "product_edges": options.limits.productEdges,
        ]
        guard bounds.values.allSatisfy({ $0 >= 0 }) else { throw ModelError("invalid limit") }
        var queries: [WireQuery] = []
        for property in properties {
            try property.validate()
            let root = try visit(property.formula)
            let fair = try property.fair.map { WireAssumption(id: try visit($0.taken), strong: $0.isStrong) }
            queries.append(WireQuery(kind: property.kind.rawValue, root: root, fair: fair))
        }
        return WireRequest(
            version: version,
            mode: options.mode.rawValue,
            initial: try model.initial.map(intern),
            limits: bounds.filter { $0.value != 0 },
            nodes: nodes,
            queries: queries)
    }

    private func number(state truth: [Int]) -> Int {
        if let known = stateKinds[truth] { return known }
        let kind = stateKinds.count
        stateKinds[truth] = kind
        added.states.append(truth)
        return kind
    }

    private func number(action: ActionKind) -> Int {
        if let known = actionKinds[action] { return known }
        let kind = actionKinds.count
        actionKinds[action] = kind
        added.actions.append(action)
        return kind
    }

    // Appends the row of one state to the current block.
    private func expand(_ source: State) throws {
        var labels: [Int] = []
        for (id, formula) in formulas.enumerated() {
            if let test = formula.stateTest, try test(source) { labels.append(id) }
        }
        let row = try model.row(source)
        append(number(state: labels), to: &body)
        append(row.count, to: &body)
        for (action, target) in row {
            var truth: [Int] = []
            for (id, formula) in formulas.enumerated() {
                if let test = formula.stepTest, try test(source, action, target) { truth.append(id) }
            }
            append(number(action: ActionKind(name: action, truth: truth)), to: &body)
            append(try intern(target), to: &body)
        }
    }

    /// Rows of `first` and of the known states after it, at most `count`.
    private func rows(from first: Int, count: Int) throws -> [UInt8] {
        body.removeAll(keepingCapacity: true)
        var sent = 0
        while sent < count, first + sent < states.count, body.count < blockBytes {
            let row = first + sent
            if let failure, failure.row == row {
                if sent == 0 { throw failure.error }
                break
            }
            let end = body.count
            do {
                try expand(states[row])
            } catch {
                if sent == 0 { throw error }
                // Only propagate this failure if the search reaches its row.
                failure = (row, error)
                body.removeSubrange(end...)
                break
            }
            sent += 1
        }
        let kinds = added.states.isEmpty && added.actions.isEmpty ? [] : try json(added)
        added = WireDefinitions()
        var block: [UInt8] = []
        block.reserveCapacity(12 + kinds.count + body.count)
        append(sent, to: &block)
        append(kinds.count, to: &block)
        append(body.count / 4, to: &block)
        block += kinds
        block += body
        return block
    }

    func run() throws -> Report<State> {
        let first = try json(request()) + [0x0A]
        let engine = try Engine(options.engine ?? options.backend.executable)
        defer { engine.stop() }
        try engine.send(first)
        while true {
            let message = try engine.receive()
            guard message.version == version else { throw CheckerError("protocol mismatch") }
            guard let first = message.expand else {
                try engine.finish()
                return try decode(message)
            }
            guard let count = message.count, count > 0, states.indices.contains(first) else {
                throw CheckerError("invalid request for \(message.count ?? 0) states from \(first)")
            }
            try engine.send(try rows(from: first, count: count))
        }
    }

    private func state(_ id: Int) throws -> State {
        guard states.indices.contains(id) else { throw CheckerError("unknown state in trace") }
        return states[id]
    }

    private func decode(_ message: WireMessage) throws -> Report<State> {
        guard message.backend == options.backend.rawValue, let wire = message.results, wire.count == properties.count
        else { throw CheckerError("wrong backend or result count") }
        var stats: Stats?
        if let graph = message.complete {
            guard graph.states == states.count, graph.edges >= graph.states, graph.depth >= 0, graph.depth < graph.states
            else { throw CheckerError("invalid graph statistics") }
            stats = Stats(states: graph.states, edges: graph.edges, depth: graph.depth)
        }
        var results: [PropertyResult<State>] = []
        for (property, answer) in zip(properties, wire) {
            guard let verdict = Verdict(rawValue: answer.verdict) else {
                throw CheckerError("unknown verdict \(answer.verdict)")
            }
            var trace: Trace<State>?
            if let path = answer.trace {
                let hops = { (path: [WireHop]) in
                    try path.map { Hop(slot: $0.slot, action: $0.action, to: try self.state($0.to)) }
                }
                let decoded = Trace(start: try state(path.start), prefix: try hops(path.prefix), cycle: try hops(path.cycle))
                // An LTL violation repeats. A CTL* violation names a failing initial state, and under
                // fairness it may add a fair path that repeats.
                let repeats = !decoded.cycle.isEmpty
                let valid: Bool
                switch property.kind {
                case .ltl: valid = repeats
                case .ctlstar: valid = repeats ? !property.fair.isEmpty : decoded.prefix.isEmpty
                case .invariant, .reach, .recover: valid = !repeats
                }
                guard valid else { throw CheckerError("invalid trace shape") }
                if let failure = try model.replayFailure(decoded, mode: options.mode) {
                    throw CheckerError("trace for \(property.name) does not replay: \(failure)")
                }
                trace = decoded
            }
            let reason = answer.reason ?? ""
            if verdict == .inconclusive {
                guard trace == nil, !reason.isEmpty else { throw CheckerError("invalid inconclusive result") }
            } else {
                let expected: Verdict =
                    property.kind == .reach
                    ? (trace == nil ? .unreachable : .witness)
                    : (trace == nil ? .verified : .violated)
                guard stats != nil, verdict == expected else { throw CheckerError("invalid verdict") }
            }
            results.append(PropertyResult(name: property.name, verdict: verdict, reason: reason, trace: trace))
        }
        return Report(backend: options.backend, mode: options.mode, complete: stats, results: results)
    }
}
