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
