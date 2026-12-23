//! Branching-time queries: CTL* over TLA+ state predicates.
//!
//! TLA+ has no path quantifiers, so queries live outside the module. Atoms are
//! names defined in the specification or any TLA+ state expression in braces.
use stateright::temporal::CtlStar;

#[derive(Clone, Debug, PartialEq)]
pub enum Query {
    /// Index into the atom list built while parsing.
    Atom(usize),
    Not(Box<Query>),
    And(Box<Query>, Box<Query>),
    Or(Box<Query>, Box<Query>),
    Implies(Box<Query>, Box<Query>),
    LeadsTo(Box<Query>, Box<Query>),
    Until(Box<Query>, Box<Query>),
    WeakUntil(Box<Query>, Box<Query>),
    Always(Box<Query>),
    Eventually(Box<Query>),
    Forall(Box<Query>),
    Exists(Box<Query>),
}
use Query::*;

#[derive(Clone, Debug, PartialEq)]
enum Token {
    Word(String),
    Expr(String),
    Op(&'static str),
}

const OPS: [&str; 9] = ["/\\", "\\/", "=>", "~>", "[]", "<>", "~", "(", ")"];

fn lex(text: &str) -> Result<Vec<Token>, String> {
    let mut out = vec![];
    let mut rest = text.trim_start();
    while let Some(c) = rest.chars().next() {
        let used = if c == '{' {
            let end = closing(rest).ok_or("a { has no matching }")?;
            let expr = rest[1..end].trim();
            if expr.is_empty() {
                return Err("empty expression {}".into());
            }
            out.push(Token::Expr(expr.into()));
            end + 1
        } else if let Some(op) = OPS.iter().find(|op| rest.starts_with(**op)) {
            out.push(Token::Op(op));
            op.len()
        } else if c.is_ascii_alphanumeric() || c == '_' {
            let end = rest
                .find(|c: char| !(c.is_ascii_alphanumeric() || c == '_' || c == '!'))
                .unwrap_or(rest.len());
            out.push(Token::Word(rest[..end].into()));
            end
        } else {
            return Err(format!(
                "unexpected {c:?}. Put TLA+ expressions in braces, as in AG EF {{x = 0}}"
            ));
        };
        rest = rest[used..].trim_start();
    }
    Ok(out)
}

/// The } matching an opening brace, skipping TLA+ strings and nested sets.
fn closing(s: &str) -> Option<usize> {
    let (mut depth, mut quoted, mut escaped) = (0, false, false);
    for (i, c) in s.char_indices() {
        match c {
            _ if escaped => escaped = false,
            '\\' if quoted => escaped = true,
            '"' => quoted = !quoted,
            '{' if !quoted => depth += 1,
            '}' if !quoted => {
                depth -= 1;
                if depth == 0 {
                    return Some(i);
                }
            }
            _ => {}
        }
    }
    None
}

/// Words made of A, E, F and G are operators, and so are U and W.
fn reserved(word: &str) -> bool {
    word == "U" || word == "W" || word.chars().all(|c| "AEFG".contains(c))
}

struct Parser<'a> {
    tokens: Vec<Token>,
    at: usize,
    atoms: &'a mut Vec<String>,
}

/// Parse one query. Atoms are appended to `atoms`, shared between queries.
pub fn parse(text: &str, atoms: &mut Vec<String>) -> Result<Query, String> {
    let mut p = Parser {
        tokens: lex(text)?,
        at: 0,
        atoms,
    };
    let q = p.implies()?;
    match p.tokens.get(p.at) {
        None => {}
        Some(t) => return Err(format!("unexpected {}", show(t))),
    }
    if !q.is_state() {
        return Err("put A (every path) or E (some path) in front of each temporal operator, as in A []<>P or AG EF P".into());
    }
    Ok(q)
}

fn show(t: &Token) -> String {
    match t {
        Token::Word(w) => w.clone(),
        Token::Expr(e) => format!("{{{e}}}"),
        Token::Op(o) => (*o).into(),
    }
}

impl Parser<'_> {
    fn eat(&mut self, op: &str) -> bool {
        let hit = match self.tokens.get(self.at) {
            Some(Token::Op(o)) => *o == op,
            Some(Token::Word(w)) => w == op,
            _ => false,
        };
        self.at += hit as usize;
        hit
    }
    fn implies(&mut self) -> Result<Query, String> {
        let p = self.leads_to()?;
        Ok(if self.eat("=>") {
            Implies(p.into(), self.implies()?.into())
        } else {
            p
        })
    }
    fn leads_to(&mut self) -> Result<Query, String> {
        let p = self.or()?;
        Ok(if self.eat("~>") {
            LeadsTo(p.into(), self.or()?.into())
        } else {
            p
        })
    }
    fn or(&mut self) -> Result<Query, String> {
        let mut p = self.and()?;
        while self.eat("\\/") {
            p = Or(p.into(), self.and()?.into());
        }
        Ok(p)
    }
    fn and(&mut self) -> Result<Query, String> {
        let mut p = self.until()?;
        while self.eat("/\\") {
            p = And(p.into(), self.until()?.into());
        }
        Ok(p)
    }
    fn until(&mut self) -> Result<Query, String> {
        let p = self.unary()?;
        Ok(if self.eat("U") {
            Until(p.into(), self.unary()?.into())
        } else if self.eat("W") {
            WeakUntil(p.into(), self.unary()?.into())
        } else {
            p
        })
    }
    fn unary(&mut self) -> Result<Query, String> {
        let token = self.tokens.get(self.at).cloned();
        self.at += 1;
        Ok(match token {
            None => return Err("the query ends where a formula is expected".into()),
            Some(Token::Op("~")) => Not(self.unary()?.into()),
            Some(Token::Op("[]")) => Always(self.unary()?.into()),
            Some(Token::Op("<>")) => Eventually(self.unary()?.into()),
            Some(Token::Op("(")) => {
                let p = self.implies()?;
                if !self.eat(")") {
                    return Err("a ( has no matching )".into());
                }
                p
            }
            Some(Token::Word(w)) if w != "U" && w != "W" && reserved(&w) => {
                let mut p = self.unary()?;
                for c in w.chars().rev() {
                    let q = Box::new(p);
                    p = match c {
                        'A' => Forall(q),
                        'E' => Exists(q),
                        'G' => Always(q),
                        _ => Eventually(q),
                    };
                }
                p
            }
            Some(Token::Word(w)) if w == "X" || w == "AX" || w == "EX" => {
                return Err(
                    "there is no next operator, because TLA+ behaviors may stutter at any time"
                        .into(),
                )
            }
            Some(Token::Word(w)) if !reserved(&w) => self.atom(w),
            Some(Token::Expr(e)) => self.atom(e),
            Some(t) => return Err(format!("unexpected {}", show(&t))),
        })
    }
    fn atom(&mut self, text: String) -> Query {
        let i = self.atoms.iter().position(|a| *a == text);
        Atom(i.unwrap_or_else(|| {
            self.atoms.push(text);
            self.atoms.len() - 1
        }))
    }
}

impl Query {
    /// State formulas have a truth value at a state, without choosing a path.
    pub fn is_state(&self) -> bool {
        match self {
            Atom(_) | Forall(_) | Exists(_) => true,
            Not(p) => p.is_state(),
            And(p, q) | Or(p, q) | Implies(p, q) => p.is_state() && q.is_state(),
            _ => false,
        }
    }
    /// The state formula `p` if this query is `A []p`.
    pub fn everywhere(&self) -> Option<&Query> {
        match self {
            Forall(p) => match &**p {
                Always(q) if q.is_state() => Some(q),
                _ => None,
            },
            _ => None,
        }
    }
    pub fn formula<S>(&self, atom: &impl Fn(usize) -> CtlStar<S>) -> CtlStar<S> {
        let f = |q: &Query| q.formula(atom);
        match self {
            Atom(i) => atom(*i),
            Not(p) => !f(p),
            And(p, q) => f(p).and(f(q)),
            Or(p, q) => f(p).or(f(q)),
            Implies(p, q) => f(p).implies(f(q)),
            LeadsTo(p, q) => f(p).leads_to(f(q)),
            Until(p, q) => f(p).until(f(q)),
            WeakUntil(p, q) => f(p).weak_until(f(q)),
            Always(p) => f(p).always(),
            Eventually(p) => f(p).eventually(),
            Forall(p) => f(p).forall(),
            Exists(p) => f(p).exists(),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn ok(s: &str) -> (Query, Vec<String>) {
        let mut atoms = vec![];
        let q = parse(s, &mut atoms).unwrap_or_else(|e| panic!("{s}: {e}"));
        (q, atoms)
    }
    fn same(a: &str, b: &str) {
        assert_eq!(ok(a), ok(b), "{a} and {b}");
    }
    #[test]
    fn spellings_agree() {
        same("AGEF p", "A [] (E <> p)");
        same("AG EF p", "A(G(E(F(p))))");
        same("A G F p", "A []<>p");
    }
    #[test]
    fn precedence_follows_tla() {
        same("E (GF p /\\ GF q)", "E ((G F p) /\\ (G F q))");
        same("A (p \\/ q /\\ r)", "A (p \\/ (q /\\ r))");
        same("p => q => r", "p => (q => r)");
        same("A (p => q ~> r)", "A (p => (q ~> r))");
        same("E (~p U q /\\ r)", "E (((~p) U q) /\\ r)");
    }
    #[test]
    fn braces_hold_any_expression() {
        let (_, atoms) =
            ok(r#"AG EF {pc["a"] \in {"}", "done"}} /\ EF Inner!Ok /\ EF {x \in {1}}"#);
        assert_eq!(
            atoms,
            [r#"pc["a"] \in {"}", "done"}"#, "Inner!Ok", r"x \in {1}"]
        );
    }
    #[test]
    fn repeated_atoms_are_shared() {
        assert_eq!(ok("EF p /\\ AG p").1.len(), 1);
    }
    #[test]
    fn mistakes_are_explained() {
        for (text, part) in [
            ("[]p", "put A"),
            ("A p /\\ <>q", "put A"),
            ("AG EX p", "stutter"),
            ("AG EF x = 1", "braces"),
            ("AG (p", "matching )"),
            ("AG {p", "matching }"),
            ("AG", "ends where"),
            ("p q", "unexpected q"),
            ("AG U", "unexpected U"),
            ("", "ends where"),
        ] {
            let e = parse(text, &mut vec![]).expect_err(text);
            assert!(e.contains(part), "{text}: {e}");
        }
    }
    #[test]
    fn recognizes_claims_about_every_state() {
        assert!(ok("AG EF p").0.everywhere().is_some());
        assert!(ok("AG F p").0.everywhere().is_none());
        assert!(ok("EF p").0.everywhere().is_none());
    }
}
