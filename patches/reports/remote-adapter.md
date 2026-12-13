# Report: remote-adapter

Status: proposed (design only)
Patch file: none (code in `server/adapter/`)
Benchmark: [../../benchmarks/remote-adapter/PROTOCOL.md](../../benchmarks/remote-adapter/PROTOCOL.md)

## What it changes and why
A remote FRIDA upstream with another API and PEM mTLS is served behind the same local port and `/v1/systemone`, so the client does not change. Design brief: [server/adapter/AGENTS.md](../../server/adapter/AGENTS.md).

## Risks and limits
Works only if the upstream returns raw per-candidate scores. Prefix-cache patches do not apply remotely.

## Outcome
Not built.
