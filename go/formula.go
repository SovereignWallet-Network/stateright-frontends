package stateright

// Formula is an immutable LTL or CTL* expression. Reusing a subexpression shares its
// evaluation. Two independently constructed atoms may have the same label.
type Formula[S any] struct{ root *expr[S] }

type expr[S any] struct {
	op, name    string
	state       func(S) bool
	step        func(S, string, S) bool
	left, right *expr[S]
}

// Atom evaluates p at the source of the current transition, including stutters.
func Atom[S any](name string, p func(S) bool) Formula[S] {
	return Formula[S]{&expr[S]{op: "state", name: name, state: p}}
}

// Step matches real transitions only. An explicit self-loop is a real transition.
func Step[S any](name string, p func(S, string, S) bool) Formula[S] {
	return Formula[S]{&expr[S]{op: "step", name: name, step: p}}
}

func (f Formula[S]) unary(op string) Formula[S] {
	return Formula[S]{&expr[S]{op: op, left: f.root}}
}
func (f Formula[S]) binary(op string, b Formula[S]) Formula[S] {
	return Formula[S]{&expr[S]{op: op, left: f.root, right: b.root}}
}

func (f Formula[S]) Not() Formula[S]                   { return f.unary("not") }
func (f Formula[S]) Next() Formula[S]                  { return f.unary("next") }
func (f Formula[S]) Always() Formula[S]                { return f.unary("always") }
func (f Formula[S]) Eventually() Formula[S]            { return f.unary("eventually") }
func (f Formula[S]) And(b Formula[S]) Formula[S]       { return f.binary("and", b) }
func (f Formula[S]) Or(b Formula[S]) Formula[S]        { return f.binary("or", b) }
func (f Formula[S]) Implies(b Formula[S]) Formula[S]   { return f.binary("implies", b) }
func (f Formula[S]) Until(b Formula[S]) Formula[S]     { return f.binary("until", b) }
func (f Formula[S]) WeakUntil(b Formula[S]) Formula[S] { return f.binary("weak_until", b) }
func (f Formula[S]) Release(b Formula[S]) Formula[S]   { return f.binary("release", b) }

// LeadsTo expresses G(f -> F b). The response may already hold.
func (f Formula[S]) LeadsTo(b Formula[S]) Formula[S] { return f.binary("leads_to", b) }

// Exists lifts a path formula into a CTL* state formula by asking whether
// some path from the current state satisfies it.
func (f Formula[S]) Exists() Formula[S] { return f.unary("exists") }

// ForAll asks whether every path from the current state satisfies f.
func (f Formula[S]) ForAll() Formula[S] { return f.unary("forall") }

// Fairness applies only to the LTL property it accompanies. Enabledness is
// derived from the real outgoing transitions matching the predicate.
type Fairness[S any] struct {
	taken  Formula[S]
	strong bool
}

// Weak requires continuously enabled steps in the class to make progress.
func Weak[S any](name string, taken func(S, string, S) bool) Fairness[S] {
	return Fairness[S]{taken: Step(name, taken)}
}

// Strong also requires progress for steps enabled infinitely often.
func Strong[S any](name string, taken func(S, string, S) bool) Fairness[S] {
	return Fairness[S]{taken: Step(name, taken), strong: true}
}

// Property is a named query on the reachable graph.
type Property[S any] struct {
	kind, name string
	formula    Formula[S]
	fair       []Fairness[S]
}

// Invariant asks whether p holds in every reachable state, including initials.
func Invariant[S any](name string, p func(S) bool) Property[S] {
	return Property[S]{kind: "invariant", name: name, formula: Atom(name, p)}
}

// Reachable asks whether any reachable state satisfies p.
func Reachable[S any](name string, p func(S) bool) Property[S] {
	return Property[S]{kind: "reach", name: name, formula: Atom(name, p)}
}

// LTL checks every infinite execution satisfying the supplied assumptions.
func LTL[S any](name string, f Formula[S], fair ...Fairness[S]) Property[S] {
	return Property[S]{kind: "ltl", name: name, formula: f, fair: fair}
}

// CTLStar checks a state formula at all initial states. Quantify paths with
// Exists or ForAll. Use state atoms only. Every quantifier ranges over the
// paths that satisfy all the fairness assumptions. With assumptions, a
// violation may carry a fair path that refutes a universal claim.
func CTLStar[S any](name string, f Formula[S], fair ...Fairness[S]) Property[S] {
	return Property[S]{kind: "ctlstar", name: name, formula: f, fair: fair}
}

// AlwaysReachable asks whether every reachable state has some path to p
// (CTL AG EF p). Both engines report a finite prefix to a trap on violation.
func AlwaysReachable[S any](name string, p func(S) bool) Property[S] {
	return Property[S]{kind: "recover", name: name, formula: Atom(name, p)}
}

// A liveness violation always has a cycle. A fair CTL* violation may include a
// path as evidence. Other violations and witnesses end in a state.
func (p Property[S]) cycleAllowed(present bool) bool {
	if p.kind == "ctlstar" && len(p.fair) > 0 {
		return true
	}
	return present == (p.kind == "ltl")
}
