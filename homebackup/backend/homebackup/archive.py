"""Archive files on an untrusted target: every operation goes through a directory fd and never follows a link.

POSIX only (the add-on runs on Linux), except `refuse_links`; the O_* constants are read inside the functions so the
module imports on Windows too."""

import errno
import os
import posixpath
import stat


class ArchiveError(Exception):
    def __init__(self, code: str, params: dict):
        super().__init__(code, params)
        self.code, self.params = code, params


def reason(e: OSError) -> str:
    return e.strerror or errno.errorcode.get(e.errno, str(e))


def write_error(e: OSError) -> ArchiveError:
    """The target refused a write: a full or too-small target gets its own message, anything else (read-only, no
    permission, I/O error) says why."""
    if e.errno in (errno.ENOSPC, errno.EDQUOT):
        return ArchiveError("archive_no_space", {})
    if e.errno == errno.EFBIG:
        return ArchiveError("archive_too_large", {})
    return ArchiveError("archive_write_failed", {"reason": reason(e)})


def open_folder(mount: str, rel: str, create: bool) -> int:
    """Directory fd for `<mount>/<rel>`, opened one component at a time without following links."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(mount, os.O_RDONLY | os.O_DIRECTORY)  # the mount point is ours, the folders below are not
    try:
        for part in [p for p in rel.split("/") if p]:
            if part in (".", ".."):
                raise ArchiveError("archive_folder_unsafe", {"path": rel})
            if create:
                try:
                    os.mkdir(part, 0o755, dir_fd=fd)  # never follows: an existing link or file is EEXIST
                except FileExistsError:
                    pass  # the open below checks what is there
                except OSError as e:
                    raise write_error(e) from e
            try:
                nxt = os.open(part, flags, dir_fd=fd)
            except OSError as e:
                if e.errno in (errno.ELOOP, errno.ENOTDIR):  # a link, or a file where a folder should be
                    raise ArchiveError("archive_folder_unsafe", {"path": rel}) from e
                raise
            os.close(fd)
            fd = nxt
        return fd
    except BaseException:
        os.close(fd)
        raise


def refuse_links(mount: str, path: str) -> None:
    """Raises when a folder of `path` below `mount` is a link: a program told to write to `path` would leave the target.
    Creates nothing; a part that does not exist yet is fine."""
    # shortcut: a share that swaps a folder for a link after this check is not caught, upgrade when rsync can write
    # to an open folder instead of a path
    rel = posixpath.relpath(path, mount)
    parts = path.removeprefix(f"{mount}/").split("/")
    if not path.startswith(f"{mount}/") or ".." in parts:
        raise ArchiveError("archive_folder_unsafe", {"path": rel})
    here = mount
    for part in filter(None, parts):
        here = f"{here}/{part}"
        try:
            mode = os.lstat(here).st_mode
        except FileNotFoundError:
            return
        if stat.S_ISLNK(mode):
            raise ArchiveError("archive_folder_unsafe", {"path": posixpath.relpath(here, mount)})


def create_partial(dfd: int, name: str) -> int:
    try:
        return os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=dfd)
    except OSError as e:
        if isinstance(e, FileExistsError) or e.errno == errno.ELOOP:
            raise ArchiveError("archive_partial_exists", {"name": name}) from e
        raise write_error(e) from e


def replace(dfd: int, partial: str, final: str) -> None:
    """Renames `partial` over `final` (a link at `final` is replaced, not followed). `sync_folder` makes it durable."""
    try:
        if stat.S_ISDIR(os.lstat(final, dir_fd=dfd).st_mode):
            raise ArchiveError("archive_replace_failed", {"reason": "not a file"})
    except FileNotFoundError:
        pass
    os.rename(partial, final, src_dir_fd=dfd, dst_dir_fd=dfd)


def sync_folder(dfd: int) -> None:
    try:
        os.fsync(dfd)
    except OSError as e:  # some SMB/FUSE folders cannot be synced; the new archive is already in place
        if e.errno not in (errno.EINVAL, errno.ENOTSUP, errno.EOPNOTSUPP):
            raise


def sweep(dfd: int, item_id: str) -> list[str]:
    """Removes this item's leftover partial files (never another item's, never a directory)."""
    prefix = f"{item_id}.tar.zst.partial-"
    removed = []
    for name in os.listdir(dfd):
        if name.startswith(prefix):
            try:
                if stat.S_ISDIR(os.lstat(name, dir_fd=dfd).st_mode):
                    continue
                os.unlink(name, dir_fd=dfd)
            except (FileNotFoundError, IsADirectoryError):  # gone, or turned into a directory since the lstat
                continue
            removed.append(name)
    return removed


def remove_partial(dfd: int, name: str) -> None:
    try:
        os.unlink(name, dir_fd=dfd)
    except FileNotFoundError:
        pass
