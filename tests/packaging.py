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
