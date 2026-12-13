# client/: the Python class

`GgufJudge(url)` talks to a server that is already running. That is all it does.

- It takes one `base_url` and speaks only `POST /v1/systemone` ([contract](../protocol/v1-systemone.md)).
- Do NOT add: process start/stop, model download, API keys, certificates, other endpoints (`/v1/completions`, ...), backend or provider modes, env-var defaults, or workarounds for a server that behaves differently.
- If the server cannot do something, fix [server/](../server/AGENTS.md) or [patches/](../patches/AGENTS.md), then update [protocol/](../protocol/AGENTS.md). The client changes only when the contract changes.
- Add a question or answer type: update the models in `frida_gguf.py`, the examples in `protocol/examples/`, and `test_frida_gguf.py`.

Files: `frida_gguf.py` (class and models), `test_frida_gguf.py` (no model needed), `sanity_check.py` (needs a running server). Install: `pip install -e client`. Test: `python client/test_frida_gguf.py`.
