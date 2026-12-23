//! Compare two native checkers on one harness. Never promote a one-sided
//! result to agreement. Store evidence only when explicitly requested.
#[path = "../../../common/protocol.rs"]
#[allow(dead_code)]
mod protocol;
use protocol::{receive as from_client, send as to_client, *};
use serde::Deserialize;
use serde_json::{json, Value};
use std::io::{self, BufRead, BufReader, Write};
use std::process::{Child, Command, Stdio};
use std::{env, fs};
struct Worker(Child);
impl Drop for Worker {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}
fn receive(reader: &mut impl BufRead) -> Result<Value> {
    let mut line = String::new();
    if reader.read_line(&mut line)? == 0 {
        return Err("peer closed without a message".into());
    }
    Ok(serde_json::from_str(&line)?)
}
fn send(out: &mut impl Write, msg: &Value) -> Result<()> {
    serde_json::to_writer(&mut *out, msg)?;
    writeln!(out)?;
    out.flush()?;
    Ok(())
}
/// Kinds a checker has been told about. Both processes number them alike.
#[derive(Default)]
struct Sent {
    states: usize,
    actions: usize,
}
fn send_rows(
    out: &mut impl Write,
    client: &Client,
    from: usize,
    count: usize,
    sent: &mut Sent,
) -> Result<()> {
    let kinds = &client.kinds;
    let mut text = Vec::new();
    if sent.states < kinds.states.len() || sent.actions < kinds.actions.len() {
        let new = Definitions {
            states: kinds.states[sent.states..].to_vec(),
            actions: kinds.actions[sent.actions..].to_vec(),
        };
        serde_json::to_writer(&mut text, &new)?;
        (sent.states, sent.actions) = (kinds.states.len(), kinds.actions.len());
    }
    let mut body: Vec<u32> = Vec::new();
    for id in from..from + count {
        let steps = client.rows.steps(id);
        body.extend([client.rows.sources[id], u32::try_from(steps.len())?]);
        body.extend(steps.iter().flat_map(|s| [s.kind, s.to]));
    }
    let bytes = |words: &[u32]| -> Vec<u8> { words.iter().flat_map(|w| w.to_le_bytes()).collect() };
    let head = [count, text.len(), body.len()].map(u32::try_from);
    let [count, text_len, body_len] = head;
    out.write_all(&bytes(&[count?, text_len?, body_len?]))?;
    out.write_all(&text)?;
    out.write_all(&bytes(&body))?;
    out.flush()?;
    Ok(())
}
#[derive(Deserialize)]
struct Expand {
    expand: usize,
    count: usize,
}
fn run(
    binary: &str,
    backend: &str,
    req: &Value,
    client: &mut Client,
    cached: bool,
) -> Result<Value> {
    // Resolve the sibling first so a release works outside PATH.
    let sibling =
        env::current_exe()?.with_file_name(format!("{}{}", binary, env::consts::EXE_SUFFIX));
    let mut child = Worker(
        Command::new(if sibling.is_file() {
            sibling
        } else {
            binary.into()
        })
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()?,
    );
    let mut input = child.0.stdin.take().unwrap();
    let mut output = BufReader::new(child.0.stdout.take().unwrap());
    // The checkers always get blocks, whatever the client speaks.
    let mut req = req.clone();
    req["version"] = json!(BATCHED);
    send(&mut input, &req)?;
    let mut sent = Sent::default();
    loop {
        let msg = receive(&mut output)?;
        if msg["version"] != BATCHED {
            return Err("wrong child protocol".into());
        }
        if msg.get("expand").is_some() {
            let ask = Expand::deserialize(&msg)?;
            let held = client.rows.count().saturating_sub(ask.expand);
            let count = if cached && held > 0 {
                held.min(ask.count)
            } else {
                client.fetch(ask.expand, ask.count)?
            };
            send_rows(&mut input, client, ask.expand, count, &mut sent)?;
        } else {
            drop(input);
            if !child.0.wait()?.success()
                || msg["backend"] != backend
                || msg["results"].as_array().ok_or("missing results")?.len()
                    != req["queries"].as_array().ok_or("missing queries")?.len()
            {
                return Err(format!("invalid {backend} response").into());
            }
            return Ok(msg);
        }
    }
}
/// Evidence stores plain rows, so it does not depend on how they arrived.
fn evidence_rows(client: &Client) -> Vec<Value> {
    (0..client.rows.count())
        .map(|id| {
            let actions: Vec<Value> = client
                .rows
                .steps(id)
                .iter()
                .map(|s| {
                    let kind = &client.kinds.actions[s.kind as usize];
                    json!({"name":kind.name,"to":s.to,"truth":kind.truth})
                })
                .collect();
            json!({"truth":client.kinds.states[client.rows.sources[id] as usize],"actions":actions})
        })
        .collect()
}
/// A search stopped by a limit may have read a few rows past its last state,
/// and how many depends on the block size. Compare the rows both runs have.
fn same_rows(old: &[Value], new: &[Value], complete: bool) -> bool {
    let shared = if complete {
        old.len().max(new.len())
    } else {
        old.len().min(new.len())
    };
    shared > 0
        && old
            .get(..shared)
            .is_some_and(|old| Some(old) == new.get(..shared))
}
fn evidence(mut message: Value) -> Value {
    message["version"] = json!(SINGLE);
    message
}
fn main() -> Result<()> {
    let request: Value = from_client()?;
    let version = request["version"].as_str().unwrap_or_default().to_owned();
    let nodes = Vec::<Node>::deserialize(&request["nodes"])?;
    let initial = Vec::<usize>::deserialize(&request["initial"])?;
    if ![SINGLE, BATCHED].contains(&version.as_str()) {
        return Err("expected stateright/1 or stateright/2".into());
    }
    let mut client = Client::new(&version, &nodes, &initial, None)?;
    let replay = env::var_os("SR_REPLAY")
        .map(|path| -> Result<Value> {
            Ok(serde_json::from_reader(BufReader::new(fs::File::open(
                path,
            )?))?)
        })
        .transpose()?;
    let tl = run(
        "stateright-engine",
        "stateright-tl",
        &request,
        &mut client,
        false,
    )?;
    let up = run(
        "stateright-upstream",
        "stateright",
        &request,
        &mut client,
        env::var_os("SR_CACHE_ROWS").as_deref() == Some(std::ffi::OsStr::new("1")),
    )?;
    let mut merged = tl.clone();
    merged["version"] = json!(version);
    merged["backend"] = json!("both");
    let mut mismatch = Vec::new();
    for k in ["states", "edges", "depth"] {
        if tl["complete"][k] != up["complete"][k] {
            mismatch.push(format!("graph {k} differs"))
        }
    }
    for (i, r) in merged["results"]
        .as_array_mut()
        .unwrap()
        .iter_mut()
        .enumerate()
    {
        let a = &tl["results"][i];
        let b = &up["results"][i];
        if a["verdict"] == "Inconclusive" || b["verdict"] == "Inconclusive" {
            let summary = |x: &Value| {
                format!(
                    "{} {}",
                    x["verdict"].as_str().unwrap_or("?"),
                    x["reason"].as_str().unwrap_or("")
                )
                .trim_end()
                .to_owned()
            };
            *r = json!({"verdict":"Inconclusive","reason":format!("TL={} | upstream={}",summary(a),summary(b))});
        } else if a["verdict"] != b["verdict"] {
            mismatch.push(format!(
                "query {i}: TL {} vs upstream {}",
                a["verdict"], b["verdict"]
            ));
        }
    }
    let request = evidence(request);
    let complete = tl.get("complete").is_some() || up.get("complete").is_some();
    if let Some(old) = replay {
        if old["format"] != "sr-evidence/1"
            || old["request"] != request
            || !old["rows"]
                .as_array()
                .is_some_and(|rows| same_rows(rows, &evidence_rows(&client), complete))
        {
            return Err("recorded model, formula, or successor table changed".into());
        }
        for (k, new) in [("tl", &tl), ("upstream", &up)] {
            let before = old[k]["results"]
                .as_array()
                .ok_or("missing saved verdicts")?;
            if before.len() != new["results"].as_array().unwrap().len()
                || before
                    .iter()
                    .enumerate()
                    .any(|(i, r)| r["verdict"] != new["results"][i]["verdict"])
            {
                mismatch.push(format!("{k} changed since recording"))
            }
        }
    }
    if let Some(path) = env::var_os("SR_RECORD") {
        let mut writer = io::BufWriter::new(fs::File::create_new(path)?);
        serde_json::to_writer(
            &mut writer,
            &json!({"format":"sr-evidence/1","request":request,"rows":evidence_rows(&client),"tl":evidence(tl),"upstream":evidence(up),"differences":mismatch}),
        )?;
        writer.flush()?;
    }
    if !mismatch.is_empty() {
        return Err(mismatch.join(", ").into());
    }
    to_client(merged)
}
