# Contributing to `chronohmg`

Thanks for your interest in improving `chronohmg`! This library intentionally keeps a **zero-dependency pure-Python stdlib core** so anyone can install and run it offline on Python 3.10+.

## Development Setup

```bash
git clone https://github.com/imkrish0011/chronohmg.git
cd chronohmg
python -m pip install -e ".[dev]"
```

(If you only want to run tests without installing `ruff`/`mypy`/`build`: `python -m pip install -e . pytest`.)

## Running Checks Before a PR

```bash
python -m pytest -v
python -m chronohmg demo
python examples/01_quickstart.py
python examples/02_multi_scope_agent.py
python examples/03_audit_and_rollback.py
```

If you have optional tooling installed:

```bash
ruff check src tests
mypy src/chronohmg
python -m build --wheel
```

## Coding Conventions

1. **Zero required runtime dependencies.** Never add third-party packages to `[project.dependencies]`. Optional integrations belong behind `chronohmg.protocols` inside `src/chronohmg/adapters/` and `[project.optional-dependencies]`.
2. **One-way layering.** Pure modules (`models.py`, `encoding.py`, `redact.py`, `math_ops.py`, `conflicts.py`, `tokenizer.py`) must not touch SQLite or disk I/O. Only `store.py` performs storage I/O.
3. **100% public docstrings & type annotations.** `tests/test_api_quality.py` fails CI if any public class, method, or function lacks a docstring or if `chronohmg.__version__` diverges from `pyproject.toml`.
4. **Never log raw secrets.** Security events in `redact.py` and `events` must record rule names only.
5. **Preserve formal invariants.** Every core change must continue passing the 9-invariant seeded fuzz suite (`tests/test_fuzz_invariants.py`).

## Pull Request Checklist

- [ ] Added or updated unit tests covering your change
- [ ] All tests pass on `python -m pytest -v`
- [ ] Public API changes are documented in `docs/03_api_reference.md` and `CHANGELOG.md`
- [ ] No runtime `.db`, `.jsonl`, or build artifacts are committed
