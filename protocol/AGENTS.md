# protocol/: the one thing client and server share

Contract of `POST /v1/systemone`: [v1-systemone.md](v1-systemone.md). Examples in `examples/` are plain JSON, read by `client/test_frida_gguf.py` and `server/conformance.py`.

To change the contract: edit `v1-systemone.md` and the examples first, bump the version in the doc, then change `server/` (or `patches/`) and `client/` so both tests pass. Do not change one side alone.
