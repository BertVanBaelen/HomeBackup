# Phase 0.5 (part 2): user types, approval, build policy and overlap: implementation plan

**Goal:** a user can drop a type folder into `types/`, approve its exact content once, and use it like a built-in; every type (built-in or not) is held to one build policy; a deleting item is refused when it would wipe another enabled item.

**Design:** `docs/superpowers/specs/2026-12-04-user-types-and-overlap-design.md` (sections 6, 8, 10.1; decisions in 9 and 13). **Specs:** `openspec/changes/add-user-types/`, `openspec/changes/add-overlap-check/`. Trust model T1 (approval per fingerprint, in-process). No T2, no type settings, no "trust my edits" switch.

**Baseline (starting commit 57cf99d):** backend `python -m pytest -q` 99 passed, `ruff check .` clean; frontend `npm run lint` 0 errors (warnings only), `npm test` 48 passed, `npm run build` ok.

## Files
| File | Change |
|---|---|
| `backend/homebackup/typeload.py` | new: `PlanError`, `LoadedType`, fingerprint, `load_types` (validation, approval, import from the hashed bytes), choke point (thread + timeout, shape checks), `Approvals` |
| `backend/homebackup/policy.py` | new: `SOURCE_ROOTS`, rsync option allow-list, per-step policy |
| `backend/homebackup/overlap.py` | new: footprint, relation, severity |
| `backend/homebackup/plans.py` | uses policy; `source_outside_roots`; type_broken / type_not_approved |
| `backend/homebackup/store.py` | `from_env` types dir, approvals, approve/source/revoke, overlap check + cache, wrapped call sites |
| `backend/homebackup/runner.py` | `plan_for` off the loop; generic `_gate` with overlap gate |
| `backend/homebackup/models.py`, `main.py` | `BackupType` fields, `Plan.notes` with level, endpoints |
| `TYPES_AUTHORING.md`, `tests/fixtures/types/*` | contract and executable examples |
| frontend: Settings, ItemEditor, PlanPreview, messages, i18n en/nl, openapi/schema | UI |
| `DOCS.md`, `CHANGELOG.md`, `ROADMAP.md`, `Dockerfile` | docs |

## Tasks (failing test first, then code)
1. **Loader + choke point + approval** (`typeload.py`): validation order of 6.3, reserved ids, no override, fingerprint, never import unapproved, import from hashed bytes, timeouts, shape checks, PlanError of a user type -> `type_failed`.
2. **Policy** (`policy.py`, `build_plan`): source roots, programs, rsync options (target flags named), operands; Immich and Generic argv pass.
3. **Store wiring**: `from_env` types dir + README + doc copy, approvals in `/data`, endpoints approve / revoke / source, wrapped call sites, `_gate` generic, `plan_for` off the loop.
4. **Overlap**: footprint, severity, check_item, plan notes, run gate, cache.
5. **API + frontend**: models, schema regeneration, Settings approval UI, editor cards, overlap banner, i18n.
6. **Docs**: `TYPES_AUTHORING.md` + examples tested, DOCS.md, CHANGELOG, ROADMAP.
7. **Verification and independent review.**
