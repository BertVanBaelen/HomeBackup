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
