# state.md: which server version to prefer

Status: **no benchmarked winner yet.** Update this file only with a result file from `benchmarks/*/results/`.

| Field | Value |
|---|---|
| Preferred commit | `eedbfa9` (HEAD before the restructure; fallback until a benchmark says otherwise) |
| Patch stack | `frida-prefix-cache.patch` (see `patches.lst`) |
| llama.cpp base | `0c8a9726cb38c1136401241f965f21be0368a6fb` |
| Best parameters | not measured: defaults from [SERVING.md](SERVING.md) |
| Evidence | none yet; add a link to `../benchmarks/<patch-id>/results/<file>.md` |

Rule: if `main` becomes slower, this file wins. Prefer the commit named here and say so in the report that proves the regression.
