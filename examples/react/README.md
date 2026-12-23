# React stale response

Model-check a mounted React component with the [JavaScript client](../../javascript/README.md). The [component](profile.js) loads a profile in an effect whenever the selected user changes. If an earlier request finishes last, its response replaces the current profile. The checker finds that ordering and verifies the usual fix, an effect cleanup that ignores stale responses.

React needs no separate frontend. A component is a JavaScript program, and the client accepts transitions that return a promise.

## Run it

Use Node 22.22.2 or later and put the [checkers](../../README.md#start-with-one-library) on PATH. From this directory, run the following.

```sh
npm ci
npm test
node check.js stateright-tl 4
```

The arguments to [check.js](check.js) select a backend (`stateright-tl`, `stateright` or `both`) and the number of clicks, at least 2. `make react` from the repository root builds the checkers and runs `npm test`.

| Two clicks | States | Shows the selected user | Ends on the selected user |
|---|---:|---|---|
| Stale responses accepted | 17 | Violated by `click ann > click bob > respond ann #0` | Violated |
| Stale responses ignored | 13 | Verified | Verified |

## How the model works

The [harness](harness.js) renders the component into jsdom. Its `load` function records each request and leaves the promise pending. Clicking a button and completing any pending request are explicit transitions, so the checker explores every order.

- **History as state.** React state cannot be cloned. Each transition mounts a new component, repeats the recorded events and applies one more. Cost therefore grows with depth as well as with the number of states.
- **State key.** The key contains the visible output, the numbered pending requests and the remaining clicks. Refs, closures, timers and caches do not appear in the DOM. Put anything that affects later behavior in the key, or distinct states merge and a failure can be missed.
- **Serial `act`.** React does not support overlapping `act()` calls. The harness computes successors one at a time, and the client never overlaps transitions or trace replays within a check. Run separate checks one after another too.

## Check your own component

Pass promise-returning dependencies such as `load` as props or mock the module that provides them. Replace timers and random values with explicit choices. Start with two or three events. If the logic already lives in a reducer, model the reducer directly with synchronous transitions. That avoids mounting and is much faster.

The result covers the listed events in jsdom. `act()` finishes rendering and effects before the next event, so interleavings inside React's concurrent renderer are not explored. Layout, real network behavior and browser differences are also outside the model.
