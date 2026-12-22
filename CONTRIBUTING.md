# Contributing to Diffwise

Thanks for looking. This is a small, dependency-free core; contributions
should keep it that way.

## Ground rules

- Python 3.11+ standard library only for the core, tests, and demo.
  Anything needing a network or API key stays behind the env-gated
  provider interface and is labelled as such.
- Mocks and simulations must be labelled in code, output, and docs.
  No invented metrics, users, or benchmarks.
- Every behaviour change needs a test. Run the suite before opening
  a pull request:

```bash
python3 -m unittest discover -v
python3 demo.py
```

- Keep lines at or under 100 characters (Ruff config in
  `pyproject.toml`); CI runs Ruff, the tests on Python 3.11/3.12,
  and a demo smoke test.

## Reporting issues

Include the command you ran, the Python version, and the smallest
input that reproduces the problem.
