/// An immutable temporal expression. Each distinct object is compiled once, by identity.
public final class Formula<State> {
    let op: String
    let name: String
    let left: Formula?
    let right: Formula?
    let stateTest: ((State) throws -> Bool)?
    let stepTest: ((State, String, State) throws -> Bool)?
    let hasStep: Bool
    let quantified: Bool
    let path: Bool

    private init(
        _ op: String,
        name: String = "",
        left: Formula? = nil,
        right: Formula? = nil,
        stateTest: ((State) throws -> Bool)? = nil,
        stepTest: ((State, String, State) throws -> Bool)? = nil
    ) {
        self.op = op
        self.name = name
        self.left = left
        self.right = right
        self.stateTest = stateTest
        self.stepTest = stepTest
        hasStep = stepTest != nil || left?.hasStep == true || right?.hasStep == true
        quantified = op == "exists" || op == "forall" || left?.quantified == true || right?.quantified == true
        // Boolean combinations propagate unbound path operators. A quantifier binds its operand.
        switch op {
        case "state", "step", "exists", "forall": path = false
        case "not": path = left?.path == true
        case "and", "or", "implies": path = left?.path == true || right?.path == true
        default: path = true
        }
    }

    /// A predicate on one state.
    public static func atom(_ name: String, _ test: @escaping (State) throws -> Bool) -> Formula {
        Formula("state", name: name, stateTest: test)
    }

    /// A predicate on one real transition: source, action and target.
    public static func step(
        _ name: String,
        _ test: @escaping (_ from: State, _ action: String, _ to: State) throws -> Bool
    ) -> Formula {
        Formula("step", name: name, stepTest: test)
    }

    public func next() -> Formula { Formula("next", left: self) }

    public func always() -> Formula { Formula("always", left: self) }

    public func eventually() -> Formula { Formula("eventually", left: self) }

    /// Some path from the current state satisfies this formula.
    public func exists() -> Formula { Formula("exists", left: self) }

    /// Every path from the current state satisfies this formula.
    public func forAll() -> Formula { Formula("forall", left: self) }

    public func implies(_ other: Formula) -> Formula { Formula("implies", left: self, right: other) }

    public func until(_ other: Formula) -> Formula { Formula("until", left: self, right: other) }

    public func weakUntil(_ other: Formula) -> Formula { Formula("weak_until", left: self, right: other) }

    public func release(_ other: Formula) -> Formula { Formula("release", left: self, right: other) }

    /// G(self → F other).
    public func leadsTo(_ other: Formula) -> Formula { Formula("leads_to", left: self, right: other) }

    public static prefix func ! (formula: Formula) -> Formula { Formula("not", left: formula) }

    public static func && (left: Formula, right: Formula) -> Formula { Formula("and", left: left, right: right) }

    public static func || (left: Formula, right: Formula) -> Formula { Formula("or", left: left, right: right) }
}

/// A fairness assumption on one class of real transitions.
public struct Fairness<State> {
    let taken: Formula<State>
    let isStrong: Bool

    /// The class is taken infinitely often if it is eventually continuously enabled.
    public static func weak(_ step: Formula<State>) -> Fairness { Fairness(taken: step, isStrong: false) }

    /// The class is taken infinitely often if it is enabled infinitely often.
    public static func strong(_ step: Formula<State>) -> Fairness { Fairness(taken: step, isStrong: true) }
}

/// One named query. Fairness assumptions apply to this query only.
public struct Property<State> {
    enum Kind: String {
        case invariant, reach, recover, ltl, ctlstar
    }

    public let name: String
    let kind: Kind
    let formula: Formula<State>
    let fair: [Fairness<State>]

    /// The predicate holds in every reachable state.
    public static func invariant(_ name: String, _ test: @escaping (State) throws -> Bool) -> Property {
        Property(name: name, kind: .invariant, formula: .atom(name, test), fair: [])
    }

    /// Some reachable state satisfies the predicate.
    public static func reachable(_ name: String, _ test: @escaping (State) throws -> Bool) -> Property {
        Property(name: name, kind: .reach, formula: .atom(name, test), fair: [])
    }

    /// From every reachable state, some path reaches the predicate. This is AG EF.
    public static func alwaysReachable(_ name: String, _ test: @escaping (State) throws -> Bool) -> Property {
        Property(name: name, kind: .recover, formula: .atom(name, test), fair: [])
    }

    /// Every path satisfies the formula under the given fairness assumptions.
    public static func ltl(_ name: String, _ formula: Formula<State>, _ fair: Fairness<State>...) -> Property {
        Property(name: name, kind: .ltl, formula: formula, fair: fair)
    }

    /// Check a CTL* state formula at every initial state. Every path quantifier ranges over the paths
    /// that satisfy all the fairness assumptions.
    public static func ctlStar(_ name: String, _ formula: Formula<State>, _ fair: Fairness<State>...) -> Property {
        Property(name: name, kind: .ctlstar, formula: formula, fair: fair)
    }

    // Constructors do not throw, so that a batch reads as one array literal. `check` reports misuse.
    func validate() throws {
        guard !name.isEmpty else { throw ModelError("nonempty property name required") }
        guard fair.allSatisfy({ $0.taken.op == "step" }) else { throw ModelError("fairness requires a step atom") }
        if kind == .ctlstar {
            guard !formula.hasStep else { throw ModelError("CTL* requires state atoms") }
            guard !formula.path else { throw ModelError("CTL* paths require exists() or forAll()") }
        } else if formula.quantified {
            throw ModelError("path quantifiers require ctlStar()")
        }
    }
}
