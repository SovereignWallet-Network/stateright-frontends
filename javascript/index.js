import { spawn } from "node:child_process";
import { createInterface } from "node:readline";

const engines = new Map([
  ["both", "stateright-both"],
  ["stateright", "stateright-upstream"],
  ["stateright-tl", "stateright-engine"],
]);
const version = "stateright/2";
const requireValue = (ok, why) => {
  if (!ok) throw new Error(why);
};
const label = (s) => {
  requireValue(typeof s === "string" && s.length, "nonempty name required");
  return s;
};

export class Formula {
  constructor(op, args = [], name = "", fn) {
    this.op = op;
    this.args = Object.freeze(args);
    this.name = name;
    this.fn = fn;
    Object.freeze(this);
  }
  not() {
    return new Formula("not", [this]);
  }
  next() {
    return new Formula("next", [this]);
  }
  always() {
    return new Formula("always", [this]);
  }
  eventually() {
    return new Formula("eventually", [this]);
  }
  exists() {
    return new Formula("exists", [this]);
  }
  forAll() {
    return new Formula("forall", [this]);
  }
  and(b) {
    return new Formula("and", [this, b]);
  }
  or(b) {
    return new Formula("or", [this, b]);
  }
  implies(b) {
    return new Formula("implies", [this, b]);
  }
  until(b) {
    return new Formula("until", [this, b]);
  }
  weakUntil(b) {
    return new Formula("weak_until", [this, b]);
  }
  release(b) {
    return new Formula("release", [this, b]);
  }
  leadsTo(b) {
    return new Formula("leads_to", [this, b]);
  }
}
export const atom = (name, p) => new Formula("state", [], label(name), p);
export const step = (name, p) => new Formula("step", [], label(name), p);
export const weak = (taken) => ({ taken, strong: false });
export const strong = (taken) => ({ taken, strong: true });
export const invariant = (name, p) => ({
  name,
  kind: "invariant",
  formula: atom(name, p),
});
export const reachable = (name, p) => ({
  name,
  kind: "reach",
  formula: atom(name, p),
});
export const alwaysReachable = (name, p) => ({
  name,
  kind: "recover",
  formula: atom(name, p),
});
export const ctlStar = (name, formula, ...fair) => ({
  name,
  kind: "ctlstar",
  formula,
  fair,
});
export const ltl = (name, formula, ...fair) => ({
  name,
  kind: "ltl",
  formula,
  fair,
});

function compile(props) {
  const ids = new Map(),
    nodes = [],
    state = [],
    step = [];
  function visit(f) {
    if (ids.has(f)) return ids.get(f);
    requireValue(f instanceof Formula, "missing formula");
    const [left = 0, right = 0] = f.args.map(visit);
    const id = nodes.length;
    if (f.op === "state" || f.op === "step") {
      requireValue(typeof f.fn === "function", "missing predicate");
      (f.op === "step" ? step : state).push([id, f.fn]);
    }
    nodes.push({ op: f.op, name: f.name, left, right });
    ids.set(f, id);
    return id;
  }
  requireValue(
    props.length &&
      new Set(props.map((p) => label(p.name))).size === props.length,
    "expected distinct properties",
  );
  const queries = props.map((p) => ({
    kind: p.kind,
    root: visit(p.formula),
    fair: (p.fair ?? []).map((a) => ({ id: visit(a.taken), strong: a.strong })),
  }));
  return { queries, nodes, state, step };
}
function truth(list, ...args) {
  const out = [];
  for (const [id, p] of list) {
    const b = p(...args);
    requireValue(typeof b === "boolean", "predicate must return boolean");
    if (b) out.push(id);
  }
  return out;
}
// A block ends early at this many words, so large rows do not pile up.
const blockWords = 1 << 18;
// Encodes blocks of rows. Rows name each distinct action and truth list by number.
class Rows {
  words = [];
  #kinds = { states: new Map(), actions: new Map() };
  #added = { states: [], actions: [] }; // Kinds the engine has not seen.
  #kind(set, name, truth) {
    // The suffix after the last NUL has digits and commas only.
    const key = truth.length ? name + "\0" + truth : name + "\0";
    let id = this.#kinds[set].get(key);
    if (id === undefined) {
      if (set === "actions") label(name);
      id = this.#kinds[set].size;
      this.#kinds[set].set(key, id);
      this.#added[set].push(set === "actions" ? { name, truth } : truth);
    }
    return id;
  }
  start(truth, length) {
    this.words.push(this.#kind("states", "", truth), length);
  }
  step(action, truth, to) {
    label(action);
    this.words.push(this.#kind("actions", action, truth), to);
  }
  encode(count) {
    const { states, actions } = this.#added;
    const text =
      states.length || actions.length ? JSON.stringify(this.#added) : "";
    this.#added = { states: [], actions: [] };
    const size = Buffer.byteLength(text);
    const out = Buffer.allocUnsafe(12 + size + 4 * this.words.length);
    out.writeUInt32LE(count, 0);
    out.writeUInt32LE(size, 4);
    out.writeUInt32LE(this.words.length, 8);
    out.write(text, 12);
    let at = 12 + size;
    for (const word of this.words) at = out.writeUInt32LE(word, at);
    this.words.length = 0;
    return out;
  }
}
const pending = (row) => typeof row?.then === "function";
// Same shape as the error that child_process reports for an aborted signal.
function aborted(signal) {
  const e = new Error("The operation was aborted", { cause: signal.reason });
  return Object.assign(e, { name: "AbortError", code: "ABORT_ERR" });
}
function validateMode(mode) {
  requireValue(["Terminal", "Tlc"].includes(mode), "invalid mode");
}

export class Model {
  constructor(initial, next, key = (s) => s) {
    this.initial = Array.from(initial);
    this.next = next;
    this.key = key;
    requireValue(
      this.initial.length && typeof next === "function",
      "invalid model",
    );
  }
  replay(trace, mode = "Terminal") {
    const walk = this.#walk(trace, mode);
    let x = walk.next();
    while (!x.done) {
      const row = this.next(x.value);
      if (pending(row)) {
        // The caller gets the error below, so a later rejection is not news.
        row.then(undefined, () => {});
        throw new Error("next returned a promise, use replayAsync");
      }
      x = walk.next(row);
    }
  }
  async replayAsync(trace, mode = "Terminal", { signal, timeout = 0 } = {}) {
    let stop, timer;
    const stopped = new Promise((_, reject) => (stop = reject));
    stopped.catch(() => {});
    const abort = () => stop(aborted(signal));
    if (signal?.aborted) throw aborted(signal);
    signal?.addEventListener("abort", abort, { once: true });
    if (timeout > 0)
      timer = setTimeout(() => stop(new Error("replay timed out")), timeout);
    try {
      const walk = this.#walk(trace, mode);
      let x = walk.next();
      while (!x.done) {
        const next = this.next(x.value);
        x = walk.next(
          pending(next) ? await Promise.race([stopped, next]) : next,
        );
      }
    } finally {
      clearTimeout(timer);
      signal?.removeEventListener("abort", abort);
    }
  }
  // Yields each state to expand and receives its transitions.
  *#walk(trace, mode) {
    validateMode(mode);
    const i = this.initial.findIndex(
      (x) => this.key(x) === this.key(trace.start),
    );
    requireValue(i >= 0, "invalid start");
    let s = this.initial[i];
    for (const hops of [trace.prefix, trace.cycle]) {
      const entry = this.key(s);
      for (const h of hops) {
        const row = [...(yield s)];
        if (h.slot === -1) {
          requireValue(
            h.action === "" && (mode === "Tlc" || !row.length),
            "illegal stutter",
          );
        } else {
          requireValue(
            Number.isSafeInteger(h.slot) &&
              h.slot >= 0 &&
              h.action &&
              row[h.slot]?.action === h.action,
            "invalid slot/action",
          );
          s = row[h.slot].to;
        }
        requireValue(this.key(s) === this.key(h.to), "invalid target");
      }
      if (hops === trace.cycle)
        requireValue(entry === this.key(s), "open cycle");
    }
  }
  async check(
    props,
    {
      backend = "stateright-tl",
      mode = "Terminal",
      limits = {},
      engine,
      signal,
      timeout = 0,
    } = {},
  ) {
    validateMode(mode);
    requireValue(engines.has(backend), "invalid backend");
    const plan = compile(props),
      states = [],
      ids = new Map(),
      bounds = {};
    for (const [k, v] of Object.entries(limits)) {
      requireValue(
        ["states", "edges", "depth", "product_nodes", "product_edges"].includes(
          k,
        ) &&
          Number.isSafeInteger(v) &&
          v >= 0,
        "invalid limit",
      );
      if (v) bounds[k] = v;
    }
    const intern = (s) => {
      const k = this.key(s);
      requireValue(!Number.isNaN(k), "NaN state key");
      if (!ids.has(k)) {
        ids.set(k, states.length);
        states.push(s);
      }
      return ids.get(k);
    };
    const state = (id) => {
      requireValue(
        Number.isSafeInteger(id) && id >= 0 && id < states.length,
        "unknown state",
      );
      return states[id];
    };
    const req = {
      version,
      mode,
      limits: bounds,
      initial: this.initial.map(intern),
      nodes: plan.nodes,
      queries: plan.queries,
    };
    const started = performance.now();
    const child = spawn(engine ?? engines.get(backend), [], {
      stdio: ["pipe", "pipe", "inherit"],
      signal,
      timeout,
      killSignal: "SIGKILL",
    });
    let error;
    const closed = new Promise((resolve) => child.once("close", resolve));
    // Lets an abort, timeout or engine crash interrupt a pending transition.
    const stopped = closed.then(() => {
      throw error ?? new Error("engine exited during a transition");
    });
    stopped.catch(() => {});
    child.on("error", (e) => {
      error = e;
    });
    child.stdin.on("error", (e) => {
      error = e;
    });
    const lines = createInterface({ input: child.stdout, crlfDelay: Infinity });
    const rows = new Rows();
    const expand = async (s) => {
      const next = this.next(s);
      const row = [
        ...(pending(next) ? await Promise.race([next, stopped]) : next),
      ];
      rows.start(truth(plan.state, s), row.length);
      for (const { action, to } of row) {
        const id = intern(to);
        rows.step(action, truth(plan.step, s, action, to), id);
      }
    };
    let msg, failed;
    try {
      child.stdin.write(JSON.stringify(req) + "\n");
      for await (const line of lines) {
        const x = JSON.parse(line);
        requireValue(x.version === version, "protocol mismatch");
        if (!("expand" in x)) {
          msg = x;
          break;
        }
        const { expand: first, count } = x;
        state(first);
        requireValue(Number.isSafeInteger(count) && count > 0, "invalid count");
        let n = 0;
        while (
          n < count &&
          first + n < states.length &&
          rows.words.length < blockWords
        ) {
          if (failed && first + n === failed.id) {
            if (n) break;
            throw failed.error;
          }
          const end = rows.words.length;
          try {
            await expand(states[first + n]);
          } catch (e) {
            if (!n || error || child.exitCode !== null || child.signalCode)
              throw e;
            // Retain even a one-time rejection until the engine needs this row.
            failed = { id: first + n, error: e };
            rows.words.length = end;
            break;
          }
          n++;
        }
        child.stdin.write(rows.encode(n));
      }
      child.stdin.end();
      const code = await closed;
      if (error) throw error;
      requireValue(
        code === 0 &&
          msg?.backend === backend &&
          msg.results?.length === props.length,
        "engine failed or returned invalid report",
      );
      const complete = msg.complete ?? null;
      if (complete) {
        requireValue(
          complete.states === states.length &&
            complete.edges >= complete.states &&
            complete.depth < complete.states,
          "inconsistent graph stats",
        );
        for (const k of ["states", "edges", "depth"])
          requireValue(
            Number.isSafeInteger(complete[k]) && complete[k] >= 0,
            "invalid stats",
          );
      }
      const hops = (path) => path.map((h) => ({ ...h, to: state(h.to) }));
      const results = msg.results.map(
        ({ verdict, reason = "", trace: t }, i) => {
          const { name, kind, fair } = props[i];
          if (verdict === "Inconclusive")
            requireValue(reason && !t, "missing reason");
          else
            requireValue(
              complete &&
                (kind === "reach"
                  ? ["Witness", "Unreachable"]
                  : ["Verified", "Violated"]
                ).includes(verdict) &&
                !!t === ["Witness", "Violated"].includes(verdict),
              "invalid verdict",
            );
          const trace = t
            ? {
                start: state(t.start),
                prefix: hops(t.prefix),
                cycle: hops(t.cycle),
              }
            : null;
          if (trace) {
            requireValue(
              // A fair CTL* violation may include a path. Others do not.
              (kind === "ctlstar" && fair?.length) ||
                !!trace.cycle.length === (kind === "ltl"),
              "invalid cycle",
            );
          }
          return { name, verdict, reason, trace };
        },
      );
      // One trace at a time, since a harness may not tolerate overlapping runs.
      for (const { trace } of results)
        if (trace)
          await this.replayAsync(trace, mode, {
            signal,
            // Replay gets what exploration left. Zero would mean no limit.
            timeout:
              timeout && Math.max(1, timeout - (performance.now() - started)),
          });
      return { backend, mode, complete, results };
    } finally {
      lines.close();
      if (child.exitCode === null && child.signalCode === null)
        child.kill("SIGKILL");
      await closed;
    }
  }
}
