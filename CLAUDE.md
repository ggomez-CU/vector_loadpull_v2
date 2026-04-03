# CULP — Claude Universal Load Pull (or whatever it stands for)

## Project Goal
A user-facing testbench interface that supports user-defined instruments,
YAML-based instrument configuration, and a GUI. Built to be modular and extensible.

## Reference Implementation
`../zna_passive_vector_loadpull/vector_loadpull_app` is READ ONLY.
Never modify it. Use it to understand intent only.

## Architecture Rules
- All instruments inherit from a common base class
- YAML configures instruments only
- GUI framework TBD — do not hardcode GUI dependencies early
- One module at a time — do not build ahead of approval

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