# Tasks

## 1. Hooks
- [x] 1.1 `ha.call_script`: POST `script/turn_on` with variables, returns an error string instead of raising; verify with a unit test against a local HTTP server
- [x] 1.2 Validate `script.*` in `Hooks` and `Settings`; verify model and API tests (422 on a non-script value)
- [x] 1.3 Resolve the hook (item override, Settings default, empty = none) and call it after a run ends; skip dry and cancelled runs; log failures as WARN without changing the result; verify runner tests with a recording `call_script`

## 2. Integration
- [x] 2.1 DOCS.md documents hooks and the variables; changelog and version 0.4.0
- [x] 2.2 Backend and frontend suites, ruff, oxlint and the production build pass

## Workflow follow-up
- Check on a real HA instance that a script receives the variables for a success, a warning and a failure.
