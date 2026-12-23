//! Run the command on small specifications and check status and output.
use std::{
    path::PathBuf,
    process::Command,
    sync::atomic::{AtomicUsize, Ordering},
};

struct Case(PathBuf);
impl Drop for Case {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}
impl Case {
    fn new(body: &str, config: &str) -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let id = NEXT.fetch_add(1, Ordering::Relaxed);
        let dir = std::env::temp_dir().join(format!("tla-test-{}-{id}", std::process::id()));
        std::fs::create_dir(&dir).unwrap();
        let module = format!("---- MODULE M ----\nEXTENDS Naturals\n{body}\n====\n");
        std::fs::write(dir.join("M.tla"), module).unwrap();
        std::fs::write(dir.join("M.cfg"), config).unwrap();
        Self(dir)
    }
    #[track_caller]
    fn expect(&self, args: &[&str], code: i32, parts: &[&str]) -> String {
        let module = self.0.join("M.tla");
        run(args, module.to_str().unwrap(), code, parts)
    }
}

#[track_caller]
fn run(args: &[&str], module: &str, code: i32, parts: &[&str]) -> String {
    let out = Command::new(env!("CARGO_BIN_EXE_stateright-tla"))
        .args(args)
        .arg(module)
        .output()
        .unwrap();
    let text = String::from_utf8(out.stdout).unwrap() + &String::from_utf8(out.stderr).unwrap();
    assert_eq!(out.status.code(), Some(code), "{text}");
    for part in parts {
        assert!(text.contains(part), "no {part:?} in\n{text}");
    }
    text
}

const COUNTER: &str = "VARIABLE x
Init == x = 0
Up == x < 3 /\\ x' = x + 1
Reset == x = 3 /\\ x' = 0
Next == Up \\/ Reset
Spec == Init /\\ [][Next]_x /\\ WF_x(Next)
Small == x < 3
Bounded == x <= 3
Rises == [][x' = x + 1]_x
StartsAtOne == x = 1
Returns == []<>(x = 0)
Top == x < 2
Named == x";
const SPEC: &str = "SPECIFICATION Spec\n";
const OK: &str = "No error has been found.";

#[test]
fn safety() {
    let c = Case::new(COUNTER, &format!("{SPEC}INVARIANT Bounded"));
    c.expect(&[], 0, &[OK, "5 states generated, 4 distinct"]);
    c.expect(&["-workers", "2"], 0, &[OK, "4 distinct"]);
    let c = Case::new(COUNTER, &format!("{SPEC}INVARIANT Bounded Small"));
    for args in [&[][..], &["--query", "AG EF Small"], &["--max-states", "9"]] {
        let out = c.expect(
            args,
            12,
            &["Invariant Small is violated", "State 4: Up\nx = 3"],
        );
        assert!(!out.contains("State 5") && !out.contains(OK), "{out}");
    }
}

#[test]
fn deadlock() {
    let c = Case::new(
        "VARIABLE x\nInit == x = 0\nNext == x < 2 /\\ x' = x + 1",
        "INIT Init\nNEXT Next",
    );
    for args in [&[][..], &["--query", "EF {x = 2}"]] {
        let out = c.expect(args, 11, &["Deadlock reached", "State 3: Next\nx = 2"]);
        assert!(!out.contains("State 4"), "{out}");
    }
    c.expect(&["-deadlock"], 0, &[OK, "3 distinct"]);
}

#[test]
fn safety_properties() {
    let c = Case::new(COUNTER, &format!("{SPEC}PROPERTY Rises"));
    c.expect(
        &[],
        12,
        &["Property Rises is violated", "State 5: Reset\nx = 0"],
    );
    let c = Case::new(COUNTER, &format!("{SPEC}PROPERTY StartsAtOne"));
    c.expect(
        &[],
        12,
        &["Property StartsAtOne is violated", "State 1: Initial"],
    );
}

#[test]
fn linear_time_uses_fairness() {
    let c = Case::new(COUNTER, &format!("{SPEC}PROPERTY Returns"));
    c.expect(&[], 0, &["Holds: Returns", OK]);
    let c = Case::new(COUNTER, "INIT Init\nNEXT Next\nPROPERTY Returns");
    c.expect(
        &[],
        13,
        &[
            "Temporal property Returns was violated",
            "Stuttering forever",
        ],
    );
}

/// Properties share the fairness values, but not those of a failed evaluation.
#[test]
fn every_property_reports_a_fairness_error() {
    let body = "VARIABLE x
Next == x' = 1 - x
Spec == x = 0 /\\ [][Next]_x /\\ WF_x(Next /\\ 1 \\div x' = 1)
First == []<>(x = 0)
Second == []<>(x = 1)";
    let c = Case::new(body, &format!("{SPEC}PROPERTIES First Second"));
    c.expect(
        &[],
        75,
        &[
            "evaluation failed in Temporal property First",
            "evaluation failed in Temporal property Second",
        ],
    );
}

/// tlx drops fairness when the configuration lists no temporal PROPERTY.
#[test]
fn queries_use_fairness_without_a_property() {
    let c = Case::new(COUNTER, SPEC);
    c.expect(
        &["--query", "AG AF {x = 3}"],
        0,
        &["Holds: AG AF {x = 3}", OK],
    );
    let c = Case::new(COUNTER, "INIT Init\nNEXT Next");
    c.expect(&["--query", "AG AF {x = 3}"], 13, &["Stuttering forever"]);
    c.expect(&["--query", "AG EF {x = 3}"], 0, &[OK]);
}

#[test]
fn every_query_is_answered() {
    let c = Case::new(COUNTER, &format!("{SPEC}PROPERTY Returns"));
    let q = [
        "--query",
        "EF {x = 9}",
        "--query",
        "AG EF Small",
        "--query",
        "A (Small U ~Small)",
    ];
    let out = c.expect(
        &q,
        13,
        &[
            "Holds: Returns",
            "Query EF {x = 9} was violated",
            "No single behavior shows why",
            "Holds: AG EF Small",
            "Holds: A (Small U ~Small)",
        ],
    );
    assert!(!out.contains(OK), "{out}");
}

#[test]
fn service_example() {
    let dir = concat!(env!("CARGO_MANIFEST_DIR"), "/specs/");
    let (module, queries) = (format!("{dir}Service.tla"), format!("{dir}Service.ctl"));
    let config = |name: &str| format!("{dir}{name}.cfg");
    run(
        &["--queries", &queries],
        &module,
        0,
        &[OK, "8 states generated, 4 distinct"],
    );
    run(
        &["--config", &config("ServiceWedge"), "--queries", &queries],
        &module,
        13,
        &[
            "Query AG EF Up was violated",
            "State 3: Crash\nstatus = \"wedged\"\nThe formula after AG is false",
            "Holds: E (",
        ],
    );
    run(
        &["--config", &config("ServiceLive")],
        &module,
        13,
        &["Back to state"],
    );
}

#[test]
fn symmetry_reduces_and_blocks_temporal_checks() {
    let c = Case::new(
        "T == INSTANCE TLC
CONSTANT Procs
VARIABLE on
Init == on = {}
Next == \\E p \\in Procs \\ on : on' = on \\union {p}
Spec == Init /\\ [][Next]_on
Perms == T!Permutations(Procs)
All == <>(on = Procs)",
        "SPECIFICATION Spec\nCONSTANT Procs = {a, b, c}\nSYMMETRY Perms\nCHECK_DEADLOCK FALSE",
    );
    c.expect(&[], 0, &["4 distinct"]);
    c.expect(
        &["--query", "AG EF {on = Procs}"],
        1,
        &["not supported", "SYMMETRY"],
    );
}

/// The step from 2 reaches 3, but VIEW stores it as 0. It must still count as
/// a step that adds one.
#[test]
fn view_judges_the_real_step() {
    let c = Case::new(
        "VARIABLE x
Init == x = 0
Add == x' = x + 1
Spec == Init /\\ [][Add]_x /\\ WF_x(Add)
Phase == x % 3
Live == []<><<Add /\\ x % 3 = 2>>_x",
        "SPECIFICATION Spec\nVIEW Phase\nPROPERTY Live",
    );
    c.expect(&[], 0, &["Warning", "Holds: Live", "3 distinct"]);
    let query = ["--query", "AG EF {x % 3 = 1}"];
    c.expect(&query, 1, &["not supported", "VIEW"]);
}

#[test]
fn constraints() {
    let body = "VARIABLE x\nInit == x = 0\nNext == x' = x + 1\nFew == x < 5\nLow == x < 5";
    let config = "INIT Init\nNEXT Next\nCONSTRAINT Few";
    let c = Case::new(body, config);
    c.expect(&[], 0, &["5 distinct"]);
    c.expect(
        &["--query", "EF {x = 9}"],
        1,
        &["not supported", "CONSTRAINT"],
    );
    // TLC checks invariants on the states just outside the constraint.
    let c = Case::new(body, &format!("{config}\nINVARIANT Low"));
    c.expect(&[], 12, &["Invariant Low", "State 6: Next\nx = 5"]);
}

#[test]
fn nothing_is_silently_ignored() {
    let c = Case::new(COUNTER, &format!("{SPEC}POSTCONDITION Bounded"));
    c.expect(&[], 1, &["not supported: POSTCONDITION"]);
    // The query would not see the extra premise.
    let c = Case::new(
        &format!("{COUNTER}\nOdd == Spec /\\ []<>(x = 1)"),
        "SPECIFICATION Odd",
    );
    c.expect(
        &["--query", "AG EF Small"],
        1,
        &["not supported", "other than WF and SF"],
    );
    let c = Case::new(
        "VARIABLE x\nInit == x = 0\nNext == x' = x + 1",
        "INIT Init\nNEXT Next",
    );
    let out = c.expect(&["--max-states", "50"], 1, &["Inconclusive"]);
    assert!(!out.contains(OK), "{out}");
}

#[test]
fn mistakes_are_explained() {
    let c = Case::new(COUNTER, SPEC);
    for (query, code, part) in [
        (
            "AG EF Missing",
            150,
            "in the query expression {Missing}: Unknown operator",
        ),
        (
            "AG EF Small /\\ EF {x = }",
            150,
            "in the query expression {x =}",
        ),
        ("AG EF {x' = 1}", 151, "not a state predicate"),
        ("AG EF {Returns}", 151, "not a state predicate"),
        ("AG EF Named", 75, "not a Boolean"),
        ("AG EF {x = \"a\"}", 75, "evaluation failed"),
        ("[]Small", 2, "put A (every path)"),
    ] {
        let out = c.expect(&["--query", query], code, &[part]);
        assert!(!out.contains(OK), "{out}");
    }
    let c = Case::new(
        &format!("{COUNTER}\nBroken == x < 2 \\/ x = \"a\""),
        &format!("{SPEC}INVARIANT Broken"),
    );
    c.expect(&[], 75, &["evaluation failed", "State 3: Up\nx = 2"]);
    let c = Case::new(COUNTER, &format!("{SPEC}INVARIANT Nope"));
    c.expect(&[], 151, &["the invariant Nope is not defined"]);
    run(&["--bogus"], "M.tla", 2, &["unknown option", "Usage"]);
    run(&[], "NoSuch.tla", 151, &["NoSuch.cfg"]);
}
