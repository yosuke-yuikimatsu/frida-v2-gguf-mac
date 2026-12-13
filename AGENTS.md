# FRIDA repo: where things live

FRIDA-Decisions V2 28B on Apple Silicon: a patched llama.cpp server, a Python client, and the patches and benchmarks that improve them.

| I want to... | Go to |
|---|---|
| Run or configure the server, see the best known setup | [server/AGENTS.md](server/AGENTS.md), then [server/state.md](server/state.md) |
| Extend or use the Python client | [client/AGENTS.md](client/AGENTS.md) |
| Add or review a llama.cpp patch | [patches/AGENTS.md](patches/AGENTS.md) |
| Measure something, store a result | [benchmarks/AGENTS.md](benchmarks/AGENTS.md) |
| Change the request/response contract | [protocol/AGENTS.md](protocol/AGENTS.md) |

## Rules (read before editing)
1. **Server = a process on a port with `POST /v1/systemone`**, always. Local or remote backend alike.
2. **Client = `GgufJudge(url)` only.** It never starts, stops or configures a server and has no keys, certs or modes. A gap in the server is fixed in `server/` or `patches/`, never worked around in `client/`.
3. Client and server import nothing from each other. They share only `protocol/`.
4. **No branch per patch.** A patch is a file in `patches/` with a report and a benchmark result. `server/state.md` names the commit to prefer, even if `main` moved on.
5. Never invent numbers: a result without a file in `benchmarks/*/results/` does not exist.

Check links after any move: `python -I _tools/links.py`.
