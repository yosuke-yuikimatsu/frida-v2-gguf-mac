# benchmarks/: scripts, protocols and results, one folder per patch

`benchmarks/<patch-id>/` holds `PROTOCOL.md` (what is measured and how), the script(s), and `results/<date>-<repo-commit>.md` (copy [_templates/result.md](_templates/result.md)). The folder name equals the report name in `../patches/reports/`.

Rules:
- Start servers through `server/serve.py` (`from serve import start`), attach with `GgufJudge(url)`. Do not add server logic to `client/`.
- Every result records the repo commit, llama.cpp commit, flags, hardware and the baseline it is compared with. No numbers without a file.
- A winning result is what lets a patch into `server/patches.lst` and `server/state.md`.

Folders: `prefix-cache` (`run.py`, runs on the Mac), `candidate-first` (protocol only, patch rejected), `variant-family` (planned), `remote-adapter` (planned), `server-lifecycle` (SIGKILL/leak check, planned).
