import test from "node:test";
import assert from "node:assert/strict";
import { getEventListeners } from "node:events";
import {
  Model,
  atom,
  ctlStar,
  invariant,
  ltl,
  reachable,
  step,
  weak,
} from "@anrgusc/stateright";

for (const backend of ["stateright", "stateright-tl"])
  test(backend + " parallel edges and structural keys", async () => {
    const m = new Model(
      [{ id: 0 }, { id: 0 }, { id: 1 }],
      (s) =>
        s.id ? [] : [1, 2].map((id) => ({ action: "send Δ", to: { id } })),
      (s) => s.id,
    );
    const r = await m.check(
      [
        reachable("target", (s) => s.id === 2),
        reachable("missing", (s) => s.id === 3),
      ],
      { backend },
    );
    assert.equal(r.complete.states, 3);
    assert.equal(r.results[1].verdict, "Unreachable");
    const t = r.results[0].trace;
    assert.equal(t.prefix[0].slot, 1);
    assert.throws(() => m.replay({ ...t, start: { id: 9 } }));
    assert.throws(() => m.replay({ ...t, prefix: [], cycle: t.prefix }));
    t.prefix[0].slot = 0;
    assert.throws(() => m.replay(t));
  });
test("abort and reject callback and transport failures", async () => {
  const p = invariant("ok", () => true),
    m = new Model([0], () => []);
  await assert.rejects(
    new Model([0], () => {
      throw new Error("broken");
    }).check([p]),
    /broken/,
  );
  await assert.rejects(m.check([p, p]));
  await assert.rejects(m.check([invariant("bad", () => 1)]));
  await assert.rejects(m.check([p], { limits: { states: -1 } }));
  await assert.rejects(m.check([p], { engine: "missing-checker-7fd1" }));
  await assert.rejects(m.check([p], { signal: AbortSignal.abort() }));
});

for (const backend of ["stateright", "stateright-tl"])
  test(backend + " shared and independent CTL* path choices", async () => {
    const m = new Model([0], (s) =>
      s ? [] : [1, 2].map((to) => ({ action: "commit", to })),
    );
    const a = atom("left", (s) => s === 1).eventually();
    const b = atom("right", (s) => s === 2).eventually();
    const r = await m.check(
      [
        ctlStar("both options", a.exists().and(b.exists())),
        ctlStar("one path", a.and(b).exists()),
        ctlStar("some outcome", a.or(b).forAll()),
        ctlStar("can still go left", a.exists().always().forAll()),
        reachable("left", (s) => s === 1),
      ],
      { backend },
    );
    assert.deepEqual(
      r.results.map((x) => x.verdict),
      backend === "stateright"
        ? [...Array(4).fill("Inconclusive"), "Witness"]
        : ["Verified", "Violated", "Verified", "Violated", "Witness"],
    );

    const retry = new Model([0], (s) =>
      s
        ? []
        : [
            { action: "wait", to: 0 },
            { action: "recover", to: 1 },
          ],
    );
    const certain = atom("done", (s) => s === 1)
      .eventually()
      .forAll();
    const took = (name) => weak(step(name, (s, a) => a === name));
    const fair = await retry.check(
      [
        ctlStar("unfair", certain),
        ctlStar("fair", certain, took("recover")),
        ctlStar("irrelevant", certain, took("wait")),
      ],
      { backend },
    );
    assert.deepEqual(
      fair.results.map((x) => x.verdict),
      backend === "stateright"
        ? Array(3).fill("Inconclusive")
        : ["Violated", "Verified", "Violated"],
    );
    if (backend === "stateright-tl")
      assert.deepEqual(
        fair.results.map((x) => x.trace?.cycle.length ?? null),
        [0, null, 1],
      );
  });

for (const backend of ["stateright", "stateright-tl"])
  test(backend + " asynchronous transitions match synchronous ones", async () => {
    const rows = (s) =>
      s < 3
        ? [
            { action: "stay", to: s },
            { action: "add", to: s + 1 },
          ]
        : [];
    let active = 0,
      overlapped = false;
    const slow = new Model([0], async (s) => {
      overlapped ||= active > 0;
      active++;
      await new Promise((done) => setTimeout(done, 1));
      active--;
      return rows(s);
    });
    const props = [
      reachable("two", (s) => s === 2),
      invariant("small", (s) => s < 3),
      ltl("finishes", atom("done", (s) => s === 3).eventually()),
    ];
    const r = await slow.check(props, { backend });
    assert.deepEqual(r, await new Model([0], rows).check(props, { backend }));
    assert.deepEqual(
      r.results.map((x) => x.verdict),
      ["Witness", "Violated", "Violated"],
    );
    assert.equal(overlapped, false);
    const t = r.results[0].trace;
    await slow.replayAsync(t, r.mode);
    assert.throws(() => slow.replay(t, r.mode), /use replayAsync/);
    t.prefix[0].slot ^= 1;
    await assert.rejects(slow.replayAsync(t, r.mode), /invalid slot/);
  });
test("a requested callback failure is never retried inside a check", async () => {
  for (const backend of ["stateright", "stateright-tl"]) {
    for (const asyncMode of [false, true]) {
      let attempts = 0;
      const error = new Error("once");
      const next = (s) => {
        if (s === 2 && ++attempts === 1) throw error;
        return s < 4 ? [{ action: "step", to: s + 1 }] : [];
      };
      const m = new Model([0], asyncMode ? async (s) => next(s) : next);
      const check = () => m.check([invariant("ok", () => true)], { backend });
      await assert.rejects(check(), (e) => e === error);
      assert.equal(attempts, 1);
      assert.equal((await check()).results[0].verdict, "Verified");
    }
  }
});

test("report an error beyond a limit only when the search needs it", async () => {
  const rows = (s) => {
    if (s === 6) throw new RangeError("broken");
    return [
      { action: "go " + s, to: s + 1 },
      { action: "stay", to: s },
    ];
  };
  const p = invariant("ok", () => true);
  for (const next of [rows, async (s) => rows(s)])
    for (const backend of ["stateright", "stateright-tl"]) {
      const m = new Model([0], next);
      for (const limits of [{ states: 5 }, { depth: 5 }, { edges: 11 }]) {
        const r = await m.check([p], { backend, limits });
        assert.equal(r.results[0].verdict, "Inconclusive");
      }
      await assert.rejects(m.check([p], { backend }), RangeError);
    }
});
test("reject failed and interrupted asynchronous transitions", async () => {
  const p = invariant("ok", () => true);
  await assert.rejects(
    new Model([0], async () => {
      throw new Error("broken later");
    }).check([p]),
    /broken later/,
  );
  await assert.rejects(new Model([0], async () => 1).check([p]), TypeError);
  const abort = new AbortController();
  const stuck = new Model([0], () => {
    setTimeout(() => abort.abort(), 20);
    return new Promise(() => {});
  });
  await assert.rejects(stuck.check([p], { signal: abort.signal }), {
    name: "AbortError",
  });
  await assert.rejects(
    new Model([0], () => new Promise(() => {})).check([p], { timeout: 200 }),
    /engine exited during a transition/,
  );
});
test("interrupt an asynchronous transition that hangs during replay", async () => {
  const rows = (s) => (s < 2 ? [{ action: "add", to: s + 1 }] : []);
  // Engines may expand a state more than once, so watch for replay itself.
  const hangsOnReplay = (onHang = () => {}) => {
    let replaying = false;
    class Watched extends Model {
      replayAsync(...args) {
        replaying = true;
        return super.replayAsync(...args);
      }
    }
    return new Watched([0], async (s) => {
      if (!replaying) return rows(s);
      onHang();
      return new Promise(() => {});
    });
  };
  const p = reachable("two", (s) => s === 2);
  const abort = new AbortController();
  await assert.rejects(
    hangsOnReplay(() => setTimeout(() => abort.abort(), 20)).check([p], {
      signal: abort.signal,
    }),
    { name: "AbortError", code: "ABORT_ERR" },
  );
  await assert.rejects(
    hangsOnReplay().check([p], { timeout: 1000 }),
    /replay timed out/,
  );

  const m = new Model([0], async (s) => rows(s));
  const { results } = await m.check([p], { timeout: 60000 });
  const { trace } = results[0];
  const { signal } = new AbortController();
  await m.replayAsync(trace, "Terminal", { signal, timeout: 60000 });
  assert.equal(getEventListeners(signal, "abort").length, 0);
  await assert.rejects(
    m.replayAsync(trace, "Terminal", { signal: AbortSignal.abort() }),
    { name: "AbortError" },
  );
  const stuck = new Model([0], () => new Promise(() => {}));
  await assert.rejects(
    stuck.replayAsync(trace, "Terminal", { timeout: 20 }),
    /replay timed out/,
  );
});
