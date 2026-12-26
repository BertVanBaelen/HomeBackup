"""Tasks 1.1 and 1.4 of add-cloud-targets, against your own R2 bucket and Hetzner Storage Box.

Run it in the spike container (it has rclone). It asks for the keys, keeps them only inside that
container, and prints results with keys, account, bucket, user and host replaced by <placeholders>.
It writes only under one folder, "homebackup-spike", and removes that folder at the end if you say yes.
"""
import getpass
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PREFIX = "homebackup-spike"
WORK = Path(tempfile.mkdtemp())
HIDE: list[tuple[str, str]] = []  # (value, placeholder)


def hide(value: str, name: str) -> str:
    if value:
        HIDE.append((value, f"<{name}>"))
    return value


def clean(text: str) -> str:
    for value, placeholder in sorted(HIDE, key=lambda p: -len(p[0])):
        text = text.replace(value, placeholder)
    return text


def say(text: str) -> None:
    print(clean(text), flush=True)


def ask(prompt: str, default: str = "") -> str:
    return input(f"{prompt}{f' [{default}]' if default else ''}: ").strip() or default


def env() -> dict:
    return {"PATH": os.environ["PATH"], "HOME": str(WORK)}


def rclone(conf: Path, *args: str, show: int = 6, grep: str = "") -> int:
    start = time.monotonic()
    done = subprocess.run(["rclone", f"--config={conf}", *args], env=env(), capture_output=True, text=True,
                          errors="replace", timeout=1800, check=False)
    say(f"$ rclone {' '.join(args)}\n  exit={done.returncode} seconds={time.monotonic() - start:.1f}")
    lines = [l for l in (done.stdout + done.stderr).splitlines() if grep in l]
    for line in lines[:show]:
        say("  | " + clean(line)[:600])
    return done.returncode


def obscure(secret: str) -> str:
    return subprocess.run(["rclone", "obscure", "-"], input=secret, env=env(), capture_output=True,
                          text=True, check=True).stdout.strip()


def tree() -> Path:
    src = WORK / "src"
    shutil.rmtree(src, ignore_errors=True)
    (src / "sub").mkdir(parents=True)
    (src / "a.txt").write_text("hello\n")
    (src / "sub" / "b.txt").write_text("x\n")
    (src / "ünïcödé #%.txt").write_text("u\n")
    (src / ("long-" + "n" * 200 + ".txt")).write_text("long\n")
    os.symlink("/etc/hostname", src / "link")
    return src


def common(conf: Path, remote: str) -> None:
    """The argv HomeBackup will run, against either service."""
    src, dst = tree(), f"{remote}/{PREFIX}/tree"
    log = ["--use-json-log", "--stats=1s", "--stats-log-level=NOTICE"]
    copy = ["--local-no-check-updated", *log]
    rclone(conf, "lsf", remote, "--max-depth=1", show=0)
    rclone(conf, "touch", f"{remote}/{PREFIX}/.homebackup-probe")
    rclone(conf, "deletefile", f"{remote}/{PREFIX}/.homebackup-probe")
    rclone(conf, "copy", str(src), dst, *copy, show=12)
    say("-- again: nothing should be uploaded (look at \"transfers\")")
    rclone(conf, "copy", str(src), dst, *copy, show=12)
    (src / "a.txt").write_text("hello again\n")
    say("-- dry run after changing one file")
    rclone(conf, "copy", str(src), dst, "--dry-run", *copy, show=12)
    say("-- fetch back only what differs: exactly a.txt is expected")
    back = WORK / "back"
    shutil.rmtree(back, ignore_errors=True)
    rclone(conf, "copy", dst, str(back), f"--compare-dest={src}", "--no-update-dir-modtime", *log, show=6)
    say("  fetched: " + ", ".join(sorted(str(p.relative_to(back))[:40] for p in back.rglob("*") if p.is_file())))
    say("-- time budget: expect exit=10")
    many = WORK / "many"
    many.mkdir(exist_ok=True)
    for i in range(40):
        (many / f"f{i}").write_bytes(os.urandom(200_000))
    rclone(conf, "copy", str(many), f"{remote}/{PREFIX}/many", "--bwlimit=600k", "--transfers=2",
           "--max-duration=4s", "--cutoff-mode=soft", *log, show=3, grep='"level":"error"')
    say("-- stop in the middle of a large upload")
    big = WORK / "big"
    big.mkdir(exist_ok=True)
    (big / "blob").write_bytes(os.urandom(60_000_000))
    proc = subprocess.Popen(["rclone", f"--config={conf}", "copy", str(big), f"{remote}/{PREFIX}/big",
                             "--bwlimit=2M"], env=env(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(8)
    proc.send_signal(signal.SIGTERM)
    say(f"  SIGTERM exit={proc.wait(timeout=60)}")
    rclone(conf, "lsf", f"{remote}/{PREFIX}/big", show=4)


def cleanup(conf: Path, remote: str) -> None:
    if ask(f"Delete everything under {PREFIX}/ on this target? (y/n)", "n").lower() == "y":
        rclone(conf, "purge", f"{remote}/{PREFIX}", "--retries=1")


def r2() -> None:
    account = ask("R2 account id (empty = skip R2)")
    if not account:
        return
    hide(account, "account")
    jurisdiction = ask("Jurisdiction: empty, eu or fedramp")
    bucket = hide(ask("Bucket"), "bucket")
    key = hide(getpass.getpass("Access key id (hidden): ").strip(), "key-id")
    secret = hide(getpass.getpass("Secret access key (hidden): ").strip(), "secret")
    endpoint = os.environ.get("SPIKE_S3_ENDPOINT") or \
        f"https://{account}.{jurisdiction + '.' if jurisdiction else ''}r2.cloudflarestorage.com"

    def conf(name: str, value: str) -> Path:
        path = WORK / name
        path.write_text(f"[r]\ntype = s3\nprovider = Cloudflare\naccess_key_id = {key}\n"
                        f"secret_access_key = {value}\nendpoint = {endpoint}\nno_check_bucket = true\n")
        return path

    good, bad = conf("r2.conf", secret), conf("r2bad.conf", secret[:-4] + "0000")
    remote = f"r:{bucket}"
    say("\n=== Cloudflare R2")
    common(good, remote)
    say("-- incomplete multipart uploads left behind (R2 removes them after 7 days by default)")
    rclone(good, "backend", "list-multipart-uploads", remote, show=12)
    say("-- wrong secret")
    rclone(bad, "lsf", remote, "--retries=1", show=2)
    rclone(bad, "copy", str(tree()), f"{remote}/{PREFIX}/bad", "--retries=1", show=2)
    say("-- bucket that does not exist")
    rclone(good, "lsf", f"{remote}-nope-{int(time.time())}", "--retries=1", show=2)
    rclone(good, "copy", str(tree()), f"{remote}-nope-{int(time.time())}/x", "--retries=1", show=2)
    cleanup(good, remote)


def storagebox() -> None:
    user = ask("Storage Box user, e.g. u123456 or u123456-sub1 (empty = skip)")
    if not user:
        return
    hide(user, "user")
    host = os.environ.get("SPIKE_SFTP_HOST") or hide(f"{user}.your-storagebox.de", "host")
    port = os.environ.get("SPIKE_SFTP_PORT") or ask("SFTP port (23 or 22)", "23")
    password = hide(getpass.getpass("Password (hidden): "), "password")
    base = hide(ask("Base folder on the box", "homebackup-test").strip("/"), "base")
    say("\n=== Storage Box")
    scan = subprocess.run(["ssh-keyscan", "-T", "15", "-p", port, host], capture_output=True, text=True, check=False)
    keys = [l for l in scan.stdout.splitlines() if l and not l.startswith("#")]
    if not keys:
        say("  no host key received: " + scan.stderr.strip()[:300])
        return
    known = WORK / "known_hosts"
    known.write_text("\n".join(keys) + "\n")
    print(subprocess.run(["ssh-keygen", "-lf", str(known)], capture_output=True, text=True,
                         check=False).stdout.replace(host, "<host>"))
    if ask("Do these fingerprints match the ones Hetzner publishes for Storage Boxes? (y/n)", "n").lower() != "y":
        return

    def conf(name: str, value: str, hosts: Path) -> Path:
        path = WORK / name
        path.write_text(f"[r]\ntype = sftp\nhost = {host}\nport = {port}\nuser = {user}\npass = {obscure(value)}\n"
                        f"known_hosts_file = {hosts}\nshell_type = none\nmd5sum_command = none\n"
                        f"sha1sum_command = none\ndisable_hashcheck = true\n")
        return path

    good = conf("box.conf", password, known)
    remote = f"r:{base}"
    rclone(good, "mkdir", remote)
    common(good, remote)
    say("-- 500 small files (compare with a copy of the same over SMB)")
    small = WORK / "small"
    small.mkdir(exist_ok=True)
    for i in range(500):
        (small / f"s{i}").write_bytes(os.urandom(2000))
    rclone(good, "copy", str(small), f"{remote}/{PREFIX}/small", show=2)
    rclone(good, "copy", str(small), f"{remote}/{PREFIX}/small", show=2)
    say("-- host key that does not match (nothing is sent)")
    other = WORK / "other"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(other)], check=True)
    wrong = WORK / "known_wrong"
    name = keys[0].split()[0]
    wrong.write_text(f"{name} " + " ".join((WORK / "other.pub").read_text().split()[:2]) + "\n")
    rclone(conf("boxhost.conf", password, wrong), "lsf", remote, "--retries=1", "--low-level-retries=1", show=2)
    say("-- wrong password, one attempt")
    rclone(conf("boxpw.conf", password + "x", known), "lsf", remote, "--retries=1", "--low-level-retries=1", show=2)
    cleanup(good, remote)


def main() -> None:
    say(subprocess.run(["rclone", "version"], capture_output=True, text=True, check=True).stdout.splitlines()[0])
    r2()
    storagebox()
    say("\nDone. Paste everything above back; check first that no key or password is in it.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(1)
    finally:
        shutil.rmtree(WORK, ignore_errors=True)
