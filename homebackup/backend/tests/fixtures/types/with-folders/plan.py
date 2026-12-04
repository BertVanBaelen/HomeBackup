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
