"""Package native tested binaries, then join the independently produced records."""
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = (ROOT / "package.blood").read_text()
VERSION = re.search(r'version: "([0-9]+\.[0-9]+\.[0-9]+)"', PACKAGE)[1]
BLOOD = re.search(r'toolchain: "([0-9.]+)"', PACKAGE)[1]
PLATFORMS = ("linux-x64", "darwin-arm64")
NOTICES = ("LICENSE", "THIRD-PARTY-NOTICES.md", "UNICODE-LICENSE.txt")
MEMBERS = ["deck-forge", "LICENSE", *("notices/blood/" + name for name in NOTICES)]


def output(*args):
    return subprocess.check_output(args, text=True, cwd=ROOT).strip()


def fingerprint(data):
    return dict(size=len(data), sha256=hashlib.sha256(data).hexdigest())


def architecture(data, platform):
    if platform == "linux-x64":
        valid = data[:6] == b"\x7fELF\x02\x01" and data[18:20] == b"\x3e\x00"
    else:
        valid = data[:8] == bytes.fromhex("cffaedfe 0c000001")
    if not valid:
        raise ValueError("unexpected architecture for " + platform)


def runtime(binary, platform):
    if platform == "linux-x64":
        libs = re.findall(r'\(NEEDED\).*?\[(.*?)\]', output("readelf", "-d", binary))
        versions = re.findall(r'Name: (GLIBC_\S+)', output("readelf", "-V", binary))
        if libs and versions:
            return dict(needed=libs, glibc=sorted(set(versions)))
    else:
        commands = output("otool", "-l", binary)
        minimum = re.search(r'cmd LC_BUILD_VERSION\s+cmdsize \d+\s+platform (?:1|macos|MACOS)\s+minos ([\d.]+)', commands)
        if minimum:
            return dict(minimumMacOS=minimum[1])
    raise ValueError("missing runtime requirements")


def filename(platform):
    return f"deck-forge-{VERSION}-{platform}.tar.gz"


def pack(binary, platform, out):
    binary = binary.resolve()
    if not binary.stat().st_mode & 0o111:
        raise ValueError("expected an executable")
    data = binary.read_bytes()
    architecture(data, platform)
    if output(binary, "--version") != "deck-forge " + VERSION:
        raise ValueError("wrong executable version")
    if output("blood", "--version").split()[1] != BLOOD:
        raise ValueError("wrong Blood version")
    toolchain = Path(shutil.which("blood")).resolve().parent
    inputs = [data, (ROOT / "LICENSE").read_bytes(), *((toolchain / name).read_bytes() for name in NOTICES)]
    requirements = runtime(binary, platform)
    out.mkdir(parents=True, exist_ok=True)
    path = out / filename(platform)
    with path.open("wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=6) as stream:
        with tarfile.open(fileobj=stream, mode="w", format=tarfile.USTAR_FORMAT) as archive:
            for name, content in zip(MEMBERS, inputs):
                info = tarfile.TarInfo(name)
                info.mode = 0o755 if name == "deck-forge" else 0o644
                info.size = len(content)
                archive.addfile(info, io.BytesIO(content))
    record = inspect_archive(path, platform)
    record.update(version=VERSION, runtime=requirements, commit=output("git", "rev-parse", "HEAD"), blood=BLOOD)
    (out / (platform + ".json")).write_text(json.dumps(record) + "\n")
    return path


def inspect_archive(path, platform):
    with tarfile.open(path, "r:gz") as archive:
        if archive.getnames() != MEMBERS:
            raise ValueError("unexpected archive members")
        for member in archive.getmembers():
            mode = 0o755 if member.name == "deck-forge" else 0o644
            if not member.isfile() or member.mode != mode or not member.size:
                raise ValueError("invalid member " + member.name)
        data = archive.extractfile("deck-forge").read()
    architecture(data, platform)
    return dict(name=path.name, archive=fingerprint(path.read_bytes()), executable=fingerprint(data))


def verify(path, record):
    if fingerprint(path.read_bytes()) != record["archive"]:
        raise ValueError("archive size or digest mismatch")


def combine(out, tag):
    if tag and tag != "v" + VERSION:
        raise ValueError("tag does not match package version")
    commit = output("git", "rev-parse", "HEAD")
    platforms = {}
    checksums = []
    for platform in PLATFORMS:
        path = out / filename(platform)
        part = out / (platform + ".json")
        if platform == "darwin-arm64" and not path.exists() and not part.exists():
            continue
        record = json.loads(part.read_text())
        verify(path, record)
        requirements = record.pop("runtime")
        if (record.pop("version") != VERSION or record.pop("commit") != commit
                or record.pop("blood") != BLOOD or record != inspect_archive(path, platform)):
            raise ValueError("candidate mismatch for " + platform)
        platforms[platform] = dict(record, runtime=requirements)
        checksums.append(f'{record["archive"]["sha256"]}  {path.name}\n')
    manifest = dict(version=VERSION, protocol=dict(min=1, max=1), commit=commit, blood=BLOOD, platforms=platforms)
    path = out / "manifest.json"
    path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    checksums.append(f'{fingerprint(path.read_bytes())["sha256"]}  manifest.json\n')
    (out / "SHA256SUMS").write_text("".join(checksums))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)
    native = commands.add_parser("pack")
    native.add_argument("binary", type=Path)
    native.add_argument("platform", choices=PLATFORMS)
    join = commands.add_parser("combine")
    join.add_argument("--tag")
    for command in (native, join):
        command.add_argument("out", type=Path)
    args = parser.parse_args()
    if hasattr(args, "binary"):
        pack(args.binary, args.platform, args.out)
    else:
        combine(args.out, args.tag)
