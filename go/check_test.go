package stateright_test

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"testing"
	"time"

	sr "github.com/ANRGUSC/stateright-frontends/go"
)

type edge = sr.Transition[int]

func machine(rows ...[]edge) sr.Model[int] {
	return sr.Model[int]{Initial: []int{0}, Next: func(s int) ([]edge, error) { return rows[s], nil }}
}

func check(t *testing.T, m sr.Model[int], opt sr.Options, ps ...sr.Property[int]) *sr.Report[int] {
	t.Helper()
	if opt.Engine == "" && os.Getenv("SR_ENGINE") == "" {
		opt.Engine = filepath.Join("..", "engine", "target", "release", "stateright-engine")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	r, err := sr.Check(ctx, m, opt, ps...)
	if err != nil {
		t.Fatal(err)
	}
	for _, x := range r.Results {
		if x.Trace != nil {
			b, err := json.Marshal(x.Trace)
			if err != nil {
				t.Fatal(err)
			}
			var tr sr.Trace[int]
			if err := json.Unmarshal(b, &tr); err != nil {
				t.Fatal(err)
			}
			if err := m.Replay(r.Mode, tr); err != nil {
				t.Fatalf("%s replay: %v", x.Name, err)
			}
		}
	}
	return r
}

func expect(t *testing.T, r *sr.Report[int], vs ...sr.Verdict) {
	t.Helper()
	if len(r.Results) != len(vs) {
		t.Fatalf("got %d results", len(r.Results))
	}
	for i, v := range vs {
		if x := r.Results[i]; x.Verdict != v {
			t.Errorf("%s got %s %s, want %s", x.Name, x.Verdict, x.Reason, v)
		}
	}
}

func TestGraphAndReplay(t *testing.T) {
	m := machine([]edge{{Action: "advance", To: 1}, {Action: "advance", To: 2}}, nil, nil)
	m.Initial = []int{0, 0, 1}
	r := check(t, m, sr.Options{},
		sr.Invariant("no 2", func(v int) bool { return v != 2 }),
		sr.Reachable("starts at 1", func(v int) bool { return v == 1 }),
		sr.Reachable("missing", func(v int) bool { return v == 3 }),
		sr.Invariant("nonnegative", func(v int) bool { return v >= 0 }))
	expect(t, r, sr.Violated, sr.Witness, sr.Unreachable, sr.Verified)
	if g := r.Complete; g == nil || g.States != 3 || g.Depth != 1 || g.Edges != 4 {
		t.Fatal(g)
	}
	if tr := r.Results[1].Trace; tr.Start != 1 || len(tr.Prefix) != 0 {
		t.Fatal(tr)
	}
	tr := r.Results[0].Trace
	if len(tr.Prefix) != 1 || tr.Prefix[0].Slot != 1 || tr.Prefix[0].To != 2 {
		t.Fatal(tr)
	}
	tr.Prefix[0].Slot = 0
	if m.Replay(r.Mode, *tr) == nil {
		t.Fatal("accepted wrong target")
	}
	if m.Replay(r.Mode, sr.Trace[int]{Cycle: []sr.Hop[int]{{Action: "advance", Slot: 1, To: 2}}}) == nil {
		t.Fatal("accepted open cycle")
	}
}

func TestFairness(t *testing.T) {
	// Service is enabled every other step along the losing cycle.
	m := machine([]edge{{Action: "pass", To: 1}, {Action: "serve", To: 2}}, []edge{{Action: "back", To: 0}}, nil)
	service := func(_ int, a string, _ int) bool { return a == "serve" }
	p := sr.Atom("done", func(v int) bool { return v == 2 }).Eventually()
	r := check(t, m, sr.Options{},
		sr.LTL("weak", p, sr.Weak("service", service)),
		sr.LTL("strong", p, sr.Strong("service", service)),
		sr.LTL("none", p))
	expect(t, r, sr.Violated, sr.Verified, sr.Violated)
	if len(r.Results[0].Trace.Cycle) < 2 {
		t.Fatal("missing cycle")
	}
}

func TestOperatorsAndStuttering(t *testing.T) {
	m := machine([]edge{{Action: "advance", To: 1}}, nil)
	p := sr.Atom("same name", func(v int) bool { return v == 0 })
	q := sr.Atom("same name", func(v int) bool { return v == 1 })
	a := sr.Step("action", func(s int, a string, to int) bool { return s == 0 && a == "advance" && to == 1 })
	tests := []sr.Property[int]{
		sr.LTL("boolean", p.And(q.Not()).And(q.Or(p))),
		sr.LTL("until", p.Until(q)),
		sr.LTL("release", q.Release(p.Or(q))),
		sr.LTL("weak until", p.WeakUntil(q)),
		sr.LTL("step", a.And(a.Not().Next())),
		sr.LTL("next", q.Next()),
		sr.LTL("progress", p.LeadsTo(q)),
		sr.LTL("relation", a.Implies(q.Next()).Always()),
		sr.LTL("real steps only", a.Always()),
		sr.LTL("stable", q.Always().Eventually()),
	}
	r := check(t, m, sr.Options{}, tests...)
	if r.Backend == "stateright" {
		// Unsupported formulas must not borrow the TL backend or silently pass.
		u := sr.Inconclusive
		expect(t, r, u, u, u, u, u, u, sr.Verified, u, u, sr.Verified)
	} else {
		expect(t, r, sr.Verified, sr.Verified, sr.Verified, sr.Verified, sr.Verified, sr.Verified, sr.Verified, sr.Verified, sr.Violated, sr.Verified)
		if r.Results[8].Trace.Cycle[0].Slot != -1 {
			t.Fatal("missing synthetic stutter")
		}
	}
	tlc := check(t, m, sr.Options{Mode: sr.TLC},
		tests[6], sr.LTL("fair", p.LeadsTo(q), sr.Weak("work", func(int, string, int) bool { return true })))
	expect(t, tlc, sr.Violated, sr.Verified)
	if m.Replay(sr.Terminal, *tlc.Results[0].Trace) == nil {
		t.Fatal("nonterminal stutter")
	}
}

func TestLimits(t *testing.T) {
	m := machine([]edge{{Action: "go", To: 1}}, []edge{{Action: "go", To: 2}}, nil)
	end := func(v int) bool { return v == 2 }
	for reason, limit := range map[string]sr.Limits{"States": {States: 2}, "Edges": {Edges: 2}, "Depth": {Depth: 1}, "Product": {ProductNodes: 1}} {
		t.Run(reason, func(t *testing.T) {
			r := check(t, m, sr.Options{Limits: limit}, sr.LTL("live", sr.Atom("end", end).Eventually()), sr.Reachable("reach", end))
			if reason == "Product" && r.Backend == "stateright" {
				// Upstream does not construct an LTL product.
				expect(t, r, sr.Verified, sr.Witness)
				return
			}
			if reason == "Product" {
				expect(t, r, sr.Inconclusive, sr.Witness)
			} else {
				expect(t, r, sr.Inconclusive, sr.Inconclusive)
				if r.Complete != nil {
					t.Fatal("partial graph reported complete")
				}
			}
			if r.Results[0].Reason != reason {
				t.Fatal(r.Results[0])
			}
		})
	}
}

func TestErrors(t *testing.T) {
	if os.Getenv("SR_ENGINE") == "" {
		t.Setenv("SR_ENGINE", "../engine/target/release/stateright-engine")
	}
	ctx := context.Background()
	m := machine(nil)
	p := sr.Invariant("ok", func(int) bool { return true })
	for _, ps := range [][]sr.Property[int]{nil, {p, p}, {sr.LTL("empty", sr.Formula[int]{})}, {sr.Invariant[int]("nil", nil)}} {
		if r, err := sr.Check(ctx, m, sr.Options{}, ps...); err == nil || r != nil {
			t.Fatal("invalid query succeeded")
		}
	}
	cancelled, cancel := context.WithCancel(ctx)
	cancel()
	if _, err := sr.Check(cancelled, m, sr.Options{}, p); !errors.Is(err, context.Canceled) {
		t.Fatal(err)
	}
	bad := errors.New("failed transition")
	m.Next = func(int) ([]edge, error) { return nil, bad }
	if r, err := sr.Check(ctx, m, sr.Options{}, p); !errors.Is(err, bad) || r != nil {
		t.Fatalf("callback failed: %v %v", r, err)
	}
}

// A block may reach past the state where a limit stops the search. An error
// there must not replace the answer, whatever the block size.
func TestErrorBeyondLimit(t *testing.T) {
	bad := errors.New("failed transition")
	m := sr.Model[int]{Initial: []int{0}, Next: func(s int) ([]edge, error) {
		if s == 6 {
			return nil, bad
		}
		return []edge{{Action: fmt.Sprint("go ", s), To: s + 1}, {Action: "stay", To: s}}, nil
	}}
	p := sr.Invariant("ok", func(int) bool { return true })
	engine := os.Getenv("SR_ENGINE")
	if engine == "" {
		engine = "../engine/target/release/stateright-engine"
	}
	for _, size := range []string{"1", "2", "3", "4096"} {
		t.Setenv("SR_BATCH", size)
		for _, limit := range []sr.Limits{{States: 5}, {Depth: 5}, {Edges: 11}} {
			expect(t, check(t, m, sr.Options{Limits: limit}, p), sr.Inconclusive)
		}
		if r, err := sr.Check(context.Background(), m, sr.Options{Engine: engine}, p); !errors.Is(err, bad) || r != nil {
			t.Fatalf("block size %s: %v %v", size, r, err)
		}
	}
}

func TestOneTimeFailure(t *testing.T) {
	engine := os.Getenv("SR_ENGINE")
	if engine == "" {
		engine = "../engine/target/release/stateright-engine"
	}
	for _, size := range []string{"1", "4096"} {
		t.Setenv("SR_BATCH", size)
		bad := errors.New("once")
		attempts := 0
		m := sr.Model[int]{Initial: []int{0}, Next: func(s int) ([]edge, error) {
			if s == 2 {
				attempts++
				if attempts == 1 {
					return nil, bad
				}
			}
			if s == 4 {
				return nil, nil
			}
			return []edge{{Action: "step", To: s + 1}}, nil
		}}
		p := sr.Invariant("ok", func(int) bool { return true })
		if r, err := sr.Check(context.Background(), m, sr.Options{Engine: engine}, p); !errors.Is(err, bad) || r != nil || attempts != 1 {
			t.Fatalf("batch %s: %d attempts, %v %v", size, attempts, r, err)
		}
		expect(t, check(t, m, sr.Options{Engine: engine}, p), sr.Verified)
	}
}

func TestStateIdentity(t *testing.T) {
	if os.Getenv("SR_ENGINE") == "" {
		t.Setenv("SR_ENGINE", "../engine/target/release/stateright-engine")
	}
	ctx := context.Background()
	p := sr.Invariant("ok", func([]int) bool { return true })
	m := sr.Model[[]int]{Initial: [][]int{{0}, {0}}, Next: func([]int) ([]sr.Transition[[]int], error) { return nil, nil }}
	if _, err := sr.Check(ctx, m, sr.Options{}, p); err == nil {
		t.Fatal("missing key accepted")
	}
	m.Key = func(x []int) string { return fmt.Sprint(x) }
	r, err := sr.Check(ctx, m, sr.Options{}, p)
	if err != nil || r.Complete.States != 1 || r.Results[0].Verdict != sr.Verified {
		t.Fatal(r, err)
	}
	f := sr.Model[float64]{Initial: []float64{math.NaN()}, Next: func(float64) ([]sr.Transition[float64], error) { return nil, nil }}
	if _, err := sr.Check(ctx, f, sr.Options{}, sr.Invariant("p", func(float64) bool { return true })); err == nil {
		t.Fatal("NaN identity accepted")
	}
}

// Exhaust every directed graph on two vertices. For target 1 and initial 0,
// F target holds exactly when 0 has only the edge to 1. The other cases admit
// either an explicit self-loop or an implicit dead-end stutter at 0.
func TestTwoStateGraphs(t *testing.T) {
	for mask := 0; mask < 16; mask++ {
		var rows [2][]edge
		for i := 0; i < 4; i++ {
			if mask&(1<<i) != 0 {
				rows[i/2] = append(rows[i/2], edge{Action: "step", To: i % 2})
			}
		}
		p := func(s int) bool { return s == 1 }
		r := check(t, machine(rows[:]...), sr.Options{},
			sr.LTL("eventual", sr.Atom("target", p).Eventually()), sr.Reachable("reach", p))
		live, reach := sr.Violated, sr.Unreachable
		if mask&3 == 2 {
			live = sr.Verified
		}
		if mask&2 != 0 {
			reach = sr.Witness
		}
		expect(t, r, live, reach)
	}
}

func TestCTLStar(t *testing.T) {
	// The initial choice commits to a single outcome. Each outcome is
	// possible, but no execution can reach both of them.
	m := machine([]edge{{Action: "left", To: 1}, {Action: "right", To: 2}}, nil, nil)
	left := sr.Atom("left", func(s int) bool { return s == 1 }).Eventually()
	right := sr.Atom("right", func(s int) bool { return s == 2 }).Eventually()
	r := check(t, m, sr.Options{},
		sr.CTLStar("both options", left.Exists().And(right.Exists())),
		sr.CTLStar("both on one path", left.And(right).Exists()),
		sr.CTLStar("at least one", left.Or(right).ForAll()),
		sr.CTLStar("always possible", left.Exists().Always().ForAll()),
		sr.Reachable("left reachable", func(s int) bool { return s == 1 }))
	if r.Backend == "stateright" {
		expect(t, r, sr.Inconclusive, sr.Inconclusive, sr.Inconclusive, sr.Inconclusive, sr.Witness)
	} else {
		expect(t, r, sr.Verified, sr.Violated, sr.Verified, sr.Violated, sr.Witness)
	}
}

func TestFairCTLStar(t *testing.T) {
	m := machine([]edge{{Action: "wait", To: 0}, {Action: "recover", To: 1}}, nil)
	took := func(name string) sr.Fairness[int] {
		return sr.Weak(name, func(_ int, a string, _ int) bool { return a == name })
	}
	certain := sr.Atom("done", func(s int) bool { return s == 1 }).Eventually().ForAll()
	r := check(t, m, sr.Options{},
		sr.CTLStar("unfair", certain),
		sr.CTLStar("fair", certain, took("recover")),
		sr.CTLStar("irrelevant", certain, took("wait")))
	if r.Backend == "stateright" {
		expect(t, r, sr.Inconclusive, sr.Inconclusive, sr.Inconclusive)
		return
	}
	expect(t, r, sr.Violated, sr.Verified, sr.Violated)
	if len(r.Results[0].Trace.Cycle) != 0 || len(r.Results[2].Trace.Cycle) == 0 {
		t.Fatal("only the fair violation should carry a path")
	}
}
