package stateright

import (
	"bytes"
	"context"
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"unicode/utf8"
)

const protocol = "stateright/2"

// Formula nodes are transmitted in postorder. Predicate IDs refer to slots in
// this array. Only IDs, action labels and valuations cross the process boundary.
type node struct {
	Op    string `json:"op"`
	Name  string `json:"name"`
	Left  int    `json:"left"`
	Right int    `json:"right"`
}
type assumption struct {
	ID     int  `json:"id"`
	Strong bool `json:"strong"`
}
type query struct {
	Kind string       `json:"kind"`
	Root int          `json:"root"`
	Fair []assumption `json:"fair"`
}
type request struct {
	Version string  `json:"version"`
	Initial []int   `json:"initial"`
	Mode    Mode    `json:"mode"`
	Limits  Limits  `json:"limits"`
	Nodes   []node  `json:"nodes"`
	Queries []query `json:"queries"`
}
type response struct {
	Backend  string        `json:"backend"`
	Version  string        `json:"version"`
	Expand   *int          `json:"expand"`
	Count    int           `json:"count"`
	Complete *Stats        `json:"complete"`
	Results  []Result[int] `json:"results"`
}

type session[S any] struct {
	model  Model[S]
	ids    map[any]int
	states []S
	// Atoms by node ID, in the order used for truth lists.
	onState, onStep []atom[S]
	block           block
	failedRow       int
	failure         error
}
type atom[S any] struct {
	id int
	*expr[S]
}

// Rows name their action and truth values by a kind number. Few kinds occur in a graph.
type actionKind struct {
	Name string `json:"name"`
	True []int  `json:"truth"`
}
type block struct {
	kinds           [2]map[string]uint32 // Of states and of actions.
	states          [][]int              // Kinds the engine has not seen.
	actions         []actionKind
	truth           []int
	key, body, wire []byte
}

// kind numbers the current truth list, combined with a name for actions.
func (b *block) kind(set int, name string) (id uint32, isNew bool) {
	b.key = binary.AppendUvarint(b.key[:0], uint64(len(b.truth)))
	for _, i := range b.truth {
		b.key = binary.AppendUvarint(b.key, uint64(i))
	}
	b.key = append(b.key, name...)
	id, ok := b.kinds[set][string(b.key)]
	if !ok {
		id = uint32(len(b.kinds[set]))
		b.kinds[set][string(b.key)] = id
	}
	return id, !ok
}

func (s *session[S]) intern(v S) (int, error) {
	k, err := s.model.key(v)
	if err != nil {
		return 0, err
	}
	if id, ok := s.ids[k]; ok {
		return id, nil
	}
	id := len(s.states)
	s.ids[k] = id
	s.states = append(s.states, v)
	return id, nil
}

func (s *session[S]) prepare(opt Options, props []Property[S]) (request, error) {
	r := request{Version: protocol, Mode: opt.Mode, Limits: opt.Limits}
	if r.Mode == "" {
		r.Mode = Terminal
	}
	if r.Mode != Terminal && r.Mode != TLC {
		return r, fmt.Errorf("stateright: unknown mode %q", r.Mode)
	}
	if len(s.model.Initial) == 0 || s.model.Next == nil || len(props) == 0 {
		return r, errors.New("stateright: supply initial states, Next and at least one property")
	}
	for _, v := range s.model.Initial {
		id, err := s.intern(v)
		if err != nil {
			return r, err
		}
		r.Initial = append(r.Initial, id)
	}

	seen := make(map[*expr[S]]int)
	var visit func(*expr[S]) (int, error)
	visit = func(e *expr[S]) (int, error) {
		if e == nil {
			return 0, errors.New("stateright: missing formula or fairness predicate")
		}
		if i, ok := seen[e]; ok {
			return i, nil
		}
		n := node{Op: e.op, Name: e.name}
		var err error
		switch e.op {
		case "state", "step":
			if e.name == "" || (e.state == nil && e.step == nil) {
				return 0, errors.New("stateright: atom requires a name and predicate")
			}
		case "not", "next", "always", "eventually", "exists", "forall":
			n.Left, err = visit(e.left)
		default:
			n.Left, err = visit(e.left)
			if err == nil {
				n.Right, err = visit(e.right)
			}
		}
		if err != nil {
			return 0, err
		}
		id := len(r.Nodes)
		seen[e] = id
		r.Nodes = append(r.Nodes, n)
		if e.state != nil {
			s.onState = append(s.onState, atom[S]{id, e})
		}
		if e.step != nil {
			s.onStep = append(s.onStep, atom[S]{id, e})
		}
		return id, nil
	}

	names := map[string]bool{}
	for _, p := range props {
		if p.name == "" || names[p.name] {
			return r, fmt.Errorf("stateright: empty or duplicate property name %q", p.name)
		}
		names[p.name] = true
		id, err := visit(p.formula.root)
		if err != nil {
			return r, err
		}
		q := query{Kind: p.kind, Root: id, Fair: []assumption{}}
		for _, f := range p.fair {
			j, err := visit(f.taken.root)
			if err != nil {
				return r, err
			}
			q.Fair = append(q.Fair, assumption{j, f.strong})
		}
		r.Queries = append(r.Queries, q)
	}
	return r, nil
}

// expand appends the row of one state to the current block.
func (s *session[S]) expand(ctx context.Context, id int) error {
	b, v := &s.block, s.states[id]
	b.truth = b.truth[:0]
	for _, p := range s.onState {
		if p.state(v) {
			b.truth = append(b.truth, p.id)
		}
	}
	kind, isNew := b.kind(0, "")
	if isNew {
		b.states = append(b.states, append([]int{}, b.truth...))
	}
	next, err := s.model.Next(v)
	if err != nil {
		return fmt.Errorf("expand state %d: %w", id, err)
	}
	b.body = binary.LittleEndian.AppendUint32(b.body, kind)
	b.body = binary.LittleEndian.AppendUint32(b.body, uint32(len(next)))
	for _, t := range next {
		if err := ctx.Err(); err != nil {
			return err
		}
		if t.Action == "" || !utf8.ValidString(t.Action) {
			return fmt.Errorf("invalid action name at state %d", id)
		}
		to, err := s.intern(t.To)
		if err != nil {
			return err
		}
		b.truth = b.truth[:0]
		for _, p := range s.onStep {
			if p.step(v, t.Action, t.To) {
				b.truth = append(b.truth, p.id)
			}
		}
		kind, isNew := b.kind(1, t.Action)
		if isNew {
			b.actions = append(b.actions, actionKind{t.Action, append([]int{}, b.truth...)})
		}
		b.body = binary.LittleEndian.AppendUint32(b.body, kind)
		b.body = binary.LittleEndian.AppendUint32(b.body, uint32(to))
	}
	return nil
}

// A block ends early at this many bytes, so large rows do not pile up.
const blockBytes = 1 << 20

// rows encodes the row of from and of the known states after it, at most count.
func (s *session[S]) rows(ctx context.Context, from, count int) ([]byte, error) {
	if from < 0 || from >= len(s.states) || count < 1 {
		return nil, fmt.Errorf("invalid request for %d states from %d", count, from)
	}
	b := &s.block
	b.body = b.body[:0]
	n := 0
	for ; n < count && from+n < len(s.states) && len(b.body) < blockBytes; n++ {
		if s.failure != nil && from+n == s.failedRow {
			if n != 0 {
				break
			}
			return nil, s.failure
		}
		end := len(b.body)
		if err := s.expand(ctx, from+n); err != nil {
			if n == 0 || ctx.Err() != nil {
				return nil, err
			}
			// Only propagate this failure if the search reaches its row.
			s.failedRow, s.failure = from+n, err
			b.body = b.body[:end]
			break
		}
	}
	var kinds []byte
	if len(b.states)+len(b.actions) > 0 {
		var err error
		kinds, err = json.Marshal(struct {
			States  [][]int      `json:"states"`
			Actions []actionKind `json:"actions"`
		}{append([][]int{}, b.states...), append([]actionKind{}, b.actions...)})
		if err != nil {
			return nil, err
		}
		b.states, b.actions = nil, nil
	}
	b.wire = b.wire[:0]
	for _, x := range []int{n, len(kinds), len(b.body) / 4} {
		b.wire = binary.LittleEndian.AppendUint32(b.wire, uint32(x))
	}
	b.wire = append(append(b.wire, kinds...), b.body...)
	return b.wire, nil
}

func (s *session[S]) decode(t *Trace[int]) (*Trace[S], error) {
	valid := func(id int) bool { return id >= 0 && id < len(s.states) }
	if !valid(t.Start) {
		return nil, errors.New("stateright: invalid trace root")
	}
	out := &Trace[S]{Start: s.states[t.Start], Prefix: []Hop[S]{}, Cycle: []Hop[S]{}}
	for i, hops := range [][]Hop[int]{t.Prefix, t.Cycle} {
		dst := &out.Prefix
		if i == 1 {
			dst = &out.Cycle
		}
		for _, h := range hops {
			if !valid(h.To) {
				return nil, errors.New("stateright: invalid trace target")
			}
			*dst = append(*dst, Hop[S]{Slot: h.Slot, Action: h.Action, To: s.states[h.To]})
		}
	}
	return out, nil
}

// Check launches one Rust process and checks all properties on the same graph.
// Exhausted search limits yield Inconclusive. Execution failures return an
// error and no verdicts. Cancellation cannot preempt a running Go callback.
func Check[S any](ctx context.Context, m Model[S], opt Options, props ...Property[S]) (*Report[S], error) {
	s := session[S]{model: m, ids: map[any]int{}}
	s.block.kinds = [2]map[string]uint32{{}, {}}
	req, err := s.prepare(opt, props)
	if err != nil {
		return nil, err
	}
	path := opt.Engine
	if opt.Backend != "" {
		if opt.Backend != Both && opt.Backend != TL && opt.Backend != Upstream {
			return nil, fmt.Errorf("unknown backend %q", opt.Backend)
		}
		if path == "" {
			path = "stateright-engine"
			if opt.Backend == Both {
				path = "stateright-both"
			}
			if opt.Backend == Upstream {
				path = "stateright-upstream"
			}
		}
	}
	if path == "" {
		path = os.Getenv("SR_ENGINE")
	}
	if path == "" {
		path = "stateright-engine"
	}
	cmd := exec.CommandContext(ctx, path)
	var stderr bytes.Buffer
	cmd.Stderr = &stderr
	in, err := cmd.StdinPipe()
	if err != nil {
		return nil, err
	}
	defer in.Close()
	out, err := cmd.StdoutPipe()
	if err != nil {
		return nil, err
	}
	defer out.Close()
	if err = cmd.Start(); err != nil {
		return nil, fmt.Errorf("stateright: start %s (build with make engine): %w", path, err)
	}
	waited := false
	defer func() {
		if !waited {
			_ = cmd.Process.Kill()
			_ = cmd.Wait()
		}
	}()
	fail := func(err error) error {
		_ = cmd.Process.Kill()
		_ = cmd.Wait()
		waited = true
		if ctx.Err() != nil {
			return ctx.Err()
		}
		return fmt.Errorf("stateright: %w (%s)", err, stderr.String())
	}
	send, recv := json.NewEncoder(in), json.NewDecoder(out)
	if err = send.Encode(req); err != nil {
		return nil, fail(err)
	}
	var msg response
	for {
		msg = response{}
		if err = recv.Decode(&msg); err != nil {
			return nil, fail(err)
		}
		if msg.Version != protocol {
			return nil, errors.New("stateright: engine protocol mismatch")
		}
		if msg.Expand == nil {
			break
		}
		rows, err := s.rows(ctx, *msg.Expand, msg.Count)
		if err != nil {
			return nil, err
		}
		if _, err = in.Write(rows); err != nil {
			return nil, fail(err)
		}
	}
	_ = in.Close()
	err = cmd.Wait()
	waited = true
	if ctx.Err() != nil {
		return nil, ctx.Err()
	}
	if err != nil {
		return nil, fmt.Errorf("stateright: engine: %w (%s)", err, stderr.String())
	}
	if (msg.Backend != string(Both) && msg.Backend != string(Upstream) && msg.Backend != string(TL)) || (opt.Backend != "" && Backend(msg.Backend) != opt.Backend) {
		return nil, fmt.Errorf("stateright: unexpected backend %q", msg.Backend)
	}
	if g := msg.Complete; g != nil && (g.States != len(s.states) || g.Edges < g.States || g.Depth < 0 || g.Depth >= g.States) {
		return nil, errors.New("stateright: inconsistent complete graph statistics")
	}
	if len(msg.Results) != len(props) {
		return nil, errors.New("stateright: missing results")
	}
	report := &Report[S]{Backend: msg.Backend, Mode: req.Mode, Complete: msg.Complete}
	for i, x := range msg.Results {
		p := props[i]
		ok := false
		switch x.Verdict {
		case Inconclusive:
			ok = x.Reason != "" && x.Trace == nil
		case Verified, Unreachable:
			ok = msg.Complete != nil && x.Trace == nil && (x.Verdict == Unreachable) == (p.kind == "reach")
		case Witness, Violated:
			ok = msg.Complete != nil && x.Trace != nil && (x.Verdict == Witness) == (p.kind == "reach") && p.cycleAllowed(len(x.Trace.Cycle) > 0)
		}
		if !ok {
			return nil, fmt.Errorf("stateright: invalid result for %q", p.name)
		}
		result := Result[S]{Name: p.name, Verdict: x.Verdict, Reason: x.Reason}
		if x.Trace != nil {
			result.Trace, err = s.decode(x.Trace)
			if err != nil {
				return nil, err
			}
		}
		report.Results = append(report.Results, result)
	}
	return report, nil
}
