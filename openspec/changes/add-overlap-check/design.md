# Design

See design section 8. Implementation choices:
- `overlap.footprint(plan, mount)` returns `(segments, deletes)` per rsync step; an item whose plan fails falls back to `(target_path, item.delete)`.
- Footprints are cached per `(item, target, types version)` (content-keyed, so a save or Refresh never gives a stale answer).
- `Plan.notes` becomes a list of `Check` (level + message) so overlap errors and warnings show in the preview.
- The run gate lives in `Runner._gate`, before the type preflight and before any mount; only `overlap_delete` blocks.
