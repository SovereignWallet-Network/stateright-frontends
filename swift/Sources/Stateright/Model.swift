#if !(os(macOS) || os(Linux))
#error("Stateright starts a checker process, which is possible only on macOS and Linux.")
#endif

/// The checker process that answers a batch of queries. The raw value is the reported identifier.
public enum Backend: String, CaseIterable, Sendable {
    case tl = "stateright-tl"
    case upstream = "stateright"
    case both = "both"

    /// The executable looked up on PATH when `Options.engine` is nil.
    public var executable: String {
        switch self {
        case .tl: return "stateright-engine"
        case .upstream: return "stateright-upstream"
        case .both: return "stateright-both"
        }
    }
}

/// How dead ends are completed. Terminal adds one stutter at a dead end, Tlc at every state.
public enum Mode: String, CaseIterable, Sendable {
    case terminal = "Terminal"
    case tlc = "Tlc"
}

public enum Verdict: String, Sendable {
    case verified = "Verified"
    case violated = "Violated"
    case witness = "Witness"
    case unreachable = "Unreachable"
    case inconclusive = "Inconclusive"
}

/// Exploration bounds. Zero leaves a bound unrestricted. The product bounds apply to Stateright-TL.
public struct Limits: Equatable, Sendable {
    public var states: Int
    public var edges: Int
    public var depth: Int
    public var productNodes: Int
    public var productEdges: Int

    public init(states: Int = 0, edges: Int = 0, depth: Int = 0, productNodes: Int = 0, productEdges: Int = 0) {
        self.states = states
        self.edges = edges
        self.depth = depth
        self.productNodes = productNodes
        self.productEdges = productEdges
    }
}

public struct Options: Sendable {
    public var backend: Backend
    public var mode: Mode
    public var limits: Limits
    /// Path or name of the checker executable. Nil selects the backend's executable on PATH.
    public var engine: String?

    public init(backend: Backend = .tl, mode: Mode = .terminal, limits: Limits = Limits(), engine: String? = nil) {
        self.backend = backend
        self.mode = mode
        self.limits = limits
        self.engine = engine
    }
}

/// One labelled step to a successor. Write it as `("deliver", next)`.
public typealias Transition<State> = (action: String, to: State)

/// One step of a trace. `slot` is the index in the source row, or −1 for a synthetic stutter.
public struct Hop<State> {
    public var slot: Int
    public var action: String
    public var to: State

    public init(slot: Int, action: String, to: State) {
        self.slot = slot
        self.action = action
        self.to = to
    }
}

public struct Trace<State> {
    public var start: State
    public var prefix: [Hop<State>]
    public var cycle: [Hop<State>]

    public init(start: State, prefix: [Hop<State>], cycle: [Hop<State>]) {
        self.start = start
        self.prefix = prefix
        self.cycle = cycle
    }
}

extension Hop: Equatable where State: Equatable {}
extension Trace: Equatable where State: Equatable {}

/// The answer to one property. Named to leave `Swift.Result` alone.
public struct PropertyResult<State> {
    public let name: String
    public let verdict: Verdict
    public let reason: String
    public let trace: Trace<State>?
}

public struct Stats: Equatable, Sendable {
    public let states: Int
    public let edges: Int
    public let depth: Int

    public init(states: Int, edges: Int, depth: Int) {
        self.states = states
        self.edges = edges
        self.depth = depth
    }
}

/// Results in property order. A nil `complete` indicates partial exploration.
public struct Report<State> {
    public let backend: Backend
    public let mode: Mode
    public let complete: Stats?
    public let results: [PropertyResult<State>]
}

/// Checker startup, execution or protocol failure. No claim was established.
public struct CheckerError: Error, CustomStringConvertible {
    public let description: String

    init(_ description: String) { self.description = description }
}

/// An invalid model, property or option supplied by the caller.
public struct ModelError: Error, CustomStringConvertible {
    public let description: String

    init(_ description: String) { self.description = description }
}

/// Why a trace is not an execution of the model.
public enum ReplayError: Error, Equatable {
    case invalidStart
    case invalidActionOrSlot
    case illegalStutter
    case wrongTarget
    case openCycle
}

/// A finite transition system over immutable snapshots. One snapshot is kept per reachable key.
/// All callbacks run on the calling thread and must return the same rows when asked again.
public struct Model<State> {
    let initial: [State]
    let next: (State) throws -> [Transition<State>]
    let same: (State, State) throws -> Bool
    // Each call returns a fresh table that maps a state to its identifier, or to `fresh` when unseen.
    // The key type stays inside the closure, so it is hashed exactly and never type-erased.
    let table: () -> (State, Int) throws -> Int

    /// - Parameters:
    ///   - initial: One or more initial states.
    ///   - key: Maps a snapshot to a value with stable equality and hashing.
    ///   - next: Ordered successors. An empty row is a dead end. A thrown error aborts the check.
    public init<Key: Hashable>(
        initial: [State],
        key: @escaping (State) -> Key,
        next: @escaping (State) throws -> [Transition<State>]
    ) {
        func identify(_ state: State) throws -> Key {
            let value = key(state)
            guard value == value else { throw ModelError("state key is not equal to itself") }
            return value
        }
        self.initial = initial
        self.next = next
        same = { try identify($0) == identify($1) }
        table = {
            var ids: [Key: Int] = [:]
            return { state, fresh in
                let value = try identify(state)
                if let id = ids[value] { return id }
                ids[value] = fresh
                return fresh
            }
        }
    }

    func row(_ state: State) throws -> [Transition<State>] {
        let row = try next(state)
        guard row.allSatisfy({ !$0.action.isEmpty }) else { throw ModelError("empty action name") }
        return row
    }

    /// Re-run a trace against this model. Throws a `ReplayError` for the wrong initial state, action,
    /// slot or target, an illegal stutter and an open cycle. Replay checks an execution, not a
    /// temporal property.
    public func replay(_ trace: Trace<State>, mode: Mode = .terminal) throws {
        if let failure = try replayFailure(trace, mode: mode) { throw failure }
    }

    // Returns the failure instead of throwing it, so that an error from a callback stays distinct.
    func replayFailure(_ trace: Trace<State>, mode: Mode) throws -> ReplayError? {
        guard var state = try initial.first(where: { try same($0, trace.start) }) else { return .invalidStart }
        for (hops, closes) in [(trace.prefix, false), (trace.cycle, true)] {
            let entry = state
            for hop in hops {
                let row = try self.row(state)
                if hop.slot == -1 {
                    guard hop.action.isEmpty, mode == .tlc || row.isEmpty else { return .illegalStutter }
                } else if row.indices.contains(hop.slot), row[hop.slot].action == hop.action {
                    state = row[hop.slot].to
                } else {
                    return .invalidActionOrSlot
                }
                guard try same(state, hop.to) else { return .wrongTarget }
            }
            if closes {
                guard try same(state, entry) else { return .openCycle }
            }
        }
        return nil
    }

    /// Start one checker process and answer all properties in a single batch.
    ///
    /// Throws `CheckerError` when the checker fails or breaks the protocol, `ModelError` for invalid
    /// input, and rethrows any error from a callback unchanged.
    public func check(_ properties: [Property<State>], options: Options = Options()) throws -> Report<State> {
        try Session(model: self, options: options, properties: properties).run()
    }
}

extension Model where State: Hashable {
    /// A model whose states are their own keys.
    public init(initial: [State], next: @escaping (State) throws -> [Transition<State>]) {
        self.init(initial: initial, key: { $0 }, next: next)
    }
}
