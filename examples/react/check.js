import assert from "node:assert/strict";
import { atom, invariant, ltl, reachable } from "@anrgusc/stateright";
import { profileModel } from "./harness.js";

const [backend = "stateright-tl", clicks = "2"] = process.argv.slice(2);
if (!(Number(clicks) >= 2)) throw new Error("the race needs at least 2 clicks");
const settled = atom(
  "settled",
  (s) => s.selected !== "" && s.shown === s.selected,
);
const properties = [
  reachable("a profile can load", (s) => s.shown !== ""),
  invariant(
    "shows the selected user",
    (s) => !s.shown || s.shown === s.selected,
  ),
  ltl("ends on the selected user", settled.always().eventually()),
];
for (const [ignoreStale, expected] of [
  [false, ["Witness", "Violated", "Violated"]],
  [true, ["Witness", "Verified", "Verified"]],
]) {
  const model = await profileModel({ clicks: Number(clicks), ignoreStale });
  const report = await model.check(properties, { backend });
  console.log(
    `${ignoreStale ? "fixed" : "buggy"}: ${report.complete.states} states, ${report.backend}`,
  );
  for (const { name, verdict, trace } of report.results) {
    const path = trace?.prefix.map((hop) => hop.action).join(" > ");
    console.log(`  ${name}: ${verdict}${path ? ` (${path})` : ""}`);
  }
  assert.deepEqual(
    report.results.map((r) => r.verdict),
    expected,
  );
}
