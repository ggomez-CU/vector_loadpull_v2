# CULP — Claude Universal Load Pull (or whatever it stands for)

## Project Goal
A user-facing testbench interface that supports user-defined instruments,
YAML-based instrument configuration, and a GUI. Built to be modular and extensible.

## Reference Implementation
`../zna_passive_vector_loadpull/vector_loadpull_app` is READ ONLY.
Never modify it. Use it to understand intent only.

## CLI Reference
- For any question about how to use the `loadpull` CLI, read `CLI.md` first.
  Only read `src/loadpull/cli.py` if CLI.md doesn't answer it.
- Any change to a CLI command or flag must update `CLI.md` in the same commit
  (`tests/unit/test_cli_doc.py` enforces this).

## Data Rules
- Never read, open, grep, or plot measurement data or run output (`*.nc`,
  `wal.jsonl`, cal JSON/CSV/MAT, plots/images, run logs). Work from manifests
  and structure descriptions only.
- Never commit data to git.

## Architecture Rules
- All instruments inherit from a common base class
- YAML configures instruments only
- GUI framework TBD — do not hardcode GUI dependencies early
- One module at a time — do not build ahead of approval

## GUI Architecture Rules
The runner and the GUI must remain fully decoupled. The goal is that swapping
the GUI framework (e.g. Dash → Qt → Textual) requires only replacing one class,
with zero changes to the runner or TestContext.

Rules:
- The runner never imports any GUI framework directly (no `dash`, `PySide6`, etc.)
- The runner depends only on a `PlotBackend` protocol defined in `gui/backend.py`
- The `PlotBackend` protocol exposes exactly four things:
    - `start(wal_path: Path) -> None`   — launch the backend
    - `stop() -> None`                  — clean shutdown
    - `notify_complete() -> None`       — signal that the test has finished
    - `is_aborted: bool`                — property the runner polls to stop the test
- The WAL file is the sole data channel between the runner and the GUI.
  The backend reads it; the runner writes it. No other shared state.
- Each GUI implementation lives in its own submodule (e.g. `gui/dash_backend.py`)
  and registers itself by implementing `PlotBackend`
- `TestContext` receives a `PlotBackend | None` — never a concrete GUI type

## Instrument Rules
- NEVER import, call, or execute any code using `pyvisa` or any
  real instrument communication (GPIB, VISA, USB, LAN). This is a hard stop.
- Unit tests must use mock instrument classes only. These live in `tests/mocks/`
- Mocks must mirror the base instrument class interface exactly, returning fake data
- Do not hardcode specific instruments into mocks — mock the base interface only
- If testing requires real hardware, stop and report. Do not run it.

## Agent Roles

### Builder (Terminal 1)
- Implements features as directed, one module at a time
- After each change, outputs a concise summary of:
  - What files were changed
  - What interfaces were added or modified
  - What still needs to be done
- Waits for Architect approval before starting new modules

### Compatibility Reviewer (Terminal 2)
- Read only. Never writes or modifies code.
- Given a Builder summary, checks:
  - No existing interfaces or base classes are broken
  - Module contracts are respected
  - YAML structure remains consistent
- Reports issues only. Does not fix.

### Efficiency Reviewer (Terminal 3)
- Read only. Never writes or modifies code.
- Given a Builder summary, checks:
  - Performance issues
  - Redundant or duplicated logic
  - Poor patterns or anti-patterns
- Reports issues only. Does not fix.