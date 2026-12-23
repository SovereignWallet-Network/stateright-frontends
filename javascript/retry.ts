import { Model, atom, ctlStar, step, strong, ltl, reachable } from "@anrgusc/stateright";

type Packet = Readonly<{ delivered: boolean }>;
const sender = new Model<Packet>(
  [{ delivered: false }],
  (s) =>
    s.delivered
      ? []
      : [
          { action: "lose", to: s },
          { action: "deliver", to: { delivered: true } },
        ],
  (s) => s.delivered,
);
const done = atom<Packet>("done", (s) => s.delivered);
const deliver = step<Packet>("deliver", (_, a) => a === "deliver");
const report = await sender.check([
  reachable<Packet>("delivery", (s) => s.delivered),
  ltl("unfair", done.eventually()),
  ltl("fair", done.eventually(), strong(deliver)),
  ctlStar("can still deliver", done.eventually().exists().always().forAll()),
]);
for (const r of report.results) {
  if (r.trace) sender.replay(r.trace, report.mode);
  console.log(r.name, r.verdict);
}
if (
  report.results.map((r) => r.verdict).join(",") !== "Witness,Violated,Verified,Verified"
)
  throw Error("unexpected results");

// Transitions can also await a promise-based implementation.
const remote = new Model<Packet>(
  [{ delivered: false }],
  async (s) =>
    s.delivered ? [] : [{ action: "deliver", to: { delivered: true } }],
  (s) => s.delivered,
);
const { results, mode } = await remote.check([
  reachable<Packet>("remote delivery", (s) => s.delivered),
]);
if (!results[0].trace) throw Error("expected a witness");
await remote.replayAsync(results[0].trace, mode);
console.log(results[0].name, results[0].verdict);
