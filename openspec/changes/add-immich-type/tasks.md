# Tasks

Written after the fact: the preset shipped in 0.5.0 (commits `7619b90`, `8e6024f`, `45ebbe4`, `55af5e3`). Every box was done then and is ticked against `tests/test_immich.py` and the frontend tests.

## 1. Backend
- [x] 1.1 `types/immich/` (`type.json`, `plan.py`): Full and Recent plans, window maths, folder tags; verify with `test_full_copies_dumps_first_and_excludes_thumbs`, `test_recent_plan_lists_then_copies_from_the_list`, `test_window_maths`, `test_delete_in_recent_is_a_plan_error`
- [x] 1.2 The source gate (`preflight`) before mounting and before a deleting step, the Warning floor for a missing dump; verify with `test_unreadable_source_stops_before_mounting`, `test_delete_needs_media_evidence`, `test_no_dump_is_a_warning_never_success`, `test_no_dump_in_full_drops_delete_on_dumps`, `test_guard_rechecks_the_source_before_deleting`
- [x] 1.3 Capturing `find` output into a validated list for `rsync --files-from` (`plans.py`, `runner.py`, `exec`); verify with `test_recent_run_cleans_the_list_and_removes_temp_dir`, `test_list_outside_the_source_is_refused`, `test_find_exit_1_is_a_warning_and_still_copies`, `test_find_failure_fails_without_copying`, `test_failed_dump_copy_skips_media`
- [x] 1.4 `find` checks in `build_plan`; verify with `test_find_is_hardened`
- [x] 1.5 Folder tags and findings in the item check; verify with `test_check_reports_folders_and_findings`

## 2. Frontend and docs
- [x] 2.1 Editor hint, mode and window fields, cleanup offered only in Full, i18n en and nl; verify with `ItemEditor.test.tsx` ("Immich: the hint is accurate and deleting is only offered in Full mode")
- [x] 2.2 DOCS.md and CHANGELOG.md for 0.5.0

## Workflow follow-up
- Check on a real `UPLOAD_LOCATION` (the preset had no real-data check): `release-0-6` task 1.7.
