# Case study: rattle-http1

[Read the illustrated case study and replay the counterexample](https://anrgusc.github.io/stateright-frontends/rattle/case-studies/rattle-http1/)

**Target:** [mikekelly/rattle-http1](https://github.com/mikekelly/rattle-http1) at `035478dda4948a3703af4dfe3f744a85e7e7af43`: third-party HTTP/1.1 client and server engines that do no I/O, with every public function proved equal to an AnTT model of RFC 9112. MIT licensed. Its source is fetched, not copied here.
**Method:** the real `Client` and `Server` joined by a model of one TCP connection, checked with the [Rattle frontend](../../README.md) in this repository (Stateright and Stateright-TL agree on every verdict), then run over real loopback sockets.

## Finding: a complete answer can be lost when the server closes

When the server engine refuses a request, it returns `Fail`, `Write`, then `Close` once its answer is written. It reads no more input after refusing. If the rest of the request is still unread when the integrator closes the socket, TCP sends a reset, and the client can lose the answer. RFC 9112 section 9.6 describes this hazard and the staged close that avoids it.

| Real loopback TCP, engines as shipped | Client got the answer |
|---|---|
| Close as soon as the engine says `Close`; client stops at a write error | 0 to 3 of 300 across three runs |
| Same, but the client keeps reading after a write error | 300 of 300 |
| Lingering close: shut down writing, drain input, then close | 300 of 300 |

The request had a 60,000-byte body and the wrong `Host`, so it was refused with 400. In every run the server had written its whole answer.

With a 10 MB upload that should get a 413, Python's `http.client` raised `BrokenPipeError` or `ConnectionResetError` in 30 of 30 attempts per run. curl got the 413 every time. With a lingering close both always got it.

**Is it a bug in the proved code?** Not against its spec. Every step does what its theorem says, and the project lists socket delivery as not claimed. The gap is in the spec and the integration docs: `Close` can't distinguish "finish writing, keep reading" from "close everything now". The README, HANDOFF ("For integrators"), CLAIMS and the I3 interface never mention draining input before closing, or what a client should do when a write fails.

## Ways to fix it

**In the docs (smallest change).** On `Close`, shut down writing, discard input until EOF or a timeout, then close. On the client, after a failed write, keep feeding input until EOF before calling `eof`.

**In the engine (integrators can't miss it).**

- **Server:** after the answer is written, return a new action such as `CloseWrite`, keep accepting and discarding input, and return `Close` only at EOF. On a normal shutdown after the handshake, the TLS engine in the same programme already waits for both sides in this way.
- **Client:** add a "write failed" event that drops the unsent request but keeps reading.

The engine fix would change the spec and some theorems, such as the one saying `Close` comes exactly when the output queue empties. `rattle-cat` would need updating too. The caller would still have to half-close the socket and set a timeout, because the engine has no clock.

The checks here put the draining in the calling code. An engine version has not been built or checked.

Both options were suggested to the author in [rattle-http1 #1](https://github.com/mikekelly/rattle-http1/issues/1).

## What held

- Valid requests between the project's own client and server: the answer is always delivered and both sides always finish.
- With a lingering close, all 16 configurations pass. With a literal close, 7 of 16 lose an answer (`run_all.py`).
- On a platform where a reset discards unread data, a *valid* request followed by stray bytes can also lose its 200. That is a model result. Linux did not discard data in these tests.

## rattle-cat, the project that uses these engines

It does not hit this between its own peers, by reading its code: its TLS layer reports `Close` only after the peer has also closed, so the server keeps reading. Its socket loop (`app/https/net/src/lib.rs`, `poll`) treats a failed write as EOF without reading what has already arrived, so its client could lose an early answer from some other server. That is from reading only, not tested.

## Limits

- One request per connection, small buffers and a few transfer sizes. The lingering model assumes the client eventually closes; a real server needs a timeout.
- Compiled with `rattlec`, not Anthropic's compiler. The five library crates were flattened into modules: only `use` paths and the platform attribute changed. All 7 of the project's own test files pass on that build.
- The proofs were read, not rechecked.
- Engines are rebuilt from stream positions through the public API, and each step asserts that the live engine and the rebuilt one agree.

## Run it

From the repository root, with Python 3.11+ and Rust 1.90+, in an activated virtual environment:

```sh
make engines
python3 -m pip install git+https://github.com/ANRGUSC/rattlec.git@62f67bf402c0b71d0a179f10e79082ab59daa78b
export PATH="$PWD/engine/target/release:$PWD/engine-upstream/target/release:$PATH"
cd rattle/case-studies/rattle-http1
git clone https://github.com/mikekelly/rattle-http1 build/rattle-http1
git -C build/rattle-http1 checkout 035478dda4948a3703af4dfe3f744a85e7e7af43
python3 run_all.py                         # 32 configurations, asserts each expected verdict
build/pair/pair tcp wrong 60000 0 0 300    # real sockets: HOST BODY LINGER KEEP_READING TRIALS
python3 clients.py                         # http.client and curl against both closing styles
```

To run the project's own tests on the same flattened build:

```sh
python3 flatten.py build/cli
rattlec build build/cli --release -o build/cli/http1cli --out-dir build/cli/out
HTTP1CLI="$PWD/build/cli/http1cli" python3 -I build/rattle-http1/tests/run_all.py
```

| File | Contents |
|---|---|
| `pair.rt` | Both engines joined by a TCP model |
| `tcp.rt` | The same engines over real loopback sockets |
| `h1mc.py`, `run_all.py` | Properties and expected verdicts |
| `flatten.py` | Lays the five library crates out as modules for `rattlec` |
| `traces.txt`, `tcp-results.txt` | Counterexamples and one recorded socket run |
