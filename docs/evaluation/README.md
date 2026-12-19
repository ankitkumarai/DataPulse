# Phase 14 evaluation

Run from the **repository root**, with the existing development dependencies installed:

```powershell
uv sync --locked
$env:DEBUG = 'false'
uv run python -m backend.app.evaluation
```

The command is offline. It creates isolated synthetic storage, runs domain and HTTP
contracts, and writes `.evaluation-results/results.json` and
`.evaluation-results/report.md`. Exit code 1 means a contract failed; 0 means all
executed contracts passed. No application server, LLM, notebook or user upload is
needed. It does not change the normal dataset registry or storage.

For the measured performance suite and baseline comparison:

```powershell
uv run python -m backend.app.evaluation --performance --repetitions 3 --baseline docs/evaluation/baselines/v1.0.json
```

For evaluation harness tests:

```powershell
uv run pytest backend/tests/evaluation --basetemp=.pytest_cache/evaluation-tests
```

Use a dedicated temporary directory: pytest clears the directory passed to
`--basetemp`. On this Windows workspace, using the default system pytest temporary
directory can fail because of directory permissions.

## Contents

- [Methodology](methodology.md): independent oracles, tolerances, boundaries and limits.
- [Corpus](manifests/corpus.json): typed literal data, expected shapes and duplicates,
  manual semantic labels and their rationales.
- [Contracts](manifests/contracts.json): cleaning decisions, chart candidates,
  thresholds, acceptance targets and performance sizes.
- [Explicit cleaning cases](manifests/cleaning.json): input + plan + expected output.
- [Ask questions](manifests/ask.json): intent, structured result, status and answer type.
- [Version 1.0 baseline](baselines/v1.0.json): compact measured results and environment.
- [Measured report](reports/v1.0.md): component results, metrics and regression matrix.
- [Regression verification](verification.md): backend, frontend and browser checks.

Ordinary runs never update the baseline. `--save-baseline <new-path>` explicitly
creates a new compact snapshot, refuses failing runs, and refuses to overwrite a
file. Full per-case results and generated PDFs are not stored in source control.
The report and baseline are both generated from the same measured run.

Phase 15 Production Hardening is not implemented.
