# server/: always a process on a port with /v1/systemone

Invariant: whatever runs here exposes an HTTP port with `POST /v1/systemone` ([contract](../protocol/v1-systemone.md)). `serve.py` starts it and prints `FRIDA is ready at http://host:port`. The server knows nothing about the client.

- Which version to run: read [state.md](state.md) first. It names the commit and parameters to prefer, even if `main` is newer.
- How to run it and what every flag does: [SERVING.md](SERVING.md).
- Remote backends (planned, not built): they live in `adapter/`, behind the same port and the same `/v1/systemone`, never in `client/`. Design brief: [adapter/AGENTS.md](adapter/AGENTS.md).
- Lifecycle: `serve.py` owns the llama-server child. SIGTERM/SIGHUP/Ctrl+C stop it; a detached watcher stops it if `serve.py` is SIGKILLed; `~/.cache/frida/server.pid` stops a second copy from loading the weights twice. Keep these properties when editing.
- Build: `bash server/build_macos.sh` applies the patches listed in `patches.lst`, in order. A patch enters the list only after a benchmark result exists in `benchmarks/`.
- Tests: `python server/test_serve.py` (fake process, any OS), `python server/conformance.py <url>` (a real server).
