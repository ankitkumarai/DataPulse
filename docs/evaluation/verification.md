# Phase 14 regression verification

Verified on 2026-09-19. The evaluation baseline is version **1.0**, run
`74dfcb2b-c3ef-445d-87e9-2bc0b333da83`. The measured baseline and final offline
CLI replay both passed **2,625 / 2,625** cases with no contract failures.
See [measured report](reports/v1.0.md) and
[machine-readable verification](baselines/verification-v1.0.json).

| Check | Result |
| --- | --- |
| Full backend pytest suite | 784 passed: 759 existing + 25 evaluation harness tests |
| Combined statement/branch coverage | 96.60% (coverage CLI rounds to 97%) |
| Statement coverage | 97.55% |
| Branch coverage | 92.89% |
| Ruff | Passed |
| Python formatting | 152 files passed |
| mypy | 125 source files passed |
| Frontend tests | 140 passed in 12 files |
| Frontend lint, typecheck, formatting | Passed |
| Production build | Passed; final proxy restored to port 8000 |
| Existing Playwright suite | 15 passed across desktop, tablet and mobile |
| Offline CLI and baseline comparison | Passed using `uv run --offline --locked` |

Backend command, from the repository root:

```powershell
$env:DEBUG = 'false'
uv run pytest backend/tests -q --basetemp=.pytest_cache/phase14-tests-final --cov=backend/app --cov-report=term
uv run ruff check backend scripts
uv run ruff format --check backend scripts
uv run mypy backend/app scripts
```

The `--basetemp` directory is dedicated test scratch space and is cleared by pytest.
An initial run using the system pytest temporary directory encountered permission
errors. All regression tests subsequently passed with workspace-local scratch space.

Frontend commands, from `frontend`:

```powershell
npm.cmd test
npm.cmd run lint
npm.cmd run typecheck
npm.cmd run format:check
npm.cmd run build
npm.cmd run test:browser
```

Browser verification used the existing isolated smoke backend on port 8020 and
production frontend on port 3020, following `frontend/README.md`. The default
Playwright browser revision was not installed. The rerun set
`PLAYWRIGHT_CHROMIUM_EXECUTABLE` to the already installed
`chromium-1234/chrome-win64/chrome.exe` and all workflows passed. No new browser
framework or external downloads were needed. Both test servers were stopped,
their synthetic temporary storage removed, and the final frontend production
build points to `http://127.0.0.1:8000`.

Two existing backend dependency warnings remain: Starlette's httpx TestClient
deprecation and the AnyIO BlockingPortal alias deprecation. Playwright also emitted
its environment color-setting warning. These warnings did not fail a contract.

No existing product algorithm or API schema was changed for Phase 14. The initial
harness adapter corrections are recorded in [methodology](methodology.md). Final
evaluation and regression runs have no unresolved failures. Performance, synthetic
coverage, English grammar, LLM narrative and visual-quality limitations remain
explicitly documented; these results do not establish production readiness.

**Phase 14 complete. Phase 15 Production Hardening NOT implemented.**
