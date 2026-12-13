<!-- Status: proposed (see plan below; not implemented). Benchmark: ../../benchmarks/variant-family/PROTOCOL.md -->

> Paths in this plan predate the restructure: `build_macos.sh` is `server/build_macos.sh`, `serve.py` is `server/serve.py`, `frida_gguf.py` and `test_frida_gguf.py` are in `client/`, `test_prefix_cache_metal.py` is `benchmarks/prefix-cache/run.py`. `GgufJudge.from_pretrained` no longer exists.

# Plan: cut FRIDA 28B ranking latency on M5 Pro (48 GB)

## Goal Description
A question with N options runs as N sequences: `state + instruction` (~300 tokens) and then one description (~1000 tokens). Only the 300-token head is shared, so prefix caching can save at most ~23% of the prefill (N=9: 8×300 of 9×1300 tokens). The rest is unique prefill and there is almost no decode, so the cost is **prefill throughput**.

Findings from the repo (`patches/frida-prefix-cache.patch`, `build_macos.sh`, `docs/*`):
- The pinned llama.cpp already has a parent/child grouper (`server_decision_group_tasks`) that shares the common prefix. Your agent's `server_decision_group_variants` is an extension of it.
- FRIDA has recurrent layers. A prefix can be reused only from a saved state (checkpoint). Our patch checkpoints every 1024 tokens, and it skips children.
- Description-first (`candidate-first`) is the only order that allows a big gain: the ~9 descriptions repeat, so their states could be reused across requests. You measured that it hurts **quality**. State-first has to stay, because with causal attention a description's states depend on the state that precedes it, so they cannot be reused when the state changes.

> [!IMPORTANT]
> With the quality constraint, the ceiling for caching is about 20–23% of prefill tokens. Further speedup must come from the Metal/server configuration, not from caching. I will not promise more than that before we measure it.

## User Review Required
> [!WARNING]
> The agent's idea 1 ("one pooled score per option, so continuing the parent is legal") is correct only if the shared prefix ends **before** the option text and the child never writes into the parent's checkpoint. The scores must be bit-identical (or within the repo's 0.02 tolerance) to the current path. The plan makes this a hard test, not an assumption.

## Open Questions
- What are N (options per question) and the real token counts? I need one sample `cases.json` for the benchmark. Real descriptions are not needed. Synthetic text of the same length is enough for latency.
- Is the baseline latency measured with `slots=2` (default in `serve.py`)? Please keep the baseline settings as they are for the comparison.

## Proposed Changes

### 1. Family grouping patch (Mac agent's idea, made safe)
#### [NEW] patches/frida-variant-family.patch
Applied after `frida-prefix-cache.patch` in `build_macos.sh` (add `git apply` line and update the checksum check if used).
- `can_share_variants(question)`: true only for `ranking`/`choice` questions where all options of one question get a pooled score.
- `server_decision_group_variants`: fold all options of one question into one family **before** slot assignment. `n_shared` = longest common prefix of all prompts, minus the last token (so the parent still produces logits), and cut at the start of the option text.
- Parent prefills up to `n_shared`, checkpoints it once, and children restore that state and compute only their tails. Children are marked `id_parent` and excluded from checkpoints, as in the existing patch.
- Fix the failure the current grouper has: children that land in different slots, or that run before the parent finishes, recompute the head. Families are indexed per question, not per slot.
- Expected gain: the 300-token head is computed once per question instead of N times.

### 2. Server configuration (no code, usually the larger win on Metal)
Changes to `GgufJudge.from_pretrained` defaults / `serve.py` flags, each kept only if the benchmark shows a gain:
- `-np 1` and sequential variants: prefill is compute-bound on the GPU, so parallel slots do not speed it up. They only multiply the memory of checkpoints.
- `-fa on` (flash attention) and `-ub 1024/2048`, `-b 2048`: larger micro-batches for prefill. Compare 512/1024/2048.
- KV cache `-ctk q8_0 -ctv q8_0`: only if memory is a problem. It may cost a little speed and accuracy, so verify the scores.
- `-ngl all` is already set. Raise the GPU wired limit if needed (`sudo sysctl iogpu.wired_limit_mb=40000`), and use `--mlock` so the 16.8 GB weights stay resident.
- `--ctx-checkpoints` / `--checkpoint-min-step` tuned to the family prefix (one checkpoint at the head boundary instead of every 1024 tokens).

### 3. Benchmark and validity scripts (run here, then on Mac)
#### [NEW] bench_variants.py
- Builds synthetic `state`/`instruction`/N descriptions of the requested token sizes and calls `/v1/systemone` for configurations: baseline, family patch, flags above.
- Reports per-question wall time, prompt-tokens processed (from the server log), and max |score delta| against the baseline.
#### [NEW] test_family_grouping.py
- Pure-Python model of the grouper: checks `n_shared` = common prefix minus 1, family-per-question indexing, and token accounting (saved tokens = (N−1)×head).
- Runs here on Windows with the existing `pytest`/`python test_frida_gguf.py` setup.

## Verification Plan

### Automated Tests (this Windows machine)
```
python test_frida_gguf.py
python test_family_grouping.py
git clone --depth 1 <llama.cpp pinned commit> ; git apply --check ../frida-v2-llamacpp.patch ../patches/frida-prefix-cache.patch ../patches/frida-variant-family.patch
```
The last command only proves that the patch stack applies and has no whitespace errors. It cannot prove C++ compiles with Metal.

### Manual Verification (Mac, you run)
1. `bash build_macos.sh`
2. `python bench_variants.py --n 9 --state 300 --desc 1000` for baseline vs family vs each flag set.
3. Accept the patch only if the scores match the baseline within 0.02 and prefill tokens drop by about (N−1)×head.
4. Keep a flag only if the median latency improves over 5 repeats.

## What this plan does not do
- It does not reorder the prompt (quality loss) and does not shorten descriptions.
- It does not claim a speedup number before measurement.
- Not considered yet: an MLX runtime, or fine-tuning FRIDA to accept description-first. Either could allow cross-request reuse (up to ~75% less prefill), at a high cost and risk. Say so if you want it explored.
