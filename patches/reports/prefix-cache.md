# Report: prefix-cache

Status: applied (not yet benchmarked for latency; correctness protocol exists)
Patch file: [frida-prefix-cache.patch](../frida-prefix-cache.patch)
Base: llama.cpp `0c8a9726`, applied after the FRIDA port patch
Benchmark: [../../benchmarks/prefix-cache/PROTOCOL.md](../../benchmarks/prefix-cache/PROTOCOL.md)

## What it changes and why
FRIDA has recurrent layers, so a prefix can be reused only from a saved state. The patch stops prefill every 1024 tokens for FRIDA decision tasks and creates a checkpoint there, so a request that shares a long prefix restores it instead of recomputing. Child tasks are excluded from checkpoints so their tails do not pollute the parent's.

## Risks and limits
Checkpoints cost memory (one per 1024 tokens of prefix). Reuse needs the shared part to come first in the prompt.

## Outcome
No result file yet. Run `benchmarks/prefix-cache/run.py` on the Mac.
