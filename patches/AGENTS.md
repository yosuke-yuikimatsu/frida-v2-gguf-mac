# patches/: llama.cpp patches and their reports

One `.patch` per change, stacked on the pinned llama.cpp commit after the third-party FRIDA port patch. Each patch has a report in `reports/<patch-id>.md` (copy [_templates/report.md](_templates/report.md)).

Add a patch:
1. Put `<name>.patch` here and `reports/<patch-id>.md` with status `proposed`.
2. Check it applies: `git -C llama.cpp apply --check ../patches/<name>.patch` on the stack so far.
3. Measure it in `benchmarks/<patch-id>/` and store a result file there.
4. Only if the result wins: add the file to `../server/patches.lst`, set the report status to `applied`, update `../server/state.md`. If it loses, set `rejected` and keep the report and the patch file.

No branch per patch. Reports in `reports/`: `prefix-cache` (applied), `candidate-first` (rejected), `variant-family` (proposed), `remote-adapter` (proposed).
