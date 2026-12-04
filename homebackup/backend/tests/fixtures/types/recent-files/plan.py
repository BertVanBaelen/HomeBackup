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
