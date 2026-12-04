from pathlib import Path

from homebackup.typeload import fingerprint, load_types, read_files


def load_approved(*dirs: Path, builtin: bool = False):
    """Loads user type folders the way an approving user would have: every folder approved as it stands."""
    approved = {}
    for d in dirs:
        for f in d.iterdir():
            if f.is_dir():
                import json
                tid = json.loads((f / "type.json").read_text()).get("id")
                approved[tid] = fingerprint(read_files(f))
    return load_types([(d, builtin) for d in dirs], approved)
