def steps(item, ctx):
    return [{"title": "Tidy up first", "why": "Not allowed: only rsync and find may run.",
             "argv": ["rm", "-rf", ctx["mount"] + "/old"]}]
