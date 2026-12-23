//! Stateright-TL owns exploration and verification. The client owns the concrete
//! state, its identity, enabled transitions, and proposition evaluation.
#[path = "../../common/protocol.rs"]
pub mod protocol;
use protocol::*;
use serde::Serialize;
use serde_json::{json, Value};
use stateright::{temporal::*, Model};
use std::{
    cell::{Cell, RefCell},
    rc::Rc,
};

type Expr = Formula<usize, Step>;
type Class = Fairness<usize, Step>;
struct Remote {
    client: RefCell<Client>,
    initial: Vec<usize>,
    explored: Cell<bool>,
}
impl Remote {
    fn expand(&self, id: usize, out: &mut Vec<Step>) -> Result<()> {
        let mut client = self.client.borrow_mut();
        if self.explored.get() {
            // Replay asks the client again and requires the same row.
            client.fetch(id, 1)?;
        } else {
            client.load(id)?;
        }
        out.extend_from_slice(client.rows.steps(id));
        Ok(())
    }
}

impl Model for Remote {
    type State = usize;
    type Action = Step;

    fn init_states(&self) -> Vec<usize> {
        self.initial.clone()
    }
    fn actions(&self, id: &usize, out: &mut Vec<Step>) {
        // Model::actions is infallible. Never turn transport failure into
        // an empty row (which would give a spurious terminal state).
        if let Err(e) = self.expand(*id, out) {
            eprintln!("expanding client state {id}: {e}");
            std::process::exit(1)
        }
    }
    fn next_state(&self, _: &usize, s: Step) -> Option<usize> {
        Some(s.to as usize)
    }
}

/// Truth of the atoms, looked up by the kind of a state or action.
struct Atoms {
    sources: Rc<[u32]>,
    states: Vec<Vec<bool>>,
    actions: Vec<Vec<bool>>,
}
impl Atoms {
    fn new(client: &Client, nodes: usize) -> Self {
        Self {
            sources: client.rows.sources.as_slice().into(),
            states: (0..nodes).map(|i| client.kinds.on_states(i)).collect(),
            actions: (0..nodes).map(|i| client.kinds.on_actions(i)).collect(),
        }
    }
    fn state(&self, i: usize) -> impl Fn(&usize) -> bool + 'static {
        let (sources, on) = (Rc::clone(&self.sources), self.states[i].clone());
        move |s| on[sources[*s] as usize]
    }
    fn step(&self, i: usize) -> impl Fn(&Step) -> bool + 'static {
        let on = self.actions[i].clone();
        move |s| on[s.kind as usize]
    }
}

// Only real edges carry action propositions, so a synthesized stutter makes
// every step atom false.
fn compile(nodes: &[Node], atoms: &Atoms) -> Result<Vec<Expr>> {
    let mut exprs: Vec<Expr> = Vec::with_capacity(nodes.len());
    for (i, n) in nodes.iter().enumerate() {
        let left = || exprs.get(n.left).cloned().ok_or("bad left operand");
        let right = || exprs.get(n.right).cloned().ok_or("bad right operand");
        let f = match n.op.as_str() {
            "state" => Expr::state(&n.name, atoms.state(i)),
            "step" => {
                let holds = atoms.step(i);
                Expr::step(&n.name, move |_, a, _| a.is_some_and(&holds))
            }
            // validate() excludes quantified nodes from every LTL root.
            "exists" | "forall" => Expr::constant(false),
            "not" => !left()?,
            "next" => left()?.next(),
            "always" => left()?.always(),
            "eventually" => left()?.eventually(),
            "and" => left()?.and(right()?),
            "or" => left()?.or(right()?),
            "implies" => left()?.implies(right()?),
            "until" => left()?.until(right()?),
            "weak_until" => left()?.weak_until(right()?),
            "release" => left()?.release(right()?),
            "leads_to" => left()?.leads_to(right()?),
            _ => return Err(format!("unknown operator {}", n.op).into()),
        };
        exprs.push(f);
    }
    Ok(exprs)
}

fn compile_star(nodes: &[Node], atoms: &Atoms) -> Result<Vec<CtlStar<usize>>> {
    let mut exprs: Vec<CtlStar<usize>> = Vec::with_capacity(nodes.len());
    for (i, n) in nodes.iter().enumerate() {
        let left = || exprs.get(n.left).cloned().ok_or("bad left operand");
        let right = || exprs.get(n.right).cloned().ok_or("bad right operand");
        let f = match n.op.as_str() {
            "state" => CtlStar::state(&n.name, atoms.state(i)),
            // A different query in the batch may use action predicates.
            // validate() excludes them from any CTL* formula.
            "step" => CtlStar::constant(false),
            "exists" => left()?.exists(),
            "forall" => left()?.forall(),
            "not" => !left()?,
            "next" => left()?.next(),
            "always" => left()?.always(),
            "eventually" => left()?.eventually(),
            "and" => left()?.and(right()?),
            "or" => left()?.or(right()?),
            "implies" => left()?.implies(right()?),
            "until" => left()?.until(right()?),
            "weak_until" => left()?.weak_until(right()?),
            "release" => left()?.release(right()?),
            "leads_to" => left()?.leads_to(right()?),
            _ => return Err(format!("unknown operator {}", n.op).into()),
        };
        exprs.push(f);
    }
    Ok(exprs)
}

fn fairness(nodes: &[Node], atoms: &Atoms, assumptions: &[Assumption]) -> Result<Vec<Class>> {
    assumptions
        .iter()
        .map(|a| {
            let id = a.id;
            let n = nodes
                .get(id)
                .filter(|n| n.op == "step")
                .ok_or("bad fairness class")?;
            let holds = atoms.step(id);
            let taken = move |_: &usize, s: &Step, _: &usize| holds(s);
            Ok(if a.strong {
                Class::strong(&n.name, taken)
            } else {
                Class::weak(&n.name, taken)
            })
        })
        .collect()
}

#[derive(Serialize)]
struct Hop<'a> {
    slot: i64,
    action: &'a str,
    to: usize,
}
fn trace(g: &Graph<Remote>, client: &RefCell<Client>, t: &Trace) -> Result<Value> {
    if !g.replay(t) {
        return Err("Client transition replay failed".into());
    }
    let kinds = &client.borrow().kinds;
    let hops = |path: &[(usize, usize)]| {
        path.iter()
            .map(|&(i, k)| {
                let e = &g.edges(i)[k];
                Hop {
                    slot: e.index.map_or(-1, |x| x as i64),
                    action: e
                        .action
                        .map_or("", |a| kinds.actions[a.kind as usize].name.as_str()),
                    to: g.states()[e.to],
                }
            })
            .collect::<Vec<_>>()
    };
    Ok(json!({"start":g.states()[t.start],"prefix":hops(&t.prefix),"cycle":hops(&t.cycle)}))
}
fn inconclusive(r: &Reason) -> Value {
    json!({"verdict":"Inconclusive","reason":format!("{r:?}")})
}

fn main() -> Result<()> {
    deadline()?;
    let req: Request<Mode> = receive()?;
    req.validate()?;
    let b = req.limits;
    let limits = Limits {
        states: b.states,
        edges: b.edges,
        depth: b.depth,
        product_nodes: b.product_nodes,
        product_edges: b.product_edges,
        ..Limits::default()
    };
    let model = Remote {
        client: RefCell::new(Client::new(
            &req.version,
            &req.nodes,
            &req.initial,
            b.states,
        )?),
        initial: req.initial,
        explored: Cell::new(false),
    };
    let g = match Graph::explore(&model, req.mode, limits) {
        Ok(g) => g,
        Err(r) => {
            return send(
                json!({"version":req.version,"backend":"stateright-tl","results":vec![inconclusive(&r);req.queries.len()]}),
            )
        }
    };
    model.explored.set(true);
    let atoms = Atoms::new(&model.client.borrow(), req.nodes.len());
    let exprs = compile(&req.nodes, &atoms)?;
    let stars = if req.queries.iter().any(|q| matches!(q.kind, Kind::CtlStar)) {
        compile_star(&req.nodes, &atoms)?
    } else {
        Vec::new()
    };
    let mut results = Vec::new();
    for q in &req.queries {
        let f = exprs.get(q.root).ok_or("missing formula")?;
        let fs = fairness(&req.nodes, &atoms, &q.fair)?;
        let p = atoms.state(q.root);
        let v = match q.kind {
            Kind::Invariant => g.invariant(p),
            Kind::Reach => g.reach(p),
            Kind::Recover => g.always_reachable(p),
            Kind::Ltl => g.check(f, &fs),
            // Without assumptions a violation is only the failing initial state,
            // which v0.4 clients require. With them it may include a fair path.
            Kind::CtlStar if fs.is_empty() => g.check_ctl_star(&stars[q.root]),
            Kind::CtlStar => g.check_fair_ctl_star(&stars[q.root], &fs),
        };
        results.push(match v {
            Verdict::Verified => json!({"verdict":"Verified"}),
            Verdict::Unreachable => json!({"verdict":"Unreachable"}),
            Verdict::Inconclusive(r) => inconclusive(&r),
            Verdict::Witness(t) => json!({"verdict":"Witness","trace":trace(&g,&model.client,&t)?}),
            Verdict::Violated(t) => {
                if matches!(q.kind, Kind::Ltl)
                    && (!g.fair(&t, &fs) || g.holds(&t, f) != Some(false))
                {
                    return Err("failed independent lasso check".into());
                }
                if matches!(q.kind, Kind::CtlStar) && !t.cycle.is_empty() && !g.fair(&t, &fs) {
                    return Err("CTL* evidence is not a fair path".into());
                }
                json!({"verdict":"Violated","trace":trace(&g,&model.client,&t)?})
            }
        })
    }
    send(
        json!({"version":req.version,"backend":"stateright-tl","complete":g.stats(),"results":results}),
    )
}
