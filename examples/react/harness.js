// Drives a real React component as a finite model. React state cannot be cloned,
// so each transition mounts a fresh component and repeats the state's history.
import { JSDOM } from "jsdom";
import { Model } from "@anrgusc/stateright";
import { Profile } from "./profile.js";

const { window } = new JSDOM("<!doctype html>");
Object.assign(globalThis, {
  window,
  document: window.document,
  IS_REACT_ACT_ENVIRONMENT: true,
});
// React DOM looks for a browser when it loads.
const { act, createElement } = await import("react");
const { createRoot } = await import("react-dom/client");

async function run(history, clicks, ignoreStale) {
  const box = document.body.appendChild(document.createElement("div"));
  const root = createRoot(box);
  const requests = [];
  // The model decides when each request completes.
  const load = (name) =>
    new Promise((resolve) => requests.push({ name, resolve, open: true }));
  try {
    await act(async () =>
      root.render(createElement(Profile, { load, ignoreStale })),
    );
    for (const { click, respond } of history)
      await act(async () => {
        if (click) box.querySelector("#" + click).click();
        else {
          const request = requests[respond];
          request.open = false;
          request.resolve(request.name);
        }
      });
    return {
      history,
      selected: box.querySelector("#selected").textContent,
      shown: box.querySelector("#shown").textContent,
      // Request numbers tell apart two requests for the same user.
      pending: requests.flatMap((r, id) =>
        r.open ? [{ id, name: r.name }] : [],
      ),
      clicksLeft: clicks - history.filter((x) => x.click).length,
    };
  } finally {
    await act(async () => root.unmount());
    box.remove();
  }
}

export async function profileModel({ clicks = 2, ignoreStale }) {
  const next = async (s) => {
    const choices = [];
    if (s.clicksLeft)
      for (const click of ["ann", "bob"])
        if (click !== s.selected)
          choices.push({ action: "click " + click, event: { click } });
    for (const { id, name } of s.pending)
      choices.push({
        action: `respond ${name} #${id}`,
        event: { respond: id },
      });
    const row = [];
    // One at a time, since React does not support overlapping act() calls.
    for (const { action, event } of choices)
      row.push({
        action,
        to: await run([...s.history, event], clicks, ignoreStale),
      });
    return row;
  };
  // Two histories are the same state when nothing that affects the future differs.
  const key = ({ history, ...rest }) => JSON.stringify(rest);
  return new Model([await run([], clicks, ignoreStale)], next, key);
}
