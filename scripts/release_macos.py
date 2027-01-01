"""Attach a tested Apple silicon build to an existing Forge release."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
import candidate as c

MANIFEST = "manifest.json"
SUMS = "SHA256SUMS"
BACKUP = "forge-linux-manifest.json"


def check_checkout(tag):
    if c.output("git", "status", "--porcelain"):
        raise ValueError("dirty checkout")
    commit = c.output("git", "rev-parse", "HEAD")
    api = "repos/{owner}/{repo}/git"
    remote = json.loads(c.output("gh", "api", f"{api}/ref/tags/{tag}"))["object"]
    while remote["type"] == "tag":
        remote = json.loads(c.output("gh", "api", f'{api}/tags/{remote["sha"]}'))["object"]
    local = c.output("git", "rev-parse", f"refs/tags/{tag}^{{commit}}")
    if remote["type"] != "commit" or commit != remote["sha"] or commit != local:
        raise ValueError("checkout does not match tag commit")
    return commit


def attach(tag, dry_run, out):
    if tag != "v" + c.VERSION:
        raise ValueError("tag must match package version")
    if c.output("uname", "-sm") != "Darwin arm64":
        raise ValueError("requires Apple silicon macOS")
    if c.output("blood", "--version").split()[1] != c.BLOOD:
        raise ValueError("wrong Blood version")
    commit = check_checkout(tag)
    assets = set(c.output("gh", "release", "view", tag, "--json", "assets",
                          "--jq", ".assets[].name").splitlines())
    linux, mac = map(c.filename, c.PLATFORMS)
    if linux not in assets or (not {MANIFEST, SUMS} <= assets and not {BACKUP, mac} <= assets):
        raise ValueError("incomplete Linux release")
    existing = {}
    for name in sorted(assets & {linux, mac, MANIFEST, SUMS, BACKUP}):
        c.output("gh", "release", "download", tag, "-p", name, "-D", out)
        if name != linux:
            existing[name] = (out / name).read_bytes()
    (out / mac).unlink(missing_ok=True)

    # Reconstruct the unpublished Linux record. combine re-inspects the archive.
    entry = json.loads(existing.get(MANIFEST) or existing[BACKUP])["platforms"]["linux-x64"]
    record = dict(entry, version=c.VERSION, commit=commit, blood=c.BLOOD)
    (out / "linux-x64.json").write_text(json.dumps(record))
    c.combine(out, tag)
    original = {name: (out / name).read_bytes() for name in (MANIFEST, SUMS)}
    if BACKUP in existing and existing[BACKUP] != original[MANIFEST]:
        raise ValueError("invalid Linux manifest backup")

    for command in (["blood", "pkg", "fetch"], ["blood", "check"], ["blood", "lint"], ["./tests/run"]):
        subprocess.run(command, cwd=c.ROOT, check=True)
    c.pack(c.ROOT / "deck-forge", "darwin-arm64", out)
    if mac in existing and existing[mac] != (out / mac).read_bytes():
        raise ValueError("existing macOS archive differs")
    c.combine(out, tag)
    final = {name: (out / name).read_bytes() for name in (MANIFEST, SUMS)}
    # Only accept states reachable by replacing manifest first, checksums last.
    if any(existing.get(name, original[name]) not in (original[name], final[name]) for name in final):
        raise ValueError("release metadata mismatch")
    if existing.get(MANIFEST) != original[MANIFEST] and mac not in assets:
        raise ValueError("manifest references missing macOS archive")
    if existing.get(SUMS) == final[SUMS] and existing.get(MANIFEST) != final[MANIFEST]:
        raise ValueError("checksums do not match manifest")
    if check_checkout(tag) != commit:
        raise ValueError("tag changed during build")
    if dry_run:
        print("Verified release and local candidate. No uploads.")
        return

    def upload(name, *flags):
        c.output("gh", "release", "upload", tag, out / name, *flags)

    if mac not in assets:
        upload(mac)
    # gh --clobber deletes before uploading. Keep Linux runtime data recoverable.
    if any(existing.get(name) != final[name] for name in final):
        if BACKUP not in assets:
            (out / BACKUP).write_bytes(original[MANIFEST])
            upload(BACKUP)
        for name in (MANIFEST, SUMS):
            if existing.get(name) != final[name]:
                upload(name, "--clobber")
    elif BACKUP not in assets:
        return
    c.output("gh", "release", "delete-asset", tag, BACKUP, "--yes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    with tempfile.TemporaryDirectory() as directory:
        try:
            attach(args.tag, args.dry_run, Path(directory))
        except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
            sys.exit(f"Release stopped: {error}")
