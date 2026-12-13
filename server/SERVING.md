# Serving the model

```bash
bash server/build_macos.sh                       # llama.cpp at the pinned commit + patches.lst, Metal build
python server/serve.py                           # random free port
python server/serve.py --port 8080 --ctx 16384 --slots 2
```
Then, anywhere: `GgufJudge("http://127.0.0.1:8080")`. Without a compiler, take the prebuilt binary from the release and put it at `llama.cpp/build/bin/llama-server` (see the root `README.md`).

## Toggles
| Flag | Controls | Default |
|---|---|---|
| `--port` | port on 127.0.0.1 | random free |
| `--model` | `.gguf` file, folder, or Hugging Face repo | pinned repo and revision |
| `--ctx` | token limit of one sequence (state + instructions + one option); the server gets `ctx × slots` | 8192 |
| `--slots` | sequences evaluated in parallel (`-np`); more slots do not speed up prefill, they multiply checkpoint memory | 2 |
| any other flag | passed to `llama-server` (`-t 8`, `--ctx-checkpoints N`, `-fa on`, `-ub N`, `--mmproj`) | none |
| `FRIDA_LLAMA_SERVER` (env) | path to the patched binary | `llama.cpp/build/bin/llama-server` |

## Best parameters
Not measured yet. [state.md](state.md) is the only place that records them, with the benchmark result that justifies each.
