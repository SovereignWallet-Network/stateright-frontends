# Record and replay a failure

[Open the trace explorer](explorer.html) with an example of a coordinator that forgets a durable commit. Click a step to see the destination, changed predicates and alternatives the model offered. Switch between checkers, or select the third query to follow a repeating execution. The file picker reads a local JSON file within your browser.

## Reproduce the example

Run these commands from a checkout with all three executables on PATH and Python 3.10 or later. Use a fresh recording path each time.

```sh
SR_RECORD=failed.json python3 python/lab.py commit both 1
python3 tools/inspect_trace.py failed.json --html failed.html --dot failed.dot
SR_REPLAY=failed.json python3 python/lab.py commit both 1
dot -Tsvg failed.dot -o failed.svg
```

Only the last command needs Graphviz. Open failed.html locally or share it as a standalone viewer. The DOT file shows the graph. Orange edges occur on a TL violation prefix, magenta marks a repeating cycle and dashed edges show synthetic stuttering.

## Three checks serve different purposes

1. **Concrete replay** runs your actual successor callback for each step. The frontend verifies the starting state, action label, slot, successor and closure of a cycle. A slot distinguishes two choices with identical labels.
2. **Offline evidence validation** checks graph statistics and walks both checkers' recorded paths. It checks terminal predicates and evaluates temporal logic over the repeating cycle using fixed points. It checks enabledness and occurrence for each fairness assumption. The saved rows represent observations of your states. This check trusts those observations.
3. **Run comparison** uses SR_REPLAY to regenerate the model and compare requests, ordered rows and verdicts. Checkers may choose different valid paths. To establish a claim after modifying the code, perform a fresh check.

## Replay a Rattle mailbox failure

Prepare the worker using the [Rattle guide](rattle.html) and run `python3 rattle/mailbox.py` from the checkout root with the engines and Python client available. Both checkers replay a prefix in which two sends are followed by a receive of the newer message. The FIFO variant is checked separately. Replay starts a fresh compiled worker process per requested transition, using the saved integer state tuple. It does not depend on a live mailbox process.

## What to share

The file includes the graph, action names, proposition names and both reports. Review labels for application data. Keep the corresponding harness revision and any worker versions. A new language can read this format without decoding the original language's object representation.

An invariant counterexample ends at an unsafe state. A witness ends at a requested state. A liveness failure has a finite prefix and a cycle. In the viewer, advance past the last step to repeat that cycle. If the graph did not complete, first diagnose limits and rerun. The viewer expects complete graphs.
