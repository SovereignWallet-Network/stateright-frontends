# C11

Install a [checker](../README.md#start-with-one-library) and json-c development files (`libjson-c-dev` on Debian and Ubuntu). The static library uses a POSIX transport on Linux and macOS and Windows process handles on Windows. Build and run with only the C toolchain and the installed checker.

```sh
make -C c install PREFIX="$HOME/.local"
cc -std=c11 -I"$HOME/.local/include" c/channel.c -L"$HOME/.local/lib" -lstateright -ljson-c -o /tmp/channel
/tmp/channel stateright Terminal 4
```

The [header](stateright.h) is the public interface. [channel.c](channel.c) is a complete harness. Its state is a canonical decimal string. In a larger harness, encode all logical fields of the snapshot or use a table mapping exact keys to immutable objects. Avoid serializing raw structs containing padding or pointers.

1. Call `sr_new(next, context)` and add initial keys with `sr_initial`. Context pointers remain yours and must stay valid through checks and replay.
2. In `next`, emit each transition with `sr_emit(row, action, target)` in a stable order. Use nonempty actions. The row is valid only during that callback. The library copies all strings as needed. Use NUL-terminated UTF-8 without embedded NULs. Return zero on success and a nonzero error code to abort. Zero transitions means a dead end.
3. Create state and transition predicates with `sr_atom` and `sr_step`. Return 0 or 1 for false or true, −1 on failure. `sr_apply` takes an operator enum and two formula IDs. Pass 0 for the unused right operand of a unary operation. IDs are local to the model.
4. Use `sr_query` for SR_INVARIANT, SR_REACH and SR_RECOVER on state atoms, or SR_LTL on a formula. Pass an array of `sr_fair` pairs with a step ID and 0 for weak or 1 for strong. The array is copied. Use NULL and 0 for no assumptions. A failed builder call invalidates the model. Free it and construct a new one.
5. Zero-initialize `sr_options`. Defaults select TL, Terminal and unrestricted search. Set `backend=SR_UPSTREAM` or `mode=SR_TLC` to change them. `engine` overrides the executable. Limits use the [wire names](../PROTOCOL.md#wire-contract). Check `sr_check` for NULL and read `sr_error` on failure.
6. The report and all nested pointers belong to the model until the next check or `sr_free`. Copy any strings and arrays needed later. A zero `complete` flag means no final graph statistics. Inspect each verdict and reason. The library validates returned traces before handing them out.

```c
const sr_report *r = sr_check(m, (sr_options){.backend=SR_TL, .states=10000});
if (!r) {
    fprintf(stderr, "%s\n", sr_error(m));
} else {
    for (size_t i = 0; i < r->count; ++i) {
        const sr_result *x = &r->results[i];
        printf("%s %s %s\n", x->name, x->verdict, x->reason);
        if (x->trace && sr_replay(m, r->mode, x->trace))
            fprintf(stderr, "%s\n", sr_error(m));
    }
}
sr_free(m);
```

Each model is single-threaded. Use independent instances in parallel and synchronize any shared application data. The native transport avoids a shell and does not change the host's SIGPIPE handler.

## Compare the engines

The library defaults to Stateright-TL. Set `.backend = SR_BOTH` to compare TL and original Stateright. Install all three executables for this mode. See the [capability table](../README.md#select-a-backend), the [eight example protocols](../docs/) and [recording and replay](../docs/replay.md).

## Branching time

For recovery of a single state atom on either backend, use `SR_RECOVER`.
For CTL* on Stateright-TL, pass a state formula to `SR_CTLSTAR`. Bind path
operators with `SR_EXISTS` or `SR_FORALL`. This example spells out
`AG EF ready`, which asks whether recovery stays possible at every reachable
state. A failing CTL* trace identifies a failing initial state. Use the
specialized recovery query for a path to a trapped state.

```c
sr_formula ef = sr_apply(m, SR_EXISTS, sr_apply(m, SR_EVENTUALLY, ready, 0), 0);
sr_formula agef = sr_apply(m, SR_FORALL, sr_apply(m, SR_ALWAYS, ef, 0), 0);
if (sr_query(m, "can recover", SR_CTLSTAR, agef, NULL, 0))
    fprintf(stderr, "%s\n", sr_error(m));
```

Build CTL* formulas from state atoms. Pass `sr_fair` classes as for `SR_LTL` to
restrict every path quantifier to fair paths. A violation may then include a
path with a repeating cycle. Fairness on CTL* needs a library and
engine from this source revision. v0.5.0 rejects it.
The upstream backend returns `Inconclusive` for CTL* queries.
