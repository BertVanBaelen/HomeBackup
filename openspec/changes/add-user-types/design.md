# Design

The approved design is `docs/superpowers/specs/2026-12-04-user-types-and-overlap-design.md` (sections 6, 9, 10.1, 13). This file lists only the implementation choices.

## Decisions
- **Trust T1**: in-process, approval per content fingerprint. The risk (approved code runs as the add-on, with its token and `/data`) stays visible in the UI, DOCS.md and `TYPES_AUTHORING.md`.
- **Choke point** (`typeload.py`): user callables are wrapped once at load time; each call runs in a daemon thread joined with a timeout (a hung thread is abandoned, the call fails). Built-ins are called directly. Results are normalised (`steps`, `folders`, `preflight`), plain-string preflight messages become `{code: "text", params: {text}}`.
- **`PlanError`** lives in `typeload.py` and is re-exported by `plans`. A `PlanError` from a user type becomes `type_failed`.
- **Policy** (`policy.py`) is applied per step in `build_plan`; rsync options are parsed once (valued long options use `=`, except `--files-from {file:name}`); `find` keeps the Immich rules.
- **Fingerprint** = sha256 over `len(name):name len(bytes):bytes` for `type.json`, then `plan.py`. Files must be regular, non-symlink files.
- **Approve** re-reads the folder and approves only if the fingerprint still matches; the registry then reloads. The source endpoint returns the fingerprint of the bytes it shows.
