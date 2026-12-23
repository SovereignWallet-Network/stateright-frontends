//! Stateright Frontends wire format shared by the independently built adapters.
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::HashMap;
use std::io::{self, Read, Write};

/// One JSON row per request. Kept for clients that have not moved to blocks.
pub const SINGLE: &str = "stateright/1";
/// Up to `count` rows per request, in one binary block.
pub const BATCHED: &str = "stateright/2";
pub type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Budget {
    pub states: Option<usize>,
    pub edges: Option<usize>,
    pub depth: Option<usize>,
    pub product_nodes: Option<usize>,
    pub product_edges: Option<usize>,
}

#[derive(Deserialize)]
pub struct Node {
    pub op: String,
    pub name: String,
    pub left: usize,
    pub right: usize,
}
#[derive(Clone, Deserialize)]
pub struct Assumption {
    pub id: usize,
    pub strong: bool,
}
#[derive(Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Kind {
    Invariant,
    Reach,
    Recover,
    Ltl,
    CtlStar,
}
#[derive(Deserialize)]
pub struct Query {
    pub kind: Kind,
    pub root: usize,
    pub fair: Vec<Assumption>,
}
#[derive(Deserialize)]
pub struct Request<M> {
    pub version: String,
    pub mode: M,
    pub limits: Budget,
    pub initial: Vec<usize>,
    pub nodes: Vec<Node>,
    pub queries: Vec<Query>,
}
#[derive(Deserialize)]
struct Action {
    name: String,
    to: usize,
    truth: Vec<usize>,
}
#[derive(Deserialize)]
struct Row {
    truth: Vec<usize>,
    actions: Vec<Action>,
}

pub fn receive<T: serde::de::DeserializeOwned>() -> Result<T> {
    let mut line = String::new();
    io::stdin().read_line(&mut line)?;
    Ok(serde_json::from_str(&line)?)
}
pub fn send(msg: Value) -> Result<()> {
    let mut out = io::stdout().lock();
    serde_json::to_writer(&mut out, &msg)?;
    writeln!(out)?;
    out.flush()?;
    Ok(())
}

// A client bug that sends a step label on a state (or vice versa) can
// silently change a verdict. Reject it at the shared protocol boundary.
#[derive(PartialEq)]
enum Label {
    State,
    Step,
    Compound,
}

/// An action name with the step atoms that hold on it.
#[derive(Clone, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ActionKind {
    pub name: String,
    pub truth: Vec<usize>,
}

/// New kinds in a block. They take the next free numbers in each list.
#[derive(Default, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Definitions {
    pub states: Vec<Vec<usize>>,
    pub actions: Vec<ActionKind>,
}

/// Few combinations of name and truth occur in a graph, so rows refer to them by number.
pub struct Kinds {
    labels: Vec<Label>,
    pub states: Vec<Vec<usize>>,
    pub actions: Vec<ActionKind>,
    state_ids: HashMap<Vec<usize>, u32>,
    action_ids: HashMap<ActionKind, u32>,
}

impl Kinds {
    fn new(nodes: &[Node]) -> Self {
        Self {
            labels: nodes
                .iter()
                .map(|n| match n.op.as_str() {
                    "state" => Label::State,
                    "step" => Label::Step,
                    _ => Label::Compound,
                })
                .collect(),
            states: Vec::new(),
            actions: Vec::new(),
            state_ids: HashMap::new(),
            action_ids: HashMap::new(),
        }
    }
    fn check(&self, truth: &[usize], kind: Label) -> Result<()> {
        if truth.iter().any(|&i| self.labels.get(i) != Some(&kind)) {
            return Err("invalid proposition ID or kind".into());
        }
        Ok(())
    }
    fn state(&mut self, truth: Vec<usize>) -> Result<u32> {
        if let Some(&id) = self.state_ids.get(&truth) {
            return Ok(id);
        }
        self.check(&truth, Label::State)?;
        let id = u32::try_from(self.states.len())?;
        self.states.push(truth.clone());
        self.state_ids.insert(truth, id);
        Ok(id)
    }
    fn action(&mut self, kind: ActionKind) -> Result<u32> {
        if let Some(&id) = self.action_ids.get(&kind) {
            return Ok(id);
        }
        if kind.name.is_empty() {
            return Err("empty action reserved for synthetic stutters".into());
        }
        self.check(&kind.truth, Label::Step)?;
        let id = u32::try_from(self.actions.len())?;
        self.actions.push(kind.clone());
        self.action_ids.insert(kind, id);
        Ok(id)
    }
    /// For each state kind, does atom `i` hold?
    #[allow(dead_code)] // Each binary includes this file and uses part of it.
    pub fn on_states(&self, i: usize) -> Vec<bool> {
        self.states.iter().map(|t| t.contains(&i)).collect()
    }
    /// For each action kind, does atom `i` hold?
    #[allow(dead_code)]
    pub fn on_actions(&self, i: usize) -> Vec<bool> {
        self.actions.iter().map(|a| a.truth.contains(&i)).collect()
    }
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Step {
    pub kind: u32,
    pub to: u32,
}

/// Rows of consecutive states.
#[derive(Default)]
pub struct Rows {
    pub sources: Vec<u32>,
    ends: Vec<usize>,
    steps: Vec<Step>,
}
impl Rows {
    pub fn count(&self) -> usize {
        self.sources.len()
    }
    pub fn steps(&self, i: usize) -> &[Step] {
        let start = if i == 0 { 0 } else { self.ends[i - 1] };
        &self.steps[start..self.ends[i]]
    }
    pub fn push(&mut self, source: u32, steps: impl IntoIterator<Item = Step>) {
        self.sources.push(source);
        self.steps.extend(steps);
        self.ends.push(self.steps.len());
    }
}

/// The client's transition function, with every row it has returned so far.
pub struct Client {
    pub kinds: Kinds,
    pub rows: Rows,
    batched: bool,
    /// Kind numbers used by the client, which may define one kind twice.
    states: Vec<u32>,
    actions: Vec<u32>,
    /// States the client has named, including those without a row.
    known: usize,
    batch: usize,
    largest: usize,
    limit: usize,
}

impl Client {
    pub fn new(
        version: &str,
        nodes: &[Node],
        initial: &[usize],
        limit: Option<usize>,
    ) -> Result<Self> {
        let largest = match std::env::var("SR_BATCH") {
            Ok(n) => n
                .parse()
                .ok()
                .filter(|&n| n > 0)
                .ok_or("invalid SR_BATCH")?,
            Err(_) => 4096,
        };
        Ok(Self {
            kinds: Kinds::new(nodes),
            rows: Rows::default(),
            batched: version == BATCHED,
            states: Vec::new(),
            actions: Vec::new(),
            known: initial.iter().max().map_or(0, |n| n + 1),
            batch: 1,
            largest,
            limit: limit.unwrap_or(usize::MAX),
        })
    }

    /// Ask for the row of `from` and up to `count - 1` rows after it.
    fn request(&mut self, from: usize, count: usize) -> Result<Rows> {
        let mut rows = Rows::default();
        if !self.batched {
            send(json!({"version":SINGLE,"expand":from}))?;
            let row: Row = receive()?;
            let source = self.kinds.state(row.truth)?;
            let mut steps = Vec::with_capacity(row.actions.len());
            for a in row.actions {
                steps.push(Step {
                    kind: self.kinds.action(ActionKind {
                        name: a.name,
                        truth: a.truth,
                    })?,
                    to: u32::try_from(a.to)?,
                });
            }
            rows.push(source, steps);
            return Ok(rows);
        }
        send(json!({"version":BATCHED,"expand":from,"count":count}))?;
        let mut input = io::stdin().lock();
        let mut head = [0; 12];
        input.read_exact(&mut head)?;
        let head = words(&head);
        let (n, text, body) = (head[0] as usize, u64::from(head[1]), u64::from(head[2]) * 4);
        // take() grows with the data, so a false length cannot allocate memory.
        let mut read = |size: u64| -> Result<Vec<u8>> {
            let mut data = Vec::new();
            if input.by_ref().take(size).read_to_end(&mut data)? as u64 != size {
                return Err("truncated block".into());
            }
            Ok(data)
        };
        let (text, body) = (read(text)?, words(&read(body)?));
        if n == 0 || n > count {
            return Err("invalid row count".into());
        }
        if !text.is_empty() {
            let new: Definitions = serde_json::from_slice(&text)?;
            for truth in new.states {
                self.states.push(self.kinds.state(truth)?);
            }
            for kind in new.actions {
                self.actions.push(self.kinds.action(kind)?);
            }
        }
        let mut rest = &body[..];
        for _ in 0..n {
            let [source, len, tail @ ..] = rest else {
                return Err("truncated row".into());
            };
            let (steps, tail) = (*len as usize)
                .checked_mul(2)
                .and_then(|len| tail.split_at_checked(len))
                .ok_or("truncated row")?;
            rest = tail;
            let source = self
                .states
                .get(*source as usize)
                .ok_or("unknown state kind")?;
            rows.sources.push(*source);
            for s in steps.chunks_exact(2) {
                rows.steps.push(Step {
                    kind: *self
                        .actions
                        .get(s[0] as usize)
                        .ok_or("unknown action kind")?,
                    to: s[1],
                });
            }
            rows.ends.push(rows.steps.len());
        }
        if !rest.is_empty() {
            return Err("trailing data in block".into());
        }
        Ok(rows)
    }

    /// Request rows from the client. Append new ones and compare the others
    /// with what the client said before. Return the number of rows received.
    pub fn fetch(&mut self, from: usize, count: usize) -> Result<usize> {
        if from > self.rows.count() || from >= self.known {
            return Err("unknown state".into());
        }
        let new = self.request(from, count)?;
        for i in 0..new.count() {
            let (id, steps) = (from + i, new.steps(i));
            if id < self.rows.count() {
                if self.rows.sources[id] != new.sources[i] || self.rows.steps(id) != steps {
                    return Err(format!(
                        "state {id} changed on re-expansion (check keys and determinism)"
                    )
                    .into());
                }
                continue;
            }
            // Dense numbering in discovery order makes state order BFS order.
            if id >= self.known {
                return Err("row for an unknown state".into());
            }
            for s in steps {
                match (s.to as usize).cmp(&self.known) {
                    std::cmp::Ordering::Greater => return Err("non-dense successor ID".into()),
                    std::cmp::Ordering::Equal => self.known += 1,
                    std::cmp::Ordering::Less => (),
                }
            }
            self.rows.push(new.sources[i], steps.iter().copied());
        }
        Ok(new.count())
    }

    /// Make sure the row of `id` is present. Blocks double in size, so a search
    /// that stops early has asked for at most twice the rows it used.
    #[allow(dead_code)]
    pub fn load(&mut self, id: usize) -> Result<()> {
        if id < self.rows.count() {
            return Ok(());
        }
        // A state bound of n never needs more than n rows.
        let left = self.limit.saturating_sub(id).max(1);
        self.fetch(id, self.batch.min(self.largest).min(left))?;
        self.batch = self.batch.saturating_mul(2).min(self.largest);
        Ok(())
    }
}

fn words(bytes: &[u8]) -> Vec<u32> {
    bytes
        .chunks_exact(4)
        .map(|b| u32::from_le_bytes([b[0], b[1], b[2], b[3]]))
        .collect()
}

// Reject invalid requests before either backend indexes the expression table.
// Direct queries intentionally have identical input semantics on both engines.
impl<M> Request<M> {
    pub fn validate(&self) -> Result<()> {
        if ![SINGLE, BATCHED].contains(&self.version.as_str())
            || self.queries.is_empty()
            || self.initial.is_empty()
        {
            return Err("expected stateright/1 or stateright/2, initial states and queries".into());
        }
        let mut count = 0;
        for &id in &self.initial {
            if id > count {
                return Err("non-dense initial IDs".into());
            }
            if id == count {
                count += 1;
            }
        }
        // A batch can share subexpressions across query kinds. Track the
        // admissible languages bottom-up, including unused operands safely.
        let mut linear = Vec::<bool>::new();
        let mut path = Vec::<bool>::new();
        let mut state = Vec::<bool>::new();
        for (i, n) in self.nodes.iter().enumerate() {
            let ok = match n.op.as_str() {
                "state" | "step" => !n.name.is_empty(),
                "not" | "next" | "always" | "eventually" | "exists" | "forall" => n.left < i,
                "and" | "or" | "implies" | "until" | "weak_until" | "release" | "leads_to" => {
                    n.left < i && n.right < i
                }
                _ => false,
            };
            if !ok {
                return Err(format!("bad operator or operands at node {i}").into());
            }
            let (a, b) = (n.left, n.right);
            let flags = match n.op.as_str() {
                "state" => (true, true, true),
                "step" => (true, false, false),
                "exists" | "forall" => (false, path[a], path[a]),
                "not" => (linear[a], path[a], state[a]),
                "next" | "always" | "eventually" => (linear[a], path[a], false),
                _ => (
                    linear[a] && linear[b],
                    path[a] && path[b],
                    matches!(n.op.as_str(), "and" | "or" | "implies") && state[a] && state[b],
                ),
            };
            linear.push(flags.0);
            path.push(flags.1);
            state.push(flags.2);
        }
        for q in &self.queries {
            let n = self.nodes.get(q.root).ok_or("invalid query root")?;
            match q.kind {
                Kind::Ltl if !linear[q.root] => return Err("path quantifier inside LTL".into()),
                Kind::CtlStar if !state[q.root] => {
                    return Err("CTL* requires a state formula without step atoms".into())
                }
                Kind::Ltl | Kind::CtlStar => (),
                _ if n.op != "state" || !q.fair.is_empty() => {
                    return Err("direct queries require a state atom without fairness".into())
                }
                _ => (),
            }
            if q.fair
                .iter()
                .any(|a| self.nodes.get(a.id).is_none_or(|n| n.op != "step"))
            {
                return Err("fairness requires a step atom".into());
            }
        }
        Ok(())
    }
}

// Optional process-wide deadline also covers the native checker's CPU work.
pub fn deadline() -> Result<()> {
    if let Some(value) = std::env::var_os("SR_TIMEOUT_MS") {
        let ms: u64 = value.to_str().ok_or("invalid timeout")?.parse()?;
        if ms != 0 {
            std::thread::spawn(move || {
                std::thread::sleep(std::time::Duration::from_millis(ms));
                eprintln!("model checker deadline exceeded ({ms} ms)");
                std::process::exit(124)
            });
        }
    }
    Ok(())
}
