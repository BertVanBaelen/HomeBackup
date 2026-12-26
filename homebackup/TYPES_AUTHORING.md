# Writing a HomeBackup backup type

This file is the contract (`contract: 1`). It is written to be pasted into an AI assistant together with a description of the application to back up. Everything it says is enforced by the add-on; a plan that breaks a rule is refused with an error you can read in the add-on.

## 1. What a type is

A type tells HomeBackup how to copy one kind of application: which commands to run, in which order. It is a folder in `types/` next to the add-on's config file (in Home Assistant: the add-on's `addon_configs` folder):

```
types/
  my-app/
    type.json
    plan.py
```

The folder name is the type's id. Press **Refresh** in Settings after adding or editing a type. **A type does nothing until you approve it in Settings** (section 10); an edited file needs approval again.

Minimal working example. `type.json`:

```json
{
  "id": "copy-excluding",
  "name": "Copy, skipping a folder",
  "version": "1",
  "description": "Copies the source and leaves out a folder called cache."
}
```

`plan.py`:

```python
def steps(item, ctx):
    src = item["source"].rstrip("/")
    dst = ctx["mount"] + "/" + item["target_path"].strip("/")
    argv = ["rsync", *ctx["rsync_flags"].split(), "--mkpath", "--exclude=/cache/"]
    if ctx["dry_run"]:
        argv.append("--dry-run")
    if item["delete"]:
        argv.append("--delete")
    return [{"title": "Copy without the cache folder", "why": "Copies everything except cache/.",
             "argv": [*argv, src + "/", dst + "/"]}]
```

## 2. `type.json`

| Key | Rule |
|---|---|
| `id` | required; `^[a-z][a-z0-9_-]{1,31}$`; must equal the folder name; `rsync` and `immich` are built in, `core` is HomeBackup's own, and none of the three can be used |
| `name` | required; 1 to 40 characters; shown on the card |
| `version` | optional string or number; shown in Settings |
| `description` | optional; at most 200 characters; shown on the card |
| `contract` | optional; must be `1` (the default) |

Limits: `type.json` at most 16 KiB, `plan.py` at most 256 KiB. Other keys are ignored.

## 3. `plan.py`

Plain functions. Do not import `homebackup`. The stdlib is available, but you should need nothing.

### `steps(item, ctx) -> list[step]` (required)

`item` is a dict with: `id`, `name`, `enabled`, `type`, `source` (absolute path), `target_id`, `target_path` (relative path on the target, no `..`), `immich_mode`, `window`, `window_unit`, `include_thumbs`, `delete` (bool; mirror, deletes on the target), `schedule`.

`ctx` is a dict with:

| Key | Type |
|---|---|
| `mount` | str: where the target is mounted. Write only below `ctx["mount"] + "/" + item["target_path"]` |
| `rsync_flags` | str: the target's flags, to be split on spaces and put after `rsync` |
| `dry_run` | bool: add `--dry-run` to every rsync when true |
| `now` | timezone-aware `datetime`, read only |
| `list_dir(path)` | list of `(name, "dir" or "file")` for a folder under the mapped source folders; raises when it cannot look |
| `first_file(path)` | bool: is there at least one file below `path` |

Both callables work only below `/homeassistant`, `/backup`, `/media` and `/share`. A type never needs `open()` or `os`.

A step is `{"title": str, "why": str, "argv": [str, ...]}`. Plain strings are shown as written (user types are not translated). An empty `argv` means "shown, not run". A step may also have `"capture": {"name": ..., "root": ...}` (section 5).

### `folders(item, ctx) -> list[{"path", "tag"}]` (optional)

What the plan preview lists as folders. `tag` is `full`, `window` or `skipped`. Default: the source as one `full` entry.

```python
SKIP = ("tmp", "cache")


def steps(item, ctx):
    src = item["source"].rstrip("/")
    dst = ctx["mount"] + "/" + item["target_path"].strip("/")
    argv = ["rsync", *ctx["rsync_flags"].split(), "--mkpath", *[f"--exclude=/{d}/" for d in SKIP]]
    if ctx["dry_run"]:
        argv.append("--dry-run")
    return [{"title": "Copy the folders", "why": "Skips tmp and cache.", "argv": [*argv, src + "/", dst + "/"]}]


def folders(item, ctx):
    src = item["source"].rstrip("/")
    out = []
    for name, kind in sorted(ctx["list_dir"](src)):
        if kind == "dir":
            out.append({"path": f"{src}/{name}", "tag": "skipped" if name in SKIP else "full"})
    return out
```

### `preflight(item, ctx) -> {"errors": [msg], "notes": [msg]}` (optional)

Read only; runs before the target is mounted. `msg` is a string (shown as written). Any error stops the run before anything is mounted. Example: `return {"errors": ["No dumps folder"] if not ctx["first_file"](item["source"] + "/dumps") else [], "notes": []}`.

### Two steps: database first, files second

```python
def steps(item, ctx):
    src = item["source"].rstrip("/")
    dst = ctx["mount"] + "/" + item["target_path"].strip("/")
    base = ["rsync", *ctx["rsync_flags"].split(), "--mkpath"]
    if ctx["dry_run"]:
        base.append("--dry-run")
    return [
        {"title": "Copy the database dumps", "why": "The dumps go first, so the database is safe before the files.",
         "argv": [*base, src + "/dumps/", dst + "/dumps/"]},
        {"title": "Copy the rest", "why": "Everything except the dumps, which are already there.",
         "argv": [*base, "--exclude=/dumps/", src + "/", dst + "/"]},
    ]
```

## 4. Hard rules

- Only `rsync` and `find` may run. No shell: `argv` is a list of strings.
- Every rsync reads only from `item.source` or below, and writes only below `ctx["mount"] + "/" + item["target_path"]`. Never read from the target. No `host:path` operands.
- `item.source` must be below `/homeassistant`, `/backup`, `/media` or `/share`.
- rsync options are an allow-list. Allowed short flags: `a r t l p o g D H A X n v i u W x c q z`. Allowed long options: `--archive --recursive --times --links --perms --owner --group --hard-links --acls --xattrs --dry-run --verbose --itemize-changes --update --whole-file --one-file-system --checksum --compress --quiet --delete --delete-before --delete-during --delete-after --delete-delay --delete-excluded --ignore-missing-args --ignore-existing --size-only --prune-empty-dirs --relative --from0 --stats --mkpath --numeric-ids --no-motd` (and `--no-` forms of the on/off ones). Valued options must use `=`: `--exclude=PATTERN`, `--include=`, `--filter=`, `--modify-window=`, `--info=`, `--outbuf=`, `--bwlimit=`. The one two-word option is `--files-from {file:name}`. A `--filter` rule that reads a file (merge, dir-merge, `.`, `:`) is refused. Everything else (for example `-e`, `--rsh`, `--rsync-path`, `--remove-source-files`, `--log-file`) is refused.
- `find` starts at `item.source` or below and may not use `-exec`, `-execdir`, `-ok`, `-okdir`, `-delete`, `-fprint*`, `-fls` or `-files0-from`. `-newermt` takes a separate value.
- No network, no `sleep`, no file access (use `ctx["list_dir"]`). Each call into your code has a 10 second budget, importing included; module level code must be fast and must not do anything. Keep no state in globals.

## 5. Find, then copy

A step with `capture` runs `find ... -print0` and keeps its output as a file list called `name`; a later rsync uses it with `--files-from {file:name}` (always together with `--from0` and `--relative`). `root` is the folder the listed paths are inside. `{device}` belongs to the add-on and is not available to types.

```python
def steps(item, ctx):
    src = item["source"].rstrip("/")
    dst = ctx["mount"] + "/" + item["target_path"].strip("/")
    since = ctx["now"].strftime("%Y-%m-%d 00:00:00 %z")
    copy = ["rsync", *ctx["rsync_flags"].split(), "--mkpath", "--relative", "--from0", "--files-from", "{file:recent}"]
    if ctx["dry_run"]:
        copy.append("--dry-run")
    return [
        {"title": "List today's files", "why": "Read-only search; nothing is copied yet.",
         "argv": ["find", src, "-type", "f", "-newermt", since, "-print0"],
         "capture": {"name": "recent", "root": src}},
        {"title": "Copy those files", "why": "Copies only the files from the list.",
         "argv": [*copy, src + "/", dst + "/"]},
    ]
```

## 6. Reporting problems

Raise an exception with a short, plain sentence (for example `raise ValueError("The source has no dumps folder")`). The user sees "The type X failed to build a plan: <your sentence>". Honour `ctx["dry_run"]` by adding `--dry-run` to every rsync.

## 7. Results and exit codes

rsync exit 23 or 24 gives a Warning, other non-zero exits fail the run. The copied bytes and files of several rsync steps are added up. A failed step skips the rest; unmounting always runs.

## 8. A refused plan (what the error looks like)

```python
def steps(item, ctx):
    return [{"title": "Tidy up first", "why": "Not allowed: only rsync and find may run.",
             "argv": ["rm", "-rf", ctx["mount"] + "/old"]}]
```

This gives "The plan uses rm, which is not allowed." in the plan preview, and the run does not start. (`mount`, `umount`, `df` and `blkid` are reserved for the add-on and give "A user type may only use rsync and find".)

## 9. Testing a type

Press Refresh and read the status line in Settings. Open Preview plan and read every command. Do a Dry run first. Check the first real run on a spare target.

## 10. Safety

A type's `plan.py` is Python that runs inside HomeBackup with the add-on's own permissions. The rules in section 4 are guard rails against mistakes (including an AI's), not a sandbox. That is why nothing runs until you approve it: Settings shows the code ("Show code"), and you approve the exact files you saw (a fingerprint of `type.json` and `plan.py`). Change a character and you must approve again. Only approve code you have read and trust. Whoever can write to the add-on's config folder (for example through a Samba or SSH share) can add types, but cannot run them without your approval.

Before a delete-enabled item runs, HomeBackup also checks that no other enabled item on the same target would copy into, or be deleted by, the same destination folder; that run is refused instead.

## 11. Prompt for your AI

> Read the attached TYPES_AUTHORING.md. Write `type.json` and `plan.py` for a HomeBackup type that backs up: *describe your application, where its files live, and what must be copied first*. Use only the rules in the document, show me both files and explain each step.
