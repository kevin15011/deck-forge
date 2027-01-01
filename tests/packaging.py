"""Exercise the real packer and reject corrupt or mislabeled candidates."""
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import cli
import fake_deck
import github
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import candidate


class Packaging(unittest.TestCase):
    def test_release(self):
        import release_macos as release

        tag = "v" + candidate.VERSION
        linux, mac = map(candidate.filename, candidate.PLATFORMS)
        commit = "a" * 40
        assets = {}
        uploads = []
        dirty = ""
        remote = commit

        def output(*args):
            if args[:2] == ("git", "status"):
                return dirty
            if args[:2] == ("git", "rev-parse"):
                return commit
            if args[:2] == ("gh", "api"):
                if "/ref/tags/" in args[2]:
                    return json.dumps(dict(object=dict(type="tag", sha="annotated")))
                self.assertTrue(args[2].endswith("/tags/annotated"))
                return json.dumps(dict(object=dict(type="commit", sha=remote)))
            if args == ("uname", "-sm"):
                return "Darwin arm64"
            if args == ("blood", "--version"):
                return "blood " + candidate.BLOOD
            if args == (binary, "--version"):
                return "deck-forge " + candidate.VERSION
            self.assertEqual(args[:2], ("gh", "release"))
            self.assertEqual(args[3], tag)
            if args[2] == "view":
                return "\n".join(assets)
            if args[2] == "download":
                (args[-1] / args[5]).write_bytes(assets[args[5]])
            elif args[2] == "upload":
                path = args[4]
                uploads.append(path.name)
                self.assertNotEqual(path.name, linux)
                if "--clobber" in args:
                    assets.pop(path.name, None)
                if path.name == interrupt:
                    raise OSError("interrupted")
                assets[path.name] = path.read_bytes()
            elif args[2] == "delete-asset":
                self.assertEqual(args[4], release.BACKUP)
                del assets[args[4]]
            else:
                self.fail(args)

        def run(dry=False):
            with tempfile.TemporaryDirectory() as directory:
                release.attach(tag, dry, Path(directory))

        with tempfile.TemporaryDirectory() as tmp, patch.object(candidate, "ROOT", Path(tmp).resolve()), \
                patch.object(candidate, "runtime", return_value={"fixture": True}), \
                patch.object(candidate, "output", side_effect=output), patch("subprocess.run") as gates, \
                patch("shutil.which", return_value=str(Path(tmp) / "blood")):
            root = Path(tmp).resolve()
            for name in candidate.NOTICES:
                (root / name).write_text("fixture")
            binary = root / "deck-forge"
            binary.write_bytes(b"\x7fELF\x02\x01" + bytes(12) + b"\x3e\0")
            binary.chmod(0o755)
            candidate.pack(binary, "linux-x64", root)
            candidate.combine(root, tag)
            for name in (linux, release.MANIFEST, release.SUMS):
                assets[name] = (root / name).read_bytes()
            initial = assets.copy()
            binary.write_bytes(bytes.fromhex("cffaedfe 0c000001"))
            remote = "wrong"
            with self.assertRaisesRegex(ValueError, "commit"):
                run()
            remote = commit
            dirty = " M README.md"
            with self.assertRaisesRegex(ValueError, "dirty"):
                run()
            gates.assert_not_called()
            dirty = ""
            run(True)
            self.assertEqual(assets, initial)
            self.assertEqual([call.args[0] for call in gates.call_args_list], [
                ["blood", "pkg", "fetch"], ["blood", "check"], ["blood", "lint"], ["./tests/run"]])
            assets[release.SUMS] = b"invalid"
            with self.assertRaisesRegex(ValueError, "metadata"):
                run()
            self.assertFalse(uploads)
            for interrupt in (release.BACKUP, release.MANIFEST, release.SUMS):
                assets = initial.copy()
                uploads.clear()
                with self.assertRaisesRegex(OSError, "interrupted"):
                    run()
                self.assertEqual(uploads[0], mac)
                interrupt = None
                run()
                self.assertEqual(assets[linux], initial[linux])
                self.assertEqual(set(assets), set(initial) | {mac})
                self.assertEqual(set(json.loads(assets[release.MANIFEST])["platforms"]), set(candidate.PLATFORMS))
                for line in assets[release.SUMS].decode().splitlines():
                    digest, name = line.split()
                    self.assertEqual(candidate.fingerprint(assets[name])["sha256"], digest)
                uploads.clear()
                run()
                self.assertFalse(uploads)
            assets[mac] += b"different"
            with self.assertRaisesRegex(ValueError, "differs"):
                run()
            self.assertFalse(uploads)

    def test_candidate(self):
        platform, other = candidate.PLATFORMS
        if sys.platform == "darwin":
            platform, other = other, platform
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            path = candidate.pack(cli.BIN, platform, out)
            original = path.read_bytes()
            record = candidate.inspect_archive(path, platform)
            self.assertEqual(record["executable"], candidate.fingerprint(cli.BIN.read_bytes()))
            self.assertEqual(candidate.pack(cli.BIN, platform, out).read_bytes(), original)
            with tarfile.open(path) as archive:
                self.assertEqual(archive.extractfile("LICENSE").read(), (candidate.ROOT / "LICENSE").read_bytes())
                binary = out / "deck-forge"
                binary.write_bytes(archive.extractfile("deck-forge").read())
                binary.chmod(0o755)
            fixture = cli.Fixture(out)
            github.install(fixture, out)
            (out / "mode").write_text("normal")
            deck = fake_deck.Deck(fixture, binary)
            receipt = deck.create_issue(github.config, dict(requestId="packed", title="Test", body="Details"))
            self.assertEqual(github.ok(receipt)["state"], "awaiting_approval")
            with self.assertRaisesRegex(ValueError, "architecture"):
                candidate.pack(cli.BIN, other, out)
            with patch.object(candidate, "VERSION", "0.0.0"), self.assertRaisesRegex(ValueError, "version"):
                candidate.pack(cli.BIN, platform, out)
            bad = out / "bad"
            bad.write_bytes(cli.BIN.read_bytes())
            with self.assertRaisesRegex(ValueError, "executable"):
                candidate.pack(bad, platform, out)
            with tarfile.open(path, "w:gz") as archive, tarfile.open(fileobj=io.BytesIO(original)) as old:
                for member in old:
                    archive.addfile(member, old.extractfile(member))
                archive.addfile(tarfile.TarInfo("extra"))
            with self.assertRaisesRegex(ValueError, "members"):
                candidate.inspect_archive(path, platform)
            path.write_bytes(original + b"damage")
            with self.assertRaisesRegex(ValueError, "digest"):
                candidate.verify(path, record)


    def test_join(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            binary = out / "fixture"
            for platform, header in zip(candidate.PLATFORMS, (
                    b"\x7fELF\x02\x01" + bytes(12) + b"\x3e\0", bytes.fromhex("cffaedfe 0c000001"))):
                binary.write_bytes(header)
                binary.chmod(0o755)
                with patch.object(candidate, "runtime", return_value={"fixture": True}), patch.object(
                        candidate, "output", side_effect=["deck-forge " + candidate.VERSION,
                        "blood " + candidate.BLOOD, candidate.output("git", "rev-parse", "HEAD")]):
                    path = candidate.pack(binary, platform, out)
                if platform == "linux-x64":
                    candidate.combine(out, None)
                    self.assertEqual(list(json.loads((out / "manifest.json").read_text())["platforms"]), [platform])
            for name in ("linux-x64.json", "darwin-arm64.json", path.name):
                part = out / name
                part.rename(out / "saved")
                with self.assertRaises((FileNotFoundError, ValueError)):
                    candidate.combine(out, None)
                (out / "saved").rename(part)
            linux = out / "linux-x64.json"
            record = json.loads(linux.read_text())
            linux.write_text(json.dumps(dict(record, commit="wrong")))
            with self.assertRaisesRegex(ValueError, "mismatch"):
                candidate.combine(out, None)
            linux.write_text(json.dumps(record))
            with self.assertRaisesRegex(ValueError, "tag"):
                candidate.combine(out, "vwrong")
            candidate.combine(out, "v" + candidate.VERSION)
            manifest = json.loads((out / "manifest.json").read_text())
            self.assertEqual(set(manifest["platforms"]), set(candidate.PLATFORMS))
            for line in (out / "SHA256SUMS").read_text().splitlines():
                digest, name = line.split()
                self.assertEqual(candidate.fingerprint((out / name).read_bytes())["sha256"], digest)
            path.write_bytes(path.read_bytes() + b"damage")
            with self.assertRaisesRegex(ValueError, "digest"):
                candidate.verify(path, manifest["platforms"][platform])
            with self.assertRaisesRegex(ValueError, "digest"):
                candidate.combine(out, None)


if __name__ == "__main__":
    unittest.main()
