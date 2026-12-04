# Tasks

## 1. Backend
- [x] 1.1 Loader, fingerprint, approvals, choke point; verify with `tests/test_types.py`
- [x] 1.2 Build policy; verify with `tests/test_policy.py`
- [x] 1.3 Store wiring, endpoints, generic `_gate`, `plan_for` off the loop; verify with `tests/test_types.py`, `test_runner.py`, `test_api.py`

## 2. Frontend
- [x] 2.1 Settings approval UI, editor cards, coded errors, en/nl; verify with vitest

## 3. Docs
- [x] 3.1 `TYPES_AUTHORING.md` with executable examples; DOCS.md, CHANGELOG.md

## Workflow follow-up
- Nothing here was tested on a real Home Assistant instance: Samba-dropped type folder, approval in Ingress, abandoned hung thread behaviour.
