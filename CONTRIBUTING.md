# Contributing

Thanks for helping. Issues and pull requests are welcome.

## Set up

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
Copy-Item .env.example .env
cd web; npm ci; cd ..
```

## Before you open a pull request

```powershell
.\.venv\Scripts\python.exe -m ruff check src tests   # lint
.\.venv\Scripts\python.exe -m pytest -q              # Python tests
cd web; npm run typecheck; npm test; npm run build    # dashboard
.\scripts\verify.ps1                                 # everything, plus live end-to-end runs
```

GitHub Actions runs the same checks on every push and pull request.

## Rules of the project

- **No AI in deterministic checks.** Comparison and severity must give the same result
  for the same data. AI may only explain findings.
- **No secrets** in code, YAML, tests, logs, reports or API responses. Tests use throwaway
  values; never commit `.env`.
- **Every module has tests.** New behaviour comes with a test; a bug fix with a test that
  failed before the fix.
- Handle HTTP errors, timeouts and pagination in anything that calls an API.
- Python: ruff with line length 100, type hints. Dashboard: TypeScript strict.
- After changing `web/src`, run `npm run build` and commit `web/dist`, so the dashboard
  works without Node.js.
