# Design

The full design is `docs/superpowers/specs/2026-12-04-immich-preset-design.md`. The decisions that the code and tests carry:

- **Recent selects by file modification time**, not by capture date. rsync cannot filter by time, so a `find ... -newermt <cutoff> -print0` step captures a list that a later `rsync --relative --from0 --files-from` reads. The cutoff is local midnight `window` days or calendar months (day clamped) before today, so a daily schedule overlaps a little instead of leaving a gap.
- **The list is never trusted.** The runner writes `find`'s stdout straight to a per-run file under `/data/tmp/<run id>/`, rejects any entry outside the source (`capture_invalid_path`), counts the files for the log and removes the directory in `finally`. The displayed command keeps the `{file:recent}` placeholder.
- **Recent never deletes.** `rsync --delete` with a file list would remove every older file on the target, so `delete` in Recent is a plan error (`immich_delete_in_recent`).
- **Fail closed at run time.** Plan preview and the item check only build a plan and can be stale, so the type's `preflight` runs before the target is mounted and again right before a deleting step. A deleting Full run needs media evidence (a file in `upload/` or `library/`); without a dump in the source the run ends at best as a Warning and the dump step drops `--delete`, so an empty folder never empties the target's dumps. Hidden names (such as `.immich`) never count as evidence.
- **One switch for generated data.** *Include thumbnails* covers `thumbs/` and `encoded-video/` together; both are regenerable and skipped by default.
- **`find` is a read-only door.** `build_plan` accepts `find` only with start paths inside the item's source and without `-exec`, `-execdir`, `-ok`, `-okdir`, `-delete` or the `-fprint*` and `-fls` options.

Requirement to test:

| Requirement | Tests in `tests/test_immich.py` |
|---|---|
| Database dumps first | `test_full_copies_dumps_first_and_excludes_thumbs` |
| Recent copies a list of recent files | `test_recent_plan_lists_then_copies_from_the_list`, `test_window_maths`, `test_delete_in_recent_is_a_plan_error` |
| The list is validated and cleaned up | `test_recent_run_cleans_the_list_and_removes_temp_dir`, `test_list_outside_the_source_is_refused` |
| A failing list is graded | `test_find_exit_1_is_a_warning_and_still_copies`, `test_find_failure_fails_without_copying` |
| The source is checked before mounting | `test_unreadable_source_stops_before_mounting`, `test_check_reports_folders_and_findings` |
| Deleting needs proof of media | `test_delete_needs_media_evidence` |
| No dump is never Success | `test_no_dump_is_a_warning_never_success`, `test_no_dump_in_full_drops_delete_on_dumps`, `test_guard_rechecks_the_source_before_deleting` |
| A failed dump copy stops the media | `test_failed_dump_copy_skips_media` |
| Folders are shown before the run | `test_check_reports_folders_and_findings` |
| `find` is read-only and confined | `test_find_is_hardened`, and `test_refused_find` in `tests/test_policy.py` (the refused options are `FIND_FORBIDDEN` in `policy.py`) |
