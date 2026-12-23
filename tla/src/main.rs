//! Check TLA+ specifications with Stateright-TL. See README.md.
/// Print a line. A closed pipe, as with `| head`, ends the run quietly.
macro_rules! say {
    ($($arg:tt)*) => {{
        use std::io::Write;
        if writeln!(std::io::stdout(), $($arg)*).is_err() {
            std::process::exit(74);
        }
    }};
}
mod query;
mod spec;

use query::Query;
use spec::{Errors, Fault, Options, Spec, State, Step};
use stateright::{
    temporal::{CtlStar, Fairness, Graph, Limits, Mode, PathWitness, Trace, Verdict},
    Checker, Model,
};
use std::{path::PathBuf, process::ExitCode};

const USAGE: &str = "\
Check a TLA+ specification with Stateright-TL.

Usage: stateright-tla [OPTIONS] MODULE.tla

  --config FILE     TLC configuration (default: MODULE.cfg)
  --query FORMULA   branching-time query, repeatable: 'AG EF Recovered'
  --queries FILE    one query per line, \\* starts a comment
  --workers N       threads for exploration, or auto (default: 1)
  --max-states N    give up after N distinct states
  --deadlock        do not report deadlocks, as in TLC
  -I DIR            also look for modules in DIR, repeatable
  --version, --help

Options may be written with one dash, as TLC does.
Exit status: 0 everything holds, 11 deadlock, 12 safety violation, 13 temporal
property or query violated, 1 undecided or unsupported. Others report errors.";

/// A run that ends without a verdict on every property.
#[derive(Debug)]
pub struct Failure {
    code: u8,
    text: String,
}
impl Failure {
    pub fn new(code: u8, text: impl Into<String>) -> Self {
        Self {
            code,
            text: text.into(),
        }
    }
    pub fn parse(text: impl Into<String>) -> Self {
        Self::new(150, format!("Error: {}", text.into()))
    }
    pub fn config(text: impl Into<String>) -> Self {
        Self::new(151, format!("Error: {}", text.into()))
    }
    pub fn unsupported(what: &str) -> Self {
        Self::new(1, format!("Error: not supported: {what}."))
    }
}

struct Args {
    module: PathBuf,
    config: PathBuf,
    include: Vec<PathBuf>,
    queries: Vec<String>,
    workers: usize,
    max_states: Option<usize>,
    deadlock: bool,
}

fn arguments() -> Result<Option<Args>, String> {
    let (mut module, mut config) = (None, None);
    let (mut include, mut queries) = (vec![], vec![]);
    let (mut workers, mut max_states, mut deadlock) = (1, None, true);
    let mut args = std::env::args().skip(1);
    while let Some(arg) = args.next() {
        let mut value = || args.next().ok_or(format!("{arg} needs a value"));
        let number = |s: String| {
            s.parse::<usize>()
                .ok()
                .filter(|n| *n > 0)
                .ok_or(format!("{s} is not a positive number"))
        };
        if !arg.starts_with('-') {
            if module.replace(PathBuf::from(&arg)).is_some() {
                return Err("more than one module".into());
            }
            continue;
        }
        match arg.trim_start_matches('-') {
            "config" => config = Some(value()?.into()),
            "query" => queries.push(value()?),
            "queries" => {
                let path = value()?;
                let text = std::fs::read_to_string(&path).map_err(|e| format!("{path}: {e}"))?;
                let before = queries.len();
                queries.extend(
                    text.lines()
                        .map(|l| l.split("\\*").next().unwrap_or("").trim())
                        .filter(|l| !l.is_empty())
                        .map(String::from),
                );
                if queries.len() == before {
                    return Err(format!("{path} contains no query"));
                }
            }
            "workers" => {
                let v = value()?;
                workers = if v == "auto" {
                    std::thread::available_parallelism().map_or(1, usize::from)
                } else {
                    number(v)?
                }
            }
            "max-states" => max_states = Some(number(value()?)?),
            "deadlock" => deadlock = false,
            "I" => include.push(value()?.into()),
            "version" => {
                say!("stateright-tla {}", env!("CARGO_PKG_VERSION"));
                return Ok(None);
            }
            "help" | "h" => {
                say!("{USAGE}");
                return Ok(None);
            }
            _ => return Err(format!("unknown option {arg}")),
        }
    }
    let mut module: PathBuf = module.ok_or("no module given")?;
    if module.extension().is_none() {
        module.set_extension("tla");
    }
    Ok(Some(Args {
        config: config.unwrap_or_else(|| module.with_extension("cfg")),
        module,
        include,
        queries,
        workers,
        max_states,
        deadlock,
    }))
}

fn main() -> ExitCode {
    let args = match arguments() {
        Ok(Some(args)) => args,
        Ok(None) => return ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("Error: {e}\n\n{USAGE}");
            return ExitCode::from(2);
        }
    };
    match run(&args) {
        Ok(()) => ExitCode::SUCCESS,
        Err(f) => {
            say!("{}", f.text);
            ExitCode::from(f.code)
        }
    }
}

fn run(args: &Args) -> Result<(), Failure> {
    let mut atoms = vec![];
    let queries = args
        .queries
        .iter()
        .map(|text| {
            query::parse(text, &mut atoms)
                .map(|q| (text, q))
                .map_err(|e| Failure::new(2, format!("Error: query {text}: {e}.")))
        })
        .collect::<Result<Vec<_>, _>>()?;
    let spec = Spec::load(Options {
        module: &args.module,
        config: &args.config,
        include: &args.include,
        deadlock: args.deadlock,
        atoms: &atoms,
    })?;
    if spec.is_temporal() || args.max_states.is_some() {
        temporal(&spec, args, &queries)
    } else {
        safety(spec, args.workers)
    }
}

fn completed(generated: usize, distinct: usize) {
    say!("Model checking completed. No error has been found.");
    counts(generated, distinct);
}
fn counts(generated: usize, distinct: usize) {
    say!("{generated} states generated, {distinct} distinct states found, 0 states left on queue.");
}

/// Invariants, action properties and deadlock need no stored graph.
fn safety(spec: Spec, workers: usize) -> Result<(), Failure> {
    let done = spec.checker().threads(workers).spawn_bfs().join();
    let Some(path) = done.discovery("no fault") else {
        completed(done.state_count(), done.unique_state_count());
        return Ok(());
    };
    let spec = done.model();
    let steps = path.into_vec();
    let last = &steps.last().expect("a path has a state").0;
    let fault = spec.fault(last).expect("the last state is at fault");
    let mut trace = Printer::new(spec);
    let mut via = String::from("Initial state");
    for (state, step) in &steps {
        trace.state(&via, state);
        via = step
            .as_ref()
            .map_or(String::new(), |s| spec.action(s).into());
    }
    Err(failure(fault, trace))
}

fn failure(fault: Fault, trace: Printer) -> Failure {
    let (code, what) = match fault {
        Fault::Invariant(name) => (12, format!("Invariant {name} is violated.")),
        Fault::Property(name) => (12, format!("Property {name} is violated.")),
        Fault::Deadlock => (11, "Deadlock reached.".into()),
        Fault::Evaluation(e) => (75, format!("evaluation failed. {e}")),
    };
    Failure::new(code, format!("Error: {what}\n{}", trace.text))
}

struct Printer<'a> {
    spec: &'a Spec,
    text: String,
    states: usize,
}
impl<'a> Printer<'a> {
    fn new(spec: &'a Spec) -> Self {
        Self {
            spec,
            text: String::new(),
            states: 0,
        }
    }
    fn state(&mut self, via: &str, s: &State) {
        // Deadlocks and failed evaluations repeat the state they occur in.
        let repeats = matches!(s.fault, Some(Fault::Deadlock | Fault::Evaluation(_)));
        if repeats && self.states > 0 {
            return;
        }
        self.states += 1;
        let shown = self.spec.show(s);
        self.text += &format!("State {}: {via}\n{}\n", self.states, shown.trim_end());
    }
    fn line(&mut self, s: &str) {
        self.text += s;
        self.text.push('\n');
    }
    /// The prefix, cut at `stop` steps if given, then the repeated part.
    fn trace(&mut self, g: &Graph<Spec>, t: &Trace, stop: Option<usize>) {
        self.state("Initial state", &g.states()[t.start]);
        let hop = |p: &mut Self, (s, k): (usize, usize)| {
            let e = &g.edges(s)[k];
            match &e.action {
                Some(a) => p.state(p.spec.action(a), &g.states()[e.to]),
                None => p.line("Stuttering"),
            }
        };
        let end = stop.unwrap_or(t.prefix.len()).min(t.prefix.len());
        for &h in &t.prefix[..end] {
            hop(self, h);
        }
        if stop.is_none() && !t.cycle.is_empty() {
            let back = self.states;
            for &h in &t.cycle[..t.cycle.len() - 1] {
                hop(self, h);
            }
            let (s, k) = t.cycle[t.cycle.len() - 1];
            let last = &g.edges(s)[k];
            match &last.action {
                Some(a) => {
                    let name = self.spec.action(a).to_owned();
                    self.line(&format!("Back to state {back}: {name}"));
                }
                None if self.states == back => self.line("Stuttering forever"),
                None => self.line(&format!("Stuttering, then back to state {back}")),
            }
        }
    }
}

/// The nearest state where `inner` fails. If one behavior from there explains
/// the failure, the witness continues along it and the flag is true.
fn failing(
    g: &Graph<Spec>,
    inner: &Query,
    atom: &impl Fn(usize) -> CtlStar<State>,
    fairness: &[Fairness<State, Step>],
) -> Option<(PathWitness, bool)> {
    let truth = g
        .fair_ctl_star_labels(&inner.formula(atom), fairness)
        .ok()?;
    let (path, whole) = match inner {
        Query::Forall(p) => (!p.formula(atom), true),
        _ => (CtlStar::constant(true), false),
    };
    // States without a fair behavior cannot be part of a counterexample.
    let find = |id| g.ctl_star_witness(&path, fairness, id).ok().flatten();
    let mut failures = (0..truth.len()).filter(|&id| !truth[id]);
    failures.find_map(find).map(|w| (w, whole))
}

fn temporal(spec: &Spec, args: &Args, queries: &[(&String, Query)]) -> Result<(), Failure> {
    let limits = Limits {
        states: args.max_states,
        ..Limits::default()
    };
    let g = Graph::parallel(spec, Mode::Tlc, limits, args.workers)
        .map_err(|r| Failure::new(1, format!("Inconclusive: exploration stopped ({r:?}).")))?;
    if let Verdict::Violated(t) = g.invariant(|s| spec.fault(s).is_none()) {
        let end = t.prefix.last().map_or(t.start, |&(s, k)| g.edges(s)[k].to);
        let fault = spec.fault(&g.states()[end]).expect("a fault was found");
        let mut p = Printer::new(spec);
        p.trace(&g, &t, None);
        return Err(failure(fault, p));
    }
    let errors = Errors::default();
    let fairness = spec.fairness(&errors);
    let mut code = 0;
    let mut report =
        |name: &str, kind: &str, verdict: Verdict, explain: &dyn Fn(&Trace) -> String| {
            let verdict = match errors.take() {
                Some(e) => {
                    say!("Error: evaluation failed in {kind} {name}. {e}");
                    code = 75;
                    return;
                }
                None => verdict,
            };
            match verdict {
                Verdict::Verified => say!("Holds: {name}"),
                Verdict::Violated(t) => {
                    assert!(g.replay(&t), "the counterexample does not replay");
                    say!(
                        "Error: {kind} {name} was violated.\n{}",
                        explain(&t).trim_end()
                    );
                    if code != 75 {
                        code = 13;
                    }
                }
                v => {
                    say!("Inconclusive: {name} ({v:?})");
                    if code == 0 {
                        code = 1;
                    }
                }
            }
        };
    // Evaluate the fairness conditions once for all properties.
    let mut assuming = g.assuming(&fairness);
    for (name, f) in spec.properties(&errors) {
        let verdict = assuming.check(&f);
        if errors.pending() {
            // Do not reuse values from a failed evaluation. The next property
            // then meets the same error and reports it too.
            assuming = g.assuming(&fairness);
        }
        report(&name, "Temporal property", verdict, &|t| {
            let mut p = Printer::new(spec);
            p.trace(&g, t, None);
            p.text
        });
    }
    for (text, q) in queries {
        let atom = |i| spec.atom(i, &errors);
        let verdict = g.check_fair_ctl_star(&q.formula(&atom), &fairness);
        report(text, "Query", verdict, &|t| {
            let mut p = Printer::new(spec);
            if let Some(inner) = q.everywhere() {
                if let Some((w, whole)) = failing(&g, inner, &atom, &fairness) {
                    p.trace(&g, &w.trace, (!whole).then_some(w.from));
                    if !whole {
                        p.line("The formula after AG is false in this last state.");
                    }
                    return p.text;
                }
            }
            p.trace(&g, t, None);
            if t.cycle.is_empty() {
                p.line("The query is false in this state. No single behavior shows why.");
            }
            p.text
        });
    }
    let stats = g.stats();
    // The graph stores one stuttering edge per state. TLC does not count them.
    let generated = stats.edges - stats.states + g.initial().len();
    if code == 0 {
        completed(generated, stats.states);
        Ok(())
    } else {
        counts(generated, stats.states);
        Err(Failure::new(
            code,
            "Model checking finished with the problems above.",
        ))
    }
}
