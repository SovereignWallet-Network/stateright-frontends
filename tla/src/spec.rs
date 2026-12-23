//! A TLA+ specification as a Stateright model. The tlx crates parse the module
//! and evaluate its expressions. Exploration and verdicts are Stateright-TL's.
use crate::Failure;
use std::{
    cell::RefCell,
    collections::HashSet,
    fmt,
    hash::{Hash, Hasher},
    path::{Path, PathBuf},
    rc::Rc,
    sync::Arc,
};

use stateright::{
    temporal::{CtlStar, Fairness, Formula},
    Model, Property,
};
use tlx_eval::{model::State as Values, Interp, InterpModel};
use tlx_front::cfg::Config;
use tlx_live::Ltl;
use tlx_runtime::{Model as _, ModelError};
use tlx_sema::{hir::DefId, Program};

/// Why exploration stops at a state.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Fault {
    Invariant(String),
    Property(String),
    Deadlock,
    Evaluation(String),
}

#[derive(Clone, Debug)]
pub struct State {
    pub values: Values,
    pub fault: Option<Fault>,
    /// VIEW and SYMMETRY identify states whose values differ.
    reduced: bool,
}
impl PartialEq for State {
    fn eq(&self, other: &Self) -> bool {
        self.values.fp == other.values.fp
            && self.fault == other.fault
            && (self.reduced || self.values.vals == other.values.vals)
    }
}
impl Eq for State {}
impl Hash for State {
    fn hash<H: Hasher>(&self, h: &mut H) {
        self.values.fp.hash(h);
        self.fault.is_some().hash(h);
    }
}

/// The evaluator builds whole successors, so a step carries its target.
#[derive(Clone, PartialEq)]
pub struct Step {
    pub action: Option<usize>,
    to: State,
}
impl fmt::Debug for Step {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        write!(f, "{:?}", self.action)
    }
}

pub struct Spec {
    model: Arc<InterpModel>,
    /// Definitions generated for the atoms of branching queries.
    atoms: Vec<DefId>,
    initial: Vec<State>,
}

/// An evaluation error inside a predicate. Predicates return bool, so the
/// first error is kept here and overrides the verdict.
#[derive(Clone, Default)]
pub struct Errors(Rc<RefCell<Option<String>>>);
impl Errors {
    pub fn take(&self) -> Option<String> {
        self.0.borrow_mut().take()
    }
    pub fn pending(&self) -> bool {
        self.0.borrow().is_some()
    }
    fn unwrap(&self, r: Result<bool, String>) -> bool {
        r.unwrap_or_else(|e| {
            self.0.borrow_mut().get_or_insert(e);
            false
        })
    }
}

const PROBE: &str = "StaterightProbe";
fn atom_name(i: usize) -> String {
    format!("StaterightAtom{i}")
}

struct Scratch(PathBuf);
impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

/// A module that EXTENDS the root and names each query atom. The probe is a
/// trivially true temporal property. Without a PROPERTY, tlx discards the
/// fairness of the SPECIFICATION, and queries must not lose it.
fn wrap(root: &Path, atoms: &[String]) -> Result<(Scratch, PathBuf), Failure> {
    let io = |e: std::io::Error| Failure::config(format!("cannot write the query module: {e}"));
    let name = root
        .file_stem()
        .and_then(|s| s.to_str())
        .ok_or_else(|| Failure::parse("the module needs a UTF-8 file name"))?;
    let stamp = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map_or(0, |d| d.as_nanos());
    let dir = Scratch(
        std::env::temp_dir().join(format!("stateright-tla-{}-{stamp}", std::process::id())),
    );
    std::fs::create_dir(&dir.0).map_err(io)?;
    let module = format!("{name}StaterightQueries");
    let mut text = format!("---- MODULE {module} ----\nEXTENDS {name}\n");
    for (i, a) in atoms.iter().enumerate() {
        text += &format!("{} ==\n  ({a})\n", atom_name(i));
    }
    text += &format!("{PROBE} == []<>TRUE\n====\n");
    let path = dir.0.join(format!("{module}.tla"));
    std::fs::write(&path, text).map_err(io)?;
    Ok((dir, path))
}

pub struct Options<'a> {
    pub module: &'a Path,
    pub config: &'a Path,
    pub include: &'a [PathBuf],
    pub deadlock: bool,
    /// Atoms of the branching queries, empty without queries.
    pub atoms: &'a [String],
}

impl Spec {
    pub fn load(o: Options) -> Result<Self, Failure> {
        let text = std::fs::read_to_string(o.config)
            .map_err(|e| Failure::config(format!("{}: {e}", o.config.display())))?;
        let mut config = tlx_front::cfg::parse_cfg(&text).map_err(|es| {
            Failure::config(format!("{}: {}", o.config.display(), lines(es.iter())))
        })?;
        supported(&config, !o.atoms.is_empty())?;

        let mut include = o.include.to_vec();
        let scratch = if o.atoms.is_empty() {
            None
        } else {
            let parent = o.module.parent().unwrap_or(Path::new(""));
            let parent = if parent.as_os_str().is_empty() {
                Path::new(".")
            } else {
                parent
            };
            include.insert(0, parent.to_path_buf());
            Some(wrap(o.module, o.atoms)?)
        };
        let root = scratch.as_ref().map_or(o.module, |(_, path)| path);
        if !o.module.is_file() {
            return Err(Failure::parse(format!(
                "{}: no such module",
                o.module.display()
            )));
        }
        let mut program = Program::load(root, &include).map_err(|es| {
            let text = lines(es.iter());
            // Atom i occupies lines 3 + 2i and 4 + 2i of the generated module.
            let atom = es
                .iter()
                .zip(text.lines())
                .filter(|(_, line)| line.contains("StaterightQueries.tla:"))
                .find_map(|(e, line)| {
                    let at = line.split("StaterightQueries.tla:").nth(1)?;
                    let at: usize = at.split(':').next()?.parse().ok()?;
                    Some((o.atoms.get(at.checked_sub(3)? / 2)?, &e.message))
                });
            Failure::parse(match atom {
                Some((atom, e)) => format!("in the query expression {{{atom}}}: {e}"),
                None => text,
            })
        })?;
        if let Some(name) = program.check_cfg_constants(&config) {
            return Err(Failure::config(format!("constant {name} has no value")));
        }
        if let Some(e) = program.check_cfg_substitutions(&config) {
            return Err(Failure::config(format!("bad constant replacement: {e:?}")));
        }
        if let Some(e) = program.check_cfg_defs(&config) {
            use tlx_sema::CfgNameError::*;
            return Err(Failure::config(match e {
                NotDefined { what, name } => format!("the {what} {name} is not defined"),
                RequiresNoArg { what, name } => format!("the {what} {name} takes arguments"),
                IsConstant { what, name } => format!("the {what} {name} is a constant"),
                NotBothSpecAndInit => "give either SPECIFICATION or INIT and NEXT".into(),
            }));
        }
        // An invariant must be a state predicate, and so must a query atom.
        for (i, atom) in o.atoms.iter().enumerate() {
            let trial = Config {
                invariants: vec![atom_name(i)],
                ..Config::default()
            };
            if program.check_cfg_levels(&trial).is_some() {
                return Err(Failure::config(format!(
                    "{{{atom}}} in a query is not a state predicate"
                )));
            }
        }
        if !o.atoms.is_empty() {
            config.properties.push(PROBE.into());
        }
        let interpreter =
            Interp::new(program, config).map_err(|e| Failure::config(e.to_string()))?;
        // Follow TLC where tlx would otherwise be more permissive.
        interpreter.set_compatibility(true);
        let atoms = (0..o.atoms.len())
            .map(|i| {
                interpreter
                    .root_def(&atom_name(i))
                    .ok_or_else(|| Failure::config(format!("query atom {i} was not defined")))
            })
            .collect::<Result<_, _>>()?;
        for word in ["A", "E", "AG", "EF", "AF", "EG", "G", "F", "GF", "FG"] {
            if !o.atoms.is_empty() && interpreter.root_def(word).is_some() {
                eprintln!("Warning: {word} is defined in the module, but queries read it as an operator. Write {{{word}}} for the definition.");
            }
        }
        let mut model =
            InterpModel::new(interpreter).map_err(|e| Failure::config(e.to_string()))?;
        model.compatibility = true;
        model.check_deadlock &= o.deadlock;
        model
            .check_assumes()
            .map_err(|e| Failure::new(10, format!("Error: {e}")))?;
        if !model.live.is_empty() {
            if model.has_symmetry() {
                return Err(Failure::unsupported(
                    "temporal properties and queries with SYMMETRY, which loses track of which process a fairness condition is about",
                ));
            }
            if model.view_expr().is_some() {
                if !o.atoms.is_empty() {
                    return Err(Failure::unsupported(
                        "queries with VIEW, which merges states whose futures may differ",
                    ));
                }
                say!("Warning: temporal properties are checked on states merged by VIEW. As in TLC, the verdict is only right if merged states behave alike.");
            }
        }
        // Other temporal conditions are only recorded as premises of properties.
        if !o.atoms.is_empty()
            && model
                .live
                .props
                .iter()
                .map(|(_, f)| f)
                .ne(model.live.alone.iter())
        {
            return Err(Failure::unsupported(
                "queries on a SPECIFICATION with temporal conditions other than WF and SF",
            ));
        }
        let mut spec = Self {
            model: Arc::new(model),
            atoms,
            initial: vec![],
        };
        spec.initial = spec.initial_states()?;
        Ok(spec)
    }

    fn initial_states(&self) -> Result<Vec<State>, Failure> {
        let mut found = vec![];
        self.model
            .init_states_until(&mut |v| {
                found.push(v);
                true
            })
            .map_err(|e| Failure::new(75, format!("Error: {e}")))?;
        let mut seen = HashSet::new();
        let mut out = vec![];
        for v in found {
            if !seen.insert(v.fp) {
                continue;
            }
            let mut fault = self.judge(&v);
            if fault.is_none() {
                fault = match self.model.check_init_properties(&v) {
                    Ok(None) => None,
                    Ok(Some(name)) => Some(Fault::Property(name)),
                    Err(e) => Some(Fault::Evaluation(e.to_string())),
                };
            }
            match self.inside(&v) {
                Ok(false) if fault.is_none() => {}
                Err(e) => out.push(self.state(v, Some(Fault::Evaluation(e.to_string())))),
                _ => out.push(self.state(v, fault)),
            }
        }
        if out.is_empty() {
            return Err(Failure::config("the specification has no initial state"));
        }
        Ok(out)
    }

    fn state(&self, values: Values, fault: Option<Fault>) -> State {
        let reduced = self.model.has_symmetry() || self.model.view_expr().is_some();
        State {
            values,
            fault,
            reduced,
        }
    }

    fn judge(&self, v: &Values) -> Option<Fault> {
        for i in 0..self.model.invariant_exprs().len() {
            match self.model.check_invariant(v, i) {
                Ok(None) => {}
                Ok(Some(i)) => {
                    return Some(Fault::Invariant(self.model.invariant_names()[i].clone()))
                }
                Err(e) => return Some(Fault::Evaluation(e.to_string())),
            }
        }
        None
    }

    /// Any fault recorded on the way here, or a violated invariant.
    pub fn fault(&self, s: &State) -> Option<Fault> {
        s.fault.clone().or_else(|| self.judge(&s.values))
    }

    fn inside(&self, v: &Values) -> Result<bool, ModelError> {
        for i in 0..self.model.constraint_exprs().len() {
            if !self.model.check_constraint(v, i)? {
                return Ok(false);
            }
        }
        Ok(true)
    }

    /// The state to record for a successor, or None if a constraint excludes it.
    fn admit(&self, s: &Values, t: Values) -> Result<Option<State>, ModelError> {
        for i in 0..self.model.action_constraint_exprs().len() {
            if !self.model.check_action_constraint(s, &t, i)? {
                return Ok(None);
            }
        }
        for i in 0..self.model.action_property_exprs().len() {
            if !self.model.check_action_property(s, &t, i)? {
                let name = self.model.action_property_names()[i].clone();
                return Ok(Some(self.state(t, Some(Fault::Property(name)))));
            }
        }
        // TLC checks invariants on states a CONSTRAINT excludes, but neither
        // counts nor expands them.
        if !self.inside(&t)? {
            let fault = self.judge(&t);
            return Ok(fault.map(|f| self.state(t, Some(f))));
        }
        Ok(Some(self.state(t, None)))
    }

    pub fn is_temporal(&self) -> bool {
        !self.model.live.is_empty()
    }
    pub fn show(&self, s: &State) -> String {
        self.model.render(&s.values)
    }
    pub fn action(&self, step: &Step) -> &str {
        step.action.map_or("", |i| &self.model.action_names()[i])
    }

    fn state_atom(&self, i: usize, errors: &Errors) -> impl Fn(&State) -> bool + 'static {
        let (m, errors) = (self.model.clone(), errors.clone());
        move |s| {
            let r = m
                .live
                .eval_state_atom(&m.ip, i, &s.values.vals, s.values.level);
            errors.unwrap(r.map_err(|e| e.to_string()))
        }
    }
    fn action_atom(&self, i: usize, errors: &Errors) -> impl Fn(&State, &State) -> bool + 'static {
        let (m, errors) = (self.model.clone(), errors.clone());
        move |s, t| {
            let r =
                m.live
                    .eval_action_atom(&m.ip, i, &s.values.vals, &t.values.vals, s.values.level);
            errors.unwrap(r.map_err(|e| e.to_string()))
        }
    }

    /// WF and SF of the SPECIFICATION, with TLA+'s own ENABLED.
    pub fn fairness(&self, errors: &Errors) -> Vec<Fairness<State, Step>> {
        self.model
            .live
            .fairness
            .iter()
            .enumerate()
            .map(|(k, f)| {
                let taken = self.action_atom(f.taken as usize, errors);
                // Judge the step itself. VIEW may store another state for its target.
                let taken = move |s: &State, step: &Step, _: &State| taken(s, &step.to);
                let class = if f.strong {
                    Fairness::strong(format!("SF {}", k + 1), taken)
                } else {
                    Fairness::weak(format!("WF {}", k + 1), taken)
                };
                class.enabled(self.state_atom(f.enabled as usize, errors))
            })
            .collect()
    }

    /// Temporal properties named by PROPERTY.
    pub fn properties(&self, errors: &Errors) -> Vec<(String, Formula<State, Step>)> {
        self.model
            .live
            .props
            .iter()
            .filter(|(name, _)| name != PROBE)
            .map(|(name, f)| (name.clone(), self.formula(f, errors)))
            .collect()
    }
    fn formula(&self, f: &Ltl, errors: &Errors) -> Formula<State, Step> {
        let go = |f: &Ltl| self.formula(f, errors);
        match f {
            Ltl::True => Formula::constant(true),
            Ltl::False => Formula::constant(false),
            Ltl::State(i) => {
                Formula::state(format!("state {i}"), self.state_atom(*i as usize, errors))
            }
            Ltl::Action(i) => {
                let holds = self.action_atom(*i as usize, errors);
                Formula::step(format!("action {i}"), move |s, step, t| {
                    holds(s, step.map_or(t, |step: &Step| &step.to))
                })
            }
            Ltl::Not(p) => go(p).implies(Formula::constant(false)),
            Ltl::And(ps) => Formula::all(ps.iter().map(go)),
            Ltl::Or(ps) => Formula::any(ps.iter().map(go)),
            Ltl::Always(p) => go(p).always(),
            Ltl::Eventually(p) => go(p).eventually(),
        }
    }

    pub fn atom(&self, i: usize, errors: &Errors) -> CtlStar<State> {
        let (m, errors, def) = (self.model.clone(), errors.clone(), self.atoms[i]);
        CtlStar::state(format!("atom {i}"), move |s: &State| {
            let r = m.ip.eval_def_in_state(def, &s.values.vals);
            errors.unwrap(match r {
                Ok(v) => match v.to_string().as_str() {
                    "TRUE" => Ok(true),
                    "FALSE" => Ok(false),
                    other => Err(format!("a query atom has the value {other}, not a Boolean")),
                },
                Err(e) => Err(e.to_string()),
            })
        })
    }
}

fn lines<T: fmt::Display>(es: impl Iterator<Item = T>) -> String {
    es.map(|e| e.to_string()).collect::<Vec<_>>().join("\n")
}

/// Refuse what would otherwise be ignored or could mislead.
fn supported(c: &Config, queries: bool) -> Result<(), Failure> {
    if !c.postconditions.is_empty() {
        return Err(Failure::unsupported("POSTCONDITION"));
    }
    if !c.possible.is_empty() {
        return Err(Failure::unsupported("_POSSIBLE"));
    }
    if queries && !(c.constraints.is_empty() && c.action_constraints.is_empty()) {
        return Err(Failure::unsupported(
            "queries with CONSTRAINT or ACTION_CONSTRAINT, which cut off futures the query asks about. Bound the model in Next or through its constants",
        ));
    }
    Ok(())
}

impl Model for Spec {
    type State = State;
    type Action = Step;
    fn init_states(&self) -> Vec<State> {
        self.initial.clone()
    }
    fn actions(&self, s: &State, out: &mut Vec<Step>) {
        if s.fault.is_some() {
            return;
        }
        let stop = |fault, action| Step {
            action,
            to: self.state(s.values.clone(), Some(fault)),
        };
        let mut any = false;
        for i in 0..self.model.actions().len() {
            let r = self.model.successors_of(&s.values, i, &mut |t, _| {
                any = true;
                match self.admit(&s.values, t) {
                    Ok(None) => {}
                    Ok(Some(to)) => out.push(Step {
                        action: Some(i),
                        to,
                    }),
                    Err(e) => out.push(stop(Fault::Evaluation(e.to_string()), Some(i))),
                }
                true
            });
            if let Err(e) = r {
                out.push(stop(Fault::Evaluation(e.to_string()), Some(i)));
                return;
            }
        }
        if !any && self.model.check_deadlock {
            out.push(stop(Fault::Deadlock, None));
        }
    }
    fn next_state(&self, _: &State, a: Step) -> Option<State> {
        Some(a.to)
    }
    fn properties(&self) -> Vec<Property<Self>> {
        vec![Property::always("no fault", |m, s| m.fault(s).is_none())]
    }
}
