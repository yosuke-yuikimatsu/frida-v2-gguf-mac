# Design: remote FRIDA adapter (`server/adapter/`)

For the implementing agent. You get the upstream API docs and examples. This file gives the structure, the rules and the checks. It does not describe the upstream.

## Invariants (do not break)
1. The adapter is a **server on a port** with `POST /v1/systemone`. Same request and response JSON as the local llama-server (`server/PROTOCOL.md`).
2. `client/` is **not changed**. No keys, certs, endpoints or modes go into the client. If something is missing, fix it here.
3. `serve.py` always starts a server and prints `FRIDA is ready at http://127.0.0.1:<port>`. The remote mode is a flag: `--upstream <url> --cert <pem> --key <pem> [--ca <pem>]`.
4. Certificates are config of this process only. Never log key material, never put it in a response or in `state.md`.
5. Upstream model must be FRIDA. Scores must match the local backend within 0.02 (conformance test). If the upstream cannot give raw per-candidate scores, stop and report. Do not fake scores from text.

## Shape
```
server/adapter/
  AGENTS.md        what this is, the invariants above, how to run the tests
  app.py           HTTP listener: /v1/systemone in, /healthz, error mapping
  upstream.py      the only file that knows the upstream API (build request, parse reply)
  tls.py           ssl.SSLContext from PEM cert/key/ca (stdlib `ssl`)
  test_adapter.py  fake upstream (local TLS server with a test CA) + contract tests
```
Standard library only unless the upstream protocol forces more. Do not add langchain.

## Data flow
`request JSON` → validate against PROTOCOL.md (reject with 400 as the local server does) → `upstream.build(request)` → one or more HTTPS calls over the mTLS context → `upstream.parse(replies)` → response JSON in the PROTOCOL.md shape (one raw score per candidate id, one ranking per question, same `usage` fields; fill what the upstream cannot provide with `null` and list it in `PROTOCOL.md`).

## Decisions left for you (from the docs)
- Whether the upstream takes all candidates in one call or one per call. Fan out with a bounded thread pool (default 4) if one per call.
- How the upstream reports scores and token usage, and how to map them to our fields.
- Timeouts (default 600 s like the client) and retries. Retry only idempotent network errors, at most 2 times. Never retry a 4xx.
- Upstream error to our error: 4xx → 400 with the upstream message minus secrets, 5xx or network → 502.

## Checks (each must pass before you say done)
1. `python server/adapter/test_adapter.py`: the fake mTLS upstream rejects a client without a certificate, and the adapter works with one.
2. Contract test: a stored request/response pair from `PROTOCOL.md` passes through the adapter against the fake upstream.
3. `python server/conformance.py http://127.0.0.1:<port>` against the real upstream, run by the owner: scores within 0.02 of the local backend on the fixed cases.
4. `grep -r "cert\|api_key\|upstream" client/` returns nothing.

## Out of scope
Prefix caching or the shared-prefix patch (we do not control the upstream server), langchain, an API-key mode, changes to `client/`.

## Report when done
Add `patches/reports/remote-adapter.md` and `benchmarks/remote-adapter/results/<date>.md` with the numbers from check 3, and update `server/state.md` only if the owner approves.
